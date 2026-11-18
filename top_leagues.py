"""Grandes ligues européennes — flux pré-match 888starz (GetChampZip).

Rôle : compléter le flux réel général (1xPlatform · games1x2) avec les
rencontres des grandes compétitions, qui n'y apparaissent pas. Le catalogue
`GetChampsZip` fournit les noms officiels ; chaque ligue est ensuite
interrogée séparément avec son identifiant (`GetChampZip?champ=...`), comme
le demande le service. Le périmètre (`LEAGUES`) couvre les compétitions que
le catalogue classe au-dessus du poids 150.

Principes :
- deux sources pour le même groupe : 888starz.bet (`partner=233`) puis
  coldbet1f.com (`partner=421`) ; les identifiants de compétition et de match
  sont communs. Render n'atteint pas toujours 888starz, et sans repli les
  grandes ligues disparaissaient du flux alors que le flux général, lui,
  basculait déjà sur coldbet1f ;
- aucune cote n'est inventée : `GetChampZip` ne publie pas les marchés, la
  carte sort donc avec `E` vide (les cotes éventuelles viendraient plus tard
  de l'endpoint de détail du match) ;
- `CI` (identifiant du match) est conservé tel quel comme `I` ;
- une ligue en erreur ne fait pas tomber les autres ; un rafraîchissement
  raté conserve le dernier état connu ;
- rafraîchissement périodique par péremption (TTL) et non par boucle : le
  flux est relu au plus une fois par `CACHE_SECONDS`, en tâche de fond
  lorsque des données sont déjà affichées.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

# La source qui répond est réessayée en premier au chargement suivant, pour ne
# pas repayer l'attente de la source injoignable à chaque rafraîchissement.
SOURCES = (
    ("https://888starz.bet", "233"),
    ("https://coldbet1f.com", "421"),
)
CATALOGUE_PATH = "/service-api/LineFeed/GetChampsZip"
CHAMP_PATH = "/service-api/LineFeed/GetChampZip"
SPORT_ID = 1

# Ligues demandées : (identifiant, nom français de secours, nom anglais).
# Périmètre retenu : les compétitions que le catalogue classe au-dessus du
# poids 150 (T >= 300), hors « matchs alternatifs » et hors matchs amicaux.
LEAGUES = (
    (88637, "Angleterre. Premier League", "England. Premier League"),
    (127733, "Espagne. La Liga", "Spain. La Liga"),
    (110163, "Italie. Série A", "Italy. Serie A"),
    (96463, "Allemagne. Bundesliga", "Germany. Bundesliga"),
    (12821, "France. Ligue 1", "France. Ligue 1"),
    (118587, "Ligue des champions de l'UEFA", "UEFA Champions League"),
    (118593, "Ligue Europa de l'UEFA", "UEFA Europa League"),
    (225733, "Championnat de Russie. Première Ligue", "Russia. Premier League"),
    (119237, "Angleterre. Coupe de la Ligue", "England. League Cup"),
    (127759, "Coupe d’Italie", "Italy. Cup"),
    (2018750, "Pays-Bas. Eredivisie", "Netherlands. Eredivisie"),
    (2252762, "Ligue Conférence de l'UEFA", "UEFA Conference League"),
    (119599, "Championnat d'Argentine. Primera Division", "Argentina. Primera Division"),
    (828065, "Championnat des États-Unis. MLS", "USA. MLS"),
    (3007689, "Portugal. Primeira Liga", "Portugal. Primeira Liga"),
    (119235, "Coupe d’Allemagne - DFB Pokal", "Germany. DFB Pokal"),
    (142091, "Copa Libertadores", "Copa Libertadores"),
)

CACHE_SECONDS = 180.0       # relecture au plus toutes les trois minutes
CATALOGUE_SECONDS = 3600.0  # noms officiels relus une fois par heure
RETRY_SECONDS = 60.0        # après un échec total, on laisse souffler le flux
TIMEOUT = (3.5, 7.0)
MAX_WORKERS = 4
WINDOW = 1800               # tolérance pour reconnaître le même match ailleurs

LOGO_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fr,fr-FR;q=0.9,en;q=0.8",
    "Referer": "https://888starz.bet/",
}

_log = logging.getLogger("top_leagues")


class TopLeagueError(requests.RequestException):
    """Le flux d'une grande ligue n'a pas pu être lu."""


_LOCK = threading.Lock()
_REFRESHING = False
_SOURCE = {"index": 0}
_CACHE = {"matches": [], "at": 0.0, "updated_at": None, "stale": False,
          "errors": [], "failed_at": 0.0}
_CATALOGUE = {"names": {}, "at": 0.0}


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _image_file(value):
    """Nom de fichier du logo : la réponse peut le donner en liste ou dict."""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    if isinstance(value, dict):
        value = value.get("File") or value.get("F") or value.get("Name") or ""
    if not isinstance(value, str):
        return ""
    filename = value.strip().replace("\\", "/").rsplit("/", 1)[-1]
    return filename if LOGO_FILE.fullmatch(filename) else ""


def _get(path, params):
    """Lit une route chez la première source joignable.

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
        base, partner = SOURCES[index]
        headers = dict(HEADERS, Referer=base + "/")
        try:
            response = requests.get(base + path, params=dict(params, partner=partner),
                                    headers=headers, timeout=TIMEOUT)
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
        if body.get("Success") is False:
            errors.append(f"{base}: {body.get('Error') or 'refus du service'}")
            continue
        if index != start:
            with _LOCK:
                _SOURCE["index"] = index
        return body
    raise TopLeagueError(" | ".join(errors) or "service injoignable")


def _catalogue():
    """Noms officiels et logos des huit ligues, ou le dernier état connu."""
    with _LOCK:
        cached = _CATALOGUE["names"]
        fresh = cached and time.monotonic() - _CATALOGUE["at"] < CATALOGUE_SECONDS
    if fresh:
        return cached
    names = dict(cached)
    try:
        body = _get(CATALOGUE_PATH, {"sport": SPORT_ID, "lng": "fr"})
        wanted = {item[0] for item in LEAGUES}
        for champ in body.get("Value") or []:
            if not isinstance(champ, dict):
                continue
            champ_id = _as_int(champ.get("LI"))
            if champ_id not in wanted:
                continue
            names[champ_id] = {
                "L": str(champ.get("L") or ""),
                "LE": str(champ.get("LE") or ""),
                "CHIMG": _image_file(champ.get("CHIMG")),
            }
    except TopLeagueError as exc:
        _log.info("Catalogue des grandes ligues indisponible: %s", exc)
    if names:
        with _LOCK:
            _CATALOGUE.update(names=names, at=time.monotonic())
    return names


def _league_payload(champ_id):
    body = _get(CHAMP_PATH, {"champ": champ_id, "lng": "fr"})
    value = body.get("Value")
    games = value.get("G") if isinstance(value, dict) else None
    return games if isinstance(games, list) else []


def normalise(game, champ_id, meta):
    """Réécrit un match GetChampZip dans le schéma de la carte réelle."""
    if not isinstance(game, dict):
        return None
    match_id = _as_int(game.get("CI"))
    kickoff = _as_int(game.get("S"))
    if match_id is None or kickoff is None:
        return None
    home = str(game.get("O1") or "").strip()
    away = str(game.get("O2") or "").strip()
    if not home or not away:
        return None
    meta = meta or {}
    league_fr = _clean_name(meta.get("L") or game.get("L"))
    league_en = _clean_name(meta.get("LE") or game.get("LE"))
    league_id = _as_int(game.get("LI")) or champ_id
    return {
        "I": match_id,
        "SI": SPORT_ID,
        "O1": home,
        "O2": away,
        "O1E": str(game.get("O1E") or home),
        "O2E": str(game.get("O2E") or away),
        "O1I": _as_int(game.get("O1I")),
        "O2I": _as_int(game.get("O2I")),
        "O1IMG": _image_file(game.get("O1IMG")),
        "O2IMG": _image_file(game.get("O2IMG")),
        "L": league_fr,
        "LE": league_en or league_fr,
        "LI": league_id,
        "CHIMG": meta.get("CHIMG") or _image_file(game.get("CHIMG")),
        "S": kickoff,
        "SC": {},
        "E": {},
        "AE": [],
        "F": False,
        "HS": 0,
        "kind": 3,
        "REAL": True,
    }


def _clean_name(value):
    """Nom lisible : le flux écrit l'apostrophe française avec un accent grave."""
    return " ".join(str(value or "").replace("`", "’").split())


def _name_key(value):
    text = " ".join(str(value or "").split()).casefold()
    return text


def fixture_key(match):
    """Clé comparable (noms d'équipes) pour reconnaître une même rencontre."""
    return (_name_key(match.get("O1E") or match.get("O1")),
            _name_key(match.get("O2E") or match.get("O2")))


def matches_same_fixture(left, right):
    """Deux cartes désignent-elles la même rencontre (tolérance d'horaire) ?"""
    if fixture_key(left) != fixture_key(right):
        return False
    try:
        return abs(int(left.get("S") or 0) - int(right.get("S") or 0)) <= WINDOW
    except (TypeError, ValueError):
        return False


def _refresh():
    """Relit chaque grande ligue par son propre appel, en parallèle."""
    catalogue = _catalogue()

    def load(item):
        champ_id, name_fr, name_en = item
        try:
            games = _league_payload(champ_id)
        except TopLeagueError as exc:
            return champ_id, [], str(exc)
        meta = catalogue.get(champ_id) or {"L": name_fr, "LE": name_en}
        rows = []
        for game in games:
            match = normalise(game, champ_id, meta)
            if match:
                rows.append(match)
        return champ_id, rows, None

    matches = []
    seen = set()
    errors = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        for champ_id, rows, error in pool.map(load, LEAGUES):
            if error:
                errors.append(f"{champ_id}: {error}")
                _log.info("Grande ligue %s indisponible: %s", champ_id, error)
            for match in rows:
                if match["I"] in seen:
                    continue
                seen.add(match["I"])
                matches.append(match)
    matches.sort(key=lambda item: (item.get("S") or 0, item.get("L") or ""))

    with _LOCK:
        previous = _CACHE["matches"]
        if matches or not previous:
            _CACHE.update(matches=matches, stale=False if matches else bool(errors))
        else:
            # Tout a échoué : le dernier état connu reste affiché, marqué ancien.
            _CACHE["stale"] = True
        _CACHE.update(at=time.monotonic(), updated_at=utcnow(), errors=errors,
                      failed_at=(time.monotonic() if not matches else 0.0))


def _refresh_safe():
    global _REFRESHING
    try:
        _refresh()
    except Exception:  # pragma: no cover - garde-fou, jamais bloquant
        _log.exception("Rafraîchissement des grandes ligues impossible")
    finally:
        with _LOCK:
            _REFRESHING = False


def fetch_matches():
    """Rencontres des grandes ligues, prêtes pour la carte réelle.

    Premier appel : relecture immédiate (synchrone). Ensuite, un cache de
    trois minutes est servi ; la relecture se fait en tâche de fond pour ne
    jamais ralentir l'affichage.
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
            return cached
        if not fresh and not busy:
            _REFRESHING = True
            if cached:
                threading.Thread(target=_refresh_safe, name="top-leagues-refresh",
                                 daemon=True).start()
                return cached
    if cached or busy:
        return cached
    _refresh_safe()
    with _LOCK:
        return list(_CACHE["matches"])


def detail(match_id):
    """Fiche minimale d'un match de grande ligue, ou None s'il n'y est pas.

    Sans cotes publiées par GetChampZip, la fiche garde l'essentiel : équipes,
    compétition, horaire. Les cotes ne sont pas inventées.
    """
    wanted = _as_int(match_id)
    if wanted is None:
        return None
    for match in fetch_matches():
        if match.get("I") == wanted:
            with _LOCK:
                stale = _CACHE["stale"]
                updated_at = _CACHE["updated_at"]
            return {
                "match": dict(match),
                "detail": {},
                "stale": stale,
                "updated_at": updated_at,
                "source": "Grandes ligues 888starz",
            }
    return None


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
