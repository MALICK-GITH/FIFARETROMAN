"""
👤 ROUTES UTILISATEUR ORACXPRED
================================
Gestion des utilisateurs : inscription, connexion, notifications, etc.
"""

from flask import Blueprint, current_app, request, render_template_string, session, redirect, url_for, jsonify, send_from_directory
from datetime import datetime
import os

from models import (
    db, User, Prediction, Notification, UserPredictionAccess,
    FreePredictionAccess, PredictionCreditBalance, CreditPredictionAccess
)
from oracxpred_utils import (
    save_profile_photo, delete_profile_photo, create_persistent_session,
    ensure_user_unique_id, delete_persistent_session
)
from prediction_manager import log_action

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
        profile_photo_path = None
        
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
        
        if User.query.filter_by(username=username).first():
            return render_template_string(template, 
                error="Nom d'utilisateur déjà pris")
        if email and User.query.filter_by(email=email).first():
            return render_template_string(template,
                error="Cette adresse e-mail est déjà utilisée")
        
        # Créer l'utilisateur
        user = User(
            username=username,
            email=email or None,
            is_admin=False,
            is_approved=True,
            is_active=True,
            unique_id=str(uuid.uuid4())
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        
        # Sauvegarder la photo de profil si fournie
        if profile_photo_file and profile_photo_file.filename:
            profile_photo_path = save_profile_photo(profile_photo_file, user.id)
            if profile_photo_path:
                user.profile_photo = profile_photo_path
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
            ensure_user_unique_id(user)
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
    
    # Récupérer les notifications non lues et récentes
    notifications = Notification.query.filter(
        (Notification.user_id == user_id) | (Notification.is_global == True)
    ).filter(
        Notification.is_read == False
    ).order_by(Notification.created_at.desc()).limit(50).all()
    
    return jsonify({
        'notifications': [{
            'id': n.id,
            'title': n.title,
            'message': n.message,
            'type': n.notification_type,
            'priority': n.priority,
            'display_duration': n.display_duration,
            'created_at': n.created_at.isoformat()
        } for n in notifications]
    })


@user_bp.route('/notification/<int:notification_id>/read', methods=['POST'])
def mark_notification_read(notification_id):
    """Marquer une notification comme lue"""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({'error': 'Non authentifié'}), 401
    
    notification = Notification.query.get_or_404(notification_id)
    
    # Vérifier que la notification appartient à l'utilisateur ou est globale
    if notification.user_id != user_id and not notification.is_global:
        return jsonify({'error': 'Non autorisé'}), 403
    
    notification.is_read = True
    notification.read_at = datetime.utcnow()
    db.session.commit()
    
    return jsonify({'success': True})


@user_bp.route('/profile')
def user_profile():
    """Profil utilisateur"""
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('user.user_login'))
    
    user = User.query.get(user_id)
    if not user:
        return redirect(url_for('user.user_login'))
    
    trial_used = bool(FreePredictionAccess.query.filter_by(user_id=user_id).first())
    balance = PredictionCreditBalance.query.filter_by(user_id=user_id).first()
    prediction_credits = balance.credits if balance else 0
    predictions_used = CreditPredictionAccess.query.filter_by(user_id=user_id).count() + int(trial_used)
    predictions_viewed_today = UserPredictionAccess.query.filter_by(
        user_id=user_id,
        access_date=datetime.utcnow().date()
    ).count()
    
    return render_template_string(USER_PROFILE_TEMPLATE,
        user=user,
        trial_used=trial_used,
        prediction_credits=prediction_credits,
        predictions_used=predictions_used,
        predictions_viewed_today=predictions_viewed_today,
    )


@user_bp.route('/uploads/<path:filename>')
def uploaded_file(filename):
    """Servir les fichiers uploadés"""
    from flask import current_app
    upload_folder = os.path.join(current_app.root_path, 'uploads/profiles')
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
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mon profil - ORACXPRED</title>
<style>
*{box-sizing:border-box}body{font-family:Inter,system-ui,-apple-system,Segoe UI,sans-serif;background:#f3f5fa;color:#20283a;margin:0;padding:clamp(14px,4vw,38px)}
main{max-width:920px;margin:auto}.topnav{display:flex;justify-content:space-between;align-items:center;gap:12px;margin:0 0 18px;color:#667188;font-size:13px}.topnav a{color:#5363c7;text-decoration:none;font-weight:700}
.profile-card,.panel{background:#fff;border:1px solid #e5e8f1;border-radius:18px;overflow:hidden;box-shadow:0 8px 28px #1f29410d}.cover{height:155px;background:linear-gradient(120deg,#667eea,#7165c7 52%,#8755a5);position:relative;overflow:hidden}.cover:after,.cover:before{content:'';position:absolute;border:1px solid #ffffff30;border-radius:50%}.cover:before{width:240px;height:240px;right:9%;top:-150px}.cover:after{width:150px;height:150px;right:4%;top:65px}
.identity{display:flex;align-items:flex-end;gap:18px;padding:0 28px 20px}.avatar-wrap{flex:none;margin-top:-52px;position:relative}.avatar,.avatar-placeholder{width:104px;height:104px;border-radius:50%;border:5px solid #fff;object-fit:cover;background:#eef0fa;box-shadow:0 4px 18px #19233c22}.avatar-placeholder{display:grid;place-items:center;font-size:40px;color:#667188}.identity-copy{min-width:0;flex:1;padding:12px 0 4px}.identity h1{margin:0 0 6px;font-size:clamp(22px,4vw,30px);line-height:1.15}.subline{color:#748096;font-size:14px;overflow-wrap:anywhere}.role{display:inline-block;margin-left:7px;padding:5px 9px;border-radius:30px;background:#f0edff;color:#6654b3;font-size:11px;font-weight:800;vertical-align:2px}.member{margin-top:6px;color:#929bad;font-size:12px}.actions{display:flex;gap:9px;flex-wrap:wrap;padding-bottom:5px}.btn{display:inline-flex;align-items:center;justify-content:center;min-height:40px;padding:0 15px;border:1px solid #e0e3ff;border-radius:10px;background:#eef0ff;color:#4d58ab;text-decoration:none;font-size:13px;font-weight:750}.btn.secondary{background:#fff;color:#667188;border-color:#e5e8f1}
.panel{margin-top:16px;padding:22px}.panel h2{margin:0 0 16px;font-size:17px}.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:11px}.stat{padding:15px;border:1px solid #edf0f5;border-radius:13px;background:#fafbfe;min-width:0}.stat strong{display:block;color:#5363c7;font-size:23px;line-height:1.2}.stat span{display:block;margin-top:7px;color:#768197;font-size:12px;line-height:1.35}.trial{display:inline-flex;padding:5px 9px;border-radius:20px;background:{{ '#fff1f0' if trial_used else '#eaf8ef' }};color:{{ '#b34b49' if trial_used else '#2d8651' }};font-size:12px;font-weight:750}
@media(max-width:680px){.cover{height:122px}.identity{padding:0 17px 16px;gap:12px;flex-wrap:wrap}.avatar-wrap{margin-top:-42px}.avatar,.avatar-placeholder{width:82px;height:82px}.identity-copy{flex:1 1 calc(100% - 100px);padding-top:9px}.actions{width:100%;padding:5px 0 0}.actions .btn{flex:1}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}.panel{padding:17px}.topnav{font-size:12px}}
</style></head><body><main>
<nav class="topnav"><a href="{{ url_for('home') }}">← ORACXPRED</a><span>Mon espace personnel</span></nav>
<section class="profile-card" aria-label="Profil utilisateur"><div class="cover"></div><div class="identity">
<div class="avatar-wrap">{% if user.profile_photo %}<img class="avatar" src="{{ user.profile_photo }}" alt="Photo de profil de {{ user.username }}">{% else %}<div class="avatar-placeholder" aria-hidden="true">👤</div>{% endif %}</div>
<div class="identity-copy"><h1>{{ user.username }}{% if user.is_admin %}<span class="role">♛ Administrateur</span>{% endif %}</h1><div class="subline">{{ user.email or 'Adresse e-mail non renseignée' }}</div><div class="member">Membre depuis {{ user.created_at.strftime('%d/%m/%Y') if user.created_at else 'récemment' }}</div></div>
<div class="actions"><a class="btn" href="/subscription">＋ Obtenir des prédictions</a><a class="btn secondary" href="{{ url_for('user.user_logout') }}">Se déconnecter</a></div>
</div></section>
<section class="panel"><h2>Mon activité prédictions</h2><div style="margin:0 0 13px"><span class="trial">Essai {{ 'déjà utilisé' if trial_used else 'disponible' }}</span></div><div class="stats">
<div class="stat"><strong>{{ prediction_credits }}</strong><span>Prédictions restantes</span></div>
<div class="stat"><strong>{{ predictions_used }}</strong><span>Prédictions utilisées</span></div>
<div class="stat"><strong>{{ predictions_viewed_today }}</strong><span>Consultées aujourd’hui</span></div>
<div class="stat"><strong>{{ 'Admin' if user.is_admin else 'Membre' }}</strong><span>Type de compte</span></div>
</div></section></main></body></html>"""
