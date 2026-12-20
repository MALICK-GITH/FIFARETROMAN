"""Le dashboard admin ne charge jamais les photos binaires des comptes."""

import datetime as dt
import unittest
from unittest import mock

from flask import Flask
from sqlalchemy import event

from admin_routes import ADMIN_USERS_TEMPLATE, admin_bp
from models import db, Notification, PredictionCreditBalance, User

DASHBOARD_PAGE = """{{ total_users }}|{{ active_users }}|{{ inactive_users }}|{{ total_credits }}|{{ new_users_today }}|{{ unread_notifications }}
{% for u in users %}[{{ u.id }}:{{ u.username }}:{{ 'photo' if u.has_profile_photo_data else 'none' }}:{{ credit_balances.get(u.id, 0) }}]{% endfor %}"""


class AdminDashboardCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            SECRET_KEY="test-secret",
        )
        db.init_app(self.app)
        self.app.register_blueprint(admin_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        now = dt.datetime.utcnow()
        self.admin = User(
            username="root", email="root@example.com", password="x",
            is_admin=True, created_at=now, profile_photo_data=b"admin-photo")
        self.member = User(
            username="membre", email="member@example.com", password="x",
            created_at=now - dt.timedelta(days=1),
            profile_photo_data=b"x" * 2_000_000)
        db.session.add_all([self.admin, self.member])
        db.session.flush()
        db.session.add(PredictionCreditBalance(user_id=self.member.id, credits=5))
        db.session.add(Notification(
            user_id=self.member.id, title="Test", message="Message",
            notification_type="info", is_read=False,
            created_by=self.admin.id))
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def client_for(self, user):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = user.id
        return client

    def test_dashboard_lists_accounts_without_selecting_photo_blobs(self):
        statements = []

        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(db.engine, "before_cursor_execute", capture)
        try:
            with mock.patch("admin_routes.get_admin_template",
                            return_value=DASHBOARD_PAGE):
                response = self.client_for(self.admin).get("/admin/dashboard")
        finally:
            event.remove(db.engine, "before_cursor_execute", capture)

        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("2|2|0|5|1|1", page)
        self.assertIn(f":membre:photo:5", page)
        self.assertTrue(any("has_profile_photo_data" in sql for sql in statements))
        self.assertFalse(any("users.profile_photo_data AS " in sql for sql in statements))

    def test_users_page_lists_accounts(self):
        with mock.patch("admin_routes.get_admin_template",
                        return_value=ADMIN_USERS_TEMPLATE):
            response = self.client_for(self.admin).get("/admin/users")
        self.assertEqual(response.status_code, 200)
        self.assertIn("membre", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
