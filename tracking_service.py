"""Persistent match tracking and automatic prediction settlement for the Flask app."""

import datetime as dt
import json
import secrets

from sqlalchemy import case, func, or_
from sqlalchemy.orm import load_only

from models import (db, MatchArchive, TrackingCoupon, TrackingMatchObservation,
                    TrackingMatchResult, TrackedPrediction, TrackingSyncState, Notification,
                    PushEvent, UserMatchFollow)
from veritas import collector, fc_arena, results_api, store, validator
from veritas.resolver import normalise_name
from relay_odds import resolve_market_quote


def _utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


# Délai après lequel un match absent du flux est tenu pour clos : les matchs
# virtuels observés durent au plus une vingtaine de minutes.
VANISHED_GRACE = dt.timedelta(minutes=20)

# Fenêtre de capture accélérée. Ces seuils ne décident que de la fréquence des
# photos : le score et la fin restent prouvés par le flux, jamais par l'heure.
FAST_POLL_MIN_AFTER_KICKOFF = dt.timedelta(minutes=2)
FAST_POLL_MAX_AFTER_KICKOFF = dt.timedelta(minutes=15)
FAST_POLL_VISIBLE_GRACE = dt.timedelta(minutes=3)
FAST_POLL_HARD_CAP = dt.timedelta(hours=1)

# Étages de la demande de preuve par identifiant. Un match dont le coup d'envoi
# remonte à moins de PROOF_FRESH_WINDOW est demandé à chaque passage : c'est lui
# qui déclenche la notification. Le vieux dossier en attente ne reçoit qu'une
# part bornée du quota (PROOF_BACKLOG_QUOTA), sinon plusieurs milliers de
# sélections absorberont toutes les requêtes et le match en cours n'aura jamais
# sa preuve. Ces seuils ne choisissent que l'ordre des demandes : la fin reste
# prouvée par la source externe, jamais par l'heure.
PROOF_FRESH_WINDOW = dt.timedelta(hours=3)
PROOF_BACKLOG_QUOTA = 5

# Une ligne de résultats externe que l'API ne met plus à jour est figée : elle
# porte le dernier score connu. Elle ne vaut preuve de fin que si le match a
# quitté le flux et que le coup d'envoi est déjà ancien, jamais sur la seule
# heure de jeu. Le flux reste la preuve la plus forte quand il est disponible.
SNAPSHOT_QUIET = dt.timedelta(minutes=10)
SNAPSHOT_MIN_AFTER_KICKOFF = dt.timedelta(minutes=8)
SNAPSHOT_FEED_ABSENT = dt.timedelta(minutes=5)
EXTERNAL_SOURCE = "Résultats DB"
ARENA_SOURCE = "FC Arena"
EXTERNAL_SOURCES = (EXTERNAL_SOURCE, ARENA_SOURCE)

# Rang d'autorité des sources de résultats : plus le rang est petit, plus la
# source fait foi. Le bookmaker qui émet le coupon passe avant les bases
# tierces, parce que c'est son résultat qui décide du coupon réellement joué.
# Une source secondaire comble un trou, elle ne corrige jamais une source plus
# autoritaire ; le désaccord part en revue au lieu d'être arbitré en silence.
SOURCE_PRIORITY = {
    "888starz-results": 0,
    "888starz résultats": 0,
    "1xbet sega": 0,
    "fc-arena": 1,
    "fc arena": 1,
    "results-db": 2,
    "résultats db": 2,
}
DEFAULT_SOURCE_PRIORITY = 50


def _source_priority(source):
    """Rang d'autorité d'une source ; inconnue = la moins autoritaire."""
    key = " ".join(str(source or "").split()).casefold()
    return SOURCE_PRIORITY.get(key, DEFAULT_SOURCE_PRIORITY)


def _stored_priority(match_id, payload_hash):
    """Rang de la source qui a établi le score stocké, ou None si inconnu.

    La provenance garde une ligne par empreinte reçue : l'empreinte stockée
    désigne exactement la source qui a fourni le score retenu, jamais la
    dernière source ayant seulement déposé une preuve. Un score hérité sans
    provenance connue ne revendique aucune autorité : il reste soumis à
    l'ancienne règle du total le plus élevé.
    """
    if not payload_hash:
        return None
    row = (store.VeritasResultSource.query
           .filter_by(match_id=str(match_id), payload_hash=payload_hash)
           .first())
    if row is None:
        return None
    return _source_priority(row.source)


def _finished_hint(match):
    """Preuve explicite de fin ; aucune durée théorique n'est acceptée."""
    return bool(collector.finish_evidence(match))


def _as_float(value):
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _kickoff(value):
    try:
        timestamp = float(value)
        return dt.datetime.fromtimestamp(timestamp, dt.timezone.utc).replace(tzinfo=None) if timestamp else None
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def market_key_for(family, selection=None):
    family = str(family or "").lower()
    selection = str(selection or "").lower()
    if "double" in family or selection in ("1x", "12", "x2"):
        return "dc"
    if "pair" in family or "impair" in family or selection in ("even", "odd", "pair", "impair"):
        return "parity"
    if "btts" in family or "marquent" in family:
        return "btts"
    if "handicap" in family:
        return "handicap"
    if "score" in family:
        return "cs"
    # Totaux par équipe : le règlement VERITAS compare la ligne aux buts de
    # l'équipe visée, pas au total du match. On reconnaît donc la famille avant
    # le branchement générique « total », y compris les libellés canoniques
    # « Total équipe domicile/extérieur » et les formes anglaises ou à
    # soulignés utilisées par les moteurs.
    flat = family.replace("_", " ").replace("é", "e").replace("è", "e")
    team_total = any(token in flat for token in
                     ("individuel", "team total", "total equipe"))
    if team_total:
        if any(token in flat for token in ("domicile", "home")):
            return "tt_home"
        if any(token in flat for token in ("exterieur", "away")):
            return "tt_away"
        return "total"
    if "total" in family or selection in ("over", "under"):
        return "total"
    return "1x2"


def side_for(selection):
    side = str(selection or "").strip().lower()
    return {
        "home": "HOME", "1": "HOME", "away": "AWAY", "2": "AWAY", "draw": "DRAW", "x": "DRAW",
        "over": "OVER", "plus": "OVER", "under": "UNDER", "moins": "UNDER",
        "even": "PAIR", "pair": "PAIR", "odd": "IMPAIR", "impair": "IMPAIR",
        "yes": "YES", "oui": "YES", "no": "NO", "non": "NO",
        "1x": "1X", "12": "12", "x2": "X2",
    }.get(side, str(selection or "").strip().upper())


def selection_label(family, selection, home="Domicile", away="Extérieur", line=None):
    raw = str(selection or "").strip()
    key = raw.lower()
    labels = {"home": home, "1": home, "away": away, "2": away, "draw": "Match nul", "x": "Match nul",
              "even": "Pair", "pair": "Pair", "odd": "Impair", "impair": "Impair",
              "yes": "Oui", "no": "Non", "1x": "1X", "12": "12", "x2": "X2",
              "over": "Plus", "under": "Moins"}
    result = labels.get(key, raw)
    if key in ("over", "under") and line not in (None, ""):
        result += f" de {line} buts"
    return result


def _selection_label(pick):
    label = str(pick.selection or "").strip()
    home, away = str(pick.home or "–"), str(pick.away or "–")
    score = (f" {pick.home_score}-{pick.away_score}"
             if pick.home_score is not None and pick.away_score is not None else "")
    return f"{home} – {away}" + (f" ({label})" if label else "") + score


def _lost_selection_summary(picks, limit=2):
    lost = [pick for pick in picks if pick.status == "lost"]
    if not lost:
        return ""
    shown = " · ".join(_selection_label(pick) for pick in lost[:limit])
    extra = len(lost) - limit
    if extra > 0:
        shown += f" · +{extra} autre(s)"
    prefix = "Sélection perdue : " if len(lost) == 1 else "Sélections perdues : "
    return f"{prefix}{shown}. "


def _remember_snapshot(observation, label=EXTERNAL_SOURCE):
    """Garde la dernière photo externe d'un match, sans jamais la présenter comme une fin."""
    latest = (TrackingMatchObservation.query
              .filter_by(match_id=observation.match_id, source=label,
                         state="En cours")
              .order_by(TrackingMatchObservation.id.desc()).first())
    if latest is not None and (latest.home_score, latest.away_score) == (
            observation.home_score, observation.away_score):
        # Même score : la ligne reste unique, mais son horodatage suit la
        # dernière activité de l'API. Un match vivant n'est donc jamais
        # « figé » simplement parce que le score n'a pas changé.
        if observation.observed_at and observation.observed_at > latest.observed_at:
            latest.observed_at = observation.observed_at
        return False
    db.session.add(TrackingMatchObservation(
        match_id=observation.match_id, home_score=observation.home_score,
        away_score=observation.away_score, state="En cours",
        source=label, observed_at=observation.observed_at or _utcnow()))
    return True


def _promote_quiet_snapshots(now=None):
    """Transforme une photo externe figée en preuve de fin.

    L'API de résultats ne marque pas toujours `api_finished` : des matchs
    virtuels restent en `last_live_snapshot` avec leur score final. Quand la
    même photo n'a plus bougé pendant dix minutes, que le match a quitté le
    flux depuis cinq minutes et que le coup d'envoi date de huit minutes, ce
    score figé est le dernier observé : la sélection peut être réglée.
    """
    now = now or _utcnow()
    pending_ids = {row[0] for row in db.session.query(TrackedPrediction.match_id)
                   .filter(TrackedPrediction.status.in_(store.PENDING_STATES)).distinct().all()}
    if not pending_ids:
        return 0
    results = TrackingMatchResult.query.filter(
        TrackingMatchResult.match_id.in_(pending_ids),
        TrackingMatchResult.finish_marker.is_(None)).all()
    promoted = 0
    for row in results:
        snapshot = (TrackingMatchObservation.query
                    .filter(TrackingMatchObservation.match_id == row.match_id,
                            TrackingMatchObservation.source.in_(EXTERNAL_SOURCES),
                            TrackingMatchObservation.state == "En cours")
                    .order_by(TrackingMatchObservation.id.desc()).first())
        if snapshot is None or snapshot.home_score is None or snapshot.away_score is None:
            continue
        kickoff = row.kickoff
        if kickoff is None or now - kickoff < SNAPSHOT_MIN_AFTER_KICKOFF:
            continue
        if snapshot.observed_at is None or now - snapshot.observed_at < SNAPSHOT_QUIET:
            continue
        # Le flux doit avoir vu le match puis l'avoir lâché : une ligne
        # externe seule ne suffit pas à conclure.
        if row.last_seen_at is None or now - row.last_seen_at < SNAPSHOT_FEED_ABSENT:
            continue
        evidence = ("api_snapshot_quiet",
                    f"saved_at={snapshot.observed_at.isoformat()}",
                    f"feed_last_seen={row.last_seen_at.isoformat()}")
        row.home_score, row.away_score = snapshot.home_score, snapshot.away_score
        row.finished = True
        row.finish_marker = json.dumps(list(evidence), ensure_ascii=False)
        row.finish_observed_at = snapshot.observed_at
        db.session.add(TrackingMatchObservation(
            match_id=row.match_id, home_score=row.home_score, away_score=row.away_score,
            state="Terminé", source=snapshot.source, observed_at=now))
        store.audit(db.session, "result_confirmed_snapshot", "match", row.match_id,
                    {"evidence": list(evidence),
                     "score": [row.home_score, row.away_score]})
        promoted += 1
    return promoted


def _settle_saved_rows(pending_pushes=None, match_pushes=None):
    """Règle les sélections dont le match possède une preuve explicite de fin.

    Aucune durée, aucune absence du flux et aucun score partiel ne clôt une
    sélection : sans marqueur de fin, la ligne reste ouverte. Un coupon perdu
    n'arrête pas le règlement : chaque sélection est examinée pour elle-même.
    """
    _promote_quiet_snapshots()
    rows = TrackedPrediction.query.filter(
        TrackedPrediction.status.in_(store.PENDING_STATES)
    ).all()
    settled = 0
    touched = set()
    if rows:
        results = {r.match_id: r for r in TrackingMatchResult.query.filter(
            TrackingMatchResult.match_id.in_({p.match_id for p in rows})
        ).all()}
        for pick in rows:
            result = results.get(pick.match_id)
            if not result or not result.finish_marker:
                continue
            observation = store.observation_from_result(result)
            verdict = validator.validate_observation(observation)
            outcome = store.settle_pick_row(db.session, pick, observation, verdict,
                                            payload_hash=result.source_payload_hash or "")
            if outcome.get("created"):
                settled += 1
                if pick.coupon_id:
                    touched.add(pick.coupon_id)
    _resolve_vanished_picks(touched=touched)
    _refresh_coupons(pending_pushes, touched)
    _notify_followed_results(match_pushes)
    return settled


RESULT_ALERT_WINDOW = dt.timedelta(hours=6)


def _notify_followed_results(match_pushes=None):
    """Une alerte par résultat et par utilisateur qui suit ce match.

    Le message est d'abord écrit dans le centre de notifications : il reste
    consultable dans l'application même si le push n'a pas été délivré.
    """
    follows = db.session.query(UserMatchFollow.user_id, UserMatchFollow.match_id).all()
    if not follows:
        return 0
    ids = {match_id for _user_id, match_id in follows}
    results = {result.match_id: result for result in TrackingMatchResult.query.filter(
        TrackingMatchResult.match_id.in_(ids),
        TrackingMatchResult.finish_marker.isnot(None),
        TrackingMatchResult.home_score.isnot(None),
        TrackingMatchResult.away_score.isnot(None),
        TrackingMatchResult.finish_observed_at >= _utcnow() - RESULT_ALERT_WINDOW).all()}
    created = 0
    for user_id, match_id in follows:
        result = results.get(match_id)
        if result is None:
            continue
        score = f"{result.home_score}-{result.away_score}"
        event_key = f"match:{match_id}:{score}"
        if PushEvent.query.filter_by(user_id=user_id, event_key=event_key).first():
            continue
        db.session.add(PushEvent(user_id=user_id, event_key=event_key))
        title = f"Match terminé · {result.home} {result.home_score}–{result.away_score} {result.away}"
        message = (f"{result.league}. Score final {result.home_score}–{result.away_score}. "
                   f"Le suivi de votre match est à jour.")
        notification = Notification.query.filter_by(
            user_id=user_id, title=title, notification_type="match_result").first()
        if notification is None:
            notification = Notification(
                user_id=user_id, is_global=False, title=title, message=message,
                notification_type="match_result", priority="normal", display_duration=8000,
                is_read=False, created_by=user_id)
            db.session.add(notification)
        if match_pushes is not None:
            match_pushes.append({
                "user_id": user_id, "title": title, "message": message,
                "match_id": match_id, "score": score, "dedupe_key": event_key,
                "notification": notification,
            })
        created += 1
    return created


def notify_match_results(items):
    """Envoie les push de résultats une fois la transaction validée."""
    if not items:
        return
    from push_notifications import send_push_to_user

    for item in items:
        try:
            notification = item.get("notification")
            send_push_to_user(
                item["user_id"], item["title"], item["message"],
                route="tracking", channel="match",
                message_id=f"match-{item['match_id']}-{item['score']}",
                dedupe_key=item["dedupe_key"],
                notification_id=getattr(notification, "id", None))
        except Exception:
            # Une alerte manquée ne doit jamais annuler le suivi.
            continue


def _resolve_vanished_picks(now=None, touched=None):
    """Clôt en « non vérifiable » une sélection dont le match a quitté le flux.

    Ce n'est pas un résultat : ni gain ni perte n'est décidé, et aucun score
    n'est recopié sur la sélection — un score de match interrompu ressemblerait
    à un final. Le score réellement observé reste disponible comme score live
    sur la ligne de match. La ligne reste réexaminable (elle est dans
    PENDING_STATES) si une preuve de fin arrive plus tard. Sans cette sortie,
    une sélection dont le match disparaît du flux reste « en attente »
    indéfiniment et bloque son coupon.
    """
    now = now or _utcnow()
    pick_rows = TrackedPrediction.query.filter(
        TrackedPrediction.status.in_(("pending", "verifying"))).all()
    if not pick_rows:
        return 0
    results = {result.match_id: result for result in TrackingMatchResult.query.filter(
        TrackingMatchResult.match_id.in_({pick.match_id for pick in pick_rows})).all()}
    resolved = 0
    for pick in pick_rows:
        result = results.get(pick.match_id)
        if result is None or result.finish_marker:
            continue
        kickoff = result.kickoff or pick.kickoff
        last_seen = result.last_seen_at or pick.created_at
        if not kickoff or not last_seen:
            continue
        if now - kickoff < VANISHED_GRACE or now - last_seen < VANISHED_GRACE:
            continue
        pick.status = "unverifiable"
        pick.settled_by = "veritas-v1"
        pick.settled_at = now
        if touched is not None and pick.coupon_id:
            touched.add(pick.coupon_id)
        store.audit(db.session, "pick_unverifiable", "prediction", pick.id, {
            "reason": "match absent du flux sans preuve de fin",
            "kickoff": kickoff.isoformat(),
            "last_seen_at": last_seen.isoformat(),
            "live_score": (f"{result.home_score}-{result.away_score}"
                           if result.home_score is not None and result.away_score is not None else None),
        })
        resolved += 1
    return resolved


COUPON_STATUS_LABELS = {"won": "gagné", "lost": "perdu", "void": "remboursé / nul"}
DECIDED_COUPON_STATUSES = ("won", "lost", "void")
OPEN_PICK_STATUSES = ("pending", "verifying")
PICK_STATUS_LABELS = {"won": "gagnée", "lost": "perdue", "void": "annulée",
                      "unknown": "à vérifier", "unverifiable": "non vérifiable",
                      "review_required": "en revue", "half_won": "demi-gagnée",
                      "half_lost": "demi-perdue"}


def _bilan(statuses, final=True):
    parts = [f"{statuses.count('won')} gagné(s)",
             f"{statuses.count('lost')} perdu(s)",
             f"{statuses.count('void')} nul(s)"]
    if statuses.count("unverifiable"):
        parts.append(f"{statuses.count('unverifiable')} non vérifiable(s)")
    if statuses.count("unknown"):
        parts.append(f"{statuses.count('unknown')} à vérifier")
    if statuses.count("review_required"):
        parts.append(f"{statuses.count('review_required')} en revue")
    return f"{'Bilan' if final else 'Bilan provisoire'} : " + ", ".join(parts)


def _late_selections(picks, announced_at, limit=3):
    late = [pick for pick in picks
            if pick.settled_at and announced_at and pick.settled_at > announced_at]
    if not late:
        return ""
    shown = " · ".join(
        f"{_selection_label(pick)} ({PICK_STATUS_LABELS.get(pick.status, pick.status)})"
        for pick in late[:limit])
    extra = len(late) - limit
    return shown + (f" · +{extra} autre(s)" if extra > 0 else "")


def _announce_remaining_checks(coupon, picks, statuses, pending_pushes=None):
    """Signale que les sélections laissées ouvertes au moment du verdict sont réglées.

    Le premier message part dès la perte et n'annonce donc qu'un bilan partiel.
    Sans ce second message, l'utilisateur n'a aucun retour sur les matchs qui
    étaient encore en cours : le coupon reste perdu, mais le reste du travail
    de vérification doit rester visible.
    """
    announced = (Notification.query
                 .filter(Notification.user_id == coupon.user_id,
                         Notification.notification_type == "coupon_result",
                         Notification.title.like(f"Coupon {coupon.code} : %"))
                 .order_by(Notification.id.asc()).first())
    detail = _late_selections(picks, announced.created_at if announced else None)
    if not detail:
        return
    title = f"Coupon {coupon.code} : vérification terminée"
    if Notification.query.filter_by(user_id=coupon.user_id, title=title,
                                    notification_type="coupon_result").first():
        return
    message = (f"Les sélections restantes du coupon {coupon.code} ont été vérifiées : "
               f"{detail}. {_bilan(statuses)}. Consultez le détail de chaque match "
               f"dans l’historique.")
    notification = Notification(
        user_id=coupon.user_id, is_global=False, title=title, message=message,
        notification_type="coupon_result", priority="normal", display_duration=8000,
        is_read=False, created_by=coupon.user_id,
    )
    db.session.add(notification)
    if pending_pushes is not None:
        pending_pushes.append({
            "user_id": coupon.user_id, "code": coupon.code,
            "status": "final", "title": title, "message": message,
            "notification": notification,
        })


def _refresh_coupons(pending_pushes=None, touched=None, coupon_ids=None):
    # Le collecteur réel ne recalcule que ses coupons ; les appels existants
    # gardent exactement leur périmètre historique quand coupon_ids est absent.
    query = TrackingCoupon.query
    if coupon_ids is not None:
        query = query.filter(TrackingCoupon.id.in_(set(coupon_ids)))
    for coupon in query.all():
        previous_status = coupon.status
        coupon_picks = list(coupon.picks.all())
        statuses = [pick.status for pick in coupon_picks]
        half = any(status in ("half_won", "half_lost") for status in statuses)
        if statuses and all(status == "won" for status in statuses):
            coupon.status = "won"
        elif any(status in ("lost", "half_lost") for status in statuses):
            coupon.status = "lost"
        elif statuses and all(status in ("won", "void") for status in statuses):
            coupon.status = "void"
        elif statuses and half:
            # Un demi-gain ou une demi-perte ne se convertit pas en coupon binaire.
            coupon.status = "unknown"
        elif statuses and all(status in ("won", "void", "unknown", "unverifiable", "review_required")
                              for status in statuses):
            coupon.status = "unknown"
        else:
            coupon.status = "pending"
        if not coupon.user_id or coupon.status not in DECIDED_COUPON_STATUSES:
            continue
        open_count = sum(1 for status in statuses if status in OPEN_PICK_STATUSES)
        if previous_status not in DECIDED_COUPON_STATUSES:
            title = f"Coupon {coupon.code} : {COUPON_STATUS_LABELS[coupon.status]}"
            # La première sélection perdue suffit à faire perdre le coupon :
            # le message nomme donc le pari fautif plutôt que de compter les échecs.
            lost_detail = _lost_selection_summary(coupon_picks) if coupon.status == "lost" else ""
            message = (f"Votre coupon {coupon.code} est {COUPON_STATUS_LABELS[coupon.status]}. "
                       f"{lost_detail}{_bilan(statuses, final=not open_count)}"
                       + (f" ; {open_count} sélection(s) encore en vérification." if open_count
                          else ".")
                       + " Consultez le détail de chaque match dans l’historique.")
            duplicate = Notification.query.filter_by(
                user_id=coupon.user_id, title=title, notification_type="coupon_result").first()
            if not duplicate:
                notification = Notification(
                    user_id=coupon.user_id, is_global=False, title=title, message=message,
                    notification_type="coupon_result", priority="normal", display_duration=8000,
                    is_read=False, created_by=coupon.user_id,
                )
                db.session.add(notification)
                if pending_pushes is not None:
                    pending_pushes.append({
                        "user_id": coupon.user_id, "code": coupon.code,
                        "status": coupon.status, "title": title, "message": message,
                        "notification": notification,
                    })
        elif not open_count and coupon.id in (touched or ()):
            _announce_remaining_checks(coupon, coupon_picks, statuses, pending_pushes)
    return None


def notify_settled_coupons(items):
    """Envoie les push de coupons réglés une fois la transaction validée."""
    if not items:
        return
    from push_notifications import send_push_to_user

    for item in items:
        try:
            notification = item.get("notification")
            send_push_to_user(
                item["user_id"], item["title"], item["message"],
                route="history", channel="coupon",
                message_id=f"coupon-{item['code']}-{item['status']}",
                dedupe_key=f"coupon:{item['code']}:{item['status']}",
                notification_id=getattr(notification, "id", None))
        except Exception:
            # Un échec push ne doit jamais annuler le règlement des coupons.
            continue


def announce_coupon_created(user_id, coupon, picks, market_label="Automatique", risk_threshold=None):
    """Confirme le coupon enregistré avec les options retenues par le système.

    Le push n'est émis que si le compte possède un appareil FCM actif ; le
    centre d'alertes ne reçoit une ligne que dans ce cas pour éviter de doublonner
    ce que l'historique affiche déjà.
    """
    if not user_id or coupon is None:
        return None
    from push_notifications import send_push_to_user

    legs = []
    for pick in picks or []:
        if not isinstance(pick, dict):
            continue
        home = str(pick.get("home") or "–").strip()
        away = str(pick.get("away") or "–").strip()
        label = str(pick.get("display_selection") or pick.get("selection") or "").strip()
        if label.lower() in {home.lower(), away.lower()}:
            label = ""  # un pari 1X2 répète déjà le nom de l'équipe
        legs.append(f"{home} – {away}" + (f" · {label}" if label else ""))
    count = coupon.match_count or len(legs)
    summary = [f"{count} sélection" + ("s" if count > 1 else ""), str(market_label or "Automatique")]
    try:
        if risk_threshold:
            summary.append(f"seuil ≥{int(round(float(risk_threshold)))} %")
    except (TypeError, ValueError):
        pass
    if coupon.total_odds:
        summary.append("cote " + f"{coupon.total_odds:.2f}".replace(".", ","))
    message = " · ".join(summary)
    if legs:
        message += "\n" + " · ".join(legs[:3])
        if len(legs) > 3:
            message += f" · +{len(legs) - 3} autre(s)"
    title = f"Coupon {coupon.code} enregistré"
    notification = Notification.query.filter_by(
        user_id=user_id, title=title, notification_type="coupon_created").first()
    created = notification is None
    if created:
        notification = Notification(
            user_id=user_id, is_global=False, title=title, message=message,
            notification_type="coupon_created", priority="normal", display_duration=6000,
            is_read=False, created_by=user_id)
        db.session.add(notification)
        # L'identifiant part avec le push : le tap ouvrira ce message précis.
        db.session.flush()
    push = send_push_to_user(
        user_id, title, message[:900], route="history", channel="coupon",
        message_id=f"coupon-created-{coupon.code}",
        dedupe_key=f"coupon:{coupon.code}:created",
        notification_id=notification.id)
    if not push.get("attempted"):
        # Aucun push émis : le centre ne garde pas une ligne orpheline.
        if created:
            db.session.delete(notification)
            db.session.commit()
        return push
    if created:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
    return push


def _record_match_results(fixtures, observed_at=None, source="888Starz"):
    """Enregistre l'état observé, sans jamais inventer score ni fin de match."""
    now = observed_at.replace(tzinfo=None) if observed_at and observed_at.tzinfo else (observed_at or _utcnow())
    report = collector.collect([m for m in (fixtures or []) if isinstance(m, dict)],
                               observed_at=now, source=source)
    for observation in report.observations:
        match_id = observation.match_id
        row = db.session.get(TrackingMatchResult, match_id)
        if row is None:
            row = TrackingMatchResult(match_id=match_id, home=observation.home,
                                      away=observation.away, league=observation.league)
            db.session.add(row)
        row.home, row.away = observation.home, observation.away
        row.league = observation.league or row.league
        row.kickoff = observation.kickoff or row.kickoff
        had_final = bool(row.finish_marker)

        if observation.finished:
            if not row.finish_marker:
                row.finish_marker = json.dumps(list(observation.finish_evidence), ensure_ascii=False)
                row.finish_observed_at = now
                row.source_payload_hash = observation.raw_hash
                row.finished = True
                store.record_provenance(db.session, observation, source=source)
                store.audit(db.session, "result_confirmed", "match", match_id,
                            {"evidence": list(observation.finish_evidence),
                             "score": [observation.home_score, observation.away_score]})
            elif (observation.scores_ready and row.home_score is not None
                  and (observation.home_score, observation.away_score) != (row.home_score, row.away_score)):
                store.enqueue_review(db.session, match_id, "scores finaux contradictoires",
                                     detail={"stored": [row.home_score, row.away_score],
                                             "observed": [observation.home_score, observation.away_score],
                                             "payload_hash": observation.raw_hash})

        if observation.scores_ready and not had_final:
            # Tant qu'aucune fin n'est prouvée, le score observé reste courant :
            # c'est celui du passage qui apporte la preuve de fin qui fait foi,
            # même si un but tombe dans la même réponse que le marqueur.
            row.home_score, row.away_score = observation.home_score, observation.away_score
        elif observation.scores_ready and (row.home_score is None or row.away_score is None):
            # Un final prouvé sans score lisible était figé sans résultat :
            # toute observation ultérieure du même score le complète.
            row.home_score, row.away_score = observation.home_score, observation.away_score
            store.audit(db.session, "result_score_backfilled", "match", match_id,
                        {"source": source, "score": [row.home_score, row.away_score],
                         "payload_hash": observation.raw_hash})

        now_epoch = now.replace(tzinfo=dt.timezone.utc).timestamp()
        if row.finish_marker:
            state = "Terminé"
        elif row.kickoff and row.kickoff.replace(tzinfo=dt.timezone.utc).timestamp() > now_epoch:
            state = "À venir"
        elif observation.started:
            state = "En cours"
        else:
            state = "En attente"
        last_observation = (TrackingMatchObservation.query.filter_by(match_id=match_id)
                            .order_by(TrackingMatchObservation.id.desc()).first())
        changed = (last_observation is None or
                   (last_observation.home_score, last_observation.away_score, last_observation.state) !=
                   (row.home_score, row.away_score, state))
        if changed and (row.home_score is not None or row.away_score is not None or row.finish_marker):
            db.session.add(TrackingMatchObservation(
                match_id=match_id, home_score=row.home_score, away_score=row.away_score,
                state=state, source=source, observed_at=now))
        if row.last_seen_at is None or now > row.last_seen_at:
            row.last_seen_at = now
    return len(report.finished)


def record_external_results(observations, source=results_api.SOURCE_NAME,
                            label=EXTERNAL_SOURCE):
    """Complète les résultats des matchs suivis avec une preuve externe.

    Un match est « suivi » s'il porte une sélection encore ouverte ou s'il est
    dans la liste de surveillance d'un utilisateur. Aucune ligne n'est créée
    pour un match étranger. En cas de score final différent, le total le plus
    élevé fait foi : un score ne peut que monter, donc le plus haut est la fin
    la plus récente. À total égal, la répartition ne peut pas être tranchée et
    part en revue.
    """
    pending_ids = {row[0] for row in db.session.query(TrackedPrediction.match_id)
                   .filter(TrackedPrediction.status.in_(store.PENDING_STATES))
                   .distinct().all()}
    pending_ids.update(row[0] for row in db.session.query(UserMatchFollow.match_id)
                       .distinct().all())
    imported = 0
    for observation in observations:
        if not observation.scores_ready:
            continue
        if observation.match_id not in pending_ids:
            continue
        row = db.session.get(TrackingMatchResult, observation.match_id)
        if row is None:
            # Une photo externe seule ne crée pas de ligne : sans passage du
            # flux, l'absence du match ne peut pas être constatée.
            if not observation.finished:
                continue
            row = TrackingMatchResult(match_id=observation.match_id, home=observation.home,
                                      away=observation.away,
                                      league=observation.league or "Football virtuel")
            db.session.add(row)
        row.home = row.home or observation.home
        row.away = row.away or observation.away
        row.league = observation.league or row.league
        row.kickoff = observation.kickoff or row.kickoff
        observed_at = observation.observed_at or _utcnow()

        if not observation.finished:
            # Photo de match en cours : elle sert de dernière preuve connue
            # si l'API cesse de la mettre à jour, jamais de fin immédiate.
            if not row.finish_marker:
                _remember_snapshot(observation, label=label)
            continue

        if row.finish_marker:
            if row.home_score is None or row.away_score is None:
                # Le flux a prouvé la fin sans publier le score : l'API de
                # résultats complète le final sans contredire la preuve.
                row.home_score, row.away_score = observation.home_score, observation.away_score
                row.finished = True
                row.source_payload_hash = row.source_payload_hash or observation.raw_hash
                store.record_provenance(db.session, observation,
                                        evidence=observation.finish_evidence, source=source)
                store.audit(db.session, "result_score_backfilled", "match", observation.match_id,
                            {"source": source, "score": [row.home_score, row.away_score],
                             "payload_hash": observation.raw_hash})
                latest = (TrackingMatchObservation.query
                          .filter_by(match_id=observation.match_id)
                          .order_by(TrackingMatchObservation.id.desc()).first())
                if (latest is None or (latest.home_score, latest.away_score) !=
                        (row.home_score, row.away_score)):
                    db.session.add(TrackingMatchObservation(
                        match_id=observation.match_id, home_score=row.home_score,
                        away_score=row.away_score, state="Terminé",
                        source=label, observed_at=observed_at))
                imported += 1
            elif (observation.home_score, observation.away_score) != (row.home_score, row.away_score):
                stored_score = (row.home_score, row.away_score)
                observed_score = (observation.home_score, observation.away_score)
                stored_priority = _stored_priority(observation.match_id,
                                                   row.source_payload_hash)
                observed_priority = _source_priority(source)
                if stored_priority is not None and observed_priority > stored_priority:
                    # Source secondaire : elle ne remplace jamais la version
                    # d'une source plus autoritaire. Sa preuve est conservée,
                    # le désaccord part en revue au lieu d'être arbitré ici.
                    store.record_provenance(db.session, observation,
                                            evidence=observation.finish_evidence, source=source)
                    store.enqueue_review(db.session, observation.match_id,
                                         "score contredit par une source secondaire",
                                         detail={"stored": list(stored_score),
                                                 "observed": list(observed_score),
                                                 "source": source,
                                                 "observed_priority": observed_priority,
                                                 "stored_priority": stored_priority,
                                                 "payload_hash": observation.raw_hash})
                else:
                    if stored_priority is not None and observed_priority < stored_priority:
                        rule = "source plus autoritaire"
                    elif sum(observed_score) > sum(stored_score):
                        # Un score ne peut que monter : le total le plus élevé
                        # est la fin la plus récente, c'est donc la vraie fin.
                        rule = "total le plus élevé"
                    else:
                        rule = None
                    if rule is None:
                        if sum(observed_score) < sum(stored_score):
                            # Le score stocké est déjà plus avancé : rien à corriger.
                            store.record_provenance(db.session, observation,
                                                    evidence=observation.finish_evidence,
                                                    source=source)
                        else:
                            # Même total, répartition différente : le total ne tranche pas.
                            store.enqueue_review(db.session, observation.match_id,
                                                 "scores finaux contradictoires",
                                                 detail={"stored": list(stored_score),
                                                         "observed": list(observed_score),
                                                         "source": source,
                                                         "payload_hash": observation.raw_hash})
                    else:
                        row.home_score, row.away_score = observed_score
                        row.source_payload_hash = observation.raw_hash
                        store.record_provenance(db.session, observation,
                                                evidence=observation.finish_evidence, source=source)
                        store.audit(db.session, "result_score_corrected", "match",
                                    observation.match_id,
                                    {"source": source, "stored": list(stored_score),
                                     "adopted": list(observed_score), "rule": rule})
                        if rule == "source plus autoritaire" and sum(observed_score) < sum(stored_score):
                            # Correction à la baisse : la progression naturelle
                            # ne l'explique pas, un humain doit la voir.
                            store.enqueue_review(db.session, observation.match_id,
                                                 "score corrigé à la baisse par une source plus autoritaire",
                                                 detail={"stored": list(stored_score),
                                                         "observed": list(observed_score),
                                                         "source": source,
                                                         "payload_hash": observation.raw_hash})
                        latest = (TrackingMatchObservation.query
                                  .filter_by(match_id=observation.match_id)
                                  .order_by(TrackingMatchObservation.id.desc()).first())
                        if (latest is None or (latest.home_score, latest.away_score) != observed_score):
                            db.session.add(TrackingMatchObservation(
                                match_id=observation.match_id, home_score=observation.home_score,
                                away_score=observation.away_score, state="Terminé",
                                source=label, observed_at=observed_at))
                        imported += 1
            else:
                store.record_provenance(db.session, observation,
                                        evidence=observation.finish_evidence, source=source)
            if row.last_seen_at is None or observed_at > row.last_seen_at:
                row.last_seen_at = observed_at
            continue

        row.home_score, row.away_score = observation.home_score, observation.away_score
        row.finished = True
        row.finish_marker = json.dumps(list(observation.finish_evidence or (f"source={source}",)),
                                       ensure_ascii=False)
        row.finish_observed_at = observed_at
        row.source_payload_hash = observation.raw_hash
        if row.last_seen_at is None or observed_at > row.last_seen_at:
            row.last_seen_at = observed_at
        store.record_provenance(db.session, observation,
                                evidence=observation.finish_evidence, source=source)
        store.audit(db.session, "result_confirmed", "match", observation.match_id,
                    {"source": source, "evidence": list(observation.finish_evidence),
                     "score": [observation.home_score, observation.away_score]})
        latest = (TrackingMatchObservation.query.filter_by(match_id=observation.match_id)
                  .order_by(TrackingMatchObservation.id.desc()).first())
        if (latest is None or latest.state != "Terminé"
                or (latest.home_score, latest.away_score) !=
                (observation.home_score, observation.away_score)):
            db.session.add(TrackingMatchObservation(
                match_id=observation.match_id, home_score=observation.home_score,
                away_score=observation.away_score, state="Terminé",
                source=label, observed_at=observed_at))
        imported += 1
    return imported


def _reconcile_archived_results(current_match_ids=()):
    """Use a locally archived final score when a followed/picked match left the feed."""
    missing_ids = {row[0] for row in db.session.query(TrackedPrediction.match_id)
                   .filter(TrackedPrediction.status.in_(store.PENDING_STATES)).distinct().all()}
    missing_ids.update(row[0] for row in db.session.query(UserMatchFollow.match_id).distinct().all())
    missing_ids.difference_update(str(match_id) for match_id in current_match_ids)
    numeric_ids = {}
    for match_id in missing_ids:
        try:
            numeric_ids[int(match_id)] = match_id
        except (TypeError, ValueError):
            continue
    if not numeric_ids:
        return 0
    archived = MatchArchive.query.filter(MatchArchive.match_id.in_(numeric_ids)).all()
    final_statuses = {"termine", "terminé", "finished", "ended", "ft", "full time"}
    reconciled = 0
    for archived_match in archived:
        home_score, away_score = archived_match.score_final_equipe_1, archived_match.score_final_equipe_2
        # Correspondance exacte : « finale » ou « demi-finale » ne sont pas des fins.
        is_final = normalise_name(archived_match.statut_final) in final_statuses
        if home_score is None or away_score is None or not is_final:
            continue
        match_id = numeric_ids.get(archived_match.match_id)
        if not match_id:
            continue
        result = TrackingMatchResult.query.get(match_id)
        if result is None:
            result = TrackingMatchResult(match_id=match_id, home=archived_match.equipe_1,
                                         away=archived_match.equipe_2, league=archived_match.ligue)
            db.session.add(result)
        result.home, result.away = archived_match.equipe_1, archived_match.equipe_2
        result.league = archived_match.ligue or result.league
        result.kickoff = archived_match.date_heure_match or result.kickoff
        result.home_score, result.away_score, result.finished = home_score, away_score, True
        if not result.finish_marker:
            # L'archive locale est une source de preuve à part entière : elle est
            # nommée telle quelle, jamais présentée comme une observation du flux.
            result.finish_marker = json.dumps([f"Archive locale: {archived_match.statut_final}"],
                                              ensure_ascii=False)
            result.finish_observed_at = archived_match.updated_at or archived_match.created_at or _utcnow()
        observed_at = archived_match.updated_at or archived_match.created_at or _utcnow()
        latest = (TrackingMatchObservation.query.filter_by(match_id=match_id)
                  .order_by(TrackingMatchObservation.id.desc()).first())
        if (latest is None or (latest.home_score, latest.away_score, latest.state) !=
                (home_score, away_score, "Terminé")):
            db.session.add(TrackingMatchObservation(
                match_id=match_id, home_score=home_score, away_score=away_score,
                state="Terminé", source="Archive locale", observed_at=observed_at))
        reconciled += 1
    return reconciled


def refresh_saved_results(matches, stale=False, observed_at=None, source=None):
    """Refresh and settle existing coupon picks without generating new predictions."""
    fixtures = [m for m in (matches or []) if isinstance(m, dict) and m.get("I") and m.get("O1") and m.get("O2")]
    if source is None:
        source = "1xBet SEGA" if fixtures and all(m.get("SEGA") for m in fixtures) else "888Starz"
    _record_match_results(fixtures, observed_at=observed_at if stale else None, source=source)
    reconciled = _reconcile_archived_results(str(match.get("I")) for match in fixtures)
    pending_pushes = []
    match_pushes = []
    settled = _settle_saved_rows(pending_pushes, match_pushes)
    db.session.commit()
    notify_settled_coupons(pending_pushes)
    notify_match_results(match_pushes)
    return {"matches": len(fixtures), "settled": settled, "reconciled": reconciled}


def fast_poll_candidates(now=None):
    """Matchs suivis dont la fin approche, à photographier plus souvent.

    Un match est candidat s'il porte une sélection encore ouverte ou figure
    dans une liste de surveillance, qu'aucune preuve de fin n'est stockée, et
    que son coup d'envoi le place dans la fenêtre de fin — ou qu'il est encore
    visible récemment dans le flux (match retardé). L'heure ne sert qu'à
    choisir la cadence : elle ne prouve ni score ni fin.
    """
    now = now or _utcnow()
    window_start = now - FAST_POLL_HARD_CAP
    window_end = now - FAST_POLL_MIN_AFTER_KICKOFF
    watched = {}
    for match_id, kickoff in db.session.query(
            TrackedPrediction.match_id, TrackedPrediction.kickoff).filter(
                TrackedPrediction.status.in_(store.PENDING_STATES),
                TrackedPrediction.kickoff.isnot(None),
                TrackedPrediction.kickoff >= window_start,
                TrackedPrediction.kickoff <= window_end,
            ).distinct():
        if match_id:
            watched.setdefault(str(match_id), kickoff)
    for match_id, kickoff in db.session.query(
            UserMatchFollow.match_id, UserMatchFollow.kickoff).filter(
                UserMatchFollow.kickoff.isnot(None),
                UserMatchFollow.kickoff >= window_start,
                UserMatchFollow.kickoff <= window_end,
            ).distinct():
        if match_id:
            watched.setdefault(str(match_id), kickoff)
    if not watched:
        return []
    results = {row.match_id: row for row in TrackingMatchResult.query.filter(
        TrackingMatchResult.match_id.in_(watched)).all()}
    candidates = []
    for match_id, scheduled in watched.items():
        row = results.get(match_id)
        if row is not None and row.finish_marker:
            continue
        kickoff = (row.kickoff if row is not None else None) or scheduled
        if kickoff is None:
            continue
        elapsed = now - kickoff
        if elapsed < FAST_POLL_MIN_AFTER_KICKOFF:
            continue
        if elapsed <= FAST_POLL_MAX_AFTER_KICKOFF:
            candidates.append(match_id)
        elif (elapsed <= FAST_POLL_HARD_CAP and row is not None
              and row.last_seen_at is not None
              and now - row.last_seen_at <= FAST_POLL_VISIBLE_GRACE):
            candidates.append(match_id)
    return sorted(candidates)


def open_match_ids(limit=results_api.MAX_IDS_PER_PASS, now=None):
    """Identifiants dont la preuve de fin reste à trouver.

    Deux étages, dans cet ordre : les matchs déjà commencés depuis peu, puis une
    part limitée du vieux dossier en attente. Les sélections ouvertes passent
    avant les simples surveillances : une sélection attend un règlement, donc une
    notification, là où un match suivi attend une information. Le premier étage
    est trié du coup d'envoi le plus ancien : quand le quota lie, la priorité va
    au match le plus probablement déjà terminé. Aucune fenêtre de date n'est
    envoyée au service externe — il filtre ses lignes sur le coup
    d'envoi et non sur l'heure de sauvegarde, donc une fin enregistrée
    tardivement sortirait d'une fenêtre courte ; l'horloge ne sert qu'à trier
    chez nous.
    """
    if limit <= 0:
        return []
    now = now or _utcnow()
    horizon = now - PROOF_FRESH_WINDOW
    ids = []
    seen = set()

    def collect(rows):
        """Ajoute les identifiants vus pour la première fois ; False si le quota est atteint."""
        for (match_id,) in rows:
            key = str(match_id or "").strip()
            if key and key not in seen:
                seen.add(key)
                ids.append(key)
                if len(ids) >= limit:
                    return False
        return True

    open_pick = db.session.query(TrackedPrediction.match_id).filter(
        TrackedPrediction.status.in_(store.PENDING_STATES),
        TrackedPrediction.match_id.isnot(None))

    if not collect(open_pick.filter(TrackedPrediction.kickoff.isnot(None),
                                    TrackedPrediction.kickoff <= now,
                                    TrackedPrediction.kickoff >= horizon)
                  .group_by(TrackedPrediction.match_id)
                  .order_by(func.max(TrackedPrediction.kickoff))
                  .all()):
        return ids

    backlog = min(PROOF_BACKLOG_QUOTA, limit - len(ids))
    if backlog > 0:
        collect(open_pick.filter(TrackedPrediction.kickoff.isnot(None),
                                 TrackedPrediction.kickoff < horizon)
                .group_by(TrackedPrediction.match_id)
                .order_by(func.min(TrackedPrediction.created_at))
                .limit(backlog).all())
    if len(ids) >= limit:
        return ids

    if not collect(db.session.query(UserMatchFollow.match_id)
                   .filter(UserMatchFollow.match_id.isnot(None))
                   .group_by(UserMatchFollow.match_id)
                   .order_by(func.max(UserMatchFollow.id).desc())
                   .all()):
        return ids

    # Dernier repli : les sélections ouvertes dont le coup d'envoi est à venir
    # ou absent. Elles n'ont rien à prouver maintenant, mais le service externe
    # peut avoir avancé plus vite que notre flux.
    collect(open_pick.filter((TrackedPrediction.kickoff.is_(None)) |
                             (TrackedPrediction.kickoff > now))
            .group_by(TrackedPrediction.match_id)
            .order_by(func.min(TrackedPrediction.created_at))
            .limit(limit - len(ids)).all())
    return ids


def open_match_refs(limit=results_api.MAX_IDS_PER_PASS, now=None):
    """Références complètes (identifiant, équipes, coup d'envoi) à prouver.

    `open_match_ids` ne rend que les identifiants ; FC Arena se lit par date de
    coup d'envoi et par équipe, donc la référence doit aussi porter ces champs.
    La sélection ouverte passe avant le suivi et avant la dernière ligne de
    résultat, car c'est elle qui attend un règlement.

    Le bookmaker, lui, se lit par coup d'envoi à la seconde et par championnat :
    `kickoff_ts` et `league` sont ajoutés pour que la même référence serve aux
    deux sources sans en reconstruire une seconde.
    """
    ids = open_match_ids(limit=limit, now=now)
    if not ids:
        return []
    details = {}
    for row in TrackingMatchResult.query.filter(TrackingMatchResult.match_id.in_(ids)).all():
        details[str(row.match_id)] = row
    for row in UserMatchFollow.query.filter(UserMatchFollow.match_id.in_(ids)).all():
        details.setdefault(str(row.match_id), row)
    for row in TrackedPrediction.query.filter(
            TrackedPrediction.match_id.in_(ids),
            TrackedPrediction.status.in_(store.PENDING_STATES)).all():
        details[str(row.match_id)] = row
    refs = fc_arena.refs_from_picks([details[key] for key in ids if key in details])
    for ref in refs:
        row = details.get(str(ref.get("match_id")))
        kickoff = getattr(row, "kickoff", None)
        if isinstance(kickoff, dt.datetime):
            ref["kickoff_ts"] = (kickoff - dt.datetime(1970, 1, 1)).total_seconds()
        ref["league"] = getattr(row, "league", "") or ""
    return refs


def sync_tracking(matches, analyzer, analyze_limit=3, stale=False, observed_at=None):
    now = _utcnow()
    fixtures = [m for m in matches if isinstance(m, dict) and m.get("I") and m.get("O1") and m.get("O2")]
    _record_match_results(fixtures, observed_at=observed_at if stale else None)
    reconciled = _reconcile_archived_results(str(match.get("I")) for match in fixtures)
    db.session.commit()

    now_epoch = now.replace(tzinfo=dt.timezone.utc).timestamp()
    upcoming = sorted((m for m in fixtures if not stale and not _finished_hint(m)
                       and (_as_float(m.get("S")) or 0) > now_epoch + 30),
                      key=lambda m: _as_float(m.get("S")) or 0)
    already = {row[0] for row in db.session.query(TrackedPrediction.match_id)
               .filter(TrackedPrediction.source == "auto").distinct().all()}
    todo = [m for m in upcoming if str(m["I"]) not in already]
    saved = 0
    analyzed = min(len(todo), max(0, int(analyze_limit)))
    cursor = TrackingSyncState.query.get("auto_track_cursor")
    try:
        offset = int(cursor.value) % len(todo) if cursor and todo else 0
    except (TypeError, ValueError):
        offset = 0
    batch = [todo[(offset + index) % len(todo)] for index in range(analyzed)] if todo else []
    for match in batch:
        try:
            analysis = analyzer(match)
        except Exception:
            continue
        recommendations = analysis.get("recommendations", []) if isinstance(analysis, dict) else []
        consensus = [p for p in recommendations if p.get("provider_count", 0) >= 2]
        if not consensus:
            continue
        pick = max(consensus, key=lambda p: (p.get("provider_count", 0), p.get("probability", 0)))
        family, selection = pick.get("family", "Marché"), pick.get("selection", "")
        probability = _as_float(pick.get("probability")) or 0
        # Le prix réellement proposé au moment de la décision est relevé ici, avec
        # la sélection. Sans lui, un suivi automatique ne peut jamais être
        # comparé à la cote qu'il aurait fallu jouer, et le bilan reste muet.
        quote = resolve_market_quote(match, family, selection, pick.get("line"))
        tracked_odds = (_as_float(pick.get("book_odds"))
                        or (_as_float(quote.get("odds")) if quote.get("status") == "matched" else None))
        quote_snapshot = {
            "source": "Starz Relay Dash" if tracked_odds else None,
            "indicator": quote.get("indicator"),
            "status": quote.get("status") if tracked_odds else "unavailable",
            "market": str(family), "selection": str(selection),
            "line": _as_float(pick.get("line")), "odds": tracked_odds,
            "captured_at": analysis.get("generated_at"),
        }
        db.session.add(TrackedPrediction(
            match_id=str(match["I"]), home=str(match["O1"]), away=str(match["O2"]),
            league=str(match.get("LE") or match.get("L") or "Football virtuel"),
            kickoff=_kickoff(match.get("S")), market=str(family), market_key=market_key_for(family, selection),
            selection=selection_label(family, selection, str(match["O1"]), str(match["O2"]), pick.get("line")),
            side=side_for(selection), line=_as_float(pick.get("line")),
            probability=probability, fair_odds=_as_float(pick.get("fair_odds")),
            book_odds=tracked_odds, market_quote_snapshot=json.dumps(quote_snapshot, ensure_ascii=False),
            provider_count=int(pick.get("provider_count") or 0),
            provider_total=int(pick.get("provider_total") or 0),
            confidence=_as_float(pick.get("confidence")), engine="consensus-v1", source="auto"))
        saved += 1
    if todo:
        if cursor is None:
            cursor = TrackingSyncState(key="auto_track_cursor", value="0")
            db.session.add(cursor)
        cursor.value = str((offset + max(1, analyzed)) % len(todo))
    pending_pushes = []
    match_pushes = []
    settled = _settle_saved_rows(pending_pushes, match_pushes)
    db.session.commit()
    notify_settled_coupons(pending_pushes)
    notify_match_results(match_pushes)
    return {"matches": len(fixtures), "analyzed": analyzed, "saved": saved,
            "settled": settled, "reconciled": reconciled}


def save_coupon(user_id, picks, market="Automatique"):
    if not picks:
        return None
    code = "SH-" + secrets.token_hex(4).upper()
    probabilities = []
    combined_odds = 1.0
    has_all_real_odds = True
    for pick in picks:
        # Une jambe PES sans probabilité (moteur indisponible) ne doit pas
        # afficher un 0 % qui n'a jamais été calculé dans la moyenne du coupon.
        probability = _as_float(pick.get("probability"))
        if probability is not None:
            probabilities.append(probability / 100 if probability > 1 else probability)
        odds = _as_float(pick.get("book_odds"))
        if odds and odds > 1:
            combined_odds *= odds
        else:
            has_all_real_odds = False
    coupon = TrackingCoupon(code=code, user_id=user_id, market=str(market or "Automatique"),
                           match_count=len(picks), total_odds=combined_odds if has_all_real_odds else None,
                           avg_probability=(sum(probabilities) / len(probabilities)
                                            if probabilities else None), status="pending")
    db.session.add(coupon)
    db.session.flush()
    for pick in picks:
        family = pick.get("market") or market
        selection = pick.get("raw_selection") or pick.get("side") or pick.get("selection") or ""
        display_selection = pick.get("display_selection") or selection_label(
            family, selection, str(pick.get("home") or "Domicile"), str(pick.get("away") or "Extérieur"), pick.get("line"))
        prob = _as_float(pick.get("probability")) or 0
        if prob > 1:
            prob /= 100
        quote_snapshot = {
            "source": ("Cotes bookmaker PES" if pick.get("odds_only")
                       else ("PES · flux bookmaker" if pick.get("is_pes")
                             else ("Cotes du flux SEGA" if (
                                 pick.get("is_sega") or
                                 "SEGA" in str(pick.get("prediction_engine") or
                                               pick.get("engine") or "").upper())
                                   else ("Starz Relay Dash" if pick.get("book_odds") else None)))),
            "indicator": pick.get("bookmaker_market_indicator"),
            "status": pick.get("bookmaker_market_status") or (
                "matched" if pick.get("book_odds") else "unavailable"),
            "market": str(family), "selection": str(display_selection),
            "line": pick.get("line"), "odds": _as_float(pick.get("book_odds")),
            "captured_at": pick.get("analysis_generated_at"),
        }
        db.session.add(TrackedPrediction(
            match_id=str(pick.get("match_id")), home=str(pick.get("home") or "–"),
            away=str(pick.get("away") or "–"), league=str(pick.get("league") or "Football virtuel"),
            kickoff=_kickoff(pick.get("kickoff_ts")), market=str(family),
            market_key=pick.get("market_key") or market_key_for(family, selection),
            selection=str(display_selection), side=pick.get("side") or side_for(selection),
            line=_as_float(pick.get("line")), probability=prob,
            fair_odds=_as_float(pick.get("fair_odds")), book_odds=_as_float(pick.get("book_odds")),
            confidence=_as_float(pick.get("confidence")),
            odds_snapshot=json.dumps(pick.get("odds_1x2", []), ensure_ascii=False),
            market_quote_snapshot=json.dumps(quote_snapshot, ensure_ascii=False),
            logos_snapshot=json.dumps({key: pick.get(key) for key in
                                       ("home_logo", "away_logo", "league_logo")}, ensure_ascii=False),
            provider_count=int(pick.get("provider_count") or 0),
            provider_total=int(pick.get("provider_total") or 0),
            engine=str(pick.get("prediction_engine") or
                       ("CALIBRE" if pick.get("calibre_key") else "consensus-v1"))[:40],
            source="coupon",
            coupon_id=coupon.id))
    db.session.flush()
    return coupon


def tracking_data(status="all", league="all", limit=500, user_id=None,
                  revealed_match_ids=None, reveal_all=False):
    # Le suivi partagé expose les sélections automatiques; les coupons sont privés.
    scoped_query = TrackedPrediction.query
    if user_id is not None:
        scoped_query = scoped_query.filter(or_(
            TrackedPrediction.source == "auto",
            TrackedPrediction.coupon.has(TrackingCoupon.user_id == user_id),
        ))
    query = scoped_query
    if status in ("pending", "won", "lost", "void", "unknown", "half_won", "half_lost",
                  "unverifiable", "review_required"):
        query = query.filter_by(status=status)
    if league and league != "all":
        query = query.filter_by(league=league)
    rows = (query.options(load_only(
                TrackedPrediction.id, TrackedPrediction.match_id, TrackedPrediction.home,
                TrackedPrediction.away, TrackedPrediction.league, TrackedPrediction.kickoff,
                TrackedPrediction.market, TrackedPrediction.market_key,
                TrackedPrediction.selection, TrackedPrediction.probability,
                TrackedPrediction.fair_odds, TrackedPrediction.book_odds,
                TrackedPrediction.market_quote_snapshot, TrackedPrediction.engine,
                TrackedPrediction.source, TrackedPrediction.status,
                TrackedPrediction.home_score, TrackedPrediction.away_score,
                TrackedPrediction.settled_at, TrackedPrediction.coupon_id,
                TrackedPrediction.created_at))
            .order_by(TrackedPrediction.created_at.desc())
            .limit(max(1, min(int(limit), 1000))).all())

    # Les agrégats sont calculés par la base : charger toutes les sélections et
    # tous les résultats de matchs à chaque rafraîchissement saturait le pool de
    # connexions partagé du suivi (page actualisée toutes les 45 s).
    status_counts = (scoped_query.with_entities(TrackedPrediction.status, func.count())
                     .group_by(TrackedPrediction.status).all())
    counts = {key: 0 for key in ("won", "lost", "pending", "void", "unknown", "half_won",
                                 "half_lost", "unverifiable", "review_required")}
    for name, count in status_counts:
        if name in counts:
            counts[name] = count
    total_rows = sum(count for _, count in status_counts)
    decided = counts["won"] + counts["lost"] + counts["half_won"] + counts["half_lost"]

    won_target = case((TrackedPrediction.status == "won", 1.0), else_=0.0)
    odds_value = case(
        ((TrackedPrediction.book_odds.isnot(None)) & (TrackedPrediction.book_odds != 0),
         TrackedPrediction.book_odds),
        else_=TrackedPrediction.fair_odds)
    brier_score, avg_odds = (scoped_query.with_entities(
        func.avg(case((TrackedPrediction.status.in_(("won", "lost")),
                       (TrackedPrediction.probability - won_target) ** 2))),
        func.avg(odds_value)).one())

    league_rows = (scoped_query
                   .with_entities(TrackedPrediction.league, func.count(),
                                  func.sum(case((TrackedPrediction.status == "won", 1), else_=0)),
                                  func.sum(case((TrackedPrediction.status == "lost", 1), else_=0)),
                                  func.sum(case((TrackedPrediction.status == "pending", 1), else_=0)),
                                  func.sum(case((TrackedPrediction.status == "void", 1), else_=0)))
                   .group_by(TrackedPrediction.league).all())
    leagues = sorted(name for (name, *_rest) in league_rows if name)
    league_stats = {
        name: {"total": total, "won": won or 0, "lost": lost or 0,
               "pending": pending or 0, "void": void or 0}
        for name, total, won, lost, pending, void in league_rows}
    # Un « live » n'est retenu que s'il a été vu récemment : un match resté
    # bloqué en « En cours » des heures plus tôt n'est plus en jeu.
    live_by_league = {}
    for name, home, away, home_score, away_score in (
            db.session.query(TrackingMatchResult.league, TrackingMatchResult.home,
                             TrackingMatchResult.away, TrackingMatchResult.home_score,
                             TrackingMatchResult.away_score)
            .filter(TrackingMatchResult.finished.is_(False),
                    TrackingMatchResult.home_score.isnot(None),
                    TrackingMatchResult.away_score.isnot(None),
                    TrackingMatchResult.last_seen_at > _utcnow() - dt.timedelta(hours=6))
            .all()):
        live_by_league.setdefault(name, {"home": home, "away": away,
                                         "home_score": home_score, "away_score": away_score})
    now = _utcnow()
    next_by_league = {}
    for name, home, away, kickoff in (
            db.session.query(TrackingMatchResult.league, TrackingMatchResult.home,
                             TrackingMatchResult.away, TrackingMatchResult.kickoff)
            .filter(TrackingMatchResult.kickoff > now).all()):
        current = next_by_league.get(name)
        if current is None or kickoff < current["kickoff"]:
            next_by_league[name] = {"home": home, "away": away, "kickoff": kickoff}

    result_ids = {row.match_id for row in rows}
    result_by_id = {}
    if result_ids:
        result_by_id = {result.match_id: result for result in
                        TrackingMatchResult.query.filter(
                            TrackingMatchResult.match_id.in_(result_ids)).all()}
    coupon_ids = {row.coupon_id for row in rows if row.coupon_id}
    coupon_codes = (dict(db.session.query(TrackingCoupon.id, TrackingCoupon.code)
                         .filter(TrackingCoupon.id.in_(coupon_ids)).all())
                    if coupon_ids else {})
    output = []
    revealed = {str(match_id) for match_id in (revealed_match_ids or ())}
    for row in rows:
        match = result_by_id.get(row.match_id)
        # Le choix reste connu du serveur pour le règlement, mais n'est rendu
        # qu'à l'admin ou à l'utilisateur qui a débloqué ce match (essai/crédit).
        locked = row.source != "coupon" and not reveal_all and str(row.match_id) not in revealed
        payload = {
            "id": row.id, "match_id": row.match_id, "home": row.home, "away": row.away,
            "league": row.league, "kickoff": row.kickoff.isoformat() if row.kickoff else None,
            "prediction_created_at": row.created_at.isoformat() if row.created_at else None,
            "source": row.source, "engine": row.engine, "locked": locked,
            "status": row.status, "home_score": row.home_score, "away_score": row.away_score,
            "settled_at": row.settled_at.isoformat() if row.settled_at else None,
            "coupon_code": coupon_codes.get(row.coupon_id),
            "live_home": match.home_score if match and not match.finished else None,
            "live_away": match.away_score if match and not match.finished else None,
            "live": bool(match and not match.finished and match.home_score is not None),
            "market": "🔒 Réservé", "market_key": None,
            "selection": "Débloquez cette prédiction", "probability": None,
            "fair_odds": None, "book_odds": None, "market_quote_snapshot": None,
        }
        if not locked:
            payload.update({
                "market": row.market, "market_key": row.market_key, "selection": row.selection,
                "probability": row.probability, "fair_odds": row.fair_odds, "book_odds": row.book_odds,
                "market_quote_snapshot": (json.loads(row.market_quote_snapshot)
                                          if row.market_quote_snapshot else None),
            })
        output.append(payload)
    by_league = []
    for name in leagues:
        stats = league_stats.get(name, {})
        won, lost = stats.get("won", 0), stats.get("lost", 0)
        live_match = live_by_league.get(name)
        next_match = next_by_league.get(name)
        by_league.append({"league": name, "total": stats.get("total", 0),
                          "won": won, "lost": lost,
                          "pending": stats.get("pending", 0), "void": stats.get("void", 0),
                          "win_rate": won / (won + lost) if won + lost else 0,
                          "live_match": live_match,
                          "next_match": ({"home": next_match["home"], "away": next_match["away"],
                                          "kickoff": next_match["kickoff"].isoformat()}
                                         if next_match else None)})
    return {"rows": output, "leagues": leagues, "by_league": by_league,
            "stats": {"total": total_rows, **counts,
                      "win_rate": ((counts["won"] + 0.5 * counts["half_won"]) / decided) if decided else 0,
                      "brier_score": brier_score,
                      "avg_odds": avg_odds or 0}}


def followed_matches_data(user_id):
    """Return a user's standalone match watchlist with preserved result timelines."""
    # A follow may outlive the live-feed entry. Resolve any archived final before
    # building the response so the page can display the final score immediately.
    if _reconcile_archived_results():
        db.session.commit()
    follows = UserMatchFollow.query.filter_by(user_id=user_id).order_by(
        UserMatchFollow.created_at.desc(), UserMatchFollow.id.desc()).all()
    if not follows:
        return []
    ids = {row.match_id for row in follows}
    results = {row.match_id: row for row in TrackingMatchResult.query.filter(
        TrackingMatchResult.match_id.in_(ids)).all()}
    observations = (TrackingMatchObservation.query.filter(
        TrackingMatchObservation.match_id.in_(ids)).order_by(
            TrackingMatchObservation.observed_at.asc(), TrackingMatchObservation.id.asc()).all())
    timelines = {match_id: [] for match_id in ids}
    for event in observations:
        timelines[event.match_id].append({
            "home_score": event.home_score, "away_score": event.away_score,
            "state": event.state, "source": event.source,
            "observed_at": event.observed_at.isoformat(),
        })
    now = _utcnow()
    rows = []
    for follow in follows:
        latest = results.get(follow.match_id)
        if latest and latest.finished and latest.home_score is not None and latest.away_score is not None:
            status = "finished"
        elif (latest and latest.home_score is not None and latest.away_score is not None
              and latest.last_seen_at and (now - latest.last_seen_at).total_seconds() < 15 * 60):
            status = "live"
        elif follow.kickoff and follow.kickoff > now:
            status = "upcoming"
        else:
            status = "unknown"
        rows.append({
            "match_id": follow.match_id, "home": follow.home, "away": follow.away,
            "league": follow.league, "kickoff": follow.kickoff.isoformat() if follow.kickoff else None,
            "created_at": follow.created_at.isoformat() if follow.created_at else None,
            "odds_snapshot": json.loads(follow.odds_snapshot) if follow.odds_snapshot else [],
            "logos_snapshot": json.loads(follow.logos_snapshot) if follow.logos_snapshot else {},
            "status": status,
            "home_score": latest.home_score if latest else None,
            "away_score": latest.away_score if latest else None,
            "timeline": timelines.get(follow.match_id, []),
        })
    return rows
