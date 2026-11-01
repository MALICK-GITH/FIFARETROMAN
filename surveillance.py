"""Surveillance quotidienne des comptes : connexions, temps, prédictions, validation.

Toutes les mesures portent sur une journée UTC (00:00 → 00:00 UTC). Les heures
sont renvoyées en UTC ; l'interface les convertit dans le fuseau de l'admin.
"""
from datetime import datetime, timedelta

from sqlalchemy import func

from models import (
    db, User, SystemLog, PredictionConsultation, FreePredictionAccess,
    PredictionCreditTransaction, UserPresence, TrackingCoupon, TrackedPrediction,
    TrackingMatchResult, CollectedMatch,
)

PLATFORM_LABELS = {'app': 'Application', 'web': 'Site'}
SOURCE_LABELS = {
    'consultation': 'Consultation',
    'trial': 'Essai gratuit',
    'credit': 'Crédit consommé',
}
VALIDATION_LABELS = {
    'won': 'Gagnée',
    'lost': 'Perdue',
    'void': 'Annulée',
    'pending': 'En attente',
    'finished': 'Match terminé (prédiction non suivie)',
    'unverifiable': 'Non vérifiable',
    'unknown': 'Inconnue',
}


def parse_day(value, default=None):
    """Accepte YYYY-MM-DD (ou None) et renvoie une date."""
    if not value:
        return default or datetime.utcnow().date()
    try:
        return datetime.strptime(str(value).strip(), '%Y-%m-%d').date()
    except ValueError:
        return default or datetime.utcnow().date()


def _window(day):
    start = datetime(day.year, day.month, day.day)
    return start, start + timedelta(days=1)


def _iso(value):
    return value.isoformat() if value else None


def _empty_user(user):
    return {
        'id': user.id,
        'username': user.username,
        'email': user.email,
        'is_admin': bool(user.is_admin),
        'is_active': bool(user.is_active),
        'connections': 0,
        'failed_connections': 0,
        'first_connection': None,
        'last_connection': None,
        'last_seen_at': _iso(user.last_seen_at),
        'app_seconds': 0,
        'web_seconds': 0,
        'total_seconds': 0,
        'app_visits': 0,
        'web_visits': 0,
        'visits': 0,
        'presence': [],
        'prediction_tests': 0,
        'trial_used': False,
        'predictions_count': 0,
        'matches': [],
        'coupons': [],
    }


def _validation_for(picks, match, match_state, collected_state):
    """Statut de validation d'une prédiction affichée à un compte."""
    if picks:
        preferred = ('lost', 'won', 'void', 'pending', 'unverifiable')
        chosen = next((picks[key] for key in preferred if picks.get(key)), picks.get('unknown'))
        if chosen:
            return {
                'status': chosen['status'],
                'label': VALIDATION_LABELS.get(chosen['status'], chosen['status']),
                'score': chosen['score'],
                'settled_at': _iso(chosen['settled_at']),
                'source': 'selection',
            }
    state = match_state.get(match)
    if state and state['finished']:
        return {
            'status': 'finished',
            'label': VALIDATION_LABELS['finished'],
            'score': state['score'],
            'settled_at': _iso(state['settled_at']),
            'source': 'match',
        }
    collected = collected_state.get(match)
    if collected and collected['statut'] == 'termine':
        return {
            'status': 'finished',
            'label': VALIDATION_LABELS['finished'],
            'score': collected['score'],
            'settled_at': None,
            'source': 'collected',
        }
    return {'status': 'unknown', 'label': VALIDATION_LABELS['unknown'],
            'score': None, 'settled_at': None, 'source': None}


def build_daily_report(day, user_id=None):
    """Rapport complet d'une journée pour tous les comptes (ou un seul)."""
    start, end = _window(day)

    users_query = User.query.order_by(User.username)
    if user_id is not None:
        users_query = users_query.filter(User.id == user_id)
    users = users_query.all()
    reports = {user.id: _empty_user(user) for user in users}
    if not reports:
        return {'day': day.isoformat(), 'generated_at': _iso(datetime.utcnow()),
                'users': [], 'totals': _totals([])}
    ids = list(reports)

    # --- Connexions ---
    login_rows = db.session.query(
        SystemLog.user_id, func.count(SystemLog.id),
        func.min(SystemLog.created_at), func.max(SystemLog.created_at),
    ).filter(
        SystemLog.action_type == 'user_login',
        SystemLog.user_id.in_(ids),
        SystemLog.created_at >= start, SystemLog.created_at < end,
    ).group_by(SystemLog.user_id).all()
    for row in login_rows:
        report = reports.get(row[0])
        if report:
            report['connections'] = int(row[1] or 0)
            report['first_connection'] = _iso(row[2])
            report['last_connection'] = _iso(row[3])

    # --- Échecs de connexion (rattachés au nom saisi) ---
    failed_rows = db.session.query(SystemLog.message).filter(
        SystemLog.action_type == 'user_login_failed',
        SystemLog.created_at >= start, SystemLog.created_at < end,
    ).all()
    names = {user.username: user.id for user in users}
    for (message,) in failed_rows:
        name = (message or '').split(':', 1)[-1].strip()
        target = names.get(name)
        if target is not None:
            reports[target]['failed_connections'] += 1

    # --- Temps réellement passé (signes de vie) ---
    presence_rows = UserPresence.query.filter(
        UserPresence.day == day, UserPresence.user_id.in_(ids)).all()
    for row in presence_rows:
        report = reports.get(row.user_id)
        if not report:
            continue
        seconds = int(row.active_seconds or 0)
        sessions = int(row.sessions or 0)
        report['presence'].append({
            'platform': row.platform,
            'platform_label': PLATFORM_LABELS.get(row.platform, row.platform),
            'first_at': _iso(row.first_at),
            'last_at': _iso(row.last_at),
            'active_seconds': seconds,
            'sessions': sessions,
            'pulses': int(row.pulses or 0),
        })
        if row.platform == 'web':
            report['web_seconds'] += seconds
            report['web_visits'] += sessions
        else:
            report['app_seconds'] += seconds
            report['app_visits'] += sessions
        report['total_seconds'] += seconds
        report['visits'] += sessions

    # --- Prédictions utilisées (consultation, essai, crédit) ---
    matches_by_user = {}
    for user_id_key, match_id, at in db.session.query(
            PredictionConsultation.user_id, PredictionConsultation.match_id,
            PredictionConsultation.consulted_at,
    ).filter(PredictionConsultation.consulted_on == day,
             PredictionConsultation.user_id.in_(ids)).all():
        matches_by_user.setdefault(user_id_key, {}).setdefault(match_id, {
            'match_id': match_id, 'sources': [], 'first_at': _iso(at), 'at': at})['sources'].append('consultation')

    for user_id_key, match_id, at in db.session.query(
            FreePredictionAccess.user_id, FreePredictionAccess.match_id,
            FreePredictionAccess.accessed_at,
    ).filter(FreePredictionAccess.accessed_at >= start,
             FreePredictionAccess.accessed_at < end,
             FreePredictionAccess.user_id.in_(ids)).all():
        entry = matches_by_user.setdefault(user_id_key, {}).setdefault(match_id, {
            'match_id': match_id, 'sources': [], 'first_at': _iso(at), 'at': at})
        entry['sources'].append('trial')
        reports[user_id_key]['trial_used'] = True

    for user_id_key, match_id, at in db.session.query(
            PredictionCreditTransaction.user_id, PredictionCreditTransaction.match_id,
            PredictionCreditTransaction.created_at,
    ).filter(PredictionCreditTransaction.amount < 0,
             PredictionCreditTransaction.created_at >= start,
             PredictionCreditTransaction.created_at < end,
             PredictionCreditTransaction.user_id.in_(ids)).all():
        if not match_id:
            continue
        entry = matches_by_user.setdefault(user_id_key, {}).setdefault(match_id, {
            'match_id': match_id, 'sources': [], 'first_at': _iso(at), 'at': at})
        entry['sources'].append('credit')

    # --- Tests moteur (pages de test admin) ---
    test_rows = db.session.query(
        SystemLog.user_id, func.count(SystemLog.id),
    ).filter(
        SystemLog.action_type == 'prediction_test',
        SystemLog.user_id.in_(ids),
        SystemLog.created_at >= start, SystemLog.created_at < end,
    ).group_by(SystemLog.user_id).all()
    for row in test_rows:
        report = reports.get(row[0])
        if report:
            report['prediction_tests'] = int(row[1] or 0)

    # --- Coupons créés dans la journée ---
    coupons_by_user = {}
    coupon_rows = TrackingCoupon.query.filter(
        TrackingCoupon.user_id.in_(ids),
        TrackingCoupon.created_at >= start, TrackingCoupon.created_at < end,
    ).order_by(TrackingCoupon.created_at).all()
    for coupon in coupon_rows:
        coupons_by_user.setdefault(coupon.user_id, []).append({
            'code': coupon.code, 'status': coupon.status,
            'match_count': int(coupon.match_count or 0),
            'total_odds': coupon.total_odds,
            'created_at': _iso(coupon.created_at),
        })

    all_matches = {match_id for per_user in matches_by_user.values() for match_id in per_user}
    match_state = {}
    collected_state = {}
    if all_matches:
        for state in TrackingMatchResult.query.filter(
                TrackingMatchResult.match_id.in_(all_matches)).all():
            score = (f"{state.home_score}-{state.away_score}"
                     if state.home_score is not None and state.away_score is not None else None)
            match_state[state.match_id] = {
                'home': state.home, 'away': state.away, 'league': state.league,
                'finished': bool(state.finished), 'score': score,
                'settled_at': state.finish_observed_at or state.last_seen_at,
            }
        for match in CollectedMatch.query.filter(
                CollectedMatch.unique_match_id.in_(all_matches)).all():
            score = (f"{match.score_domicile}-{match.score_exterieur}"
                     if match.score_domicile is not None and match.score_exterieur is not None else None)
            collected_state[match.unique_match_id] = {
                'home': match.equipe_domicile, 'away': match.equipe_exterieur,
                'statut': match.statut, 'score': score,
            }

    picks_state = {}
    if all_matches:
        pick_rows = db.session.query(
            TrackingCoupon.user_id, TrackedPrediction.match_id, TrackedPrediction.home,
            TrackedPrediction.away, TrackedPrediction.market, TrackedPrediction.selection,
            TrackedPrediction.status, TrackedPrediction.home_score,
            TrackedPrediction.away_score, TrackedPrediction.settled_at,
        ).join(TrackingCoupon, TrackedPrediction.coupon_id == TrackingCoupon.id).filter(
            TrackingCoupon.user_id.in_(ids),
            TrackedPrediction.match_id.in_(all_matches),
        ).all()
        for row in pick_rows:
            score = (f"{row[7]}-{row[8]}" if row[7] is not None and row[8] is not None else None)
            picks_state.setdefault(row[0], {}).setdefault(row[1], {})[row[6]] = {
                'status': row[6], 'home': row[2], 'away': row[3],
                'market': row[4], 'selection': row[5],
                'score': score, 'settled_at': row[9],
            }

    # --- Assemblage des matchs par compte ---
    for user_id_key, per_user in matches_by_user.items():
        report = reports.get(user_id_key)
        if not report:
            continue
        for match_id, entry in per_user.items():
            picks = picks_state.get(user_id_key, {}).get(match_id, {})
            pick = next(iter(picks.values()), None)
            state = match_state.get(match_id) or collected_state.get(match_id) or {}
            validation = _validation_for(picks, match_id, match_state, collected_state)
            report['matches'].append({
                'match_id': match_id,
                'home': (pick or {}).get('home') or state.get('home') or 'Match ' + str(match_id),
                'away': (pick or {}).get('away') or state.get('away') or '',
                'league': state.get('league'),
                'market': (pick or {}).get('market'),
                'selection': (pick or {}).get('selection'),
                'sources': sorted(set(entry['sources']),
                                  key=lambda value: list(SOURCE_LABELS).index(value)),
                'sources_labels': [SOURCE_LABELS.get(value, value) for value in sorted(set(entry['sources']))],
                'at': entry['first_at'],
                'validation': validation,
            })
        report['matches'].sort(key=lambda item: item['at'] or '')
        report['predictions_count'] = len(report['matches'])
        report['coupons'] = coupons_by_user.get(user_id_key, [])

    rows = list(reports.values())
    rows.sort(key=lambda item: (
        -item['predictions_count'], -item['connections'], -item['total_seconds'],
        (item['username'] or '').lower()))
    return {
        'day': day.isoformat(),
        'generated_at': _iso(datetime.utcnow()),
        'users': rows,
        'totals': _totals(rows),
    }


def _totals(rows):
    return {
        'accounts': len(rows),
        'connected': sum(1 for row in rows if row['connections']),
        'predicted': sum(1 for row in rows if row['predictions_count']),
        'tested': sum(1 for row in rows if row['prediction_tests']),
        'idle': sum(1 for row in rows if not row['connections'] and not row['predictions_count']
                    and not row['prediction_tests'] and not row['total_seconds']),
        'connections': sum(row['connections'] for row in rows),
        'failed_connections': sum(row['failed_connections'] for row in rows),
        'visits': sum(row['visits'] for row in rows),
        'predictions': sum(row['predictions_count'] for row in rows),
        'prediction_tests': sum(row['prediction_tests'] for row in rows),
        'app_seconds': sum(row['app_seconds'] for row in rows),
        'web_seconds': sum(row['web_seconds'] for row in rows),
        'total_seconds': sum(row['total_seconds'] for row in rows),
    }
