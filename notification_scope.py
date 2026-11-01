"""Portée des notifications visibles par un compte.

Une annonce globale ne concerne que les comptes déjà inscrits au moment de sa
publication : un compte créé après coup ne doit pas revoir les anciennes
annonces de la boîte de réception.
"""

from datetime import datetime

from sqlalchemy import and_, or_

from models import Notification


def _registration_cutoff(user):
    return user.created_at or datetime.min


def visible_notifications(user):
    """Notifications du compte et annonces publiées depuis son inscription.

    Les anciennes annonces ont été enregistrées une fois par compte avec
    ``user_id`` renseigné : on ne montre à chacun que sa propre copie, sinon
    tous les comptes voient les doublons des autres.
    """
    return Notification.query.filter(or_(
        Notification.user_id == user.id,
        and_(Notification.is_global == True,
             Notification.user_id.is_(None),
             Notification.created_at >= _registration_cutoff(user)),
    ))


def visible_announcements(user):
    """Annonces que le compte peut encore marquer comme lues."""
    return Notification.query.filter(
        Notification.is_global == True,
        or_(Notification.user_id.is_(None), Notification.user_id == user.id),
        Notification.created_at >= _registration_cutoff(user),
    )


def can_view(user, notification):
    if notification.user_id == user.id:
        return True
    if not notification.is_global or notification.user_id is not None:
        return False
    return (notification.created_at is None
            or notification.created_at >= _registration_cutoff(user))
