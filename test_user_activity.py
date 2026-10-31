"""Tests de la dernière activité des comptes, visible par l'administrateur."""

import datetime as dt
import unittest

from flask import Flask

from api_routes import api_bp
from models import db, User
from oracxpred_utils import ACTIVITY_WRITE_INTERVAL, touch_user_activity


class UserActivityCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            SECRET_KEY="test-secret",
        )
        db.init_app(self.app)
        self.app.register_blueprint(api_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.user = User(username="alice", email="alice@example.com", password="x")
        self.admin = User(username="root", email="root@example.com", password="x",
                          is_admin=True)
        db.session.add_all([self.user, self.admin])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def client_for(self, user):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user.id
        return client

    def test_authenticated_call_records_activity(self):
        self.assertIsNone(self.user.last_seen_at)
        response = self.client_for(self.user).get("/api/account/summary")
        self.assertEqual(response.status_code, 200)
        db.session.refresh(self.user)
        self.assertIsNotNone(self.user.last_seen_at)

    def test_activity_is_not_rewritten_within_the_interval(self):
        self.user.last_seen_at = dt.datetime.utcnow() - dt.timedelta(minutes=10)
        db.session.commit()
        client = self.client_for(self.user)

        self.assertEqual(client.get("/api/account/summary").status_code, 200)
        db.session.refresh(self.user)
        first = self.user.last_seen_at
        self.assertIsNotNone(first)

        self.assertEqual(client.get("/api/account/summary").status_code, 200)
        db.session.refresh(self.user)
        self.assertEqual(self.user.last_seen_at, first)

    def test_helper_throttles_repeated_updates(self):
        previous = dt.datetime.utcnow() - ACTIVITY_WRITE_INTERVAL - dt.timedelta(minutes=1)
        self.user.last_seen_at = previous
        db.session.commit()

        self.assertTrue(touch_user_activity(self.user))
        db.session.refresh(self.user)
        updated = self.user.last_seen_at
        self.assertGreater(updated, previous)

        # Un second appel immédiat n'écrit rien de plus.
        self.assertFalse(touch_user_activity(self.user))
        db.session.refresh(self.user)
        self.assertEqual(self.user.last_seen_at, updated)

    def test_admin_list_exposes_login_and_activity(self):
        self.user.last_login_at = dt.datetime(2026, 10, 30, 18, 15)
        self.user.last_seen_at = dt.datetime(2026, 10, 31, 9, 5)
        db.session.commit()

        response = self.client_for(self.admin).get("/api/admin/users")
        self.assertEqual(response.status_code, 200)
        rows = response.get_json()["users"]
        row = next(item for item in rows if item["id"] == self.user.id)
        self.assertEqual(row["last_login_at"], "2026-10-30T18:15:00")
        self.assertEqual(row["last_seen_at"], "2026-10-31T09:05:00")
        self.assertTrue(row["is_active"])

    def test_disabled_account_never_records_activity(self):
        self.user.is_active = False
        db.session.commit()
        response = self.client_for(self.user).get("/api/account/summary")
        self.assertEqual(response.status_code, 401)
        db.session.refresh(self.user)
        self.assertIsNone(self.user.last_seen_at)


if __name__ == "__main__":
    unittest.main()
