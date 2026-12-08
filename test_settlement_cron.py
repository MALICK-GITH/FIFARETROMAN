"""Tests du branchement des crons sur la source de règlement prioritaire.

Le bookmaker est interrogé avant les bases tierces, et les matchs qu'il a déjà
tranchés ne sont plus soumis aux sources de secours dans le même passage.
"""

import datetime as dt
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

from flask import Flask

from models import db, TrackingMatchResult, TrackedPrediction
from veritas import fc_arena, results_api, starz_results

import cron_routes

MATCH_ID = "766694859"


def starz_row(**overrides):
    row = {
        "id": int(MATCH_ID),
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


class CronSettlementCase(unittest.TestCase):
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
        self.kickoff_ts = (self.kickoff - dt.datetime(1970, 1, 1)).total_seconds()

        cron_routes.CRON_SECRET_KEY = "test-secret-" + "x" * 32
        with redirect_stdout(io.StringIO()):
            cron_routes.register_cron_routes(self.app)
        self.client = self.app.test_client()
        self.headers = {"X-Cron-Secret": cron_routes.CRON_SECRET_KEY}

        # Aucun test ne joint un service : chaque source est muette par défaut,
        # et chaque cas qui l'examine remplace explicitement sa réponse.
        self.starz = self.patch(starz_results, "collect_refs",
                                return_value=starz_results.Report())
        self.arena = self.patch(fc_arena, "collect_refs",
                                return_value=results_api.ExternalReport())
        self.collect = self.patch(results_api, "collect",
                                  return_value=results_api.ExternalReport())
        self.by_id = self.patch(results_api, "collect_by_ids",
                                return_value=results_api.ExternalReport())
        self.configured = self.patch(results_api, "configured", return_value=False)
        self.feed = self.patch(cron_routes, "_fetch_feed_matches", return_value=[])

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        started = patcher.start()
        self.addCleanup(patcher.stop)
        return started

    def make_pick(self):
        db.session.add(TrackedPrediction(
            match_id=MATCH_ID, home="Arsenal", away="Lyon", league="Ligue 1",
            kickoff=self.kickoff, market="1X2", market_key="1x2",
            selection="Arsenal", side="HOME", probability=0.55, fair_odds=1.81,
            book_odds=1.75, engine="consensus-v1", source="coupon", status="pending"))
        db.session.commit()

    def starz_report(self, score="2:1 (1:0,1:1)"):
        return starz_results.Report(
            rows=[starz_row(dateStart=self.kickoff_ts, score=score)], attempted=2)

    def stored(self):
        return db.session.get(TrackingMatchResult, MATCH_ID)

    def get(self, path="/cron/update-results", env=None):
        with mock.patch.dict(os.environ, env or {}, clear=False):
            return self.client.get(path, headers=self.headers)

    # --- ordre des sources ---------------------------------------------

    def test_starz_settles_before_the_fallback_sources(self):
        self.make_pick()
        self.starz.return_value = self.starz_report()

        payload = self.get().get_json()

        self.assertEqual(payload["primary_source"], "starz")
        self.assertEqual(payload["settled_by_source"][starz_results.SOURCE_NAME], 1)
        self.assertEqual(payload["starz_results"]["status"], "ok")
        self.assertEqual(payload["starz_results"]["proofs"], 1)
        self.assertEqual((self.stored().home_score, self.stored().away_score), (2, 1))
        self.assertTrue(self.stored().finished)

    def test_a_match_tranched_by_starz_is_not_sent_to_the_fallbacks(self):
        self.make_pick()
        self.configured.return_value = True
        self.starz.return_value = self.starz_report()

        payload = self.get().get_json()

        self.by_id.assert_called_once_with([])
        self.arena.assert_called_once_with([])
        self.assertEqual(payload["starz_results"]["open"], 1)

    def test_an_unresolved_match_still_reaches_every_fallback(self):
        self.make_pick()
        self.configured.return_value = True

        payload = self.get().get_json()

        self.by_id.assert_called_once_with([MATCH_ID])
        self.assertEqual(len(self.arena.call_args.args[0]), 1)
        self.assertEqual(payload["starz_results"]["proofs"], 0)
        self.assertEqual(payload["settled_by_source"][starz_results.SOURCE_NAME], 0)

    def test_a_starz_failure_does_not_block_the_fallbacks(self):
        self.make_pick()
        self.configured.return_value = True
        self.starz.side_effect = RuntimeError("bookmaker injoignable")

        payload = self.get().get_json()

        self.assertEqual(payload["starz_results"]["status"], "degraded")
        self.assertIn("RuntimeError", payload["starz_results"]["error"])
        self.by_id.assert_called_once_with([MATCH_ID])

    def test_legacy_switch_restores_the_previous_order(self):
        self.make_pick()
        self.configured.return_value = True

        payload = self.get(env={"SETTLEMENT_PRIMARY": "legacy"}).get_json()

        self.starz.assert_not_called()
        self.assertEqual(payload["primary_source"], "legacy")
        self.assertEqual(payload["starz_results"]["status"], "disabled")
        self.assertEqual(payload["settled_by_source"][starz_results.SOURCE_NAME], 0)
        self.by_id.assert_called_once_with([MATCH_ID])

    def test_the_fast_cron_uses_the_same_precedence(self):
        self.make_pick()
        self.configured.return_value = True
        self.starz.return_value = self.starz_report()

        payload = self.get("/cron/fast-results").get_json()

        self.assertEqual(payload["primary_source"], "starz")
        self.assertEqual(payload["settled_by_source"][starz_results.SOURCE_NAME], 1)
        self.assertEqual(payload["starz_results"]["proofs"], 1)
        self.assertEqual(payload["by_id"]["open"], 0)
        self.assertEqual((self.stored().home_score, self.stored().away_score), (2, 1))

    def test_the_priority_is_configurable_without_a_second_implementation(self):
        self.make_pick()
        self.starz.return_value = self.starz_report()

        os.environ["SETTLEMENT_PRIMARY"] = "starz"
        self.addCleanup(os.environ.pop, "SETTLEMENT_PRIMARY", None)
        self.assertEqual(cron_routes._settlement_primary(), "starz")

        os.environ["SETTLEMENT_PRIMARY"] = "legacy"
        self.assertEqual(cron_routes._settlement_primary(), "legacy")

        os.environ["SETTLEMENT_PRIMARY"] = "n'importe quoi"
        self.assertEqual(cron_routes._settlement_primary(), "starz")


if __name__ == "__main__":
    unittest.main()
