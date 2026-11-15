"""Football réel (sport 1) de la plateforme 1xPlatform, au format de la carte.

Le flux virtuel FIFA (`sports=85`) reste servi par `fifa1.fetch_live_matches`.
Ici on lit `main-live-feed` / `main-line-feed` en `selectedMs=1.1,2.1,10.1` et
on réécrit chaque match dans le schéma compact déjà consommé par le site et
l'application : `I, SI, O1, O2, O1E, O1I, O1IMG, LI, CHIMG, L, LE, S, SC, E`.
La carte n'a donc rien à changer pour afficher ce monde-ci.

Règles de statut, identiques à VERITAS :
- un match n'est « en cours » que si le flux documente une période de jeu ou un
  score ; une heure de coup d'envoi dépassée ne prouve rien ;
- aucun score n'est inventé : absent du flux, il reste absent (`SC` vide) et la
  carte affiche `–` ;
- la fin de match n'est jamais déduite ici : ce flux ne sert que le direct et
  les matchs à venir.
"""

import datetime as dt
import threading
import time
import urllib.parse

import requests

# 888starz est le propriétaire historique du groupe 2839 ; coldbet1f sert de
# repli avec ses propres `gr`/`ref` (mêmes identifiants de match).
SOURCES = (
    ("https://888starz.bet", "2839", "233"),
    ("https://coldbet1f.com", "2178", "421"),
)

SPORT_ID = 1
LIVE_PATH = "/service-api/main-live-feed/v3/games1x2"
LINE_PATH = "/service-api/main-line-feed/v3/games1x2"
MARKETS = "1.1,2.1,10.1"
CACHE_SECONDS = 10.0
TIMEOUT = (4, 12)

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0 Mobile Safari/537.36"
    ),
    "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.8",
    "Referer": "https://888starz.bet/",
}

LOGO_RELAY = "https://logo-shield-buddy.lovable.app/api/logo"

_LOCK = threading.Lock()
_CACHE = {"matches": None, "at": 0.0, "source": "", "stale": False, "updated_at": None}


class RealFeedError(requests.RequestException):
    """Le flux du football réel n'a pas pu être lu."""


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def feed_url(host, path, group, ref, count=40):
    params = {
        "cfView": "3",
        "count": str(count),
        "fcountry": "96",
        "gr": group,
        "grMode": "4",
        "lng": "fr",
        "ref": ref,
        "selectedMs": MARKETS,
    }
    return f"{host}{path}?{urllib.parse.urlencode(params)}"


def _logo(kind, image_id=None, image_file=None, name="", size="small"):
    """URL du relais de logos déjà utilisé par le site et l'application."""
    params = {"id": image_id or "", "img": image_file or "", "name": name or ""}
    if kind == "team":
        params["size"] = size
    if not any(str(value or "").strip() for value in params.values()):
        return ""
    return f"{LOGO_RELAY}/{kind}?{urllib.parse.urlencode(params)}"


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 1 else None


def _opponent(opponent):
    """Nom, identifiant et logo d'un camp, du plus lisible au plus technique."""
    if not isinstance(opponent, dict):
        return {"name": "–", "name_en": "", "id": "", "image": ""}
    name = str(opponent.get("fullName") or opponent.get("fullNameEng") or "").strip()
    name_en = str(opponent.get("fullNameEng") or "").strip()
    logo_id = ""
    image = ""
    teams = opponent.get("opps")
    if isinstance(teams, list):
        for team in teams:
            if not isinstance(team, dict):
                continue
            logo_id = logo_id or str(team.get("id") or "").strip()
            image = image or str(team.get("image") or "").strip()
            if not name:
                name = str(team.get("name") or "").strip()
    return {"name": name or name_en or "–", "name_en": name_en, "id": logo_id, "image": image}


def _competition(game):
    liga = game.get("liga") if isinstance(game.get("liga"), dict) else {}
    name = str(liga.get("name") or liga.get("nameEng") or liga.get("countryName") or "").strip()
    name_en = str(liga.get("nameEng") or "").strip()
    country_image = str(liga.get("countryImage") or "").strip()
    return {
        "name": name or "Football",
        "name_en": name_en,
        "id": str(liga.get("id") or "").strip(),
        "image": country_image,
    }


def _score_pair(scores):
    """Score complet documenté, `(None, None)` sinon. Un zéro n'est jamais inventé."""
    home = _as_int(scores.get("scoreOpp1"))
    away = _as_int(scores.get("scoreOpp2"))
    if home is None or away is None:
        full = str(scores.get("fullScore") or "").strip()
        left, _, right = full.partition("-")
        if left or right:
            home, away = _as_int(left), _as_int(right)
    if home is None or away is None:
        return None
    return home, away


def _live_label(scores, has_score):
    """Phase de jeu reconnue par VERITAS, ou chaîne vide si le match n'a pas commencé."""
    period = _as_int(scores.get("currentPeriod"))
    if period is not None and period >= 2:
        return "2eme mi temps"
    if period is not None and period >= 1:
        return "1ere mi temps"
    return "1ere mi temps" if has_score else ""


def _odds(game):
    """Cotes 1/X/2 du groupe 1, dans la forme déjà lue par la carte (`E`)."""
    odds = {}
    groups = game.get("eventGroups")
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict) or _as_int(group.get("groupId")) != 1:
            continue
        for event in group.get("events") or []:
            entries = event if isinstance(event, list) else [event]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                quote_type = _as_int(entry.get("type"))
                price = _as_float(entry.get("cf"))
                if quote_type in (1, 2, 3) and price is not None:
                    odds[quote_type] = price
    return [{"G": 1, "T": quote_type, "C": odds[quote_type]} for quote_type in (1, 2, 3)
            if quote_type in odds]


def _start_seconds(game):
    seconds = _as_int(game.get("startTs"))
    return seconds if seconds and seconds > 0 else None


def normalise(game, live):
    """Réécrit un match 1xPlatform dans le schéma de la carte existante."""
    if not isinstance(game, dict):
        return None
    sport = game.get("sport") if isinstance(game.get("sport"), dict) else {}
    if _as_int(sport.get("id")) not in (None, SPORT_ID):
        return None
    match_id = _as_int(game.get("id"))
    if match_id is None:
        return None
    scores = game.get("scores") if isinstance(game.get("scores"), dict) else {}
    pair = _score_pair(scores)
    label = _live_label(scores, pair is not None) if live else ""
    if not live and pair is not None:
        # La ligne publie parfois un score pour un match déjà lancé : on le
        # garde, mais la phase reste inconnue tant que le direct ne l'a pas dit.
        pair = None
    home = _opponent(game.get("opponent1"))
    away = _opponent(game.get("opponent2"))
    competition = _competition(game)

    sc = {}
    if label:
        sc["CPS"] = label
    if pair is not None:
        sc["FS"] = {"S1": pair[0], "S2": pair[1]}

    return {
        "I": match_id,
        "SI": SPORT_ID,
        "O1": home["name"],
        "O2": away["name"],
        "O1E": home["name_en"] or home["name"],
        "O2E": away["name_en"] or away["name"],
        "O1I": home["id"],
        "O2I": away["id"],
        "O1IMG": _logo("team", home["id"], home["image"], home["name"]),
        "O2IMG": _logo("team", away["id"], away["image"], away["name"]),
        "L": competition["name"],
        "LE": competition["name_en"],
        "LI": competition["id"],
        "CHIMG": _logo("championship", competition["id"], competition["image"], competition["name"]),
        "S": _start_seconds(game),
        "SC": sc,
        "E": _odds(game),
        "F": False,
        "HS": 0,
        "kind": 1 if live else 3,
        "REAL": True,
    }


def _payload(response):
    if response.status_code != 200:
        raise RealFeedError(f"HTTP {response.status_code}")
    body = response.json()
    games = body.get("Value") if isinstance(body, dict) else body
    if not isinstance(games, list):
        raise RealFeedError("payload sans liste de matchs (Value)")
    return games


def _download():
    """Direct + matchs à venir, fusionnés sans doublon. Le direct est obligatoire."""
    errors = []
    for host, group, ref in SOURCES:
        session = requests.Session()
        session.headers.update(HEADERS)
        try:
            live_games = _payload(session.get(feed_url(host, LIVE_PATH, group, ref),
                                               timeout=TIMEOUT))
        except (requests.RequestException, ValueError) as exc:
            errors.append(f"{urllib.parse.urlparse(host).hostname}: {exc}")
            continue
        line_games = []
        try:
            line_games = _payload(session.get(feed_url(host, LINE_PATH, group, ref),
                                              timeout=TIMEOUT))
        except (requests.RequestException, ValueError):
            line_games = []
        matches = {}
        for game in live_games:
            match = normalise(game, live=True)
            if match:
                matches[match["I"]] = match
        for game in line_games:
            match = normalise(game, live=False)
            if match and match["I"] not in matches:
                matches[match["I"]] = match
        ordered = sorted(
            matches.values(),
            key=lambda item: (0 if item.get("SC", {}).get("CPS") else 1, item.get("S") or 0),
        )
        return ordered, f"1xPlatform · {urllib.parse.urlparse(host).hostname}"
    raise RealFeedError("flux football réel injoignable : " + " | ".join(errors))


def _response(with_metadata):
    with _LOCK:
        matches = _CACHE["matches"]
        metadata = (_CACHE["stale"], _CACHE["updated_at"], _CACHE["source"])
    return (matches, *metadata) if with_metadata else matches


def fetch_real_matches(with_metadata=False):
    """Matchs de football réel prêts pour la carte, avec repli sur le dernier état."""
    with _LOCK:
        fresh = (_CACHE["matches"] is not None
                 and time.monotonic() - _CACHE["at"] < CACHE_SECONDS)
        has_previous = _CACHE["matches"] is not None
    if fresh:
        return _response(with_metadata)

    try:
        matches, source = _download()
    except (RealFeedError, ValueError) as exc:
        if has_previous:
            with _LOCK:
                _CACHE["stale"] = True
            return _response(with_metadata)
        raise RealFeedError(str(exc)) from exc

    with _LOCK:
        _CACHE.update(matches=matches, at=time.monotonic(), source=source,
                      stale=False, updated_at=utcnow())
    return _response(with_metadata)
