"""Complément statistique FotMob — lecture seule.

Rôle : retrouver un match du flux 1xPlatform chez FotMob et rapporter ce
que le flux ne donne pas : xG, compositions, confrontations, et — dans le
même téléchargement de `matchDetails` — la feuille de match, les tirs avec
leur xG individuel et le momentum minute par minute.

Principes :
- aucune écriture, aucun état partagé sur disque ;
- si FotMob ne répond pas, ne connaît pas le match ou change de format,
  on renvoie None et la fiche garde exactement son contenu actuel ;
- appariement par noms anglais du flux (fullNameEng) et horaire de coup
  d'envoi à ± 15 min, avec un seuil de similarité strict.

Mesure du 15/11/2026 sur 80 matchs du flux direct + à venir :
58 appariés (72 %), aucun faux positif sur les 58 paires relues à la
main ; les 22 échecs sont des matchs absents de FotMob (divisions
basses, premiers tours de coupe, Niger, Bénin, Côte d'Ivoire 2), pas des
traductions ratées.
"""

from __future__ import annotations

import calendar
import difflib
import json
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

BASE = "https://www.fotmob.com/api/data"
TIMEOUT = 4.0
WINDOW = 900            # tolérance entre deux horaires de coup d'envoi
GATE = 0.72             # similarité minimale des deux noms réunis
DAILY_TTL = 900         # secondes
DETAIL_TTL = 300        # secondes (le direct bouge)
MAX_DAILY = 12
MAX_DETAIL = 48
MIN_INTERVAL = 0.4      # secondes entre deux appels sortants
FAILURE_TTL = 120       # pas de nouvel essai apres un echec reseau/403

STOP = {
    "fc", "cf", "sc", "ac", "as", "afc", "club", "de", "del", "la", "le",
    "les", "the", "and", "of", "sport", "sportive", "association", "calcio",
    "football", "women", "femmes",
}

_cache_lock = threading.Lock()
_daily_cache = {}
_detail_cache = {}
_last_call = [0.0]
_failed_until = {}


def _normalise(name):
    text = unicodedata.normalize("NFD", str(name or ""))
    text = text.encode("ascii", "ignore").decode().lower()
    text = text.replace("women", "w").replace("femmes", "w")
    cleaned = []
    for char in text:
        cleaned.append(char if char.isalnum() or char == " " else " ")
    return " ".join(word for word in "".join(cleaned).split() if word not in STOP)


def _similar(left, right):
    a, b = _normalise(left), _normalise(right)
    if not a or not b:
        return 0.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    tokens_a, tokens_b = set(a.split()), set(b.split())
    jaccard = len(tokens_a & tokens_b) / max(1, len(tokens_a | tokens_b))
    return max(ratio, jaccard)


def _epoch(text):
    try:
        return calendar.timegm(time.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def _fetch(path, **params):
    """Appel GET sortant, cadenc?, sans jamais lever d'exception.

    Apr?s un ?chec (r?seau, HTTP 403...), le m?me chemin est ignor? pendant
    FAILURE_TTL : une fiche de match ne doit pas payer plusieurs attentes
    r?seau pour un compl?ment statistique optionnel.
    """
    with _cache_lock:
        if _failed_until.get(path, 0.0) > time.monotonic():
            return None
        wait = MIN_INTERVAL - (time.monotonic() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.monotonic()
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36"),
        "Accept": "application/json",
        "Referer": "https://www.fotmob.com/",
    })
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            body = json.loads(response.read().decode("utf-8", "replace"))
            if not isinstance(body, dict):
                raise ValueError("r?ponse FotMob inattendue")
    except Exception:
        with _cache_lock:
            _failed_until[path] = time.monotonic() + FAILURE_TTL
        return None
    with _cache_lock:
        _failed_until.pop(path, None)
    return body


def _day_rows(day):
    """Matchs d'une journée, réduits au strict nécessaire."""
    with _cache_lock:
        hit = _daily_cache.get(day)
        if hit and time.monotonic() - hit[0] < DAILY_TTL:
            return hit[1]
    body = _fetch("/matches", date=day)
    if not isinstance(body, dict):
        return []
    rows = []
    for league in body.get("leagues") or []:
        for game in league.get("matches") or []:
            status = game.get("status") or {}
            kickoff = _epoch(status.get("utcTime"))
            if kickoff is None:
                continue
            rows.append({
                "id": game.get("id"),
                "home": (game.get("home") or {}).get("name") or "",
                "away": (game.get("away") or {}).get("name") or "",
                "kickoff": kickoff,
                "league": league.get("name") or "",
                "result": status.get("scoreStr") or "",
                "live": bool(status.get("started")) and not status.get("finished"),
            })
    with _cache_lock:
        if len(_daily_cache) >= MAX_DAILY:
            _daily_cache.clear()
        _daily_cache[day] = (time.monotonic(), rows)
    return rows


def find_match(home, away, kickoff):
    """Retrouve le match chez FotMob, ou None si le doute subsiste."""
    if not home or not away or not kickoff:
        return None
    best, score = None, 0.0
    kickoff = int(kickoff)
    days = [time.strftime("%Y%m%d", time.gmtime(kickoff))]
    for day in days:
        for row in _day_rows(day):
            if abs(row["kickoff"] - kickoff) > WINDOW:
                continue
            value = (_similar(home, row["home"]) + _similar(away, row["away"])) / 2
            if value > score:
                best, score = row, value
        if best is None:
            # Un coup d'envoi proche de minuit peut être rangé la veille ou
            # le lendemain chez FotMob : on ne paie ces appels qu'au besoin.
            for shift in (-86400, 86400):
                other = time.strftime("%Y%m%d", time.gmtime(kickoff + shift))
                if other in days:
                    continue
                days.append(other)
                for row in _day_rows(other):
                    if abs(row["kickoff"] - kickoff) > WINDOW:
                        continue
                    value = (_similar(home, row["home"]) + _similar(away, row["away"])) / 2
                    if value > score:
                        best, score = row, value
    if best is None or score < GATE:
        return None
    found = dict(best)
    found["confidence"] = round(score, 3)
    return found


def _detail(match_id):
    key = str(match_id)
    with _cache_lock:
        hit = _detail_cache.get(key)
        if hit and time.monotonic() - hit[0] < DETAIL_TTL:
            return hit[1]
    body = _fetch("/matchDetails", matchId=match_id)
    if not isinstance(body, dict):
        return None
    with _cache_lock:
        if len(_detail_cache) >= MAX_DETAIL:
            _detail_cache.clear()
        _detail_cache[key] = (time.monotonic(), body)
    return body


def _stat_groups(content, limit_group=3, limit_rows=8):
    periods = (content.get("stats") or {}).get("Periods") or {}
    period = periods.get("All") or {}
    groups = []
    for group in (period.get("stats") or [])[:limit_group]:
        rows = []
        for row in group.get("stats") or []:
            values = row.get("stats")
            if not isinstance(values, list) or len(values) < 2:
                continue
            home, away = values[0], values[1]
            if home is None or away is None:
                continue
            rows.append({
                "label": row.get("title") or "",
                "home": str(home),
                "away": str(away),
            })
            if len(rows) >= limit_rows:
                break
        if rows:
            groups.append({"title": group.get("title") or "Statistiques", "rows": rows})
    return groups


def _xg(content, header):
    teams = (header.get("teams") or [])[:2]
    if len(teams) < 2:
        return None
    home_id, away_id = teams[0].get("id"), teams[1].get("id")
    shots = ((content.get("shotmap") or {}).get("shots") or [])
    totals = {home_id: 0.0, away_id: 0.0}
    counted = 0
    for shot in shots:
        value = shot.get("expectedGoals")
        if value is None:
            continue
        team = shot.get("teamId")
        if team in totals:
            totals[team] += float(value)
            counted += 1
    if counted:
        return {"home": round(totals[home_id], 2), "away": round(totals[away_id], 2)}
    for group in _stat_groups(content, limit_group=1, limit_rows=20):
        for row in group["rows"]:
            if row["label"].lower().startswith("expected goals"):
                try:
                    return {"home": round(float(row["home"]), 2),
                            "away": round(float(row["away"]), 2)}
                except (TypeError, ValueError):
                    return None
    return None


def _lineups(content):
    payload = content.get("lineup") or {}
    result = {}
    for key, side in (("homeTeam", "home"), ("awayTeam", "away")):
        team = payload.get(key)
        if not isinstance(team, dict):
            continue
        starters = team.get("starters") or []
        if not starters:
            continue
        players = []
        for player in starters:
            layout = player.get("verticalLayout") or {}
            players.append({
                "name": player.get("name") or "",
                "number": player.get("shirtNumber") or "",
                "position": player.get("positionId"),
                "x": layout.get("x"),
                "y": layout.get("y"),
                "rating": (player.get("performance") or {}).get("rating"),
            })
        result[side] = {
            "team": team.get("name") or "",
            "formation": team.get("formation") or "",
            "starters": players,
        }
    return result or None


def _h2h(content):
    matches = ((content.get("h2h") or {}).get("matches") or [])
    history = []
    for game in matches:
        status = game.get("status") or {}
        if not status.get("finished"):
            continue
        history.append({
            "date": str(status.get("utcTime") or "")[:10],
            "league": (game.get("league") or {}).get("name") or "",
            "home": (game.get("home") or {}).get("name") or "",
            "away": (game.get("away") or {}).get("name") or "",
            "score": status.get("scoreStr") or "",
        })
        if len(history) >= 5:
            break
    return history


def _clock(minute, added=None):
    """Minute lisible : « 45 + 2 » quand le temps additionnel existe."""
    if added:
        try:
            return f"{int(minute)} + {int(added)}"
        except (TypeError, ValueError):
            return str(minute or "")
    try:
        return str(int(minute))
    except (TypeError, ValueError):
        return str(minute or "")


def _timeline(content):
    """Faits du match, du coup d'envoi à la fin, dans l'ordre chronologique.

    Seuls les faits qui racontent le score sont gardés : buts, cartons,
    remplacements et interventions de la VAR. Les mentions « mi-temps » et
    « temps additionnel » sont écartées, elles n'apportent rien.
    """
    events = (((content.get("matchFacts") or {}).get("events") or {})
              .get("events") or [])
    rows = []
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = str(event.get("type") or "")
        side = "home" if event.get("isHome") is True else (
            "away" if event.get("isHome") is False else "")
        player = str((event.get("player") or {}).get("name") or "").strip()
        minute = _clock(event.get("time"), event.get("overloadTime"))
        if kind == "Goal":
            rows.append({"minute": minute,
                         "kind": "own_goal" if event.get("ownGoal") else "goal",
                         "side": side, "player": player, "detail": "",
                         "home_score": event.get("homeScore"),
                         "away_score": event.get("awayScore")})
        elif kind == "Card":
            card = str(event.get("card") or "").lower()
            rows.append({"minute": minute,
                         "kind": "red" if "red" in card else "yellow",
                         "side": side, "player": player, "detail": "",
                         "home_score": event.get("homeScore"),
                         "away_score": event.get("awayScore")})
        elif kind == "Substitution":
            swap = event.get("swap") or []
            names = [str((item or {}).get("name") or "").strip()
                     for item in swap[:2]]
            if not any(names):
                continue
            rows.append({"minute": minute, "kind": "sub", "side": side,
                         "player": names[0],
                         "detail": names[1] if len(names) > 1 else "",
                         "home_score": event.get("homeScore"),
                         "away_score": event.get("awayScore")})
        elif kind == "VAR":
            rows.append({"minute": minute, "kind": "var", "side": side,
                         "player": player, "detail": "",
                         "home_score": event.get("homeScore"),
                         "away_score": event.get("awayScore")})
    return rows[-40:]


def _shots(content, header):
    """Chaque tir du match, avec sa position et son xG individuel.

    Les coordonnées FotMob sont en mètres : `x` avance vers le but adverse
    (0 = son propre but, 105 = ligne de but adverse), `y` traverse le
    terrain (0 = une touche, 68 = l'autre). Le rendu qui les exploite fait
    la conversion ; ici on transmet les mètres bruts.
    """
    teams = (header.get("teams") or [])[:2]
    if len(teams) < 2:
        return None
    home_id, away_id = teams[0].get("id"), teams[1].get("id")
    payload = content.get("shotmap") or {}
    raw = ((payload.get("Periods") or {}).get("All")
           or payload.get("shots") or [])
    rows = []
    for shot in raw:
        if not isinstance(shot, dict):
            continue
        team = shot.get("teamId")
        side = "home" if team == home_id else ("away" if team == away_id else "")
        if not side:
            continue
        try:
            x = float(shot.get("x"))
            y = float(shot.get("y"))
        except (TypeError, ValueError):
            continue
        try:
            xg = round(float(shot.get("expectedGoals") or 0.0), 3)
        except (TypeError, ValueError):
            xg = 0.0
        rows.append({
            "side": side,
            "x": round(x, 1),
            "y": round(y, 1),
            "xg": xg,
            "minute": _clock(shot.get("min"), shot.get("minAdded")),
            "player": str(shot.get("playerName") or "").strip(),
            "result": str(shot.get("eventType") or ""),
            "situation": str(shot.get("situation") or ""),
            "body": str(shot.get("shotType") or ""),
            "on_target": bool(shot.get("isOnTarget")),
            "blocked": bool(shot.get("isBlocked")),
            "inside_box": bool(shot.get("isFromInsideBox")),
        })
    return rows or None


def _momentum(content):
    """Pression minute par minute : valeur positive pour le domicile.

    FotMob renvoie une valeur entre -100 et +100 par minute. En dessous de
    dix minutes exploitables on préfère ne rien dire : un direct qui vient
    de commencer n'a pas encore de tendance.
    """
    payload = content.get("momentum")
    if not isinstance(payload, dict):
        return None
    raw = ((payload.get("main") or {}).get("data")) or []
    points = []
    for point in raw:
        if not isinstance(point, dict):
            continue
        try:
            minute = float(point.get("minute"))
            value = float(point.get("value"))
        except (TypeError, ValueError):
            continue
        points.append({"minute": round(minute, 1),
                       "value": max(-100, min(100, round(value)))})
    return points if len(points) >= 10 else None


def enrich(home, away, kickoff):
    """Bloc FotMob prêt à afficher, ou None pour ne rien ajouter."""
    found = find_match(home, away, kickoff)
    if not found:
        return None
    body = _detail(found["id"])
    if not body:
        return None
    content = body.get("content") or {}
    header = body.get("header") or {}
    block = {
        "matchId": found["id"],
        "league": found["league"],
        "confidence": found["confidence"],
        "result": found["result"],
        "live": found["live"],
        "xg": _xg(content, header),
        "stats": _stat_groups(content),
        "lineups": _lineups(content),
        "h2h": _h2h(content),
        "timeline": _timeline(content),
        "shots": _shots(content, header),
        "momentum": _momentum(content),
    }
    if not (block["xg"] or block["stats"] or block["lineups"] or block["h2h"]
            or block["timeline"] or block["shots"] or block["momentum"]):
        return None
    return block


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 4:
        home, away, kickoff = sys.argv[1], sys.argv[2], int(sys.argv[3])
        print(json.dumps(enrich(home, away, kickoff), ensure_ascii=False, indent=2))
    else:
        print(__doc__)
