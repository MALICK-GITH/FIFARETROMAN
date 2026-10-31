"""Tests de la cadence de capture accélérée autour des fins de matchs suivis."""

import datetime as dt
import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

from flask import Flask

from models import (db, TrackingMatchResult, TrackedPrediction, UserMatchFollow)
from tracking_service import fast_poll_candidates

import cron_routes


class _TrackingDbMixin:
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

    def make_pick(self, kickoff, status="pending", match_id="m1"):
        pick = TrackedPrediction(
            match_id=match_id, home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=kickoff,
            market="1X2", market_key="1x2", selection="Arsenal", side="HOME",
            probability=0.55, fair_odds=1.81, book_odds=1.75,
            engine="consensus-v1", source="coupon", status=status)
        db.session.add(pick)
        db.session.commit()
        return pick

    def make_result(self, kickoff, last_seen, marker=None, match_id="m1"):
        row = TrackingMatchResult(
            match_id=match_id, home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=kickoff,
            home_score=1, away_score=0, finished=bool(marker),
            finish_marker=marker, last_seen_at=last_seen)
        db.session.add(row)
        db.session.commit()
        return row

    def make_follow(self, kickoff, match_id="m2"):
        follow = UserMatchFollow(
            user_id=7, match_id=match_id, home="PSG", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=kickoff)
        db.session.add(follow)
        db.session.commit()
        return follow


class FastPollCase(_TrackingDbMixin, unittest.TestCase):
    def test_open_pick_near_its_end_is_a_candidate(self):
        self.make_pick(self.now - dt.timedelta(minutes=5))
        self.assertEqual(fast_poll_candidates(self.now), ["m1"])

    def test_upcoming_pick_is_not_a_candidate(self):
        self.make_pick(self.now + dt.timedelta(minutes=3))
        self.assertEqual(fast_poll_candidates(self.now), [])

    def test_finished_match_is_not_a_candidate(self):
        self.make_pick(self.now - dt.timedelta(minutes=5))
        self.make_result(self.now - dt.timedelta(minutes=5), self.now,
                         marker='["F=True"]')
        self.assertEqual(fast_poll_candidates(self.now), [])

    def test_watched_follow_is_a_candidate(self):
        self.make_follow(self.now - dt.timedelta(minutes=4))
        self.assertEqual(fast_poll_candidates(self.now), ["m2"])

    def test_old_pick_without_recent_visibility_is_ignored(self):
        self.make_pick(self.now - dt.timedelta(minutes=45))
        self.make_result(self.now - dt.timedelta(minutes=45),
                         self.now - dt.timedelta(minutes=30))
        self.assertEqual(fast_poll_candidates(self.now), [])

    def test_old_match_still_visible_is_a_candidate(self):
        self.make_pick(self.now - dt.timedelta(minutes=20))
        self.make_result(self.now - dt.timedelta(minutes=20),
                         self.now - dt.timedelta(minutes=1))
        self.assertEqual(fast_poll_candidates(self.now), ["m1"])

    def test_closed_pick_is_ignored(self):
        self.make_pick(self.now - dt.timedelta(minutes=5), status="won")
        self.assertEqual(fast_poll_candidates(self.now), [])

    def test_pick_without_kickoff_is_ignored(self):
        self.make_pick(None)
        self.assertEqual(fast_poll_candidates(self.now), [])


class FastPollEndpointCase(_TrackingDbMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        cron_routes.CRON_SECRET_KEY = "test-secret-" + "x" * 32
        with redirect_stdout(io.StringIO()):
            cron_routes.register_cron_routes(self.app)
        self.client = self.app.test_client()
        self.headers = {"X-Cron-Secret": cron_routes.CRON_SECRET_KEY}

    def test_without_candidate_the_feed_is_not_called(self):
        with mock.patch.object(cron_routes, "_fetch_feed_matches") as fetch:
            response = self.client.get("/cron/fast-results", headers=self.headers)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["accelerated"])
        fetch.assert_not_called()

    def test_with_candidate_the_results_are_refreshed_once(self):
        self.make_pick(self.now - dt.timedelta(minutes=5))
        with mock.patch.object(cron_routes, "_fetch_feed_matches",
                               return_value=[{"I": "m1"}]):
            with mock.patch.object(cron_routes, "refresh_saved_results",
                                   return_value={"settled": 1, "reconciled": 1}) as refresh:
                response = self.client.get("/cron/fast-results", headers=self.headers)

        payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(payload["accelerated"])
        self.assertEqual(payload["predictions_settled"], 1)
        refresh.assert_called_once()


if __name__ == "__main__":
    unittest.main()
