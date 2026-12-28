"""SEGA Football — flux virtuel 1xBet (sport 276).

Le monde SEGA lit le flux « cyber » 1xBet, comme l'application Android :
`topGames/virtual` renvoie les matchs à venir et en cours, avec leurs
scores, leur période et leurs cotes. Ce module les réécrit dans le schéma
de la carte maison pour que le suivi serveur (VERITAS/tracking) les
reconnaisse comme les matchs 888Starz, PES ou FIFA.

Principes :
- le flux 1xBet peut couper la connexion sous des appels rapprochés : les
  hôtes sont essayés dans l'ordre, celui qui a répondu reste prioritaire et
  un échec total fait passer au suivant au prochain essai ;
- un score n'est lu qu'une fois le match commencé (`nonStarted` faux ou
  `isFinished` vrai) ; un pré-match garde un statut « avant » qui interdit
  au collecteur de lire un score de tour précédent ;
- la fin est prouvée par `isFinished: true`, traduite en `F=True` et
  `SC.CPS="Match terminé"` ; aucune durée théorique n'est acceptée ;
- l'état fini n'est publié que quelques secondes avant la disparition du
  match du flux : le poller de suivi (`sega_tracking`) interroge donc le
  flux en continu pendant la fenêtre de fin des sélections ouvertes ;
- aucune cote n'est inventée : seules les cotes publiées (`eventGroups`)
  sont reprises, une issue bloquée est écartée.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time

import requests

SPORT_ID = 276
SPORT_NAME = "SEGA"
SOURCE_NAME = "1xBet SEGA"
ENDPOINT = "/cyber-api/mainfeedlive/web/cyber/v3/topGames/virtual"
QUERY = ("cfView=3&count=10&fcountry=96&gr=455&lng=fr&ref=1&sport="
         + str(SPORT_ID))
HOSTS = ("1x-bet.com", "1xbet.com", "1xbet.ci", "1xbet.cm")

CACHE_SECONDS = 3.0
RETRY_SECONDS = 8.0
TIMEOUT = (2.5, 4.5)

HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0",
    "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.8",
}

_log = logging.getLogger("sega_feed")

_SCORE_TEXT = re.compile(r"^\s*(\d+)\s*[-:]\s*(\d+)\s*$")


class SegaFeedError(requests.RequestException):
    """Le flux SEGA n'a pas pu être lu."""


_LOCK = threading.RLock()
_REFRESH_LOCK = threading.Lock()
_REFRESHING = False
_SOURCE = {"index": 0}
_CACHE = {"matches": [], "at": 0.0, "updated_at": None, "stale": False,
          "errors": [], "failed_at": 0.0}


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _as_int(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number


def _as_odds(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 1 else None


def _timestamp(value):
    """Coup d'envoi en secondes (le flux peut le publier en millisecondes)."""
    number = _as_int(value)
    if number is None or number <= 0:
        return None
    if number > 10_000_000_000:
        number //= 1000
    return number


def _team(opponent):
    if not isinstance(opponent, dict):
        return "", None, ""
    name = str(opponent.get("fullName") or opponent.get("nameEng") or "").strip()
    identity = None
    image = ""
    teams = opponent.get("opps") or []
    if isinstance(teams, list) and teams and isinstance(teams[0], dict):
        identity = _as_int(teams[0].get("id"))
        image = str(teams[0].get("image") or "").strip()
    return name, identity, image


def _period_name(game, scores):
    period = str((scores or {}).get("currentPeriodName") or "").strip()
    return period or str(game.get("periodName") or "").strip()


def _score_pair(scores):
    """Score courant (S1, S2) tel que publié, sans jamais l'inventer."""
    if not isinstance(scores, dict):
        return None, None
    home = _as_int(scores.get("scoreOpp1"))
    away = _as_int(scores.get("scoreOpp2"))
    if home is not None and away is not None:
        return home, away
    detail = scores.get("fullScoreDetail")
    if isinstance(detail, dict):
        detail_home = _as_int(detail.get("scoreOpp1"))
        detail_away = _as_int(detail.get("scoreOpp2"))
        if detail_home is not None and detail_away is not None:
            return detail_home, detail_away
    match = _SCORE_TEXT.match(str(scores.get("fullScore") or ""))
    if match:
        return int(match.group(1)), int(match.group(2))
    return None, None


def _market_odds(game):
    """Cotes publiées de tous les groupes, au format de la carte maison."""
    first = []
    others = []
    seen = set()
    for group in game.get("eventGroups") or []:
        if not isinstance(group, dict):
            continue
        group_id = _as_int(group.get("groupId"))
        if group_id is None:
            continue
        for batch in group.get("events") or []:
            entries = batch if isinstance(batch, list) else [batch]
            for odd in entries:
                if not isinstance(odd, dict) or odd.get("blocked") is True:
                    continue
                type_id = _as_int(odd.get("type"))
                price = _as_odds(odd.get("cfView"))
                if type_id is None or price is None:
                    continue
                parameter = odd.get("parameter")
                if parameter in (None, ""):
                    parameter = None
                    params = odd.get("eventParams")
                    values = params.get("params") if isinstance(params, dict) else None
                    if isinstance(values, list):
                        if type_id == 731 and len(values) == 2:
                            home = _as_int(values[0])
                            away = _as_int(values[1])
                            if home is not None and away is not None:
                                parameter = home + away / 1000.0
                        elif len(values) == 1:
                            parameter = values[0]
                try:
                    parameter = float(parameter) if parameter is not None else None
                except (TypeError, ValueError):
                    parameter = None
                marker = (group_id, type_id,
                          round(parameter, 3) if parameter is not None else None)
                if marker in seen:
                    continue
                seen.add(marker)
                item = {"G": group_id, "T": type_id, "C": price}
                if parameter is not None:
                    item["P"] = parameter
                (first if group_id == 1 else others).append(item)
    first.sort(key=lambda item: item["T"])
    return first + others


def normalise(game, now=None):
    """Réécrit un match cyber SEGA dans le schéma de la carte maison."""
    if not isinstance(game, dict):
        return None
    match_id = _as_int(game.get("id"))
    if match_id is None or match_id <= 0:
        return None
    stamp = time.time() if now is None else float(now)
    home, home_id, home_image = _team(game.get("opponent1"))
    away, away_id, away_image = _team(game.get("opponent2"))
    if not home or not away:
        return None
    liga = game.get("liga") if isinstance(game.get("liga"), dict) else {}
    league = " ".join(str(liga.get("name") or liga.get("nameEng") or "").split())
    league = league or "SEGA Football"
    league_en = " ".join(str(liga.get("nameEng") or league).split())

    kickoff = _timestamp(game.get("startTs"))
    finished = game.get("isFinished") is True
    live = not bool(game.get("nonStarted"))
    # Un direct dont l'heure de coup d'envoi serait dans le futur (décalage
    # d'horloge) reste un direct : l'heure est bornée comme dans l'application.
    if kickoff is None:
        kickoff = int(stamp)
    elif live and kickoff > stamp:
        kickoff = int(stamp) - 1

    scores = game.get("scores") if isinstance(game.get("scores"), dict) else {}
    period = _period_name(game, scores)
    score_home, score_away = _score_pair(scores)

    if finished:
        sc = {"SLS": "", "I": "Match terminé", "CPS": "Match terminé"}
        if score_home is not None and score_away is not None:
            sc["FS"] = {"S1": score_home, "S2": score_away}
    elif live:
        sc = {"SLS": "", "I": period or "En cours"}
        if score_home is not None and score_away is not None:
            sc["FS"] = {"S1": score_home, "S2": score_away}
        if period:
            sc["CPS"] = period
    else:
        # Pré-match : aucun score n'est publié, le libellé empêche le
        # collecteur de lire un score résiduel.
        status = str(scores.get("info") or period or "Paris d'avant-match").strip()
        sc = {"SLS": "Début dans …", "I": status}

    return {
        "I": match_id,
        "SI": SPORT_ID,
        "O1": home,
        "O2": away,
        "O1E": str(game.get("opponent1", {}).get("nameEng") or home),
        "O2E": str(game.get("opponent2", {}).get("nameEng") or away),
        "O1I": home_id,
        "O2I": away_id,
        "O1IMG": home_image,
        "O2IMG": away_image,
        "L": league,
        "LE": league_en,
        "LI": _as_int(liga.get("id")),
        "CHIMG": str(liga.get("image") or "").strip(),
        "S": kickoff,
        "SC": sc,
        "E": _market_odds(game),
        "AE": [],
        "F": bool(finished),
        "HS": 0,
        "kind": 0,
        "REAL": False,
        "PES": False,
        "SEGA": True,
        "SEGAID": match_id,
        "SEGALIVE": bool(live and not finished),
    }


def _fetch_raw():
    """Lit le flux chez le premier hôte joignable."""
    with _LOCK:
        start = _SOURCE["index"]
    order = [start] + [index for index in range(len(HOSTS)) if index != start]
    errors = []
    for index in order:
        host = HOSTS[index]
        url = f"https://{host}{ENDPOINT}?{QUERY}"
        headers = dict(HEADERS, Referer=f"https://{host}/")
        try:
            response = requests.get(url, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as exc:
            errors.append(f"{host}: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        if response.status_code != 200:
            errors.append(f"{host}: HTTP {response.status_code}")
            continue
        try:
            body = response.json()
        except ValueError:
            errors.append(f"{host}: réponse illisible")
            continue
        if isinstance(body, dict):
            body = body.get("Value")
        if not isinstance(body, list):
            errors.append(f"{host}: réponse inattendue")
            continue
        with _LOCK:
            if index != start:
                _SOURCE["index"] = index
        return body, host, errors
    # Aucun hôte n'a répondu : le suivant sera essayé en premier.
    with _LOCK:
        _SOURCE["index"] = (_SOURCE["index"] + 1) % len(HOSTS)
    raise SegaFeedError(" | ".join(errors) or "service injoignable")


def _refresh():
    """Relit le flux entier et remplace le cache en cas de succès."""
    body, host, errors = _fetch_raw()
    stamp = time.time()
    matches = []
    seen = set()
    for game in body:
        match = normalise(game, now=stamp)
        if not match or match["I"] in seen:
            continue
        seen.add(match["I"])
        matches.append(match)
    matches.sort(key=lambda item: (item.get("S") or 0, item.get("I") or 0))
    with _LOCK:
        _CACHE.update(matches=matches, at=time.monotonic(), updated_at=utcnow(),
                      stale=False, errors=errors, failed_at=0.0)
    return matches, host


def _refresh_safe():
    global _REFRESHING
    try:
        with _REFRESH_LOCK:
            _refresh()
    except Exception:  # pragma: no cover - garde-fou, jamais bloquant
        _log.info("Rafraîchissement du flux SEGA impossible")
        with _LOCK:
            _CACHE["stale"] = True
            _CACHE["failed_at"] = time.monotonic()
    finally:
        with _LOCK:
            _REFRESHING = False


def _source_label():
    with _LOCK:
        host = HOSTS[_SOURCE["index"]]
    return f"{host} (SEGA)"


def fetch_matches(with_metadata=False):
    """Matchs SEGA en cours et à venir, prêts pour la carte maison.

    Premier appel : relecture immédiate. Ensuite, le cache court est servi et
    la relecture se fait en tâche de fond pour ne jamais ralentir l'affichage.
    """
    global _REFRESHING
    with _LOCK:
        cached = list(_CACHE["matches"])
        fresh = cached and time.monotonic() - _CACHE["at"] < CACHE_SECONDS
        busy = _REFRESHING
        cooling = (not cached
                   and _CACHE["failed_at"]
                   and time.monotonic() - _CACHE["failed_at"] < RETRY_SECONDS)
        if cooling:
            if with_metadata:
                return cached, True, _CACHE["updated_at"], "SEGA indisponible"
            return cached
        if not fresh and not busy and cached:
            _REFRESHING = True
            threading.Thread(target=_refresh_safe, name="sega-refresh",
                             daemon=True).start()
            if with_metadata:
                return (cached, _CACHE["stale"], _CACHE["updated_at"],
                        _source_label())
            return cached
    if cached:
        if with_metadata:
            with _LOCK:
                return (cached, _CACHE["stale"], _CACHE["updated_at"],
                        _source_label())
        return cached
    with _REFRESH_LOCK:
        try:
            _refresh()
        except SegaFeedError as exc:
            with _LOCK:
                _CACHE["failed_at"] = time.monotonic()
                _CACHE["errors"] = [str(exc)]
            if with_metadata:
                return [], True, None, "SEGA indisponible"
            return []
        finally:
            with _LOCK:
                _REFRESHING = False
    with _LOCK:
        matches = list(_CACHE["matches"])
        if with_metadata:
            return (matches, _CACHE["stale"], _CACHE["updated_at"],
                    _source_label())
        return matches


def fetch_fresh(with_metadata=False):
    """Relecture synchrone immédiate pour le poller de fin de match.

    Renvoie les matchs normalisés et indique si le flux a réellement répondu.
    En cas d'échec, les derniers matchs connus sont rendus avec `stale=True`
    pour ne jamais faire passer une vieille photo pour une observation neuve.
    """
    global _REFRESHING
    try:
        with _REFRESH_LOCK:
            _refresh()
        with _LOCK:
            matches = list(_CACHE["matches"])
            if with_metadata:
                return matches, False, _CACHE["updated_at"], _source_label()
            return matches
    except Exception as exc:
        _log.info("Flux SEGA indisponible : %s", type(exc).__name__)
        with _LOCK:
            matches = list(_CACHE["matches"])
            _CACHE["stale"] = True
            _CACHE["failed_at"] = time.monotonic()
            updated_at = _CACHE["updated_at"]
            _CACHE["errors"] = [str(exc)]
        if with_metadata:
            return matches, True, updated_at, "SEGA indisponible"
        return matches


def status():
    """État du cache, pour le diagnostic (aucune donnée sensible)."""
    with _LOCK:
        return {
            "matches": len(_CACHE["matches"]),
            "stale": _CACHE["stale"],
            "errors": list(_CACHE["errors"]),
            "source": HOSTS[_SOURCE["index"]],
            "updated_at": (_CACHE["updated_at"].isoformat()
                           if _CACHE["updated_at"] else None),
        }


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=2))
    else:
        rows = fetch_matches()
        print(json.dumps({
            "matches": len(rows),
            "leagues": sorted({row.get("L") for row in rows}),
            "first": rows[0] if rows else None,
            "errors": status()["errors"],
        }, ensure_ascii=False, indent=2))
