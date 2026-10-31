"""Tests de l'annonce push d'une nouvelle version Android (serveur)."""

import unittest
from unittest import mock

from flask import Flask

from models import db, PushDevice, PushEvent, PushPreference, User
import push_notifications


class AppUpdateAnnouncementCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_device(self, username, token_char="A", app_version_code=None):
        user = User(username=username, email=f"{username}@example.com", password="x")
        db.session.add(user)
        db.session.commit()
        db.session.add(PushDevice(user_id=user.id, token="fcm-" + token_char * 100,
                                  platform="android", app_version_code=app_version_code))
        db.session.commit()
        return user

    def test_first_run_records_version_without_push(self):
        self.make_device("alice")
        with mock.patch.object(push_notifications, "send_push") as send:
            result = push_notifications.announce_app_update("1.5.18", 28)
        send.assert_not_called()
        self.assertEqual(result["seeded"], 1)
        self.assertEqual(PushEvent.query.filter_by(event_key="app-update:28").count(), 1)

    def test_new_version_notifies_every_device_user(self):
        alice = self.make_device("alice", "A")
        bob = self.make_device("bob", "B")
        push_notifications.announce_app_update("1.5.18", 28)
        with mock.patch.object(push_notifications, "send_push", return_value={"sent": 1}) as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        self.assertEqual(result, {"sent": 2, "version": "1.5.19", "users": 2})
        self.assertEqual(send.call_count, 2)
        notified = {call.kwargs["user_id"] for call in send.call_args_list}
        self.assertEqual(notified, {alice.id, bob.id})
        first = send.call_args_list[0]
        self.assertIn("1.5.19", first.args[1])
        self.assertEqual(first.kwargs["route"], "update")
        self.assertEqual(first.kwargs["channel"], "update")
        self.assertEqual(first.kwargs["dedupe_key"], "app-update:29")

    def test_same_version_is_never_announced_twice(self):
        self.make_device("alice")
        push_notifications.announce_app_update("1.5.18", 28)
        with mock.patch.object(push_notifications, "send_push", return_value={"sent": 1}):
            push_notifications.announce_app_update("1.5.19", 29)
        with mock.patch.object(push_notifications, "send_push") as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        send.assert_not_called()
        self.assertEqual(result["users"], 0)
        self.assertEqual(PushEvent.query.filter_by(event_key="app-update:29").count(), 1)

    def test_no_registered_device_does_nothing(self):
        with mock.patch.object(push_notifications, "send_push") as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        send.assert_not_called()
        self.assertEqual(result["sent"], 0)
        self.assertEqual(PushEvent.query.count(), 0)

    def test_disabled_announcements_skip_push_but_are_recorded(self):
        user = self.make_device("alice")
        push_notifications.announce_app_update("1.5.18", 28)
        db.session.add(PushPreference(user_id=user.id, announcements=False))
        db.session.commit()
        with mock.patch.object(push_notifications, "send_push") as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        send.assert_not_called()
        self.assertEqual(result["sent"], 0)
        self.assertEqual(PushEvent.query.filter_by(
            user_id=user.id, event_key="app-update:29").count(), 1)

    def test_up_to_date_device_is_not_notified(self):
        self.make_device("alice", "A", app_version_code=29)
        push_notifications.announce_app_update("1.5.18", 28)
        with mock.patch.object(push_notifications, "send_push") as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        send.assert_not_called()
        self.assertEqual(result["sent"], 0)
        self.assertEqual(PushEvent.query.filter_by(event_key="app-update:29").count(), 0)

    def test_only_outdated_tokens_receive_the_announcement(self):
        stale = self.make_device("alice", "A", app_version_code=28)
        current = self.make_device("bob", "B", app_version_code=29)
        db.session.add(PushDevice(user_id=stale.id, token="fcm-" + "C" * 100,
                                  platform="android", app_version_code=29))
        # Une version précédente a déjà été annoncée : on n'est plus au premier passage.
        db.session.add(PushEvent(user_id=stale.id, event_key="app-update:28"))
        db.session.commit()
        with mock.patch.object(push_notifications, "send_push", return_value={"sent": 1}) as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        self.assertEqual(result["users"], 1)
        self.assertEqual(result["sent"], 1)
        send.assert_called_once()
        tokens = send.call_args.args[0]
        self.assertEqual(tokens, ["fcm-" + "A" * 100])
        self.assertEqual(send.call_args.kwargs["user_id"], stale.id)
        self.assertFalse(PushEvent.query.filter_by(
            user_id=current.id, event_key="app-update:29").first())

    def test_unknown_app_version_is_treated_as_outdated(self):
        self.make_device("alice", "A", app_version_code=None)
        push_notifications.announce_app_update("1.5.18", 28)
        with mock.patch.object(push_notifications, "send_push", return_value={"sent": 1}) as send:
            result = push_notifications.announce_app_update("1.5.19", 29)
        self.assertEqual(result["sent"], 1)
        send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
