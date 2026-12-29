"""Envoi des notifications push Android via Firebase Cloud Messaging (HTTP v1).

Le compte de service est lu depuis FIREBASE_SERVICE_ACCOUNT_JSON (contenu JSON
ou chemin d'un fichier), sinon depuis firebase-service-account.json placé à
côté de ce module. Ce fichier est ignoré par Git et ne doit jamais être exposé.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

log = logging.getLogger(__name__)

_ENV_VAR = "FIREBASE_SERVICE_ACCOUNT_JSON"
_FILE_NAME = "firebase-service-account.json"
_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_TOKEN_URI = "https://oauth2.googleapis.com/token"
_FCM_URL = "https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
_MAX_WORKERS = 8
_DEAD_TOKEN_ERRORS = {"UNREGISTERED", "NOT_FOUND"}

# Canal FCM -> préférence utilisateur honorée côté serveur.
_CHANNEL_PREFERENCES = {
    "coupon": "coupon_results",
    "credits": "credits",
    "analysis": "analyses",
    "kickoff": "kickoffs",
    "match": "match_results",
}

_state = {"loaded": False, "account": None, "key": None, "error": None}
_token_lock = threading.Lock()
_token_cache = {"value": None, "expires_at": 0.0}


def _read_service_account():
    raw = (os.environ.get(_ENV_VAR) or "").strip()
    if raw:
        if raw.startswith("{"):
            return json.loads(raw)
        path = Path(raw).expanduser()
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    path = Path(__file__).with_name(_FILE_NAME)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _account():
    if _state["loaded"]:
        return _state["account"], _state["key"]
    _state["loaded"] = True
    try:
        account = _read_service_account()
        if not account:
            _state["error"] = f"{_ENV_VAR} n'est pas configuré."
            return None, None
        missing = [key for key in ("project_id", "client_email", "private_key")
                   if not account.get(key)]
        if missing:
            raise ValueError(f"champs manquants : {', '.join(missing)}")
        key = serialization.load_pem_private_key(
            account["private_key"].encode("utf-8"), password=None)
        _state["account"] = account
        _state["key"] = key
        _state["error"] = None
    except Exception as exc:
        _state["error"] = f"Compte de service Firebase invalide ({exc.__class__.__name__})."
        log.warning("Push FCM désactivé : %s", _state["error"])
    return _state["account"], _state["key"]


def status():
    account, _ = _account()
    return {"configured": account is not None,
            "reason": None if account else _state["error"]}


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _access_token(account, key):
    with _token_lock:
        if _token_cache["value"] and _token_cache["expires_at"] > time.time():
            return _token_cache["value"]
        now = int(time.time())
        header = {"alg": "RS256", "typ": "JWT"}
        claims = {
            "iss": account["client_email"],
            "scope": _SCOPE,
            "aud": account.get("token_uri") or _TOKEN_URI,
            "iat": now,
            "exp": now + 3600,
        }
        unsigned = (f"{_b64(json.dumps(header, separators=(',', ':')).encode())}."
                    f"{_b64(json.dumps(claims, separators=(',', ':')).encode())}")
        signature = key.sign(unsigned.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        assertion = f"{unsigned}.{_b64(signature)}"
        response = requests.post(claims["aud"], data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }, timeout=20)
        if response.status_code != 200:
            raise RuntimeError(f"OAuth HTTP {response.status_code}")
        data = response.json()
        token = data.get("access_token")
        if not token:
            raise RuntimeError("OAuth sans access_token")
        _token_cache["value"] = token
        _token_cache["expires_at"] = time.time() + max(60, int(data.get("expires_in", 3600)) - 60)
        return token


def _has_app_context():
    try:
        from flask import has_app_context
        return has_app_context()
    except Exception:
        return False


def _active_devices(user_id=None):
    from models import PushDevice

    query = PushDevice.query
    if user_id is not None:
        query = query.filter_by(user_id=user_id)
    # Les anciens jetons UUID (repli sans FCM) ne peuvent pas recevoir de push.
    return [device for device in query.all() if len(device.token or "") > 80]


def _preference_key(channel):
    return _CHANNEL_PREFERENCES.get(str(channel or "").strip().lower(), "announcements")


def _disabled_user_ids(user_ids, channel):
    from models import PushPreference

    preference = _preference_key(channel)
    if not user_ids:
        return set()
    rows = PushPreference.query.filter(PushPreference.user_id.in_(set(user_ids))).all()
    return {row.user_id for row in rows if not getattr(row, preference, True)}


def _preferred_devices(user_id=None, channel="general"):
    devices = _active_devices(user_id)
    # La préférence compte même sans appareil enregistré : le résultat renvoyé
    # doit pouvoir dire qu'une alerte a été volontairement coupée.
    subject_ids = {device.user_id for device in devices}
    if user_id is not None:
        subject_ids.add(user_id)
    disabled = _disabled_user_ids(subject_ids, channel)
    return [device for device in devices if device.user_id not in disabled], bool(disabled)


def _base_result(tokens=0, reason=None):
    account, _ = _account()
    return {
        "configured": account is not None,
        "attempted": tokens,
        "sent": 0,
        "failed": 0,
        "removed": 0,
        "errors": [],
        "reason": reason if account else _state["error"],
    }


def send_push_to_user(user_id, title, body, **kwargs):
    devices, disabled = _preferred_devices(user_id, kwargs.get("channel", "general"))
    if not devices:
        result = _base_result(reason="Alerte désactivée pour cette catégorie." if disabled else None)
        result["suppressed"] = disabled
        return result
    return send_push([device.token for device in devices], title, body,
                     kind="user", user_id=user_id, **kwargs)


def send_push_to_all(title, body, **kwargs):
    devices, _ = _preferred_devices(None, kwargs.get("channel", "general"))
    return send_push([device.token for device in devices], title, body,
                     kind="global", **kwargs)


def send_push_to_all_async(title, body, **kwargs):
    """Répond immédiatement : l'annonce globale part dans un thread applicatif."""
    try:
        from flask import current_app
        app = current_app._get_current_object()
    except Exception:
        return send_push_to_all(title, body, **kwargs)

    def run():
        with app.app_context():
            try:
                send_push_to_all(title, body, **kwargs)
            except Exception:
                log.exception("Envoi push global asynchrone échoué")
            finally:
                try:
                    from models import db
                    db.session.remove()
                except Exception:
                    pass

    threading.Thread(target=run, daemon=True, name="fcm-broadcast").start()
    return {"queued": True, "configured": status()["configured"]}


def _send_one(access_token, project_id, token, payload):
    try:
        response = requests.post(
            _FCM_URL.format(project_id=project_id),
            headers={"Authorization": f"Bearer {access_token}"},
            json={"message": {
                "token": token,
                "data": payload,
                "android": {"priority": "high", "ttl": "2419200s"},
            }},
            timeout=20)
    except requests.RequestException:
        return False, "NETWORK"
    if response.status_code == 200:
        return True, None
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    return False, str(error.get("status") or f"HTTP {response.status_code}")


def _remove_dead_tokens(tokens):
    if not tokens or not _has_app_context():
        return 0
    try:
        from models import PushDevice, db

        removed = PushDevice.query.filter(PushDevice.token.in_(list(tokens))).delete(
            synchronize_session=False)
        db.session.commit()
        return removed or 0
    except Exception:
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass
        log.warning("Nettoyage des jetons FCM impossible.", exc_info=False)
        return 0


def _record_delivery(kind, user_id, title, route, channel, dedupe_key, result, removed):
    if not _has_app_context():
        return
    try:
        from models import PushDeliveryLog, db

        db.session.add(PushDeliveryLog(
            kind=kind or "push",
            user_id=user_id,
            title=str(title or "")[:200],
            route=str(route or "")[:80],
            channel=str(channel or "")[:40],
            dedupe_key=str(dedupe_key or "")[:160] or None,
            attempted=result["attempted"],
            sent=result["sent"],
            failed=result["failed"],
            removed_tokens=removed,
            errors=(", ".join(result["errors"]) or None) if result["errors"] else None,
            reason=(result.get("reason") or None),
        ))
        db.session.commit()
    except Exception:
        try:
            from models import db
            db.session.rollback()
        except Exception:
            pass
        log.warning("Journal des envois push indisponible.", exc_info=False)


def send_push(tokens, title, body, route="notifications", channel="general",
              message_id="", dedupe_key="", data=None, kind="push", user_id=None,
              notification_id=None):
    """Envoie un message data-only afin que l'app contrôle l'affichage et le clic."""
    account, key = _account()
    unique_tokens = []
    seen = set()
    for token in tokens or []:
        value = str(token or "").strip()
        if value and value not in seen:
            seen.add(value)
            unique_tokens.append(value)
    result = _base_result(len(unique_tokens))
    result["dedupe_key"] = str(dedupe_key or "")
    if not account or not unique_tokens:
        return result

    try:
        access_token = _access_token(account, key)
    except Exception as exc:
        result.update(failed=len(unique_tokens), errors=[exc.__class__.__name__],
                      reason="Authentification Firebase impossible.")
        log.warning("Push FCM : authentification impossible (%s)", exc.__class__.__name__)
        _record_delivery(kind, user_id, title, route, channel, dedupe_key, result, 0)
        return result

    payload = {
        "title": str(title or "ORACXPRED")[:200],
        "body": str(body or "")[:1000],
        "route": str(route or "notifications")[:80],
        "channel": str(channel or "general")[:40],
    }
    if message_id:
        payload["id"] = str(message_id)[:120]
    if dedupe_key:
        payload["dedupe_key"] = str(dedupe_key)[:160]
    if notification_id:
        # Identifiant du message stocké : le tap ouvre la fiche exacte.
        payload["notification_id"] = str(notification_id)[:32]
    for key_name, value in (data or {}).items():
        payload[str(key_name)[:80]] = str(value)[:1000]

    errors = set()
    dead_tokens = set()
    with ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(unique_tokens))) as pool:
        results = pool.map(
            lambda token: (token, _send_one(
                access_token, account["project_id"], token, payload)),
            unique_tokens)
        for token, (success, error) in results:
            if success:
                result["sent"] += 1
            else:
                result["failed"] += 1
                if error:
                    errors.add(error)
                if error in _DEAD_TOKEN_ERRORS:
                    dead_tokens.add(token)
    result["errors"] = sorted(errors)[:5]
    removed = _remove_dead_tokens(dead_tokens)
    result["removed"] = removed
    if result["failed"]:
        log.warning("Push FCM : %s envoyé(s), %s échec(s) %s",
                    result["sent"], result["failed"], result["errors"])
    _record_delivery(kind, user_id, title, route, channel, dedupe_key, result, removed)
    return result


def preferences_for_user(user_id):
    from models import PUSH_PREFERENCE_KEYS, PushPreference

    row = PushPreference.query.filter_by(user_id=user_id).first()
    if row is None:
        return {"stored": False, **{key: True for key in PUSH_PREFERENCE_KEYS}}
    return {"stored": True, **row.as_dict()}


def save_preferences(user_id, values):
    from models import PUSH_PREFERENCE_KEYS, PushPreference, db

    row = PushPreference.query.filter_by(user_id=user_id).first()
    if row is None:
        row = PushPreference(user_id=user_id)
        db.session.add(row)
    for key in PUSH_PREFERENCE_KEYS:
        if key not in values:
            continue
        value = values[key]
        setattr(row, key, value if isinstance(value, bool) else str(value).lower() in ("1", "true", "on", "yes"))
    db.session.commit()
    return {"stored": True, **row.as_dict()}


def stats(limit=10):
    from models import PUSH_PREFERENCE_KEYS, PushDeliveryLog, PushDevice, PushPreference, db
    from sqlalchemy import func

    now = datetime.utcnow()
    device_count = PushDevice.query.count()
    active_devices = PushDevice.query.filter(
        PushDevice.updated_at >= now - timedelta(days=30)).count()
    user_count = db.session.query(func.count(func.distinct(PushDevice.user_id))).scalar() or 0
    preference_rows = PushPreference.query.all()
    recent = PushDeliveryLog.query.order_by(
        PushDeliveryLog.created_at.desc(), PushDeliveryLog.id.desc()).limit(limit).all()
    failures = PushDeliveryLog.query.filter(PushDeliveryLog.failed > 0).order_by(
        PushDeliveryLog.created_at.desc(), PushDeliveryLog.id.desc()).limit(limit).all()
    last = recent[0] if recent else None
    return {
        "configured": status()["configured"],
        "reason": status()["reason"],
        "devices": device_count,
        "active_devices": active_devices,
        "device_users": user_count,
        "preference_users": len(preference_rows),
        "disabled": {
            key: sum(1 for row in preference_rows if not getattr(row, key, True))
            for key in PUSH_PREFERENCE_KEYS
        },
        "last_send": last.as_dict() if last else None,
        "recent": [row.as_dict() for row in recent],
        "failures": [row.as_dict() for row in failures],
    }


_UPDATE_EVENT_PREFIX = "app-update:"


def announce_app_update(version=None, version_code=None):
    """Annonce par push la version Android publiée aux appareils enregistrés.

    Une seule alerte par utilisateur et par version (ligne ``PushEvent``), pour
    qu'un redémarrage du serveur ne rejoue jamais l'annonce. Les appareils qui
    annoncent déjà une version au moins aussi récente sont ignorés. Le tout
    premier passage se contente de mémoriser la version en cours : elle est
    déjà installée et l'annoncer serait du bruit.
    """
    if not _has_app_context():
        return {"sent": 0, "reason": "Contexte d'application requis."}
    from sqlalchemy import func

    from app_version import ANDROID_APP_VERSION, ANDROID_APP_VERSION_CODE
    from models import Notification, PushEvent, db

    version = str(version or ANDROID_APP_VERSION)
    try:
        code = int(version_code if version_code is not None else ANDROID_APP_VERSION_CODE)
    except (TypeError, ValueError):
        code = ANDROID_APP_VERSION_CODE
    event_key = f"{_UPDATE_EVENT_PREFIX}{code}"
    try:
        # Ne jamais marquer l'annonce comme traitée si ce processus ne peut pas
        # envoyer de push : un service sans Firebase la consommerait pour tous.
        account, _ = _account()
        if account is None:
            return {"sent": 0, "version": version,
                    "reason": _state.get("error") or "Firebase n'est pas configuré."}
        # Une app antérieure à ce champ n'envoie pas sa version : code nul,
        # elle est donc bien à mettre à jour. On fige les jetons en chaînes :
        # le nettoyage des jetons morts expire les instances ORM en cours.
        outdated = [device for device in _active_devices()
                    if (device.app_version_code or 0) < code]
        tokens_by_user = {}
        for device in outdated:
            tokens_by_user.setdefault(device.user_id, []).append(device.token)
        user_ids = set(tokens_by_user)
        if not user_ids:
            return {"sent": 0, "version": version, "reason": "Tous les appareils sont à jour."}
        known = {row[0] for row in
                 db.session.query(PushEvent.user_id).filter(PushEvent.event_key == event_key).all()}
        earlier_release_announced = db.session.query(func.count(PushEvent.id)).filter(
            PushEvent.event_key.like(_UPDATE_EVENT_PREFIX + "%"),
            PushEvent.event_key != event_key,
        ).scalar()
        pending = sorted(user_ids - known)
        for user_id in pending:
            db.session.add(PushEvent(user_id=user_id, event_key=event_key))
        db.session.commit()
        if not earlier_release_announced:
            return {"sent": 0, "version": version, "seeded": len(pending)}
        disabled = _disabled_user_ids(user_ids, "update")
        sent = 0
        for user_id in pending:
            if user_id in disabled:
                continue
            tokens = list(tokens_by_user.get(user_id) or ())
            if not tokens:
                continue
            title = f"Mise à jour ORACXPRED {version}"
            message = "Une nouvelle version est prête. Touchez pour l'installer."
            notification = Notification(
                user_id=user_id, is_global=False, title=title, message=message,
                notification_type='update', priority='normal', display_duration=8000,
                is_read=False, created_by=user_id)
            db.session.add(notification)
            db.session.flush()
            result = send_push(
                tokens,
                title,
                message,
                route="update", channel="update", message_id=event_key,
                dedupe_key=event_key, kind="user", user_id=user_id,
                notification_id=notification.id)
            sent += int(result.get("sent") or 0)
        db.session.commit()
        return {"sent": sent, "version": version, "users": len(pending)}
    except Exception:
        db.session.rollback()
        log.warning("Annonce de la version Android impossible.", exc_info=True)
        return {"sent": 0, "version": version, "reason": "Envoi impossible."}
