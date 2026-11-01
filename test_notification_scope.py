"""Portée des annonces globales : pas de doublons ni de retour dans le passé."""

import datetime as dt
import unittest
from unittest import mock

from flask import Flask

from admin_routes import admin_bp
from api_routes import api_bp
from models import db, Notification, NotificationRead, User
from user_routes import user_bp


class NotificationScopeCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            SECRET_KEY="test-secret",
        )
        db.init_app(self.app)
        self.app.register_blueprint(api_bp)
        self.app.register_blueprint(admin_bp)
        self.app.register_blueprint(user_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        now = dt.datetime.utcnow()
        self.admin = User(username="root", email="root@example.com", password="x",
                          is_admin=True, created_at=now - dt.timedelta(days=30))
        self.old_user = User(username="ancien", email="old@example.com", password="x",
                             created_at=now - dt.timedelta(days=10))
        self.new_user = User(username="nouveau", email="new@example.com", password="x",
                             created_at=now)
        db.session.add_all([self.admin, self.old_user, self.new_user])
        db.session.commit()
        self.old_announcement = Notification(
            user_id=None, is_global=True, title="Ancienne annonce",
            message="Publiée avant l'inscription", notification_type="info",
            created_by=self.admin.id, created_at=now - dt.timedelta(days=5))
        self.recent_announcement = Notification(
            user_id=None, is_global=True, title="Annonce récente",
            message="Publiée après l'inscription", notification_type="info",
            created_by=self.admin.id, created_at=now + dt.timedelta(seconds=1))
        db.session.add_all([self.old_announcement, self.recent_announcement])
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

    def inbox_ids(self, user):
        response = self.client_for(user).get("/api/notifications/inbox")
        self.assertEqual(response.status_code, 200)
        return [row["id"] for row in response.get_json()["notifications"]]

    def test_new_account_never_sees_announcements_published_before_it(self):
        ids = self.inbox_ids(self.new_user)
        self.assertNotIn(self.old_announcement.id, ids)
        self.assertIn(self.recent_announcement.id, ids)

    def test_existing_account_still_sees_old_and_recent_announcements(self):
        ids = self.inbox_ids(self.old_user)
        self.assertIn(self.old_announcement.id, ids)
        self.assertIn(self.recent_announcement.id, ids)

    def test_legacy_per_account_announcements_stay_private(self):
        now = dt.datetime.utcnow()
        peer = User(username="voisin", email="peer@example.com", password="x",
                    created_at=now - dt.timedelta(days=10))
        db.session.add(peer)
        db.session.flush()
        own_copy = Notification(user_id=self.old_user.id, is_global=True,
                                title="Ancienne annonce", message="Copie du compte",
                                notification_type="info", created_by=self.admin.id,
                                created_at=now - dt.timedelta(days=5))
        peer_copy = Notification(user_id=peer.id, is_global=True,
                                 title="Ancienne annonce", message="Copie du voisin",
                                 notification_type="info", created_by=self.admin.id,
                                 created_at=now - dt.timedelta(days=5))
        db.session.add_all([own_copy, peer_copy])
        db.session.commit()

        old_ids = self.inbox_ids(self.old_user)
        self.assertIn(own_copy.id, old_ids)
        self.assertNotIn(peer_copy.id, old_ids)
        self.assertNotIn(peer_copy.id, self.inbox_ids(self.new_user))

    def test_targeted_notification_is_not_hidden_for_its_owner(self):
        targeted = Notification(user_id=self.new_user.id, is_global=False,
                                title="Crédits", message="Votre solde a changé",
                                notification_type="credits",
                                created_by=self.admin.id,
                                created_at=self.old_announcement.created_at)
        db.session.add(targeted)
        db.session.commit()
        ids = self.inbox_ids(self.new_user)
        self.assertIn(targeted.id, ids)

    def test_old_announcement_cannot_be_opened_by_new_account(self):
        client = self.client_for(self.new_user)
        self.assertEqual(client.get(
            f"/api/notifications/{self.old_announcement.id}").status_code, 403)
        self.assertEqual(client.post(
            f"/api/notifications/{self.old_announcement.id}/read").status_code, 403)

    def test_web_notifications_hide_old_announcements(self):
        response = self.client_for(self.new_user).get("/notifications")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.get_json()["notifications"]]
        self.assertNotIn(self.old_announcement.id, ids)
        self.assertIn(self.recent_announcement.id, ids)

    def test_admin_global_announcement_is_stored_once(self):
        with mock.patch("push_notifications.send_push_to_all_async") as push:
            response = self.client_for(self.admin).post(
                "/admin/notification/create",
                json={"title": "Nouvelle annonce", "message": "Un seul message",
                      "is_global": True})
        self.assertEqual(response.status_code, 200)
        push.assert_called_once()
        stored = Notification.query.filter_by(title="Nouvelle annonce").all()
        self.assertEqual(len(stored), 1)
        self.assertIsNone(stored[0].user_id)
        self.assertTrue(stored[0].is_global)

    def test_announcement_created_after_registration_reaches_every_account(self):
        with mock.patch("push_notifications.send_push_to_all_async"):
            self.client_for(self.admin).post(
                "/admin/notification/create",
                json={"title": "Après inscription", "message": "Message",
                      "is_global": True})
        stored = Notification.query.filter_by(title="Après inscription").one()
        for user in (self.old_user, self.new_user):
            self.assertIn(stored.id, self.inbox_ids(user))

    def test_read_all_only_marks_announcements_visible_to_the_account(self):
        self.client_for(self.new_user).post("/api/notifications/read-all")
        marked = {row.notification_id for row in NotificationRead.query.filter_by(
            user_id=self.new_user.id).all()}
        self.assertIn(self.recent_announcement.id, marked)
        self.assertNotIn(self.old_announcement.id, marked)

    def test_web_mark_all_read_covers_targeted_and_recent_announcements(self):
        targeted = Notification(user_id=self.new_user.id, is_global=False,
                                title="Ciblée", message="Un seul compte",
                                notification_type="info",
                                created_by=self.admin.id)
        db.session.add(targeted)
        db.session.commit()
        client = self.client_for(self.new_user)
        response = client.post("/notifications/read-all")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        self.assertTrue(Notification.query.get(targeted.id).is_read)
        marked = {row.notification_id for row in NotificationRead.query.filter_by(
            user_id=self.new_user.id).all()}
        self.assertIn(self.recent_announcement.id, marked)
        self.assertNotIn(self.old_announcement.id, marked)
        self.assertEqual(client.get("/notifications").get_json()["unread_count"], 0)

    def test_admin_page_offers_global_and_targeted_delivery(self):
        response = self.client_for(self.admin).get("/admin/notifications")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('id="global"', page)
        self.assertIn('id="user"', page)
        self.assertIn("ancien · #%d" % self.old_user.id, page)
        self.assertIn("nouveau · #%d" % self.new_user.id, page)

    def test_admin_can_target_a_single_account(self):
        with mock.patch("push_notifications.send_push_to_user") as push:
            response = self.client_for(self.admin).post(
                "/admin/notification/create",
                json={"title": "Message privé", "message": "Pour un seul compte",
                      "is_global": False, "user_id": self.old_user.id,
                      "type": "credits"})
        self.assertEqual(response.status_code, 200)
        stored = Notification.query.filter_by(title="Message privé").one()
        self.assertEqual(stored.user_id, self.old_user.id)
        self.assertFalse(stored.is_global)
        self.assertIn(stored.id, self.inbox_ids(self.old_user))
        self.assertNotIn(stored.id, self.inbox_ids(self.new_user))
        push.assert_called_once()
        self.assertEqual(push.call_args.args[0], self.old_user.id)

    def test_targeted_notification_requires_an_known_account(self):
        client = self.client_for(self.admin)
        missing = client.post("/admin/notification/create",
                              json={"title": "Sans compte", "message": "Texte",
                                    "is_global": False})
        self.assertEqual(missing.status_code, 400)
        unknown = client.post("/admin/notification/create",
                              json={"title": "Compte inconnu", "message": "Texte",
                                    "is_global": False, "user_id": 999999})
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(Notification.query.filter(
            Notification.title.in_(["Sans compte", "Compte inconnu"])).count(), 0)


if __name__ == "__main__":
    unittest.main()
