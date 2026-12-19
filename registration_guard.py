"""Garde-fou d'inscription : deux comptes maximum par téléphone.

L'essai gratuit est attaché au téléphone et non au compte : créer un deuxième
compte ne rouvre pas de prédiction test. L'IP sert de filet de sécurité quand
le navigateur efface son cookie.
"""

import ipaddress
import re
import uuid
from datetime import datetime, timedelta

from flask import g, has_request_context, request

from models import db, FreePredictionAccess, RegistrationAttempt, User

DEVICE_COOKIE = "oracxpred_device"
DEVICE_HEADER = "X-Device-Id"
DEVICE_COOKIE_MAX_AGE = 2 * 365 * 24 * 3600
MAX_ACCOUNTS_PER_DEVICE = 2
# Filet de sécurité seulement : sur un réseau mobile partagé (CGNAT), plusieurs
# inscriptions légitimes peuvent venir de la même IP dans la journée.
MAX_ACCOUNTS_PER_IP = 8
IP_WINDOW_HOURS = 24

_DEVICE_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,80}$")
DEVICE_KEY_PATHS = ('/register', '/login', '/admin/login')


def attach_device_identity():
    """Chaque inscription ou connexion porte l'identifiant du téléphone."""
    if request.path in DEVICE_KEY_PATHS:
        g.device_key = request_device_key() or uuid.uuid4().hex


def persist_device_cookie(response):
    """Le site garde le même identifiant de téléphone pendant deux ans."""
    if request.path in DEVICE_KEY_PATHS and not request.cookies.get(DEVICE_COOKIE):
        response.set_cookie(
            DEVICE_COOKIE,
            getattr(g, 'device_key', '') or uuid.uuid4().hex,
            max_age=DEVICE_COOKIE_MAX_AGE,
            httponly=True,
            samesite='Lax',
            secure=request.is_secure,
            path='/',
        )
    return response


def normalize_device_key(value):
    """N'accepte que des identifiants opaques, jamais du texte libre."""
    value = (value or "").strip()
    if 8 <= len(value) <= 80 and _DEVICE_KEY.match(value):
        return value
    return None


def request_device_key():
    if not has_request_context():
        return None
    return (normalize_device_key(request.headers.get(DEVICE_HEADER))
            or normalize_device_key(request.cookies.get(DEVICE_COOKIE)))


def client_ip():
    """IP réelle du client derrière le proxy, ou None si elle est illisible."""
    if not has_request_context():
        return None
    forwarded = request.headers.get("X-Forwarded-For", "")
    # Premier adresse publique de la chaîne : l'adresse d'un proxy interne ne
    # doit jamais devenir la clé commune de tous les visiteurs.
    for candidate in [part.strip() for part in forwarded.split(",") if part.strip()]:
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if not (address.is_private or address.is_loopback or address.is_link_local
                or address.is_reserved or address.is_multicast):
            return str(address)
    try:
        return str(ipaddress.ip_address(request.remote_addr or ""))
    except ValueError:
        return None


def account_limit_reason(device_key, ip_address, now=None):
    """Renvoie 'device', 'ip' ou None quand l'inscription peut continuer."""
    now = now or datetime.utcnow()
    if device_key:
        accounts = User.query.filter_by(device_key=device_key).count()
        if accounts >= MAX_ACCOUNTS_PER_DEVICE:
            return "device"
    if ip_address:
        since = now - timedelta(hours=IP_WINDOW_HOURS)
        accounts = User.query.filter(
            User.ip_address == ip_address, User.created_at >= since).count()
        if accounts >= MAX_ACCOUNTS_PER_IP:
            return "ip"
    return None


def registration_block_message(reason):
    from oracxpred_utils import prediction_contact_details
    contact = prediction_contact_details()
    number = contact.get("number")
    whatsapp = f" au +{number}" if number else " sur WhatsApp"
    if reason == "ip":
        return (
            f"Trop de comptes ont été créés depuis cette connexion Internet "
            f"aujourd’hui (maximum {MAX_ACCOUNTS_PER_IP}). Réessayez demain ou "
            f"écrivez à l’administrateur{whatsapp} si c’est une erreur."
        )
    return (
        f"Ce téléphone a déjà créé {MAX_ACCOUNTS_PER_DEVICE} comptes. "
        f"Pour éviter les essais gratuits en série, un téléphone ne peut pas "
        f"en créer davantage. Écrivez à l’administrateur{whatsapp} si vous devez "
        f"récupérer un accès."
    )


def record_blocked_registration(device_key, ip_address, username, reason, now=None):
    """Trace un refus pour que l'administrateur voie les tentatives répétées."""
    db.session.add(RegistrationAttempt(
        device_key=device_key,
        ip_address=ip_address,
        username=(username or "").strip()[:80] or None,
        reason=reason,
        created_at=now or datetime.utcnow(),
    ))
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()


def device_trial_owner(user):
    """Compte du même téléphone qui a déjà consommé l'essai gratuit."""
    device_key = getattr(user, "device_key", None)
    if not device_key:
        return None
    return FreePredictionAccess.query.filter(
        FreePredictionAccess.device_key == device_key,
        FreePredictionAccess.user_id != user.id,
    ).first()


def trial_already_used(user, account_trial_used=None):
    """Vrai si l'essai est consommé, par ce compte ou par son téléphone."""
    if not user:
        return False
    if account_trial_used is None:
        account_trial_used = bool(
            FreePredictionAccess.query.filter_by(user_id=user.id).first())
    return bool(account_trial_used or device_trial_owner(user))
