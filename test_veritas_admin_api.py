"""Tests des routes d'administration VERITAS (rapport, revues, garde admin)."""

import unittest

from flask import Flask

from api_routes import api_bp
from models import db, TrackedPrediction, User, VeritasReviewQueue
from veritas import store


class AdminApiCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        self.app.config["SECRET_KEY"] = "test-secret"
        db.init_app(self.app)
        self.app.register_blueprint(api_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.admin = self.make_user("root", admin=True)
        self.member = self.make_user("member", admin=False)
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_user(self, username, admin=False):
        user = User(username=username, password="x", is_admin=admin, is_active=True)
        user.set_password("motdepasse123")
        db.session.add(user)
        db.session.commit()
        return user

    def login(self, user):
        with self.client.session_transaction() as session:
            session["user_id"] = user.id
            session["username"] = user.username

    def make_pick(self, status="won", **overrides):
        values = {
            "match_id": "766543294", "home": "A", "away": "B",
            "league": "FC 26. 5x5 Rush. Superleague", "market": "1X2", "market_key": "1x2",
            "selection": "A", "side": "HOME", "probability": 0.55,
            "fair_odds": 1.81, "book_odds": 1.75, "engine": "consensus-v1",
            "source": "auto", "status": status,
        }
        values.update(overrides)
        pick = TrackedPrediction(**values)
        db.session.add(pick)
        db.session.commit()
        return pick

    def test_report_requires_admin(self):
        self.login(self.member)
        response = self.client.get("/api/admin/veritas/report")
        self.assertEqual(response.status_code, 403)
        self.client.get("/api/admin/veritas/reviews")
        self.assertEqual(response.status_code, 403)

    def test_report_and_overview(self):
        self.make_pick(status="won")
        self.make_pick(status="pending")
        self.login(self.admin)
        response = self.client.get("/api/admin/veritas/report")
        self.assertEqual(response.status_code, 200)
        report = response.get_json()["report"]
        self.assertEqual(report["summary"]["total"], 2)
        self.assertEqual(report["summary"]["decided"], 1)
        overview = self.client.get("/api/admin/overview").get_json()["overview"]["veritas"]
        self.assertEqual(overview["predictions"], 2)
        self.assertEqual(overview["open_reviews"], 0)

    def test_review_resolution_flow(self):
        pick = self.make_pick(status="review_required")
        item, _ = store.enqueue_review(db.session, pick.match_id, "score contradictoire",
                                       prediction_id=pick.id)
        db.session.commit()
        self.login(self.admin)
        listing = self.client.get("/api/admin/veritas/reviews?status=open").get_json()["reviews"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(listing[0]["prediction_id"], pick.id)
        missing = self.client.post(f"/api/admin/veritas/reviews/{item.id}/resolve", json={})
        self.assertEqual(missing.status_code, 400)
        response = self.client.post(f"/api/admin/veritas/reviews/{item.id}/resolve",
                                    json={"resolution": "Score confirmé par deux relevés"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["review"]["status"], "resolved")
        self.assertEqual(VeritasReviewQueue.query.filter_by(status="open").count(), 0)
        again = self.client.post(f"/api/admin/veritas/reviews/{item.id}/resolve",
                                 json={"resolution": "doublon"})
        self.assertEqual(again.status_code, 404)

    def test_settlement_history_is_read_only(self):
        pick = self.make_pick(status="won")
        self.login(self.admin)
        response = self.client.get(f"/api/admin/veritas/settlements?prediction_id={pick.id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["settlements"], [])
        self.assertEqual(self.client.get("/api/admin/veritas/audit").status_code, 200)


if __name__ == "__main__":
    unittest.main()
