"""Règlement à partir d'une photo de résultats figée, quand le flux a lâché le match."""

import datetime as dt
import unittest

from flask import Flask

from models import (db, TrackingCoupon, TrackingMatchObservation,
                    TrackingMatchResult, TrackedPrediction)
from tracking_service import (_promote_quiet_snapshots, _settle_saved_rows,
                              record_external_results)
from veritas.collector import FeedObservation


class QuietSnapshotCase(unittest.TestCase):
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

    def make_pick(self, status="pending"):
        coupon = TrackingCoupon(code="SH-SNAP0001", user_id=7, market="Automatique",
                                match_count=1, avg_probability=0.55, status="pending")
        db.session.add(coupon)
        db.session.flush()
        pick = TrackedPrediction(
            match_id="767036491", home="Paris Saint-Germain", away="Al Nassr",
            league="FC26. Penalty", kickoff=self.now - dt.timedelta(minutes=20),
            market="1X2", market_key="1x2", selection="Paris Saint-Germain", side="HOME",
            probability=0.59, fair_odds=1.69, book_odds=1.69,
            engine="consensus-v1", source="coupon", status=status,
            settled_at=self.now - dt.timedelta(minutes=8) if status == "unverifiable" else None,
            coupon_id=coupon.id)
        db.session.add(pick)
        result = TrackingMatchResult(
            match_id="767036491", home="Paris Saint-Germain", away="Al Nassr",
            league="FC26. Penalty", kickoff=self.now - dt.timedelta(minutes=20),
            last_seen_at=self.now - dt.timedelta(minutes=6))
        db.session.add(result)
        db.session.commit()
        return pick, result

    def add_snapshot(self, age_minutes, home_score=4, away_score=5):
        db.session.add(TrackingMatchObservation(
            match_id="767036491", home_score=home_score, away_score=away_score,
            state="En cours", source="Résultats DB",
            observed_at=self.now - dt.timedelta(minutes=age_minutes)))
        db.session.commit()

    def test_quiet_snapshot_is_promoted_and_settles_the_pick(self):
        pick, result = self.make_pick()
        self.add_snapshot(age_minutes=12)

        self.assertEqual(_promote_quiet_snapshots(self.now), 1)
        _settle_saved_rows()
        db.session.commit()

        self.assertEqual(pick.status, "lost")
        self.assertEqual((pick.home_score, pick.away_score), (4, 5))
        self.assertTrue(result.finish_marker)

    def test_fresh_snapshot_does_not_close_anything(self):
        pick, result = self.make_pick()
        self.add_snapshot(age_minutes=2)

        self.assertEqual(_promote_quiet_snapshots(self.now), 0)
        _settle_saved_rows()
        self.assertEqual(pick.status, "pending")
        self.assertIsNone(result.finish_marker)

    def test_match_still_in_feed_is_not_closed(self):
        pick, result = self.make_pick()
        result.last_seen_at = self.now - dt.timedelta(minutes=1)
        db.session.commit()
        self.add_snapshot(age_minutes=12)

        self.assertEqual(_promote_quiet_snapshots(self.now), 0)
        self.assertEqual(pick.status, "pending")

    def test_snapshot_without_feed_history_is_not_enough(self):
        pick, result = self.make_pick()
        db.session.delete(result)
        db.session.commit()
        self.add_snapshot(age_minutes=12)

        self.assertEqual(_promote_quiet_snapshots(self.now), 0)
        self.assertEqual(pick.status, "pending")

    def test_unverifiable_pick_is_settled_again(self):
        pick, _result = self.make_pick(status="unverifiable")
        self.add_snapshot(age_minutes=12)

        self.assertEqual(_promote_quiet_snapshots(self.now), 1)
        _settle_saved_rows()
        db.session.commit()

        self.assertEqual(pick.status, "lost")
        self.assertEqual(pick.coupon.status, "lost")

    def test_external_snapshot_is_stored_without_closing(self):
        pick, result = self.make_pick()
        observation = FeedObservation(
            match_id="767036491", home="Paris Saint-Germain", away="Al Nassr",
            league="FC26. Penalty", kickoff=self.now - dt.timedelta(minutes=20),
            home_score=4, away_score=5, started=True, finished=False,
            finish_evidence=(), status_text="final_source=last_live_snapshot",
            raw_hash="h1", source="results-db",
            observed_at=self.now - dt.timedelta(minutes=12))

        record_external_results([observation])
        db.session.commit()

        stored = TrackingMatchObservation.query.filter_by(match_id="767036491").all()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].state, "En cours")
        self.assertIsNone(result.finish_marker)
        self.assertEqual(pick.status, "pending")


if __name__ == "__main__":
    unittest.main()
