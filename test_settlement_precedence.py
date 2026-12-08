"""Tests de la préséance des sources de résultats.

Le bookmaker qui émet le coupon passe avant les bases tierces : une source
secondaire comble un trou, elle ne corrige jamais une source plus autoritaire.
"""

import datetime as dt
import unittest

from flask import Flask

from models import (db, TrackingCoupon, TrackingMatchResult, TrackedPrediction,
                    VeritasResultSource, VeritasReviewQueue)
import tracking_service
from tracking_service import _source_priority, record_external_results
from veritas import results_api, starz_results

MATCH_ID = 766694859
STARZ = {"source": starz_results.SOURCE_NAME, "label": starz_results.LABEL}


def api_row(**overrides):
    row = {
        "id": MATCH_ID,
        "league": "Ligue 1",
        "home": "Arsenal",
        "away": "Lyon",
        "score_home": 2,
        "score_away": 1,
        "ht_home": 1,
        "ht_away": 0,
        "total_goals": 3,
        "result": "1",
        "final_source": "api_finished",
        "start_at": "2026-10-31T09:20:00+00:00",
        "saved_at": "2026-10-31T09:45:00+00:00",
    }
    row.update(overrides)
    return row


def starz_row(**overrides):
    row = {
        "id": MATCH_ID,
        "dateStart": 0,
        "champId": 1706694,
        "opp1": "Arsenal",
        "opp2": "Lyon",
        "champName": "Ligue 1",
        "score": "2:1 (1:0,1:1)",
        "sportId": 1,
        "isCyber": False,
        "gameTypeName": "",
        "gameVidName": "",
        "opp1Ids": [111],
        "opp2Ids": [222],
        "dopInfo": "",
    }
    row.update(overrides)
    return row


class SettlementPrecedenceCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        self.kickoff = self.now - dt.timedelta(minutes=40)
        self.kickoff_epoch = (self.kickoff - dt.datetime(1970, 1, 1)).total_seconds()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_pick(self):
        coupon = TrackingCoupon(code="SH-PRIO0001", user_id=7, market="Automatique",
                                match_count=1, avg_probability=0.55, status="pending")
        db.session.add(coupon)
        db.session.flush()
        db.session.add(TrackedPrediction(
            match_id=str(MATCH_ID), home="Arsenal", away="Lyon", league="Ligue 1",
            kickoff=self.kickoff, market="1X2", market_key="1x2",
            selection="Arsenal", side="HOME", probability=0.55, fair_odds=1.81,
            book_odds=1.75, engine="consensus-v1", source="coupon",
            status="pending", coupon_id=coupon.id))
        db.session.commit()

    def starz_ref(self):
        return {"match_id": str(MATCH_ID), "kickoff_ts": self.kickoff_epoch,
                "home": "Arsenal", "away": "Lyon", "league": "Ligue 1"}

    def starz_observation(self, score="2:1 (1:0,1:1)"):
        return starz_results.observation(starz_row(dateStart=self.kickoff_epoch, score=score),
                                         self.starz_ref(), self.now)

    def api_observation(self, home, away):
        row = api_row(score_home=home, score_away=away, total_goals=home + away)
        row["start_at"] = self.kickoff.isoformat() + "+00:00"
        row["saved_at"] = (self.now - dt.timedelta(minutes=20)).isoformat() + "+00:00"
        return results_api.observation(row)

    def stored(self):
        return db.session.get(TrackingMatchResult, str(MATCH_ID))

    def reviews(self):
        return VeritasReviewQueue.query.filter_by(match_id=str(MATCH_ID)).count()

    # --- rangs ---------------------------------------------------------

    def test_priority_map_is_explicit(self):
        self.assertEqual(_source_priority("888starz-results"), 0)
        self.assertEqual(_source_priority("888Starz résultats"), 0)
        self.assertEqual(_source_priority("fc-arena"), 1)
        self.assertEqual(_source_priority("FC Arena"), 1)
        self.assertEqual(_source_priority("results-db"), 2)
        self.assertEqual(_source_priority("inconnue"),
                         tracking_service.DEFAULT_SOURCE_PRIORITY)

    # --- adaptateur ----------------------------------------------------

    def test_starz_row_becomes_a_proven_observation(self):
        item = self.starz_observation()
        self.assertIsNotNone(item)
        self.assertEqual(item.match_id, str(MATCH_ID))
        self.assertEqual((item.home_score, item.away_score), (2, 1))
        self.assertEqual(item.source, starz_results.SOURCE_NAME)

    def test_adapter_matches_by_id_and_drops_unknown_rows(self):
        rows = [starz_row(dateStart=self.kickoff_epoch),
                starz_row(dateStart=self.kickoff_epoch),          # doublon
                starz_row(dateStart=self.kickoff_epoch, id=999)]  # sans référence
        items = starz_results.observations_from_rows(rows, [self.starz_ref()], self.now)
        self.assertEqual(len(items), 1)

    # --- préséance -----------------------------------------------------

    def test_starz_overrides_a_secondary_final_even_when_lower(self):
        self.make_pick()
        self.assertEqual(record_external_results([self.api_observation(3, 1)]), 1)
        db.session.commit()
        self.assertEqual((self.stored().home_score, self.stored().away_score), (3, 1))

        self.assertEqual(record_external_results([self.starz_observation()], **STARZ), 1)
        db.session.commit()
        self.assertEqual((self.stored().home_score, self.stored().away_score), (2, 1))
        # Correction à la baisse : la revue doit la rendre visible.
        self.assertGreaterEqual(self.reviews(), 1)

    def test_secondary_source_cannot_override_starz(self):
        self.make_pick()
        record_external_results([self.starz_observation()], **STARZ)
        db.session.commit()
        self.assertEqual((self.stored().home_score, self.stored().away_score), (2, 1))

        self.assertEqual(record_external_results([self.api_observation(3, 1)]), 0)
        db.session.commit()
        self.assertEqual((self.stored().home_score, self.stored().away_score), (2, 1))
        self.assertEqual(self.reviews(), 1)

    def test_same_priority_higher_total_still_wins(self):
        self.make_pick()
        record_external_results([self.api_observation(1, 1)])
        db.session.commit()
        self.assertEqual(record_external_results([self.api_observation(2, 1)]), 1)
        db.session.commit()
        self.assertEqual((self.stored().home_score, self.stored().away_score), (2, 1))

    def test_unknown_provenance_keeps_the_legacy_rule(self):
        self.make_pick()
        db.session.add(TrackingMatchResult(
            match_id=str(MATCH_ID), home="Arsenal", away="Lyon", league="Ligue 1",
            home_score=3, away_score=1, finished=True, finish_marker='["flux"]'))
        db.session.commit()

        self.assertEqual(record_external_results([self.api_observation(2, 1)]), 0)
        db.session.commit()
        self.assertEqual((self.stored().home_score, self.stored().away_score), (3, 1))

    def test_starz_establishing_a_final_records_its_provenance(self):
        self.make_pick()
        self.assertEqual(record_external_results([self.starz_observation()], **STARZ), 1)
        db.session.commit()
        sources = {row.source for row in VeritasResultSource.query.all()}
        self.assertIn(starz_results.SOURCE_NAME, sources)


if __name__ == "__main__":
    unittest.main()
