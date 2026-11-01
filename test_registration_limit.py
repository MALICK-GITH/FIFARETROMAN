"""Tests de la limite d'inscription par téléphone et de l'essai unique."""

import unittest

from flask import Flask

import user_routes
from models import db, FreePredictionAccess, RegistrationAttempt, User
from prediction_access import prediction_access_for, record_free_prediction
from registration_guard import (
    DEVICE_COOKIE, MAX_ACCOUNTS_PER_DEVICE, MAX_ACCOUNTS_PER_IP, attach_device_identity,
    client_ip, normalize_device_key, persist_device_cookie, trial_already_used,
)
from user_routes import user_bp

DEVICE_A = "11111111-1111-4111-8111-111111111111"
DEVICE_B = "22222222-2222-4222-8222-222222222222"


class RegistrationCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            SECRET_KEY="test-secret",
        )
        db.init_app(self.app)
        self.app.register_blueprint(user_bp)
        self.app.add_url_rule("/", "home", lambda: "ok")
        self.app.before_request(attach_device_identity)
        self.app.after_request(persist_device_cookie)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self._template = user_routes.get_template
        user_routes.get_template = lambda name: "<html>{{ error or '' }}</html>"

    def tearDown(self):
        user_routes.get_template = self._template
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def post_registration(self, client=None, username="alice", device=DEVICE_A,
                          ip="8.8.8.8", as_json=False):
        headers = {"X-Forwarded-For": ip}
        if device:
            headers["X-Device-Id"] = device
        if as_json:
            headers["Accept"] = "application/json"
        return (client or self.app.test_client()).post("/register", data={
            "username": username,
            "email": f"{username}@example.com",
            "password": "secret123",
            "confirm_password": "secret123",
        }, headers=headers, follow_redirects=False)

    def test_two_accounts_per_device_then_blocked(self):
        self.assertEqual(self.post_registration(username="alice").status_code, 302)
        self.assertEqual(self.post_registration(username="bob").status_code, 302)
        blocked = self.post_registration(username="carol", as_json=True)
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("2 comptes", blocked.get_json()["error"])
        self.assertIsNone(User.query.filter_by(username="carol").first())
        self.assertEqual(
            User.query.filter_by(device_key=DEVICE_A).count(), MAX_ACCOUNTS_PER_DEVICE)
        attempt = RegistrationAttempt.query.one()
        self.assertEqual(attempt.reason, "device")
        self.assertEqual(attempt.username, "carol")

    def test_the_trace_is_written_even_for_an_html_client(self):
        self.post_registration(username="alice")
        self.post_registration(username="bob")
        blocked = self.post_registration(username="carol")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("2 comptes", blocked.get_data(as_text=True))

    def test_another_device_still_registers(self):
        self.post_registration(username="alice", device=DEVICE_A)
        self.post_registration(username="bob", device=DEVICE_A)
        allowed = self.post_registration(username="carol", device=DEVICE_B)
        self.assertEqual(allowed.status_code, 302)

    def test_ip_limit_backs_up_cleared_cookies(self):
        for index in range(MAX_ACCOUNTS_PER_IP):
            response = self.post_registration(
                username=f"user{index}", device=f"3333333{index}-3333-4333-8333-333333333333")
            self.assertEqual(response.status_code, 302)
        blocked = self.post_registration(
            username="userx", device="44444444-4444-4444-8444-444444444444", as_json=True)
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("connexion Internet", blocked.get_json()["error"])
        self.assertEqual(RegistrationAttempt.query.one().reason, "ip")

    def test_device_cookie_is_issued_then_reused(self):
        client = self.app.test_client()
        page = client.get("/register")
        cookie = page.headers.get("Set-Cookie", "")
        self.assertIn(DEVICE_COOKIE, cookie)
        key = cookie.split(DEVICE_COOKIE + "=", 1)[1].split(";", 1)[0]
        self.assertTrue(normalize_device_key(key))
        self.assertEqual(self.post_registration(client=client, username="alice", device=None).status_code, 302)
        self.assertEqual(self.post_registration(client=client, username="bob", device=None).status_code, 302)
        self.assertEqual(self.post_registration(client=client, username="carol", device=None).status_code, 429)
        self.assertEqual(User.query.filter_by(username="alice").one().device_key, key)

    def test_invalid_device_header_is_never_stored_as_is(self):
        response = self.post_registration(username="alice", device="not a device id with spaces")
        self.assertEqual(response.status_code, 302)
        # Un identifiant refusé est remplacé par une clé opaque générée côté serveur.
        stored = User.query.filter_by(username="alice").one().device_key
        self.assertNotEqual(stored, "not a device id with spaces")
        self.assertTrue(normalize_device_key(stored))

    def test_login_links_an_old_account_to_the_phone(self):
        user = User(username="legacy", email="legacy@example.com", password="x")
        user.set_password("secret123")
        db.session.add(user)
        db.session.commit()
        response = self.app.test_client().post("/login", data={
            "username": "legacy", "password": "secret123",
        }, headers={"X-Device-Id": DEVICE_A}, follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.query.filter_by(username="legacy").one().device_key, DEVICE_A)


class ClientAddressCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)

    def test_proxy_chain_keeps_the_first_public_address(self):
        with self.app.test_request_context(
                "/register", headers={"X-Forwarded-For": "falsified, 8.8.8.8, 10.0.0.5"}):
            self.assertEqual(client_ip(), "8.8.8.8")

    def test_internal_proxy_never_becomes_everyone_address(self):
        with self.app.test_request_context(
                "/register", headers={"X-Forwarded-For": "10.0.0.5, 10.0.0.6"},
                environ_base={"REMOTE_ADDR": "192.0.2.44"}):
            self.assertEqual(client_ip(), "192.0.2.44")

    def test_device_keys_are_validated(self):
        self.assertEqual(normalize_device_key(" abcdefgh1234 "), "abcdefgh1234")
        self.assertIsNone(normalize_device_key("short"))
        self.assertIsNone(normalize_device_key("x" * 81))
        self.assertIsNone(normalize_device_key("identifiant avec espaces"))


class DeviceTrialCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.first = User(username="first", email="first@example.com", password="x",
                          device_key=DEVICE_A)
        self.second = User(username="second", email="second@example.com", password="x",
                           device_key=DEVICE_A)
        self.neighbour = User(username="neighbour", email="n@example.com", password="x",
                              device_key=DEVICE_B)
        self.legacy = User(username="legacy", email="legacy@example.com", password="x")
        db.session.add_all([self.first, self.second, self.neighbour, self.legacy])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_first_account_receives_the_trial(self):
        self.assertEqual(prediction_access_for(self.first, "match-1"), "trial")
        self.assertTrue(record_free_prediction(self.first, "match-1"))
        self.assertEqual(prediction_access_for(self.first, "match-2"), "no_credits")

    def test_second_account_on_the_same_phone_has_no_trial(self):
        record_free_prediction(self.first, "match-1")
        self.assertEqual(prediction_access_for(self.second, "match-2"), "no_credits")
        self.assertFalse(record_free_prediction(self.second, "match-2"))
        self.assertIsNone(FreePredictionAccess.query.filter_by(user_id=self.second.id).first())

    def test_another_phone_keeps_its_own_trial(self):
        record_free_prediction(self.first, "match-1")
        self.assertEqual(prediction_access_for(self.neighbour, "match-1"), "trial")
        self.assertTrue(record_free_prediction(self.neighbour, "match-1"))

    def test_old_account_without_device_key_keeps_a_trial(self):
        record_free_prediction(self.first, "match-1")
        self.assertEqual(prediction_access_for(self.legacy, "match-1"), "trial")
        self.assertTrue(record_free_prediction(self.legacy, "match-1"))

    def test_trial_status_covers_the_whole_phone(self):
        record_free_prediction(self.first, "match-1")
        self.assertTrue(trial_already_used(self.second))
        self.assertFalse(trial_already_used(self.neighbour))

    def test_admin_is_unlimited(self):
        self.first.is_admin = True
        self.assertEqual(prediction_access_for(self.first, "match-9"), "unlimited")
        self.assertTrue(record_free_prediction(self.first, "match-9"))

    def test_credits_still_unlock_a_second_account(self):
        from models import PredictionCreditBalance
        record_free_prediction(self.first, "match-1")
        db.session.add(PredictionCreditBalance(user_id=self.second.id, credits=1))
        db.session.commit()
        self.assertEqual(prediction_access_for(self.second, "match-2"), "credit")


if __name__ == "__main__":
    unittest.main()
