"""Persistance VERITAS : provenance, règlements append-only, revue, audit, verrou.

Toutes les fonctions travaillent sur la session SQLAlchemy courante et ne
valident pas la transaction : l'appelant décide du commit, sauf pour le verrou
d'exécution qui doit être pris immédiatement.
"""

import datetime as dt
import hashlib
import json
import os
import uuid

from models import (TrackedPrediction, VeritasAuditLog, VeritasJobLock,
                    VeritasResultSource, VeritasReviewQueue, VeritasSettlement)
from .collector import FeedObservation
from .validator import READY, REVIEW_REQUIRED, UNVERIFIABLE, settle as settle_outcome

ACTOR = "veritas-v1"
DECIDED = ("won", "lost", "void", "half_won", "half_lost")
PENDING_STATES = ("pending", "unknown", "verifying", "review_required", "unverifiable")
LOCK_NAME = "settlement"


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _json(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def audit(session, event, entity_type=None, entity_id=None, payload=None, actor=ACTOR):
    session.add(VeritasAuditLog(event=event, actor=actor, entity_type=entity_type,
                                entity_id=str(entity_id) if entity_id is not None else None,
                                payload=_json(payload) if payload is not None else None))
    return True


def record_provenance(session, observation: FeedObservation, evidence=(), source=None):
    """Conserve la preuve brute d'un résultat ; renvoie la ligne existante si connue."""
    source = source or observation.source
    existing = VeritasResultSource.query.filter_by(
        match_id=observation.match_id, source=source, payload_hash=observation.raw_hash).first()
    if existing:
        return existing, False
    row = VeritasResultSource(
        match_id=observation.match_id, source=source, payload_hash=observation.raw_hash,
        home_score=observation.home_score, away_score=observation.away_score,
        evidence=_json(list(evidence or observation.finish_evidence)),
        observed_at=observation.observed_at or utcnow())
    session.add(row)
    return row, True


def acquire_lock(session, name=LOCK_NAME, ttl_seconds=300, owner=None):
    """Verrou coopératif : un seul worker règle à la fois, reprise après expiration."""
    now = utcnow()
    owner = owner or f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    lock = (session.query(VeritasJobLock)
            .filter(VeritasJobLock.name == name)
            .with_for_update()
            .first())
    if lock is None:
        session.add(VeritasJobLock(name=name, owner=owner, acquired_at=now,
                                   expires_at=now + dt.timedelta(seconds=ttl_seconds)))
        session.commit()
        return owner
    if lock.expires_at and lock.expires_at > now:
        session.rollback()
        return None
    lock.owner = owner
    lock.acquired_at = now
    lock.expires_at = now + dt.timedelta(seconds=ttl_seconds)
    session.commit()
    return owner


def release_lock(session, name=LOCK_NAME, owner=None):
    if not owner:
        return False
    lock = session.query(VeritasJobLock).filter(VeritasJobLock.name == name).first()
    if lock and lock.owner == owner:
        session.delete(lock)
        session.commit()
        return True
    return False


def enqueue_review(session, match_id, reason, prediction_id=0, detail=None):
    """Une seule entrée ouverte par motif et par sélection."""
    reason_hash = hashlib.sha1(str(reason).encode("utf-8")).hexdigest()[:32]
    prediction_id = int(prediction_id or 0)
    existing = VeritasReviewQueue.query.filter_by(
        match_id=str(match_id), prediction_id=prediction_id, reason_hash=reason_hash).first()
    if existing:
        return existing, False
    item = VeritasReviewQueue(match_id=str(match_id), prediction_id=prediction_id,
                              reason=str(reason), reason_hash=reason_hash,
                              detail=_json(detail) if detail is not None else None)
    session.add(item)
    return item, True


def resolve_review(session, item_id, resolution, by="admin"):
    item = session.get(VeritasReviewQueue, item_id)
    if item is None or item.status != "open":
        return False
    item.status = "resolved"
    item.resolution = str(resolution or "")[:2000]
    item.resolved_by = str(by or "admin")[:80]
    item.resolved_at = utcnow()
    audit(session, "review_resolved", "review", item_id, {"resolution": item.resolution}, actor=by)
    return True


def snapshot_hash(pick) -> str:
    """Empreinte de la publication : ce qui a été annoncé, jamais ce qui a été deviné."""
    payload = {
        "id": pick.id, "match_id": pick.match_id, "market": pick.market,
        "market_key": pick.market_key, "selection": pick.selection, "side": pick.side,
        "line": pick.line, "probability": pick.probability, "fair_odds": pick.fair_odds,
        "book_odds": pick.book_odds, "engine": pick.engine,
        "created_at": pick.created_at.isoformat() if pick.created_at else None,
    }
    return hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()


def observation_from_result(result) -> FeedObservation:
    """Reconstruit une observation vérifiable depuis la ligne de résultat stockée."""
    evidence = ()
    if result.finish_marker:
        try:
            loaded = json.loads(result.finish_marker)
            evidence = tuple(loaded) if isinstance(loaded, list) else (str(result.finish_marker),)
        except (TypeError, ValueError):
            evidence = (str(result.finish_marker),)
    return FeedObservation(
        match_id=result.match_id, home=result.home, away=result.away, league=result.league,
        kickoff=result.kickoff, home_score=result.home_score, away_score=result.away_score,
        started=bool(evidence), finished=bool(evidence), finish_evidence=evidence,
        status_text="", observed_at=result.finish_observed_at or result.last_seen_at,
        raw_hash="")


def _settlement_key(pick, observation, outcome):
    return (f"{pick.match_id}|{observation.home_score}-{observation.away_score}"
            f"|{outcome.rule_version}|{outcome.status}")


def settle_pick_row(session, pick, observation, verdict, payload_hash=""):
    """Applique un verdict à une sélection. Renvoie {"status", "created"}."""
    if pick.status in DECIDED:
        return {"status": pick.status, "created": False}
    outcome = settle_outcome(observation, verdict, pick.market_key, pick.side,
                             pick.line, pick.selection)
    if outcome.outcome is not None:
        decided = outcome.outcome
        key = _settlement_key(pick, observation, decided)
        existing = VeritasSettlement.query.filter_by(prediction_id=pick.id,
                                                     settlement_key=key).first()
        if existing:
            return {"status": existing.status, "created": False}
        previous = (VeritasSettlement.query.filter_by(prediction_id=pick.id)
                    .order_by(VeritasSettlement.id.desc()).first())
        session.add(VeritasSettlement(
            prediction_id=pick.id, match_id=pick.match_id, market_key=pick.market_key,
            side=pick.side, line=pick.line, selection=pick.selection,
            status=decided.status, rule_version=decided.rule_version, reason=decided.reason,
            settlement_key=key, home_score=observation.home_score,
            away_score=observation.away_score, payload_hash=payload_hash or observation.raw_hash,
            supersedes_id=previous.id if previous else None))
        pick.status = decided.status
        pick.home_score, pick.away_score = observation.home_score, observation.away_score
        pick.settled_at = utcnow()
        pick.rule_version = decided.rule_version
        pick.settled_by = ACTOR
        pick.snapshot_hash = pick.snapshot_hash or snapshot_hash(pick)
        audit(session, "pick_settled", "prediction", pick.id, {
            "match_id": pick.match_id, "status": decided.status,
            "rule": decided.rule_version, "reason": decided.reason,
            "score": f"{observation.home_score}-{observation.away_score}"})
        return {"status": decided.status, "created": True}

    verdict = outcome.verdict
    if verdict.status == REVIEW_REQUIRED:
        enqueue_review(session, pick.match_id, " · ".join(verdict.reasons) or "revue requise",
                       prediction_id=pick.id, detail={"reasons": list(verdict.reasons)})
        # L'audit ne consigne que le passage dans l'état : un cron toutes les
        # deux minutes réécrivait sinon le même événement à chaque passage.
        if pick.status != "review_required":
            pick.status = "review_required"
            pick.settled_by = ACTOR
            audit(session, "pick_review_required", "prediction", pick.id,
                  {"reasons": list(verdict.reasons)})
        return {"status": pick.status, "created": False}
    if verdict.status == UNVERIFIABLE:
        if pick.status != "unverifiable":
            pick.status = "unverifiable"
            pick.settled_by = ACTOR
            audit(session, "pick_unverifiable", "prediction", pick.id,
                  {"reasons": list(verdict.reasons)})
        return {"status": pick.status, "created": False}
    if verdict.status == READY:
        return {"status": pick.status, "created": False}
    return {"status": pick.status, "created": False}


def open_reviews(session=None, limit=200):
    query = VeritasReviewQueue.query.filter_by(status="open")
    return query.order_by(VeritasReviewQueue.created_at.asc()).limit(limit).all()


def settlement_counts(session=None):
    counts = {}
    for status in DECIDED + ("unverifiable", "review_required", "pending", "verifying"):
        counts[status] = VeritasSettlement.query.filter_by(status=status).count()
    return counts


def pending_predictions(limit=5000):
    """Sélections encore ouvertes, triées pour un règlement déterministe."""
    return (TrackedPrediction.query
            .filter(TrackedPrediction.status.in_(PENDING_STATES))
            .order_by(TrackedPrediction.created_at.asc())
            .limit(limit).all())
