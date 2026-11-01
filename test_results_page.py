"""Page Résultats : API externe en lecture et vérification des coupons."""

import datetime as dt
import json
import unittest
from unittest import mock

from flask import Flask

import api_routes
from api_routes import api_bp
from models import (db, TrackingCoupon, TrackedPrediction, TrackingMatchResult,
                    User, VeritasAuditLog)
from veritas import results_api


def api_row(match_id, home, away, league, **overrides):
    row = {
        "id": match_id, "home": home, "away": away, "league": league,
        "score_home": 2, "score_away": 1, "ht_home": 1, "ht_away": 0,
        "total_goals": 3, "result": "1",
        "final_source": "api_finished",
        "start_at": "2026-11-01T09:20:00+00:00",
        "saved_at": "2026-11-01T09:45:00+00:00",
    }
    row.update(overrides)
    return row


class ResultsPageCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            SECRET_KEY="test-secret",
        )
        db.init_app(self.app)
        self.app.register_blueprint(api_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        api_routes._results_cache.clear()
        self.user = User(username="joueur", email="joueur@example.com", password="x")
        self.other = User(username="autre", email="autre@example.com", password="x")
        db.session.add_all([self.user, self.other])
        db.session.commit()

    def tearDown(self):
        api_routes._results_cache.clear()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def client_for(self, user):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user.id
        return client

    def coupon(self, user, code, picks):
        coupon = TrackingCoupon(code=code, user_id=user.id, market="Automatique",
                                match_count=len(picks), status="pending")
        db.session.add(coupon)
        db.session.flush()
        for match_id, home, away in picks:
            db.session.add(TrackedPrediction(
                match_id=match_id, home=home, away=away, league="FC 26. Ligue des champions",
                market="1X2", market_key="1x2", selection=home, side="HOME",
                probability=0.55, fair_odds=1.81, book_odds=1.75,
                engine="consensus-v1", source="coupon", status="pending",
                coupon_id=coupon.id))
        db.session.commit()
        return coupon

    def test_results_require_a_session(self):
        response = self.app.test_client().get("/api/results")
        self.assertEqual(response.status_code, 401)

    def test_results_lists_every_match_as_a_result(self):
        now = results_api.utcnow()

        def stamp(minutes):
            return (now - dt.timedelta(minutes=minutes)).isoformat()

        rows = [
            api_row(1, "Arsenal", "Lyon", "FC 26. Ligue des champions",
                    final_source="last_live_snapshot", saved_at=stamp(60)),
            api_row(2, "Real", "Barca", "FC 26. Championnat du monde",
                    saved_at=stamp(30)),
            # Un relevé récent reste un résultat : la page ne connaît que
            # des matchs terminés, sans statut « en cours ».
            api_row(5, "Naples", "Latium", "FC 26. Championnat d'Italie",
                    final_source="last_live_snapshot", saved_at=stamp(2)),
            # Une source inconnue ne prouve pas que le match a eu lieu.
            api_row(3, "Rome", "Milan", "FC 26. Championnat d'Italie",
                    final_source="mystery"),
            # Un score illisible est écarté.
            api_row(4, "Paris", "Nice", "FC 26. Championnat de France",
                    score_home=None),
        ]
        with mock.patch.object(results_api, "fetch_rows", return_value=rows):
            response = self.client_for(self.user).get("/api/results")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        # Du plus récent au plus ancien, tous présentés comme des résultats.
        self.assertEqual([row["id"] for row in payload["results"]], ["5", "2", "1"])
        self.assertEqual(payload["results"][1]["state"], "final")
        self.assertEqual(payload["results"][0]["state"], "live")
        self.assertEqual(payload["counts"]["total"], 3)
        self.assertNotIn("live", payload["counts"])
        self.assertNotIn("provisional", payload["counts"])

    def test_results_filter_by_league_and_search(self):
        rows = [
            api_row(1, "Arsenal", "Lyon", "FC 26. Ligue des champions"),
            api_row(2, "Real", "Barca", "FC 26. Championnat du monde"),
        ]
        client = self.client_for(self.user)
        with mock.patch.object(results_api, "fetch_rows", return_value=rows):
            by_league = client.get("/api/results?league=FC%2026.%20Championnat%20du%20monde")
            by_search = client.get("/api/results?q=arsenal")
        self.assertEqual([row["id"] for row in by_league.get_json()["results"]], ["2"])
        self.assertEqual([row["id"] for row in by_search.get_json()["results"]], ["1"])
        self.assertEqual(sorted(by_league.get_json()["leagues"]),
                         ["FC 26. Championnat du monde", "FC 26. Ligue des champions"])

    def test_results_reject_an_invalid_date(self):
        response = self.client_for(self.user).get("/api/results?date=demain")
        self.assertEqual(response.status_code, 400)

    def test_results_report_an_api_outage(self):
        with mock.patch.object(results_api, "fetch_rows", side_effect=OSError("down")):
            response = self.client_for(self.user).get("/api/results")
        self.assertEqual(response.status_code, 503)
        self.assertIn("indisponible", response.get_json()["error"])

    def test_coupon_verification_shows_the_score_and_its_source(self):
        coupon = self.coupon(self.user, "SH-RES00001", [
            ("100", "Arsenal", "Lyon"),
            ("200", "Real", "Barca"),
            ("300", "Rome", "Milan"),
        ])
        db.session.add_all([
            TrackingMatchResult(
                match_id="100", home="Arsenal", away="Lyon", league="Ligue",
                home_score=2, away_score=1, finished=True,
                finish_marker=json.dumps(["F=True"]), last_seen_at=dt.datetime.utcnow()),
            TrackingMatchResult(
                match_id="200", home="Real", away="Barca", league="Ligue",
                home_score=3, away_score=0, finished=True,
                finish_marker=json.dumps(["final_source=api_finished"]),
                last_seen_at=dt.datetime.utcnow()),
        ])
        db.session.commit()

        payload = self.client_for(self.user).get("/api/results/coupons").get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(len(payload["coupons"]), 1)
        picks = {pick["match_id"]: pick for pick in payload["coupons"][0]["picks"]}
        self.assertEqual(picks["100"]["source"], "Flux 888Starz")
        self.assertEqual(picks["100"]["home_score"], 2)
        self.assertEqual(picks["200"]["source"], "API résultats")
        self.assertTrue(picks["200"]["finished"])
        self.assertEqual(picks["300"]["source"], "En attente")
        self.assertFalse(picks["300"]["finished"])

    def test_coupon_verification_flags_a_higher_score_correction(self):
        self.coupon(self.user, "SH-RES00002", [("400", "Arsenal", "Lyon")])
        db.session.add(TrackingMatchResult(
            match_id="400", home="Arsenal", away="Lyon", league="Ligue",
            home_score=2, away_score=1, finished=True,
            finish_marker=json.dumps(["F=True"]), last_seen_at=dt.datetime.utcnow()))
        db.session.add(VeritasAuditLog(
            event="result_score_corrected", entity_type="match", entity_id="400",
            payload=json.dumps({"stored": [1, 1], "adopted": [2, 1],
                                "rule": "total le plus élevé"})))
        db.session.commit()

        picks = (self.client_for(self.user).get("/api/results/coupons")
                 .get_json()["coupons"][0]["picks"])
        self.assertEqual(picks[0]["source"], "API résultats")
        self.assertTrue(picks[0]["corrected"])
        self.assertEqual(picks[0]["corrected_from"], [1, 1])
        self.assertEqual(picks[0]["corrected_to"], [2, 1])

    def test_coupon_verification_never_leaks_another_account(self):
        self.coupon(self.user, "SH-RES00003", [("500", "Arsenal", "Lyon")])
        self.coupon(self.other, "SH-RES00004", [("600", "Real", "Barca")])
        payload = self.client_for(self.user).get("/api/results/coupons").get_json()
        self.assertEqual([coupon["code"] for coupon in payload["coupons"]], ["SH-RES00003"])

    def test_app_config_publishes_release_notes(self):
        payload = self.app.test_client().get("/api/app/config").get_json()
        notes = payload["config"]["latest_android"]["notes"]
        self.assertTrue(notes)
        self.assertTrue(all(isinstance(note, str) and note.strip() for note in notes))


if __name__ == "__main__":
    unittest.main()
