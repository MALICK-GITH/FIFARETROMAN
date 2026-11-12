"""Tests de la seconde source de résultats FC Arena (FC Matchday Atlas)."""

import datetime as dt
import unittest
from unittest import mock

from flask import Flask

from models import (db, TrackingCoupon, TrackingMatchResult, TrackedPrediction,
                    VeritasResultSource)
from tracking_service import record_external_results, _settle_saved_rows
from veritas import fc_arena


def arena_row(**overrides):
    row = {
        "match_id": 770109875,
        "league": "FC24. Penalty",
        "team_home": "Barcelone",
        "team_away": "Paris Saint-Germain",
        "score_home": 4,
        "score_away": 3,
        "ht_home": 2,
        "ht_away": 1,
        "start_at": "2026-11-11T23:55:00+00:00",
        "finished_at": "2026-11-11T23:57:00.221501+00:00",
        "final_source": "api_finished",
    }
    row.update(overrides)
    return row


class ObservationCase(unittest.TestCase):
    def test_finished_row_is_a_proof(self):
        item = fc_arena.observation(arena_row())
        self.assertIsNotNone(item)
        self.assertTrue(item.finished)
        self.assertEqual(item.source, "fc-arena")
        self.assertEqual((item.home_score, item.away_score), (4, 3))
        self.assertEqual(item.kickoff, dt.datetime(2026, 11, 11, 23, 55))
        self.assertIn("final_source=api_finished", item.finish_evidence)
        self.assertIn("finished_at=", " ".join(item.finish_evidence))

    def test_snapshot_is_never_a_proof(self):
        item = fc_arena.observation(arena_row(final_source="last_live_snapshot"))
        self.assertIsNotNone(item)
        self.assertFalse(item.finished)
        self.assertEqual(item.finish_evidence, ())

    def test_invalid_or_incomplete_rows_are_rejected(self):
        for overrides in ({"match_id": None}, {"team_home": ""}, {"team_away": " "},
                          {"score_home": None}, {"score_away": 200}):
            with self.subTest(overrides=overrides):
                self.assertIsNone(fc_arena.observation(arena_row(**overrides)))

    def test_fingerprint_ignores_saved_time(self):
        first = fc_arena.observation(arena_row())
        second = fc_arena.observation(arena_row(finished_at="2026-11-11T23:58:00+00:00"))
        self.assertEqual(first.raw_hash, second.raw_hash)


class CollectCase(unittest.TestCase):
    def setUp(self):
        fc_arena._CACHE.clear()

    def ref(self, match_id=770109875, home="Barcelone", away="Paris Saint-Germain"):
        return {"match_id": str(match_id), "day": "2026-11-11", "home": home, "away": away}

    def test_collect_reads_by_team_then_checks_the_id(self):
        other = arena_row(match_id=999, team_home="Barcelone", team_away="Autre")
        with mock.patch.object(fc_arena, "_get_json",
                               return_value=([other, arena_row()], 2)) as get:
            report = fc_arena.collect_refs([self.ref()])
        self.assertEqual(report.attempted, 1)
        self.assertEqual(len(report.observations), 1)
        self.assertEqual(report.observations[0].match_id, "770109875")
        self.assertEqual(report.proofs, 1)
        # Une seule lecture : l'équipe à domicile a suffi.
        self.assertEqual(get.call_count, 1)

    def test_absent_home_team_is_retried_on_away_then_found_by_day(self):
        calls = []

        def fake(path, params, timeout=None):
            calls.append(params)
            if "team" in params and params["team"] == "Barcelone":
                return [], 0
            if "team" in params and params["team"] == "Paris Saint-Germain":
                return [], 0
            return [arena_row()], 1

        with mock.patch.object(fc_arena, "_get_json", side_effect=fake):
            report = fc_arena.collect_refs([self.ref()])
        self.assertEqual(report.attempted, 1)
        self.assertEqual(len(report.observations), 1)
        self.assertEqual([params.get("team") for params in calls],
                         ["Barcelone", "Paris Saint-Germain", None])

    def test_an_error_stops_the_pass_and_is_reported(self):
        with mock.patch.object(fc_arena, "_get_json",
                               side_effect=RuntimeError("FC Arena : service injoignable")):
            report = fc_arena.collect_refs([self.ref(), self.ref(2)])
        self.assertIn("injoignable", report.error)
        self.assertEqual(report.attempted, 1)

    def test_budget_exceeded_stops_before_the_next_reference(self):
        with mock.patch.object(fc_arena, "_get_json", return_value=([arena_row()], 1)) as get:
            report = fc_arena.collect_refs([self.ref(), self.ref(2)], budget=0.0)
        self.assertTrue(report.budget_exceeded)
        self.assertEqual(report.attempted, 0)
        self.assertEqual(get.call_count, 0)


class RefsCase(unittest.TestCase):
    def test_refs_require_a_kickoff_and_drop_duplicates(self):
        rows = [
            mock.Mock(match_id="1", home="A", away="B",
                      kickoff=dt.datetime(2026, 11, 11, 23, 55)),
            mock.Mock(match_id="1", home="A", away="B",
                      kickoff=dt.datetime(2026, 11, 11, 23, 55)),
            mock.Mock(match_id="2", home="C", away="D", kickoff=None),
        ]
        refs = fc_arena.refs_from_picks(rows)
        self.assertEqual(refs, [{"match_id": "1", "day": "2026-11-11",
                                 "home": "A", "away": "B"}])


class SettlementCase(unittest.TestCase):
    """Une preuve FC Arena règle la sélection comme une preuve Résultats DB."""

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

    def make_pick(self, kickoff):
        coupon = TrackingCoupon(code="SH-ARENA01", user_id=7, market="Automatique",
                                match_count=1, avg_probability=0.55, status="pending")
        db.session.add(coupon)
        db.session.flush()
        pick = TrackedPrediction(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=kickoff,
            market="1X2", market_key="1x2", selection="Arsenal", side="HOME",
            probability=0.55, fair_odds=1.81, book_odds=1.75,
            engine="consensus-v1", source="coupon", status="pending",
            coupon_id=coupon.id)
        db.session.add(pick)
        db.session.commit()
        return coupon, pick

    def observation(self):
        return fc_arena.observation(arena_row(
            match_id=766694859, team_home="Arsenal", team_away="Lyon",
            score_home=2, score_away=1,
            start_at=(self.now - dt.timedelta(minutes=40)).isoformat() + "+00:00",
            finished_at=(self.now - dt.timedelta(minutes=20)).isoformat() + "+00:00"))

    def test_fc_arena_proof_settles_the_pick_and_is_labelled(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        self.assertEqual(record_external_results(
            [self.observation()], source=fc_arena.LABEL, label=fc_arena.LABEL), 1)
        db.session.commit()

        stored = db.session.get(TrackingMatchResult, "766694859")
        self.assertTrue(stored.finish_marker)
        self.assertEqual((stored.home_score, stored.away_score), (2, 1))
        provenance = VeritasResultSource.query.one()
        self.assertEqual(provenance.source, "FC Arena")

        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")
        self.assertEqual(coupon.status, "won")

        # La même preuve ne crée ni second règlement ni seconde provenance.
        self.assertEqual(record_external_results(
            [self.observation()], source=fc_arena.LABEL, label=fc_arena.LABEL), 0)
        db.session.commit()
        self.assertEqual(VeritasResultSource.query.count(), 1)
        self.assertEqual(_settle_saved_rows(), 0)

    def test_fc_arena_snapshot_does_not_settle(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        snapshot = fc_arena.observation(arena_row(
            match_id=766694859, team_home="Arsenal", team_away="Lyon",
            score_home=1, score_away=0, final_source="last_live_snapshot",
            start_at=(self.now - dt.timedelta(minutes=40)).isoformat() + "+00:00",
            finished_at=(self.now - dt.timedelta(minutes=20)).isoformat() + "+00:00"))
        self.assertEqual(record_external_results(
            [snapshot], source=fc_arena.LABEL, label=fc_arena.LABEL), 0)
        db.session.commit()
        self.assertEqual(_settle_saved_rows(), 0)
        self.assertEqual(pick.status, "pending")


if __name__ == "__main__":
    unittest.main()
