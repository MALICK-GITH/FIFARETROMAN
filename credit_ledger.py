"""Journal des crédits de prédiction : libellés, sens et solde après opération.

Ce module reste volontairement sans dépendance Flask ni SQLAlchemy : il est
partagé par l'API mobile, la page web des crédits et les tests hors base.
"""
import os

# Deux paliers avant l'épuisement : 2 puis 1. Le seuil reste réglable pour ne
# pas figer un comportement produit dans le code.
DEFAULT_LOW_CREDIT_THRESHOLD = 2

REASON_LABELS = {
    "prediction": "Analyse de match",
    "coupon": "Génération de coupon",
    "admin_grant": "Crédits ajoutés",
    "admin_custom_grant": "Offre personnalisée",
    "admin_revoke": "Crédits retirés",
}


def low_credit_threshold():
    """Seuil d'alerte, 2 par défaut, borné à une valeur exploitable."""
    raw = (os.getenv("CREDITS_LOW_THRESHOLD", "") or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_LOW_CREDIT_THRESHOLD
    return max(0, min(20, value))


def reason_label(reason):
    """Libellé français stable, même pour un motif inconnu ou vide."""
    key = (reason or "").strip()
    if not key:
        return "Opération sur le solde"
    if key in REASON_LABELS:
        return REASON_LABELS[key]
    if key.startswith("promo"):
        return "Bonus promotionnel"
    if key.startswith("admin"):
        return "Action administrateur"
    return key.replace("_", " ").strip().capitalize()


def direction_for(amount):
    """Un débit est négatif, un crédit positif, un ajustement nul est neutre."""
    try:
        value = int(amount)
    except (TypeError, ValueError):
        return "neutral"
    if value < 0:
        return "debit"
    if value > 0:
        return "credit"
    return "neutral"


def low_credit_state(balance, threshold=None):
    """État d'alerte pour un solde donné, sans effet de bord."""
    limit = low_credit_threshold() if threshold is None else max(0, int(threshold))
    try:
        value = max(0, int(balance))
    except (TypeError, ValueError):
        value = 0
    return {
        "balance": value,
        "threshold": limit,
        "low": value <= limit,
        "exhausted": value <= 0,
    }


def balances_after(amounts, available, newer_total=0):
    """Solde après chaque opération, la plus récente en premier.

    ``available`` est le solde courant. ``newer_total`` couvre les opérations
    plus récentes que la première ligne fournie : il rend le calcul correct
    même quand on ne demande qu'une page d'historique.
    """
    try:
        running = int(available) - int(newer_total or 0)
    except (TypeError, ValueError):
        running = 0
    balances = []
    for amount in amounts:
        balances.append(max(0, running))
        try:
            running -= int(amount)
        except (TypeError, ValueError):
            continue
    return balances


def serialize_transaction(row, balance_after):
    """Représentation JSON commune au web et à l'application mobile."""
    amount = int(row.amount or 0)
    return {
        "id": row.id,
        "amount": amount,
        "direction": direction_for(amount),
        "reason": row.reason,
        "reason_label": reason_label(row.reason),
        "match_id": row.match_id,
        "balance_after": max(0, int(balance_after)),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
