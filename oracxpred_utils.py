"""
🔧 UTILITAIRES SYSTÈME ORACXPRED
================================
Gestion des uploads, sessions persistantes, sauvegardes, etc.
"""

import os
import re
import uuid
import hashlib
import json
import shutil
import urllib.parse
from datetime import datetime, timedelta
from werkzeug.utils import secure_filename
from flask import current_app
from models import (db, User, PersistentSession, BackupLog, UserSubscription,
                    UserPresence)


# ========== GESTION DES UPLOADS ==========

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
UPLOAD_FOLDER = 'uploads/profiles'
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


def allowed_file(filename):
    """Vérifie si le fichier a une extension autorisée"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def read_profile_photo(file):
    """Valide et lit l'image en mémoire pour la conserver directement en base."""
    if not file or not file.filename or not allowed_file(file.filename):
        return None
    try:
        file.stream.seek(0, os.SEEK_END)
        size = file.stream.tell()
        file.stream.seek(0)
        if size <= 0 or size > MAX_FILE_SIZE:
            return None
        data = file.read(MAX_FILE_SIZE + 1)
        if len(data) != size or len(data) > MAX_FILE_SIZE:
            return None
    except (OSError, AttributeError):
        return None

    # Le type MIME vient des signatures du contenu et non du nom fourni par le client.
    mimetype = profile_photo_mimetype(data)
    if mimetype is None:
        return None
    return data, mimetype


def profile_photo_mimetype(data):
    """Retourne un type MIME image uniquement si la signature est reconnue."""
    signatures = (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
    )
    mimetype = next((kind for signature, kind in signatures if data.startswith(signature)), None)
    if mimetype is None and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mimetype = "image/webp"
    return mimetype


def migrate_profile_photos_to_database():
    """Copie les anciennes photos locales vers la base sans supprimer les originaux."""
    migrated = 0
    root = os.path.realpath(current_app.root_path)
    for user in User.query.filter(User.profile_photo.isnot(None), User.profile_photo_data.is_(None)).all():
        relative = str(user.profile_photo).replace('\\', '/').lstrip('/')
        if not relative.startswith(UPLOAD_FOLDER.replace('\\', '/') + '/'):
            continue
        full_path = os.path.realpath(os.path.join(root, relative))
        if os.path.commonpath((root, full_path)) != root or not os.path.isfile(full_path):
            continue
        try:
            with open(full_path, 'rb') as photo_file:
                data = photo_file.read(MAX_FILE_SIZE + 1)
            mimetype = profile_photo_mimetype(data)
            if not mimetype or not data or len(data) > MAX_FILE_SIZE:
                continue
            user.profile_photo_data = data
            user.profile_photo_mimetype = mimetype
            migrated += 1
        except OSError as exc:
            print(f"Erreur de migration de photo utilisateur {user.id}: {exc}")
    if migrated:
        db.session.commit()
    return migrated


def save_profile_photo(file, user_id):
    """
    Sauvegarde une photo de profil uploadée
    Retourne le chemin relatif du fichier ou None en cas d'erreur
    """
    if not file or not file.filename:
        return None
    
    if not allowed_file(file.filename):
        return None
    
    # Vérifier la taille
    file.seek(0, os.SEEK_END)
    file_size = file.tell()
    file.seek(0)
    
    if file_size > MAX_FILE_SIZE:
        return None
    
    # Créer le dossier si nécessaire
    upload_path = os.path.join(current_app.root_path, UPLOAD_FOLDER)
    os.makedirs(upload_path, exist_ok=True)
    
    # Générer un nom de fichier unique
    ext = file.filename.rsplit('.', 1)[1].lower()
    filename = f"{user_id}_{uuid.uuid4().hex[:8]}.{ext}"
    filename = secure_filename(filename)
    
    filepath = os.path.join(upload_path, filename)
    
    try:
        file.save(filepath)
        # URL absolue depuis la racine du site; évite les chemins relatifs sur /profile.
        return '/' + os.path.join(UPLOAD_FOLDER, filename).replace('\\', '/')
    except Exception as e:
        print(f"Erreur lors de la sauvegarde de la photo: {e}")
        return None


def delete_profile_photo(photo_path):
    """Supprime une photo de profil"""
    if not photo_path:
        return
    
    try:
        # Accepte aussi les anciens chemins DB sans slash initial.
        relative_path = str(photo_path).lstrip('/\\')
        if not relative_path.startswith(UPLOAD_FOLDER.replace('\\', '/') + '/'):
            return
        full_path = os.path.join(current_app.root_path, relative_path)
        if os.path.exists(full_path):
            os.remove(full_path)
    except Exception as e:
        print(f"Erreur lors de la suppression de la photo: {e}")


# ========== GESTION DES SESSIONS PERSISTANTES ==========

def create_persistent_session(user_id, ip_address=None, user_agent=None, duration_days=30):
    """
    Crée une session persistante pour un utilisateur
    Retourne le token de session
    """
    # Générer un token unique
    token = hashlib.sha256(
        f"{user_id}{datetime.utcnow().isoformat()}{uuid.uuid4()}".encode()
    ).hexdigest()
    
    expires_at = datetime.utcnow() + timedelta(days=duration_days)
    
    session = PersistentSession(
        user_id=user_id,
        session_token=token,
        expires_at=expires_at,
        ip_address=ip_address,
        user_agent=user_agent,
        session_data=json.dumps({'created_at': datetime.utcnow().isoformat()})
    )
    
    db.session.add(session)
    db.session.commit()
    
    return token


def get_user_from_session_token(token):
    """
    Récupère l'utilisateur à partir d'un token de session
    Retourne l'utilisateur ou None
    """
    session = PersistentSession.query.filter_by(session_token=token).first()
    
    if not session or session.is_expired():
        return None
    
    # Mettre à jour la dernière activité
    session.last_activity = datetime.utcnow()
    db.session.commit()
    
    return User.query.get(session.user_id)


def delete_persistent_session(token):
    """Supprime une session persistante"""
    session = PersistentSession.query.filter_by(session_token=token).first()
    if session:
        db.session.delete(session)
        db.session.commit()


def cleanup_expired_sessions():
    """Nettoie les sessions expirées"""
    expired = PersistentSession.query.filter(
        PersistentSession.expires_at < datetime.utcnow()
    ).all()
    
    for session in expired:
        db.session.delete(session)
    
    db.session.commit()
    return len(expired)


# ========== GESTION DES SAUVEGARDES ==========

def create_backup(backup_type='manual', admin_id=None):
    """
    Crée une sauvegarde de la base de données
    Retourne le chemin du fichier de sauvegarde ou None
    """
    try:
        # Créer le dossier de sauvegarde
        backup_dir = os.path.join(current_app.root_path, 'backups')
        os.makedirs(backup_dir, exist_ok=True)
        
        # Nom du fichier de sauvegarde
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        backup_filename = f"oracxpred_backup_{backup_type}_{timestamp}.db"
        backup_path = os.path.join(backup_dir, backup_filename)
        
        # Copier la base de données SQLite
        db_path = current_app.config.get('SQLALCHEMY_DATABASE_URI', '').replace('sqlite:///', '')
        if not db_path:
            db_path = os.path.join(current_app.instance_path, 'oracxpred.db')
        
        if os.path.exists(db_path):
            shutil.copy2(db_path, backup_path)
            file_size = os.path.getsize(backup_path)
            
            # Enregistrer dans les logs
            backup_log = BackupLog(
                backup_type=backup_type,
                backup_path=backup_path,
                file_size=file_size,
                status='success',
                tables_backed_up=json.dumps(['all']),
                created_by=admin_id
            )
            db.session.add(backup_log)
            db.session.commit()
            
            return backup_path
        else:
            raise Exception(f"Base de données introuvable: {db_path}")
            
    except Exception as e:
        # Enregistrer l'erreur
        backup_log = BackupLog(
            backup_type=backup_type,
            backup_path='',
            status='failed',
            error_message=str(e),
            created_by=admin_id
        )
        db.session.add(backup_log)
        db.session.commit()
        
        print(f"Erreur lors de la sauvegarde: {e}")
        return None


def cleanup_old_backups(keep_days=30):
    """Supprime les sauvegardes anciennes"""
    backup_dir = os.path.join(current_app.root_path, 'backups')
    if not os.path.exists(backup_dir):
        return 0
    
    deleted_count = 0
    cutoff_date = datetime.utcnow() - timedelta(days=keep_days)
    
    for filename in os.listdir(backup_dir):
        filepath = os.path.join(backup_dir, filename)
        if os.path.isfile(filepath):
            file_time = datetime.utcnow() - timedelta(
                days=os.path.getmtime(filepath) / 86400
            )
            if file_time < cutoff_date:
                try:
                    os.remove(filepath)
                    deleted_count += 1
                except Exception as e:
                    print(f"Erreur lors de la suppression de {filename}: {e}")
    
    return deleted_count


# ========== GESTION DES UTILISATEURS ==========

def ensure_user_unique_id(user):
    """Assure qu'un utilisateur a un unique_id"""
    if not user.unique_id:
        user.unique_id = str(uuid.uuid4())
        db.session.commit()
    return user.unique_id


# Une écriture au plus toutes les deux minutes : assez fin pour dire « en
# ligne », assez rare pour ne pas marteler la base à chaque requête.
ACTIVITY_WRITE_INTERVAL = timedelta(minutes=2)


def touch_user_activity(user, now=None):
    """Mémorise la dernière activité authentifiée d'un utilisateur."""
    if user is None or user.id is None:
        return False
    now = now or datetime.utcnow()
    previous = user.last_seen_at
    if previous is not None and now - previous < ACTIVITY_WRITE_INTERVAL:
        return False
    user.last_seen_at = now
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return False
    return True


# Au-delà de deux minutes sans signe de vie, la session est considérée fermée :
# le temps écoulé n'est pas ajouté, sinon une app laissée ouverte la nuit
# gonflerait la durée d'utilisation.
PRESENCE_GAP_SECONDS = 120


def record_presence(user, platform='app', now=None):
    """Agrège le temps d'utilisation du jour par compte et plateforme."""
    if user is None or user.id is None:
        return None
    platform = 'web' if str(platform or '').lower() == 'web' else 'app'
    now = now or datetime.utcnow()
    day = now.date()
    row = UserPresence.query.filter_by(
        user_id=user.id, day=day, platform=platform).first()
    if row is None:
        row = UserPresence(user_id=user.id, day=day, platform=platform,
                           first_at=now, last_at=now, active_seconds=0,
                           sessions=1, pulses=1)
        db.session.add(row)
    else:
        delta = int((now - row.last_at).total_seconds()) if row.last_at else 0
        if 0 <= delta <= PRESENCE_GAP_SECONDS:
            row.active_seconds = int(row.active_seconds or 0) + delta
        else:
            row.sessions = int(row.sessions or 0) + 1
        row.last_at = now
        row.pulses = int(row.pulses or 0) + 1
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return None
    return row


def initialize_user_unique_ids():
    """Initialise les unique_id pour tous les utilisateurs qui n'en ont pas"""
    try:
        # Vérifier si la colonne unique_id existe
        from sqlalchemy import inspect
        inspector = inspect(db.engine)
        columns = [col['name'] for col in inspector.get_columns('users')]
        
        if 'unique_id' not in columns:
            print("⚠️ Colonne unique_id n'existe pas encore, sera créée par la migration")
            return 0
        
        users_without_id = User.query.filter(
            (User.unique_id == None) | (User.unique_id == '')
        ).all()
        
        for user in users_without_id:
            user.unique_id = str(uuid.uuid4())
        
        db.session.commit()
        return len(users_without_id)
    except Exception as e:
        print(f"⚠️ Erreur lors de l'initialisation des unique_id: {e}")
        return 0


# ========== GESTION DES ABONNEMENTS ==========

def check_and_expire_subscriptions():
    """Vérifie et expire les abonnements arrivés à échéance"""
    expired = UserSubscription.query.filter(
        UserSubscription.is_active == True,
        UserSubscription.expires_at < datetime.utcnow()
    ).all()
    
    count = 0
    for subscription in expired:
        subscription.is_active = False
        # Mettre à jour le statut de l'utilisateur
        user = User.query.get(subscription.user_id)
        if user:
            user.subscription_status = 'expired'
        count += 1
    
    db.session.commit()
    return count


# ========== OFFRES DE PRÉDICTIONS ==========

PREDICTION_OFFERS = ((10, 750), (20, 1500))


def prediction_contact_details():
    """Coordonnées du support et liens WhatsApp par offre; numéro via ADMIN_WHATSAPP."""
    number = re.sub(r"\D", "", os.getenv("ADMIN_WHATSAPP", "2250100150593"))
    message = "Bonjour, je souhaite acheter des prédictions : 10 pour 750 FCFA ou 20 pour 1500 FCFA."
    custom_message = "Bonjour, je souhaite discuter d'une offre personnalisée de prédictions."
    url = f"https://wa.me/{number}?text={urllib.parse.quote(message)}" if number else None
    custom_url = f"https://wa.me/{number}?text={urllib.parse.quote(custom_message)}" if number else None
    offers = []
    for credits, price in PREDICTION_OFFERS:
        text = f"Bonjour, je souhaite acheter {credits} prédictions pour {price} FCFA."
        offers.append({
            "credits": credits,
            "price_fcfa": price,
            "label": f"{credits} prédictions",
            "whatsapp_url": f"https://wa.me/{number}?text={urllib.parse.quote(text)}" if number else None,
        })
    offers.append({"credits": None, "price_fcfa": None, "label": "Offre personnalisée",
                   "whatsapp_url": custom_url})
    return {"number": number or None, "url": url, "custom_url": custom_url,
            "prices": [{"credits": credits, "price_fcfa": price} for credits, price in PREDICTION_OFFERS],
            "offers": offers}
