"""Tests de la source de résultats externe (complément de preuve)."""

import datetime as dt
import io
import json
import os
import unittest
import urllib.error
import urllib.parse
from unittest import mock

from flask import Flask

from models import (db, TrackingCoupon, TrackingMatchResult, TrackedPrediction,
                    UserMatchFollow, VeritasResultSource, VeritasReviewQueue)
from tracking_service import (record_external_results, _resolve_vanished_picks,
                              _settle_saved_rows, open_match_ids)
import tracking_service
from veritas import results_api


def api_row(**overrides):
    row = {
        "id": 766694859,
        "league": "FC 26. Ligue des champions",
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


class ResultsApiCase(unittest.TestCase):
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
        coupon = TrackingCoupon(code="SH-EXT00001", user_id=7, market="Automatique",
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

    def observation(self, **overrides):
        row = api_row(**overrides)
        row["start_at"] = (self.now - dt.timedelta(minutes=40)).isoformat() + "+00:00"
        row["saved_at"] = (self.now - dt.timedelta(minutes=20)).isoformat() + "+00:00"
        return results_api.observation(row)

    def test_api_finished_is_a_proof_snapshot_is_not(self):
        proof = self.observation()
        self.assertTrue(proof.finished)
        self.assertEqual(proof.source, "results-db")
        self.assertEqual(proof.finish_evidence[0], "final_source=api_finished")

        snapshot = self.observation(final_source="last_live_snapshot")
        self.assertFalse(snapshot.finished)
        self.assertEqual(snapshot.finish_evidence, ())

    def test_row_without_score_or_names_is_rejected(self):
        self.assertIsNone(results_api.observation(api_row(score_home=None)))
        self.assertIsNone(results_api.observation(api_row(home="")))
        self.assertIsNone(results_api.observation(api_row(id=None)))

    def test_fingerprint_ignores_saved_at(self):
        first = results_api.observation(api_row(saved_at="2026-10-31T09:45:00+00:00"))
        second = results_api.observation(api_row(saved_at="2026-10-31T09:47:00+00:00"))
        self.assertEqual(first.raw_hash, second.raw_hash)
        self.assertNotEqual(first.raw_hash,
                            results_api.observation(api_row(score_away=2)).raw_hash)

    def test_embedded_key_is_used_unless_env_overrides_it(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RESULTS_API_KEY", None)
            self.assertTrue(results_api.configured())
            self.assertEqual(results_api._api_key(), results_api.DEFAULT_API_KEY)
        with mock.patch.dict(os.environ, {"RESULTS_API_KEY": "cle-rotation"}):
            self.assertEqual(results_api._api_key(), "cle-rotation")

    def test_external_proof_settles_pick_once(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        self.assertEqual(record_external_results([self.observation()]), 1)
        db.session.commit()

        stored = db.session.get(TrackingMatchResult, "766694859")
        self.assertTrue(stored.finish_marker)
        self.assertEqual((stored.home_score, stored.away_score), (2, 1))
        self.assertEqual(VeritasResultSource.query.count(), 1)

        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")
        self.assertEqual(coupon.status, "won")

        # Un second passage avec la même preuve ne crée ni règlement ni provenance.
        self.assertEqual(record_external_results([self.observation()]), 0)
        db.session.commit()
        self.assertEqual(VeritasResultSource.query.count(), 1)
        self.assertEqual(_settle_saved_rows(), 0)

    def test_higher_external_score_replaces_the_stored_final(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        db.session.add(TrackingMatchResult(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=self.now - dt.timedelta(minutes=40),
            home_score=1, away_score=1, finished=True,
            finish_marker=json.dumps(["F=True"]),
            finish_observed_at=self.now - dt.timedelta(minutes=20),
            last_seen_at=self.now - dt.timedelta(minutes=20)))
        db.session.commit()

        self.assertEqual(record_external_results([self.observation()]), 1)
        db.session.commit()
        stored = db.session.get(TrackingMatchResult, "766694859")
        self.assertEqual((stored.home_score, stored.away_score), (2, 1))
        self.assertEqual(VeritasReviewQueue.query.count(), 0)

        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")
        self.assertEqual(coupon.status, "won")

    def test_lower_external_score_keeps_the_stored_final(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        db.session.add(TrackingMatchResult(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=self.now - dt.timedelta(minutes=40),
            home_score=3, away_score=1, finished=True,
            finish_marker=json.dumps(["F=True"]),
            finish_observed_at=self.now - dt.timedelta(minutes=20),
            last_seen_at=self.now - dt.timedelta(minutes=20)))
        db.session.commit()

        self.assertEqual(record_external_results([self.observation()]), 0)
        db.session.commit()
        stored = db.session.get(TrackingMatchResult, "766694859")
        self.assertEqual((stored.home_score, stored.away_score), (3, 1))
        self.assertEqual(VeritasReviewQueue.query.count(), 0)

        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")

    def test_equal_total_with_other_split_goes_to_review(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        db.session.add(TrackingMatchResult(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=self.now - dt.timedelta(minutes=40),
            home_score=2, away_score=1, finished=True,
            finish_marker=json.dumps(["F=True"]),
            finish_observed_at=self.now - dt.timedelta(minutes=20),
            last_seen_at=self.now - dt.timedelta(minutes=20)))
        db.session.commit()

        # 1-2 a le même total que 2-1 : le total ne désigne pas la vraie fin.
        self.assertEqual(record_external_results([self.observation(score_home=1, score_away=2)]), 0)
        db.session.commit()
        self.assertEqual((db.session.get(TrackingMatchResult, "766694859").home_score), 2)
        review = VeritasReviewQueue.query.filter_by(status="open").one()
        self.assertIn("contradictoires", review.reason)
        self.assertEqual(json.loads(review.detail)["observed"], [1, 2])

        # Le score prouvé par le flux règle la sélection, pas la contradiction.
        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")

    def test_external_api_fills_a_final_without_score(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        db.session.add(TrackingMatchResult(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=self.now - dt.timedelta(minutes=40),
            home_score=None, away_score=None, finished=True,
            finish_marker=json.dumps(["F=True"]),
            finish_observed_at=self.now - dt.timedelta(minutes=30),
            last_seen_at=self.now - dt.timedelta(minutes=30)))
        db.session.commit()

        self.assertEqual(record_external_results([self.observation()]), 1)
        db.session.commit()
        stored = db.session.get(TrackingMatchResult, "766694859")
        self.assertEqual((stored.home_score, stored.away_score), (2, 1))

        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")
        self.assertEqual(coupon.status, "won")

    def test_snapshot_never_creates_a_result(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        snapshot = self.observation(final_source="last_live_snapshot")
        self.assertEqual(record_external_results([snapshot]), 0)
        db.session.commit()
        self.assertIsNone(db.session.get(TrackingMatchResult, "766694859"))
        self.assertEqual(_settle_saved_rows(), 0)
        self.assertEqual(pick.status, "pending")

    def test_match_not_tracked_is_ignored(self):
        self.make_pick(kickoff=self.now - dt.timedelta(minutes=40))
        other = self.observation(id=999000111)
        self.assertEqual(record_external_results([other]), 0)
        db.session.commit()
        self.assertIsNone(db.session.get(TrackingMatchResult, "999000111"))

    def test_followed_match_receives_its_final(self):
        db.session.add(UserMatchFollow(
            user_id=7, match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions"))
        db.session.commit()

        self.assertEqual(record_external_results([self.observation()]), 1)
        db.session.commit()
        stored = db.session.get(TrackingMatchResult, "766694859")
        self.assertEqual((stored.home_score, stored.away_score), (2, 1))
        self.assertTrue(stored.finish_marker)

    def test_late_proof_upgrades_unverifiable_pick(self):
        coupon, pick = self.make_pick(kickoff=self.now - dt.timedelta(minutes=60))
        stored = TrackingMatchResult(
            match_id="766694859", home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=self.now - dt.timedelta(minutes=60),
            home_score=2, away_score=1, finished=False, last_seen_at=self.now - dt.timedelta(minutes=40))
        db.session.add(stored)
        db.session.commit()

        self.assertEqual(_resolve_vanished_picks(self.now), 1)
        db.session.commit()
        self.assertEqual(pick.status, "unverifiable")

        self.assertEqual(record_external_results([self.observation()]), 1)
        db.session.commit()
        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")
        self.assertEqual(coupon.status, "won")


    def make_other_pick(self, match_id, created_at, status="pending"):
        pick = TrackedPrediction(
            match_id=match_id, home="Arsenal", away="Lyon",
            league="FC 26. Ligue des champions", kickoff=created_at,
            market="1X2", market_key="1x2", selection="Arsenal", side="HOME",
            probability=0.55, engine="consensus-v1", source="coupon",
            status=status, created_at=created_at)
        db.session.add(pick)
        db.session.commit()
        return pick

    def test_open_ids_asks_recent_matches_before_the_old_file(self):
        # Le vieux dossier ne doit pas affamer le match du jour : un kickoff de
        # 6 h est déjà sorti de la fenêtre fraîche, un kickoff de 5 min y reste.
        old = self.now - dt.timedelta(hours=6)
        recent = self.now - dt.timedelta(minutes=5)
        self.make_other_pick("766694861", old)
        self.make_other_pick("766694860", recent)
        self.make_other_pick("766694862", recent, status="won")
        self.assertEqual(open_match_ids(), ["766694860", "766694861"])

    def test_open_ids_limits_the_share_left_to_the_old_file(self):
        for index in range(8):
            self.make_other_pick(f"old{index}",
                                 self.now - dt.timedelta(hours=5, minutes=index))
        self.make_other_pick("fresh", self.now - dt.timedelta(minutes=10))
        served = open_match_ids(limit=20)
        self.assertEqual(served[0], "fresh")
        self.assertEqual(len(served), 1 + tracking_service.PROOF_BACKLOG_QUOTA)
        # Dans le vieux dossier, c'est la plus longue attente qui passe en premier.
        self.assertEqual(served[1], "old7")

    def test_open_ids_serves_a_closed_selection_that_still_awaits_proof(self):
        # « non vérifiable » n'est pas une issue : la sélection reste réexaminable.
        self.make_other_pick("766694863", self.now, status="unverifiable")
        self.assertEqual(open_match_ids(), ["766694863"])

    def test_open_ids_stops_at_the_request_limit(self):
        base = self.now - dt.timedelta(hours=1)
        for index in range(4):
            self.make_other_pick(f"m{index}", base + dt.timedelta(minutes=index))
        self.assertEqual(open_match_ids(limit=2), ["m0", "m1"])

    def test_open_ids_fills_with_watched_matches_when_nothing_is_open(self):
        db.session.add(UserMatchFollow(user_id=7, match_id="766694900", home="PSG",
                                       away="Lyon", league="FC 26", kickoff=self.now))
        db.session.commit()
        self.assertEqual(open_match_ids(), ["766694900"])


class _FakeResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_server(row_by_id, errors_by_id=None):
    """Répond comme le service de résultats : une URL par identifiant, sans fenêtre."""
    calls = []

    def urlopen(request, timeout=None):
        url = request.full_url
        calls.append((url, request.get_header("X-api-key")))
        match_id = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("id", [""])[0]
        failure = (errors_by_id or {}).get(match_id)
        if failure is not None:
            raise failure
        row = row_by_id.get(match_id)
        return _FakeResponse({"total": 1 if row else 0, "data": [row] if row else []})

    urlopen.calls = calls
    return urlopen


class ByIdCase(unittest.TestCase):
    """Le chemin court : une preuve demandée par identifiant, jamais par fenêtre."""

    def test_the_request_names_the_id_and_carries_the_key_header(self):
        server = fake_server({"766694859": api_row()})
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            rows = results_api.fetch_by_id(766694859)

        self.assertEqual(len(rows), 1)
        url, key = server.calls[0]
        self.assertIn("id=766694859", url)
        self.assertNotIn("from=", url)
        self.assertEqual(key, results_api.DEFAULT_API_KEY)

    def test_collect_by_ids_separates_proofs_from_snapshots(self):
        rows = {
            "1": api_row(id=1),
            "2": api_row(id=2, final_source="last_live_snapshot"),
            "3": api_row(id=3, score_home=None),
        }
        server = fake_server(rows)
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            report = results_api.collect_by_ids(["1", "2", "3", "4"])

        self.assertEqual(report.attempted, 4)
        self.assertEqual(report.rows, 3)
        self.assertEqual(report.proofs, 1)
        self.assertEqual(report.snapshots, 1)
        self.assertEqual(report.rejected, 1)
        self.assertEqual(report.error, "")
        self.assertFalse(report.budget_exceeded)

    def test_an_unreachable_api_stops_the_loop_without_raising(self):
        server = fake_server({"1": api_row(id=1)},
                             errors_by_id={"2": urllib.error.URLError("connection refused")})
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            report = results_api.collect_by_ids(["1", "2", "3"])

        self.assertEqual(report.attempted, 2)
        self.assertEqual(report.proofs, 1)
        self.assertIn("connection refused", report.error)
        self.assertFalse(report.budget_exceeded)

    def test_a_revoked_key_is_named_as_a_key_problem_not_a_panic(self):
        forbidden = urllib.error.HTTPError("https://x", 403, "Forbidden", None,
                                            io.BytesIO(b""))
        server = fake_server({}, errors_by_id={"1": forbidden})
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            report = results_api.collect_by_ids(["1"])
        forbidden.close()

        self.assertIn("403", report.error)
        self.assertIn("révoquée", report.error)

    def test_an_exhausted_budget_leaves_the_rest_for_the_next_pass(self):
        server = fake_server({"1": api_row(id=1)})
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            report = results_api.collect_by_ids(["1", "2"], budget=0)

        self.assertTrue(report.budget_exceeded)
        self.assertEqual(report.attempted, 0)
        self.assertEqual(server.calls, [])

    def test_the_list_is_capped_before_any_request(self):
        rows = {str(index): api_row(id=index) for index in range(5)}
        server = fake_server(rows)
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            report = results_api.collect_by_ids([str(i) for i in range(5)], max_ids=2)

        self.assertEqual(report.attempted, 2)
        self.assertEqual(len(server.calls), 2)

    def test_no_ids_means_no_request(self):
        server = fake_server({})
        with mock.patch.object(results_api.urllib.request, "urlopen", new=server):
            report = results_api.collect_by_ids([])

        self.assertEqual(report.attempted, 0)
        self.assertEqual(server.calls, [])

    def test_the_window_pass_still_filters_on_start_at(self):
        seen = {}

        def urlopen(request, timeout=None):
            seen.update(urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query))
            return _FakeResponse({"total": 0, "data": []})

        with mock.patch.object(results_api.urllib.request, "urlopen", new=urlopen):
            results_api.collect(now=dt.datetime(2026, 11, 3, 12, 0, tzinfo=dt.timezone.utc))

        self.assertTrue(seen["from"][0].endswith("Z"))
        self.assertEqual(seen["limit"], ["1000"])


if __name__ == "__main__":
    unittest.main()
