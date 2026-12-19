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
import re
import threading
import time
import unicodedata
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
# La fiche complète d'un match : toutes les lignes de chaque marché, là où
# `games1x2` n'en publie qu'une seule (la ligne centrale).
GAME_EVENTS_PATHS = {
    True: "/service-api/main-live-feed/v3/gameEvents",
    False: "/service-api/main-line-feed/v3/gameEvents",
}
LADDER_COUNT = 500
LADDER_SECONDS = 20.0
# Marchés que le générateur de code sait convertir ; les identifiants de
# groupe viennent du flux 1xPlatform (1x2, handicap, double chance, totaux
# d'équipe, total, les deux marquent, totale et handicap quart).
MARKET_GROUPS = frozenset({1, 2, 8, 15, 17, 19, 62, 99, 2854})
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

LOGO_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

_LOCK = threading.Lock()
_CACHE = {"matches": None, "games": {}, "at": 0.0, "source": "", "stale": False,
          "updated_at": None, "source_spec": None}
_REFRESHING = False
_LADDER_LOCK = threading.Lock()
_LADDER: dict = {}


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


def _logo_file(image):
    """Nom de fichier seul, comme le flux virtuel le publie (ex. `254513.png`).

    Le site et l'application construisent eux-mêmes l'URL du relais à partir
    de ce nom (même flux que les matchs virtuels) ; y mettre une URL complète
    les empêcherait de retrouver l'écusson.
    """
    filename = str(image or "").strip().replace("\\", "/").rsplit("/", 1)[-1]
    return filename if LOGO_FILE.fullmatch(filename) else ""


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


def _all_market_odds(game):
    """Préserve les cotes groupées (marché, issue et ligne) du flux réel."""
    output = []
    groups = game.get("eventGroups")
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        group_id = _as_int(group.get("groupId"))
        if group_id is None:
            continue
        for event in group.get("events") or []:
            parent_parameter = event.get("parameter") if isinstance(event, dict) else None
            entries = event if isinstance(event, list) else [event]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                quote_type = _as_int(entry.get("type"))
                price = _as_float(entry.get("cf"))
                if quote_type is None or price is None or price <= 1:
                    continue
                parameter = entry.get("parameter", parent_parameter)
                try:
                    parameter = float(parameter or 0)
                except (TypeError, ValueError):
                    parameter = 0.0
                output.append({"G": group_id, "T": quote_type, "P": parameter, "C": price})
    return output


def _start_seconds(game):
    seconds = _as_int(game.get("startTs"))
    return seconds if seconds and seconds > 0 else None


def _minute(scores):
    """Minute de jeu documentée par le chronomètre du flux, sinon `None`."""
    timer = scores.get("timer") if isinstance(scores.get("timer"), dict) else {}
    seconds = _as_int(timer.get("timeSec"))
    if seconds is None or seconds <= 0:
        return None
    return min(seconds // 60, 120)


def _halves(scores):
    """Score de chaque mi-temps, seulement quand les deux camps sont chiffrés.

    Le flux omet `scoreOpp1` quand la valeur vaut zéro : la chaîne
    `periodScoresStr` (« 0-0,0-1 ») est la seule source complète.
    """
    rows = []
    text = str(scores.get("periodScoresStr") or "").strip()
    for index, segment in enumerate(part.strip() for part in text.split(",")):
        if not segment or index > 1:
            continue
        left, _, right = segment.partition("-")
        home, away = _as_int(left), _as_int(right)
        if home is None or away is None:
            continue
        rows.append({
            "name": "1ère mi-temps" if index == 0 else "2ème mi-temps",
            "s1": home,
            "s2": away,
        })
    if rows:
        return rows
    periods = scores.get("periodScores")
    for period in periods if isinstance(periods, list) else []:
        if not isinstance(period, dict):
            continue
        number = _as_int(period.get("period"))
        home = _as_int(period.get("scoreOpp1"))
        away = _as_int(period.get("scoreOpp2"))
        if number not in (1, 2) or home is None or away is None:
            continue
        rows.append({
            "name": "1ère mi-temps" if number == 1 else "2ème mi-temps",
            "s1": home,
            "s2": away,
        })
    return rows


def _statistics(scores):
    """Lignes de statistiques nommées par le flux (possession, tirs, cartons…)."""
    table = scores.get("tabloStats") if isinstance(scores.get("tabloStats"), dict) else {}
    rows = []
    for row in table.get("0") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        home = str(row.get("s1") or "").strip()
        away = str(row.get("s2") or "").strip()
        if name and (home or away):
            rows.append({"name": name, "s1": home, "s2": away})
    return rows


def _detail(game, live):
    """Fiche du match : chronomètre, mi-temps, statistiques et contexte."""
    scores = game.get("scores") if isinstance(game.get("scores"), dict) else {}
    info = game.get("matchInfo") if isinstance(game.get("matchInfo"), dict) else {}
    phase = str(scores.get("currentPeriodName") or "").strip()
    if not phase and live:
        pair = _score_pair(scores)
        phase = _live_label(scores, pair is not None)
    return {
        "minute": _minute(scores) if live else None,
        "phase": phase,
        "halves": _halves(scores),
        "stats": _statistics(scores),
        "stage": str(info.get("tournamentStage") or "").strip(),
        "stadium": str(info.get("location") or "").strip(),
        "city": str(info.get("locationCity") or "").strip(),
        "country": str(info.get("locationCountry") or "").strip(),
        "weather": str(info.get("weatherDescription") or "").strip(),
        "temperature": str(info.get("temperature") or "").strip(),
        "wind": str(info.get("weatherWindDescription") or "").strip(),
        "humidity": str(info.get("weatherHumidity") or "").strip(),
        "pressure": str(info.get("weatherPressure") or "").strip(),
    }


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
        "O1IMG": _logo_file(home["image"]),
        "O2IMG": _logo_file(away["image"]),
        "L": competition["name"],
        "LE": competition["name_en"],
        "LI": competition["id"],
        "CHIMG": _logo_file(competition["image"]),
        "S": _start_seconds(game),
        "SC": sc,
        "E": _odds(game),
        "AE": _all_market_odds(game),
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


def _name_key(value):
    """Nom comparable : sans accents, sans casse, espaces normalisés."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    return " ".join(text.casefold().split())


def ladder_prices(groups):
    """``{(Type, Param): cote}`` des marchés que le code coupon sait convertir.

    Les types sont uniques d'un groupe à l'autre dans la fiche d'un match :
    ``(T, P)`` suffit donc à retrouver la ligne exacte choisie.
    """
    prices = {}
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        if _as_int(group.get("groupId")) not in MARKET_GROUPS:
            continue
        for event in group.get("events") or []:
            parent = event.get("parameter") if isinstance(event, dict) else None
            for entry in (event if isinstance(event, list) else [event]):
                if not isinstance(entry, dict):
                    continue
                type_id = _as_int(entry.get("type"))
                price = _as_float(entry.get("cf"))
                if type_id is None or price is None or price <= 1:
                    continue
                try:
                    param = float(entry.get("parameter", parent) or 0)
                except (TypeError, ValueError):
                    param = 0.0
                prices[(type_id, param)] = price
    return prices


def fetch_real_ladder(match_id, live=None):
    """Toutes les lignes d'un match réel, ou ``{}`` si elles ne sont plus publiées.

    `games1x2` n'expose que la ligne centrale de chaque marché et retire le
    match une vingtaine de minutes avant le coup d'envoi ; `gameEvents` garde
    la fiche complète (lignes quart comprises) tant que le match est coté.
    Le direct et le pré-match ont deux identifiants distincts : l'appelant
    fournit le bon ``match_id`` (voir ``find_live_match``).
    """
    wanted = _as_int(match_id)
    if wanted is None:
        return {}
    if live is None:
        try:
            matches = fetch_real_matches()
        except RealFeedError:
            return {}
        match = next((item for item in matches if item.get("I") == wanted), None)
        if match is None:
            return {}
        live = bool(match.get("SC", {}).get("CPS"))
    with _LOCK:
        spec = _CACHE.get("source_spec")
    if not spec:
        return {}
    host, group, ref = spec
    key = (host, wanted, bool(live))
    with _LADDER_LOCK:
        cached = _LADDER.get(key)
        if cached and time.monotonic() - cached["at"] < LADDER_SECONDS:
            return dict(cached["rows"])
    params = {
        "cfView": "3",
        "countEvents": str(LADDER_COUNT),
        "fcountry": "96",
        "gameId": str(wanted),
        "gr": group,
        "grMode": "4",
        "lng": "fr",
        "ref": ref,
    }
    url = f"{host}{GAME_EVENTS_PATHS[bool(live)]}?{urllib.parse.urlencode(params)}"
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        response = session.get(url, timeout=TIMEOUT)
        body = response.json() if response.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return {}
    rows = ladder_prices((body or {}).get("eventGroups")) if isinstance(body, dict) else {}
    with _LADDER_LOCK:
        _LADDER[key] = {"rows": rows, "at": time.monotonic()}
    return dict(rows)


def find_live_match(home, away):
    """Identifiant du match en direct qui porte ces deux équipes, sinon ``None``.

    Un match qui commence change d'identifiant dans le flux : le code coupon
    construit sur le pré-match ne le retrouve plus. Les noms d'équipes, eux,
    ne changent pas.
    """
    left, right = _name_key(home), _name_key(away)
    if not left or not right:
        return None
    try:
        matches = fetch_real_matches()
    except RealFeedError:
        return None
    for match in matches:
        if not match.get("SC", {}).get("CPS"):
            continue
        names = (_name_key(match.get("O1")), _name_key(match.get("O2")))
        english = (_name_key(match.get("O1E")), _name_key(match.get("O2E")))
        if (left, right) in (names, english):
            return match.get("I")
    return None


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
        games = {}
        for game in live_games:
            match = normalise(game, live=True)
            if match:
                matches[match["I"]] = match
                games[match["I"]] = game
        for game in line_games:
            match = normalise(game, live=False)
            if match and match["I"] not in matches:
                matches[match["I"]] = match
                games[match["I"]] = game
        ordered = sorted(
            matches.values(),
            key=lambda item: (0 if item.get("SC", {}).get("CPS") else 1, item.get("S") or 0),
        )
        return ordered, games, f"1xPlatform · {urllib.parse.urlparse(host).hostname}", (host, group, ref)
    raise RealFeedError("flux football réel injoignable : " + " | ".join(errors))


def _response(with_metadata):
    with _LOCK:
        matches = _CACHE["matches"]
        metadata = (_CACHE["stale"], _CACHE["updated_at"], _CACHE["source"])
    return (matches, *metadata) if with_metadata else matches


def _refresh_safe():
    global _REFRESHING
    try:
        matches, games, source, spec = _download()
    except (RealFeedError, ValueError):
        with _LOCK:
            if _CACHE["matches"] is not None:
                _CACHE["stale"] = True
            # Reessayer dans CACHE_SECONDS au lieu de relancer a chaque requete.
            _CACHE["at"] = time.monotonic()
    else:
        with _LOCK:
            _CACHE.update(matches=matches, games=games, at=time.monotonic(),
                          source=source, stale=False, updated_at=utcnow(),
                          source_spec=spec)
    finally:
        with _LOCK:
            _REFRESHING = False


def fetch_real_matches(with_metadata=False):
    """Sert le cache et le rafraichit en tache de fond a l'expiration.

    Le premier appel sans cache reste synchrone ; ensuite une requete ne
    bloque plus jamais sur le flux 1xPlatform.
    """
    global _REFRESHING
    with _LOCK:
        has_previous = _CACHE["matches"] is not None
        fresh = (has_previous and
                 time.monotonic() - _CACHE["at"] < CACHE_SECONDS)
        start_refresh = False
        if not fresh and has_previous and not _REFRESHING:
            _REFRESHING = True
            start_refresh = True
    if fresh:
        return _response(with_metadata)
    if has_previous:
        if start_refresh:
            threading.Thread(target=_refresh_safe, name="sport-reel-refresh",
                             daemon=True).start()
        return _response(with_metadata)
    try:
        matches, games, source, spec = _download()
    except (RealFeedError, ValueError) as exc:
        raise RealFeedError(str(exc)) from exc
    with _LOCK:
        _CACHE.update(matches=matches, games=games, at=time.monotonic(),
                      source=source, stale=False, updated_at=utcnow(),
                      source_spec=spec)
    return _response(with_metadata)


def fetch_real_detail(match_id):
    """Fiche complète d'un match réel, ou `None` s'il n'est plus dans le flux."""
    wanted = _as_int(match_id)
    if wanted is None:
        return None
    matches = fetch_real_matches()
    with _LOCK:
        game = dict(_CACHE.get("games") or {}).get(wanted)
        stale = _CACHE["stale"]
        updated_at = _CACHE["updated_at"]
    if not isinstance(game, dict):
        return None
    match = next((item for item in matches if item.get("I") == wanted), None)
    if match is None:
        return None
    live = bool(match.get("SC", {}).get("CPS"))
    return {
        "match": match,
        "detail": _detail(game, live),
        "stale": stale,
        "updated_at": updated_at,
    }
