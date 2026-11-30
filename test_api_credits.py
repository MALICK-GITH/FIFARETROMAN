"""Tests de l'API du journal de crédits, consommée par l'application mobile."""
import unittest

from flask import Flask

from api_routes import api_bp
from models import db, User, PredictionCreditBalance, PredictionCreditTransaction


class CreditsApiCase(unittest.TestCase):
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
        self.user = User(username="alice", email="alice@example.com", password="x")
        db.session.add(self.user)
        db.session.commit()
        db.session.add(PredictionCreditBalance(user_id=self.user.id, credits=6))
        db.session.add_all([
            PredictionCreditTransaction(user_id=self.user.id, amount=10,
                                        reason="admin_grant"),
            PredictionCreditTransaction(user_id=self.user.id, amount=-1,
                                        reason="prediction", match_id="m-1"),
            PredictionCreditTransaction(user_id=self.user.id, amount=-1,
                                        reason="coupon", match_id="c-1"),
            PredictionCreditTransaction(user_id=self.user.id, amount=-2,
                                        reason="admin_revoke"),
        ])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def client_for(self, user=None):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = (user or self.user).id
        return client

    def test_requires_authentication(self):
        response = self.app.test_client().get("/api/account/credits")
        self.assertEqual(response.status_code, 401)

    def test_history_exposes_labels_and_running_balance(self):
        payload = self.client_for().get("/api/account/credits").get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["available"], 6)
        self.assertEqual(payload["low_threshold"], 2)
        self.assertFalse(payload["low_credit"])
        self.assertEqual(payload["totals"],
                         {"earned": 10, "spent": 4, "count": 4})
        rows = payload["transactions"]
        self.assertEqual([row["amount"] for row in rows], [-2, -1, -1, 10])
        self.assertEqual([row["balance_after"] for row in rows], [6, 8, 9, 10])
        self.assertEqual(rows[1]["reason_label"], "Génération de coupon")
        self.assertEqual(rows[3]["reason_label"], "Crédits ajoutés")
        self.assertEqual(rows[3]["direction"], "credit")
        self.assertEqual(rows[0]["direction"], "debit")

    def test_second_page_keeps_correct_balance(self):
        payload = self.client_for().get(
            "/api/account/credits?page=2&limit=2").get_json()
        rows = payload["transactions"]
        self.assertEqual([row["amount"] for row in rows], [-1, 10])
        self.assertEqual([row["balance_after"] for row in rows], [9, 10])
        self.assertEqual(payload["pagination"]["total"], 4)

    def test_direction_filter(self):
        debits = self.client_for().get(
            "/api/account/credits?direction=debit").get_json()["transactions"]
        self.assertEqual([row["amount"] for row in debits], [-2, -1, -1])
        credits = self.client_for().get(
            "/api/account/credits?direction=credit").get_json()["transactions"]
        self.assertEqual([row["amount"] for row in credits], [10])

    def test_low_credit_flag_when_balance_is_two(self):
        db.session.query(PredictionCreditBalance).filter_by(
            user_id=self.user.id).update({"credits": 2})
        db.session.commit()
        payload = self.client_for().get("/api/account/credits").get_json()
        self.assertTrue(payload["low_credit"])
        self.assertFalse(payload["exhausted"])

    def test_csv_export(self):
        response = self.client_for().get("/api/account/credits/export.csv")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.headers["Content-Type"])
        self.assertIn("attachment", response.headers["Content-Disposition"])
        body = response.get_data(as_text=True)
        self.assertTrue(body.startswith("\ufeff"))
        lines = body.lstrip("\ufeff").strip().splitlines()
        self.assertEqual(lines[0],
                         "Date (UTC);Type;Libellé;Montant;Solde après;Match")
        self.assertEqual(len(lines), 5)
        self.assertIn("Analyse de match", body)
        self.assertIn("Génération de coupon", body)
        self.assertIn("Crédits retirés", body)

    def test_csv_export_requires_authentication(self):
        response = self.app.test_client().get("/api/account/credits/export.csv")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
