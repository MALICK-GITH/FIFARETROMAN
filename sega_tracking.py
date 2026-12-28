"""Suivi serveur des coupons SEGA Football.

Le flux 1xBet SEGA ne publie l'état `isFinished` que quelques secondes avant
de retirer le match : un cron à la minute peut manquer cette fenêtre. Le
serveur Render tourne en un seul processus (`python fifa1.py`) ; un poller
léger tourne donc en tâche de fond et n'interroge le flux que pendant la
fenêtre de jeu des sélections SEGA encore ouvertes. Les crons et
l'actualisation de l'historique appellent aussi `refresh_saved_results` avec
les matchs SEGA, pour que le règlement ne dépende pas du poller.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import threading
import time

from sqlalchemy import func, or_

from models import db, TrackingMatchResult, TrackedPrediction
from veritas import store
import sega_feed
from tracking_service import refresh_saved_results

_log = logging.getLogger("sega_tracking")

# Le match virtuel dure quelques minutes ; on commence à interroger le flux
# juste avant le coup d'envoi et on continue jusqu'à la preuve de fin.
POLL_BEFORE = dt.timedelta(seconds=30)
SLOW_UNTIL = dt.timedelta(minutes=3)
POLL_AFTER = dt.timedelta(minutes=12)

IDLE_INTERVAL = 10.0
SLOW_INTERVAL = 10.0
FAST_INTERVAL = 5.0
UNKNOWN_KICKOFF_INTERVAL = 10.0


def _utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def open_sega_picks(now=None):
    """Sélections SEGA encore ouvertes, hors matchs déjà clos par le flux."""
    now = now or _utcnow()
    rows = (TrackedPrediction.query
            .filter(TrackedPrediction.status.in_(store.PENDING_STATES),
                    or_(func.upper(TrackedPrediction.engine).like("%SEGA%"),
                        TrackedPrediction.market_quote_snapshot.like("%SEGA%")))
            .with_entities(TrackedPrediction.match_id,
                           TrackedPrediction.kickoff).all())
    if not rows:
        return []
    match_ids = {str(match_id) for match_id, _ in rows if match_id}
    finished = {
        row.match_id for row in TrackingMatchResult.query.filter(
            TrackingMatchResult.match_id.in_(match_ids),
            TrackingMatchResult.finish_marker.isnot(None)).all()
    } if match_ids else set()
    return [(str(match_id), kickoff) for match_id, kickoff in rows
            if match_id and str(match_id) not in finished]


def poll_plan(now=None):
    """Décide si le poller doit lire le flux SEGA maintenant.

    Renvoie `(active, interval_seconds, match_ids)`. L'heure ne prouve jamais
    une fin : elle choisit seulement la fréquence des lectures du flux.
    """
    now = now or _utcnow()
    picks = open_sega_picks(now)
    if not picks:
        return False, IDLE_INTERVAL, []
    active_ids = []
    interval = None
    for match_id, kickoff in picks:
        if kickoff is None:
            active_ids.append(match_id)
            interval = min(interval or UNKNOWN_KICKOFF_INTERVAL,
                           UNKNOWN_KICKOFF_INTERVAL)
            continue
        elapsed = now - kickoff
        if elapsed < -POLL_BEFORE:
            continue
        if elapsed > POLL_AFTER:
            # Trop tard : la sortie d'attente (non vérifiable) prend le relais.
            continue
        active_ids.append(match_id)
        candidate = SLOW_INTERVAL if elapsed < SLOW_UNTIL else FAST_INTERVAL
        interval = min(interval or candidate, candidate)
    if not active_ids:
        return False, IDLE_INTERVAL, []
    return True, float(interval or SLOW_INTERVAL), active_ids


def run_cycle(now=None):
    """Un passage de poll ; le contexte Flask doit déjà être actif."""
    active, interval, active_ids = poll_plan(now)
    if not active:
        return {"active": False, "interval": interval, "settled": 0,
                "matches": 0, "failed": False}
    owner = store.acquire_lock(db.session, store.LOCK_NAME, 90)
    if not owner:
        return {"active": True, "interval": 2.0, "settled": 0,
                "matches": 0, "skipped": True, "failed": False}
    try:
        matches, stale, observed_at, _source = sega_feed.fetch_fresh(
            with_metadata=True)
        if stale:
            return {"active": True, "interval": interval, "settled": 0,
                    "matches": 0, "failed": True}
        result = refresh_saved_results(
            matches, stale=False, observed_at=observed_at,
            source=sega_feed.SOURCE_NAME)
        return {"active": True, "interval": interval,
                "matches": result.get("matches", 0),
                "settled": result.get("settled", 0),
                "failed": False, "active_ids": len(active_ids)}
    except Exception:
        db.session.rollback()
        _log.exception("Passage de suivi SEGA impossible")
        return {"active": True, "interval": interval, "settled": 0,
                "matches": 0, "failed": True}
    finally:
        try:
            store.release_lock(db.session, store.LOCK_NAME, owner)
        except Exception:
            db.session.rollback()


_start_lock = threading.Lock()
_started = False


def start_poller(app):
    """Démarre le poller daemon une seule fois (processus unique Render)."""
    global _started
    if (os.getenv("SEGA_TRACKING_POLLER", "1") or "").strip().lower() in (
            "0", "false", "no", "off"):
        return None
    with _start_lock:
        if _started:
            return None
        _started = True

    def worker():
        while True:
            delay = IDLE_INTERVAL
            result = {}
            try:
                with app.app_context():
                    result = run_cycle()
                delay = float(result.get("interval") or IDLE_INTERVAL)
                if result.get("skipped"):
                    delay = 2.0
                if result.get("failed"):
                    delay = max(delay, 5.0)
                if result.get("settled"):
                    _log.info("Suivi SEGA : %s sélection(s) réglée(s) (%s match(s))",
                              result["settled"], result.get("matches", 0))
            except Exception:
                _log.exception("Poller de suivi SEGA interrompu")
                try:
                    db.session.remove()
                except Exception:
                    pass
                delay = 10.0
            time.sleep(max(1.0, delay))

    thread = threading.Thread(target=worker, daemon=True, name="sega-tracking")
    thread.start()
    _log.info("Poller de suivi SEGA démarré")
    return thread
