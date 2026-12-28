"""Tests hors réseau du flux SEGA (sport 276) et de son suivi serveur."""

import datetime as dt
import unittest

from flask import Flask

from models import db, TrackingCoupon, TrackingMatchResult, TrackedPrediction, VeritasResultSource
from tracking_service import save_coupon, refresh_saved_results
from veritas import collector
import sega_feed
from sega_tracking import open_sega_picks, poll_plan


def _game(**overrides):
    game = {
        "id": 783233904,
        "startTs": 1798497000,
        "nonStarted": False,
        "opponent1": {"nameEng": "Mexico", "fullName": "Mexique",
                      "opps": [{"id": 5922105, "image": "/a.png"}]},
        "opponent2": {"nameEng": "Japan", "fullName": "Japon",
                      "opps": [{"id": 5922099, "image": "/b.png"}]},
        "liga": {"id": 2323466, "name": "Soccer League",
                 "nameEng": "Soccer League", "image": "/c.png"},
        "scores": {"fullScore": "1-0", "scoreOpp1": 1, "scoreOpp2": 0,
                   "currentPeriodName": "1ère mi-temps", "info": None},
        "eventGroups": [
            {"groupId": 1, "events": [
                [{"type": 1, "cfView": 1.85}],
                [{"type": 2, "cfView": 3.4}],
                [{"type": 3, "cfView": 4.2}],
            ]},
        ],
    }
    game.update(overrides)
    return game


class NormaliseSegaTest(unittest.TestCase):
    def test_direct_lit_le_score_et_garde_lid_numerique(self):
        match = sega_feed.normalise(_game(), now=1798497100)
        self.assertEqual(match["I"], 783233904)
        self.assertEqual((match["O1"], match["O2"]), ("Mexique", "Japon"))
        self.assertTrue(match["SEGA"])
        self.assertTrue(match["SEGALIVE"])
        self.assertFalse(match["F"])
        self.assertEqual(match["SC"]["FS"], {"S1": 1, "S2": 0})
        self.assertEqual(match["E"][0], {"G": 1, "T": 1, "C": 1.85})

    def test_prematch_ne_lit_jamais_le_score_residuel(self):
        match = sega_feed.normalise(
            _game(nonStarted=True,
                  scores={"fullScore": "2-1", "scoreOpp1": 2, "scoreOpp2": 1,
                          "info": "Paris d'avant-match"}),
            now=1798496900)
        self.assertNotIn("FS", match["SC"])
        self.assertIn("Début dans", match["SC"]["SLS"])
        obs = collector.extract(match)
        self.assertFalse(obs.started)
        self.assertFalse(obs.scores_ready)

    def test_fin_explicite_is_finished(self):
        match = sega_feed.normalise(
            _game(isFinished=True,
                  scores={"fullScore": "3-0", "scoreOpp1": 3, "scoreOpp2": 0,
                          "currentPeriodName": ""}),
            now=1798497400)
        self.assertTrue(match["F"])
        self.assertFalse(match["SEGALIVE"])
        self.assertEqual(match["SC"]["CPS"], "Match terminé")
        self.assertEqual(match["SC"]["FS"], {"S1": 3, "S2": 0})
        obs = collector.extract(match)
        self.assertTrue(obs.finished)
        self.assertIn("F=True", obs.finish_evidence)
        self.assertTrue(obs.scores_ready)


class _DbCase(unittest.TestCase):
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


class SegaTrackingTest(_DbCase):
    def _pick(self):
        return {
            "match_id": "783233904", "game_id": 783233904,
            "home": "Mexique", "away": "Japon", "league": "Soccer League",
            "kickoff_ts": 1798497000, "market": "1X2", "market_key": "1x2",
            "selection": "Mexique", "side": "HOME", "raw_selection": "HOME",
            "display_selection": "Mexique", "probability": 55,
            "fair_odds": 1.8, "book_odds": 1.85,
            "is_sega": True, "prediction_engine": "SEGA", "engine": "SEGA",
        }

    def test_coupon_sega_regle_sur_la_preuve_de_fin(self):
        coupon = save_coupon(7, [self._pick()], "SEGA Football")
        db.session.commit()
        row = TrackedPrediction.query.one()
        self.assertEqual(open_sega_picks(dt.datetime(2026, 12, 28, 22, 30)), [("783233904", row.kickoff)])

        live = sega_feed.normalise(_game(), now=1798497100)
        result = refresh_saved_results([live], source=sega_feed.SOURCE_NAME)
        self.assertEqual(result["settled"], 0)
        self.assertEqual(row.status, "pending")

        finished = sega_feed.normalise(
            _game(isFinished=True,
                  scores={"fullScore": "3-0", "scoreOpp1": 3, "scoreOpp2": 0,
                          "currentPeriodName": ""}),
            now=1798497400)
        result = refresh_saved_results([finished], source=sega_feed.SOURCE_NAME)
        self.assertEqual(result["settled"], 1)
        db.session.refresh(row)
        db.session.refresh(coupon)
        self.assertEqual(row.status, "won")
        self.assertEqual(coupon.status, "won")
        self.assertEqual((row.home_score, row.away_score), (3, 0))
        match_row = db.session.get(TrackingMatchResult, "783233904")
        self.assertTrue(match_row.finished)
        self.assertIn("F=True", match_row.finish_marker)
        provenance = VeritasResultSource.query.one()
        self.assertEqual(provenance.source, "1xBet SEGA")
        self.assertEqual(open_sega_picks(), [])

    def test_poller_ne_lit_quautour_de_la_fenetre_de_jeu(self):
        save_coupon(7, [self._pick()], "SEGA Football")
        db.session.commit()
        before = dt.datetime(2026, 12, 28, 22, 20)
        active, interval, ids = poll_plan(before)
        self.assertFalse(active)
        active, interval, ids = poll_plan(dt.datetime(2026, 12, 28, 22, 29, 45))
        self.assertTrue(active)
        self.assertEqual(ids, ["783233904"])
        self.assertIsInstance(interval, float)


if __name__ == "__main__":
    unittest.main()
