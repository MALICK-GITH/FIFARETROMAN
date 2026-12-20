"""
🔐 ROUTES ADMINISTRATEUR ORACXPRED
==================================
Gestion complète de l'administration : utilisateurs, plans, prédictions, notifications
"""

from flask import Blueprint, request, render_template_string, session, redirect, url_for, jsonify, send_from_directory, g
from datetime import datetime, timedelta
import json
import os
from functools import wraps
from sqlalchemy import func
from sqlalchemy.orm import load_only

from models import (
    db, User, Prediction, SystemLog, Notification,
    UserPredictionAccess, FreePredictionAccess, PredictionCreditBalance,
    PredictionCreditTransaction, Notification, PersistentSession, BackupLog,
    PredictionSchedule, Alert, CollectedMatch, MatchCollectionLog,
    VeritasAuditLog, VeritasReviewQueue, VeritasSettlement, RegistrationAttempt,
)
from veritas import stats as veritas_stats
from veritas import store as veritas_store
from oracxpred_utils import (
    save_profile_photo, delete_profile_photo, create_persistent_session,
    get_user_from_session_token, create_backup, cleanup_expired_sessions,
    ensure_user_unique_id, check_and_expire_subscriptions, delete_persistent_session
)
from prediction_manager import log_action
from user_purge import UserPurgeError, purge_user

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


def _admin_user_rows():
    """Comptes admin sans le binaire des photos (plusieurs Mo par compte)."""
    return (db.session.query(
        User.id, User.username, User.email, User.is_admin, User.is_active,
        User.created_at, User.last_login_at, User.last_seen_at,
        User.device_key, User.profile_photo,
        User.profile_photo_data.isnot(None).label("has_profile_photo_data"),
    ).order_by(User.created_at.desc()).all())


# ========== FONCTIONS DE TEMPLATES (DOIT ÊTRE AVANT LES ROUTES) ==========

def get_admin_template(name):
    """Récupère un template admin depuis fifa1.py"""
    try:
        from fifa1 import ADMIN_DASHBOARD_TEMPLATE
        templates = {
            'dashboard': ADMIN_DASHBOARD_TEMPLATE,
            'users': ADMIN_USERS_TEMPLATE,
            'notifications': ADMIN_NOTIFICATIONS_TEMPLATE,
        }
        template = templates.get(name)
        if template and not template.startswith('<!--'):
            return template
    except (ImportError, AttributeError) as e:
        print(f"⚠️ Erreur lors du chargement du template {name}: {e}")
    
    # Retourner un template simple par défaut
    return get_simple_admin_template(name)


def get_simple_admin_template(name, **kwargs):
    """Retourne un template simple par défaut"""
    if name == 'users':
        return """<!DOCTYPE html>
<html><head><title>Utilisateurs - Admin</title></head>
<body>
    <h1>Gestion des Utilisateurs</h1>
    <table border="1">
        <tr><th>ID</th><th>Username</th><th>Email</th><th>Rôle</th><th>État du compte</th></tr>
        {% for user in users %}
        <tr>
            <td>{{ user.id }}</td>
            <td>{{ user.username }}</td>
            <td>{{ user.email or '-' }}</td>
            <td>{{ 'Administrateur' if user.is_admin else 'Utilisateur' }}</td>
            <td>{{ 'Actif' if user.is_active else 'Désactivé' }}</td>
        </tr>
        {% endfor %}
    </table>
</body></html>"""
    elif name == 'plans':
        return """<!DOCTYPE html>
<html><head><title>Plans - Admin</title></head>
<body>
    <h1>Gestion des Plans</h1>
    <p>Page en cours de développement...</p>
</body></html>"""
    elif name == 'predictions':
        return """<!DOCTYPE html>
<html><head><title>Prédictions - Admin</title></head>
<body>
    <h1>Gestion des Prédictions</h1>
    <p>Page en cours de développement...</p>
</body></html>"""
    elif name == 'notifications':
        return """<!DOCTYPE html>
<html><head><title>Notifications - Admin</title></head>
<body>
    <h1>Gestion des Notifications</h1>
    <p>Page en cours de développement...</p>
    <p><a href="/admin/push">Observabilité des envois push</a></p>
</body></html>"""
    elif name == 'backups':
        return """<!DOCTYPE html>
<html><head><title>Sauvegardes - Admin</title></head>
<body>
    <h1>Gestion des Sauvegardes</h1>
    <p>Page en cours de développement...</p>
</body></html>"""
    
    return f"<html><body><h1>Template {name} non disponible</h1></body></html>"


def require_admin(f):
    """Décorateur pour exiger les droits admin"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user_id = session.get('user_id')
        user = None
        if user_id:
            try:
                user = db.session.get(
                    User, user_id,
                    options=(load_only(User.id, User.username,
                                       User.is_admin, User.is_active),))
            except Exception as e:
                print(f"❌ Erreur lors de la vérification admin: {e}")
        if user and user.is_admin and user.is_active:
            g.admin_user = user
            return f(*args, **kwargs)
        return redirect(url_for('user.user_login'))
    return decorated_function


@admin_bp.route('/login', methods=['GET', 'POST'])
def admin_login():
    """Connexion admin - redirige vers la connexion unifiée"""
    return redirect(url_for('user.user_login'))


@admin_bp.route('/logout')
def admin_logout():
    """Déconnexion admin"""
    user = User.query.get(session.get('user_id'))
    if user:
        log_action('admin_logout', f"Déconnexion admin: {user.username}", user_id=user.id, severity='info')
    
    # Supprimer la session persistante si elle existe
    token = session.get('persistent_token') or request.cookies.get('persistent_session_token')
    if token:
        delete_persistent_session(token)
    
    session.clear()
    response = redirect(url_for('user.user_login'))
    response.delete_cookie('persistent_session_token', path='/')
    return response


@admin_bp.route('/dashboard')
@require_admin
def admin_dashboard():
    """Tableau de bord admin principal"""
    admin_user = getattr(g, 'admin_user', None)
    if admin_user is None:
        admin_user = db.session.get(
            User, session.get('user_id'),
            options=(load_only(User.id, User.username,
                               User.is_admin, User.is_active),))
    
    # Indicateurs de décision : comptes, crédits réellement disponibles et activité du jour.
    users = _admin_user_rows()
    credit_balances = {
        user_id: max(0, int(credits or 0))
        for user_id, credits in db.session.query(
            PredictionCreditBalance.user_id,
            PredictionCreditBalance.credits).all()
    }
    total_users = len(users)
    active_users = sum(1 for user in users if user.is_active)
    inactive_users = total_users - active_users
    total_credits = sum(credit_balances.values())
    today = datetime.utcnow().date()
    day_start = datetime.combine(today, datetime.min.time())
    day_end = day_start + timedelta(days=1)
    new_users_today = sum(1 for user in users
                          if user.created_at and day_start <= user.created_at < day_end)
    active_subscriptions = total_credits
    pending_approvals = 0  # L'approbation des nouveaux comptes a été supprimée.
    recently_expired = 0
    
    # Notifications non lues
    unread_notifications = Notification.query.filter_by(is_read=False).count()

    try:
        template = get_admin_template('dashboard')
        return render_template_string(template,
            admin_user=admin_user,
            users=users,
            credit_balances=credit_balances,
            total_users=total_users,
            active_users=active_users,
            inactive_users=inactive_users,
            total_credits=total_credits,
            new_users_today=new_users_today,
            active_subscriptions=active_subscriptions,
            pending_approvals=pending_approvals,
            recently_expired=recently_expired,
            unread_notifications=unread_notifications,
        )
    except Exception as e:
        print(f"❌ Erreur lors du rendu du dashboard: {e}")
        import traceback
        traceback.print_exc()
        return f"""
        <html>
        <head><title>Erreur Dashboard</title></head>
        <body>
            <h1>Erreur lors du chargement du dashboard</h1>
            <p>Erreur: {str(e)}</p>
            <p>Admin User: {admin_user.username if admin_user else 'None'}</p>
            <p>Total Users: {total_users}</p>
        </body>
        </html>
        """


# ========== GESTION DES UTILISATEURS ==========

ADMIN_USERS_TEMPLATE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Comptes · Admin</title>
<style>*{box-sizing:border-box}body{font:15px system-ui;background:#0b1220;color:#e5e7eb;margin:0;padding:24px}main{max-width:1200px;margin:auto;min-width:0}h1{line-height:1.15}a{color:#a3e635}.table-wrap{width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}table{width:100%;border-collapse:collapse;background:#111b2e;border-radius:12px;overflow:hidden}th,td{text-align:left;padding:12px;border-bottom:1px solid #263449;vertical-align:top}th{color:#a3e635}form{display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap;margin:3px}button,select,input{max-width:100%;padding:9px;border-radius:7px;border:1px solid #40516b;background:#1d2b40;color:#fff;cursor:pointer;min-height:40px}.danger{color:#fecaca}small{color:#aab6c8}.actions{min-width:260px}@media(max-width:760px){body{padding:14px 10px}h1{font-size:24px}.table-wrap{overflow:visible}table,tbody{display:block;width:100%;min-width:0}thead{display:none}tbody tr{display:grid;grid-template-columns:1fr 1fr;gap:0 12px;margin:0 0 12px;padding:12px;border:1px solid #263449;border-radius:14px;background:#111b2e}td{display:block;min-width:0;padding:9px 2px;border-bottom:1px solid #263449;overflow-wrap:anywhere}td:first-child,.actions{grid-column:1/-1}.actions{min-width:0;border:0;padding-top:12px}form{display:flex;width:100%;align-items:stretch}form input[type=number]{flex:1;min-width:100px}form button{flex:1;white-space:normal}td:nth-child(2),td:nth-child(3),td:nth-child(4),td:nth-child(5){font-size:13px} }</style></head><body><main>
<p><a href="/admin/dashboard">← Administration</a> · <a href="/admin/surveillance">Surveillance du jour ↗</a> · <a href="/admin/activity">Journal des actions admin ↗</a></p><h1>Gestion des comptes</h1><p>Deux comptes maximum par téléphone et un seul essai gratuit par téléphone. Forfaits : 10 PREDICTIONS à 750 FCFA · 20 PREDICTIONS à 1500 FCFA. Les offres personnalisées se discutent sur WhatsApp.</p>
{% if recent_blocks %}<section style="background:#111b2e;border:1px solid #7f1d1d;border-radius:12px;padding:14px 18px;margin:0 0 16px"><b>Inscriptions refusées</b><ul style="margin:8px 0 0;padding-left:20px;color:#fecaca">{% for block in recent_blocks %}<li>{{ block.created_at.strftime('%d/%m %H:%M') if block.created_at else '—' }} · {{ block.username or 'sans nom' }} · {{ 'téléphone' if block.reason == 'device' else 'réseau IP' }}</li>{% endfor %}</ul></section>{% endif %}
{% if request.args.get('deleted') == '1' %}<p style="background:#14432a;border:1px solid #2f7d4f;padding:10px 14px;border-radius:8px">✅ Compte supprimé définitivement.</p>{% elif request.args.get('error') == 'admin' %}<p style="background:#3f2a14;border:1px solid #a16207;padding:10px 14px;border-radius:8px">⚠️ Un compte administrateur ne peut pas être supprimé.</p>{% elif request.args.get('error') == 'purge' %}<p style="background:#421b1b;border:1px solid #b91c1c;padding:10px 14px;border-radius:8px">⚠️ Suppression impossible : des données liées bloquent encore ce compte.</p>{% elif request.args.get('error') == 'missing' %}<p style="background:#3f2a14;border:1px solid #a16207;padding:10px 14px;border-radius:8px">⚠️ Ce compte n'existe plus.</p>{% endif %}
<div class="table-wrap"><table><thead><tr><th>Compte</th><th>Rôle</th><th>État</th><th>Essai gratuit</th><th>Crédits disponibles</th><th>Actions admin</th></tr></thead><tbody>{% for user in users %}<tr><td><b>{{ user.username }}</b><br><small>{{ user.email or '—' }} · créé le {{ user.created_at.strftime('%d/%m/%Y') if user.created_at else '—' }}{% if device_counts.get(user.device_key, 0) > 1 %} · <span style="color:#fbbf24">{{ device_counts[user.device_key] }} comptes sur ce téléphone</span>{% endif %}</small></td>
<td>{{ 'Administrateur' if user.is_admin else 'Utilisateur' }}</td><td>{{ 'Actif' if user.is_active else 'Désactivé' }}</td>
<td>{% if user.id in used_trial_ids %}Utilisée{% else %}Disponible{% endif %}</td>
<td>{{ credit_balances.get(user.id, 0) }}</td><td class="actions">
{% if not user.is_admin %}<form method="post" action="/admin/user/{{ user.id }}/toggle_active"><input type="hidden" name="return_to" value="/admin/users"><button class="admin-action--toggle">{{ 'Réactiver' if not user.is_active else 'Désactiver' }}</button></form>
<form method="post" action="/admin/user/{{ user.id }}/add-prediction-credits"><input type="hidden" name="return_to" value="/admin/users"><button class="admin-action--credit" name="credits" value="10">+10 · 750 FCFA</button><button class="admin-action--credit" name="credits" value="20">+20 · 1500 FCFA</button></form>
<form method="post" action="/admin/user/{{ user.id }}/add-prediction-credits"><input type="hidden" name="return_to" value="/admin/users"><input type="number" name="custom_credits" min="1" max="1000" placeholder="Crédits personnalisés" required><button class="admin-action--custom">Ajouter après accord</button></form>
<form method="post" action="/admin/user/{{ user.id }}/remove-prediction-credits"><input type="hidden" name="return_to" value="/admin/users"><input type="number" name="credits" min="1" max="1000" placeholder="Crédits à retirer" required><button class="danger" onclick="return confirm('Retirer ces crédits ?')">Retirer</button></form>
<form method="post" action="/admin/user/{{ user.id }}/reset-free-prediction"><button class="admin-action--trial">Réinitialiser l’essai</button></form>
<form method="post" action="/admin/user/{{ user.id }}/toggle_admin"><button class="admin-action--role">Promouvoir admin</button></form>
<form method="post" action="/admin/user/{{ user.id }}/delete" onsubmit="return confirm('Supprimer définitivement {{ user.username }} et toutes ses données ?')"><input type="hidden" name="return_to" value="/admin/users"><button class="danger" style="background:#7f1d1d;border-color:#b91c1c">Supprimer</button></form>{% endif %}</td></tr>{% endfor %}
</tbody></table></div></main></body></html>"""


ADMIN_NOTIFICATIONS_TEMPLATE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Notifications · Admin</title>
<style>*{box-sizing:border-box}body{font:15px system-ui;background:#0b1220;color:#e5e7eb;margin:0;padding:24px}main{max-width:900px;margin:auto}h1{line-height:1.15}h2{font-size:18px;margin:0 0 12px}a{color:#a3e635}.hint{color:#aab6c8;font-size:14px;line-height:1.5}.card{background:#111b2e;border:1px solid #263449;border-radius:14px;padding:18px;margin:0 0 18px}label{display:block;margin:0 0 12px;color:#cbd5e1;font-size:14px}input,textarea,select{display:block;width:100%;margin-top:6px;padding:10px;border-radius:8px;border:1px solid #40516b;background:#1d2b40;color:#fff;font:inherit}textarea{resize:vertical}.row{display:grid;grid-template-columns:1fr 1fr;gap:12px}.check{display:flex;align-items:center;gap:9px}.check input{width:auto;margin:0}button{margin-top:4px;padding:11px 18px;border:0;border-radius:9px;background:#a3e635;color:#0b1220;font-weight:700;font-size:15px;cursor:pointer}button:disabled{opacity:.6;cursor:default}.result{min-height:20px;margin:12px 0 0;font-size:14px}.result.ok{color:#86efac}.result.bad{color:#fecaca}.table-wrap{overflow-x:auto}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:10px;border-bottom:1px solid #263449;vertical-align:top}th{color:#a3e635;font-size:13px}small{color:#aab6c8}@media(max-width:640px){body{padding:14px 10px}.row{grid-template-columns:1fr}}</style></head><body><main>
<p><a href="/admin/dashboard">← Administration</a> · <a href="/admin/users">Comptes</a> · <a href="/admin/push">Envois push ↗</a></p>
<h1>Envoyer une notification</h1>
<p class="hint">Une annonce globale n'apparaît que chez les comptes créés avant l'envoi. Un message ciblé n'arrive que sur le compte choisi. Les deux partent aussi en push sur les téléphones abonnés.</p>
<section class="card">
<form id="notify-form">
<label>Titre<input id="title" maxlength="200" required placeholder="Ex. Nouvelle version disponible"></label>
<label>Message<textarea id="message" rows="5" required placeholder="Texte du message"></textarea></label>
<div class="row">
<label>Type<select id="type"><option value="info">Annonce</option><option value="coupon">Coupon</option><option value="analysis">Analyse</option><option value="credits">Crédits</option><option value="match">Match</option></select></label>
<label>Priorité<select id="priority"><option value="normal">Normale</option><option value="high">Haute</option><option value="urgent">Urgente</option></select></label>
</div>
<label class="check"><input type="checkbox" id="global" checked> Envoyer à tous les comptes</label>
<label>Compte destinataire<select id="user" disabled>{% for user in users %}<option value="{{ user.id }}">{{ user.username }} · #{{ user.id }}</option>{% endfor %}</select></label>
<button type="submit" id="send">Envoyer</button>
<p id="result" class="result" role="status"></p>
</form>
</section>
<section class="card">
<h2>Derniers messages</h2>
<div class="table-wrap"><table><thead><tr><th>Date</th><th>Titre</th><th>Destinataire</th><th>Type</th></tr></thead><tbody>
{% for n in notifications %}<tr><td>{{ n.created_at.strftime('%d/%m/%Y %H:%M') if n.created_at else '—' }}</td><td>{{ n.title }}</td><td>{% if n.is_global and not n.user_id %}Tous les comptes{% else %}{{ user_names.get(n.user_id, 'Compte supprimé') }}{% endif %}</td><td>{{ n.notification_type }}</td></tr>{% else %}<tr><td colspan="4"><small>Aucun message pour le moment.</small></td></tr>{% endfor %}
</tbody></table></div>
</section>
</main>
<script>
const globalBox=document.getElementById('global'),userSelect=document.getElementById('user'),result=document.getElementById('result');
globalBox.addEventListener('change',function(){userSelect.disabled=globalBox.checked;});
document.getElementById('notify-form').addEventListener('submit',async function(event){
  event.preventDefault();
  const payload={title:document.getElementById('title').value.trim(),message:document.getElementById('message').value.trim(),type:document.getElementById('type').value,priority:document.getElementById('priority').value,is_global:globalBox.checked,display_duration:5000};
  if(!payload.title||!payload.message){result.textContent='Titre et message obligatoires.';result.className='result bad';return;}
  if(!globalBox.checked){payload.user_id=Number(userSelect.value);if(!payload.user_id){result.textContent='Choisissez un compte destinataire.';result.className='result bad';return;}}
  result.textContent='Envoi…';result.className='result';
  document.getElementById('send').disabled=true;
  try{
    const response=await fetch('/admin/notification/create',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data=await response.json().catch(function(){return {};});
    if(!response.ok||data.success!==true){throw new Error(data.error||'Envoi refusé.');}
    result.textContent=payload.is_global?'Annonce globale envoyée.':'Message envoyé au compte choisi.';
    result.className='result ok';
    setTimeout(function(){location.reload();},900);
  }catch(error){result.textContent=error.message;result.className='result bad';document.getElementById('send').disabled=false;}
});
</script></body></html>"""


@admin_bp.route('/users')
@require_admin
def admin_users():
    """Liste des utilisateurs"""
    users = _admin_user_rows()
    template = get_admin_template('users')
    used_trial_ids = {access.user_id for access in FreePredictionAccess.query.all()}
    credit_balances = {balance.user_id: balance.credits for balance in PredictionCreditBalance.query.all()}
    device_counts = {
        key: count for key, count in
        db.session.query(User.device_key, func.count(User.id))
        .filter(User.device_key.isnot(None))
        .group_by(User.device_key).all()
    }
    recent_blocks = (RegistrationAttempt.query
                     .order_by(RegistrationAttempt.created_at.desc()).limit(8).all())
    return render_template_string(template, users=users, used_trial_ids=used_trial_ids,
                                  credit_balances=credit_balances,
                                  device_counts=device_counts,
                                  recent_blocks=recent_blocks)


def _admin_return_path(value):
    """N'accepter qu'un retour interne aux pages d'administration."""
    value = str(value or "")
    if value.startswith('/admin/') and not value.startswith('/admin//') and '\\' not in value:
        return value
    return '/admin/users'


@admin_bp.route('/user/<int:user_id>/delete', methods=['POST'])
@require_admin
def admin_delete_user(user_id):
    """Suppression définitive d'un compte et de toutes ses données liées."""
    admin_id = session.get('user_id')
    return_to = _admin_return_path(request.form.get('return_to'))
    user = db.session.get(User, user_id)
    if not user:
        return redirect(f"{return_to}?error=missing")
    if user.is_admin or user.id == admin_id:
        return redirect(f"{return_to}?error=admin")
    username = user.username
    try:
        purge_user(user, fallback_admin_id=admin_id)
    except UserPurgeError as exc:
        print(f"❌ Suppression de {username} impossible : {exc}")
        return redirect(f"{return_to}?error=purge")
    log_action('admin_action', f"Compte supprimé définitivement: {username}",
               admin_id=admin_id, severity='warning')
    return redirect(f"{return_to}?deleted=1")


@admin_bp.route('/user/<int:user_id>/add-prediction-credits', methods=['POST'])
@require_admin
def admin_add_prediction_credits(user_id):
    user = User.query.get_or_404(user_id)
    custom_offer = bool(request.form.get('custom_credits'))
    try:
        amount = int(request.form.get('custom_credits') if custom_offer else request.form.get('credits', '0'))
    except (TypeError, ValueError):
        amount = 0
    valid_amount = amount in (10, 20) if not custom_offer else 1 <= amount <= 1000
    if user.is_admin or not valid_amount:
        return jsonify({'success': False, 'error': 'Choisissez un compte utilisateur et un forfait valide.'}), 400
    balance = PredictionCreditBalance.query.filter_by(user_id=user.id).first()
    if not balance:
        balance = PredictionCreditBalance(user_id=user.id, credits=0)
        db.session.add(balance)
    balance_before = balance.credits
    balance.credits += amount
    balance_after = balance.credits
    db.session.add(PredictionCreditTransaction(
        user_id=user.id, amount=amount,
        reason='admin_custom_grant' if custom_offer else 'admin_grant',
        admin_id=session.get('user_id')))
    admin_id = session.get('user_id')
    credit_title = 'Crédits de prédiction ajoutés'
    credit_message = f'{amount} prédiction(s) ajoutée(s) à votre compte. Nouveau solde : {balance_after}.'
    notification = Notification(
        user_id=user.id, is_global=False,
        title=credit_title, message=credit_message,
        notification_type='credits', priority='normal', display_duration=7000,
        is_read=False, created_by=admin_id,
    )
    db.session.add(notification)
    db.session.commit()
    from push_notifications import send_push_to_user
    send_push_to_user(user.id, credit_title, credit_message,
                      route='subscription', channel='credits',
                      dedupe_key=f'credits-{int(datetime.utcnow().timestamp() * 1000)}',
                      notification_id=notification.id)
    log_action('admin_action', f"{amount} prédictions {('personnalisées ' if custom_offer else '')}ajoutées au compte {user.username}",
               user_id=user.id, admin_id=session.get('user_id'), severity='info',
               extra_data={'target_user_id': user.id, 'target_username': user.username,
                           'credit_delta': amount, 'balance_before': balance_before,
                           'balance_after': balance_after,
                           'reason': 'custom_offer' if custom_offer else 'package_grant'})
    return_to = request.form.get('return_to')
    destination = return_to if return_to in ('/admin/dashboard', '/admin/users') else '/admin/dashboard'
    return redirect(destination)


@admin_bp.route('/user/<int:user_id>/remove-prediction-credits', methods=['POST'])
@require_admin
def admin_remove_prediction_credits(user_id):
    """Retire des crédits sans jamais permettre un solde négatif."""
    user = User.query.get_or_404(user_id)
    try:
        amount = int(request.form.get('credits', '0'))
    except (TypeError, ValueError):
        amount = 0

    if user.is_admin or not 1 <= amount <= 1000:
        return jsonify({'success': False, 'error': 'Choisissez un compte utilisateur et un nombre de crédits valide.'}), 400

    balance = PredictionCreditBalance.query.filter_by(user_id=user.id).first()
    balance_before = max(0, int(balance.credits or 0)) if balance else 0
    if not balance or balance_before < amount:
        return jsonify({'success': False, 'error': f'Solde insuffisant : {user.username} possède {balance_before} crédit(s).'}), 409

    # Le filtre du solde est évalué dans la base : deux retraits concurrents
    # ne peuvent donc jamais faire passer le compte en négatif.
    changed = (PredictionCreditBalance.query.filter_by(user_id=user.id)
               .filter(PredictionCreditBalance.credits >= amount)
               .update({PredictionCreditBalance.credits:
                        PredictionCreditBalance.credits - amount}, synchronize_session=False))
    if changed != 1:
        db.session.rollback()
        return jsonify({'success': False, 'error': 'Le solde a changé. Actualisez la page avant de réessayer.'}), 409
    db.session.flush()
    balance_after = PredictionCreditBalance.query.with_entities(
        PredictionCreditBalance.credits).filter_by(user_id=user.id).scalar()
    balance_before = int(balance_after) + amount
    admin_id = session.get('user_id')
    db.session.add(PredictionCreditTransaction(user_id=user.id, amount=-amount,
                                                reason='admin_revoke', admin_id=admin_id))
    credit_title = 'Crédits de prédiction retirés'
    credit_message = f'{amount} prédiction(s) retirée(s) de votre compte. Nouveau solde : {balance_after}.'
    notification = Notification(
        user_id=user.id, is_global=False, title=credit_title, message=credit_message,
        notification_type='credits', priority='normal', display_duration=7000,
        is_read=False, created_by=admin_id,
    )
    db.session.add(notification)
    db.session.commit()
    from push_notifications import send_push_to_user
    send_push_to_user(user.id, credit_title, credit_message,
                      route='subscription', channel='credits',
                      dedupe_key=f'credits-{int(datetime.utcnow().timestamp() * 1000)}',
                      notification_id=notification.id)
    log_action('admin_action', f"{amount} prédictions retirées du compte {user.username}",
               user_id=user.id, admin_id=admin_id, severity='warning',
               extra_data={'target_user_id': user.id, 'target_username': user.username,
                           'credit_delta': -amount, 'balance_before': balance_before,
                           'balance_after': balance_after, 'reason': 'admin_revoke'})
    return_to = request.form.get('return_to')
    destination = return_to if return_to in ('/admin/dashboard', '/admin/users') else '/admin/dashboard'
    return redirect(destination)


@admin_bp.route('/activity')
@require_admin
def admin_activity():
    """Journal consolidé des actions admin et mouvements de crédits."""
    # html.escape (str) et non flask.escape (Markup) : concaténer du Markup
    # avec nos balises ré-échappe tout le fragment, y compris le <tr>.
    from html import escape

    user_filter = request.args.get('user', '').strip()
    try:
        user_id = int(user_filter) if user_filter else None
    except ValueError:
        user_id = None
        user_filter = ''

    logs_query = SystemLog.query.filter(
        (SystemLog.action_type == 'admin_action') | (SystemLog.admin_id.isnot(None)))
    credits_query = PredictionCreditTransaction.query.filter(
        PredictionCreditTransaction.admin_id.isnot(None))
    if user_id is not None:
        logs_query = logs_query.filter(SystemLog.user_id == user_id)
        credits_query = credits_query.filter(PredictionCreditTransaction.user_id == user_id)
    logs = logs_query.order_by(SystemLog.created_at.desc()).limit(200).all()
    transactions = credits_query.order_by(PredictionCreditTransaction.created_at.desc()).limit(200).all()
    events = []
    for item in logs:
        actor = User.query.get(item.admin_id) if item.admin_id else None
        target = User.query.get(item.user_id) if item.user_id else None
        events.append({'at': item.created_at, 'kind': 'Action admin', 'actor': actor.username if actor else 'Admin supprimé',
                       'target': f"{target.username} · #{target.id}" if target else '—',
                       'message': item.message, 'severity': item.severity or 'info',
                       'details': item.extra_data or ''})
    for item in transactions:
        actor, target = User.query.get(item.admin_id), User.query.get(item.user_id)
        events.append({'at': item.created_at, 'kind': 'Mouvement de crédits',
                       'actor': actor.username if actor else 'Admin supprimé',
                       'target': f"{target.username} · #{target.id}" if target else f"Compte #{item.user_id}",
                       'message': f"{item.amount:+d} prédiction(s) · {item.reason}",
                       'severity': 'info', 'details': f"Match lié : {item.match_id or '—'}"})
    events.sort(key=lambda event: event['at'] or datetime.min, reverse=True)
    rows = ''.join(
        '<tr><td>' + (escape(event['at'].strftime('%d/%m/%Y %H:%M:%S')) if event['at'] else '—') + '</td>'
        '<td>' + escape(event['kind']) + '</td><td>' + escape(event['actor']) + '</td>'
        '<td>' + escape(event['target']) + '</td><td><b>' + escape(event['message']) + '</b>'
        + ('<small>' + escape(event['details']) + '</small>' if event['details'] else '')
        + '</td></tr>' for event in events[:250])
    if not rows:
        rows = '<tr><td colspan="5">Aucune action enregistrée pour ce filtre.</td></tr>'
    return render_template_string('''<!doctype html><html lang="fr"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>Journal admin</title>
    <style>*{box-sizing:border-box}body{margin:0;padding:20px;background:#f4f6fa;color:#20283a;font:14px system-ui}main{max-width:1200px;margin:auto}a{color:#5965c7}form{display:flex;gap:8px;margin:16px 0}input,button{min-height:42px;padding:9px 12px;border:1px solid #dfe4ed;border-radius:9px;background:#fff}button{background:#5965c7;color:white;font-weight:700}.wrap{overflow:auto;background:white;border:1px solid #e8ebf2;border-radius:14px}table{width:100%;border-collapse:collapse;min-width:760px}th,td{text-align:left;padding:12px;border-bottom:1px solid #edf0f5;vertical-align:top}th{background:#f5f6fa;color:#657086}small{display:block;color:#778197;margin-top:5px}@media(max-width:650px){body{padding:12px}h1{font-size:22px}form{flex-wrap:wrap}form input{flex:1;min-width:150px}}</style></head><body><main>
    <p><a href="/admin/users">← Gestion des comptes</a></p><h1>Journal des actions administrateur</h1>
    <p>Actions récentes, compte concerné et mouvements de crédits conservés en base.</p>
    <form method="get"><input name="user" inputmode="numeric" placeholder="Filtrer par ID utilisateur" value="{{ user_filter }}"><button>Filtrer</button><a href="/admin/activity">Effacer</a></form>
    <div class="wrap"><table><thead><tr><th>Date</th><th>Type</th><th>Administrateur</th><th>Compte concerné</th><th>Détail</th></tr></thead><tbody>{{ rows|safe }}</tbody></table></div>
    </main></body></html>''', rows=rows, user_filter=user_filter)


@admin_bp.route('/surveillance')
@require_admin
def admin_surveillance():
    """Surveillance quotidienne : connexions, temps, prédictions et validation."""
    from html import escape
    from surveillance import build_daily_report, parse_day

    day = parse_day(request.args.get('day'))
    view = (request.args.get('view') or 'all').strip().lower()
    user_filter = request.args.get('user', '').strip()
    try:
        user_id = int(user_filter) if user_filter else None
    except ValueError:
        user_id = None
        user_filter = ''
    report = build_daily_report(day, user_id=user_id)
    rows = report['users']
    if view == 'connected':
        rows = [row for row in rows if row['connections']]
    elif view == 'predicted':
        rows = [row for row in rows if row['predictions_count']]
    elif view == 'tested':
        rows = [row for row in rows if row['prediction_tests']]
    elif view == 'idle':
        rows = [row for row in rows if not row['connections'] and not row['predictions_count']
                and not row['prediction_tests'] and not row['total_seconds']]

    def duration(seconds):
        seconds = int(seconds or 0)
        if seconds < 60:
            return f"{seconds} s" if seconds else '—'
        minutes, sec = divmod(seconds, 60)
        if minutes < 60:
            return f"{minutes} min {sec:02d} s"
        hours, minutes = divmod(minutes, 60)
        return f"{hours} h {minutes:02d}"

    def stamp(value):
        if not value:
            return '—'
        return ("<time data-utc=\"" + escape(value) + "Z\">" + escape(value[:16].replace('T', ' '))
                + "</time>")

    def badge(status, label):
        tone = {'won': '#1b7f4d', 'lost': '#b3372f', 'void': '#6b6f7c',
                'pending': '#8a6d00', 'finished': '#3f5ea8', 'unknown': '#6b6f7c'}
        return ('<span class="badge" style="background:' + tone.get(status, '#6b6f7c')
                + '">' + escape(label) + '</span>')

    body = []
    for row in rows:
        name = escape(row['username'] or '')
        flags = ''
        if row['is_admin']:
            flags += ' <span class="tag">admin</span>'
        if not row['is_active']:
            flags += ' <span class="tag warn">inactif</span>'
        connection_cell = (f"<b>{row['connections']}</b>")
        if row['connections']:
            connection_cell += ('<small>de ' + stamp(row['first_connection'])
                                + ' à ' + stamp(row['last_connection']) + '</small>')
        if row['failed_connections']:
            connection_cell += f"<small class=\"warn\">{row['failed_connections']} échec(s)</small>"
        matches = ''
        for match in row['matches']:
            title = escape(f"{match['home']} – {match['away']}".strip(' –'))
            detail = [match['validation']['label']]
            if match['validation']['score']:
                detail.append(match['validation']['score'])
            if match['selection']:
                detail.append(escape(f"{match['market']} · {match['selection']}"))
            matches += ('<div class="match"><span>' + title + '</span>'
                        + badge(match['validation']['status'], ' · '.join(detail))
                        + '<small>' + escape(', '.join(match['sources_labels']))
                        + ' · ' + stamp(match['at']) + '</small></div>')
        coupons = ''
        for coupon in row['coupons']:
            coupons += ('<div class="match"><span>' + escape(coupon['code']) + '</span>'
                        + badge(coupon['status'] if coupon['status'] in ('won', 'lost', 'void')
                                else 'pending', coupon['status'])
                        + '<small>' + str(coupon['match_count']) + ' sélection(s)</small></div>')
        body.append(
            '<tr><td><b>' + name + '</b>' + flags
            + ('<small>' + escape(row['email']) + '</small>' if row['email'] else '')
            + '</td><td>' + connection_cell + '</td>'
            + '<td>' + duration(row['app_seconds'])
            + ('<small>' + str(row['app_visits']) + ' ouverture(s)</small>' if row['app_visits'] else '')
            + '</td>'
            + '<td>' + duration(row['web_seconds'])
            + ('<small>' + str(row['web_visits']) + ' ouverture(s)</small>' if row['web_visits'] else '')
            + '</td>'
            + '<td>' + (('<b>' + str(row['predictions_count']) + '</b>')
                        + ('<small>essai utilisé</small>' if row['trial_used'] else ''))
            + '</td><td>' + (str(row['prediction_tests']) if row['prediction_tests'] else '—') + '</td>'
            + '<td>' + (matches or '—') + (coupons if coupons else '') + '</td></tr>')

    if not body:
        body.append('<tr><td colspan="7">Aucun compte ne correspond à ce filtre.</td></tr>')
    totals = report['totals']
    tabs = [('all', 'Tous'), ('connected', 'Connectés'), ('predicted', 'Prédictions'),
            ('tested', 'Tests moteur'), ('idle', 'Rien fait')]
    tab_html = ''.join(
        '<a class="tab' + (' on' if view == key else '') + '" href="?day=' + day.isoformat()
        + '&view=' + key + (('&user=' + user_filter) if user_filter else '') + '">'
        + label + '</a>' for key, label in tabs)
    return render_template_string('''<!doctype html><html lang="fr"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>Surveillance · {{ day }}</title>
    <style>*{box-sizing:border-box}body{margin:0;padding:20px;background:#f4f6fa;color:#20283a;font:14px system-ui}
    main{max-width:1320px;margin:auto}a{color:#5965c7}h1{font-size:26px;margin:10px 0 4px}
    .muted{color:#6f7a8c}.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}
    .tab{padding:8px 14px;border-radius:999px;background:#fff;border:1px solid #dfe4ed;text-decoration:none;color:#4d5770;font-weight:600}
    .tab.on{background:#5965c7;color:#fff;border-color:#5965c7}
    .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:14px 0}
    .card{background:#fff;border:1px solid #e6eaf2;border-radius:14px;padding:14px}
    .card b{display:block;font-size:22px}.card span{color:#6f7a8c;font-size:12px}
    form{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:12px 0}
    input,button{min-height:40px;padding:8px 12px;border:1px solid #dfe4ed;border-radius:9px;background:#fff}
    button{background:#5965c7;color:#fff;font-weight:700;border-color:#5965c7}
    .wrap{overflow:auto;background:#fff;border:1px solid #e8ebf2;border-radius:14px}
    table{width:100%;border-collapse:collapse;min-width:980px}
    th,td{text-align:left;padding:11px 12px;border-bottom:1px solid #eef1f6;vertical-align:top}
    th{background:#f6f7fb;color:#657086;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
    small{display:block;color:#778197;margin-top:3px;font-size:11.5px}
    .warn{color:#b3372f}.tag{font-size:10px;padding:1px 7px;border-radius:999px;background:#eef0ff;color:#4a55c0;font-weight:700}
    .tag.warn{background:#fdecea;color:#b3372f}
    .badge{display:inline-block;padding:2px 8px;border-radius:999px;color:#fff;font-size:11px;font-weight:700}
    .match{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;padding:3px 0}
    .match small{flex-basis:100%}
    .note{margin:10px 0 0;font-size:12px;color:#6f7a8c}
    @media(max-width:700px){body{padding:12px}h1{font-size:21px}}
    </style></head><body><main>
    <p><a href="/admin/users">← Gestion des comptes</a> · <a href="/admin/activity">Journal admin ↗</a></p>
    <h1>Surveillance des comptes</h1>
    <p class="muted">Journée du <b>{{ day }}</b> (00:00 → 00:00 UTC). Heures affichées dans le fuseau de votre appareil.</p>
    <div class="cards">
      <div class="card"><b>{{ totals.connections }}</b><span>connexions</span></div>
      <div class="card"><b>{{ totals.connected }}</b><span>comptes connectés</span></div>
      <div class="card"><b>{{ totals.visits }}</b><span>ouvertures app/site</span></div>
      <div class="card"><b>{{ totals.predictions }}</b><span>prédictions utilisées</span></div>
      <div class="card"><b>{{ totals.prediction_tests }}</b><span>tests moteur</span></div>
      <div class="card"><b>{{ app_time }}</b><span>temps application</span></div>
      <div class="card"><b>{{ web_time }}</b><span>temps site</span></div>
      <div class="card"><b>{{ totals.idle }}</b><span>comptes sans activité</span></div>
    </div>
    <div class="tabs">{{ tabs|safe }}</div>
    <form method="get"><input type="date" name="day" value="{{ day }}">
      <input name="user" inputmode="numeric" placeholder="ID utilisateur" value="{{ user_filter }}">
      <input type="hidden" name="view" value="{{ view }}"><button>Afficher</button>
      <a href="/admin/surveillance">Aujourd'hui</a></form>
    <div class="wrap"><table><thead><tr><th>Compte</th><th>Connexions</th><th>Temps app</th>
      <th>Temps site</th><th>Prédictions</th><th>Tests</th><th>Matchs prédits et validation</th></tr></thead>
      <tbody>{{ body|safe }}</tbody></table></div>
    <p class="note">Le temps correspond aux signes de vie reçus (un toutes les 60 s, coupure au-delà de 2 min).
    Il ne mesure que l'application 1.5.23 et les pages web connectées ; les anciennes versions ne l'envoient pas encore.</p>
    </main><script>(function(){document.querySelectorAll('time[data-utc]').forEach(function(el){
      var d=new Date(el.getAttribute('data-utc'));if(isNaN(d))return;
      el.textContent=d.toLocaleString('fr-FR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
    });})();</script></body></html>''',
        day=day.isoformat(), tabs=tab_html, view=view, user_filter=user_filter,
        totals=totals, body=''.join(body),
        app_time=duration(totals['app_seconds']), web_time=duration(totals['web_seconds']))


@admin_bp.route('/user/<int:user_id>/toggle_active', methods=['POST'])
@require_admin
def admin_toggle_user_active(user_id):
    """Activer/désactiver un utilisateur"""
    admin_id = session.get('user_id')
    user = User.query.get_or_404(user_id)
    
    if user.is_admin:
        return jsonify({'error': 'Un compte administrateur ne peut pas être désactivé depuis cette action.'}), 403
    
    user.is_active = not user.is_active
    db.session.commit()
    
    action = 'activé' if user.is_active else 'désactivé'
    log_action('admin_action', f"Utilisateur {user.username} {action}", 
               user_id=user_id, admin_id=admin_id, severity='info')
    
    if request.accept_mimetypes.accept_html or not request.is_json:
        return redirect(url_for('admin.admin_users'))
    return jsonify({'success': True, 'is_active': user.is_active})


@admin_bp.route('/user/<int:user_id>/reset-free-prediction', methods=['POST'])
@require_admin
def admin_reset_free_prediction(user_id):
    user = User.query.get_or_404(user_id)
    if user.is_admin:
        return redirect(url_for('admin.admin_users'))
    FreePredictionAccess.query.filter_by(user_id=user.id).delete()
    db.session.commit()
    log_action('admin_action', f"Essai gratuit réinitialisé pour {user.username}",
               user_id=user.id, admin_id=session.get('user_id'), severity='info')
    return redirect(url_for('admin.admin_users'))


@admin_bp.route('/user/<int:user_id>/approve', methods=['POST'])
@require_admin
def admin_approve_user(user_id):
    """Approuver un utilisateur"""
    admin_id = session.get('user_id')
    user = User.query.get_or_404(user_id)
    
    user.is_approved = True
    ensure_user_unique_id(user)  # Assurer l'ID unique
    db.session.commit()
    
    log_action('admin_action', f"Utilisateur {user.username} approuvé", 
               user_id=user_id, admin_id=admin_id, severity='info')
    
    return jsonify({'success': True})


@admin_bp.route('/user/<int:user_id>/set_subscription', methods=['POST'])
@require_admin
def admin_set_subscription(user_id):
    """Refuse l'ancien mécanisme d'activation d'abonnement."""
    return jsonify({'success': False, 'error': 'Les accès se gèrent par crédits de prédiction.'}), 410


# ========== GESTION DES PLANS TARIFAIRES ==========

@admin_bp.route('/plans')
@require_admin
def admin_plans():
    """Redirige l'ancienne page d'abonnements vers la gestion des crédits."""
    return redirect(url_for('admin.admin_users'))


@admin_bp.route('/plan/create', methods=['POST'])
@require_admin
def admin_create_plan():
    return jsonify({'success': False, 'error': 'La gestion des accès se fait par crédits de prédiction.'}), 410


@admin_bp.route('/plan/<int:plan_id>/update', methods=['POST'])
@require_admin
def admin_update_plan(plan_id):
    return jsonify({'success': False, 'error': 'La gestion des accès se fait par crédits de prédiction.'}), 410


@admin_bp.route('/plan/<int:plan_id>/delete', methods=['POST'])
@require_admin
def admin_delete_plan(plan_id):
    return jsonify({'success': False, 'error': 'La gestion des accès se fait par crédits de prédiction.'}), 410


# ========== GESTION DES PRÉDICTIONS ==========

@admin_bp.route('/predictions')
@require_admin
def admin_predictions():
    """Gestion des prédictions"""
    predictions = Prediction.query.order_by(Prediction.created_at.desc()).limit(100).all()
    schedule = PredictionSchedule.query.filter_by(is_active=True).first()
    
    template = get_admin_template('predictions')
    return render_template_string(template,
        predictions=predictions,
        schedule=schedule
    )


@admin_bp.route('/predictions/schedule', methods=['POST'])
@require_admin
def admin_set_prediction_schedule():
    """Configurer le planning des prédictions"""
    admin_id = session.get('user_id')
    
    predictions_per_day = int(request.json.get('predictions_per_day', 3))
    publication_times = request.json.get('publication_times', [])
    publication_delays = request.json.get('publication_delays', [])
    
    # Désactiver l'ancien planning
    old_schedules = PredictionSchedule.query.filter_by(is_active=True).all()
    for sched in old_schedules:
        sched.is_active = False
    
    # Créer le nouveau planning
    schedule = PredictionSchedule(
        predictions_per_day=predictions_per_day,
        publication_times=json.dumps(publication_times),
        publication_delays=json.dumps(publication_delays),
        is_active=True,
        created_by=admin_id
    )
    db.session.add(schedule)
    db.session.commit()
    
    log_action('admin_action', f"Planning prédictions configuré: {predictions_per_day}/jour", 
               admin_id=admin_id, severity='info')
    
    return jsonify({'success': True})


@admin_bp.route('/prediction/<int:prediction_id>/invalidate', methods=['POST'])
@require_admin
def admin_invalidate_prediction(prediction_id):
    """Invalider une prédiction"""
    admin_id = session.get('user_id')
    prediction = Prediction.query.get_or_404(prediction_id)
    
    prediction.is_valid = False
    prediction.invalidated_by = admin_id
    prediction.invalidated_at = datetime.utcnow()
    db.session.commit()
    
    log_action('admin_action', f"Prédiction {prediction_id} invalidée", 
               admin_id=admin_id, severity='warning')
    
    return jsonify({'success': True})


# ========== GESTION DES NOTIFICATIONS ==========

ADMIN_PUSH_TEMPLATE = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Observabilité push - Admin</title>
<style>
body{font-family:system-ui,Segoe UI,Arial,sans-serif;background:#f4f5fa;color:#273149;margin:0;padding:24px}
h1{margin:0 0 4px;font-size:24px}h2{font-size:16px;margin:26px 0 10px}
.cards{display:flex;flex-wrap:wrap;gap:12px;margin-top:18px}
.card{background:#fff;border:1px solid #e5e8f1;border-radius:12px;padding:14px 18px;min-width:150px}
.card b{display:block;font-size:22px;color:#5b64d8}.muted{color:#5c667a;font-size:12px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e5e8f1;border-radius:12px;overflow:hidden;font-size:13px}
th,td{padding:8px 10px;text-align:left;border-bottom:1px solid #eef0f7;vertical-align:top}
th{background:#f9fafc;color:#5c667a;font-weight:600}
.ok{color:#15805c;font-weight:600}.bad{color:#b83e49;font-weight:600}
</style></head><body>
<h1>Observabilité des notifications push</h1>
<p class="muted">Service FCM :
{% if configured %}<span class="ok">configuré</span>{% else %}<span class="bad">non configuré</span>{% if reason %} — {{ reason }}{% endif %}{% endif %}
</p>
<div class="cards">
  <div class="card"><b>{{ devices }}</b><span class="muted">appareils enregistrés</span></div>
  <div class="card"><b>{{ active_devices }}</b><span class="muted">actifs (30 jours)</span></div>
  <div class="card"><b>{{ device_users }}</b><span class="muted">utilisateurs avec appareil</span></div>
  <div class="card"><b>{{ preference_users }}</b><span class="muted">préférences personnalisées</span></div>
</div>
<h2>Alertes désactivées par catégorie</h2>
<p class="muted">Coupons : {{ disabled.coupon_results }} · Crédits : {{ disabled.credits }} · Analyses : {{ disabled.analyses }} · Coups d’envoi : {{ disabled.kickoffs }} · Résultats de matchs : {{ disabled.match_results }} · Annonces : {{ disabled.announcements }}</p>
<h2>Dernier envoi</h2>
{% if last_send %}
<table><tr><th>Date</th><th>Type</th><th>Titre</th><th>Canal</th><th>Envoyés</th><th>Échecs</th></tr>
<tr><td>{{ last_send.created_at }}</td><td>{{ last_send.kind }}</td><td>{{ last_send.title }}</td><td>{{ last_send.channel }}</td><td class="ok">{{ last_send.sent }}/{{ last_send.attempted }}</td><td class="{% if last_send.failed %}bad{% endif %}">{{ last_send.failed }}</td></tr></table>
{% else %}<p class="muted">Aucun envoi journalisé.</p>{% endif %}
<h2>Dernières erreurs FCM</h2>
{% if failures %}
<table><tr><th>Date</th><th>Titre</th><th>Échecs</th><th>Erreurs</th><th>Jetons supprimés</th></tr>
{% for row in failures %}<tr><td>{{ row.created_at }}</td><td>{{ row.title }}</td><td class="bad">{{ row.failed }}/{{ row.attempted }}</td><td>{{ row.errors or '—' }}{% if row.reason %}<br><small>{{ row.reason }}</small>{% endif %}</td><td>{{ row.removed_tokens }}</td></tr>{% endfor %}
</table>
{% else %}<p class="muted">Aucune erreur enregistrée.</p>{% endif %}
<h2>20 derniers envois</h2>
{% if recent %}
<table><tr><th>Date</th><th>Type</th><th>Compte</th><th>Titre</th><th>Canal</th><th>Envoyés</th><th>Échecs</th><th>Jetons supprimés</th></tr>
{% for row in recent %}<tr><td>{{ row.created_at }}</td><td>{{ row.kind }}</td><td>{{ row.user_id or '—' }}</td><td>{{ row.title }}</td><td>{{ row.channel }}</td><td>{{ row.sent }}/{{ row.attempted }}</td><td class="{% if row.failed %}bad{% endif %}">{{ row.failed }}</td><td>{{ row.removed_tokens }}</td></tr>{% endfor %}
</table>
{% else %}<p class="muted">Aucun envoi enregistré.</p>{% endif %}
<p class="muted" style="margin-top:22px"><a href="/admin/notifications">Retour aux notifications</a></p>
</body></html>"""


@admin_bp.route('/notifications')
@require_admin
def admin_notifications():
    """Gestion des notifications"""
    notifications = Notification.query.order_by(Notification.created_at.desc()).limit(100).all()
    users = db.session.query(User.id, User.username).order_by(User.username.asc()).all()
    template = get_admin_template('notifications')
    return render_template_string(template, notifications=notifications, users=users,
                                  user_names={user.id: user.username for user in users})


@admin_bp.route('/push')
@require_admin
def admin_push_stats():
    """Observabilité des envois FCM, des appareils et des erreurs récentes."""
    from push_notifications import stats as push_stats

    return render_template_string(ADMIN_PUSH_TEMPLATE, **push_stats(limit=20))


@admin_bp.route('/push/stats')
@require_admin
def admin_push_stats_json():
    from push_notifications import stats as push_stats

    return jsonify({'success': True, 'stats': push_stats(limit=20)})


@admin_bp.route('/notification/create', methods=['POST'])
@require_admin
def admin_create_notification():
    """Créer une notification"""
    admin_id = session.get('user_id')
    
    title = request.json.get('title', '').strip()
    message = request.json.get('message', '').strip()
    priority = request.json.get('priority', 'normal')
    notification_type = request.json.get('type', 'info')
    display_duration = int(request.json.get('display_duration', 5000))
    is_global = request.json.get('is_global', True)
    user_id = request.json.get('user_id') if not is_global else None
    
    if not title or not message:
        return jsonify({'error': 'Titre et message requis'}), 400
    
    # Une annonce globale est une seule ligne visible par les comptes déjà
    # inscrits ; la copier par utilisateur créait des doublons pour tous.
    if is_global:
        notification = Notification(
            user_id=None,
            is_global=True,
            title=title,
            message=message,
            priority=priority,
            notification_type=notification_type,
            display_duration=display_duration,
            created_by=admin_id
        )
        db.session.add(notification)
    else:
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return jsonify({'error': 'user_id requis pour notification ciblée'}), 400
        target = User.query.get(user_id)
        if target is None:
            return jsonify({'error': 'Compte destinataire introuvable.'}), 404
        notification = Notification(
            user_id=target.id,
            is_global=False,
            title=title,
            message=message,
            priority=priority,
            notification_type=notification_type,
            display_duration=display_duration,
            created_by=admin_id
        )
        db.session.add(notification)
    
    db.session.commit()

    from push_notifications import send_push_to_all_async, send_push_to_user
    route, channel = 'notifications', 'general'
    if notification_type == 'credits':
        route, channel = 'subscription', 'credits'
    elif notification_type == 'coupon':
        route, channel = 'history', 'coupon'
    elif notification_type == 'analysis':
        route, channel = 'tracking', 'analysis'
    if is_global:
        # L'annonce globale ne doit pas bloquer la réponse admin : elle part
        # dans un thread avec son propre contexte applicatif.
        dedupe_key = f'admin-global-{int(datetime.utcnow().timestamp() * 1000)}'
        send_push_to_all_async(title, message, route=route, channel=channel,
                               message_id=dedupe_key, dedupe_key=dedupe_key)
    else:
        try:
            push_user_id = int(user_id)
        except (TypeError, ValueError):
            push_user_id = None
        if push_user_id is not None:
            dedupe_key = f'admin-{notification.id}'
            send_push_to_user(push_user_id, title, message, route=route, channel=channel,
                              message_id=dedupe_key, dedupe_key=dedupe_key,
                              notification_id=notification.id)

    log_action('admin_action', f"Notification créée: {title}", admin_id=admin_id, severity='info')

    return jsonify({'success': True})


# ========== SAUVEGARDES ==========

@admin_bp.route('/backup/create', methods=['POST'])
@require_admin
def admin_create_backup():
    """Créer une sauvegarde manuelle"""
    admin_id = session.get('user_id')
    backup_path = create_backup('manual', admin_id)
    
    if backup_path:
        log_action('admin_action', f"Sauvegarde créée: {backup_path}", admin_id=admin_id, severity='info')
        return jsonify({'success': True, 'backup_path': backup_path})
    else:
        return jsonify({'error': 'Échec de la sauvegarde'}), 500


@admin_bp.route('/backups')
@require_admin
def admin_backups():
    """Liste des sauvegardes"""
    backups = BackupLog.query.order_by(BackupLog.created_at.desc()).limit(50).all()
    template = get_admin_template('backups')
    return render_template_string(template, backups=backups)


# ========== TASKS AUTOMATIQUES ==========

@admin_bp.route('/tasks/cleanup', methods=['POST'])
@require_admin
def admin_run_cleanup():
    """Exécuter les tâches de nettoyage"""
    admin_id = session.get('user_id')
    
    expired_sessions = cleanup_expired_sessions()
    expired_subscriptions = check_and_expire_subscriptions()
    
    log_action('admin_action', 
               f"Nettoyage: {expired_sessions} sessions, {expired_subscriptions} abonnements", 
               admin_id=admin_id, severity='info')
    
    return jsonify({
        'success': True,
        'expired_sessions': expired_sessions,
        'expired_subscriptions': expired_subscriptions
    })


# ========== ROUTES POUR LA GESTION DES MATCHS COLLECTÉS ==========

@admin_bp.route('/matchs-collectes')
@require_admin
def admin_matchs_collectes():
    """Page admin des matchs collectés avec gestion complète"""
    
    # Récupérer les paramètres
    page = request.args.get('page', 1, type=int)
    per_page = 50
    jeu_filter = request.args.get('jeu', 'all')
    statut_filter = request.args.get('statut', 'all')
    source_filter = request.args.get('source', 'all')
    
    # Construire la requête
    query = CollectedMatch.query
    
    # Appliquer les filtres
    if jeu_filter != 'all':
        query = query.filter(CollectedMatch.jeu == jeu_filter)
    
    if statut_filter != 'all':
        query = query.filter(CollectedMatch.statut == statut_filter)
    
    if source_filter != 'all':
        query = query.filter(CollectedMatch.source_donnees == source_filter)
    
    # Ordre et pagination
    matches_pagination = query.order_by(CollectedMatch.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    matches = matches_pagination.items
    
    # Statistiques détaillées
    stats = {
        'total_matches': CollectedMatch.query.count(),
        'by_status': {},
        'by_game': {},
        'by_source': {},
        'last_24h': CollectedMatch.query.filter(
            CollectedMatch.created_at >= datetime.now() - timedelta(hours=24)
        ).count(),
        'last_7d': CollectedMatch.query.filter(
            CollectedMatch.created_at >= datetime.now() - timedelta(days=7)
        ).count()
    }
    
    # Statuts
    for status in ['en_attente', 'en_cours', 'termine', 'annule']:
        stats['by_status'][status] = CollectedMatch.query.filter_by(statut=status).count()
    
    # Jeux
    for game in ['FIFA', 'eFootball', 'FC']:
        stats['by_game'][game] = CollectedMatch.query.filter_by(jeu=game).count()
    
    # Sources
    sources = db.session.query(CollectedMatch.source_donnees, db.func.count(CollectedMatch.id)).group_by(CollectedMatch.source_donnees).all()
    for source, count in sources:
        stats['by_source'][source or 'unknown'] = count
    
    # Logs récents du système
    recent_logs = MatchCollectionLog.query.order_by(MatchCollectionLog.created_at.desc()).limit(20).all()
    
    template = '''
    <!DOCTYPE html>
    <html lang="fr">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Matchs Collectés - Admin ORACXPRED</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #f5f5f5; }
            .container { max-width: 1400px; margin: 0 auto; padding: 20px; }
            .header { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 30px; border-radius: 15px; margin-bottom: 30px; }
            .header h1 { font-size: 2.5em; margin-bottom: 10px; }
            .header p { opacity: 0.9; font-size: 1.1em; }
            .nav-bar { background: white; padding: 15px; border-radius: 10px; margin-bottom: 30px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
            .nav-bar a { color: #667eea; text-decoration: none; margin-right: 20px; padding: 8px 16px; border-radius: 5px; transition: all 0.3s; }
            .nav-bar a:hover { background: #667eea; color: white; }
            .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px; margin-bottom: 30px; }
            .stat-card { background: white; padding: 25px; border-radius: 15px; box-shadow: 0 4px 20px rgba(0,0,0,0.1); text-align: center; }
            .stat-number { font-size: 2.5em; font-weight: bold; color: #667eea; margin-bottom: 10px; }
            .stat-label { color: #666; font-weight: 500; }
            .filters { background: white; padding: 25px; border-radius: 15px; margin-bottom: 30px; box-shadow: 0 4px 20px rgba(0,0,0,0.1); }
            .filter-row { display: flex; gap: 20px; flex-wrap: wrap; align-items: end; margin-bottom: 20px; }
            .filter-group { display: flex; flex-direction: column; min-width: 150px; }
            .filter-group label { font-weight: bold; margin-bottom: 8px; color: #333; }
            .filter-group select { padding: 10px; border: 2px solid #ddd; border-radius: 8px; font-size: 14px; background: white; }
            .btn { padding: 12px 24px; border: none; border-radius: 8px; cursor: pointer; font-weight: bold; transition: all 0.3s; }
            .btn-primary { background: #667eea; color: white; }
            .btn-primary:hover { background: #5a6fd8; }
            .btn-success { background: #28a745; color: white; }
            .btn-warning { background: #ffc107; color: #212529; }
            .btn-danger { background: #dc3545; color: white; }
            .matches-table { background: white; border-radius: 15px; overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.1); margin-bottom: 30px; }
            .table { width: 100%; border-collapse: collapse; }
            .table th { background: #667eea; color: white; padding: 15px; text-align: left; font-weight: 600; }
            .table td { padding: 15px; border-bottom: 1px solid #eee; }
            .table tr:hover { background: #f8f9fa; }
            .status-badge { padding: 4px 12px; border-radius: 20px; font-size: 0.8em; font-weight: bold; text-transform: uppercase; }
            .status-en_attente { background: #fff3cd; color: #856404; }
            .status-en_cours { background: #cce5ff; color: #004085; }
            .status-termine { background: #d4edda; color: #155724; }
            .status-annule { background: #f8d7da; color: #721c24; }
            .game-badge { padding: 4px 12px; border-radius: 15px; font-size: 0.8em; font-weight: bold; background: #667eea; color: white; }
            .pagination { display: flex; justify-content: center; gap: 10px; margin: 30px 0; }
            .pagination a { padding: 10px 15px; background: white; color: #667eea; text-decoration: none; border-radius: 8px; border: 1px solid #ddd; transition: all 0.3s; }
            .pagination a:hover { background: #667eea; color: white; border-color: #667eea; }
            .pagination .current { background: #667eea; color: white; border-color: #667eea; }
            .logs-section { background: white; padding: 25px; border-radius: 15px; box-shadow: 0 4px 20px rgba(0,0,0,0.1); }
            .log-item { padding: 15px; border-left: 4px solid #667eea; margin-bottom: 15px; background: rgba(102,126,234,0.05); border-radius: 0 8px 8px 0; }
            .log-time { font-size: 0.9em; color: #666; margin-bottom: 5px; }
            .log-message { color: #333; font-weight: 500; }
            .log-severity { padding: 2px 8px; border-radius: 12px; font-size: 0.7em; font-weight: bold; text-transform: uppercase; }
            .severity-info { background: #e3f2fd; color: #1976d2; }
            .severity-warning { background: #fff3e0; color: #f57c00; }
            .severity-error { background: #ffebee; color: #d32f2f; }
            .actions { display: flex; gap: 10px; }
            .btn-sm { padding: 6px 12px; font-size: 0.8em; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>🎮 Matchs Collectés - Admin</h1>
                <p>Gestion complète du système de collecte ORACXPRED</p>
            </div>
            
            <div class="nav-bar">
                <a href="/admin/dashboard">🏠 Dashboard</a>
                <a href="/admin/matchs-collectes">🎮 Matchs Collectés</a>
                <a href="/admin/users">👥 Utilisateurs</a>
                <a href="/admin/notifications">🔔 Notifications</a>
                <a href="/admin/predictions">🔮 Prédictions</a>
                <a href="/admin/activity">📜 Journal</a>
                <a href="/admin/surveillance">🛰 Surveillance</a>
                <a href="/admin/push">📡 Push</a>
                <a href="/logout" style="margin-left: auto; background: #dc3545; color: white;">🚪 Déconnexion</a>
            </div>
            
            <div class="stats-grid">
                <div class="stat-card">
                    <div class="stat-number">{{ stats.total_matches }}</div>
                    <div class="stat-label">Total Matchs</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.last_24h }}</div>
                    <div class="stat-label">Dernières 24h</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.last_7d }}</div>
                    <div class="stat-label">Derniers 7 jours</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.by_status.en_cours }}</div>
                    <div class="stat-label">En Cours</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.by_status.termine }}</div>
                    <div class="stat-label">Terminés</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.by_game.FIFA }}</div>
                    <div class="stat-label">FIFA</div>
                </div>
            </div>
            
            <div class="filters">
                <form method="GET">
                    <div class="filter-row">
                        <div class="filter-group">
                            <label>Jeu</label>
                            <select name="jeu">
                                <option value="all" {% if jeu_filter == 'all' %}selected{% endif %}>Tous</option>
                                <option value="FIFA" {% if jeu_filter == 'FIFA' %}selected{% endif %}>FIFA</option>
                                <option value="eFootball" {% if jeu_filter == 'eFootball' %}selected{% endif %}>eFootball</option>
                                <option value="FC" {% if jeu_filter == 'FC' %}selected{% endif %}>FC</option>
                            </select>
                        </div>
                        <div class="filter-group">
                            <label>Statut</label>
                            <select name="statut">
                                <option value="all" {% if statut_filter == 'all' %}selected{% endif %}>Tous</option>
                                <option value="en_attente" {% if statut_filter == 'en_attente' %}selected{% endif %}>En attente</option>
                                <option value="en_cours" {% if statut_filter == 'en_cours' %}selected{% endif %}>En cours</option>
                                <option value="termine" {% if statut_filter == 'termine' %}selected{% endif %}>Terminé</option>
                                <option value="annule" {% if statut_filter == 'annule' %}selected{% endif %}>Annulé</option>
                            </select>
                        </div>
                        <div class="filter-group">
                            <label>Source</label>
                            <select name="source">
                                <option value="all" {% if source_filter == 'all' %}selected{% endif %}>Toutes</option>
                                {% for source in stats.by_source.keys() %}
                                <option value="{{ source }}" {% if source_filter == source %}selected{% endif %}>{{ source }}</option>
                                {% endfor %}
                            </select>
                        </div>
                        <div class="filter-group">
                            <label>&nbsp;</label>
                            <button type="submit" class="btn btn-primary">Appliquer</button>
                        </div>
                        <div class="filter-group">
                            <label>&nbsp;</label>
                            <button type="button" class="btn btn-success" onclick="location.reload()">🔄 Actualiser</button>
                        </div>
                    </div>
                </form>
            </div>
            
            <div class="matches-table">
                <table class="table">
                    <thead>
                        <tr>
                            <th>ID</th>
                            <th>Match</th>
                            <th>Jeu</th>
                            <th>Score</th>
                            <th>Statut</th>
                            <th>Début</th>
                            <th>Source</th>
                            <th>Actions</th>
                        </tr>
                    </thead>
                    <tbody>
                        {% for match in matches %}
                        <tr>
                            <td><code>{{ match.unique_match_id[:8] }}...</code></td>
                            <td>
                                <strong>{{ match.equipe_domicile }}</strong><br>
                                <small>vs {{ match.equipe_exterieur }}</small>
                            </td>
                            <td><span class="game-badge">{{ match.jeu }}</span></td>
                            <td>
                                {% if match.score_domicile is not none %}
                                <strong>{{ match.score_domicile }} - {{ match.score_exterieur }}</strong>
                                {% if match.equipe_gagnante %}
                                <br><small>{{ match.equipe_gagnante }}</small>
                                {% endif %}
                                {% else %}
                                <em>-</em>
                                {% endif %}
                            </td>
                            <td><span class="status-badge status-{{ match.statut }}">{{ match.statut.replace('_', ' ') }}</span></td>
                            <td>{{ match.heure_debut.strftime('%d/%m %H:%M') if match.heure_debut else 'N/A' }}</td>
                            <td>{{ match.source_donnees or 'N/A' }}</td>
                            <td>
                                <div class="actions">
                                    <button class="btn btn-sm btn-primary" onclick="viewMatch({{ match.id }})">👁️</button>
                                    {% if match.statut == 'termine' %}
                                    <button class="btn btn-sm btn-success" onclick="validateMatch({{ match.id }})">✅</button>
                                    {% endif %}
                                    <button class="btn btn-sm btn-warning" onclick="editMatch({{ match.id }})">✏️</button>
                                    <button class="btn btn-sm btn-danger" onclick="deleteMatch({{ match.id }})">🗑️</button>
                                </div>
                            </td>
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
            
            {% if matches_pagination.pages > 1 %}
            <div class="pagination">
                {% if matches_pagination.has_prev %}
                <a href="?page={{ matches_pagination.prev_num }}&jeu={{ jeu_filter }}&statut={{ statut_filter }}&source={{ source_filter }}">«</a>
                {% endif %}
                
                {% for p in matches_pagination.iter_pages() %}
                    {% if p %}
                        {% if p == matches_pagination.page %}
                        <span class="current">{{ p }}</span>
                        {% else %}
                        <a href="?page={{ p }}&jeu={{ jeu_filter }}&statut={{ statut_filter }}&source={{ source_filter }}">{{ p }}</a>
                        {% endif %}
                    {% else %}
                    <span>...</span>
                    {% endif %}
                {% endfor %}
                
                {% if matches_pagination.has_next %}
                <a href="?page={{ matches_pagination.next_num }}&jeu={{ jeu_filter }}&statut={{ statut_filter }}&source={{ source_filter }}">»</a>
                {% endif %}
            </div>
            {% endif %}
            
            <div class="logs-section">
                <h3 style="margin-bottom: 20px; color: #333;">📊 Activité Récente du Système</h3>
                {% for log in recent_logs %}
                <div class="log-item">
                    <div class="log-time">{{ log.created_at.strftime('%d/%m/%Y %H:%M:%S') }}</div>
                    <div class="log-message">{{ log.message }}</div>
                    <span class="log-severity severity-{{ log.severity }}">{{ log.severity }}</span>
                </div>
                {% endfor %}
            </div>
        </div>
        
        <script>
            function viewMatch(id) {
                // Implémenter la vue détaillée du match
                alert('Vue détaillée du match ID: ' + id);
            }
            
            function validateMatch(id) {
                if (confirm('Valider ce match terminé ?')) {
                    fetch('/admin/matchs-collectes/validate/' + id, {method: 'POST'})
                    .then(response => response.json())
                    .then(data => {
                        if (data.success) {
                            location.reload();
                        } else {
                            alert('Erreur: ' + data.error);
                        }
                    });
                }
            }
            
            function editMatch(id) {
                // Implémenter l'édition du match
                alert('Édition du match ID: ' + id);
            }
            
            function deleteMatch(id) {
                if (confirm('Supprimer ce match ? Cette action est irréversible.')) {
                    fetch('/admin/matchs-collectes/delete/' + id, {method: 'DELETE'})
                    .then(response => response.json())
                    .then(data => {
                        if (data.success) {
                            location.reload();
                        } else {
                            alert('Erreur: ' + data.error);
                        }
                    });
                }
            }
        </script>
    </body>
    </html>
    '''
    
    return render_template_string(template, 
        matches=matches,
        matches_pagination=matches_pagination,
        stats=stats,
        recent_logs=recent_logs,
        jeu_filter=jeu_filter,
        statut_filter=statut_filter,
        source_filter=source_filter
    )


@admin_bp.route('/matchs-collectes/validate/<int:match_id>', methods=['POST'])
@require_admin
def admin_validate_match(match_id):
    """Valide un match terminé"""
    
    match = CollectedMatch.query.get_or_404(match_id)
    admin_id = session.get('user_id')
    
    if match.statut != 'termine':
        return jsonify({'error': 'Seuls les matchs terminés peuvent être validés'}), 400
    
    try:
        # Marquer comme validé (pourrait ajouter un champ is_validated)
        match.collecte_par = f"validated_by_admin_{admin_id}"
        db.session.commit()
        
        log_action('admin_action', f"Match validé: {match.unique_match_id}", admin_id=admin_id)
        
        return jsonify({'success': True, 'message': 'Match validé avec succès'})
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/matchs-collectes/delete/<int:match_id>', methods=['DELETE'])
@require_admin
def admin_delete_match(match_id):
    """Supprime un match collecté"""
    
    match = CollectedMatch.query.get_or_404(match_id)
    admin_id = session.get('user_id')
    
    try:
        match_id_str = match.unique_match_id
        db.session.delete(match)
        db.session.commit()
        
        log_action('admin_action', f"Match supprimé: {match_id_str}", admin_id=admin_id, severity='warning')
        
        return jsonify({'success': True, 'message': 'Match supprimé avec succès'})
        
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/matchs-collectes/export')
@require_admin
def admin_export_matches():
    """Exporte les matchs collectés en CSV"""
    
    import csv
    from io import StringIO
    from flask import Response
    
    matches = CollectedMatch.query.order_by(CollectedMatch.created_at.desc()).all()
    
    output = StringIO()
    writer = csv.writer(output)
    
    # En-tête CSV
    writer.writerow([
        'ID', 'Jeu', 'Equipe Domicile', 'Equipe Exterieur', 
        'Score Domicile', 'Score Exterieur', 'Equipe Gagnante',
        'Statut', 'Heure Debut', 'Heure Fin', 'Source',
        'Date Creation'
    ])
    
    # Données
    for match in matches:
        writer.writerow([
            match.unique_match_id,
            match.jeu,
            match.equipe_domicile,
            match.equipe_exterieur,
            match.score_domicile or '',
            match.score_exterieur or '',
            match.equipe_gagnante or '',
            match.statut,
            match.heure_debut.isoformat() if match.heure_debut else '',
            match.heure_fin.isoformat() if match.heure_fin else '',
            match.source_donnees or '',
            match.created_at.isoformat() if match.created_at else ''
        ])
    
    output.seek(0)
    
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=matchs_collectes_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.csv'}
    )


@admin_bp.route('/matchs-collectes/stats')
@require_admin
def admin_matchs_stats():
    """API pour les statistiques détaillées des matchs collectés"""
    
    try:
        # Importer le collecteur pour les stats
        from match_collector import MatchCollector
        collector = MatchCollector("simulated", 30)
        stats = collector.get_statistics()
        
        return jsonify({'success': True, 'data': stats})
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ========== VERITAS : VÉRIFICATION DES PRONOSTICS ==========

VERITAS_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>VERITAS - Vérification des pronostics</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0b0f14; color: #e8eef5; margin: 0; padding: 20px; }
        h1 { font-size: 24px; margin-bottom: 4px; }
        .sub { color: #8fa3b8; font-size: 13px; margin-bottom: 18px; }
        .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 22px; }
        .card { background: #131c26; border: 1px solid #1f2d3c; border-radius: 10px; padding: 12px; }
        .card .value { font-size: 22px; font-weight: 700; color: #9ef01a; }
        .card .name { font-size: 11px; color: #8fa3b8; text-transform: uppercase; letter-spacing: .04em; }
        h2 { font-size: 15px; margin: 22px 0 8px; color: #9ef01a; text-transform: uppercase; letter-spacing: .05em; }
        table { width: 100%; border-collapse: collapse; background: #131c26; border-radius: 8px; overflow: hidden; font-size: 12px; }
        th, td { padding: 7px 9px; text-align: left; border-bottom: 1px solid #1f2d3c; }
        th { background: #17222e; color: #8fa3b8; font-weight: 600; font-size: 11px; text-transform: uppercase; }
        tr:last-child td { border-bottom: none; }
        .empty { color: #8fa3b8; font-size: 13px; }
        form { margin: 0; display: flex; gap: 6px; }
        input[type=text] { flex: 1; min-width: 120px; background: #0b0f14; color: #e8eef5; border: 1px solid #26384a; border-radius: 6px; padding: 6px 8px; }
        button { background: #9ef01a; color: #0b0f14; border: 0; border-radius: 6px; padding: 6px 10px; font-weight: 700; cursor: pointer; }
        .tag { display: inline-block; padding: 2px 7px; border-radius: 10px; background: #1f2d3c; font-size: 11px; }
        .warn { background: #3a2a12; color: #f5c26b; }
        .ok { background: #14301d; color: #9ef01a; }
        a { color: #6dc8ff; }
    </style>
</head>
<body>
    <h1>VERITAS — Vérification des pronostics</h1>
    <div class="sub">Résultats validés par marqueur de fin, règlements append-only et file de revue.</div>
    <div class="cards">
        <div class="card"><div class="value">{{ report.summary.total }}</div><div class="name">Sélections</div></div>
        <div class="card"><div class="value">{{ report.summary.decided }}</div><div class="name">Tranchées</div></div>
        <div class="card"><div class="value">{{ (report.summary.coverage * 100) | round(1) }}%</div><div class="name">Couverture</div></div>
        <div class="card"><div class="value">{{ (report.summary.win_rate * 100) | round(1) }}%</div><div class="name">Réussite</div></div>
        <div class="card"><div class="value">{{ (report.summary.roi * 100) | round(1) }}%</div><div class="name">ROI</div></div>
        <div class="card"><div class="value">{{ report.summary.profit_units }}</div><div class="name">Unités</div></div>
        <div class="card"><div class="value">{{ report.open_reviews }}</div><div class="name">Revues ouvertes</div></div>
        <div class="card"><div class="value">{{ report.settlements }}</div><div class="name">Règlements</div></div>
    </div>

    <h2>Répartition des statuts</h2>
    <table>
        <tr><th>Statut</th><th>Nombre</th></tr>
        {% for status in ['won', 'lost', 'void', 'half_won', 'half_lost', 'pending', 'verifying', 'review_required', 'unverifiable', 'unknown'] %}
        <tr><td>{{ status }}</td><td>{{ report.summary[status] }}</td></tr>
        {% endfor %}
    </table>

    <h2>Calibration (probabilité annoncée vs observée)</h2>
    {% if report.calibration.buckets %}
    <table>
        <tr><th>Tranche</th><th>Sélections</th><th>Probabilité annoncée</th><th>Réussite observée</th><th>Écart</th></tr>
        {% for bucket in report.calibration.buckets %}
        <tr>
            <td>{{ bucket.bucket }}</td><td>{{ bucket.n }}</td>
            <td>{{ (bucket.predicted * 100) | round(1) }}%</td>
            <td>{{ (bucket.observed * 100) | round(1) }}%</td>
            <td>{{ ((bucket.observed - bucket.predicted) * 100) | round(1) }} pts</td>
        </tr>
        {% endfor %}
    </table>
    <div class="sub">Brier score : {{ report.calibration.brier_score | round(4) }} sur {{ report.calibration.brier_n }} sélections binaires.</div>
    {% else %}<div class="empty">Aucune sélection tranchée pour l’instant.</div>{% endif %}

    {% for title, rows in [('Par compétition', report.by_competition), ('Par marché', report.by_market), ('Par probabilité', report.by_probability), ('Par version de modèle', report.by_model_version), ('Par cote', report.by_odds), ('Par version de règle', report.by_rule_version)] %}
    <h2>{{ title }}</h2>
    {% if rows %}
    <table>
        <tr><th>Libellé</th><th>Total</th><th>Tranchées</th><th>Réussite</th><th>ROI</th></tr>
        {% for row in rows %}
        <tr>
            <td>{{ row.key }}</td><td>{{ row.total }}</td><td>{{ row.decided }}</td>
            <td>{{ (row.win_rate * 100) | round(1) }}%</td>
            <td>{{ (row.roi * 100) | round(1) }}%</td>
        </tr>
        {% endfor %}
    </table>
    {% else %}<div class="empty">Aucune donnée.</div>{% endif %}
    {% endfor %}

    <h2>File de revue</h2>
    {% if reviews %}
    <table>
        <tr><th>Match</th><th>Sélection</th><th>Motif</th><th>Créée</th><th>Résolution</th></tr>
        {% for review in reviews %}
        <tr>
            <td>{{ review.match_id }}</td><td>{{ review.prediction_id or '—' }}</td>
            <td><span class="tag warn">{{ review.reason }}</span></td>
            <td>{{ review.created_at.strftime('%Y-%m-%d %H:%M') if review.created_at else '—' }}</td>
            <td>
                <form method="post" action="/admin/veritas/reviews/{{ review.id }}/resolve">
                    <input type="text" name="resolution" placeholder="Justification" required maxlength="2000">
                    <button type="submit">Résoudre</button>
                </form>
            </td>
        </tr>
        {% endfor %}
    </table>
    {% else %}<div class="empty">Aucune revue ouverte.</div>{% endif %}

    <h2>Derniers règlements</h2>
    {% if settlements %}
    <table>
        <tr><th>Match</th><th>Marché</th><th>Statut</th><th>Score</th><th>Règle</th><th>Date</th></tr>
        {% for settlement in settlements %}
        <tr>
            <td>{{ settlement.match_id }}</td><td>{{ settlement.market_key }}</td>
            <td><span class="tag ok">{{ settlement.status }}</span></td>
            <td>{{ settlement.home_score }} : {{ settlement.away_score }}</td>
            <td>{{ settlement.rule_version }}</td>
            <td>{{ settlement.created_at.strftime('%Y-%m-%d %H:%M') if settlement.created_at else '—' }}</td>
        </tr>
        {% endfor %}
    </table>
    {% else %}<div class="empty">Aucun règlement enregistré.</div>{% endif %}

    <h2>Journal d’audit</h2>
    {% if audit %}
    <table>
        <tr><th>Événement</th><th>Entité</th><th>Acteur</th><th>Détail</th><th>Date</th></tr>
        {% for entry in audit %}
        <tr>
            <td>{{ entry.event }}</td>
            <td>{{ entry.entity_type or '—' }} {{ entry.entity_id or '' }}</td>
            <td>{{ entry.actor }}</td>
            <td>{{ (entry.payload or '')[:160] }}</td>
            <td>{{ entry.created_at.strftime('%Y-%m-%d %H:%M') if entry.created_at else '—' }}</td>
        </tr>
        {% endfor %}
    </table>
    {% else %}<div class="empty">Journal vide.</div>{% endif %}

    <p><a href="/admin/dashboard">Retour au dashboard</a></p>
</body>
</html>
"""


@admin_bp.route('/veritas')
@require_admin
def admin_veritas():
    """Tableau de bord de vérification : couverture, ROI, calibration, revues."""
    report = veritas_stats.build_report()
    report['open_reviews'] = VeritasReviewQueue.query.filter_by(status='open').count()
    report['settlements'] = VeritasSettlement.query.count()
    return render_template_string(
        VERITAS_TEMPLATE, report=report,
        reviews=veritas_store.open_reviews(limit=100),
        settlements=VeritasSettlement.query.order_by(VeritasSettlement.created_at.desc()).limit(30).all(),
        audit=VeritasAuditLog.query.order_by(VeritasAuditLog.created_at.desc()).limit(30).all())


@admin_bp.route('/veritas/reviews/<int:item_id>/resolve', methods=['POST'])
@require_admin
def admin_veritas_resolve_review(item_id):
    """Résout une entrée de revue avec justification ; ne modifie jamais un résultat passé."""
    resolution = (request.form.get('resolution') or '').strip()
    if not resolution:
        return redirect(url_for('admin.admin_veritas'))
    reviewer = (User.query.get(session.get('user_id')) or None)
    reviewer = reviewer.username if reviewer else 'admin'
    if veritas_store.resolve_review(db.session, item_id, resolution, by=reviewer):
        db.session.commit()
    return redirect(url_for('admin.admin_veritas'))


# Les fonctions sont maintenant définies au début du fichier

# Templates d'administration chargés depuis fifa1.py
ADMIN_DASHBOARD_TEMPLATE = None
ADMIN_PLANS_TEMPLATE = None
ADMIN_PREDICTIONS_TEMPLATE = None
ADMIN_BACKUPS_TEMPLATE = None
