"""Un coupon perdu n'arrête pas la vérification de ses autres sélections."""

import datetime as dt
import json
import unittest

from flask import Flask

from models import db, TrackingCoupon, TrackingMatchResult, TrackedPrediction
from tracking_service import _settle_saved_rows


class CouponFollowUpCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        self.coupon = TrackingCoupon(code="SH-SUIVI001", user_id=7, market="Automatique",
                                     match_count=3, avg_probability=0.55, status="pending")
        db.session.add(self.coupon)
        db.session.flush()
        for index, match_id in enumerate(("m1", "m2", "m3"), start=1):
            db.session.add(TrackedPrediction(
                match_id=match_id, home=f"Home{index}", away=f"Away{index}",
                league="FC 26. Ligue des champions",
                kickoff=self.now - dt.timedelta(minutes=40),
                market="1X2", market_key="1x2", selection=f"Home{index}", side="HOME",
                probability=0.55, fair_odds=1.81, book_odds=1.75,
                engine="consensus-v1", source="coupon", status="pending",
                coupon_id=self.coupon.id))
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def finish(self, match_id, home_score, away_score):
        db.session.add(TrackingMatchResult(
            match_id=match_id, home="Home", away="Away", league="L",
            kickoff=self.now - dt.timedelta(minutes=40),
            home_score=home_score, away_score=away_score, finished=True,
            finish_marker=json.dumps(["F=True"]),
            finish_observed_at=self.now, last_seen_at=self.now))
        db.session.commit()

    def vanish(self, match_id):
        db.session.add(TrackingMatchResult(
            match_id=match_id, home="Home", away="Away", league="L",
            kickoff=self.now - dt.timedelta(minutes=40),
            home_score=1, away_score=1, finished=False,
            last_seen_at=self.now - dt.timedelta(minutes=30)))
        db.session.commit()

    def settle(self):
        pushes = []
        settled = _settle_saved_rows(pushes)
        db.session.commit()
        return settled, pushes

    def statuses(self):
        picks = (self.coupon.picks.order_by(TrackedPrediction.id).all())
        return [pick.status for pick in picks]

    def test_remaining_selections_are_settled_after_the_first_loss(self):
        self.finish("m1", 0, 2)
        self.settle()
        db.session.refresh(self.coupon)
        self.assertEqual(self.coupon.status, "lost")
        self.assertEqual(self.statuses(), ["lost", "pending", "pending"])

        self.finish("m2", 3, 0)
        self.finish("m3", 2, 1)
        self.settle()
        db.session.refresh(self.coupon)
        self.assertEqual(self.statuses(), ["lost", "won", "won"])

    def test_loss_message_names_the_selections_still_being_checked(self):
        self.finish("m1", 0, 2)
        _, pushes = self.settle()
        self.assertEqual([item["title"] for item in pushes],
                         ["Coupon SH-SUIVI001 : perdu"])
        message = pushes[0]["message"]
        self.assertIn("Bilan provisoire : 0 gagné(s), 1 perdu(s), 0 nul(s)", message)
        self.assertIn("2 sélection(s) encore en vérification", message)

    def test_a_follow_up_announces_the_remaining_checks(self):
        self.finish("m1", 0, 2)
        self.settle()

        self.finish("m2", 3, 0)
        self.finish("m3", 2, 1)
        _, pushes = self.settle()

        self.assertEqual([item["title"] for item in pushes],
                         ["Coupon SH-SUIVI001 : vérification terminée"])
        self.assertEqual(pushes[0]["status"], "final")
        message = pushes[0]["message"]
        self.assertIn("Home2 – Away2 (Home2) 3-0 (gagnée)", message)
        self.assertIn("Home3 – Away3 (Home3) 2-1 (gagnée)", message)
        self.assertIn("Bilan : 2 gagné(s), 1 perdu(s), 0 nul(s)", message)

        # Un passage supplémentaire ne renvoie pas le même suivi.
        _, pushes = self.settle()
        self.assertEqual(pushes, [])

    def test_unverifiable_legs_are_reported_too(self):
        self.finish("m1", 0, 2)
        self.settle()

        self.vanish("m2")
        self.vanish("m3")
        _, pushes = self.settle()

        self.assertEqual(self.statuses(), ["lost", "unverifiable", "unverifiable"])
        self.assertEqual([item["title"] for item in pushes],
                         ["Coupon SH-SUIVI001 : vérification terminée"])
        message = pushes[0]["message"]
        self.assertIn("(non vérifiable)", message)
        self.assertIn("2 non vérifiable(s)", message)

    def test_no_follow_up_when_every_selection_was_already_decided(self):
        self.finish("m1", 0, 2)
        self.finish("m2", 3, 0)
        self.finish("m3", 2, 1)
        _, pushes = self.settle()

        self.assertEqual([item["title"] for item in pushes],
                         ["Coupon SH-SUIVI001 : perdu"])
        self.assertIn("Bilan : 2 gagné(s), 1 perdu(s), 0 nul(s)", pushes[0]["message"])
        self.assertNotIn("encore en vérification", pushes[0]["message"])


if __name__ == "__main__":
    unittest.main()
