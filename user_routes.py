"""
👤 ROUTES UTILISATEUR ORACXPRED
================================
Gestion des utilisateurs : inscription, connexion, notifications, etc.
"""

from flask import Blueprint, current_app, request, render_template_string, session, redirect, url_for, jsonify, send_from_directory, send_file, g
from datetime import datetime, timedelta
from sqlalchemy import or_
from io import BytesIO
import os

from models import (
    db, User, Prediction, Notification, NotificationRead, UserPredictionAccess,
    FreePredictionAccess, PredictionCreditBalance, CreditPredictionAccess,
    PredictionConsultation, PredictionCreditTransaction, TrackedPrediction,
    TrackingCoupon
)
from oracxpred_utils import (
    read_profile_photo, delete_profile_photo, create_persistent_session,
    ensure_user_unique_id, delete_persistent_session
)
from prediction_manager import log_action
from registration_guard import (
    account_limit_reason, client_ip, record_blocked_registration,
    registration_block_message, request_device_key, trial_already_used
)
from notification_scope import can_view, visible_announcements, visible_notifications

user_bp = Blueprint('user', __name__)

@user_bp.route('/register', methods=['GET', 'POST'])
def user_register():
    """Inscription utilisateur avec upload de photo"""
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        
        # Upload de photo de profil
        profile_photo_file = request.files.get('profile_photo')
        profile_photo_payload = None
        
        # Charger le template
        template = get_template('register')
        if not template:
            from fifa1 import USER_REGISTER_TEMPLATE as template
        
        if not username or not password:
            return render_template_string(template, 
                error="Nom d'utilisateur et mot de passe requis")
        
        if password != confirm_password:
            return render_template_string(template, 
                error="Les mots de passe ne correspondent pas")

        if profile_photo_file and profile_photo_file.filename:
            profile_photo_payload = read_profile_photo(profile_photo_file)
            if not profile_photo_payload:
                return render_template_string(template,
                    error="Photo invalide. Utilisez PNG, JPG, GIF ou WebP (5 Mo maximum).")
        
        if User.query.filter_by(username=username).first():
            return render_template_string(template, 
                error="Nom d'utilisateur déjà pris")
        if email and User.query.filter_by(email=email).first():
            return render_template_string(template,
                error="Cette adresse e-mail est déjà utilisée")

        device_key = getattr(g, 'device_key', None) or request_device_key()
        ip_address = client_ip()
        blocked = account_limit_reason(device_key, ip_address)
        if blocked:
            record_blocked_registration(device_key, ip_address, username, blocked)
            message = registration_block_message(blocked)
            if 'application/json' in request.headers.get('Accept', ''):
                return jsonify(success=False, error=message), 429
            return render_template_string(template, error=message), 429

        # Créer l'utilisateur
        user = User(
            username=username,
            email=email or None,
            is_admin=False,
            is_approved=True,
            is_active=True,
            device_key=device_key,
            ip_address=ip_address,
            unique_id=str(uuid.uuid4())
        )
        user.set_password(password)
        if profile_photo_payload:
            user.profile_photo_data, user.profile_photo_mimetype = profile_photo_payload
            user.profile_photo = None
        db.session.add(user)
        db.session.flush()
        # Avertir chaque administrateur dans le centre de notifications dès
        # qu'un compte est créé, sans exposer la notification aux autres joueurs.
        admins = User.query.filter_by(is_admin=True, is_active=True).all()
        for admin in admins:
            db.session.add(Notification(
                user_id=admin.id,
                is_global=False,
                title="Nouvelle inscription",
                message=f"{username} vient de créer un compte. Consultez la gestion des comptes.",
                notification_type="new_account",
                priority="normal",
                display_duration=8000,
                is_read=False,
                created_by=user.id,
            ))
        db.session.commit()
        
        log_action('user_register', f"Inscription: {username}", user_id=user.id, severity='info')
        return redirect(url_for('user.user_login'))
    
    template = get_template('register')
    if not template:
        from fifa1 import USER_REGISTER_TEMPLATE as template
    return render_template_string(template)


@user_bp.route('/login', methods=['GET', 'POST'])
def user_login():
    """Connexion unifiée - Admin et utilisateur utilisent la même page"""
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            template = get_template('login')
            if not template:
                from fifa1 import USER_LOGIN_TEMPLATE as template

            if not user.is_active:
                return render_template_string(template,
                    error="Votre compte a été désactivé. Contactez l'administrateur.")

            # Créer la session
            session['user_id'] = user.id
            session['username'] = user.username
            session.permanent = True

            # La session reste liée à l'appareil pendant 30 jours, même après fermeture du navigateur.
            old_token = request.cookies.get('persistent_session_token')
            if old_token:
                delete_persistent_session(old_token)
            token = create_persistent_session(
                user.id,
                ip_address=request.remote_addr,
                user_agent=request.headers.get('User-Agent'),
                duration_days=30
            )
            session['persistent_token'] = token

            user.last_login_at = datetime.utcnow()
            user.last_seen_at = user.last_login_at
            ensure_user_unique_id(user)
            # Rattache aussi les comptes créés avant la limite : leur prochain
            # compte sera compté sur ce téléphone.
            device_key = getattr(g, 'device_key', None) or request_device_key()
            if device_key and not user.device_key:
                user.device_key = device_key
            db.session.commit()

            log_action('user_login', f"Connexion: {username} (Admin: {user.is_admin})", user_id=user.id, severity='info')

            # Toute connexion rejoint le même espace; les menus admin dépendent du rôle.
            response = redirect(url_for('home'))
            response.set_cookie(
                'persistent_session_token', token,
                max_age=30 * 24 * 60 * 60,
                httponly=True,
                secure=current_app.config.get('SESSION_COOKIE_SECURE', False),
                samesite='Lax',
                path='/'
            )
            return response

        template = get_template('login')
        if not template:
            from fifa1 import USER_LOGIN_TEMPLATE as template

        log_action('user_login_failed', f"Tentative de connexion échouée: {username}", severity='warning')
        return render_template_string(template, error="Identifiants incorrects")

    template = get_template('login')
    if not template:
        from fifa1 import USER_LOGIN_TEMPLATE as template
    return render_template_string(template)


@user_bp.route('/logout')
def user_logout():
    """Déconnexion utilisateur"""
    user = User.query.get(session.get('user_id'))
    if user:
        log_action('user_logout', f"Déconnexion utilisateur: {user.username}", user_id=user.id, severity='info')
    
    # Supprimer la session persistante
    token = session.get('persistent_token') or request.cookies.get('persistent_session_token')
    if token:
        delete_persistent_session(token)
    
    session.clear()
    response = redirect(url_for('home'))
    response.delete_cookie('persistent_session_token', path='/')
    return response


@user_bp.route('/notifications')
def user_notifications():
    """Notifications de l'utilisateur"""
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('user.user_login'))
    
    user = User.query.get(user_id)
    if not user:
        return redirect(url_for('user.user_login'))
    
    # Récupérer les notifications non lues, non expirées et leur total exact.
    global_read = db.session.query(NotificationRead.id).filter(
        NotificationRead.notification_id == Notification.id,
        NotificationRead.user_id == user_id).exists()
    unread_query = visible_notifications(user).filter(or_(
        (Notification.user_id == user_id) & (Notification.is_read == False),
        (Notification.is_global == True) & (~global_read)
    )).filter((Notification.expires_at.is_(None)) | (Notification.expires_at > datetime.utcnow()))
    unread_count = unread_query.count()
    notifications = unread_query.order_by(Notification.created_at.desc()).limit(50).all()
    
    return jsonify({
        'unread_count': unread_count,
        'notifications': [{
            'id': n.id,
            'title': n.title,
            'message': n.message,
            'type': n.notification_type,
            'url': _notification_url(n, user),
            'priority': n.priority,
            'display_duration': n.display_duration,
            'created_at': n.created_at.isoformat()
        } for n in notifications]
    })


def _notification_url(notification, user):
    kind = (notification.notification_type or '').lower()
    if kind == 'new_account' and user.is_admin:
        return '/admin/users'
    if 'coupon' in kind or 'result' in kind:
        return '/coupon#coupon-history'
    if 'match' in kind or 'prediction' in kind:
        return '/suivi'
    if 'credit' in kind or 'account' in kind:
        return '/profile'
    return '/admin/notifications' if user.is_admin else '/profile'


def _notification_category_query(query, category):
    category = (category or 'all').lower()
    if category == 'coupon':
        return query.filter(Notification.notification_type.ilike('%coupon%'))
    if category == 'match':
        return query.filter(or_(Notification.notification_type.ilike('%match%'),
                                Notification.notification_type.ilike('%prediction%'),
                                Notification.notification_type.ilike('%result%')))
    if category == 'account':
        return query.filter(or_(Notification.notification_type.ilike('%credit%'),
                                Notification.notification_type.ilike('%account%')))
    if category == 'admin':
        return query.filter(Notification.is_global == True)
    return query


@user_bp.route('/notifications/feed')
def user_notifications_feed():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'error': 'Non authentifié'}), 401
    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'Compte introuvable'}), 401
    try:
        page = max(1, int(request.args.get('page', '1')))
        per_page = max(1, min(50, int(request.args.get('per_page', '20'))))
    except (TypeError, ValueError):
        return jsonify({'error': 'Pagination invalide'}), 400
    category, state = request.args.get('category', 'all'), request.args.get('state', 'all')
    visible = visible_notifications(user).filter(
        or_(Notification.expires_at.is_(None), Notification.expires_at > datetime.utcnow()))
    query = _notification_category_query(visible, category)
    global_read = db.session.query(NotificationRead.id).filter(
        NotificationRead.notification_id == Notification.id,
        NotificationRead.user_id == user_id).exists()
    unread_clause = or_((Notification.user_id == user_id) & (Notification.is_read == False),
                        (Notification.is_global == True) & (~global_read))
    if state == 'unread':
        query = query.filter(unread_clause)
    elif state == 'read':
        query = query.filter(or_((Notification.user_id == user_id) & (Notification.is_read == True),
                                 (Notification.is_global == True) & global_read))
    total = query.count()
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    rows = query.order_by(Notification.created_at.desc(), Notification.id.desc()).offset(
        (page - 1) * per_page).limit(per_page).all()
    global_ids = {row.id for row in rows if row.is_global}
    read_global_ids = {row[0] for row in db.session.query(NotificationRead.notification_id).filter(
        NotificationRead.user_id == user_id,
        NotificationRead.notification_id.in_(global_ids or {-1})).all()}
    def category_name(notification):
        kind = (notification.notification_type or '').lower()
        if 'coupon' in kind or 'result' in kind: return 'coupon'
        if 'match' in kind or 'prediction' in kind: return 'match'
        if 'credit' in kind or 'account' in kind: return 'account'
        return 'admin' if notification.is_global else 'info'
    unread_count = visible.filter(unread_clause).count()
    return jsonify(success=True, unread_count=unread_count,
                   pagination={'page': page, 'pages': pages, 'total': total},
                   notifications=[{'id': n.id, 'title': n.title, 'message': n.message,
                       'type': n.notification_type, 'category': category_name(n),
                       'priority': n.priority,
                       'is_read': n.is_read if not n.is_global else n.id in read_global_ids,
                       'created_at': n.created_at.isoformat(), 'url': _notification_url(n, user)}
                       for n in rows])


@user_bp.route('/notifications/read-all', methods=['POST'])
def user_notifications_read_all():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'error': 'Non authentifié'}), 401
    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': 'Non authentifié'}), 401
    now = datetime.utcnow()
    unread_global_query = visible_announcements(user).filter(
        or_(Notification.expires_at.is_(None), Notification.expires_at > now),
        ~db.session.query(NotificationRead.id).filter(
            NotificationRead.notification_id == Notification.id,
            NotificationRead.user_id == user_id).exists())
    for item in unread_global_query.all():
        db.session.add(NotificationRead(notification_id=item.id, user_id=user_id, read_at=now))
    Notification.query.filter(Notification.user_id == user_id, Notification.is_read == False,
        or_(Notification.expires_at.is_(None), Notification.expires_at > now)).update(
            {'is_read': True, 'read_at': now}, synchronize_session=False)
    db.session.commit()
    return jsonify(success=True)


@user_bp.route('/notifications/center')
def user_notification_center():
    if not session.get('user_id') or not User.query.get(session.get('user_id')):
        return redirect(url_for('user.user_login'))
    from notification_center_template import NOTIFICATION_CENTER_TEMPLATE
    return render_template_string(NOTIFICATION_CENTER_TEMPLATE)


@user_bp.route('/notification/<int:notification_id>/read', methods=['POST'])
def mark_notification_read(notification_id):
    """Marquer une notification comme lue"""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'error': 'Non authentifié'}), 401
    
    notification = Notification.query.get_or_404(notification_id)
    user = User.query.get(user_id)
    if not user or not can_view(user, notification):
        return jsonify({'error': 'Non autorisé'}), 403
    
    if notification.is_global:
        already_read = NotificationRead.query.filter_by(
            notification_id=notification.id, user_id=user_id).first()
        if not already_read:
            db.session.add(NotificationRead(notification_id=notification.id, user_id=user_id))
    else:
        notification.is_read = True
        notification.read_at = datetime.utcnow()
    db.session.commit()
    
    return jsonify({'success': True})


@user_bp.route('/profile', methods=['GET', 'POST'])
def user_profile():
    """Affiche et met à jour les informations personnelles de l'utilisateur."""
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('user.user_login'))
    
    user = User.query.get(user_id)
    if not user:
        return redirect(url_for('user.user_login'))

    status = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')
        photo = request.files.get('profile_photo')
        remove_photo = request.form.get('remove_photo') == '1'

        if not username:
            status = ('error', "Le nom d'utilisateur est obligatoire.")
        elif User.query.filter(User.username == username, User.id != user.id).first():
            status = ('error', "Ce nom d'utilisateur est déjà utilisé.")
        elif email and User.query.filter(User.email == email, User.id != user.id).first():
            status = ('error', "Cette adresse e-mail est déjà utilisée.")
        elif new_password and not user.check_password(current_password):
            status = ('error', "Saisissez votre mot de passe actuel pour le modifier.")
        elif new_password and len(new_password) < 8:
            status = ('error', "Le nouveau mot de passe doit contenir au moins 8 caractères.")
        elif new_password != confirm_password:
            status = ('error', "La confirmation du nouveau mot de passe ne correspond pas.")
        else:
            new_photo_payload = None
            if photo and photo.filename:
                new_photo_payload = read_profile_photo(photo)
                if not new_photo_payload:
                    status = ('error', "Photo invalide. Utilisez PNG, JPG, GIF ou WebP (5 Mo maximum).")

            if not status:
                old_photo_path = user.profile_photo
                user.username = username
                user.email = email or None
                if new_password:
                    user.set_password(new_password)
                if new_photo_payload:
                    user.profile_photo_data, user.profile_photo_mimetype = new_photo_payload
                    user.profile_photo = None
                elif remove_photo:
                    user.profile_photo_data = None
                    user.profile_photo_mimetype = None
                    user.profile_photo = None
                session['username'] = username
                db.session.commit()
                if (new_photo_payload or remove_photo) and old_photo_path:
                    delete_profile_photo(old_photo_path)
                status = ('success', 'Votre profil a été mis à jour.')
    
    account_trial_used = bool(FreePredictionAccess.query.filter_by(user_id=user_id).first())
    trial_used = trial_already_used(user, account_trial_used=account_trial_used)
    balance = PredictionCreditBalance.query.filter_by(user_id=user_id).first()
    prediction_credits = balance.credits if balance else 0
    predictions_used = CreditPredictionAccess.query.filter_by(user_id=user_id).count() + int(account_trial_used)
    today = datetime.utcnow().date()
    day_start = datetime.combine(today, datetime.min.time())
    day_end = day_start + timedelta(days=1)
    viewed_match_ids = {
        row[0] for row in PredictionConsultation.query.with_entities(
            PredictionConsultation.match_id
        ).filter_by(user_id=user_id, consulted_on=today).all()
    }
    # Compatibilité pour les consultations/débits enregistrés aujourd'hui avant
    # l'activation du journal dédié.
    for access_model in (FreePredictionAccess, CreditPredictionAccess):
        viewed_match_ids.update(
            row[0] for row in access_model.query.with_entities(access_model.match_id)
            .filter(access_model.user_id == user_id,
                    access_model.accessed_at >= day_start,
                    access_model.accessed_at < day_end).all()
            if row[0]
        )
    viewed_match_ids.update(
        row[0] for row in PredictionCreditTransaction.query.with_entities(
            PredictionCreditTransaction.match_id
        ).filter(PredictionCreditTransaction.user_id == user_id,
                 PredictionCreditTransaction.amount < 0,
                 PredictionCreditTransaction.created_at >= day_start,
                 PredictionCreditTransaction.created_at < day_end).all()
        if row[0]
    )
    viewed_match_ids.update(
        row[0] for row in TrackedPrediction.query.with_entities(TrackedPrediction.match_id)
        .join(TrackingCoupon, TrackedPrediction.coupon_id == TrackingCoupon.id)
        .filter(TrackingCoupon.user_id == user_id,
                TrackedPrediction.created_at >= day_start,
                TrackedPrediction.created_at < day_end).all()
        if row[0]
    )
    predictions_viewed_today = len(viewed_match_ids)
    
    return render_template_string(USER_PROFILE_TEMPLATE,
        user=user,
        trial_used=trial_used,
        prediction_credits=prediction_credits,
        predictions_used=predictions_used,
        predictions_viewed_today=predictions_viewed_today,
        status=status,
    )


@user_bp.route('/avatar/<int:user_id>')
def profile_avatar(user_id):
    """Sert la photo stockée en base, avec compatibilité des anciens fichiers."""
    user = User.query.get_or_404(user_id)
    if user.profile_photo_data:
        response = send_file(BytesIO(user.profile_photo_data),
                             mimetype=user.profile_photo_mimetype or 'application/octet-stream',
                             max_age=0, download_name='profile-avatar')
        response.headers['Cache-Control'] = 'private, no-store, max-age=0'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response
    if user.profile_photo:
        relative_path = str(user.profile_photo).replace('\\', '/').lstrip('/')
        if relative_path.startswith('uploads/profiles/'):
            return redirect(url_for('user.uploaded_file', filename=relative_path[len('uploads/'):]), code=302)
    return '', 404


@user_bp.route('/uploads/<path:filename>')
def uploaded_file(filename):
    """Servir les fichiers uploadés"""
    from flask import current_app
    # Les chemins stockés incluent « uploads/profiles/... »; servir depuis uploads.
    upload_folder = os.path.join(current_app.root_path, 'uploads')
    return send_from_directory(upload_folder, filename)


import uuid

# Templates - seront chargés depuis fifa1.py ou définis ici
# Pour l'instant, on utilise les templates de fifa1.py
def get_template(name):
    """Récupère un template depuis fifa1.py"""
    try:
        from fifa1 import USER_REGISTER_TEMPLATE, USER_LOGIN_TEMPLATE
        templates = {
            'register': USER_REGISTER_TEMPLATE,
            'login': USER_LOGIN_TEMPLATE,
        }
        return templates.get(name, '')
    except ImportError:
        return f"<!-- Template {name} non trouvé -->"

USER_REGISTER_TEMPLATE = None  # Sera chargé dynamiquement
USER_LOGIN_TEMPLATE = None  # Sera chargé dynamiquement
USER_PROFILE_TEMPLATE = """<!doctype html>
<html lang="fr"><head><link rel="icon" href="/static/assets/oracxpred-icon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mon profil - ORACXPRED</title>
<style>
*{box-sizing:border-box}body{font-family:Inter,system-ui,-apple-system,Segoe UI,sans-serif;background:#f3f5fa;color:#20283a;margin:0;padding:clamp(14px,4vw,38px)}
main{max-width:920px;margin:auto}.topnav{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:0 0 18px;color:#667188;font-size:13px}.topnav a{color:#5363c7;text-decoration:none;font-weight:700}
.profile-card,.panel{background:#fff;border:1px solid #e5e8f1;border-radius:18px;overflow:hidden;box-shadow:0 8px 28px #1f29410d}.cover{height:155px;background:linear-gradient(120deg,#667eea,#7165c7 52%,#8755a5);position:relative;overflow:hidden}.cover:after,.cover:before{content:'';position:absolute;border:1px solid #ffffff30;border-radius:50%}.cover:before{width:240px;height:240px;right:9%;top:-150px}.cover:after{width:150px;height:150px;right:4%;top:65px}
.identity{display:flex;align-items:flex-end;gap:18px;padding:0 28px 20px}.avatar-wrap{flex:none;margin-top:-52px;position:relative}.avatar,.avatar-placeholder{width:104px;height:104px;border-radius:50%;border:5px solid #fff;object-fit:cover;background:#eef0fa;box-shadow:0 4px 18px #19233c22}.avatar-placeholder{display:grid;place-items:center;font-size:40px;color:#667188}.identity-copy{min-width:0;flex:1;padding:12px 0 4px}.identity h1{margin:0 0 6px;font-size:clamp(22px,4vw,30px);line-height:1.15}.subline{color:#748096;font-size:14px;overflow-wrap:anywhere}.role{display:inline-block;margin-left:7px;padding:5px 9px;border-radius:30px;background:#f0edff;color:#6654b3;font-size:11px;font-weight:800;vertical-align:2px}.member{margin-top:6px;color:#929bad;font-size:12px}.actions{display:flex;gap:9px;flex-wrap:wrap;padding-bottom:5px}.btn{display:inline-flex;align-items:center;justify-content:center;min-height:40px;padding:0 15px;border:1px solid #e0e3ff;border-radius:10px;background:#eef0ff;color:#4d58ab;text-decoration:none;font-size:13px;font-weight:750}.btn.secondary{background:#fff;color:#667188;border-color:#e5e8f1}
.panel{margin-top:16px;padding:22px}.panel h2{margin:0 0 16px;font-size:17px}.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:11px}.stat{padding:15px;border:1px solid #edf0f5;border-radius:13px;background:#fafbfe;min-width:0}.stat strong{display:block;color:#5363c7;font-size:23px;line-height:1.2}.stat span{display:block;margin-top:7px;color:#768197;font-size:12px;line-height:1.35}.trial{display:inline-flex;padding:5px 9px;border-radius:20px;background:{{ '#fff1f0' if trial_used else '#eaf8ef' }};color:{{ '#b34b49' if trial_used else '#2d8651' }};font-size:12px;font-weight:750}
.edit-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}.field{display:grid;gap:6px;color:#667188;font-size:13px;font-weight:700}.field input{width:100%;min-height:44px;padding:10px 12px;border:1px solid #dfe4ee;border-radius:10px;background:#fff;color:#20283a;font:inherit}.field.full{grid-column:1/-1}.status{padding:11px 13px;border-radius:10px;margin-bottom:14px;font-size:14px}.status.success{background:#eaf8ef;color:#267348}.status.error{background:#fff1f0;color:#a43e3e}.edit-actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:15px}.btn.primary{background:#5363c7;color:white;border-color:#5363c7}
.appearance{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}.appearance h2{margin:0 0 4px}.appearance p{margin:0;color:inherit;opacity:.72;font-size:13px;line-height:1.45;max-width:58ch}.appearance .btn{flex:none;font:inherit;cursor:pointer}
@media(max-width:680px){.cover{height:122px}.identity{padding:0 17px 16px;gap:12px;flex-wrap:wrap}.avatar-wrap{margin-top:-42px}.avatar,.avatar-placeholder{width:82px;height:82px}.identity-copy{flex:1 1 calc(100% - 100px);padding-top:9px}.actions{width:100%;padding:5px 0 0}.actions .btn{flex:1}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.panel{padding:17px}.topnav{font-size:12px}.edit-grid{grid-template-columns:1fr}.field.full{grid-column:auto}.edit-grid>span{display:none}}
</style></head><body><main>
<nav class="topnav"><a href="{{ url_for('home') }}">← ORACXPRED</a><span>Mon espace personnel</span></nav>
<section class="profile-card" aria-label="Profil utilisateur"><div class="cover"></div><div class="identity">
<div class="avatar-wrap">{% if user.profile_photo_data or user.profile_photo %}<img class="avatar" src="{{ url_for('user.profile_avatar', user_id=user.id) }}" alt="Photo de profil de {{ user.username }}" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><img class="avatar default-avatar-image" src="{{ url_for('static', filename='assets/oracxpred-icon-2026.png') }}" alt="Logo ORACXPRED" hidden>{% else %}<img class="avatar default-avatar-image" src="{{ url_for('static', filename='assets/oracxpred-icon-2026.png') }}" alt="Logo ORACXPRED">{% endif %}</div>
<div class="identity-copy"><h1>{{ user.username }}{% if user.is_admin %}<span class="role">♛ Administrateur</span>{% endif %}</h1><div class="subline">{{ user.email or 'Adresse e-mail non renseignée' }}</div><div class="member">Membre depuis {{ user.created_at.strftime('%d/%m/%Y') if user.created_at else 'récemment' }}</div></div>
<div class="actions"><a class="btn" href="/subscription">＋ Obtenir des prédictions</a><a class="btn secondary" href="{{ url_for('user.user_logout') }}">Se déconnecter</a></div>
</div></section>
<form class="panel" method="post" action="{{ url_for('user.user_profile') }}" enctype="multipart/form-data" autocomplete="on">
<h2>Modifier mon profil</h2>
{% if status %}<div class="status {{ status[0] }}" role="status">{{ status[1] }}</div>{% endif %}
<div class="edit-grid">
<label class="field">Nom affiché<input name="username" value="{{ user.username }}" maxlength="80" required autocomplete="username"></label>
<label class="field">Adresse e-mail<input type="email" name="email" value="{{ user.email or '' }}" maxlength="120" autocomplete="email"></label>
<label class="field full">Photo de profil<input type="file" name="profile_photo" accept="image/png,image/jpeg,image/gif,image/webp"><small>PNG, JPG, GIF ou WebP · 5 Mo maximum</small></label>
{% if user.profile_photo_data or user.profile_photo %}<label class="field full"><span><input type="checkbox" name="remove_photo" value="1"> Supprimer ma photo actuelle</span></label>{% endif %}
<label class="field">Mot de passe actuel<input type="password" name="current_password" autocomplete="current-password"></label>
<span></span>
<label class="field">Nouveau mot de passe<input type="password" name="new_password" minlength="8" autocomplete="new-password"></label>
<label class="field">Confirmer le nouveau mot de passe<input type="password" name="confirm_password" minlength="8" autocomplete="new-password"></label>
</div><div class="edit-actions"><button class="btn primary" type="submit">Enregistrer les modifications</button></div>
</form>
<section class="panel"><h2>Mon activité prédictions</h2><div style="margin:0 0 13px"><span class="trial">Essai {{ 'déjà utilisé' if trial_used else 'disponible' }}</span></div><div class="stats">
<div class="stat"><strong>{{ prediction_credits }}</strong><span>Prédictions restantes</span></div>
<div class="stat"><strong>{{ predictions_used }}</strong><span>Prédictions utilisées</span></div>
<div class="stat"><strong>{{ predictions_viewed_today }}</strong><span>Consultées aujourd’hui</span></div>
<div class="stat"><strong>{{ 'Admin' if user.is_admin else 'Membre' }}</strong><span>Type de compte</span></div>
</div></section>
<section class="panel appearance"><div><h2>Apparence</h2><p>Choisissez le thème clair ou sombre. Le choix reste sur cet appareil.</p></div><button class="btn secondary" type="button" id="profile-theme-toggle">Mode sombre</button></section>
</main>
<script>
(function(){
  var key='oracxpred-theme', button=document.getElementById('profile-theme-toggle'), root=document.documentElement;
  if(!button)return;
  function isDark(){return root.getAttribute('data-theme')==='dark'}
  function label(){button.textContent=isDark()?'Mode clair':'Mode sombre'}
  button.addEventListener('click',function(){
    var next=isDark()?'light':'dark';
    root.setAttribute('data-theme',next);
    try{localStorage.setItem(key,next)}catch(_){}
    label();
  });
  label();
})();
</script>
</body></html>"""
