"""Tests de sortie d'attente pour les sélections dont le match a quitté le flux."""

import datetime as dt
import json
import unittest

from flask import Flask

from models import (db, TrackingCoupon, TrackingMatchResult, TrackedPrediction,
                    VeritasAuditLog)
from tracking_service import _resolve_vanished_picks, _settle_saved_rows


class VanishedPickCase(unittest.TestCase):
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

    def make_coupon(self):
        coupon = TrackingCoupon(code="SH-VANISH01", user_id=7, market="Automatique",
                                match_count=1, avg_probability=0.55, status="pending")
        db.session.add(coupon)
        db.session.flush()
        return coupon

    def make_pick(self, coupon, kickoff):
        pick = TrackedPrediction(
            match_id="v1", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=kickoff,
            market="1X2", market_key="1x2", selection="Arsenal", side="HOME",
            probability=0.55, fair_odds=1.81, book_odds=1.75,
            engine="consensus-v1", source="coupon", status="pending",
            coupon_id=coupon.id)
        db.session.add(pick)
        db.session.commit()
        return pick

    def make_result(self, kickoff, last_seen, home_score=2, away_score=1, marker=None):
        result = TrackingMatchResult(
            match_id="v1", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=kickoff,
            home_score=home_score, away_score=away_score,
            finished=bool(marker), finish_marker=marker, last_seen_at=last_seen)
        db.session.add(result)
        db.session.commit()
        return result

    def test_vanished_match_closes_pick_and_coupon(self):
        coupon = self.make_coupon()
        pick = self.make_pick(coupon, kickoff=self.now - dt.timedelta(minutes=45))
        self.make_result(kickoff=self.now - dt.timedelta(minutes=45),
                         last_seen=self.now - dt.timedelta(minutes=30))

        self.assertEqual(_settle_saved_rows(), 0)
        db.session.commit()

        self.assertEqual(pick.status, "unverifiable")
        # Le score du match interrompu reste un score live : il n'est pas recopié
        # sur la sélection comme s'il s'agissait d'un résultat.
        self.assertEqual((pick.home_score, pick.away_score), (None, None))
        self.assertEqual(coupon.status, "unknown")
        audit = VeritasAuditLog.query.filter_by(event="pick_unverifiable").one()
        self.assertIn("sans preuve de fin", audit.payload)
        self.assertIn("live_score", audit.payload)

    def test_recent_match_stays_pending(self):
        coupon = self.make_coupon()
        pick = self.make_pick(coupon, kickoff=self.now - dt.timedelta(minutes=10))
        self.make_result(kickoff=self.now - dt.timedelta(minutes=10),
                         last_seen=self.now - dt.timedelta(minutes=3))

        self.assertEqual(_resolve_vanished_picks(self.now), 0)
        self.assertEqual(pick.status, "pending")

    def test_proven_finish_is_settled_not_unverifiable(self):
        coupon = self.make_coupon()
        pick = self.make_pick(coupon, kickoff=self.now - dt.timedelta(minutes=45))
        self.make_result(kickoff=self.now - dt.timedelta(minutes=45),
                         last_seen=self.now - dt.timedelta(minutes=20),
                         marker=json.dumps(["F=True"]))

        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()

        self.assertEqual(pick.status, "won")
        self.assertEqual(coupon.status, "won")

    def test_late_proof_upgrades_unverifiable_pick(self):
        coupon = self.make_coupon()
        pick = self.make_pick(coupon, kickoff=self.now - dt.timedelta(minutes=60))
        result = self.make_result(kickoff=self.now - dt.timedelta(minutes=60),
                                  last_seen=self.now - dt.timedelta(minutes=40))

        _resolve_vanished_picks(self.now)
        db.session.commit()
        self.assertEqual(pick.status, "unverifiable")

        result.finish_marker = json.dumps(["F=True"])
        result.finished = True
        db.session.commit()

        _settle_saved_rows()
        db.session.commit()
        self.assertEqual(pick.status, "won")


if __name__ == "__main__":
    unittest.main()
