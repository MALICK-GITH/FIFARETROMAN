"""Tests de la suppression définitive d'un compte depuis l'administration.

La base de production applique les clés étrangères : chaque table liée doit être
vidée avant `DELETE FROM users`. SQLite les ignore par défaut, on les active donc
dans ces tests pour reproduire le comportement réel.
"""

import datetime as dt
import unittest

from flask import Flask
from sqlalchemy import event

from models import (
    db, AccessLog, CreditPredictionAccess, FreePredictionAccess, Notification,
    NotificationRead, PendingCoupon, PersistentSession,
    PredictionConsultation, PredictionCreditBalance,
    PredictionCreditTransaction, PushDeliveryLog, PushDevice, PushEvent,
    PushPreference, SystemLog, TrackingCoupon, User, UserMatchFollow,
    UserPresence,
)
from user_purge import purge_user


class UserPurgeCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()

        @event.listens_for(db.engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        db.create_all()
        self.admin = User(username="root", email="root@example.com", password="x",
                          is_admin=True)
        self.user = User(username="alice", email="alice@example.com", password="x")
        db.session.add_all([self.admin, self.user])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def _seed(self):
        user_id = self.user.id
        admin_id = self.admin.id
        notification = Notification(title="Annonce", message="Texte",
                                    created_by=admin_id, user_id=user_id)
        db.session.add(notification)
        db.session.flush()
        db.session.add_all([
            NotificationRead(notification_id=notification.id, user_id=user_id),
            AccessLog(user_id=user_id, action_type="view_prediction"),
            SystemLog(user_id=user_id, admin_id=user_id, action_type="login",
                      message="connexion"),
            UserPresence(user_id=user_id, platform="app"),
            PushEvent(user_id=user_id, event_key="result:42"),
            UserMatchFollow(user_id=user_id, match_id="42", home="A", away="B"),
            PushDevice(user_id=user_id, token="device-token"),
            PushPreference(user_id=user_id),
            PushDeliveryLog(user_id=user_id),
            PersistentSession(user_id=user_id, session_token="session-token",
                              expires_at=dt.datetime.utcnow() + dt.timedelta(days=30)),
            PendingCoupon(user_id=user_id, token="coupon-token", payload="{}"),
            PredictionConsultation(user_id=user_id, match_id="42"),
            FreePredictionAccess(user_id=user_id, match_id="42"),
            PredictionCreditBalance(user_id=user_id, credits=10),
            PredictionCreditTransaction(user_id=user_id, amount=10, reason="admin"),
            CreditPredictionAccess(user_id=user_id, match_id="42"),
            TrackingCoupon(code="ABC123", user_id=user_id),
        ])
        db.session.commit()

    def test_purge_removes_presence_and_every_linked_row(self):
        self._seed()

        counts = purge_user(self.user, fallback_admin_id=self.admin.id)

        self.assertIsNone(db.session.get(User, self.user.id))
        self.assertEqual(counts["user_presence"], 1)
        self.assertEqual(counts["push_events"], 1)
        for model in (UserPresence, PushEvent, UserMatchFollow, PushDevice,
                      PushPreference, PushDeliveryLog, PersistentSession,
                      PendingCoupon, PredictionConsultation,
                      FreePredictionAccess, PredictionCreditBalance,
                      PredictionCreditTransaction, CreditPredictionAccess,
                      TrackingCoupon, NotificationRead, Notification, AccessLog,
                      SystemLog):
            self.assertEqual(model.query.count(), 0, f"{model.__tablename__} non purgée")

    def test_purge_without_linked_rows(self):
        purge_user(self.user, fallback_admin_id=self.admin.id)
        self.assertIsNone(db.session.get(User, self.user.id))


if __name__ == "__main__":
    unittest.main()
