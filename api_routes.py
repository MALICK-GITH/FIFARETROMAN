"""API JSON stable pour l'application mobile ORACXPRED."""
from datetime import datetime, timedelta
import csv
import datetime as dt
import io
import json
import threading

from flask import Blueprint, current_app, jsonify, request, session, url_for
from functools import wraps
from sqlalchemy import func, or_

import credit_ledger

from models import (
    db, User, Prediction, SystemLog, Notification, NotificationRead,
    PredictionCreditBalance, PredictionCreditTransaction, FreePredictionAccess,
    CreditPredictionAccess, PredictionConsultation, TrackingCoupon,
    TrackedPrediction, TrackingMatchResult, UserMatchFollow, BackupLog,
    CollectedMatch, PushDevice, VeritasAuditLog, VeritasReviewQueue,
    VeritasSettlement,
)
from veritas import results_api
from veritas import stats as veritas_stats
from veritas import store as veritas_store
from veritas.resolver import normalise_name
from surveillance import build_daily_report, parse_day
from registration_guard import trial_already_used
from notification_scope import can_view, visible_announcements, visible_notifications
from oracxpred_utils import (read_profile_photo, delete_profile_photo,
                             prediction_contact_details, touch_user_activity,
                             record_presence)
from prediction_manager import log_action
from user_purge import UserPurgeError, purge_user
from app_version import (
    ANDROID_APP_VERSION, ANDROID_APP_VERSION_CODE,
    ANDROID_APK_DOWNLOAD_PATH, android_apk_metadata, android_release_notes,
)

api_bp = Blueprint('mobile_api', __name__)


def _current_user():
    user_id = session.get('user_id')
    return User.query.get(user_id) if user_id else None


def _api_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = _current_user()
        if not user or not user.is_active:
            return jsonify(success=False, error='Authentification requise.'), 401
        # L'appareil garde sa session 30 jours : chaque appel authentifié est
        # la meilleure preuve d'activité pour l'administrateur.
        touch_user_activity(user)
        return view(*args, **kwargs)
    return wrapped


def _api_admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = _current_user()
        if not user or not user.is_active:
            return jsonify(success=False, error='Authentification requise.'), 401
        if not user.is_admin:
            return jsonify(success=False, error='Accès administrateur requis.'), 403
        touch_user_activity(user)
        return view(*args, **kwargs)
    return wrapped


def _iso(value):
    return value.isoformat() if value else None


def _balance(user_id):
    row = PredictionCreditBalance.query.filter_by(user_id=user_id).first()
    return max(0, int(row.credits or 0)) if row else 0


def _user_payload(user, include_email=True):
    data = {
        'id': user.id, 'username': user.username, 'is_admin': bool(user.is_admin),
        'is_active': bool(user.is_active), 'created_at': _iso(user.created_at),
        'last_login_at': _iso(user.last_login_at), 'last_seen_at': _iso(user.last_seen_at),
        'credits': _balance(user.id),
        'has_profile_photo': bool(user.profile_photo_data or user.profile_photo),
        'avatar_url': url_for('user.profile_avatar', user_id=user.id, _external=False)
                      if user.profile_photo_data or user.profile_photo else None,
    }
    if include_email:
        data['email'] = user.email
    return data


def _notification_category(notification):
    """Famille stable pour la boîte de réception de l'application."""
    kind = (notification.notification_type or '').lower()
    if 'coupon' in kind:
        return 'coupon'
    if 'match' in kind or 'prediction' in kind or 'result' in kind:
        return 'match'
    if 'credit' in kind or 'account' in kind:
        return 'account'
    if 'update' in kind or 'version' in kind:
        return 'update'
    return 'announcement' if notification.is_global else 'info'


def _notification_payload(notification, user, read_global_ids=None):
    is_read = notification.is_read
    if notification.is_global:
        is_read = notification.id in (read_global_ids or set())
    return {
        'id': notification.id, 'title': notification.title, 'message': notification.message,
        'type': notification.notification_type, 'priority': notification.priority,
        'category': _notification_category(notification),
        'is_global': bool(notification.is_global), 'is_read': bool(is_read),
        'created_at': _iso(notification.created_at), 'expires_at': _iso(notification.expires_at),
        'display_duration': notification.display_duration,
    }


def _pagination(query, default_limit=50, max_limit=100):
    try:
        page = max(1, int(request.args.get('page', 1)))
        limit = max(1, min(max_limit, int(request.args.get('limit', default_limit))))
    except (TypeError, ValueError):
        return None, None, None, jsonify(success=False, error='Pagination invalide.'), 400
    total = query.count()
    rows = query.offset((page - 1) * limit).limit(limit).all()
    return rows, {'page': page, 'limit': limit, 'total': total,
                  'pages': max(1, (total + limit - 1) // limit)}, None, None, None


@api_bp.route('/api/account/summary')
@_api_login_required
def account_summary():
    user = _current_user()
    today = datetime.utcnow().date()
    trial = FreePredictionAccess.query.filter_by(user_id=user.id).first()
    viewed = PredictionConsultation.query.filter_by(user_id=user.id, consulted_on=today).count()
    return jsonify(success=True, account=_user_payload(user), credits={
        'available': _balance(user.id),
        'trial_available': not trial_already_used(user, account_trial_used=bool(trial)),
        'trial_match_id': trial.match_id if trial else None,
        'consulted_today': viewed,
    })


def _newer_credit_total(user_id, rows):
    """Somme des opérations plus récentes que la première ligne fournie."""
    if not rows:
        return 0
    newest_id = max(row.id for row in rows)
    value = db.session.query(
        func.coalesce(func.sum(PredictionCreditTransaction.amount), 0)
    ).filter(
        PredictionCreditTransaction.user_id == user_id,
        PredictionCreditTransaction.id > newest_id,
    ).scalar()
    return int(value or 0)


def _credit_totals(user_id):
    """Cumuls lisibles : total reçu, total consommé, nombre d'opérations."""
    earned = db.session.query(
        func.coalesce(func.sum(PredictionCreditTransaction.amount), 0)
    ).filter(
        PredictionCreditTransaction.user_id == user_id,
        PredictionCreditTransaction.amount > 0,
    ).scalar()
    spent = db.session.query(
        func.coalesce(func.sum(PredictionCreditTransaction.amount), 0)
    ).filter(
        PredictionCreditTransaction.user_id == user_id,
        PredictionCreditTransaction.amount < 0,
    ).scalar()
    count = PredictionCreditTransaction.query.filter_by(user_id=user_id).count()
    return {"earned": int(earned or 0), "spent": abs(int(spent or 0)), "count": count}


def _credit_query(user_id):
    """Historique filtré par sens, du plus récent au plus ancien."""
    query = PredictionCreditTransaction.query.filter_by(user_id=user_id)
    direction = (request.args.get('direction') or '').strip().lower()
    if direction == 'debit':
        query = query.filter(PredictionCreditTransaction.amount < 0)
    elif direction == 'credit':
        query = query.filter(PredictionCreditTransaction.amount > 0)
    return query.order_by(PredictionCreditTransaction.id.desc()), direction


@api_bp.route('/api/account/credits')
@_api_login_required
def account_credits():
    user = _current_user()
    query, _ = _credit_query(user.id)
    rows, pagination, _, error, status = _pagination(query, default_limit=30)
    if error:
        return error, status
    available = _balance(user.id)
    newer_total = _newer_credit_total(user.id, rows)
    balances = credit_ledger.balances_after(
        [row.amount for row in rows], available, newer_total)
    state = credit_ledger.low_credit_state(available)
    return jsonify(success=True, available=available,
                   low_threshold=state['threshold'], low_credit=state['low'],
                   exhausted=state['exhausted'], totals=_credit_totals(user.id),
                   transactions=[
                       credit_ledger.serialize_transaction(row, balance)
                       for row, balance in zip(rows, balances)
                   ], pagination=pagination)


@api_bp.route('/api/account/credits/export.csv')
@_api_login_required
def account_credits_export():
    """Export lisible du journal, plafonné pour ne pas saturer un téléphone."""
    user = _current_user()
    query, _ = _credit_query(user.id)
    rows = query.limit(5000).all()
    available = _balance(user.id)
    newer_total = _newer_credit_total(user.id, rows)
    balances = credit_ledger.balances_after(
        [row.amount for row in rows], available, newer_total)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=';', lineterminator='\r\n')
    writer.writerow(['Date (UTC)', 'Type', 'Libellé', 'Montant', 'Solde après', 'Match'])
    for row, balance in zip(rows, balances):
        amount = int(row.amount or 0)
        writer.writerow([
            row.created_at.strftime('%d/%m/%Y %H:%M') if row.created_at else '',
            'Débit' if amount < 0 else ('Crédit' if amount > 0 else 'Neutre'),
            credit_ledger.reason_label(row.reason),
            amount,
            max(0, int(balance)),
            row.match_id or '',
        ])
    body = '\ufeff' + buffer.getvalue()
    response = current_app.response_class(body, mimetype='text/csv')
    response.headers['Content-Disposition'] = (
        'attachment; filename="oracxpred-credits.csv"')
    response.headers['Cache-Control'] = 'no-store'
    return response


@api_bp.route('/api/activity/pulse', methods=['POST'])
@_api_login_required
def api_activity_pulse():
    """Signe de vie périodique : mesure le temps réellement passé dans l'app."""
    user = _current_user()
    payload = request.get_json(silent=True) or {}
    row = record_presence(user, payload.get('platform') or 'app')
    if row is None:
        return jsonify(success=False, error="Signe de vie non enregistré."), 500
    return jsonify(success=True, platform=row.platform, day=row.day.isoformat(),
                   active_seconds=int(row.active_seconds or 0), pulses=int(row.pulses or 0))


@api_bp.route('/api/profile', methods=['GET', 'PATCH'])
@_api_login_required
def api_profile():
    user = _current_user()
    if request.method == 'GET':
        return jsonify(success=True, profile=_user_payload(user))
    payload = request.get_json(silent=True) or {}
    username = str(payload.get('username', user.username)).strip()
    email = str(payload.get('email', user.email or '')).strip().lower()
    if not username:
        return jsonify(success=False, error="Le nom d'utilisateur est obligatoire."), 400
    if User.query.filter(User.username == username, User.id != user.id).first():
        return jsonify(success=False, error="Ce nom d'utilisateur est déjà utilisé."), 409
    if email and User.query.filter(User.email == email, User.id != user.id).first():
        return jsonify(success=False, error='Cette adresse e-mail est déjà utilisée.'), 409
    new_password = str(payload.get('new_password') or '')
    if new_password:
        if not user.check_password(str(payload.get('current_password') or '')):
            return jsonify(success=False, error='Mot de passe actuel incorrect.'), 403
        if len(new_password) < 8:
            return jsonify(success=False, error='Le nouveau mot de passe doit contenir au moins 8 caractères.'), 400
        user.set_password(new_password)
    user.username, user.email = username, email or None
    session['username'] = username
    db.session.commit()
    return jsonify(success=True, profile=_user_payload(user))


@api_bp.route('/api/profile/photo', methods=['POST', 'DELETE'])
@_api_login_required
def api_profile_photo():
    user = _current_user()
    if request.method == 'DELETE':
        old_path = user.profile_photo
        user.profile_photo_data = user.profile_photo_mimetype = user.profile_photo = None
        db.session.commit()
        if old_path:
            delete_profile_photo(old_path)
        return jsonify(success=True, has_profile_photo=False)
    photo = request.files.get('photo') or request.files.get('profile_photo')
    if not photo or not photo.filename:
        return jsonify(success=False, error='Fichier photo requis.'), 400
    payload = read_profile_photo(photo)
    if not payload:
        return jsonify(success=False, error='Photo invalide. PNG, JPG, GIF ou WebP, 5 Mo maximum.'), 400
    old_path = user.profile_photo
    user.profile_photo_data, user.profile_photo_mimetype = payload
    user.profile_photo = None
    db.session.commit()
    if old_path:
        delete_profile_photo(old_path)
    return jsonify(success=True, avatar_url=url_for('user.profile_avatar', user_id=user.id, _external=False))


@api_bp.route('/api/admin/overview')
@_api_admin_required
def admin_overview():
    users = User.query.all()
    today = datetime.utcnow().date()
    veritas = veritas_stats.summarise(TrackedPrediction.query.all())
    return jsonify(success=True, overview={
        'users_total': len(users), 'users_active': sum(bool(u.is_active) for u in users),
        'credits_in_circulation': sum(_balance(u.id) for u in users),
        'new_users_today': sum(bool(u.created_at and u.created_at.date() == today) for u in users),
        'notifications_unread': Notification.query.filter_by(is_read=False).count(),
        'predictions_active': Prediction.query.filter_by(is_valid=True, is_locked=False).count(),
        'veritas': {
            'predictions': veritas['total'],
            'decided': veritas['decided'],
            'coverage': round(veritas['coverage'], 4),
            'win_rate': round(veritas['win_rate'], 4),
            'roi': round(veritas['roi'], 4),
            'open_reviews': VeritasReviewQueue.query.filter_by(status='open').count(),
            'settlements': VeritasSettlement.query.count(),
        },
    })


@api_bp.route('/api/admin/surveillance')
@_api_admin_required
def admin_surveillance():
    """Rapport quotidien de surveillance : connexions, temps, prédictions, validation."""
    day = parse_day(request.args.get('day'))
    user_id = request.args.get('user_id', type=int)
    return jsonify(success=True, report=build_daily_report(day, user_id=user_id))


def _veritas_review_payload(item, with_detail=True):
    payload = {
        'id': item.id, 'match_id': item.match_id, 'prediction_id': item.prediction_id,
        'reason': item.reason, 'status': item.status,
        'created_at': _iso(item.created_at), 'resolved_at': _iso(item.resolved_at),
        'resolved_by': item.resolved_by, 'resolution': item.resolution,
    }
    if with_detail and item.detail:
        try:
            payload['detail'] = json.loads(item.detail)
        except (TypeError, ValueError):
            payload['detail'] = item.detail
    return payload


@api_bp.route('/api/admin/veritas/report')
@_api_admin_required
def admin_veritas_report():
    report = veritas_stats.build_report()
    report['open_reviews'] = VeritasReviewQueue.query.filter_by(status='open').count()
    report['settlements'] = VeritasSettlement.query.count()
    return jsonify(success=True, report=report)


@api_bp.route('/api/admin/veritas/reviews')
@_api_admin_required
def admin_veritas_reviews():
    status = (request.args.get('status') or 'open').strip()
    try:
        limit = min(200, max(1, int(request.args.get('limit', 100))))
    except (TypeError, ValueError):
        limit = 100
    query = VeritasReviewQueue.query
    if status != 'all':
        query = query.filter_by(status=status)
    rows = query.order_by(VeritasReviewQueue.created_at.desc()).limit(limit).all()
    return jsonify(success=True, reviews=[_veritas_review_payload(row) for row in rows])


@api_bp.route('/api/admin/veritas/reviews/<int:item_id>/resolve', methods=['POST'])
@_api_admin_required
def admin_veritas_resolve_review(item_id):
    payload = request.get_json(silent=True) or {}
    resolution = str(payload.get('resolution') or '').strip()
    if not resolution:
        return jsonify(success=False, error='Une justification de résolution est requise.'), 400
    admin = _current_user()
    if not veritas_store.resolve_review(db.session, item_id, resolution, by=admin.username):
        return jsonify(success=False, error='Entrée de revue introuvable ou déjà résolue.'), 404
    db.session.commit()
    return jsonify(success=True, review=_veritas_review_payload(
        VeritasReviewQueue.query.get(item_id)), reviewer=admin.username)


@api_bp.route('/api/admin/veritas/settlements')
@_api_admin_required
def admin_veritas_settlements():
    query = VeritasSettlement.query
    prediction_id = request.args.get('prediction_id')
    match_id = request.args.get('match_id')
    if prediction_id:
        try:
            query = query.filter_by(prediction_id=int(prediction_id))
        except (TypeError, ValueError):
            return jsonify(success=False, error='prediction_id invalide.'), 400
    if match_id:
        query = query.filter_by(match_id=str(match_id))
    try:
        limit = min(500, max(1, int(request.args.get('limit', 100))))
    except (TypeError, ValueError):
        limit = 100
    rows = query.order_by(VeritasSettlement.created_at.desc()).limit(limit).all()
    return jsonify(success=True, settlements=[{
        'id': row.id, 'prediction_id': row.prediction_id, 'match_id': row.match_id,
        'market_key': row.market_key, 'side': row.side, 'line': row.line,
        'selection': row.selection, 'status': row.status, 'rule_version': row.rule_version,
        'reason': row.reason, 'home_score': row.home_score, 'away_score': row.away_score,
        'payload_hash': row.payload_hash, 'actor': row.actor,
        'supersedes_id': row.supersedes_id, 'created_at': _iso(row.created_at),
    } for row in rows])


@api_bp.route('/api/admin/veritas/audit')
@_api_admin_required
def admin_veritas_audit():
    query = VeritasAuditLog.query
    event = request.args.get('event')
    if event:
        query = query.filter_by(event=event)
    try:
        limit = min(500, max(1, int(request.args.get('limit', 100))))
    except (TypeError, ValueError):
        limit = 100
    rows = query.order_by(VeritasAuditLog.created_at.desc()).limit(limit).all()
    return jsonify(success=True, entries=[{
        'id': row.id, 'event': row.event, 'actor': row.actor,
        'entity_type': row.entity_type, 'entity_id': row.entity_id,
        'payload': json.loads(row.payload) if row.payload else None,
        'created_at': _iso(row.created_at),
    } for row in rows])


@api_bp.route('/api/admin/users')
@_api_admin_required
def admin_users_api():
    query = User.query.order_by(User.created_at.desc())
    rows, pagination, _, error, status = _pagination(query)
    if error:
        return error, status
    return jsonify(success=True, users=[_user_payload(user) for user in rows], pagination=pagination)


@api_bp.route('/api/admin/users/<int:user_id>')
@_api_admin_required
def admin_user_api(user_id):
    user = User.query.get_or_404(user_id)
    data = _user_payload(user)
    data['trial'] = {'used': bool(FreePredictionAccess.query.filter_by(user_id=user.id).first())}
    data['credits_used'] = CreditPredictionAccess.query.filter_by(user_id=user.id).count()
    return jsonify(success=True, user=data)


@api_bp.route('/api/admin/users/<int:user_id>/credits', methods=['POST'])
@_api_admin_required
def admin_user_credits_api(user_id):
    user, admin = User.query.get_or_404(user_id), _current_user()
    if user.is_admin:
        return jsonify(success=False, error='Les crédits d’un administrateur ne sont pas modifiables.'), 403
    payload = request.get_json(silent=True) or {}
    try:
        delta = int(payload.get('delta', payload.get('credits', 0)))
    except (TypeError, ValueError):
        delta = 0
    if not delta or abs(delta) > 1000:
        return jsonify(success=False, error='Le montant doit être compris entre 1 et 1000 crédits.'), 400
    balance = PredictionCreditBalance.query.filter_by(user_id=user.id).first()
    before = _balance(user.id)
    if delta < 0:
        if not balance or before < abs(delta):
            return jsonify(success=False, error='Solde insuffisant.'), 409
        changed = (PredictionCreditBalance.query.filter_by(user_id=user.id)
                   .filter(PredictionCreditBalance.credits >= abs(delta))
                   .update({PredictionCreditBalance.credits: PredictionCreditBalance.credits + delta}, synchronize_session=False))
        if changed != 1:
            db.session.rollback()
            return jsonify(success=False, error='Le solde a changé, réessayez.'), 409
        reason = 'admin_revoke'
    else:
        if not balance:
            balance = PredictionCreditBalance(user_id=user.id, credits=0)
            db.session.add(balance)
        balance.credits = before + delta
        reason = 'admin_grant'
    db.session.add(PredictionCreditTransaction(user_id=user.id, amount=delta, reason=reason, admin_id=admin.id))
    credit_title = 'Crédits mis à jour'
    credit_message = f'Votre solde a été modifié de {delta:+d} crédit(s).'
    notification = Notification(user_id=user.id, is_global=False,
        title=credit_title, message=credit_message,
        notification_type='credits', priority='normal', created_by=admin.id)
    db.session.add(notification)
    db.session.commit()
    from push_notifications import send_push_to_user
    send_push_to_user(user.id, credit_title, credit_message,
                      route='subscription', channel='credits',
                      dedupe_key=f'credits-{int(datetime.utcnow().timestamp() * 1000)}',
                      notification_id=notification.id)
    log_action('admin_action', f'Crédits modifiés pour {user.username}: {delta:+d}',
               user_id=user.id, admin_id=admin.id, severity='warning' if delta < 0 else 'info')
    return jsonify(success=True, user_id=user.id, credits=_balance(user.id), delta=delta)


@api_bp.route('/api/admin/users/<int:user_id>/toggle-active', methods=['POST'])
@_api_admin_required
def admin_toggle_active_api(user_id):
    user = User.query.get_or_404(user_id)
    if user.is_admin:
        return jsonify(success=False, error='Un compte administrateur ne peut pas être désactivé.'), 403
    user.is_active = not user.is_active
    db.session.commit()
    return jsonify(success=True, is_active=bool(user.is_active))


@api_bp.route('/api/admin/users/<int:user_id>/toggle-admin', methods=['POST'])
@_api_admin_required
def admin_toggle_admin_api(user_id):
    user, admin = User.query.get_or_404(user_id), _current_user()
    if user.id == admin.id:
        return jsonify(success=False, error='Vous ne pouvez pas modifier votre propre rôle.'), 403
    user.is_admin = not user.is_admin
    db.session.commit()
    return jsonify(success=True, is_admin=bool(user.is_admin))


@api_bp.route('/api/admin/users/<int:user_id>/reset-trial', methods=['POST'])
@_api_admin_required
def admin_reset_trial_api(user_id):
    user = User.query.get_or_404(user_id)
    if user.is_admin:
        return jsonify(success=False, error='Action indisponible pour un administrateur.'), 403
    FreePredictionAccess.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    return jsonify(success=True, trial_available=True)


@api_bp.route('/api/admin/users/<int:user_id>', methods=['DELETE'])
@_api_admin_required
def admin_delete_user_api(user_id):
    user, admin = db.session.get(User, user_id), _current_user()
    if not user:
        return jsonify(success=False, error='Compte introuvable.'), 404
    if user.is_admin or user.id == admin.id:
        return jsonify(success=False, error='Ce compte ne peut pas être supprimé.'), 403
    username = user.username
    try:
        purge_user(user, fallback_admin_id=admin.id)
    except UserPurgeError as exc:
        return jsonify(success=False, error=str(exc)), 409
    log_action('admin_action', f'Compte supprimé définitivement: {username}',
               admin_id=admin.id, severity='warning')
    return jsonify(success=True, username=username)


@api_bp.route('/api/admin/activity')
@_api_admin_required
def admin_activity_api():
    query = SystemLog.query.order_by(SystemLog.created_at.desc())
    rows, pagination, _, error, status = _pagination(query)
    if error:
        return error, status
    return jsonify(success=True, activity=[{
        'id': row.id, 'action': row.action_type, 'message': row.message, 'severity': row.severity,
        'user_id': row.user_id, 'admin_id': row.admin_id, 'created_at': _iso(row.created_at),
    } for row in rows], pagination=pagination)


@api_bp.route('/api/admin/notifications')
@_api_admin_required
def admin_notifications_api():
    query = Notification.query.order_by(Notification.created_at.desc())
    rows, pagination, _, error, status = _pagination(query)
    if error:
        return error, status
    return jsonify(success=True, notifications=[_notification_payload(row, _current_user()) for row in rows], pagination=pagination)


def _prediction_from_payload(prediction, payload):
    required = ('match_id', 'team1', 'team2', 'league', 'consensus_type', 'consensus_result')
    for key in required:
        if key in payload:
            setattr(prediction, key, int(payload[key]) if key == 'match_id' else str(payload[key])[:200])
    missing = [key for key in required if not getattr(prediction, key, None)]
    if missing:
        return f'Champs requis: {", ".join(missing)}.'
    for key in ('consensus_probability', 'confidence', 'recommended_odd'):
        if key in payload and payload[key] is not None:
            try:
                setattr(prediction, key, float(payload[key]))
            except (TypeError, ValueError):
                return f'Valeur invalide pour {key}.'
    if 'recommended_action' in payload:
        prediction.recommended_action = str(payload['recommended_action'])[:100]
    if not prediction.recommended_action:
        prediction.recommended_action = 'MISE'
    for key in ('is_valid', 'is_locked'):
        if key in payload:
            setattr(prediction, key, bool(payload[key]))
    if 'extra_data' in payload:
        prediction.extra_data = json.dumps(payload['extra_data'], ensure_ascii=False) if isinstance(payload['extra_data'], (dict, list)) else str(payload['extra_data'])
    return None


@api_bp.route('/api/admin/predictions', methods=['GET', 'POST'])
@_api_admin_required
def admin_predictions_api():
    if request.method == 'POST':
        prediction = Prediction(consensus_probability=0, confidence=0, recommended_action='MISE')
        error = _prediction_from_payload(prediction, request.get_json(silent=True) or {})
        if error:
            return jsonify(success=False, error=error), 400
        db.session.add(prediction)
        db.session.commit()
        return jsonify(success=True, prediction=prediction.to_dict()), 201
    query = Prediction.query.order_by(Prediction.created_at.desc())
    rows, pagination, _, error, status = _pagination(query)
    if error:
        return error, status
    return jsonify(success=True, predictions=[row.to_dict() for row in rows], pagination=pagination)


@api_bp.route('/api/admin/predictions/<int:prediction_id>', methods=['PATCH', 'DELETE'])
@_api_admin_required
def admin_prediction_api(prediction_id):
    prediction = Prediction.query.get_or_404(prediction_id)
    if request.method == 'DELETE':
        db.session.delete(prediction)
        db.session.commit()
        return jsonify(success=True)
    error = _prediction_from_payload(prediction, request.get_json(silent=True) or {})
    if error:
        return jsonify(success=False, error=error), 400
    db.session.commit()
    return jsonify(success=True, prediction=prediction.to_dict())


@api_bp.route('/api/admin/backups')
@_api_admin_required
def admin_backups_api():
    rows, pagination, _, error, status = _pagination(BackupLog.query.order_by(BackupLog.created_at.desc()))
    if error:
        return error, status
    return jsonify(success=True, backups=[{
        'id': row.id, 'type': row.backup_type, 'status': row.status, 'file_size': row.file_size,
        'created_at': _iso(row.created_at),
    } for row in rows], pagination=pagination)


@api_bp.route('/api/admin/collected-matches')
@_api_admin_required
def admin_collected_matches_api():
    rows, pagination, _, error, status = _pagination(CollectedMatch.query.order_by(CollectedMatch.created_at.desc()))
    if error:
        return error, status
    return jsonify(success=True, matches=[row.to_dict() for row in rows], pagination=pagination)


@api_bp.route('/api/admin/collected-matches/<int:match_id>', methods=['DELETE'])
@_api_admin_required
def admin_collected_match_api(match_id):
    row = CollectedMatch.query.get_or_404(match_id)
    db.session.delete(row)
    db.session.commit()
    return jsonify(success=True)


@api_bp.route('/api/matches/<int:match_id>')
@_api_login_required
def api_match(match_id):
    from fifa1 import fetch_live_matches
    matches, stale, updated_at, source = fetch_live_matches(with_metadata=True)
    match = next((item for item in matches if str(item.get('I')) == str(match_id)), None)
    if not match:
        return jsonify(success=False, error='Match introuvable.'), 404
    return jsonify(success=True, match=match, feed={'source': source, 'stale': bool(stale), 'updated_at': _iso(updated_at)})


@api_bp.route('/api/matches/<int:match_id>/analysis')
@_api_login_required
def api_match_analysis(match_id):
    from fifa1 import prediction_access_for
    user = _current_user()
    access = prediction_access_for(user, str(match_id))
    if access not in ('unlimited', 'same_trial', 'same_credit'):
        return jsonify(success=False, error='Confirmation de consultation requise avant d’afficher l’analyse.', access=access), 402
    prediction = Prediction.query.filter_by(match_id=match_id, is_valid=True).order_by(Prediction.created_at.desc()).first()
    if not prediction:
        return jsonify(success=False, error='Analyse indisponible pour ce match.'), 404
    return jsonify(success=True, access=access, analysis=prediction.to_dict())


@api_bp.route('/api/matches/<int:match_id>/analytics')
@_api_login_required
def api_match_analytics(match_id):
    picks = TrackedPrediction.query.filter_by(match_id=str(match_id)).order_by(TrackedPrediction.created_at.desc()).limit(50).all()
    return jsonify(success=True, match_id=match_id, analytics={
        'tracked_predictions': len(picks),
        'won': sum(p.status == 'won' for p in picks), 'lost': sum(p.status == 'lost' for p in picks),
        'pending': sum(p.status == 'pending' for p in picks),
        'average_probability': round(sum(p.probability or 0 for p in picks) / len(picks), 3) if picks else None,
    })


@api_bp.route('/api/coupons/<string:code>')
@_api_login_required
def api_coupon(code):
    coupon = TrackingCoupon.query.filter_by(code=code).first_or_404()
    user = _current_user()
    if coupon.user_id and coupon.user_id != user.id and not user.is_admin:
        return jsonify(success=False, error='Accès refusé.'), 403
    return jsonify(success=True, coupon={
        'id': coupon.id, 'code': coupon.code, 'market': coupon.market, 'status': coupon.status,
        'match_count': coupon.match_count, 'total_odds': coupon.total_odds,
        'created_at': _iso(coupon.created_at),
        'picks': [{'match_id': p.match_id, 'home': p.home, 'away': p.away, 'market': p.market,
                   'selection': p.selection, 'odds': p.book_odds, 'status': p.status}
                  for p in coupon.picks.order_by(TrackedPrediction.id.asc()).all()],
    })


@api_bp.route('/api/notifications/events')
@_api_login_required
def api_notification_events():
    user = _current_user()
    since = request.args.get('since')
    query = visible_notifications(user).filter(
        or_(Notification.expires_at.is_(None), Notification.expires_at > datetime.utcnow()))
    if since:
        try:
            query = query.filter(Notification.created_at > datetime.fromisoformat(since.replace('Z', '+00:00')).replace(tzinfo=None))
        except ValueError:
            return jsonify(success=False, error='Paramètre since invalide.'), 400
    # Le flux sert de curseur « depuis » (ordre chronologique) mais aussi de
    # repli pour la boîte de réception : dans ce cas l'application demande le
    # plus récent d'abord, sinon elle affichait les 100 plus vieux messages.
    order = 'desc' if request.args.get('order') == 'desc' else 'asc'
    if order == 'desc':
        query = query.order_by(Notification.created_at.desc(), Notification.id.desc())
    else:
        query = query.order_by(Notification.created_at.asc())
    rows = query.limit(100).all()
    global_ids = [row.id for row in rows if row.is_global]
    read_global_ids = {row[0] for row in db.session.query(NotificationRead.notification_id).filter(
        NotificationRead.user_id == user.id, NotificationRead.notification_id.in_(global_ids or [-1])).all()}
    return jsonify(success=True, order=order,
                   events=[_notification_payload(row, user, read_global_ids) for row in rows],
                   server_time=datetime.utcnow().isoformat() + 'Z')


@api_bp.route('/api/notifications/inbox')
@_api_login_required
def api_notifications_inbox():
    """Boîte de réception : messages les plus récents d'abord."""
    user = _current_user()
    try:
        limit = max(1, min(200, int(request.args.get('limit', 100))))
    except (TypeError, ValueError):
        return jsonify(success=False, error='Limite invalide.'), 400
    visible = visible_notifications(user).filter(
        or_(Notification.expires_at.is_(None), Notification.expires_at > datetime.utcnow()))
    rows = visible.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    global_ids = [row.id for row in rows if row.is_global]
    read_global_ids = {row[0] for row in db.session.query(NotificationRead.notification_id).filter(
        NotificationRead.user_id == user.id, NotificationRead.notification_id.in_(global_ids or [-1])).all()}
    payload = [_notification_payload(row, user, read_global_ids) for row in rows]
    # Le badge de l'application demande les 4 derniers messages : compter les
    # non-lus de cette page annonçait « 2 » alors que la boîte en contenait 6.
    global_read = db.session.query(NotificationRead.id).filter(
        NotificationRead.notification_id == Notification.id,
        NotificationRead.user_id == user.id).exists()
    # Même règle que _notification_payload : un message direct suit is_read,
    # une annonce globale (même l'ancienne copie par compte) suit les accusés
    # de lecture, sans quoi une annonce déjà lue restait comptée à vie.
    unread_clause = or_(
        (Notification.is_global == False) & (Notification.user_id == user.id)
        & (Notification.is_read == False),
        (Notification.is_global == True) & (~global_read))
    return jsonify(success=True, notifications=payload,
                   unread_count=visible.filter(unread_clause).count())


@api_bp.route('/api/notifications/<int:notification_id>')
@_api_login_required
def api_notification_detail(notification_id):
    """Message complet ouvert depuis la boîte de réception ou un push."""
    user = _current_user()
    notification = db.session.get(Notification, notification_id)
    if notification is None or (notification.expires_at and notification.expires_at <= datetime.utcnow()):
        return jsonify(success=False, error='Message introuvable.'), 404
    if not can_view(user, notification):
        return jsonify(success=False, error='Accès refusé.'), 403
    read_global_ids = set()
    if notification.is_global:
        read_global_ids = {row[0] for row in db.session.query(NotificationRead.notification_id).filter_by(
            user_id=user.id, notification_id=notification.id).all()}
    return jsonify(success=True, notification=_notification_payload(notification, user, read_global_ids))


@api_bp.route('/api/notifications/<int:notification_id>/read', methods=['POST'])
@_api_login_required
def api_notification_read(notification_id):
    """Marque une notification comme lue depuis le client mobile."""
    user = _current_user()
    notification = Notification.query.get_or_404(notification_id)
    if not can_view(user, notification):
        return jsonify(success=False, error='Accès refusé.'), 403
    now = datetime.utcnow()
    if notification.is_global:
        existing = NotificationRead.query.filter_by(
            notification_id=notification.id, user_id=user.id).first()
        if not existing:
            db.session.add(NotificationRead(
                notification_id=notification.id, user_id=user.id, read_at=now))
    else:
        notification.is_read = True
        notification.read_at = now
    db.session.commit()
    return jsonify(success=True, notification_id=notification.id)


@api_bp.route('/api/notifications/read-all', methods=['POST'])
@_api_login_required
def api_notifications_read_all():
    """Marque toutes les notifications visibles du compte comme lues."""
    user = _current_user()
    now = datetime.utcnow()
    unread_global_query = visible_announcements(user).filter(
        or_(Notification.expires_at.is_(None), Notification.expires_at > now),
        ~db.session.query(NotificationRead.id).filter(
            NotificationRead.notification_id == Notification.id,
            NotificationRead.user_id == user.id).exists())
    for item in unread_global_query.all():
        db.session.add(NotificationRead(
            notification_id=item.id, user_id=user.id, read_at=now))
    Notification.query.filter(
        Notification.user_id == user.id, Notification.is_read == False,
        or_(Notification.expires_at.is_(None), Notification.expires_at > now)).update(
            {'is_read': True, 'read_at': now}, synchronize_session=False)
    db.session.commit()
    return jsonify(success=True)


@api_bp.route('/api/devices/register', methods=['POST'])
@_api_login_required
def api_register_device():
    payload = request.get_json(silent=True) or {}
    token = str(payload.get('token') or '').strip()
    if not token or len(token) > 512:
        return jsonify(success=False, error='Token appareil invalide.'), 400
    user = _current_user()
    device = PushDevice.query.filter_by(token=token).first()
    if not device:
        device = PushDevice(token=token, user_id=user.id)
        db.session.add(device)
    else:
        device.user_id = user.id
    device.platform = str(payload.get('platform') or 'android')[:20]
    device.device_name = str(payload.get('device_name') or '')[:120] or None
    # Version installée : elle évite d'annoncer une mise à jour à un appareil
    # qui l'a déjà. Une app ancienne n'envoie rien, on garde la dernière connue.
    version = str(payload.get('app_version') or '').strip()[:40]
    if version:
        device.app_version = version
    try:
        version_code = int(payload.get('app_version_code') or 0)
    except (TypeError, ValueError):
        version_code = 0
    if version_code > 0:
        device.app_version_code = version_code
    # Trace la dernière activité même si aucun autre champ n'a changé
    # (l'observabilité admin distingue ainsi les appareils actifs).
    device.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify(success=True, device_id=device.id)


@api_bp.route('/api/devices/test', methods=['POST'])
@_api_login_required
def api_test_device():
    """Enregistre un test dans le centre de notifications et envoie un vrai push FCM."""
    from push_notifications import send_push

    user = _current_user()
    payload = request.get_json(silent=True) or {}
    token = str(payload.get('token') or '').strip()
    query = PushDevice.query.filter_by(user_id=user.id)
    if token:
        query = query.filter_by(token=token)
    devices = query.all()
    if not devices:
        return jsonify(success=False, error='Aucun appareil enregistré pour ce compte.'), 404

    title = 'Test de notification Android'
    message = 'Votre appareil est bien enregistré dans ORACXPRED.'
    notification = Notification(
        user_id=user.id, is_global=False, title=title, message=message,
        notification_type='device_test', priority='normal', created_by=user.id,
    )
    db.session.add(notification)
    db.session.commit()

    # Les anciens jetons UUID (repli sans FCM) ne peuvent pas recevoir de push.
    push_tokens = [device.token for device in devices if len(device.token) > 80]
    push = send_push(
        push_tokens, title=title, body=message,
        route='notifications', channel='general',
        message_id=f'device-test-{notification.id}',
        dedupe_key=f'device-test:{notification.id}', kind='test', user_id=user.id)
    if not push['configured']:
        response_message = ('Test enregistré, mais le push FCM n’est pas configuré sur le serveur : '
                            + (push.get('reason') or 'compte de service manquant.'))
    elif push['sent']:
        response_message = f'Push envoyé à {push["sent"]} appareil(s).'
    elif not push_tokens:
        response_message = 'Test enregistré. Aucun jeton FCM actif : rouvrez l’app pour l’enregistrer.'
    else:
        response_message = 'Test enregistré, mais l’envoi push a échoué. Vérifiez le jeton FCM.'
    return jsonify(success=True, notification_id=notification.id,
                   registered_devices=len(devices),
                   push=push, push_configured=push['configured'],
                   message=response_message)


@api_bp.route('/api/devices/<string:token>', methods=['DELETE'])
@_api_login_required
def api_unregister_device(token):
    device = PushDevice.query.filter_by(token=token, user_id=_current_user().id).first()
    if device:
        db.session.delete(device)
        db.session.commit()
    return jsonify(success=True)


@api_bp.route('/api/push/preferences', methods=['GET'])
@_api_login_required
def api_get_push_preferences():
    from push_notifications import preferences_for_user

    return jsonify(success=True, preferences=preferences_for_user(_current_user().id))


@api_bp.route('/api/push/preferences', methods=['POST'])
@_api_login_required
def api_update_push_preferences():
    from push_notifications import save_preferences

    payload = request.get_json(silent=True) or {}
    values = payload.get('preferences')
    if not isinstance(values, dict):
        values = payload
    return jsonify(success=True, preferences=save_preferences(_current_user().id, values))


# ---------------------------------------------------------------------------
# Résultats récents (API résultats) et vérification des coupons
# ---------------------------------------------------------------------------

RESULTS_CACHE_TODAY_SECONDS = 45
RESULTS_CACHE_PAST_SECONDS = 600
RESULTS_MAX_DAYS_BACK = 31
RESULTS_PAGE_LIMIT = 300
# Au-delà, le dernier relevé d'un match est trop vieux pour dire « en cours ».
RESULTS_LIVE_FRESH_SECONDS = 8 * 60

_results_cache = {}
_results_cache_lock = threading.Lock()


def _results_day(raw):
    today = results_api.utcnow().date()
    if not raw:
        return today
    try:
        day = dt.date.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    if day > today or day < today - dt.timedelta(days=RESULTS_MAX_DAYS_BACK):
        return None
    return day


def _results_rows_for_day(day):
    """Une requête par jour, mise en cache : l'API externe ne doit pas être
    appelée à chaque ouverture de l'écran."""
    now = results_api.utcnow()
    key = day.isoformat()
    ttl = RESULTS_CACHE_TODAY_SECONDS if day == now.date() else RESULTS_CACHE_PAST_SECONDS
    with _results_cache_lock:
        cached = _results_cache.get(key)
        if cached and (now - cached[0]).total_seconds() < ttl:
            return cached[1]
    start = dt.datetime.combine(day, dt.time.min)
    end = min(start + dt.timedelta(days=1), now)
    rows = results_api.fetch_rows(start, end) if end > start else []
    with _results_cache_lock:
        _results_cache[key] = (now, rows)
        if len(_results_cache) > 40:
            for old_key, _value in sorted(_results_cache.items(),
                                          key=lambda item: item[1][0])[:10]:
                _results_cache.pop(old_key, None)
    return rows


def _score_value(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 99 else None


def _saved_age_seconds(value, now):
    try:
        moment = dt.datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return (now - moment).total_seconds()


def _result_item(row, now=None):
    final_source = str(row.get('final_source') or '').strip()
    if final_source == results_api.FINAL_SOURCE:
        state = 'final'
    elif final_source == 'last_live_snapshot':
        # L'API garde parfois un dernier relevé après le coup de sifflet.
        # Seul un relevé récent autorise à dire « en cours » ; sinon le score
        # reste provisoire, sans prétendre que le match se joue encore.
        age = _saved_age_seconds(row.get('saved_at'), now or results_api.utcnow())
        state = 'live' if age is not None and 0 <= age <= RESULTS_LIVE_FRESH_SECONDS else 'provisional'
    else:
        return None
    match_id = str(row.get('id') or '').strip()
    home = str(row.get('home') or '').strip()
    away = str(row.get('away') or '').strip()
    home_score = _score_value(row.get('score_home'))
    away_score = _score_value(row.get('score_away'))
    if not match_id or not home or not away or home_score is None or away_score is None:
        return None
    return {
        'id': match_id, 'home': home, 'away': away,
        'league': str(row.get('league') or '').strip() or 'Football virtuel',
        'kickoff': str(row.get('start_at') or ''),
        'saved_at': str(row.get('saved_at') or ''),
        'home_score': home_score, 'away_score': away_score,
        'ht_home': _score_value(row.get('ht_home')),
        'ht_away': _score_value(row.get('ht_away')),
        'result': str(row.get('result') or '').strip(),
        'state': state,
    }


@api_bp.route('/api/results')
@_api_login_required
def api_results():
    day = _results_day(request.args.get('date'))
    if day is None:
        return jsonify(success=False, error='Date de résultats invalide.'), 400
    try:
        rows = _results_rows_for_day(day)
    except Exception as exc:
        current_app.logger.warning('API résultats indisponible: %s', exc)
        return jsonify(success=False,
                       error='L’API des résultats est momentanément indisponible.'), 503

    now = results_api.utcnow()
    today = now.date()
    unique = {}
    for row in rows:
        item = _result_item(row, now=now)
        if item:
            unique[item['id']] = item
    items = list(unique.values())
    leagues = sorted({item['league'] for item in items})

    league = str(request.args.get('league') or '').strip()
    query = normalise_name(request.args.get('q') or '')
    if league and league != 'Toutes':
        items = [item for item in items if item['league'] == league]
    if query:
        items = [item for item in items
                 if query in normalise_name(f"{item['home']} {item['away']} {item['league']}")]

    ordered = sorted(items, key=lambda item: item['saved_at'], reverse=True)
    total = len(ordered)
    final_count = sum(1 for item in ordered if item['state'] == 'final')
    returned = ordered[:RESULTS_PAGE_LIMIT]
    return jsonify(success=True, date=day.isoformat(), today=today.isoformat(),
                   source=results_api.SOURCE_NAME, leagues=leagues,
                   counts={'total': total, 'returned': len(returned),
                           'final': final_count, 'truncated': max(0, total - len(returned))},
                   results=returned)


def _finish_evidence(result):
    if result is None or not result.finish_marker:
        return [], None
    try:
        evidence = json.loads(result.finish_marker)
    except (TypeError, ValueError):
        evidence = [result.finish_marker]
    if not isinstance(evidence, list):
        evidence = [evidence]
    evidence = [str(item) for item in evidence]
    joined = ' '.join(evidence)
    if ('api_finished' in joined or results_api.SOURCE_NAME in joined
            or 'Résultats DB' in joined):
        label = 'API résultats'
    elif 'Archive locale' in joined:
        label = 'Archive locale'
    else:
        label = 'Flux 888Starz'
    return evidence, label


def _audit_payload(log):
    try:
        return json.loads(log.payload or '{}')
    except (TypeError, ValueError):
        return {}


@api_bp.route('/api/results/coupons')
@_api_login_required
def api_results_coupons():
    user = _current_user()
    try:
        limit = max(1, min(20, int(request.args.get('limit', 10))))
    except (TypeError, ValueError):
        return jsonify(success=False, error='Limite invalide.'), 400
    coupons = (TrackingCoupon.query.filter_by(user_id=user.id)
               .order_by(TrackingCoupon.created_at.desc(), TrackingCoupon.id.desc())
               .limit(limit).all())
    picks_by_coupon = {coupon.id: coupon.picks.order_by(TrackedPrediction.id.asc()).all()
                       for coupon in coupons}
    match_ids = {pick.match_id for picks in picks_by_coupon.values() for pick in picks}
    results = {}
    audits = {}
    if match_ids:
        results = {row.match_id: row for row in TrackingMatchResult.query
                   .filter(TrackingMatchResult.match_id.in_(match_ids)).all()}
        for log in (VeritasAuditLog.query
                    .filter(VeritasAuditLog.entity_type == 'match',
                            VeritasAuditLog.entity_id.in_(match_ids),
                            VeritasAuditLog.event.in_(('result_score_backfilled',
                                                       'result_score_corrected')))
                    .order_by(VeritasAuditLog.id.desc()).all()):
            audits.setdefault(log.entity_id, []).append(log)

    output = []
    for coupon in coupons:
        picks = []
        for pick in picks_by_coupon.get(coupon.id, []):
            result = results.get(pick.match_id)
            evidence, source_label = _finish_evidence(result)
            logs = audits.get(pick.match_id, [])
            correction = next((log for log in logs
                               if log.event == 'result_score_corrected'), None)
            backfilled = next((log for log in logs
                               if log.event == 'result_score_backfilled'), None)
            detail = _audit_payload(correction or backfilled) if (correction or backfilled) else {}
            if correction or backfilled:
                # Le score retenu vient de l'API, même si la fin a été prouvée
                # par le flux : la source affichée doit le dire.
                source_label = 'API résultats'
            home_score = result.home_score if result else pick.home_score
            away_score = result.away_score if result else pick.away_score
            finished = bool(result and result.finish_marker)
            picks.append({
                'match_id': pick.match_id, 'home': pick.home, 'away': pick.away,
                'league': pick.league, 'kickoff': _iso(pick.kickoff),
                'market': pick.market, 'selection': pick.selection,
                'status': pick.status, 'settled_at': _iso(pick.settled_at),
                'home_score': home_score, 'away_score': away_score,
                'finished': finished,
                'source': source_label or ('En attente' if not finished else 'Preuve sans score'),
                'evidence': evidence,
                'corrected': bool(correction),
                'corrected_from': detail.get('stored') if correction else None,
                'corrected_to': detail.get('adopted') if correction else None,
            })
        output.append({
            'id': coupon.id, 'code': coupon.code, 'status': coupon.status,
            'market': coupon.market, 'match_count': coupon.match_count,
            'created_at': _iso(coupon.created_at), 'picks': picks,
        })
    return jsonify(success=True, coupons=output,
                   generated_at=_iso(results_api.utcnow()))


@api_bp.route('/api/app/config')
def api_app_config():
    from push_notifications import status as push_status

    apk = android_apk_metadata(current_app.static_folder)
    response = jsonify(success=True, config={
        'name': 'ORACXPRED', 'version': '1', 'theme_color': '#5b64d8',
        'supported_platforms': ['android'], 'push_configured': push_status()['configured'],
        'latest_android': {
            'version': ANDROID_APP_VERSION,
            'version_code': ANDROID_APP_VERSION_CODE,
            # Le binaire, pas la page HTML /telecharger.
            'download_url': ANDROID_APK_DOWNLOAD_PATH,
            'available': apk['available'],
            'size_bytes': apk['size_bytes'],
            'sha256': apk['sha256'],
            # Affichées dans l'app avant l'installation : l'utilisateur voit
            # ce qu'il gagne à mettre à jour, pas seulement un numéro.
            'notes': android_release_notes(),
        },
        'features': {
            'notifications': True, 'match_following': True, 'coupon_history': True,
            'profile_photo': True, 'admin': True, 'push_notifications': True,
            'push_preferences': True,
        },
        'prediction_offers': prediction_contact_details(),
    })
    # Une réponse mise en cache par un proxy empêcherait les appareils de voir
    # une nouvelle version pendant plusieurs heures.
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    return response
