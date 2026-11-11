"""Tests de la boîte de réception et de l'ouverture d'un message précis."""

import datetime as dt
import unittest
from unittest import mock

from flask import Flask

from api_routes import api_bp, _notification_category
from models import db, Notification, User
import push_notifications


class NotificationMessagesCase(unittest.TestCase):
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
        self.other = User(username="bob", email="bob@example.com", password="x")
        db.session.add_all([self.user, self.other])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def message(self, user=None, **overrides):
        values = {
            "user_id": (user or self.user).id,
            "is_global": False,
            "title": "Match terminé · Arsenal 2–1 Lyon",
            "message": "FC 26. Score final 2–1.",
            "notification_type": "match_result",
            "priority": "normal",
            "is_read": False,
            "created_by": (user or self.user).id,
        }
        values.update(overrides)
        row = Notification(**values)
        db.session.add(row)
        db.session.commit()
        return row

    def client_for(self, user):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user.id
        return client

    def test_categories_are_stable(self):
        self.assertEqual(_notification_category(self.message(notification_type="match_result")), "match")
        self.assertEqual(_notification_category(self.message(notification_type="coupon_result")), "coupon")
        self.assertEqual(_notification_category(self.message(notification_type="credits")), "account")
        self.assertEqual(_notification_category(self.message(notification_type="update")), "update")
        self.assertEqual(_notification_category(self.message(is_global=True, notification_type="info")),
                         "announcement")

    def test_inbox_returns_newest_first_with_unread_count(self):
        older = self.message(title="Ancien message", created_at=dt.datetime(2026, 10, 30, 10, 0))
        newer = self.message(title="Nouveau message", created_at=dt.datetime(2026, 10, 31, 10, 0))
        self.message(user=self.other, title="Message d'un autre compte")

        response = self.client_for(self.user).get("/api/notifications/inbox")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["unread_count"], 2)
        self.assertEqual([row["id"] for row in payload["notifications"]],
                         [newer.id, older.id])
        self.assertEqual(payload["notifications"][0]["category"], "match")

    def test_badge_counts_beyond_the_returned_page(self):
        for index in range(6):
            self.message(title=f"Non lu {index}")
        self.message(title="Déjà lu", is_read=True)

        payload = self.client_for(self.user).get(
            "/api/notifications/inbox?limit=4").get_json()
        self.assertEqual(len(payload["notifications"]), 4)
        self.assertEqual(payload["unread_count"], 6)

        global_row = self.message(user_id=None, is_global=True, title="Annonce globale")
        self.assertEqual(self.client_for(self.user).get(
            "/api/notifications/inbox?limit=1").get_json()["unread_count"], 7)

        read = self.client_for(self.user).post(f"/api/notifications/{global_row.id}/read")
        self.assertEqual(read.status_code, 200)
        self.assertEqual(self.client_for(self.user).get(
            "/api/notifications/inbox?limit=1").get_json()["unread_count"], 6)

        # Ancienne copie d'annonce par compte : la lecture passe aussi par
        # NotificationRead, elle ne doit pas rester comptée.
        legacy = self.message(is_global=True, title="Ancienne annonce")
        self.assertEqual(self.client_for(self.user).get(
            "/api/notifications/inbox?limit=1").get_json()["unread_count"], 7)
        self.client_for(self.user).post(f"/api/notifications/{legacy.id}/read")
        self.assertEqual(self.client_for(self.user).get(
            "/api/notifications/inbox?limit=1").get_json()["unread_count"], 6)

    def test_events_can_return_the_newest_messages_first(self):
        older = self.message(title="Ancien", created_at=dt.datetime(2026, 10, 30, 10, 0))
        newer = self.message(title="Récent", created_at=dt.datetime(2026, 10, 31, 10, 0))

        descending = self.client_for(self.user).get(
            "/api/notifications/events?limit=100&order=desc").get_json()
        self.assertEqual(descending["order"], "desc")
        self.assertEqual([row["id"] for row in descending["events"]], [newer.id, older.id])

        default = self.client_for(self.user).get("/api/notifications/events").get_json()
        self.assertEqual(default["order"], "asc")
        self.assertEqual([row["id"] for row in default["events"]], [older.id, newer.id])

    def test_detail_returns_the_full_message(self):
        row = self.message(message="Ligne 1\nLigne 2")

        response = self.client_for(self.user).get(f"/api/notifications/{row.id}")
        self.assertEqual(response.status_code, 200)
        item = response.get_json()["notification"]
        self.assertEqual(item["id"], row.id)
        self.assertEqual(item["message"], "Ligne 1\nLigne 2")
        self.assertEqual(item["category"], "match")
        self.assertFalse(item["is_read"])

        read = self.client_for(self.user).post(f"/api/notifications/{row.id}/read")
        self.assertEqual(read.status_code, 200)
        again = self.client_for(self.user).get(f"/api/notifications/{row.id}").get_json()["notification"]
        self.assertTrue(again["is_read"])

    def test_detail_refuses_another_account(self):
        row = self.message()
        response = self.client_for(self.other).get(f"/api/notifications/{row.id}")
        self.assertEqual(response.status_code, 403)

    def test_expired_message_is_not_found(self):
        row = self.message(expires_at=dt.datetime.utcnow() - dt.timedelta(minutes=1))
        response = self.client_for(self.user).get(f"/api/notifications/{row.id}")
        self.assertEqual(response.status_code, 404)

    def test_unknown_message_is_not_found(self):
        response = self.client_for(self.user).get("/api/notifications/999999")
        self.assertEqual(response.status_code, 404)

    def test_push_payload_carries_the_message_id(self):
        captured = {}

        def fake_send(access_token, project_id, token, payload):
            captured.update(payload)
            return True, None

        with mock.patch.object(push_notifications, "_account", return_value=({"project_id": "p"}, None)), \
                mock.patch.object(push_notifications, "_access_token", return_value="token"), \
                mock.patch.object(push_notifications, "_send_one", side_effect=fake_send):
            result = push_notifications.send_push(
                ["device-token"], "Titre", "Corps", route="tracking", channel="match",
                notification_id=42)

        self.assertEqual(result["sent"], 1)
        self.assertEqual(captured["notification_id"], "42")
        self.assertEqual(captured["route"], "tracking")


if __name__ == "__main__":
    unittest.main()
