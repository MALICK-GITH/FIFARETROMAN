"""Complément statistique FotMob — lecture seule.

Rôle : retrouver un match du flux 1xPlatform chez FotMob et rapporter ce
que le flux ne donne pas : xG, compositions et confrontations.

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

STOP = {
    "fc", "cf", "sc", "ac", "as", "afc", "club", "de", "del", "la", "le",
    "les", "the", "and", "of", "sport", "sportive", "association", "calcio",
    "football", "women", "femmes",
}

_cache_lock = threading.Lock()
_daily_cache = {}
_detail_cache = {}
_last_call = [0.0]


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
    """Appel GET sortant, cadencé, sans jamais lever d'exception."""
    with _cache_lock:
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
                return None
            return json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        return None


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
    }
    if not (block["xg"] or block["stats"] or block["lineups"] or block["h2h"]):
        return None
    return block


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 4:
        home, away, kickoff = sys.argv[1], sys.argv[2], int(sys.argv[3])
        print(json.dumps(enrich(home, away, kickoff), ensure_ascii=False, indent=2))
    else:
        print(__doc__)
