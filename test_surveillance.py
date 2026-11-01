"""Tests de la surveillance quotidienne : présence, rapport, endpoints."""

import datetime as dt
import unittest

from flask import Flask

from api_routes import api_bp
from models import (
    db, User, SystemLog, PredictionConsultation, FreePredictionAccess,
    PredictionCreditTransaction, UserPresence, TrackingCoupon, TrackedPrediction,
    TrackingMatchResult,
)
from oracxpred_utils import record_presence
from surveillance import build_daily_report, parse_day

DAY = dt.date(2026, 10, 31)


def at(hour, minute=0, second=0, day=DAY):
    return dt.datetime(day.year, day.month, day.day, hour, minute, second)


class PresenceCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            SECRET_KEY="test-secret",
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.user = User(username="alice", email="alice@example.com", password="x")
        self.admin = User(username="root", email="root@example.com", password="x",
                          is_admin=True)
        db.session.add_all([self.user, self.admin])
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_pulses_accumulate_only_within_the_gap(self):
        record_presence(self.user, 'app', now=at(9, 0, 0))
        row = record_presence(self.user, 'app', now=at(9, 1, 0))
        self.assertEqual(row.active_seconds, 60)
        self.assertEqual(row.pulses, 2)
        self.assertEqual(row.sessions, 1)
        # Cinq minutes de silence : la pause n'est pas comptée et ouvre une visite.
        row = record_presence(self.user, 'app', now=at(9, 6, 0))
        self.assertEqual(row.active_seconds, 60)
        self.assertEqual(row.pulses, 3)
        self.assertEqual(row.sessions, 2)

    def test_platforms_are_separate(self):
        record_presence(self.user, 'app', now=at(9, 0, 0))
        record_presence(self.user, 'web', now=at(9, 0, 30))
        row = record_presence(self.user, 'web', now=at(9, 1, 30))
        self.assertEqual(row.platform, 'web')
        self.assertEqual(row.active_seconds, 60)
        rows = UserPresence.query.filter_by(user_id=self.user.id).all()
        self.assertEqual({item.platform for item in rows}, {'app', 'web'})

    def test_report_counts_connections_predictions_and_validation(self):
        db.session.add_all([
            SystemLog(action_type='user_login', user_id=self.user.id,
                      message='Connexion: alice', created_at=at(8, 5)),
            SystemLog(action_type='user_login', user_id=self.user.id,
                      message='Connexion: alice', created_at=at(19, 40)),
            SystemLog(action_type='user_login_failed',
                      message='Tentative de connexion échouée: alice', created_at=at(8, 4)),
            SystemLog(action_type='prediction_test', user_id=self.user.id,
                      message='Test moteur: test-oracxpred', created_at=at(12, 0)),
            # Hors journée : ne doit pas compter.
            SystemLog(action_type='user_login', user_id=self.user.id,
                      message='Connexion: alice', created_at=at(23, 0, day=dt.date(2026, 10, 30))),
        ])
        db.session.add_all([
            PredictionConsultation(user_id=self.user.id, match_id='m-1',
                                   consulted_on=DAY, consulted_at=at(11, 0)),
            PredictionConsultation(user_id=self.user.id, match_id='m-2',
                                   consulted_on=DAY, consulted_at=at(11, 30)),
            FreePredictionAccess(user_id=self.user.id, match_id='m-3', accessed_at=at(12, 10)),
            PredictionCreditTransaction(user_id=self.user.id, amount=-1, reason='prediction',
                                        match_id='m-1', created_at=at(11, 5)),
            PredictionCreditTransaction(user_id=self.user.id, amount=-1, reason='prediction',
                                        match_id='m-4', created_at=at(13, 0)),
        ])
        coupon = TrackingCoupon(code='TX1', user_id=self.user.id, match_count=1,
                                status='won', created_at=at(11, 6))
        db.session.add(coupon)
        db.session.flush()
        db.session.add(TrackedPrediction(
            match_id='m-1', home='Lyon', away='Nice', league='FIFA', market='1X2',
            market_key='1x2', selection='Lyon', status='won', home_score=2, away_score=1,
            settled_at=at(13, 30), coupon_id=coupon.id, created_at=at(11, 6)))
        db.session.add(TrackingMatchResult(
            match_id='m-2', home='Metz', away='Brest', finished=True,
            home_score=1, away_score=1, finish_observed_at=at(14, 0)))
        db.session.commit()
        record_presence(self.user, 'app', now=at(9, 0, 0))
        record_presence(self.user, 'app', now=at(9, 2, 0))
        record_presence(self.user, 'web', now=at(20, 0, 0))

        report = build_daily_report(DAY)
        row = next(item for item in report['users'] if item['id'] == self.user.id)
        self.assertEqual(row['connections'], 2)
        self.assertEqual(row['failed_connections'], 1)
        self.assertEqual(row['first_connection'], at(8, 5).isoformat())
        self.assertEqual(row['last_connection'], at(19, 40).isoformat())
        self.assertEqual(row['app_seconds'], 120)
        self.assertEqual(row['web_seconds'], 0)
        self.assertEqual(row['app_visits'], 1)
        self.assertEqual(row['web_visits'], 1)
        self.assertEqual(row['visits'], 2)
        self.assertEqual(row['prediction_tests'], 1)
        self.assertTrue(row['trial_used'])
        self.assertEqual(row['predictions_count'], 4)
        matches = {item['match_id']: item for item in row['matches']}
        self.assertEqual(matches['m-1']['validation']['status'], 'won')
        self.assertEqual(matches['m-1']['validation']['score'], '2-1')
        self.assertEqual(sorted(matches['m-1']['sources']), ['consultation', 'credit'])
        self.assertIn('Metz', matches['m-2']['home'])
        self.assertEqual(matches['m-2']['validation']['status'], 'finished')
        self.assertEqual(matches['m-2']['validation']['score'], '1-1')
        self.assertEqual(matches['m-3']['sources'], ['trial'])
        self.assertEqual(matches['m-3']['validation']['status'], 'unknown')
        self.assertEqual(len(row['coupons']), 1)
        self.assertEqual(report['totals']['connected'], 1)
        self.assertEqual(report['totals']['predictions'], 4)
        self.assertEqual(report['totals']['idle'], 1)

    def test_report_lists_inactive_accounts(self):
        report = build_daily_report(DAY)
        names = {row['username'] for row in report['users']}
        self.assertEqual(names, {'alice', 'root'})
        self.assertEqual(report['totals']['idle'], 2)
        self.assertEqual(report['totals']['connected'], 0)

    def test_parse_day_is_lenient(self):
        self.assertEqual(parse_day('2026-10-31'), DAY)
        self.assertEqual(parse_day('nonsense', default=DAY), DAY)
        self.assertEqual(parse_day(None, default=DAY), DAY)


class SurveillanceApiCase(PresenceCase):
    def setUp(self):
        super().setUp()
        self.app.register_blueprint(api_bp)

    def client_for(self, user):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = user.id
        return client

    def test_pulse_requires_authentication(self):
        self.assertEqual(self.app.test_client().post('/api/activity/pulse').status_code, 401)

    def test_pulse_records_presence(self):
        client = self.client_for(self.user)
        self.assertEqual(client.post('/api/activity/pulse', json={'platform': 'app'}).status_code, 200)
        row = UserPresence.query.filter_by(user_id=self.user.id, platform='app').first()
        self.assertIsNotNone(row)
        self.assertEqual(row.pulses, 1)

    def test_admin_report_and_user_denial(self):
        self.assertEqual(self.client_for(self.user).get('/api/admin/surveillance').status_code, 403)
        response = self.client_for(self.admin).get('/api/admin/surveillance?day=2026-10-31')
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()['report']
        self.assertEqual(payload['day'], '2026-10-31')
        self.assertEqual(len(payload['users']), 2)


class SurveillancePageCase(PresenceCase):
    def setUp(self):
        super().setUp()
        from admin_routes import admin_bp
        self.app.register_blueprint(admin_bp)
        self.app.add_url_rule('/login', 'user.user_login', lambda: 'login')

    def client_for(self, user):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['user_id'] = user.id
        return client

    def test_page_lists_accounts_and_matches(self):
        db.session.add(SystemLog(action_type='user_login', user_id=self.user.id,
                                 message='Connexion: alice', created_at=at(9, 0)))
        db.session.commit()
        response = self.client_for(self.admin).get('/admin/surveillance?day=2026-10-31')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('alice', html)
        self.assertIn('Connexions', html)
        self.assertIn('2026-10-31', html)

    def test_page_refuses_non_admin(self):
        response = self.client_for(self.user).get('/admin/surveillance')
        self.assertEqual(response.status_code, 302)

    def test_page_rows_are_html_not_escaped_text(self):
        db.session.add(SystemLog(action_type='user_login', user_id=self.user.id,
                                 message='Connexion: alice', created_at=at(9, 0)))
        db.session.commit()
        html = self.client_for(self.admin).get(
            '/admin/surveillance?day=2026-10-31').get_data(as_text=True)
        self.assertNotIn('&lt;tr&gt;', html)
        self.assertIn('<tr><td><b>alice</b>', html)

    def test_activity_page_rows_are_html_not_escaped_text(self):
        db.session.add(SystemLog(action_type='admin_action', user_id=self.user.id,
                                 admin_id=self.admin.id, message='Action test',
                                 created_at=at(9, 0)))
        db.session.commit()
        html = self.client_for(self.admin).get(
            '/admin/activity').get_data(as_text=True)
        self.assertNotIn('&lt;tr&gt;', html)
        self.assertIn('Action test', html)


if __name__ == '__main__':
    unittest.main()
