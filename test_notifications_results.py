"""Tests des alertes de résultats de matchs suivis (serveur)."""

import datetime as dt
import json
import unittest
from unittest import mock

from flask import Flask

from models import (db, PushEvent, PushPreference, Notification, TrackingMatchResult,
                    User, UserMatchFollow)
import push_notifications
import tracking_service
from tracking_service import _settle_saved_rows, notify_match_results


class MatchResultAlertsCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_user(self, username):
        user = User(username=username, email=f"{username}@example.com", password="x")
        db.session.add(user)
        db.session.commit()
        return user

    def follow(self, user, match_id="766694859", league="FC 26. Ligue des champions"):
        db.session.add(UserMatchFollow(user_id=user.id, match_id=match_id,
                                       home="Arsenal", away="Lyon", league=league,
                                       kickoff=self.now - dt.timedelta(minutes=40)))
        db.session.commit()

    def finished_result(self, match_id="766694859", observed_minutes_ago=5, score=(2, 1)):
        db.session.add(TrackingMatchResult(
            match_id=match_id, home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions",
            kickoff=self.now - dt.timedelta(minutes=40),
            home_score=score[0], away_score=score[1], finished=True,
            finish_marker=json.dumps(["F=True"]),
            finish_observed_at=self.now - dt.timedelta(minutes=observed_minutes_ago),
            last_seen_at=self.now - dt.timedelta(minutes=observed_minutes_ago)))
        db.session.commit()

    def test_follower_gets_inbox_alert_and_push(self):
        user = self.make_user("alice")
        self.follow(user)
        self.finished_result()

        pushes = []
        _settle_saved_rows([], pushes)
        db.session.commit()

        self.assertEqual(len(pushes), 1)
        self.assertEqual(pushes[0]["user_id"], user.id)
        self.assertEqual(pushes[0]["dedupe_key"], "match:766694859:2-1")
        self.assertIn("2–1", pushes[0]["title"])

        stored = Notification.query.filter_by(user_id=user.id,
                                              notification_type="match_result").one()
        self.assertIn("Match terminé", stored.title)
        self.assertEqual(PushEvent.query.filter_by(user_id=user.id).count(), 1)

        # Un second passage ne crée ni seconde ligne ni second push.
        again = []
        _settle_saved_rows([], again)
        db.session.commit()
        self.assertEqual(again, [])
        self.assertEqual(Notification.query.filter_by(user_id=user.id,
                                                      notification_type="match_result").count(), 1)
        self.assertEqual(PushEvent.query.filter_by(user_id=user.id).count(), 1)

    def test_non_followers_are_not_alerted(self):
        alice = self.make_user("alice")
        bob = self.make_user("bob")
        self.follow(alice)
        self.finished_result()

        pushes = []
        _settle_saved_rows([], pushes)
        db.session.commit()

        self.assertEqual([item["user_id"] for item in pushes], [alice.id])
        self.assertEqual(Notification.query.filter_by(user_id=bob.id).count(), 0)

    def test_old_results_are_not_replayed(self):
        user = self.make_user("alice")
        self.follow(user)
        self.finished_result(observed_minutes_ago=7 * 60)

        pushes = []
        _settle_saved_rows([], pushes)
        db.session.commit()
        self.assertEqual(pushes, [])
        self.assertEqual(PushEvent.query.filter_by(user_id=user.id).count(), 0)

    def test_unproven_match_is_not_alerted(self):
        user = self.make_user("alice")
        self.follow(user)
        db.session.add(TrackingMatchResult(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions",
            kickoff=self.now - dt.timedelta(minutes=30),
            home_score=1, away_score=1, finished=False,
            last_seen_at=self.now - dt.timedelta(minutes=2)))
        db.session.commit()

        pushes = []
        _settle_saved_rows([], pushes)
        db.session.commit()
        self.assertEqual(pushes, [])

    def test_push_uses_match_channel_after_commit(self):
        user = self.make_user("alice")
        self.follow(user)
        self.finished_result()

        with mock.patch("push_notifications.send_push_to_user",
                        return_value={"sent": 1}) as send:
            pushes = []
            _settle_saved_rows([], pushes)
            db.session.commit()
            self.assertEqual(send.call_count, 0)
            notify_match_results(pushes)

        kwargs = send.call_args.kwargs
        self.assertEqual(kwargs["route"], "tracking")
        self.assertEqual(kwargs["channel"], "match")
        self.assertEqual(kwargs["dedupe_key"], "match:766694859:2-1")
        self.assertEqual(kwargs["message_id"], "match-766694859-2-1")
        # Le push porte l'identifiant du message stocké : le tap ouvre sa fiche.
        stored = Notification.query.filter_by(user_id=user.id,
                                              notification_type="match_result").one()
        self.assertEqual(kwargs["notification_id"], stored.id)

    def test_sync_paths_forward_alerts_after_commit(self):
        user = self.make_user("alice")
        self.follow(user)
        self.finished_result()

        with mock.patch("tracking_service.notify_match_results") as notify:
            tracking_service.refresh_saved_results([])
        self.assertEqual(len(notify.call_args.args[0]), 1)
        self.assertEqual(notify.call_args.args[0][0]["user_id"], user.id)

        db.session.add(PushEvent(user_id=user.id, event_key="other:event"))
        db.session.commit()
        with mock.patch("tracking_service.notify_match_results") as notify:
            tracking_service.sync_tracking([], None)
        # Déjà alerté par le premier passage : rien n'est renvoyé.
        self.assertEqual(notify.call_args.args[0], [])

    def test_match_preference_is_stored_and_can_be_disabled(self):
        user = self.make_user("alice")
        preferences = push_notifications.preferences_for_user(user.id)
        self.assertTrue(preferences["match_results"])

        saved = push_notifications.save_preferences(user.id, {"match_results": False})
        self.assertFalse(saved["match_results"])
        self.assertFalse(push_notifications.preferences_for_user(user.id)["match_results"])
        self.assertFalse(PushPreference.query.filter_by(user_id=user.id).one().match_results)

    def test_disabled_preference_suppresses_the_result_push(self):
        user = self.make_user("alice")
        self.follow(user)
        self.finished_result()
        db.session.add(PushPreference(user_id=user.id, match_results=False,
                                      coupon_results=True, credits=True, analyses=True,
                                      kickoffs=True, announcements=True))
        db.session.commit()

        result = push_notifications.send_push_to_user(
            user.id, "Match terminé", "2–1", channel="match")
        self.assertEqual(result["sent"], 0)
        self.assertTrue(result["suppressed"])
        self.assertEqual(push_notifications._CHANNEL_PREFERENCES["match"], "match_results")


if __name__ == "__main__":
    unittest.main()
