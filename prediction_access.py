"""Accès aux prédictions : essai gratuit par téléphone puis crédits prépayés."""

from models import db, CreditPredictionAccess, FreePredictionAccess, PredictionCreditBalance
from registration_guard import device_trial_owner


def prediction_access_for(user, match_id):
    """Applique l'essai unique par téléphone puis les crédits prépayés."""
    if not user:
        return "login"
    if not user.is_active:
        return "disabled"
    if user.is_admin:
        return "unlimited"
    trial = FreePredictionAccess.query.filter_by(user_id=user.id).first()
    if trial:
        if trial.match_id == str(match_id):
            return "same_trial"
    elif not device_trial_owner(user):
        return "trial"
    if CreditPredictionAccess.query.filter_by(user_id=user.id, match_id=str(match_id)).first():
        return "same_credit"
    balance = PredictionCreditBalance.query.filter_by(user_id=user.id).first()
    return "credit" if balance and balance.credits > 0 else "no_credits"


def record_free_prediction(user, match_id, commit=True):
    """Consomme l'essai après réception effective d'une analyse fournisseur.

    L'essai appartient au téléphone : un deuxième compte ne peut pas le reprendre.
    """
    if not user or user.is_admin:
        return True
    access = FreePredictionAccess.query.filter_by(user_id=user.id).first()
    if access:
        return access.match_id == str(match_id)
    device_key = getattr(user, "device_key", None)
    if device_key and FreePredictionAccess.query.filter_by(device_key=device_key).first():
        return False
    db.session.add(FreePredictionAccess(
        user_id=user.id, match_id=str(match_id), device_key=device_key))
    try:
        if commit:
            db.session.commit()
        return True
    except Exception:
        db.session.rollback()
        access = FreePredictionAccess.query.filter_by(user_id=user.id).first()
        return bool(access and access.match_id == str(match_id))
