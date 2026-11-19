"""PES virtuel — flux « cyber » 888starz (sport 144).

Rôle : donner au monde PES sa propre liste de matchs, dans le même schéma de
carte que le football réel et le FIFA virtuel, pour que l'accueil, l'API et
l'application lisent les mêmes champs.

Le flux `gamesBySportByChamp/virtual` renvoie en un seul appel les sept
championnats PES, leurs matchs en cours et à venir, et les cotes de chaque
rencontre. Aucun cookie ni jeton n'est requis ; `gr` et `ref` sont en revanche
obligatoires (sans eux le service répond 400).

Principes :
- `888starz.bet` n'est pas joignable depuis Render ; `coldbet1f.com` publie
  exactement le même contenu, et passe donc en premier. La source qui a
  répondu reste prioritaire au chargement suivant ;
- aucune cote n'est inventée : seules les cotes publiées sont reprises, et
  une issue verrouillée par le bookmaker est écartée ;
- tous les groupes cotés sont lus, pas seulement le 1X2 : le catalogue
  `MARKET_CATALOGUE` nomme chaque (groupe, type) avec le libellé officiel du
  site, et `market_selections` fournit au coupon des sélections prêtes à jouer ;
- un match n'est marqué en cours qu'une fois son coup d'envoi passé ; le
  score n'est lu qu'à partir de ce moment, jamais avant ;
- la fin d'un match n'est jamais déduite : le flux retire les rencontres
  terminées, il ne fournit pas de marqueur de fin fiable ;
- rafraîchissement par péremption courte (le flux est vivant), en tâche de
  fond dès qu'une liste est déjà affichée.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time

import requests

SPORT_ID = 144
SPORT_NAME = "PES"
ENDPOINT = "/cyber-api/mainfeedlive/web/cyber/v3/gamesBySportByChamp/virtual"
# L'ordre des paramètres compte : `gr` doit précéder `lng`, sinon le service
# répond 400 InvalidQueryParametersException. On écrit donc l'URL à la main.
QUERY = "cfView=3&fcountry=96&gr={gr}&lng=fr&ref={ref}&sport=" + str(SPORT_ID)

# (base, gr, ref) : les deux sites servent le même catalogue cyber.
SOURCES = (
    ("https://coldbet1f.com", "2178", "421"),
    ("https://888starz.bet", "2839", "233"),
)

CACHE_SECONDS = 10.0   # le flux est vivant : relecture très fréquente
RETRY_SECONDS = 20.0   # après un échec total, on laisse souffler le service
TIMEOUT = (3.5, 8.0)

LOGO_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.8",
}

_log = logging.getLogger("pes_feed")

# Marchés PES : le groupe 1 porte le 1X2, ses types 1/2/3 sont les issues.
ONE_X_TWO = {1: "1", 2: "X", 3: "2"}

# L'API ne nomme rien : elle ne publie que (groupe, type, ligne, cote). Ce
# catalogue est la correspondance relevée sur les libellés officiels du site
# (CMS bets_model_full_*) et vérifiée à l'écran, groupe par groupe. Chaque
# entrée donne la famille maison, le nom du marché, le gabarit de la sélection
# et le côté canonique (celui que le suivi sait régler).
MARKET_CATALOGUE = {
    (1, 1): ("1x2", "1X2", "{home}", "1"),
    (1, 2): ("1x2", "1X2", "Match nul", "X"),
    (1, 3): ("1x2", "1X2", "{away}", "2"),
    (8, 4): ("double_chance", "Double chance", "{home} ou nul", "1x"),
    (8, 5): ("double_chance", "Double chance", "{home} ou {away}", "12"),
    (8, 6): ("double_chance", "Double chance", "Nul ou {away}", "x2"),
    (17, 9): ("total", "Total de buts", "Plus de {line} buts", "over"),
    (17, 10): ("total", "Total de buts", "Moins de {line} buts", "under"),
    (15, 11): ("team1_total", "Total {home}", "Plus de {line} buts — {home}", "over"),
    (15, 12): ("team1_total", "Total {home}", "Moins de {line} buts — {home}", "under"),
    (62, 13): ("team2_total", "Total {away}", "Plus de {line} buts — {away}", "over"),
    (62, 14): ("team2_total", "Total {away}", "Moins de {line} buts — {away}", "under"),
    (19, 180): ("btts", "Les deux équipes marquent", "Oui", "yes"),
    (19, 181): ("btts", "Les deux équipes marquent", "Non", "no"),
    (19, 11273): ("each_team", "Chaque équipe marque N buts ou plus",
                  "{line} buts ou plus par équipe — Oui", "yes"),
    (19, 11274): ("each_team", "Chaque équipe marque N buts ou plus",
                  "{line} buts ou plus par équipe — Non", "no"),
    (2, 7): ("handicap", "Handicap", "{home} ({line})", "home"),
    (2, 8): ("handicap", "Handicap", "{away} ({line})", "away"),
    (14, 182): ("parity", "Total pair", "Pair", "pair"),
    (14, 183): ("parity", "Total pair", "Impair", "impair"),
    (136, 731): ("correct_score", "Score exact", "{score}", "score"),
    (32, 478): ("both_halves_goal", "Buts dans les deux mi-temps", "Oui", "yes"),
    (32, 479): ("both_halves_goal", "Buts dans les deux mi-temps", "Non", "no"),
    (43, 504): ("team1_half_win", "{home} gagne au moins une mi-temps", "Oui", "yes"),
    (43, 505): ("team1_half_win", "{home} gagne au moins une mi-temps", "Non", "no"),
    (44, 506): ("team2_half_win", "{away} gagne au moins une mi-temps", "Oui", "yes"),
    (44, 507): ("team2_half_win", "{away} gagne au moins une mi-temps", "Non", "no"),
    (10037, 486): ("team1_score_halves", "{home} marque dans les deux mi-temps",
                   "Oui", "yes"),
    (10037, 487): ("team1_score_halves", "{home} marque dans les deux mi-temps",
                   "Non", "no"),
    (10038, 488): ("team2_score_halves", "{away} marque dans les deux mi-temps",
                   "Oui", "yes"),
    (10038, 489): ("team2_score_halves", "{away} marque dans les deux mi-temps",
                   "Non", "no"),
    (10046, 508): ("team1_both_halves_win", "{home} gagne les deux mi-temps",
                   "Oui", "yes"),
    (10046, 509): ("team1_both_halves_win", "{home} gagne les deux mi-temps",
                   "Non", "no"),
    (10047, 510): ("team2_both_halves_win", "{away} gagne les deux mi-temps",
                   "Oui", "yes"),
    (10047, 511): ("team2_both_halves_win", "{away} gagne les deux mi-temps",
                   "Non", "no"),
    (776, 1422): ("penalty_shootout", "Séance de tirs au but",
                  "{home} marque son {n} penalty — Oui", "yes"),
    (776, 1423): ("penalty_shootout", "Séance de tirs au but",
                  "{home} marque son {n} penalty — Non", "no"),
    (776, 1424): ("penalty_shootout", "Séance de tirs au but",
                  "{away} marque son {n} penalty — Oui", "yes"),
    (776, 1425): ("penalty_shootout", "Séance de tirs au but",
                  "{away} marque son {n} penalty — Non", "no"),
}

# Une cote à peine supérieure à 1 n'apporte rien au coupon : le bookmaker y
# voit une quasi-certitude, pas une sélection.
MIN_PLAYABLE_ODDS = 1.10


def _line_text(value, signed=False):
    """Ligne telle que le bookmaker la publie (2.5, +1.5, -1.5)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    rounded = round(number, 2)
    text = str(int(round(rounded))) if abs(rounded - round(rounded)) < 1e-9 else f"{rounded:g}"
    return f"+{text}" if signed and rounded > 0 else text


def _score_text(parameter):
    """Score exact encodé par le flux : 3.004 = 3-4 (domicile.extérieur)."""
    try:
        packed = float(parameter)
    except (TypeError, ValueError):
        return "—"
    home = int(packed)
    away = int(round((packed - home) * 1000))
    return f"{home}-{away}"


def _ordinal(value):
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return str(value or "")
    return "1er" if number == 1 else f"{number}e"


class PesFeedError(requests.RequestException):
    """Le flux PES n'a pas pu être lu."""


_LOCK = threading.Lock()
_REFRESHING = False
_SOURCE = {"index": 0}
_CACHE = {"matches": [], "at": 0.0, "updated_at": None, "stale": False,
          "errors": [], "failed_at": 0.0}


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_odds(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 1 else None


def _image_file(value):
    """Nom de fichier du logo, quel que soit le contenant renvoyé."""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("File") or value.get("F") or value.get("Name") or ""
    if not isinstance(value, str):
        return ""
    filename = value.strip().replace("\\", "/").rsplit("/", 1)[-1]
    return filename if LOGO_FILE.fullmatch(filename) else ""


def _get():
    """Lit le flux chez la première source joignable.

    La source qui a répondu au chargement précédent est essayée d'abord ; les
    autres servent de repli. Un refus, une erreur HTTP ou une réponse
    illisible fait passer à la suivante, et le détail de chaque échec est
    remonté pour le diagnostic.
    """
    with _LOCK:
        start = _SOURCE["index"]
    order = [start] + [index for index in range(len(SOURCES)) if index != start]
    errors = []
    for index in order:
        base, gr, ref = SOURCES[index]
        url = base + ENDPOINT + "?" + QUERY.format(gr=gr, ref=ref)
        headers = dict(HEADERS, Referer=base + "/")
        try:
            response = requests.get(url, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as exc:
            errors.append(f"{base}: {exc}")
            continue
        if response.status_code != 200:
            errors.append(f"{base}: HTTP {response.status_code}")
            continue
        try:
            body = response.json()
        except ValueError:
            errors.append(f"{base}: réponse illisible")
            continue
        if not isinstance(body, dict):
            errors.append(f"{base}: réponse inattendue")
            continue
        with _LOCK:
            if index != start:
                _SOURCE["index"] = index
        return body
    raise PesFeedError(" | ".join(errors) or "service injoignable")


def _team(opponent):
    """Nom, identifiant et logo d'un adversaire du flux cyber."""
    if not isinstance(opponent, dict):
        return "", None, ""
    name = str(opponent.get("fullName") or opponent.get("nameEng") or "").strip()
    identity = None
    image = ""
    teams = opponent.get("opps") or []
    if isinstance(teams, list) and teams and isinstance(teams[0], dict):
        identity = _as_int(teams[0].get("id"))
        image = _image_file(teams[0].get("image"))
    return name, identity, image


def _market_odds(game):
    """Toutes les cotes publiées, dans le format de groupe attendu par la carte.

    Le 1X2 reste en tête (les afficheurs historiques lisent les trois premières
    entrées) ; les autres groupes suivent dans l'ordre du flux. Une issue
    verrouillée ou sans prix exploitable est écartée, et un groupe répété par
    le flux (deux blocs de tirs au but) n'est pas dupliqué.
    """
    first = []
    others = []
    seen = set()
    for group in game.get("eventGroups") or []:
        if not isinstance(group, dict):
            continue
        group_id = _as_int(group.get("groupId"))
        if group_id is None:
            continue
        for column in group.get("events") or []:
            parent = column.get("parameter") if isinstance(column, dict) else None
            entries = column if isinstance(column, list) else [column]
            for event in entries:
                if not isinstance(event, dict) or event.get("blocked") is True:
                    continue
                type_id = _as_int(event.get("type"))
                price = _as_odds(event.get("cf"))
                if type_id is None or price is None:
                    continue
                parameter = event.get("parameter", parent)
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


def _score(game):
    """Score courant, uniquement pour un match dont le coup d'envoi est passé."""
    scores = game.get("scores") if isinstance(game.get("scores"), dict) else {}
    home = _as_int(scores.get("scoreOpp1"))
    away = _as_int(scores.get("scoreOpp2"))
    if home is None or away is None:
        return {}
    return {"FS": {"S1": home, "S2": away}}


def normalise(game, liga, now=None):
    """Réécrit un match cyber PES dans le schéma de la carte maison."""
    if not isinstance(game, dict):
        return None
    match_id = _as_int(game.get("id"))
    kickoff = _as_int(game.get("startTs"))
    if match_id is None or kickoff is None:
        return None
    home, home_id, home_image = _team(game.get("opponent1"))
    away, away_id, away_image = _team(game.get("opponent2"))
    if not home or not away:
        return None
    if home.casefold() == away.casefold():
        # Le mode Penalty nomme ses camps par série (« Team Neymar ») dans le
        # nom localisé : seul le nom anglais distingue les deux adversaires.
        home_en, _, _ = _team({"fullName": game.get("opponent1", {}).get("nameEng")})
        away_en, _, _ = _team({"fullName": game.get("opponent2", {}).get("nameEng")})
        if home_en and away_en and home_en.casefold() != away_en.casefold():
            home, away = home_en, away_en
    liga = liga if isinstance(liga, dict) else {}
    league = " ".join(str(liga.get("name") or liga.get("nameEng") or "").split()) or "PES"
    league_en = " ".join(str(liga.get("nameEng") or league).split())
    stamp = now if now is not None else time.time()
    started = kickoff <= stamp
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
        "CHIMG": _image_file(liga.get("image")),
        "S": kickoff,
        "SC": _score(game) if started else {},
        # Le score n'est publié qu'en FS : les périodes ne sont pas détaillées.
        "E": _market_odds(game),
        "AE": [],
        "F": False,
        "HS": 0,
        "kind": 0,
        "REAL": False,
        "PES": True,
    }


def market_selections(match):
    """Sélections cotées d'une carte PES, nommées et prêtes pour un coupon.

    Chaque entrée porte sa famille, son marché, sa sélection lisible, sa ligne
    et le côté canonique que le suivi sait régler. Une sélection absente du
    catalogue n'est pas inventée : elle est simplement ignorée.
    """
    home = str(match.get("O1") or "Domicile")
    away = str(match.get("O2") or "Extérieur")
    rows = []
    seen = set()
    for entry in match.get("E") or []:
        if not isinstance(entry, dict):
            continue
        group_id = _as_int(entry.get("G"))
        type_id = _as_int(entry.get("T"))
        info = MARKET_CATALOGUE.get((group_id, type_id))
        if not info:
            continue
        price = _as_odds(entry.get("C"))
        if price is None:
            continue
        family, market, template, side = info
        line = entry.get("P")
        try:
            line = float(line) if line is not None else None
        except (TypeError, ValueError):
            line = None
        marker = (group_id, type_id,
                  round(line, 3) if line is not None else None)
        if marker in seen:
            continue
        seen.add(marker)
        score = _score_text(line) if family == "correct_score" else ""
        values = {
            "home": home, "away": away,
            "line": _line_text(line, signed=(family == "handicap")),
            "n": _ordinal(line),
            "score": score,
        }
        rows.append({
            "family": family,
            "market": market.format(**values),
            "selection": template.format(**values),
            "side": score or side,
            "line": line,
            "G": group_id,
            "T": type_id,
            "C": price,
        })
    return rows


def best_selection(match, families=None, min_odds=MIN_PLAYABLE_ODDS):
    """Favori du bookmaker dans les familles demandées (cote la plus basse).

    Sans modèle, la seule information publiée est le prix : la sélection la
    moins chère est celle que le bookmaker juge la plus probable. Les autres
    sélections restent disponibles pour un moteur qui, lui, choisira.
    """
    candidates = [
        row for row in market_selections(match)
        if (families is None or row["family"] in families)
        and row["C"] >= min_odds
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda row: (row["C"], row["G"], row["T"],
                                            row["line"] or 0.0))


def _refresh():
    """Relit le flux entier (les sept championnats arrivent ensemble)."""
    body = _get()
    champs = body.get("champs")
    if not isinstance(champs, list):
        raise PesFeedError("réponse sans liste de championnats")
    stamp = time.time()
    matches = []
    seen = set()
    errors = []
    for champ in champs:
        if not isinstance(champ, dict):
            continue
        liga = champ.get("liga") if isinstance(champ.get("liga"), dict) else {}
        games = champ.get("games")
        if not isinstance(games, list):
            errors.append(f"{liga.get('name') or liga.get('id')}: liste de matchs absente")
            continue
        for game in games:
            match = normalise(game, liga, now=stamp)
            if not match or match["I"] in seen:
                continue
            seen.add(match["I"])
            matches.append(match)
    matches.sort(key=lambda item: (item.get("S") or 0, item.get("L") or ""))
    with _LOCK:
        previous = _CACHE["matches"]
        if matches or not previous:
            _CACHE.update(matches=matches, stale=False if matches else bool(errors))
        else:
            _CACHE["stale"] = True
        _CACHE.update(at=time.monotonic(), updated_at=utcnow(), errors=errors,
                      failed_at=(time.monotonic() if not matches else 0.0))


def _refresh_safe():
    global _REFRESHING
    try:
        _refresh()
    except Exception:  # pragma: no cover - garde-fou, jamais bloquant
        _log.exception("Rafraîchissement du flux PES impossible")
    finally:
        with _LOCK:
            _REFRESHING = False


def fetch_matches(with_metadata=False):
    """Matchs PES en cours et à venir, prêts pour la carte maison.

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
                return cached, True, _CACHE["updated_at"], "PES indisponible"
            return cached
        if not fresh and not busy:
            _REFRESHING = True
            if cached:
                threading.Thread(target=_refresh_safe, name="pes-refresh",
                                 daemon=True).start()
                if with_metadata:
                    # Le verrou est déjà tenu par ce thread : le reprendre ici
                    # bloquait définitivement toute la route PES.
                    return (cached, _CACHE["stale"], _CACHE["updated_at"],
                            f"{SOURCES[_SOURCE['index']][0]} (PES)")
                return cached
    if cached:
        if with_metadata:
            with _LOCK:
                return (cached, _CACHE["stale"], _CACHE["updated_at"],
                        f"{SOURCES[_SOURCE['index']][0]} (PES)")
        return cached
    _refresh_safe()
    with _LOCK:
        matches = list(_CACHE["matches"])
        if with_metadata:
            return (matches, _CACHE["stale"], _CACHE["updated_at"],
                    f"{SOURCES[_SOURCE['index']][0]} (PES)")
        return matches


def odds_1x2(match):
    """Cotes 1/X/2 d'une carte PES, sous la forme {« 1 »: cote, …}."""
    return {entry.get("T"): entry.get("C")
            for entry in match.get("E") or []
            if isinstance(entry, dict) and entry.get("T") in (1, 2, 3)}


def status():
    """État du cache, pour le diagnostic (aucune donnée sensible)."""
    with _LOCK:
        return {
            "matches": len(_CACHE["matches"]),
            "stale": _CACHE["stale"],
            "errors": list(_CACHE["errors"]),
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
