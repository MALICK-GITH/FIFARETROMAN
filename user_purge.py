"""Suppression définitive d'un compte et de toutes ses données liées.

`DELETE FROM users` seul échoue sur la base Postgres de production : une
vingtaine de tables référencent `users.id` sans cascade et refusent la
suppression. On purge donc explicitement les enfants avant le parent, dans une
seule transaction, pour que l'opération soit tout ou rien.
"""

from sqlalchemy.exc import IntegrityError

from models import (
    db, AccessLog, Alert, AnomalyLog, BackupLog, CreditPredictionAccess,
    FreePredictionAccess, MatchArchive, Notification, NotificationRead,
    PendingCoupon, PersistentSession, Prediction, PredictionConsultation,
    PredictionCreditBalance, PredictionCreditTransaction, PredictionSchedule,
    PushDeliveryLog, PushDevice, PushEvent, PushPreference, SubscriptionPlan,
    SystemLog, TrackedPrediction, TrackingCoupon, UserMatchFollow,
    UserPredictionAccess, UserPresence, UserSubscription,
)


class UserPurgeError(RuntimeError):
    """La suppression n'a pas pu être menée à terme."""


def purge_user(user, fallback_admin_id=None):
    """Delete ``user`` and every row that references it; return row counts.

    ``fallback_admin_id`` receives the admin-owned rows that cannot be deleted
    (forfaits, planifications) so their creator reference stays valid.
    """
    user_id = user.id
    counts = {}

    def delete(query, label):
        counts[label] = counts.get(label, 0) + query.delete(synchronize_session=False)

    try:
        notification_ids = [row.id for row in db.session.query(Notification.id).filter(
            (Notification.user_id == user_id) | (Notification.created_by == user_id)).all()]
        delete(NotificationRead.query.filter(NotificationRead.user_id == user_id),
               "notification_reads")
        if notification_ids:
            delete(NotificationRead.query.filter(
                NotificationRead.notification_id.in_(notification_ids)), "notification_reads")
        delete(Notification.query.filter(
            (Notification.user_id == user_id) | (Notification.created_by == user_id)),
            "notifications")

        coupon_ids = [row.id for row in db.session.query(TrackingCoupon.id)
                      .filter(TrackingCoupon.user_id == user_id).all()]
        if coupon_ids:
            delete(TrackedPrediction.query.filter(
                TrackedPrediction.coupon_id.in_(coupon_ids)), "tracked_predictions")
        delete(TrackingCoupon.query.filter(TrackingCoupon.user_id == user_id), "tracking_coupons")

        delete(UserMatchFollow.query.filter(UserMatchFollow.user_id == user_id), "user_match_follows")
        delete(UserPresence.query.filter(UserPresence.user_id == user_id), "user_presence")
        delete(PushEvent.query.filter(PushEvent.user_id == user_id), "push_events")
        delete(PushDevice.query.filter(PushDevice.user_id == user_id), "push_devices")
        delete(PushPreference.query.filter(PushPreference.user_id == user_id), "push_preferences")
        delete(PushDeliveryLog.query.filter(PushDeliveryLog.user_id == user_id), "push_delivery_logs")
        delete(PersistentSession.query.filter(PersistentSession.user_id == user_id),
               "persistent_sessions")
        delete(PendingCoupon.query.filter(PendingCoupon.user_id == user_id), "pending_coupons")
        delete(AccessLog.query.filter(AccessLog.user_id == user_id), "access_logs")
        delete(UserPredictionAccess.query.filter(UserPredictionAccess.user_id == user_id),
               "user_prediction_access")
        delete(PredictionConsultation.query.filter(PredictionConsultation.user_id == user_id),
               "prediction_consultations")
        delete(FreePredictionAccess.query.filter(FreePredictionAccess.user_id == user_id),
               "free_prediction_access")
        delete(PredictionCreditBalance.query.filter(
            PredictionCreditBalance.user_id == user_id), "prediction_credit_balances")
        delete(PredictionCreditTransaction.query.filter(
            PredictionCreditTransaction.user_id == user_id), "prediction_credit_transactions")
        delete(CreditPredictionAccess.query.filter(CreditPredictionAccess.user_id == user_id),
               "credit_prediction_access")
        delete(UserSubscription.query.filter(UserSubscription.user_id == user_id),
               "user_subscriptions")
        delete(SystemLog.query.filter(SystemLog.user_id == user_id), "system_logs")

        # Références d'audit conservées mais détachées du compte supprimé.
        counts["system_logs_admin"] = db.session.query(SystemLog).filter(
            SystemLog.admin_id == user_id).update(
            {SystemLog.admin_id: None}, synchronize_session=False)
        counts["credit_transactions_admin"] = db.session.query(PredictionCreditTransaction).filter(
            PredictionCreditTransaction.admin_id == user_id).update(
            {PredictionCreditTransaction.admin_id: None}, synchronize_session=False)
        for column, label, model in (
            (Prediction.invalidated_by, "prediction_invalidated_by", Prediction),
            (Alert.acknowledged_by, "alert_acknowledged_by", Alert),
            (MatchArchive.archived_by, "match_archived_by", MatchArchive),
            (AnomalyLog.resolved_by, "anomaly_resolved_by", AnomalyLog),
            (BackupLog.created_by, "backup_created_by", BackupLog),
        ):
            counts[label] = db.session.query(model).filter(column == user_id).update(
                {column: None}, synchronize_session=False)

        # Colonnes NOT NULL créées par un administrateur : on les rattache à
        # l'admin qui effectue la suppression plutôt que de perdre l'objet.
        for model, label in ((SubscriptionPlan, "subscription_plans"),
                             (PredictionSchedule, "prediction_schedules")):
            owned = db.session.query(model).filter(model.created_by == user_id).count()
            if owned:
                if not fallback_admin_id:
                    raise UserPurgeError(
                        "Ce compte a créé des forfaits ou des planifications de prédiction : "
                        "rattachez-les à un autre administrateur avant de le supprimer.")
                counts[label] = db.session.query(model).filter(
                    model.created_by == user_id).update(
                    {model.created_by: fallback_admin_id}, synchronize_session=False)

        db.session.delete(user)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise UserPurgeError(
            "Des données liées à ce compte bloquent encore la suppression.") from exc
    except Exception:
        db.session.rollback()
        raise

    counts["total"] = sum(value for key, value in counts.items() if key != "total")
    return counts
