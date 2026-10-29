"""Persistent match tracking and automatic prediction settlement for the Flask app."""

import datetime as dt
import json
import secrets

from sqlalchemy import or_

from models import (db, MatchArchive, TrackingCoupon, TrackingMatchObservation,
                    TrackingMatchResult, TrackedPrediction, TrackingSyncState, Notification,
                    UserMatchFollow)


def _utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _score(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _match_score(match):
    score = (match.get("SC") or {}).get("FS") if isinstance(match.get("SC"), dict) else None
    if isinstance(score, dict):
        return _score(score.get("S1", score.get("1"))), _score(score.get("S2", score.get("2")))
    if isinstance(score, (list, tuple)) and len(score) >= 2:
        return _score(score[0]), _score(score[1])
    return None, None


def _finished_hint(match):
    if match.get("F") is True or match.get("HS") == 3:
        return True
    sc = match.get("SC") if isinstance(match.get("SC"), dict) else {}
    status = " ".join(str(value or "") for value in
                      (sc.get("CPS"), sc.get("I"), sc.get("SLS"), match.get("SS"),
                       match.get("TN"), match.get("TNS"))).lower()
    status = status.replace("é", "e").replace("è", "e")
    status_parts = set(status.replace("-", " ").replace("_", " ").split())
    return "ft" in status_parts or any(token in status for token in
                                 ("finished", "final", "full time", "fini", "termine", "ended", "jeu termine"))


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
    if "individuel domicile" in family or "team home" in family:
        return "tt_home"
    if "individuel extérieur" in family or "team away" in family:
        return "tt_away"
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


def settle_pick(market_key, side, line, home_score, away_score):
    total = home_score + away_score
    side = str(side or "").upper()
    if market_key == "1x2":
        outcome = "HOME" if home_score > away_score else "AWAY" if home_score < away_score else "DRAW"
        return "won" if side == outcome else "lost"
    if market_key == "dc":
        outcome = "HOME" if home_score > away_score else "AWAY" if home_score < away_score else "DRAW"
        if side == "1X":
            return "lost" if outcome == "AWAY" else "won"
        if side == "12":
            return "lost" if outcome == "DRAW" else "won"
        if side == "X2":
            return "lost" if outcome == "HOME" else "won"
        return "void"
    if market_key in ("total", "tt_home", "tt_away", "handicap"):
        if line is None:
            return "void"
        if market_key == "handicap":
            adjusted = (home_score - away_score if side == "HOME" else away_score - home_score) + line
            if adjusted == 0:
                return "void"
            return "won" if adjusted > 0 else "lost"
        value = total if market_key == "total" else home_score if market_key == "tt_home" else away_score
        if value == line:
            return "void"
        over = value > line
        return "won" if over == (side == "OVER") else "lost"
    if market_key == "parity":
        return "won" if (total % 2 == 0) == (side == "PAIR") else "lost"
    if market_key == "btts":
        yes = home_score > 0 and away_score > 0
        return "won" if yes == (side == "YES") else "lost"
    if market_key == "cs":
        try:
            expected_home, expected_away = (int(part) for part in side.replace(":", "-").split("-", 1))
        except (TypeError, ValueError):
            return "void"
        return "won" if (expected_home, expected_away) == (home_score, away_score) else "lost"
    return "void"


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


def _settlement_windows(league):
    """Fenêtres de clôture d'un match sans marqueur final, selon son format.

    Les durées observées séparent trois familles : les tirs au but (~1,5 min),
    le petit format 3x3 à 5x5 (~10 min) et le 11 contre 11 (~16 min, jusqu'à
    53 min). Un seuil unique fermait donc les pénalties avec 40 minutes de
    retard. La fenêtre d'absence reste le vrai garde-fou — un match vivant
    continue d'être vu à chaque synchronisation — et le délai depuis le coup
    d'envoi évite de clore sur un score de mi-temps.
    """
    name = str(league or "").lower()
    if "penalty" in name:
        return 5 * 60, 10 * 60
    if any(marker in name for marker in ("3x3", "4x4", "5x5")):
        return 10 * 60, 20 * 60
    return 15 * 60, 30 * 60


def _settle_saved_rows(pending_pushes=None):
    now = _utcnow()
    # Les résultats décidés sont immuables : une omission temporaire du flux
    # ne doit jamais effacer un gain ou une perte déjà enregistrés.
    rows = TrackedPrediction.query.filter(
        TrackedPrediction.status.in_(("pending", "unknown"))
    ).all()
    settled = 0
    results = {r.match_id: r for r in TrackingMatchResult.query.filter(
        TrackingMatchResult.match_id.in_({p.match_id for p in rows} or {""})
    ).all()}
    for pick in rows:
        result = results.get(pick.match_id)
        if not result:
            _, deadline = _settlement_windows(pick.league)
            if pick.status != "unknown" and pick.kickoff and (now - pick.kickoff).total_seconds() >= deadline:
                pick.status, pick.settled_at = "unknown", now
            continue
        if not result.finished:
            absence, deadline = _settlement_windows(result.league or pick.league)
            age = (now - result.last_seen_at).total_seconds() if result.last_seen_at else float("inf")
            since_kickoff = (now - result.kickoff).total_seconds() if result.kickoff else 0
            has_stored_score = result.home_score is not None and result.away_score is not None
            if has_stored_score and age >= absence and since_kickoff >= deadline:
                # Le match a quitté le flux sans marqueur final : son dernier
                # score complet est retenu pour clore la sélection.
                status = settle_pick(pick.market_key, pick.side, pick.line,
                                     result.home_score, result.away_score)
                result.finished = True
                if (pick.status, pick.home_score, pick.away_score) != (status, result.home_score, result.away_score):
                    pick.status = status
                    pick.home_score = result.home_score
                    pick.away_score = result.away_score
                    pick.settled_at = now
                    settled += 1
            elif pick.status != "unknown" and age >= 8 * 60 and since_kickoff >= deadline:
                # Dernier score incomplet : le marquer à vérifier, jamais comme final.
                pick.status, pick.settled_at = "unknown", now
            continue
        has_score = result.home_score is not None and result.away_score is not None
        status = (settle_pick(pick.market_key, pick.side, pick.line,
                              result.home_score, result.away_score) if has_score else "unknown")
        if (pick.status, pick.home_score, pick.away_score) != (status, result.home_score, result.away_score):
            pick.status = status
            pick.home_score = result.home_score
            pick.away_score = result.away_score
            pick.settled_at = now
            settled += 1

    for coupon in TrackingCoupon.query.all():
        previous_status = coupon.status
        coupon_picks = list(coupon.picks.all())
        statuses = [pick.status for pick in coupon_picks]
        if statuses and all(status == "won" for status in statuses):
            coupon.status = "won"
        elif "lost" in statuses:
            coupon.status = "lost"
        elif statuses and all(status in ("won", "void") for status in statuses):
            coupon.status = "void"
        elif statuses and all(status in ("won", "lost", "void") for status in statuses):
            coupon.status = "lost" if "lost" in statuses else "void"
        elif statuses and all(status in ("won", "void", "unknown") for status in statuses):
            coupon.status = "unknown"
        else:
            coupon.status = "pending"
        if (coupon.user_id and coupon.status in ("won", "lost", "void")
                and previous_status not in ("won", "lost", "void")):
            status_labels = {"won": "gagné", "lost": "perdu", "void": "remboursé / nul"}
            title = f"Coupon {coupon.code} : {status_labels[coupon.status]}"
            # La première sélection perdue suffit à faire perdre le coupon :
            # le message nomme donc le pari fautif plutôt que de compter les échecs.
            lost_detail = _lost_selection_summary(coupon_picks) if coupon.status == "lost" else ""
            message = (f"Votre coupon {coupon.code} est {status_labels[coupon.status]}. "
                       f"{lost_detail}"
                       f"Bilan : {statuses.count('won')} gagné(s), {statuses.count('lost')} perdu(s), "
                       f"{statuses.count('void')} nul(s). Consultez le détail de chaque match dans l’historique.")
            duplicate = Notification.query.filter_by(
                user_id=coupon.user_id, title=title, notification_type="coupon_result").first()
            if not duplicate:
                db.session.add(Notification(
                    user_id=coupon.user_id, is_global=False, title=title, message=message,
                    notification_type="coupon_result", priority="normal", display_duration=8000,
                    is_read=False, created_by=coupon.user_id,
                ))
                if pending_pushes is not None:
                    pending_pushes.append({
                        "user_id": coupon.user_id, "code": coupon.code,
                        "status": coupon.status, "title": title, "message": message,
                    })
    return settled


def notify_settled_coupons(items):
    """Envoie les push de coupons réglés une fois la transaction validée."""
    if not items:
        return
    from push_notifications import send_push_to_user

    for item in items:
        try:
            send_push_to_user(
                item["user_id"], item["title"], item["message"],
                route="history", channel="coupon",
                message_id=f"coupon-{item['code']}-{item['status']}",
                dedupe_key=f"coupon:{item['code']}:{item['status']}")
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
    push = send_push_to_user(
        user_id, title, message[:900], route="history", channel="coupon",
        message_id=f"coupon-created-{coupon.code}",
        dedupe_key=f"coupon:{coupon.code}:created")
    if not push.get("attempted"):
        return push
    duplicate = Notification.query.filter_by(
        user_id=user_id, title=title, notification_type="coupon_created").first()
    if duplicate is None:
        db.session.add(Notification(
            user_id=user_id, is_global=False, title=title, message=message,
            notification_type="coupon_created", priority="normal", display_duration=6000,
            is_read=False, created_by=user_id))
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
    return push


def _record_match_results(fixtures, observed_at=None, source="888Starz"):
    """Persist the latest score/status snapshot without deleting old results."""
    now = observed_at.replace(tzinfo=None) if observed_at and observed_at.tzinfo else (observed_at or _utcnow())
    for match in fixtures:
        match_id = str(match["I"])
        row = TrackingMatchResult.query.get(match_id)
        if row is None:
            row = TrackingMatchResult(match_id=match_id, home=str(match["O1"]), away=str(match["O2"]),
                                      league=str(match.get("LE") or match.get("L") or "Football virtuel"))
            db.session.add(row)
        row.home, row.away = str(match["O1"]), str(match["O2"])
        row.league = str(match.get("LE") or match.get("L") or row.league)
        row.kickoff = _kickoff(match.get("S")) or row.kickoff
        home_score, away_score = _match_score(match)
        finished_hint = _finished_hint(match)
        has_current_score = home_score is not None and away_score is not None
        has_stored_score = row.home_score is not None and row.away_score is not None
        # Un drapeau de fin arrive parfois sans score complet dans la même
        # réponse. Le dernier score complet stocké fait alors foi : attendre une
        # mise à jour qui n'arrive jamais laissait la sélection en attente.
        finished = bool((has_current_score or has_stored_score) and (row.finished or finished_hint))
        snapshot_home = home_score if home_score is not None else row.home_score
        snapshot_away = away_score if away_score is not None else row.away_score
        now_epoch = now.replace(tzinfo=dt.timezone.utc).timestamp()
        if finished:
            state = "Terminé"
        elif finished_hint and not has_current_score:
            state = "Final à confirmer"
        elif row.kickoff and row.kickoff.replace(tzinfo=dt.timezone.utc).timestamp() > now_epoch:
            state = "À venir"
        elif home_score is not None and away_score is not None:
            state = "En cours"
        else:
            state = "En attente"
        last_observation = (TrackingMatchObservation.query.filter_by(match_id=match_id)
                            .order_by(TrackingMatchObservation.id.desc()).first())
        changed = (last_observation is None or
                   (last_observation.home_score, last_observation.away_score, last_observation.state) !=
                   (snapshot_home, snapshot_away, state))
        if changed and (snapshot_home is not None or snapshot_away is not None or finished):
            db.session.add(TrackingMatchObservation(
                match_id=match_id, home_score=snapshot_home, away_score=snapshot_away,
                state=state, source=source, observed_at=now))
        if home_score is not None and away_score is not None:
            row.home_score, row.away_score = home_score, away_score
        row.finished = finished
        if row.last_seen_at is None or now > row.last_seen_at:
            row.last_seen_at = now


def _reconcile_archived_results(current_match_ids=()):
    """Use a locally archived final score when a followed/picked match left the feed."""
    missing_ids = {row[0] for row in db.session.query(TrackedPrediction.match_id)
                   .filter(TrackedPrediction.status.in_(("pending", "unknown"))).distinct().all()}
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
    reconciled = 0
    for archived_match in archived:
        home_score, away_score = archived_match.score_final_equipe_1, archived_match.score_final_equipe_2
        final_status = str(archived_match.statut_final or "").strip().lower()
        is_final = any(token in final_status for token in ("termin", "finished", "final", "ended"))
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


def refresh_saved_results(matches, stale=False, observed_at=None):
    """Refresh and settle existing coupon picks without generating new predictions."""
    fixtures = [m for m in (matches or []) if isinstance(m, dict) and m.get("I") and m.get("O1") and m.get("O2")]
    _record_match_results(fixtures, observed_at=observed_at if stale else None)
    reconciled = _reconcile_archived_results(str(match.get("I")) for match in fixtures)
    pending_pushes = []
    settled = _settle_saved_rows(pending_pushes)
    db.session.commit()
    notify_settled_coupons(pending_pushes)
    return {"matches": len(fixtures), "settled": settled, "reconciled": reconciled}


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
        db.session.add(TrackedPrediction(
            match_id=str(match["I"]), home=str(match["O1"]), away=str(match["O2"]),
            league=str(match.get("LE") or match.get("L") or "Football virtuel"),
            kickoff=_kickoff(match.get("S")), market=str(family), market_key=market_key_for(family, selection),
            selection=selection_label(family, selection, str(match["O1"]), str(match["O2"]), pick.get("line")),
            side=side_for(selection), line=_as_float(pick.get("line")),
            probability=probability, fair_odds=_as_float(pick.get("fair_odds")),
            confidence=_as_float(pick.get("confidence")), engine="consensus-v1", source="auto"))
        saved += 1
    if todo:
        if cursor is None:
            cursor = TrackingSyncState(key="auto_track_cursor", value="0")
            db.session.add(cursor)
        cursor.value = str((offset + max(1, analyzed)) % len(todo))
    pending_pushes = []
    settled = _settle_saved_rows(pending_pushes)
    db.session.commit()
    notify_settled_coupons(pending_pushes)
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
        probability = _as_float(pick.get("probability")) or 0
        probabilities.append(probability / 100 if probability > 1 else probability)
        odds = _as_float(pick.get("book_odds"))
        if odds and odds > 1:
            combined_odds *= odds
        else:
            has_all_real_odds = False
    coupon = TrackingCoupon(code=code, user_id=user_id, market=str(market or "Automatique"),
                           match_count=len(picks), total_odds=combined_odds if has_all_real_odds else None,
                           avg_probability=sum(probabilities) / len(probabilities), status="pending")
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
            "source": "Starz Relay Dash" if pick.get("book_odds") else None,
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
            engine="consensus-v1", source="coupon",
            coupon_id=coupon.id))
    db.session.flush()
    return coupon


def tracking_data(status="all", league="all", limit=500, user_id=None):
    # Le suivi partagé expose les sélections automatiques; les coupons sont privés.
    scoped_query = TrackedPrediction.query
    if user_id is not None:
        scoped_query = scoped_query.filter(or_(
            TrackedPrediction.source == "auto",
            TrackedPrediction.coupon.has(TrackingCoupon.user_id == user_id),
        ))
    query = scoped_query
    if status in ("pending", "won", "lost", "void", "unknown"):
        query = query.filter_by(status=status)
    if league and league != "all":
        query = query.filter_by(league=league)
    rows = query.order_by(TrackedPrediction.created_at.desc()).limit(max(1, min(int(limit), 1000))).all()
    all_rows = scoped_query.all()
    counts = {key: sum(1 for row in all_rows if row.status == key)
              for key in ("won", "lost", "pending", "void", "unknown")}
    decided = counts["won"] + counts["lost"]
    resolved_rows = [row for row in all_rows if row.status in ("won", "lost")]
    brier_score = (sum((row.probability - (1.0 if row.status == "won" else 0.0)) ** 2
                       for row in resolved_rows) / len(resolved_rows)) if resolved_rows else None
    odds = [row.book_odds or row.fair_odds for row in all_rows if row.book_odds or row.fair_odds]
    leagues = sorted({row.league for row in all_rows if row.league})
    result_by_id = {row.match_id: row for row in TrackingMatchResult.query.all()}
    output = []
    for row in rows:
        match = result_by_id.get(row.match_id)
        output.append({
            "id": row.id, "match_id": row.match_id, "home": row.home, "away": row.away,
            "league": row.league, "kickoff": row.kickoff.isoformat() if row.kickoff else None,
            "market": row.market, "market_key": row.market_key, "selection": row.selection,
            "probability": row.probability, "fair_odds": row.fair_odds, "book_odds": row.book_odds,
            "market_quote_snapshot": (json.loads(row.market_quote_snapshot)
                                       if row.market_quote_snapshot else None),
            "prediction_created_at": row.created_at.isoformat() if row.created_at else None,
            "source": row.source, "engine": row.engine,
            "status": row.status, "home_score": row.home_score, "away_score": row.away_score,
            "settled_at": row.settled_at.isoformat() if row.settled_at else None,
            "coupon_code": row.coupon.code if row.coupon_id and row.coupon else None,
            "live_home": match.home_score if match and not match.finished else None,
            "live_away": match.away_score if match and not match.finished else None,
            "live": bool(match and not match.finished and match.home_score is not None),
        })
    by_league = []
    for name in leagues:
        group = [row for row in all_rows if row.league == name]
        won = sum(row.status == "won" for row in group)
        lost = sum(row.status == "lost" for row in group)
        league_matches = [row for row in result_by_id.values() if row.league == name]
        live_match = next((row for row in league_matches
                           if not row.finished and row.home_score is not None and row.away_score is not None), None)
        next_match = min((row for row in league_matches if row.kickoff and row.kickoff > _utcnow()),
                         key=lambda row: row.kickoff, default=None)
        by_league.append({"league": name, "total": len(group), "won": won, "lost": lost,
                          "pending": sum(row.status == "pending" for row in group),
                          "void": sum(row.status == "void" for row in group),
                          "win_rate": won / (won + lost) if won + lost else 0,
                          "live_match": ({"home": live_match.home, "away": live_match.away,
                                          "home_score": live_match.home_score, "away_score": live_match.away_score}
                                         if live_match else None),
                          "next_match": ({"home": next_match.home, "away": next_match.away,
                                          "kickoff": next_match.kickoff.isoformat()}
                                         if next_match else None)})
    return {"rows": output, "leagues": leagues, "by_league": by_league,
            "stats": {"total": len(all_rows), **counts,
                      "win_rate": counts["won"] / decided if decided else 0,
                      "brier_score": brier_score,
                      "avg_odds": sum(odds) / len(odds) if odds else 0}}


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
