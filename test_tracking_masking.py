"""Tests du masquage des sélections non débloquées sur la page Suivi."""

import unittest

from flask import Flask

from models import db, TrackedPrediction, TrackingCoupon
from tracking_service import tracking_data


class TrackingMaskingCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.auto_pick = self.make_pick(match_id="m1", source="auto", selection="Manchester City")
        self.coupon = TrackingCoupon(code="SH-TEST0001", user_id=7, market="Automatique",
                                     match_count=1, avg_probability=0.5, status="pending")
        db.session.add(self.coupon)
        db.session.flush()
        self.coupon_pick = self.make_pick(match_id="m2", source="coupon",
                                          selection="Plus de 2.5 buts", coupon_id=self.coupon.id)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_pick(self, **overrides):
        values = {
            "match_id": "m0", "home": "Arsenal", "away": "Lombardia", "league": "Premier League",
            "market": "1X2", "market_key": "1x2", "selection": "Arsenal", "side": "HOME",
            "probability": 0.55, "fair_odds": 1.81, "book_odds": 1.75,
            "engine": "consensus-v1", "source": "auto", "status": "pending",
        }
        values.update(overrides)
        pick = TrackedPrediction(**values)
        db.session.add(pick)
        db.session.commit()
        return pick

    def rows_by_match(self, **kwargs):
        data = tracking_data(user_id=7, **kwargs)
        return {row["match_id"]: row for row in data["rows"]}

    def test_auto_pick_masked_without_access(self):
        row = self.rows_by_match(revealed_match_ids=set())["m1"]
        self.assertTrue(row["locked"])
        self.assertEqual(row["selection"], "Débloquez cette prédiction")
        self.assertEqual(row["market"], "🔒 Réservé")
        for field in ("market_key", "probability", "fair_odds", "book_odds"):
            self.assertIsNone(row[field])
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["home"], "Arsenal")

    def test_auto_pick_revealed_after_unlock(self):
        row = self.rows_by_match(revealed_match_ids={"m1"})["m1"]
        self.assertFalse(row["locked"])
        self.assertEqual(row["selection"], "Manchester City")
        self.assertAlmostEqual(row["probability"], 0.55)

    def test_admin_sees_everything(self):
        row = self.rows_by_match(reveal_all=True)["m1"]
        self.assertFalse(row["locked"])
        self.assertEqual(row["selection"], "Manchester City")

    def test_own_coupon_stays_visible(self):
        row = self.rows_by_match(revealed_match_ids=set())["m2"]
        self.assertFalse(row["locked"])
        self.assertEqual(row["selection"], "Plus de 2.5 buts")
        self.assertEqual(row["coupon_code"], "SH-TEST0001")


if __name__ == "__main__":
    unittest.main()
