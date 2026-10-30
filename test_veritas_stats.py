"""Tests des statistiques VERITAS (couverture, réussite, ROI, calibration)."""

import unittest

from flask import Flask

from models import db, TrackedPrediction
from veritas import stats


class StatsCase(unittest.TestCase):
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

    def pick(self, **overrides):
        values = {
            "match_id": "766543294", "home": "A", "away": "B",
            "league": "FC 26. 5x5 Rush. Superleague", "market": "1X2", "market_key": "1x2",
            "selection": "A", "side": "HOME", "probability": 0.55,
            "fair_odds": 1.81, "book_odds": 1.75, "engine": "consensus-v1", "source": "auto",
            "status": "pending",
        }
        values.update(overrides)
        row = TrackedPrediction(**values)
        db.session.add(row)
        db.session.commit()
        return row

    def sample(self):
        self.pick(status="won", probability=0.6, book_odds=2.0, fair_odds=None,
                  league="L1", market_key="1x2")
        self.pick(status="lost", probability=0.4, book_odds=3.0, fair_odds=None,
                  league="L1", market_key="total")
        self.pick(status="half_won", probability=0.55, book_odds=2.0, fair_odds=None,
                  league="L2", market_key="ah")
        self.pick(status="half_lost", probability=0.5, book_odds=1.5, fair_odds=None,
                  league="L2", market_key="ah")
        self.pick(status="void", probability=0.5, book_odds=1.8, fair_odds=None,
                  league="L2", market_key="total")
        self.pick(status="pending", probability=0.7, book_odds=None, fair_odds=None,
                  league="L1", market_key="1x2", snapshot_version=2)

    def test_summary_coverage_and_roi(self):
        self.sample()
        summary = stats.summarise(TrackedPrediction.query.all())
        self.assertEqual(summary["total"], 6)
        self.assertEqual(summary["decided"], 5)
        self.assertAlmostEqual(summary["coverage"], 5 / 6)
        self.assertAlmostEqual(summary["win_rate"], 1.5 / 5)
        self.assertAlmostEqual(summary["roi"], 0.0)
        self.assertEqual(summary["staked"], 4)
        self.assertAlmostEqual(summary["avg_odds"], (2 + 3 + 2 + 1.5 + 1.8) / 5)
        self.assertEqual(summary["pending"], 1)

    def test_missing_odds_never_fabricated(self):
        self.pick(status="won", book_odds=None, fair_odds=None)
        summary = stats.summarise(TrackedPrediction.query.all())
        self.assertEqual(summary["staked"], 0)
        self.assertEqual(summary["roi"], 0.0)
        self.assertAlmostEqual(summary["win_rate"], 1.0)

    def test_buckets(self):
        self.assertEqual(stats.probability_bucket(0.39), "<40")
        self.assertEqual(stats.probability_bucket(0.5), "50-60")
        self.assertEqual(stats.probability_bucket(0.8), "80+")
        self.assertEqual(stats.probability_bucket(85), "80+")
        self.assertEqual(stats.odds_bucket(1.49), "1.00-1.50")
        self.assertEqual(stats.odds_bucket(1.5), "1.50-2.00")
        self.assertEqual(stats.odds_bucket(2.5), "2.00-3.00")
        self.assertEqual(stats.odds_bucket(None), "sans cote")

    def test_calibration_brier(self):
        self.pick(status="won", probability=0.6)
        self.pick(status="lost", probability=0.4)
        block = stats.calibration(TrackedPrediction.query.all())
        self.assertEqual(len(block["buckets"]), 2)
        self.assertAlmostEqual(block["brier_score"], 0.16)
        self.assertEqual(block["brier_n"], 2)

    def test_report_groups(self):
        self.sample()
        report = stats.build_report()
        markets = {row["key"]: row for row in report["by_market"]}
        self.assertEqual(markets["ah"]["total"], 2)
        self.assertAlmostEqual(markets["ah"]["win_rate"], 0.25)
        competitions = {row["key"]: row for row in report["by_competition"]}
        self.assertEqual(competitions["L1"]["total"], 3)
        self.assertAlmostEqual(competitions["L1"]["coverage"], 2 / 3)
        versions = {row["key"]: row for row in report["by_model_version"]}
        self.assertIn("consensus-v1 v1", versions)
        self.assertIn("consensus-v1 v2", versions)
        self.assertEqual(report["summary"]["total"], 6)


if __name__ == "__main__":
    unittest.main()
