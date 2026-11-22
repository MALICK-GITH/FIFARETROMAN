"""Ingestion VERITAS en SQLite mémoire ; zéro import fifa1/cron/.env."""
import datetime as dt
import io
import json
import unittest
import urllib.parse
from types import SimpleNamespace
from unittest.mock import patch

from coupon_results_worker import Config, Worker

from flask import Flask, request

from coupon_results_routes import register_coupon_results_routes
from models import (db, TrackingCoupon, TrackingMatchResult, TrackedPrediction,
                    Notification, VeritasJobLock, VeritasResultSource,
                    VeritasReviewQueue, VeritasSettlement)
from veritas import store


class RoutesTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://",
                               SQLALCHEMY_TRACK_MODIFICATIONS=False)
        db.init_app(self.app)
        register_coupon_results_routes(self.app,
            lambda: request.headers.get("X-Cron-Secret") == "x" * 40)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.client = self.app.test_client()
        self.headers = {"X-Cron-Secret": "x" * 40}
        self.now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        self.kickoff = self.now - dt.timedelta(hours=3)
        self.push_patch = patch("coupon_results_routes.notify_settled_coupons")
        self.push = self.push_patch.start()
        self.coupon = self.make_coupon("SH-REAL")
        self.pick = self.make_pick(self.coupon, "772297185")
        self.virtual_coupon = self.make_coupon("SH-VIRTUAL")
        self.virtual = self.make_pick(self.virtual_coupon, "999999", engine="Solana PES")
        db.session.commit()

    def tearDown(self):
        self.push_patch.stop()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_coupon(self, code):
        coupon = TrackingCoupon(code=code, user_id=7, market="1X2", match_count=1)
        db.session.add(coupon)
        db.session.flush()
        return coupon

    def make_pick(self, coupon, match_id, engine="CALIBRE 1.0"):
        pick = TrackedPrediction(match_id=match_id, home="Al Masry",
            away="Assiout Petroleum", league="Égypte. Coupe", kickoff=self.kickoff,
            market="1X2", market_key="1x2", selection="Al Masry", side="HOME",
            probability=0.7, source="coupon", engine=engine,
            coupon_id=coupon.id, status="pending")
        db.session.add(pick)
        db.session.flush()
        return pick

    def raw(self, **changes):
        row = {"id": 772297185, "sportId": 1, "champId": 148731,
               "champName": "Égypte. Coupe", "opp1": "Al Masry",
               "opp2": "Assiout Petroleum", "opp1Ids": [123], "opp2Ids": [456],
               "score": "3:0 (2:0,1:0)", "dopInfo": "", "subGame": [],
               "dateStart": int(self.kickoff.replace(tzinfo=dt.timezone.utc).timestamp()),
               "isCyber": False}
        row.update(changes)
        return row

    def post(self, rows):
        return self.client.post("/cron/coupon-results/ingest",
                                json={"rows": rows}, headers=self.headers)

    def test_authentication_required_for_both_routes(self):
        self.assertEqual(self.client.get("/cron/coupon-results/refs").status_code, 401)
        self.assertEqual(self.client.post("/cron/coupon-results/ingest",
            json={"rows": []}).status_code, 401)
        self.assertEqual(VeritasJobLock.query.count(), 0)

    def test_refs_are_real_coupons_only_and_preserve_exact_id(self):
        payload = self.client.get("/cron/coupon-results/refs", headers=self.headers).get_json()
        self.assertEqual([ref["match_id"] for ref in payload["items"]], ["772297185"])
        self.assertEqual(payload["items"][0]["kickoff_ts"], self.raw()["dateStart"])
        self.assertEqual(payload["next_cursor"], self.pick.id)
        self.assertEqual(VeritasJobLock.query.count(), 0)

    def test_cursor_wraps_to_old_unresolved_picks(self):
        response = self.client.get("/cron/coupon-results/refs?after=999999", headers=self.headers)
        self.assertEqual(response.get_json()["items"][0]["match_id"], self.pick.match_id)
        self.assertEqual(self.client.get("/cron/coupon-results/refs?after=-1",
                                        headers=self.headers).status_code, 400)

    def test_won_pick_uses_existing_settlement_and_notification(self):
        response = self.post([self.raw()])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["settled"], 1)
        db.session.refresh(self.pick)
        db.session.refresh(self.coupon)
        self.assertEqual(self.pick.status, "won")
        self.assertEqual((self.pick.home_score, self.pick.away_score), (3, 0))
        self.assertEqual(self.coupon.status, "won")
        self.assertEqual(VeritasSettlement.query.count(), 1)
        self.assertEqual(VeritasResultSource.query.count(), 1)
        self.assertEqual(Notification.query.count(), 1)
        self.assertEqual(len(self.push.call_args.args[0]), 1)
        self.assertEqual(VeritasJobLock.query.count(), 0)

    def test_english_worker_round_trip_uses_saved_identity_and_raw_rows(self):
        self.pick.league = "Egypt Cup"
        self.pick.away = "Asyut Petroleum"
        db.session.commit()
        raw = self.raw(champName=self.pick.league, opp2=self.pick.away)
        posted = []

        def backend_request(path, payload=None):
            if payload is None:
                response = self.client.get(path, headers=self.headers)
            else:
                posted.append(payload)
                response = self.client.post(path, json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            return response.get_json()

        def source_request(req, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
            english = query["lng"] == ["en"]
            if "champId" in query:
                rows = [raw if english else self.raw()]
            else:
                rows = [{"id": 148731, "name": "Egypt Cup" if english else "Coupe d'Égypte",
                         "sportId": 1}]
            return io.BytesIO(json.dumps({"count": len(rows), "items": rows}).encode())

        worker = Worker(Config("https://example.invalid", "x" * 40),
                        backend=SimpleNamespace(request=backend_request))
        with patch("veritas.starz_results.urllib.request.urlopen", side_effect=source_request):
            result = worker.tick()
        self.assertEqual(result["settled"], 1)
        self.assertEqual(posted, [{"rows": [raw]}])
        db.session.refresh(self.pick)
        self.assertEqual(self.pick.status, "won")
        self.assertEqual((self.pick.home_score, self.pick.away_score), (3, 0))
        self.assertEqual(self.virtual.status, "pending")
        self.assertEqual(VeritasSettlement.query.count(), 1)
        self.assertEqual(Notification.query.count(), 1)

    def test_english_extra_time_and_shootout_are_revalidated_at_ingestion(self):
        self.pick.league = "Egypt Cup"
        self.pick.away = "Asyut Petroleum"
        db.session.commit()
        raw = self.raw(champName=self.pick.league, opp2=self.pick.away,
                       score="2:1 (1:0,0:1,0:0,1:0)", subGame=[
                           {"title": "Extra-Time", "score": "0:0 (0:0,0:0)"},
                           {"title": "Penalty Shootout", "score": "5:3 (5:3)"}])
        response = self.post([raw])
        self.assertEqual(response.get_json()["settled"], 1)
        db.session.refresh(self.pick)
        self.assertEqual(self.pick.status, "lost")
        self.assertEqual((self.pick.home_score, self.pick.away_score), (1, 1))
        self.assertEqual(self.virtual.status, "pending")

    def test_repeat_does_not_duplicate_settlement_or_notification(self):
        self.post([self.raw()])
        self.post([self.raw()])
        self.assertEqual(VeritasSettlement.query.count(), 1)
        self.assertEqual(Notification.query.count(), 1)
        self.assertEqual(self.push.call_args.args[0], [])

    def test_other_world_and_coupon_remain_untouched(self):
        self.virtual.status = "won"  # Son coupon reste pending volontairement.
        db.session.commit()
        self.post([self.raw()])
        db.session.refresh(self.virtual_coupon)
        self.assertEqual(self.virtual.status, "won")
        self.assertEqual(self.virtual_coupon.status, "pending")
        self.assertIsNone(db.session.get(TrackingMatchResult, self.virtual.match_id))

    def test_shared_id_with_virtual_is_rejected(self):
        self.virtual.match_id = self.pick.match_id
        db.session.commit()
        report = self.post([self.raw()]).get_json()
        self.assertEqual(report["settled"], 0)
        self.assertEqual(report["rejected"], 1)
        self.assertEqual(TrackingMatchResult.query.count(), 0)

    def test_empty_results_never_apply_vanished_rules(self):
        self.post([])
        self.assertEqual(self.pick.status, "pending")
        self.assertEqual(self.virtual.status, "pending")
        self.assertEqual(Notification.query.count(), 0)
        self.assertEqual(VeritasJobLock.query.count(), 0)

    def test_wrong_id_does_not_fall_back_to_names(self):
        report = self.post([self.raw(id=111111)]).get_json()
        self.assertEqual(report["settled"], 0)
        self.assertEqual(self.pick.status, "pending")
        self.assertEqual(TrackingMatchResult.query.count(), 0)

    def test_cyber_incomplete_or_cancelled_rows_do_not_settle(self):
        for changes in ({"isCyber": True}, {"score": "3:0"},
                        {"dopInfo": "Match abandonné"}, {"opp1Ids": [1, 2]}):
            report = self.post([self.raw(**changes)]).get_json()
            self.assertEqual(report["settled"], 0)
            self.assertEqual(self.pick.status, "pending")
        self.assertEqual(TrackingMatchResult.query.count(), 0)

    def test_extra_time_is_not_used_for_90_minute_winner(self):
        response = self.post([self.raw(score="1:0 (0:0,0:0,1:0)", subGame=[
            {"title": "Temps supplémentaire", "score": "1:0 (0:0,1:0)"}])])
        self.assertEqual(response.get_json()["settled"], 1)
        db.session.refresh(self.pick)
        self.assertEqual(self.pick.status, "lost")
        self.assertEqual((self.pick.home_score, self.pick.away_score), (0, 0))

    def test_conflicting_final_goes_to_review_instead_of_larger_total(self):
        db.session.add(TrackingMatchResult(match_id=self.pick.match_id,
            home=self.pick.home, away=self.pick.away, league=self.pick.league,
            kickoff=self.kickoff, home_score=0, away_score=1,
            finished=True, finish_marker='["F=True"]', last_seen_at=self.now))
        db.session.commit()
        report = self.post([self.raw()]).get_json()
        db.session.refresh(self.pick)
        self.assertEqual(report["review"], 1)
        self.assertEqual(self.pick.status, "review_required")
        self.assertEqual(db.session.get(TrackingMatchResult, self.pick.match_id).home_score, 0)
        self.assertEqual(Notification.query.count(), 0)

    def test_conflicting_finals_in_one_batch_never_settle_by_order(self):
        rows = [self.raw(), self.raw(score="0:1 (0:0,0:1)")]
        response = self.post(rows)
        report = response.get_json()
        db.session.refresh(self.pick)
        self.assertEqual(report["settled"], 0)
        self.assertEqual(report["review"], 1)
        self.assertEqual(self.pick.status, "review_required")
        self.assertEqual(VeritasSettlement.query.count(), 0)
        self.assertEqual(VeritasResultSource.query.count(), 2)
        self.assertEqual(TrackingMatchResult.query.count(), 0)
        self.assertEqual(Notification.query.count(), 0)

    def test_conflict_stays_in_review_on_later_single_result(self):
        self.post([self.raw(), self.raw(score="0:1 (0:0,0:1)")])
        report = self.post([self.raw()]).get_json()
        db.session.refresh(self.pick)
        self.assertEqual(report["settled"], 0)
        self.assertEqual(report["review"], 1)
        self.assertEqual(self.pick.status, "review_required")
        self.assertEqual(VeritasReviewQueue.query.filter_by(status="open").count(), 1)
        self.assertEqual(VeritasSettlement.query.count(), 0)
        self.assertEqual(TrackingMatchResult.query.count(), 0)
        self.assertEqual(Notification.query.count(), 0)

    def test_new_leg_cannot_bypass_an_open_match_review(self):
        self.post([self.raw(), self.raw(score="0:1 (0:0,0:1)")])
        another_coupon = self.make_coupon("SH-SAME-MATCH")
        another_pick = self.make_pick(another_coupon, self.pick.match_id)
        db.session.commit()
        report = self.post([self.raw()]).get_json()
        db.session.refresh(another_pick)
        self.assertEqual(report["settled"], 0)
        self.assertEqual(another_pick.status, "review_required")
        self.assertEqual(VeritasSettlement.query.count(), 0)
        self.assertEqual(Notification.query.count(), 0)

    def test_resolved_review_allows_a_fresh_valid_result(self):
        self.post([self.raw(), self.raw(score="0:1 (0:0,0:1)")])
        review = VeritasReviewQueue.query.one()
        store.resolve_review(db.session, review.id, "Score à 90 minutes vérifié : 3-0")
        db.session.commit()
        report = self.post([self.raw()]).get_json()
        db.session.refresh(self.pick)
        self.assertEqual(report["settled"], 1)
        self.assertEqual(self.pick.status, "won")
        self.assertEqual(VeritasReviewQueue.query.filter_by(status="open").count(), 0)

    def test_stored_league_mismatch_is_not_overwritten(self):
        previous = TrackingMatchResult(match_id=self.pick.match_id,
            home=self.pick.home, away=self.pick.away, league="FC 26. Ligue des champions",
            kickoff=self.kickoff, home_score=3, away_score=0,
            finished=True, finish_marker='["F=True"]', last_seen_at=self.now)
        db.session.add(previous)
        db.session.commit()
        report = self.post([self.raw()]).get_json()
        db.session.refresh(previous)
        self.assertEqual(report["settled"], 0)
        self.assertEqual(report["review"], 1)
        self.assertEqual(previous.league, "FC 26. Ligue des champions")
        self.assertEqual(VeritasSettlement.query.count(), 0)
        self.assertEqual(Notification.query.count(), 0)

    def test_stored_kickoff_mismatch_is_not_overwritten(self):
        previous_kickoff = self.kickoff - dt.timedelta(days=1)
        previous = TrackingMatchResult(match_id=self.pick.match_id,
            home=self.pick.home, away=self.pick.away, league=self.pick.league,
            kickoff=previous_kickoff, home_score=3, away_score=0,
            finished=True, finish_marker='["F=True"]', last_seen_at=self.now)
        db.session.add(previous)
        db.session.commit()
        report = self.post([self.raw()]).get_json()
        db.session.refresh(previous)
        self.assertEqual(report["settled"], 0)
        self.assertEqual(report["review"], 1)
        self.assertEqual(previous.kickoff, previous_kickoff)
        self.assertEqual(VeritasSettlement.query.count(), 0)

    def test_notification_failure_after_commit_does_not_claim_rollback(self):
        self.push.side_effect = ImportError("notification module unavailable")
        response = self.post([self.raw()])
        self.assertEqual(response.status_code, 200)
        report = response.get_json()
        self.assertEqual(report["settled"], 1)
        self.assertTrue(report["notification_dispatch_failed"])
        db.session.refresh(self.pick)
        self.assertEqual(self.pick.status, "won")
        self.assertEqual(Notification.query.count(), 1)
        self.assertEqual(VeritasSettlement.query.count(), 1)
        self.assertEqual(VeritasJobLock.query.count(), 0)

    def test_cleanup_failure_after_commit_does_not_claim_rollback_or_skip_push(self):
        with patch("coupon_results_routes.store.release_lock", side_effect=RuntimeError("cleanup")):
            response = self.post([self.raw()])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["settled"], 1)
        self.assertTrue(response.get_json()["lock_cleanup_failed"])
        db.session.refresh(self.pick)
        self.assertEqual(self.pick.status, "won")
        self.assertEqual(Notification.query.count(), 1)
        self.assertEqual(len(self.push.call_args.args[0]), 1)

    def test_lock_busy_is_202_without_any_settlement(self):
        owner = store.acquire_lock(db.session)
        try:
            response = self.post([self.raw()])
            self.assertEqual(response.status_code, 202)
            self.assertTrue(response.get_json()["busy"])
            self.assertEqual(VeritasSettlement.query.count(), 0)
        finally:
            store.release_lock(db.session, owner=owner)

    def test_error_rolls_back_before_releasing_lock(self):
        with patch("coupon_results_routes._refresh_coupons", side_effect=RuntimeError("test")):
            response = self.post([self.raw()])
        self.assertEqual(response.status_code, 500)
        db.session.refresh(self.pick)
        self.assertEqual(self.pick.status, "pending")
        self.assertEqual(VeritasSettlement.query.count(), 0)
        self.assertEqual(TrackingMatchResult.query.count(), 0)
        self.assertEqual(Notification.query.count(), 0)
        self.assertEqual(VeritasJobLock.query.count(), 0)
        self.push.assert_not_called()

    def test_first_loss_keeps_other_legs_open_then_announces_final_checks(self):
        self.make_pick(self.coupon, "772297187")
        db.session.commit()
        self.post([self.raw(score="0:1 (0:0,0:1)")])
        db.session.refresh(self.coupon)
        self.assertEqual(self.coupon.status, "lost")
        remaining = TrackedPrediction.query.filter_by(match_id="772297187").one()
        self.assertEqual(remaining.status, "pending")
        self.post([self.raw(id=772297187)])
        db.session.refresh(remaining)
        self.assertEqual(remaining.status, "won")
        self.assertEqual(Notification.query.count(), 2)
        self.assertIn("vérification terminée", self.push.call_args.args[0][0]["title"])
        self.post([self.raw(id=772297187)])
        self.assertEqual(Notification.query.count(), 2)

    def test_invalid_batch_and_body_limits(self):
        self.assertEqual(self.post([None]).status_code, 400)
        self.assertEqual(self.post([self.raw()] * 101).status_code, 400)
        response = self.client.post("/cron/coupon-results/ingest",
            data="x" * (512 * 1024 + 1), headers=self.headers)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(TrackingMatchResult.query.count(), 0)


if __name__ == "__main__":
    unittest.main()
