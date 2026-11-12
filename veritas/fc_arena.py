"""FC Arena (FC Matchday Atlas) — seconde source de preuve de fin.

Même contrat que `results_api` : seul `final_source == "api_finished"` prouve
une fin ; `last_live_snapshot` est une photo provisoire. La différence est
l'absence de filtre par identifiant : la lecture se fait par date de coup
d'envoi et par équipe, puis le `match_id` est vérifié avant d'accepter la
ligne. Une panne ne doit jamais ralentir le cron : budget borné, aucune
exception levée par `collect_refs`.
"""

import datetime as dt
import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .collector import FeedObservation
from .results_api import ExternalReport, _parse_time, _score, utcnow

API_BASE = "https://fc-matchday-atlas.lovable.app/api/public"
SOURCE_NAME = "fc-arena"
LABEL = "FC Arena"
FINAL_SOURCE = "api_finished"
PAGE_SIZE = 500
# `team` est une recherche partielle sur les deux côtés : une journée peut
# contenir plus de 50 lignes pour un nom courant, d'où une page plus large que
# le strict besoin d'un seul match.
TEAM_PAGE = 200
BUDGET_SECONDS = 8.0
REQUEST_TIMEOUT = 6
# Deux lectures du même jour dans un passage se partagent la réponse ; au-delà,
# la donnée est relue pour ne pas régler sur un cache trop vieux.
CACHE_TTL = 30.0
MAX_REFS_PER_PASS = 40
MAX_PAGES_PER_DAY = 8
FINGERPRINT_FIELDS = ("match_id", "score_home", "score_away", "ht_home", "ht_away",
                      "final_source", "start_at")

_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _get_json(path, params, timeout=REQUEST_TIMEOUT):
    url = f"{API_BASE}/{path.lstrip('/')}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "ORACXPRED-VERITAS/1.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"FC Arena : erreur du service ({exc.code})") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"FC Arena : service injoignable ({str(exc)[:120]})") from None
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("FC Arena : réponse sans liste data")
    total = payload.get("total")
    try:
        total = int(total)
    except (TypeError, ValueError):
        total = len(rows)
    return rows, total


def _fingerprint(row):
    stable = {name: row.get(name) for name in FINGERPRINT_FIELDS}
    canonical = json.dumps(stable, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def observation(row, observed_at=None):
    """Convertit une ligne FC Arena en observation ; None si elle ne prouve rien."""
    match_id = str(row.get("match_id") or "").strip()
    home = str(row.get("team_home") or "").strip()
    away = str(row.get("team_away") or "").strip()
    home_score, away_score = _score(row.get("score_home")), _score(row.get("score_away"))
    if not match_id or not home or not away or home_score is None or away_score is None:
        return None
    final_source = str(row.get("final_source") or "").strip()
    final = final_source == FINAL_SOURCE
    saved_at = _parse_time(row.get("finished_at"))
    kickoff = _parse_time(row.get("start_at"))
    evidence = ()
    if final:
        saved = saved_at.isoformat() if saved_at else "absent"
        evidence = (f"final_source={FINAL_SOURCE}", f"finished_at={saved}")
    return FeedObservation(
        match_id=match_id, home=home, away=away,
        league=str(row.get("league") or "").strip(),
        kickoff=kickoff,
        home_score=home_score, away_score=away_score,
        started=True, finished=final, finish_evidence=evidence,
        status_text=f"final_source={final_source or 'absent'}",
        raw_hash=_fingerprint(row), source=SOURCE_NAME,
        observed_at=saved_at or observed_at or utcnow())


def _day_key(moment):
    if not isinstance(moment, dt.datetime):
        return ""
    return moment.date().isoformat()


def _cached(key, loader):
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
    rows = loader()
    with _CACHE_LOCK:
        _CACHE[key] = (now, rows)
        if len(_CACHE) > 64:
            oldest = min(_CACHE, key=lambda item: _CACHE[item][0])
            _CACHE.pop(oldest, None)
    return rows


def fetch_day(day, timeout=REQUEST_TIMEOUT):
    """Toutes les lignes d'une journée UTC, paginées jusqu'au total annoncé."""
    def load():
        rows, seen = [], set()
        offset, total = 0, None
        for _ in range(MAX_PAGES_PER_DAY):
            page, counted = _get_json("matches", {"date": day, "limit": PAGE_SIZE,
                                                  "offset": offset, "order": "desc"},
                                      timeout=timeout)
            total = counted if total is None else total
            for row in page:
                if not isinstance(row, dict):
                    continue
                key = str(row.get("match_id") or "")
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                rows.append(row)
            offset += len(page)
            if not page or len(page) < PAGE_SIZE or (total is not None and offset >= total):
                break
        return rows
    return _cached(("day", day), load)


def fetch_team_day(day, team, timeout=REQUEST_TIMEOUT):
    """Les lignes d'une équipe sur une journée ; le nom est une recherche partielle."""
    def load():
        rows, _ = _get_json("matches", {"date": day, "team": team,
                                        "limit": TEAM_PAGE, "order": "desc"},
                            timeout=timeout)
        return [row for row in rows if isinstance(row, dict)]
    return _cached(("team", day, team), load)


def _find(rows, match_id):
    for row in rows or []:
        if str(row.get("match_id") or "") == match_id:
            return row
    return None


def collect_refs(refs, now=None, budget=BUDGET_SECONDS, max_refs=MAX_REFS_PER_PASS,
                 timeout=REQUEST_TIMEOUT):
    """Preuve par référence ouverte (match_id + équipes + coup d'envoi).

    Chaque référence coûte au plus deux petites lectures (équipe à domicile,
    puis à l'extérieur). Les références introuvables sont rattrapées par une
    lecture de la journée, seulement s'il reste du temps : une API lente ne
    doit pas consommer le passage.
    """
    report = ExternalReport()
    if not refs:
        return report
    deadline = time.monotonic() + max(0.0, budget)
    missing = {}
    for ref in list(refs)[:max_refs]:
        if time.monotonic() >= deadline:
            report.budget_exceeded = True
            break
        match_id = str(ref.get("match_id") or "").strip()
        day = str(ref.get("day") or "").strip()
        if not match_id or not day:
            continue
        report.attempted += 1
        row = None
        for team in (ref.get("home"), ref.get("away")):
            team = str(team or "").strip()
            if not team:
                continue
            try:
                row = _find(fetch_team_day(day, team, timeout=timeout), match_id)
            except Exception as exc:
                report.error = str(exc) or type(exc).__name__
                return report
            if row is not None:
                break
        if row is None:
            missing.setdefault(day, []).append(match_id)
            continue
        _absorb(report, [row], now)
    for day, ids in missing.items():
        if time.monotonic() >= deadline:
            report.budget_exceeded = True
            break
        try:
            rows = fetch_day(day, timeout=timeout)
        except Exception as exc:
            report.error = str(exc) or type(exc).__name__
            break
        for match_id in ids:
            row = _find(rows, match_id)
            if row is not None:
                _absorb(report, [row], now)
    return report


def _absorb(report, rows, now):
    report.rows += len(rows)
    for row in rows:
        item = observation(row, observed_at=now)
        if item is None:
            report.rejected += 1
            continue
        report.observations.append(item)
        if not item.finished:
            report.snapshots += 1
    return report


def refs_from_picks(rows, now=None):
    """Références prêtes à interroger depuis des sélections/follows persistés.

    `rows` porte les colonnes match_id, home, away, kickoff ; une entrée sans
    coup d'envoi est écartée : sans date, FC Arena ne peut pas la retrouver.
    """
    refs, seen = [], set()
    for row in rows or []:
        match_id = str(getattr(row, "match_id", "") or "").strip()
        if not match_id or match_id in seen:
            continue
        day = _day_key(getattr(row, "kickoff", None))
        if not day:
            continue
        seen.add(match_id)
        refs.append({"match_id": match_id, "day": day,
                     "home": getattr(row, "home", ""), "away": getattr(row, "away", "")})
    return refs
