from flask import Flask, request, render_template_string, session, redirect, url_for, jsonify, Response, send_from_directory
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import gzip
import requests
import os
import sys
import datetime
import time
import csv
import io
import math
import random
import re
import json
import urllib.parse
import secrets
import threading
from collections import defaultdict
from functools import lru_cache
from dotenv import load_dotenv
from match_prediction_consensus import analyze_match, render_match_section
from patterno_api import explain_match as explain_patterno
from oracxpred_engine import analyze_match_oracxpred, OracxpredSystem
from smart_market_selector import analyze_match_with_smart_selector, SmartMarketSelector
from hybrid_prediction_engine import analyze_match_hybrid, HybridPredictionEngine
from coupon_template import COUPON_TEMPLATE
from download_template import DOWNLOAD_TEMPLATE
from tracking_service import (market_key_for, refresh_saved_results,
                              save_coupon as save_tracked_coupon, side_for, sync_tracking, tracking_data,
                              followed_matches_data, announce_coupon_created,
                              _settle_saved_rows, notify_match_results, notify_settled_coupons)
from veritas import collector as feed_rules
import sport_reel
import top_leagues
import pes_feed
import sega_feed
import sega_tracking
import calibre_api
import solana_api
import solana_pes_api
import fotmob
from tracking_template import TRACKING_TEMPLATE
from contest_template import CONTEST_TEMPLATE
from engine_contest import EngineContestService
from engine_reconciliation import EngineReconciliationService
from coupon_engine_router import (
    PredictionEngineError, analyze_for_coupon as route_coupon_engine,
    analyze_auto as route_auto_engine, is_redundant_total,
    pitch_market_for_filter, prefer_pitch_label, quorum_ok,
    rank_for_coupon,
)
from relay_odds import resolve_market_quote
from coupon_bookmaker import (
    CouponBuildError, can_build_code,
    generate_coupon_from_picks as generate_bookmaker_coupon,
    normalize_bookmaker, selection_to_leg,
)

# Configurer l'encodage UTF-8 pour Windows
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except:
        pass

# Charger les variables d'environnement depuis .env
load_dotenv()

# Systèmes de prédiction désactivés - Prêt pour API externes
QUANTIQUE_DISPONIBLE = False
ALTERNATIFS_AVANCE_DISPONIBLE = False
BOTS_ALTERNATIFS_DISPONIBLES = False
print("[INFO] Mode API externe active - Systèmes de prédiction locaux désactivés")

# Intégrations de prédiction désactivées.
PREDICTION_APIS_AVAILABLE = False

# NumPy désactivé - Mode API externe
NUMPY_DISPONIBLE = False

from models import (
    db, User, SystemLog, Prediction, Alert, AccessLog,
    UserPredictionAccess, PredictionConsultation, FreePredictionAccess, MatchArchive,
    PredictionCreditBalance, PredictionCreditTransaction, CreditPredictionAccess, PendingCoupon, Notification,
    PersistentSession, BackupLog, PredictionSchedule, CollectedMatch, MatchCollectionLog,
    TrackingMatchObservation, TrackingMatchResult, TrackingCoupon, TrackedPrediction, TrackingSyncState,
    UserMatchFollow
)
from prediction_manager import (
    log_action, log_access, create_prediction, get_prediction_by_match,
    invalidate_prediction, lock_prediction, create_alert, check_match_started_alert,
    check_odds_change_alert
)
from oracxpred_utils import (
    get_user_from_session_token, ensure_user_unique_id, check_and_expire_subscriptions,
    cleanup_expired_sessions, prediction_contact_details, touch_user_activity
)
from user_purge import UserPurgeError, purge_user
from registration_guard import (
    attach_device_identity, persist_device_cookie, trial_already_used
)
from prediction_access import prediction_access_for, record_free_prediction
from app_version import (ANDROID_APP_VERSION, ANDROID_APP_PACKAGE,
                         ANDROID_APK_FILENAME, android_release_notes)
import uuid
import html

app = Flask(__name__)

_original_jinja_from_string = app.jinja_env.from_string


@lru_cache(maxsize=128)
def _cached_jinja_template(source):
    return _original_jinja_from_string(source)


def _cached_jinja_from_string(source, globals=None, template_class=None):
    if globals is None and template_class is None:
        return _cached_jinja_template(source)
    return _original_jinja_from_string(source, globals=globals,
                                       template_class=template_class)


# Les pages passent par render_template_string : sans ce cache, Jinja
# recompilait tout le template (parfois 145 ms) à chaque requête.
app.jinja_env.from_string = _cached_jinja_from_string

_COMPRESSIBLE_MIMETYPES = frozenset({
    "text/html", "text/css", "text/plain", "text/javascript",
    "application/javascript", "application/json", "application/xml",
    "text/xml", "image/svg+xml", "application/manifest+json",
})


@app.after_request
def compress_response(response):
    """Compresse les réponses texte/JSON (HTML inclus) ; APK et images ignorés."""
    if (response.status_code < 200 or response.status_code in (204, 304)
            or response.direct_passthrough
            or response.mimetype not in _COMPRESSIBLE_MIMETYPES
            or request.method == "HEAD"):
        return response
    if response.headers.get("Content-Encoding"):
        return response
    if "gzip" not in (request.headers.get("Accept-Encoding") or "").lower():
        return response
    data = response.get_data()
    if len(data) < 512:
        return response
    compressed = gzip.compress(data, compresslevel=5)
    if len(compressed) >= len(data):
        return response
    response.set_data(compressed)
    response.headers["Content-Encoding"] = "gzip"
    response.headers["Content-Length"] = str(len(compressed))
    vary = response.headers.get("Vary", "")
    if "accept-encoding" not in vary.lower():
        response.headers["Vary"] = (f"{vary}, Accept-Encoding" if vary
                                    else "Accept-Encoding")
    return response


def rate_limit_identity():
    """Use account quotas after login and a client-address quota before login."""
    user_id = session.get("user_id")
    if user_id and request.path not in ("/login", "/register", "/admin/login"):
        return f"user:{user_id}"
    return get_remote_address()


# Rate limiting pour protéger les endpoints sensibles
limiter = Limiter(
    app=app,
    key_func=rate_limit_identity,
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://").strip() or "memory://",
    # Les pages publiques et leurs rafraîchissements ne doivent pas être
    # bloqués par une limite globale. Les endpoints sensibles gardent leurs
    # décorateurs @limiter.limit(...) dédiés ci-dessous.
    default_limits=[]
)
_TRACKING_SYNC_LOCK = threading.Lock()
from admin_ui import install_admin_ui
install_admin_ui(app)
from cron_routes import register_cron_routes, verify_cron_secret
register_cron_routes(app)
from coupon_results_routes import register_coupon_results_routes
register_coupon_results_routes(app, verify_cron_secret)
def _configured_database_uri():
    """Passe le pooler Supabase en mode transaction (6543).

    Le mode session (5432) plafonne le projet à 15 clients et refusait les
    connexions dès qu'une deuxième instance démarrait.
    """
    raw = (os.getenv("DATABASE_URL", "sqlite:///oracxpred.db") or
           "sqlite:///oracxpred.db").strip()
    if raw.startswith("sqlite"):
        return raw
    try:
        from sqlalchemy.engine import make_url
        url = make_url(raw)
        if (url.host and url.host.endswith(".pooler.supabase.com")
                and (url.port or 5432) == 5432):
            return url.set(port=6543).render_as_string(hide_password=False)
    except Exception:
        pass
    return raw


app.config["SQLALCHEMY_DATABASE_URI"] = _configured_database_uri()
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
# Les fichiers statiques portent leur annee ou leur version : un cache
# navigateur d'une semaine evite de revalider logo, icones et captures a
# chaque page vue.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = datetime.timedelta(days=7)
if not app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
    # Pooler transaction (6543) : pas d'état de session, donc statements
    # préparés psycopg désactivés. Le pre_ping coûtait un aller-retour à
    # chaque requête ; un recyclage court suffit avec le pooler.
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_size": 2,
        "max_overflow": 3,
        "pool_timeout": 10,
        "pool_recycle": 240,
        "pool_pre_ping": False,
        "connect_args": {"prepare_threshold": None},
    }

def get_stable_session_secret():
    """Use the configured secret, or create a stable local key for Flask sessions."""
    configured_secret = os.getenv("SECRET_KEY", "").strip()
    production = any(os.getenv(name, "").strip().lower() in ("1", "true", "yes")
                     for name in ("RENDER", "VERCEL", "IS_PRODUCTION")) or \
        os.getenv("FLASK_ENV", "").strip().lower() == "production"
    weak_secret = (len(configured_secret) < 32 or
                   any(marker in configured_secret.lower() for marker in
                       ("change-this", "change-in-production", "replace-me", "your-secret", "placeholder")))
    if production and weak_secret:
        raise RuntimeError("SECRET_KEY doit être configurée avec une valeur aléatoire forte en production.")
    if configured_secret:
        return configured_secret

    os.makedirs(app.instance_path, exist_ok=True)
    secret_path = os.path.join(app.instance_path, ".session_secret")
    try:
        with open(secret_path, "r", encoding="utf-8") as secret_file:
            secret = secret_file.read().strip()
            if secret:
                return secret
    except FileNotFoundError:
        pass

    secret = secrets.token_hex(32)
    try:
        with open(secret_path, "x", encoding="utf-8") as secret_file:
            secret_file.write(secret)
        return secret
    except FileExistsError:
        with open(secret_path, "r", encoding="utf-8") as secret_file:
            return secret_file.read().strip()


app.config["SECRET_KEY"] = get_stable_session_secret()
app.config['PERMANENT_SESSION_LIFETIME'] = datetime.timedelta(days=30)
app.config['SESSION_REFRESH_EACH_REQUEST'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
_secure_cookie_override = os.getenv('SESSION_COOKIE_SECURE', '').strip().lower()
_is_production = (os.getenv('FLASK_ENV', '').strip().lower() == 'production' or
                  any(os.getenv(name, '').strip().lower() in ('1', 'true', 'yes')
                      for name in ('RENDER', 'VERCEL', 'IS_PRODUCTION')))
app.config['SESSION_COOKIE_SECURE'] = (
    True if _is_production else _secure_cookie_override in ('1', 'true', 'yes')
)

# Couche visuelle partagée : mêmes détails typographiques et interactions sur toutes les pages HTML.
APPLE_INSPIRED_UI_CSS = """
:root{--ui-accent:#5b64d8;--ui-radius:16px;--ui-line:rgba(125,139,166,.2)}
*{-webkit-tap-highlight-color:transparent}
*,*::before,*::after{box-sizing:border-box}
html,body{max-width:100%;overflow-x:clip}
body{font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",sans-serif;letter-spacing:-.008em;text-rendering:optimizeLegibility;-webkit-font-smoothing:antialiased}
h1,h2,h3,h4{letter-spacing:-.028em;line-height:1.2}
button,input,select,textarea{font:inherit}
input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]),select,textarea{border-radius:11px;transition:border-color .18s ease,box-shadow .18s ease}
input:focus-visible,select:focus-visible,textarea:focus-visible,button:focus-visible,a:focus-visible{outline:3px solid rgba(91,100,216,.28);outline-offset:2px}
button{border-radius:11px;transition:filter .18s ease,transform .18s ease,box-shadow .18s ease}
button:not(:disabled):hover{filter:brightness(1.045)}
button:disabled{cursor:not-allowed}
a{ text-underline-offset:3px; transition:color .18s ease,opacity .18s ease }
table{border-collapse:separate;border-spacing:0;border-radius:14px;overflow:hidden}
th,td{border-color:var(--ui-line)}
.admin-section,.panel,.card,.form-card,.profile-card,.user-profile-section{border-radius:var(--ui-radius)}
.admin-section,.panel,.card,.form-card{box-shadow:0 10px 32px rgba(25,35,60,.07)}
img{max-width:100%}
iframe,video,canvas,svg{max-width:100%}
.feed-logo-fallback[hidden]{display:none!important}
body[data-ui-screen="admin"]{background:#f4f6fa!important;color:#20283a!important}
body[data-ui-screen="admin"] .header{background:#fff!important;color:#20283a!important;border:1px solid #e7eaf1;box-shadow:0 8px 28px rgba(25,35,60,.06)}
body[data-ui-screen="admin"] .header h1{background:none!important;background-image:none!important;color:#20283a!important;-webkit-text-fill-color:#20283a!important}
body[data-ui-screen="admin"] .header p{color:#778197!important}
body[data-ui-screen="admin"] .top-links a,body[data-ui-screen="admin"] .nav-bar a{color:#5965c9}
body[data-ui-screen="admin"] .stats-bar,body[data-ui-screen="admin"] .stats-grid .stat-card,body[data-ui-screen="admin"] .table-container,body[data-ui-screen="admin"] .filters,body[data-ui-screen="admin"] .nav-bar,body[data-ui-screen="admin"] .matches-table,body[data-ui-screen="admin"] .logs-section{background:#fff!important;color:#303b52!important;border:1px solid #e8ebf2!important;border-radius:16px;box-shadow:0 8px 24px rgba(25,35,60,.045)}
body[data-ui-screen="admin"] .stats-bar .stat-card{background:#fafbfe!important;color:#303b52!important;border:1px solid #edf0f5!important;border-radius:14px}
body[data-ui-screen="admin"] .stat-label,body[data-ui-screen="admin"] .stat-number,body[data-ui-screen="admin"] .stat-value{color:#5363c7!important;-webkit-text-fill-color:#5363c7!important}
body[data-ui-screen="admin"] table{background:#fff!important;color:#354058!important}
body[data-ui-screen="admin"] table th{background:#f5f6fa!important;color:#657086!important;border-color:#e8ebf2!important}
body[data-ui-screen="admin"] table td{background:#fff!important;color:#354058!important;border-color:#edf0f5!important}
body[data-ui-screen="admin"] table tr:hover td{background:#f8f9fd!important}
body[data-ui-screen="admin"] input,body[data-ui-screen="admin"] select,body[data-ui-screen="admin"] textarea{background:#fff;color:#303b52;border-color:#dfe4ed}
body[data-ui-screen="home"]{background:#f4f5fa;color:#273149}
body[data-ui-screen="home"] .user-profile-section,body[data-ui-screen="home"] .matches-heading,body[data-ui-screen="home"] .match-filters,body[data-ui-screen="home"] .matches-content{width:min(100%,1120px);margin-left:auto;margin-right:auto}
body[data-ui-screen="home"] .matches-content{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));align-items:stretch;gap:12px}
body[data-ui-screen="home"] .matches-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));align-items:stretch;gap:12px}
body[data-ui-screen="home"] .fixture-card{width:100%;height:100%;margin:0;border-radius:18px;box-shadow:0 6px 20px rgba(34,43,75,.055);transition:transform .18s ease,box-shadow .18s ease}
body[data-ui-screen="home"] .fixture-card:hover{transform:translateY(-2px);box-shadow:0 12px 28px rgba(34,43,75,.1)}
body[data-ui-screen="home"] .fixture-card.is-live{border-color:#efb4aa}
body[data-ui-screen="home"] .fixture-detail{min-height:42px;border-radius:11px}
body[data-ui-screen="tracking"] .page{max-width:1180px}
body[data-ui-screen="tracking"] .panel,body[data-ui-screen="tracking"] .hero,body[data-ui-screen="tracking"] .stat{border-radius:18px;box-shadow:0 8px 24px rgba(35,43,75,.055)}
body[data-ui-screen="subscription"] .container{width:min(100%,1040px)}
body[data-ui-screen="auth"] .container,body[data-ui-screen="auth"] .card{width:min(100%,720px)}
body[data-ui-screen="admin"] .header,body[data-ui-screen="admin"] .admin-section,body[data-ui-screen="admin"] .panel,body[data-ui-screen="admin"] .table-container,body[data-ui-screen="admin"] .logs-section{border-radius:18px}
body[data-ui-screen="admin"] .top-links,body[data-ui-screen="admin"] .nav-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
body[data-ui-screen="admin"] .top-links a,body[data-ui-screen="admin"] .nav-bar a{min-height:40px;display:inline-flex;align-items:center;justify-content:center;padding:9px 13px;border:1px solid #e5e8f1;border-radius:11px;background:#fff;color:#5663c1;text-decoration:none;font-size:12px;font-weight:800}
body[data-ui-screen="admin"] .top-links a:hover,body[data-ui-screen="admin"] .nav-bar a:hover{background:#f2f3ff;border-color:#d9dcf7}
body[data-ui-screen="admin"] .stats-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.app-mobile-nav{display:none}
@media(max-width:760px){
 body{font-size:15px}
 button,[role=button],input[type=submit],input[type=button]{min-height:42px}
 body[data-ui-screen="admin"] main{width:100%;max-width:100%;padding-left:12px!important;padding-right:12px!important}
 body[data-ui-screen="admin"] table{font-size:13px}
 body[data-ui-screen="admin"] .table-container,body[data-ui-screen="admin"] .table-wrap{max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}
 body[data-ui-screen="admin"] .top-links,body[data-ui-screen="admin"] .nav-bar{flex-wrap:nowrap;max-width:100%;overflow-x:auto;padding-bottom:5px;scrollbar-width:none;-webkit-overflow-scrolling:touch}
 body[data-ui-screen="admin"] .top-links::-webkit-scrollbar,body[data-ui-screen="admin"] .nav-bar::-webkit-scrollbar{display:none}
 body[data-ui-screen="admin"] .top-links a,body[data-ui-screen="admin"] .nav-bar a{flex:none;white-space:nowrap}
 body[data-ui-screen="admin"] .stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 body[data-ui-screen="match-detail"] .detail-shell{width:100%;max-width:100%;padding-left:12px;padding-right:12px}
 body[data-ui-screen="match-detail"] .detail-shell .stats-table,body[data-ui-screen="match-detail"] .detail-shell .alt-table,body[data-ui-screen="match-detail"] .detail-shell .pred-table{display:block;width:100%;max-width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}
 body[data-ui-screen="match-detail"] .detail-shell th,body[data-ui-screen="match-detail"] .detail-shell td{white-space:normal;overflow-wrap:anywhere}
 body[data-ui-screen="home"] .matches-content{grid-template-columns:minmax(0,1fr);gap:10px;padding-inline:10px}
 body[data-ui-screen="home"] .matches-grid{grid-template-columns:minmax(0,1fr);gap:10px}
 body[data-ui-screen="home"] .matches-heading{margin-inline:12px}
 .app-mobile-nav{position:fixed;z-index:10010;right:10px;bottom:max(10px,env(safe-area-inset-bottom));left:10px;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:2px;padding:7px 5px;border:1px solid #e2e5ef;border-radius:18px;background:rgba(255,255,255,.94);box-shadow:0 10px 32px rgba(30,39,68,.18);backdrop-filter:blur(18px);}
 .app-mobile-nav a{display:grid;place-items:center;gap:3px;min-width:0;min-height:48px;padding:5px 2px;border-radius:12px;color:#737d92;text-decoration:none;font-size:11px;font-weight:750;line-height:1.1;}
 .app-mobile-nav a.active{background:#f0f1ff;color:#5965c7}
 .app-mobile-nav svg{width:19px;height:19px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
 .app-mobile-nav a[data-route="coupon"]{position:relative;padding-top:18px;background:transparent;color:#5965c7}
 .app-mobile-nav a[data-route="coupon"] svg{position:absolute;top:-26px;left:50%;box-sizing:border-box;width:44px;height:44px;padding:11px;border-radius:50%;transform:translateX(-50%);background:linear-gradient(135deg,#6676df,#7651a8);color:#fff;box-shadow:0 8px 18px rgba(91,100,216,.42)}
 .app-mobile-nav a[data-route="coupon"].active{background:transparent;color:#5965c7}
 html[data-theme="dark"] .app-mobile-nav a[data-route="coupon"]{background:transparent;color:#c3c9ff}
 body[data-ui-screen="home"],body[data-ui-screen="tracking"],body[data-ui-screen="match-detail"],body[data-ui-screen="subscription"],body[data-ui-screen="profile"],body[data-ui-screen="notifications"]{padding-bottom:106px!important}
 body[data-ui-screen="home"] .matches-content{padding-bottom:8px}
 body[data-ui-screen="home"] .fixture-card{padding:12px;border-radius:16px}
 body[data-ui-screen="tracking"] .page{padding-bottom:100px}
 body[data-ui-screen="tracking"] .top{gap:8px}
 body[data-ui-screen="tracking"] .nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));width:100%}
 body[data-ui-screen="tracking"] .nav a{min-height:40px;padding:8px}
 body[data-ui-screen="match-detail"] .detail-shell{padding-bottom:100px!important}
 body[data-ui-screen="match-detail"] .detail-jump-nav{top:0}
 body[data-ui-screen="subscription"] .container{padding-bottom:100px}
 #oracx-chat-launcher{bottom:88px!important}
 #oracx-chat-panel{bottom:154px!important;max-height:calc(100dvh - 180px)}
 #orx-notification-widget{top:72px}
 /* Coupon : deux barres fixes empilées (CTA + nav) occupent ~135 px — on décale les widgets injectés au-dessus. */
 body[data-ui-screen="coupon"] #oracx-chat-launcher{bottom:150px}
 body[data-ui-screen="coupon"] #oracx-chat-panel{bottom:216px;max-height:calc(100dvh - 244px)}
 /* Pages « site » (télécharger…) : pas de nav mobile injectée, on compense le toggle flottant. */
 body[data-ui-screen="site"]{padding-bottom:150px}
}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{scroll-behavior:auto!important;animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important}}
"""

APP_PLAYER_MOBILE_NAV = '''<nav class="app-mobile-nav" aria-label="Navigation principale">
<a href="/" data-route="home"><svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/></svg><span>Matchs</span></a>
<a href="/suivi" data-route="tracking"><svg viewBox="0 0 24 24"><path d="M4 19V5m0 14h16M8 15l3-4 3 2 5-7"/></svg><span>Suivi</span></a>
<a href="/coupon" data-route="coupon"><svg viewBox="0 0 24 24"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v18H6.5A2.5 2.5 0 0 1 4 18.5zM4 6h12M8 10h8m-8 4h7"/></svg><span>Coupon</span></a>
<a href="/subscription" data-route="subscription"><svg viewBox="0 0 24 24"><path d="M12 3v18m8-13H8a3 3 0 0 0 0 6h8a3 3 0 0 1 0 6H4"/></svg><span>Crédits</span></a>
<a href="/profile" data-route="profile"><svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></svg><span>Profil</span></a>
</nav>'''

NOTIFICATION_BELL_WIDGET = r'''<style>
#orx-notification-widget{position:fixed;z-index:12000;top:78px;right:16px;font-family:inherit;color:#20283a}
#orx-notification-toggle{position:relative;display:grid;place-items:center;width:46px;height:46px;border:1px solid #e2e6ef;border-radius:50%;background:#fff;color:#5965c7;box-shadow:0 5px 20px #20283a20;cursor:pointer}
#orx-notification-toggle.has-new{animation:orx-bell-pulse 1.8s ease-in-out infinite}
@keyframes orx-bell-pulse{0%,100%{box-shadow:0 5px 20px #20283a20}50%{box-shadow:0 0 0 7px #6875dc20,0 5px 24px #5965c755}}
#orx-notification-live{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
#orx-notification-toggle svg{width:21px;height:21px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
#orx-notification-count{position:absolute;top:-4px;right:-4px;min-width:19px;height:19px;padding:0 5px;border:2px solid #fff;border-radius:12px;background:#e34f5f;color:#fff;font-size:10px;font-weight:800;line-height:15px;text-align:center}
#orx-notification-panel{position:absolute;top:54px;right:0;width:min(360px,calc(100vw - 24px));max-height:min(70vh,520px);overflow:auto;border:1px solid #e5e8f1;border-radius:16px;background:#fff;box-shadow:0 16px 50px #18223b35}
#orx-notification-panel[hidden]{display:none!important}.orx-notification-head{position:sticky;top:0;display:flex;align-items:center;justify-content:space-between;padding:14px 16px;border-bottom:1px solid #edf0f5;background:#fff;font-weight:800}.orx-notification-head small{color:#778197;font-size:11px;font-weight:650}.orx-notification-list{display:grid;padding:6px}.orx-notification-item{display:grid;gap:5px;width:100%;padding:12px;border:0;border-radius:11px;background:#fff;color:#303b52;text-align:left;cursor:pointer}.orx-notification-item:hover{background:#f5f6fc}.orx-notification-item b{font-size:13px}.orx-notification-item span{color:#657086;font-size:12px;line-height:1.45}.orx-notification-item time{color:#8b94a5;font-size:10px}.orx-notification-empty{padding:22px 15px;color:#778197;text-align:center;font-size:13px}.orx-notification-footer{display:block;padding:12px;border-top:1px solid #edf0f5;color:#5965c7;text-align:center;text-decoration:none;font-size:12px;font-weight:850}
@media(max-width:600px){#orx-notification-widget{top:78px;right:10px}#orx-notification-toggle{width:42px;height:42px}}
</style><div id="orx-notification-widget"><button id="orx-notification-toggle" type="button" aria-label="Notifications" aria-expanded="false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg><span id="orx-notification-count" hidden>0</span></button><span id="orx-notification-live" aria-live="polite" aria-atomic="true"></span><section id="orx-notification-panel" hidden><header class="orx-notification-head"><span>Notifications</span><small id="orx-notification-summary">Chargement…</small></header><div class="orx-notification-list" id="orx-notification-list"></div><a class="orx-notification-footer" href="/notifications/center">Ouvrir le centre complet →</a></section></div>
<script>(function(){const button=document.getElementById('orx-notification-toggle'),panel=document.getElementById('orx-notification-panel'),badge=document.getElementById('orx-notification-count'),list=document.getElementById('orx-notification-list'),summary=document.getElementById('orx-notification-summary'),live=document.getElementById('orx-notification-live');if(!button)return;let knownIds=null;const safe=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));const date=value=>{const d=new Date(value);return Number.isNaN(d.getTime())?'':d.toLocaleString('fr-FR',{dateStyle:'short',timeStyle:'short'})};async function refresh(){try{const response=await fetch('/notifications',{headers:{Accept:'application/json'},cache:'no-store'});if(!response.ok)throw new Error();const data=await response.json(),count=Number(data.unread_count)||0,notifications=data.notifications||[],ids=new Set(notifications.map(item=>String(item.id))),fresh=knownIds===null?[]:notifications.filter(item=>!knownIds.has(String(item.id)));knownIds=ids;badge.textContent=count>99?'99+':String(count);badge.hidden=count===0;button.setAttribute('aria-label',count?'Notifications, '+count+' non lue'+(count>1?'s':''):'Notifications');summary.textContent=count?count+' non lue'+(count>1?'s':''):'Tout est à jour';if(fresh.length){button.classList.add('has-new');live.textContent=fresh.length===1?'Nouvelle notification : '+fresh[0].title:fresh.length+' nouvelles notifications';}list.replaceChildren();if(!notifications.length){const empty=document.createElement('div');empty.className='orx-notification-empty';empty.textContent='Aucune notification non lue.';list.append(empty)}notifications.forEach(item=>{const entry=document.createElement('button');entry.type='button';entry.className='orx-notification-item';entry.innerHTML='<b>'+safe(item.title)+'</b><span>'+safe(item.message)+'</span><time>'+safe(date(item.created_at))+'</time>';entry.addEventListener('click',async()=>{entry.disabled=true;try{await fetch('/notification/'+encodeURIComponent(item.id)+'/read',{method:'POST',headers:{Accept:'application/json'}})}finally{window.location.href=item.url||'/profile'}});list.append(entry)})}catch(_){summary.textContent='Notifications momentanément indisponibles';if(!list.childElementCount){const empty=document.createElement('div');empty.className='orx-notification-empty';empty.textContent='Impossible de charger les notifications.';list.append(empty)}}}button.addEventListener('click',async()=>{const opening=panel.hidden;panel.hidden=!opening;button.setAttribute('aria-expanded',String(opening));if(opening){button.classList.remove('has-new');live.textContent='';await refresh()}});document.addEventListener('click',event=>{if(!event.target.closest('#orx-notification-widget')){panel.hidden=true;button.setAttribute('aria-expanded','false')}});document.addEventListener('keydown',event=>{if(event.key==='Escape'){panel.hidden=true;button.setAttribute('aria-expanded','false')}});refresh();setInterval(()=>{if(!document.hidden)refresh()},15000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()})})();</script>'''


THEME_STORAGE_KEY = "oracxpred-theme"
THEME_DARK_BG = "#0b0f1a"

THEME_BOOTSTRAP_SCRIPT = (
    '<script id="oracx-theme-bootstrap">(function(){try{var k="' + THEME_STORAGE_KEY + '",'
    's=localStorage.getItem(k),d=s==="dark"||(s!=="light"&&window.matchMedia&&'
    'window.matchMedia("(prefers-color-scheme: dark)").matches);'
    'document.documentElement.setAttribute("data-theme",d?"dark":"light")}'
    'catch(e){document.documentElement.setAttribute("data-theme","light")}})();</script>'
)

SITE_DARK_THEME_CSS = r"""
/* Thème sombre du site : activé par html[data-theme="dark"] depuis le bouton clair/sombre. */
html[data-theme="dark"]{color-scheme:dark;--ui-accent:#8b93f5;--ui-line:rgba(148,162,196,.22)}
html[data-theme="dark"] body[data-ui-screen="home"],
html[data-theme="dark"] body[data-ui-screen="tracking"],
html[data-theme="dark"] body[data-ui-screen="subscription"],
html[data-theme="dark"] body[data-ui-screen="profile"],
html[data-theme="dark"] body[data-ui-screen="notifications"],
html[data-theme="dark"] body[data-ui-screen="match-detail"],
html[data-theme="dark"] body[data-ui-screen="admin"],
html[data-theme="dark"] body[data-ui-screen="site"]{background:#0b0f1a!important;color:#e6ebf5}
html[data-theme="dark"] ::placeholder{color:#6f7c95!important}
/* Navigation mobile et widgets partagés */
html[data-theme="dark"] .app-mobile-nav{background:rgba(17,24,42,.96);border-color:#26304a;box-shadow:0 10px 32px rgba(0,0,0,.5)}
html[data-theme="dark"] .app-mobile-nav a{color:#94a0b6}
html[data-theme="dark"] .app-mobile-nav a.active{background:#202a4a;color:#c3c9ff}
html[data-theme="dark"] #orx-notification-toggle{background:#141a29;border-color:#2a3550;color:#c3c9ff;box-shadow:0 5px 20px rgba(0,0,0,.45)}
html[data-theme="dark"] #orx-notification-count{border-color:#141a29}
html[data-theme="dark"] #orx-notification-panel{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 16px 50px rgba(0,0,0,.55)}
html[data-theme="dark"] .orx-notification-head{background:#141a29;border-color:#26304a;color:#eef2fb}
html[data-theme="dark"] .orx-notification-head small,
html[data-theme="dark"] .orx-notification-empty{color:#94a0b6}
html[data-theme="dark"] .orx-notification-item{background:#141a29;color:#e6ebf5}
html[data-theme="dark"] .orx-notification-item:hover{background:#1b2338}
html[data-theme="dark"] .orx-notification-item span{color:#a9b3c9}
html[data-theme="dark"] .orx-notification-item time{color:#7f8ba3}
html[data-theme="dark"] .orx-notification-footer{border-color:#26304a;color:#a9b0ff}
html[data-theme="dark"] #oracx-chat-panel{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 18px 60px rgba(0,0,0,.6)}
html[data-theme="dark"] #oracx-chat-log{background:#0f1524}
html[data-theme="dark"] .oracx-msg{background:#1b2338;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] .oracx-msg.user{background:#23295a;border-color:#39407a}
html[data-theme="dark"] .oracx-msg.error{background:#2c1a1d;color:#f0a0a5}
html[data-theme="dark"] .oracx-chat-form{background:#141a29;border-color:#26304a}
html[data-theme="dark"] .oracx-chat-form textarea{background:#0f1524;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] .oracx-chat-clear{color:#94a0b6!important}
html[data-theme="dark"] .oracx-chat-note{background:#141a29;color:#7f8ba3}
/* Accueil */
html[data-theme="dark"] body[data-ui-screen="home"] .user-profile-section{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 8px 28px rgba(0,0,0,.45)}
html[data-theme="dark"] body[data-ui-screen="home"] .user-name{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="home"] .user-details{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .user-avatar{background:#1b2338;border-color:#141a29;color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .user-btn{background:#1b2338;border-color:#2b3555;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="home"] .user-btn.logout{background:#141a29;color:#a9b3c9;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="home"] .profile-role{background:#232044;color:#c3b8f5}
html[data-theme="dark"] body[data-ui-screen="home"] .profile-fact{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .profile-fact strong{color:#c3c9d8}
html[data-theme="dark"] body[data-ui-screen="home"] .profile-facts{border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="home"] .admin-section{background:#141a29;box-shadow:0 8px 30px rgba(0,0,0,.45)}
html[data-theme="dark"] body[data-ui-screen="home"] .admin-section h3{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="home"] .match-filters{background:#141a29;border-color:#26304a;box-shadow:0 5px 18px rgba(0,0,0,.35)}
html[data-theme="dark"] body[data-ui-screen="home"] .match-filters label{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .match-filters select{background:#0f1524;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="home"] .matches-heading{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="home"] .matches-heading span{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .pagination{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .pagination button{background:#1b2338!important;color:#b9c1f5!important}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-card{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 6px 20px rgba(0,0,0,.45)}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-card:hover{box-shadow:0 12px 28px rgba(0,0,0,.55)}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-card.is-live{border-color:#7f3b46}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-league{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-time{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-team{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-team .team-logo{background:#1b2338;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-score{background:#1b2338;color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-status{background:#232044;color:#c3b8f5}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-card.is-live .fixture-status{background:#2c1a1d;color:#f0a0a5}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-odd{background:#101625;border-color:#27314a;color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-odd b{color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="home"] .fixture-detail.disabled{background:#1b2338;color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="home"] table{background:#141a29!important;color:#dbe2f0!important}
html[data-theme="dark"] body[data-ui-screen="home"] th{background:#1b2338!important;color:#c3c9f8!important;border-color:#2a3550!important}
html[data-theme="dark"] body[data-ui-screen="home"] td{background:transparent!important;color:#dbe2f0!important;border-color:#2a3550!important}
html[data-theme="dark"] body[data-ui-screen="home"] tr{background:#141a29!important;border-color:#26304a!important}
html[data-theme="dark"] body[data-ui-screen="home"] #loader{background:rgba(11,15,26,.75)}
html[data-theme="light"] body[data-ui-screen="home"] .header{color:#273149}
html[data-theme="light"] body[data-ui-screen="home"] .header p{color:#5c677f;opacity:1}
html[data-theme="light"] body[data-ui-screen="home"] .footer{color:#5c677f;opacity:1}
html[data-theme="dark"] body[data-ui-screen="home"] .stat-card{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 8px 32px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="home"] .stat-number{color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="home"] .stat-label{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .filters{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 8px 32px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="home"] .filters label{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .filters select{background:#0f1524;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="home"] .filters button,
html[data-theme="dark"] body[data-ui-screen="home"] .filters [type=submit]{background:linear-gradient(135deg,#667eea,#764ba2);border:0;color:#fff}
html[data-theme="dark"] body[data-ui-screen="home"] .match-card{background:#141a29;border-color:#26304a;color:#e6ebf5;box-shadow:0 5px 18px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="home"] .team-name,
html[data-theme="dark"] body[data-ui-screen="home"] .info-value{color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="home"] .score{color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="home"] .info-item{background:#101625}
html[data-theme="dark"] body[data-ui-screen="home"] .info-label{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .activity-log{background:#141a29;color:#dbe2f0}
html[data-theme="dark"] body[data-ui-screen="home"] .log-item{background:#1b2338}
html[data-theme="dark"] body[data-ui-screen="home"] .log-time,
html[data-theme="dark"] body[data-ui-screen="home"] .footer{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="home"] .log-message{color:#dbe2f0}
html[data-theme="dark"] body[data-ui-screen="home"] .pagination a{background:#141a29;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="home"] .status-en_attente{background:#2a2113;color:#e7bd74}
html[data-theme="dark"] body[data-ui-screen="home"] .status-en_cours{background:#1b2338;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="home"] .status-termine{background:#12281d;color:#7ad6a2}
html[data-theme="dark"] body[data-ui-screen="home"] .status-annule{background:#2c1a1d;color:#f0a0a5}
/* Détail d'un match (le bloc de prédiction garde son propre fond sombre) */
html[data-theme="dark"] body[data-ui-screen="match-detail"] .container.detail-shell{background:#0b0f1a!important;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-topbar{border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-brand a{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-brand span{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .back-btn{background:#141a29;border-color:#2a3550;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .follow-match-btn{background:#141a29;border-color:#2a3550;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .follow-match-btn.is-following{background:#12251c;border-color:#2b5a41;color:#6fd6a2}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .follow-match-state{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-jump-nav{background:rgba(11,15,26,.94);border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-jump-nav a{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-jump-nav a:hover{background:#141a29;border-color:#2a3550;color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-overview{background:linear-gradient(145deg,#141a29 40%,#171a2e);border-color:#26304a;box-shadow:0 10px 30px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-overview-meta{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-overview-title{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-overview-score{background:#1b2338;border-color:#2a3550;color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .team-logo{background:#1b2338;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-status-badge{background:#1b2338;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-status-badge.live{background:#2c1a1d;color:#f0a0a5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-status-badge.finished{background:#12251c;color:#6fd6a2}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-status-badge.upcoming{background:#232044;color:#c3b8f5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-time-card{background:#141a29;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-time-card > div > div{background:#101625}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-time-card > div > div > div:first-child{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-time-card .time-value{color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-share-card{background:#141a29;border-color:#26304a;box-shadow:0 7px 20px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-share-card h2{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-share-card p{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-image-tools a{background:#1b2338;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-image-tools .share-secondary{background:#141a29;border-color:#2a3550;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-analytics{background:#141a29;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-analytics > summary,
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-analytics > h3{color:#dbe2f0}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .stats-table,
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .alt-table{background:#141a29}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .stats-table th,
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .alt-table th{background:#1b2338;color:#c3c9f8;border-color:#2a3550}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .stats-table td,
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-shell .alt-table td{border-color:#2a3550;color:#dbe2f0}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .match-overview-foot{border-color:#26304a;color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .stat-card{background:#141a29;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .stat-value{color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .stat-label{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .chart-container,
html[data-theme="dark"] body[data-ui-screen="match-detail"] .prediction-container{background:#141a29}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .probability-bar{background:#26304a}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .highlight-pred{background:#1b2338;color:#c3c9f8}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-prediction > section:not(.match-prediction-layout){background:#141a29!important;color:#e6ebf5!important;border:1px solid #26304a}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-prediction > section:not(.match-prediction-layout) a{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="match-detail"] .detail-prediction > p{color:#e6ebf5}
/* Coupon Luna */
html[data-theme="dark"] body[data-ui-screen="coupon"]{background:radial-gradient(ellipse at 77% 0%,#192344 0,transparent 34rem),#0b1020!important;color:#eef2fb!important}
html[data-theme="dark"] body[data-ui-screen="coupon"] .sidebar{background:#0d1424;border-right-color:#243049;box-shadow:none}
html[data-theme="dark"] body[data-ui-screen="coupon"] .brand-name{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="coupon"] .brand-name span{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .nav-caption{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="coupon"] .nav-link{color:#a3aec4}
html[data-theme="dark"] body[data-ui-screen="coupon"] .nav-link:hover,
html[data-theme="dark"] body[data-ui-screen="coupon"] .nav-link.active{background:#8b93f515;border-color:#8b93f530;color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .sidebar-note{background:linear-gradient(145deg,#151d31,#111726);border-color:#243049}
html[data-theme="dark"] body[data-ui-screen="coupon"] .note-pill{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .sidebar-note p{color:#96a2b8}
html[data-theme="dark"] body[data-ui-screen="coupon"] .crumb{color:#93a0b6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .crumb b{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="coupon"] .icon-btn{background:#ffffff10;color:#c3c9ff;border-color:#ffffff26}
html[data-theme="dark"] body[data-ui-screen="coupon"] .profile{background:#1b2338;color:#c3c9ff;border-color:#2a3550}
html[data-theme="dark"] body[data-ui-screen="coupon"] .hero{background:linear-gradient(112deg,#1a1b33 0%,#191a31 55%,#2a2150 100%);border-color:#3a3563;box-shadow:0 12px 35px rgba(0,0,0,.45)}
html[data-theme="dark"] body[data-ui-screen="coupon"] .card,
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview{background:#111827;border-color:#243049;box-shadow:0 8px 25px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview{background:linear-gradient(150deg,#151a2e,#101625)}
html[data-theme="dark"] body[data-ui-screen="coupon"] .section-title{color:#9aa5bb}
html[data-theme="dark"] body[data-ui-screen="coupon"] .section-title svg{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .section-aside{color:#b9c1ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .chip{background:#182036;border-color:#28324c;color:#b3bdd2}
html[data-theme="dark"] body[data-ui-screen="coupon"] .chip:hover{border-color:#5d68c7;color:#d7dcff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .auto-menu{background:#141b2d;border-color:#2a3550;box-shadow:0 18px 50px rgba(0,0,0,.55)}
html[data-theme="dark"] body[data-ui-screen="coupon"] .auto-option{color:#b9c3d6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .auto-option:hover{background:#1b2338}
html[data-theme="dark"] body[data-ui-screen="coupon"] .auto-option.chosen{color:#e3e8f4}
html[data-theme="dark"] body[data-ui-screen="coupon"] .radio{border-color:#657087}
html[data-theme="dark"] body[data-ui-screen="coupon"] .range{background:linear-gradient(90deg,#8b93f5 var(--progress,22%),#2a3550 var(--progress,22%))}
html[data-theme="dark"] body[data-ui-screen="coupon"] .range::-webkit-slider-thumb{background:#fff;border-color:#8b93f5;box-shadow:0 0 0 2px #8b93f5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .range::-moz-range-thumb{background:#fff;border-color:#8b93f5;box-shadow:0 0 0 2px #8b93f5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .range-value{color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .range-foot{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk{background:#161d30;border-color:#28324c}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk:hover{background:#1b2338}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk.active{border-color:#8b93f5;background:#8b93f50d;box-shadow:inset 0 0 0 1px #8b93f520}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk-name{color:#e3e8f4}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk.active .risk-name{color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk-threshold{color:#8b96ad}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk-dot{background:#4d5b76}
html[data-theme="dark"] body[data-ui-screen="coupon"] .risk.active .risk-dot{background:#8b93f5;box-shadow:0 0 8px #8b93f5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-title{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="coupon"] .live-pill{background:#8b93f51a;border-color:#8b93f540;color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .live-pill i{background:#8b93f5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-caption,
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-stat{color:#93a0b6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-stat{border-color:#222c44}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-stat b{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-stat .lime{color:#b9c1ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .preview-tip{background:#8b93f510;color:#a8b3c6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .generated{border-color:#5c68c9;background:#161d33}
html[data-theme="dark"] body[data-ui-screen="coupon"] .generated-title{color:#b9c1ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .generated-body{color:#a8b3c6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .toast{color:#dbe2f0}
html[data-theme="dark"] body[data-ui-screen="coupon"] .sticky-cta{background:linear-gradient(180deg,#0b102000,#0b1020e8 28%,#0b1020);border-top-color:#1c2740}
html[data-theme="dark"] body[data-ui-screen="coupon"] .cta-copy{color:#93a0b6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .cta-copy b{color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .mobile-nav{background:rgba(17,24,42,.95);border-color:#243049;box-shadow:0 8px 26px rgba(0,0,0,.5)}
html[data-theme="dark"] body[data-ui-screen="coupon"] .mobile-nav a{color:#8b96ad}
html[data-theme="dark"] body[data-ui-screen="coupon"] .mobile-nav a.active{color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-pick{background:#141b2d;border-color:#28324c}
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-league,
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-meta,
html[data-theme="dark"] body[data-ui-screen="coupon"] .provider-status,
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-audit,
html[data-theme="dark"] body[data-ui-screen="coupon"] .feed-status{color:#8b96ad}
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-teams{color:#e3e8f4}
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-selection{background:#8b93f520;color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-meta b,
html[data-theme="dark"] body[data-ui-screen="coupon"] .feed-status strong{color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-history-item{background:#111827;border-color:#243049}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-history-leg{background:#101625;border-color:#222c44}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-history-summary:after{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-status,
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-status{background:#2a2113;color:#e7bd74}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-status.won,
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-status.won{background:#12281d;color:#7ad6a2}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-status.lost,
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-status.lost{background:#2c1a1d;color:#f0a0a5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-status.void,
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-status.void{background:#1c2333;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-status.unknown,
html[data-theme="dark"] body[data-ui-screen="coupon"] .pick-status.unknown{background:#2a2113;color:#e7bd74}
html[data-theme="dark"] body[data-ui-screen="coupon"] .history-export label{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="coupon"] .history-export input{background:#0f1524;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .history-export button,
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-history-pagination button{background:#1b2338;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .generated-error{background:#2c1a1d;border-color:#5c2f35;color:#f0a0a5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .image-tools a{background:#1b2338;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="coupon"] .coupon-image-preview{border-color:#26304a}
/* Suivi des prédictions */
html[data-theme="dark"] body[data-ui-screen="tracking"]{--ink:#e6ebf5;--muted:#94a0b6;--line:#26304a;--accent:#a9b0ff;--bg:#0b0f1a}
html[data-theme="dark"] body[data-ui-screen="tracking"] .brand{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="tracking"] .nav a,
html[data-theme="dark"] body[data-ui-screen="tracking"] .button{background:#141a29;color:#b9c1f5;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="tracking"] .nav a.active{background:#5b64d8;border-color:#5b64d8;color:#fff}
html[data-theme="dark"] body[data-ui-screen="tracking"] .hero,
html[data-theme="dark"] body[data-ui-screen="tracking"] .panel,
html[data-theme="dark"] body[data-ui-screen="tracking"] .stat{background:#141a29;border-color:#26304a;box-shadow:0 5px 18px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="tracking"] .filters select{background:#0f1524;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="tracking"] .league{background:#101625;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="tracking"] .table th,
html[data-theme="dark"] body[data-ui-screen="tracking"] .table td{border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status{background:#1c2333;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.won{background:#12281d;color:#7ad6a2}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.lost{background:#2c1a1d;color:#f0a0a5}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.pending{background:#2a2113;color:#e7bd74}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.void{background:#1c2333;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.unknown{background:#2a2113;color:#e7bd74}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.live{background:#2c1a1d;color:#f0a0a5}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.finished{background:#12281d;color:#7ad6a2}
html[data-theme="dark"] body[data-ui-screen="tracking"] .status.upcoming{background:#2a2113;color:#e7bd74}
html[data-theme="dark"] body[data-ui-screen="tracking"] .pick-card{background:#141a29;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="tracking"] .live{color:#f08a90}
html[data-theme="dark"] body[data-ui-screen="tracking"] .footer{color:#7f8ba3}
/* Abonnement */
html[data-theme="dark"] body[data-ui-screen="subscription"] .card{background:#141a29;border-color:#26304a;box-shadow:0 14px 44px rgba(0,0,0,.5)}
html[data-theme="dark"] body[data-ui-screen="subscription"] a{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="subscription"] .eyebrow{color:#b9b0f0}
html[data-theme="dark"] body[data-ui-screen="subscription"] .muted{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="subscription"] .balance{background:#1a1a2e;border-color:#2f2a4a}
html[data-theme="dark"] body[data-ui-screen="subscription"] .price{background:#101625;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="subscription"] .price b{color:#b9b0f0}
html[data-theme="dark"] body[data-ui-screen="subscription"] .foot{color:#7f8ba3}
/* Profil joueur */
html[data-theme="dark"] body[data-ui-screen="profile"] .topnav{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="profile"] .topnav a{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="profile"] .profile-card,
html[data-theme="dark"] body[data-ui-screen="profile"] .panel{background:#141a29;border-color:#26304a;box-shadow:0 8px 28px rgba(0,0,0,.45)}
html[data-theme="dark"] body[data-ui-screen="profile"] .avatar,
html[data-theme="dark"] body[data-ui-screen="profile"] .avatar-placeholder{border-color:#141a29;background:#1b2338;color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="profile"] .subline,
html[data-theme="dark"] body[data-ui-screen="profile"] .member{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="profile"] .role{background:#232044;color:#c3b8f5}
html[data-theme="dark"] body[data-ui-screen="profile"] .btn{background:#1b2338;border-color:#2b3555;color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="profile"] .btn.secondary{background:#141a29;border-color:#26304a;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="profile"] .btn.primary{background:#5b64d8;border-color:#5b64d8;color:#fff}
html[data-theme="dark"] body[data-ui-screen="profile"] .stat{background:#101625;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="profile"] .stat strong{color:#b9c1f5}
html[data-theme="dark"] body[data-ui-screen="profile"] .stat span{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="profile"] .field{color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="profile"] .field input{background:#0f1524;border-color:#2a3550;color:#e6ebf5}
html[data-theme="dark"] body[data-ui-screen="profile"] .field small{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="profile"] .status.success{background:#12281d;color:#7ad6a2}
html[data-theme="dark"] body[data-ui-screen="profile"] .status.error{background:#2c1a1d;color:#f0a0a5}
/* Centre de notifications */
html[data-theme="dark"] body[data-ui-screen="notifications"]{--ink:#e6ebf5;--muted:#94a0b6;--line:#26304a;--accent:#a9b0ff;--bg:#0b0f1a}
html[data-theme="dark"] body[data-ui-screen="notifications"] .brand{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="notifications"] .hero,
html[data-theme="dark"] body[data-ui-screen="notifications"] .toolbar,
html[data-theme="dark"] body[data-ui-screen="notifications"] .notice{background:#141a29;border-color:#26304a;box-shadow:0 8px 28px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="notifications"] .counter{background:#22204a;color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="notifications"] .tabs button,
html[data-theme="dark"] body[data-ui-screen="notifications"] .filters select,
html[data-theme="dark"] body[data-ui-screen="notifications"] .mark-all{background:#101625;color:#b9c3d6;border-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="notifications"] .tabs button.active{background:#5b64d8;border-color:#5b64d8;color:#fff}
html[data-theme="dark"] body[data-ui-screen="notifications"] .mark-all{color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="notifications"] .notice.unread{background:linear-gradient(90deg,#1a1c33,#141a29 35%);border-left-color:#8b93f5}
html[data-theme="dark"] body[data-ui-screen="notifications"] .icon{background:#22204a}
html[data-theme="dark"] body[data-ui-screen="notifications"] .notice[data-category="coupon"] .icon{background:#12281d}
html[data-theme="dark"] body[data-ui-screen="notifications"] .notice[data-category="account"] .icon{background:#2a2113}
html[data-theme="dark"] body[data-ui-screen="notifications"] .notice[data-category="match"] .icon{background:#1b2338}
html[data-theme="dark"] body[data-ui-screen="notifications"] .content h2{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="notifications"] .content p{color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="notifications"] .meta{color:#7f8ba3}
html[data-theme="dark"] body[data-ui-screen="notifications"] .tag{background:#1c2333;color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="notifications"] .unread .tag{background:#232044;color:#c3c9ff}
html[data-theme="dark"] body[data-ui-screen="notifications"] .empty,
html[data-theme="dark"] body[data-ui-screen="notifications"] .loading,
html[data-theme="dark"] body[data-ui-screen="notifications"] .error{background:#141a29;border-color:#2a3550;color:#94a0b6}
html[data-theme="dark"] body[data-ui-screen="notifications"] .more{background:#101625;border-color:#26304a;color:#a9b0ff}
html[data-theme="dark"] body[data-ui-screen="notifications"] .toast{background:#2a3550;color:#eef2fb}
/* Connexion / inscription */
html[data-theme="dark"] body[data-ui-screen="auth"]{background:linear-gradient(135deg,#34305e 0%,#3d2554 100%)!important}
html[data-theme="dark"] body[data-ui-screen="auth"] .container{background:#141a29!important;color:#e6ebf5;box-shadow:0 20px 60px rgba(0,0,0,.55)}
html[data-theme="dark"] body[data-ui-screen="auth"] h2{color:#eef2fb}
html[data-theme="dark"] body[data-ui-screen="auth"] label{color:#a9b3c9}
html[data-theme="dark"] body[data-ui-screen="auth"] input{background:#0f1524!important;border-color:#2a3550!important;color:#e6ebf5!important}
html[data-theme="dark"] body[data-ui-screen="auth"] .links{border-top-color:#26304a}
html[data-theme="dark"] body[data-ui-screen="auth"] .links a{color:#a9b0ff}
/* Administration */
html[data-theme="dark"] body[data-ui-screen="admin"]{--admin-ink:#e6ebf5;--admin-muted:#94a0b6;--admin-line:#26304a;--admin-surface:#141a29;--admin-canvas:#0b0f1a;--admin-shadow:0 12px 34px rgba(0,0,0,.5);background:#0b0f1a!important;color:#e6ebf5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .header{background:#141a29!important;color:#e6ebf5!important;border-color:#26304a!important;box-shadow:var(--admin-shadow)}
html[data-theme="dark"] body[data-ui-screen="admin"] .header h1{background:none!important;background-image:none!important;color:#eef2fb!important;-webkit-text-fill-color:#eef2fb!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .header p{color:#94a0b6!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .stats-bar,
html[data-theme="dark"] body[data-ui-screen="admin"] .stats-grid .stat-card,
html[data-theme="dark"] body[data-ui-screen="admin"] .table-container,
html[data-theme="dark"] body[data-ui-screen="admin"] .filters,
html[data-theme="dark"] body[data-ui-screen="admin"] .nav-bar,
html[data-theme="dark"] body[data-ui-screen="admin"] .matches-table,
html[data-theme="dark"] body[data-ui-screen="admin"] .logs-section,
html[data-theme="dark"] body[data-ui-screen="admin"] .activity-log{background:#141a29!important;color:#dbe2f0!important;border-color:#26304a!important;box-shadow:0 8px 24px rgba(0,0,0,.4)}
html[data-theme="dark"] body[data-ui-screen="admin"] .stats-bar .stat-card{background:#101625!important;color:#dbe2f0!important;border-color:#26304a!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .stat-label{color:#94a0b6!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .stat-number,
html[data-theme="dark"] body[data-ui-screen="admin"] .stat-value{color:#b9c1f5!important;-webkit-text-fill-color:#b9c1f5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] table{background:#141a29!important;color:#dbe2f0!important}
html[data-theme="dark"] body[data-ui-screen="admin"] table th{background:#1b2338!important;color:#a9b3c9!important;border-color:#26304a!important}
html[data-theme="dark"] body[data-ui-screen="admin"] table td{background:#141a29!important;color:#dbe2f0!important;border-color:#26304a!important}
html[data-theme="dark"] body[data-ui-screen="admin"] table tr:hover td,
html[data-theme="dark"] body[data-ui-screen="admin"] tbody tr:hover{background:#1b2338!important}
html[data-theme="dark"] body[data-ui-screen="admin"] input,
html[data-theme="dark"] body[data-ui-screen="admin"] select,
html[data-theme="dark"] body[data-ui-screen="admin"] textarea{background:#0f1524!important;color:#e6ebf5!important;border-color:#2a3550!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .top-links a,
html[data-theme="dark"] body[data-ui-screen="admin"] .nav-bar a,
html[data-theme="dark"] body[data-ui-screen="admin"] .action-btn,
html[data-theme="dark"] body[data-ui-screen="admin"] .admin-btn,
html[data-theme="dark"] body[data-ui-screen="admin"] .btn,
html[data-theme="dark"] body[data-ui-screen="admin"] button,
html[data-theme="dark"] body[data-ui-screen="admin"] [type=submit],
html[data-theme="dark"] body[data-ui-screen="admin"] .pagination a,
html[data-theme="dark"] body[data-ui-screen="admin"] .pagination button{background:#1b2338!important;border-color:#2b3555!important;color:#b9c1f5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .top-links a:hover,
html[data-theme="dark"] body[data-ui-screen="admin"] .nav-bar a:hover,
html[data-theme="dark"] body[data-ui-screen="admin"] .action-btn:hover,
html[data-theme="dark"] body[data-ui-screen="admin"] .admin-btn:hover,
html[data-theme="dark"] body[data-ui-screen="admin"] .btn:hover,
html[data-theme="dark"] body[data-ui-screen="admin"] button:hover,
html[data-theme="dark"] body[data-ui-screen="admin"] [type=submit]:hover{background:#232c47!important;border-color:#3a4770!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .action-btn:not(.secondary),
html[data-theme="dark"] body[data-ui-screen="admin"] .admin-btn,
html[data-theme="dark"] body[data-ui-screen="admin"] .btn-primary,
html[data-theme="dark"] body[data-ui-screen="admin"] [data-action="primary"]{background:linear-gradient(135deg,#667eea,#764ba2)!important;border-color:transparent!important;color:#fff!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .action-btn.secondary{background:#161d30!important;color:#a9b3c9!important;border-color:#26304a!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .btn-danger,
html[data-theme="dark"] body[data-ui-screen="admin"] .admin-action--danger,
html[data-theme="dark"] body[data-ui-screen="admin"] form[action*="/delete"] button{background:#2c1a1d!important;border-color:#5c2f35!important;color:#f0a0a5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .match-card{background:#141a29!important;border-color:#26304a!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .info-item{background:#101625!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .info-label{color:#94a0b6!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .log-entry{background:#101625!important;color:#dbe2f0!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .log-entry.error{border-left-color:#d84f5b!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .log-entry.warning{border-left-color:#db9b39!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .log-entry.info{border-left-color:#6680d8!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .badge-admin{background:#232044!important;color:#c3b8f5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .badge-user{background:#1b2338!important;color:#b9c1f5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .game-badge{background:#1b2338!important;color:#b9c1f5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .status-en_attente{background:#2a2113!important;color:#e7bd74!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .status-en_cours{background:#1b2338!important;color:#b9c1f5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .status-termine{background:#12281d!important;color:#7ad6a2!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .status-annule{background:#2c1a1d!important;color:#f0a0a5!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .empty-state{color:#94a0b6!important}
html[data-theme="dark"] body[data-ui-screen="admin"] .pagination .current{background:#5b64d8;color:#fff}
/* Page générique (site) */
html[data-theme="dark"] body[data-ui-screen="site"] .container,
html[data-theme="dark"] body[data-ui-screen="site"] .card,
html[data-theme="dark"] body[data-ui-screen="site"] .panel{background:#141a29;border-color:#26304a;color:#e6ebf5}
/* Bouton clair/sombre */
#oracx-theme-toggle{position:fixed;z-index:10018;left:22px;bottom:22px;display:grid;place-items:center;width:48px;height:48px;padding:0;border:1px solid #dfe3ef;border-radius:50%;background:#fff;color:#5965c7;box-shadow:0 6px 22px #20283a26;cursor:pointer;transition:background .18s ease,border-color .18s ease,color .18s ease,transform .18s ease}
#oracx-theme-toggle:hover{transform:translateY(-1px)}
#oracx-theme-toggle svg{width:21px;height:21px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
#oracx-theme-toggle .icon-moon{display:none}
html[data-theme="dark"] #oracx-theme-toggle{background:#141a29;border-color:#2a3550;color:#c3c9ff;box-shadow:0 6px 22px rgba(0,0,0,.5)}
html[data-theme="dark"] #oracx-theme-toggle .icon-sun{display:none}
html[data-theme="dark"] #oracx-theme-toggle .icon-moon{display:block}
#oracx-theme-toggle.in-topbar{position:static;width:38px;height:38px;border-radius:12px;box-shadow:none}
#oracx-theme-toggle.in-topbar svg{width:18px;height:18px}
body[data-ui-screen="profile"] #oracx-theme-toggle{display:none!important}
@media(max-width:760px){#oracx-theme-toggle{display:none!important}}
"""

THEME_TOGGLE_WIDGET = (
    '<button id="oracx-theme-toggle" type="button" aria-label="Activer le mode sombre" '
    'aria-pressed="false" title="Passer en mode sombre">'
    '<svg class="icon-sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/>'
    '<path d="M12 3v2m0 14v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M3 12h2m14 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>'
    '<svg class="icon-moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 14.4A8.5 8.5 0 0 1 9.6 3.5 8.5 8.5 0 1 0 20.5 14.4z"/></svg>'
    '</button>'
    '<script id="oracx-theme-toggle-js">(function(){var KEY="' + THEME_STORAGE_KEY + '",'
    'root=document.documentElement,button=document.getElementById("oracx-theme-toggle");'
    'if(!button)return;var media=window.matchMedia?window.matchMedia("(prefers-color-scheme: dark)"):null;'
    'function stored(){try{var v=localStorage.getItem(KEY);return v==="dark"||v==="light"?v:null}catch(e){return null}}'
    'function paint(mode,persist){root.setAttribute("data-theme",mode);'
    'button.setAttribute("aria-pressed",mode==="dark"?"true":"false");'
    'button.setAttribute("aria-label",mode==="dark"?"Activer le mode clair":"Activer le mode sombre");'
    'button.setAttribute("title",mode==="dark"?"Passer en mode clair":"Passer en mode sombre");'
    'document.querySelectorAll(\'meta[name="theme-color"]\').forEach(function(meta){'
    'if(!meta.dataset.lightValue)meta.dataset.lightValue=meta.getAttribute("content")||"";'
    'meta.setAttribute("content",mode==="dark"?"' + THEME_DARK_BG + '":meta.dataset.lightValue)});'
    'if(persist){try{localStorage.setItem(KEY,mode)}catch(e){}}}'
    'function current(){return root.getAttribute("data-theme")==="dark"?"dark":"light"}'
    'var topbar=document.querySelector(".top-actions");'
    'if(topbar){button.classList.add("in-topbar");topbar.insertBefore(button,topbar.firstChild)}'
    'paint(current(),false);'
    'button.addEventListener("click",function(){paint(current()==="dark"?"light":"dark",true)});'
    'if(media){var onChange=function(event){if(!stored())paint(event.matches?"dark":"light",false)};'
    'if(media.addEventListener)media.addEventListener("change",onChange);else if(media.addListener)media.addListener(onChange)}'
    'window.addEventListener("storage",function(event){if(event.key===KEY){'
    'paint(stored()||(media&&media.matches?"dark":"light"),false)}}'
    ');})();</script>'
)


WEB_PRESENCE_PULSE = (
    '<script id="oracx-presence-js">(function(){var URL="/api/activity/pulse",'
    'TIMER=null,last=0;'
    'function beat(){if(document.visibilityState==="hidden")return;'
    'var now=Date.now();if(now-last<30000)return;last=now;'
    'try{fetch(URL,{method:"POST",headers:{"Content-Type":"application/json"},'
    'body:JSON.stringify({platform:"web"}),credentials:"same-origin",keepalive:true})'
    '.catch(function(){})}catch(e){}}'
    'function start(){if(TIMER)return;beat();TIMER=setInterval(beat,60000)}'
    'function stop(){if(TIMER){clearInterval(TIMER);TIMER=null}}'
    'document.addEventListener("visibilitychange",function(){'
    'if(document.visibilityState==="hidden")stop();else start()});'
    'window.addEventListener("pagehide",stop);'
    'start();})();</script>'
)


@app.after_request
def apply_shared_apple_inspired_design(response):
    """Apply shared typographic, spacing and focus refinements to every HTML screen."""
    if response.mimetype != 'text/html':
        return response
    # Rafraichissement AJAX de l'accueil : ne renvoyer que la liste des
    # matchs, sans le CSS partage ni les widgets flottants.
    if (request.path == '/'
            and request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            and request.args.get('fragment') == '1'):
        try:
            fragment_html = response.get_data(as_text=True)
        except UnicodeDecodeError:
            fragment_html = ''
        section = re.search(
            r'<section class="matches-content"[^>]*>.*?</section>',
            fragment_html, flags=re.IGNORECASE | re.DOTALL)
        if section:
            response.set_data(section.group(0))
            response.headers['Cache-Control'] = 'no-store'
            return response
    try:
        html = response.get_data(as_text=True)
        screen = ('admin' if request.path.startswith('/admin') else
                  'auth' if request.path in ('/login', '/register') else
                  'coupon' if request.path.startswith('/coupon') else
                  'tracking' if request.path == '/suivi' else
                  'subscription' if request.path == '/subscription' else
                  'match-detail' if request.path.startswith(('/match/', '/real/')) else
                  'notifications' if request.path.startswith('/notifications') else
                  'profile' if request.path.startswith('/profile') else
                  'home' if request.path in ('/', '/matchs-collectes') else 'site')
        html = re.sub(r'<body\b([^>]*)>',
                      lambda match: '<body' + match.group(1) + f' data-ui-screen="{screen}">',
                      html, count=1, flags=re.IGNORECASE)
        if re.search(r'</head\s*>', html, flags=re.IGNORECASE):
            style_tag = (f'<style id="shared-app-design">{APPLE_INSPIRED_UI_CSS}'
                         f'{SITE_DARK_THEME_CSS}</style>')
            html = re.sub(r'</head\s*>', style_tag + '</head>', html, count=1, flags=re.IGNORECASE)
            html = re.sub(r'(<head\b[^>]*>)', lambda match: match.group(1) + THEME_BOOTSTRAP_SCRIPT,
                          html, count=1, flags=re.IGNORECASE)
        if response.status_code == 200 and not request.path.startswith('/api/'):
            if re.search(r'</body\s*>', html, flags=re.IGNORECASE):
                from assistant_routes import FLOATING_WIDGET
                widgets = FLOATING_WIDGET + THEME_TOGGLE_WIDGET
                if session.get('user_id'):
                    widgets += NOTIFICATION_BELL_WIDGET
                    if screen != 'auth':
                        widgets += WEB_PRESENCE_PULSE
                if screen in ('home', 'tracking', 'match-detail', 'subscription', 'profile', 'notifications'):
                    active_route = ('tracking' if screen == 'tracking' else
                                    'subscription' if screen == 'subscription' else
                                    'profile' if screen == 'profile' else
                                    '' if screen == 'notifications' else 'home')
                    nav = (re.sub(r'data-route="' + active_route + r'"',
                                  'data-route="' + active_route + '" class="active"',
                                  APP_PLAYER_MOBILE_NAV, count=1)
                           if active_route else APP_PLAYER_MOBILE_NAV)
                    widgets += nav
                html = re.sub(r'</body\s*>', lambda _match: widgets + '</body>',
                              html, count=1, flags=re.IGNORECASE)
        response.set_data(html)
    except (RuntimeError, UnicodeDecodeError):
        # Leave unusual or streamed responses untouched.
        pass
    return response

from site_audit import register_site_audit
register_site_audit(app)
db.init_app(app)

MATCH_API_URL = os.getenv(
    "MATCH_API_URL",
    "https://starz-relay-dash.lovable.app/api/888/live"
    "?sports=85&count=200&lng=fr&country=96",
).strip()
MATCH_API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/139.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "public, max-age=5",
}
MATCH_FEED_PROXY = os.getenv("MATCH_FEED_PROXY", "").strip()
MATCH_FEED_MIN_INTERVAL = datetime.timedelta(seconds=12)
_MATCH_FEED_LOCK = threading.Lock()
_MATCH_FEED_MEMORY = None
_MATCH_FEED_MEMORY_AT = None
_MATCH_FEED_MEMORY_SOURCE = None
_MATCH_FEED_MEMORY_STALE = False
_MATCH_FEED_LAST_ATTEMPT_AT = None
_MATCH_FEED_LAST_FAILURE = None
_MATCH_FEED_REFRESHING = False
LOGO_RELAY_BASE = "https://logo-shield-buddy.lovable.app/api/logo"


def _888starz_logo_url(match, file_key, id_key=None, folder="logo_teams"):
    """Build a safe logo URL from a 888Starz feed filename or numeric image ID."""
    image = match.get(file_key)
    if isinstance(image, (list, tuple)):
        image = image[0] if image else None
    if isinstance(image, dict):
        image = image.get("File") or image.get("F") or image.get("Name") or image.get("N")
    if isinstance(image, str):
        filename = image.strip().replace("\\", "/").rsplit("/", 1)[-1]
        if filename.isdigit():
            filename += ".png"
    else:
        filename = ""

    if not filename and id_key:
        image_id = match.get(id_key)
        if isinstance(image_id, int) and not isinstance(image_id, bool) and image_id > 0:
            filename = f"{image_id}.png"
        elif isinstance(image_id, str) and image_id.strip().isdigit() and int(image_id.strip()) > 0:
            filename = f"{int(image_id.strip())}.png"

    if not filename or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", filename):
        return ""
    return f"https://888starz.bet/sfiles/{folder}/{urllib.parse.quote(filename)}"


def _logo_relay_url(kind, image_id=None, image_file=None, name="", size="small"):
    """Build a URL for the provided logo CDN relay, with values URL-encoded."""
    if kind not in ("team", "championship"):
        return ""
    params = {"id": image_id or "", "img": image_file or "", "name": name or ""}
    if kind == "team":
        params["size"] = size
    if not any(str(value or "").strip() for value in params.values()):
        return ""
    return f"{LOGO_RELAY_BASE}/{kind}?{urllib.parse.urlencode(params)}"


def _feed_logo_file(match, key):
    """Extract a feed logo filename without trusting a supplied remote host."""
    image = match.get(key)
    if isinstance(image, (list, tuple)):
        image = image[0] if image else ""
    if isinstance(image, dict):
        image = image.get("File") or image.get("F") or image.get("Name") or image.get("N") or ""
    if not isinstance(image, str):
        return ""
    filename = image.strip().replace("\\", "/").rsplit("/", 1)[-1]
    return filename if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", filename) else ""


def _match_logo_assets(match):
    """Return team and competition logos via the configured 888Starz logo relay."""
    sport_image = match.get("SIMG")
    sport_logo = ""
    if isinstance(sport_image, str) and sport_image.strip().startswith("/genfiles/"):
        safe_path = sport_image.strip()
        if re.fullmatch(r"/genfiles/[A-Za-z0-9_./-]{1,180}", safe_path) and ".." not in safe_path:
            sport_logo = "https://888starz.bet" + urllib.parse.quote(safe_path, safe="/._-")
    if not sport_logo:
        sport_logo = _888starz_logo_url(match, "SIMG", folder="logo_leagues")
    team1_file = _feed_logo_file(match, "O1IMG")
    team2_file = _feed_logo_file(match, "O2IMG")
    team1_logo = _logo_relay_url("team", match.get("O1I"), team1_file,
                                 match.get("O1E") or match.get("O1") or "")
    team2_logo = _logo_relay_url("team", match.get("O2I"), team2_file,
                                 match.get("O2E") or match.get("O2") or "")
    # Keep 888Starz-only direct IDs as an extra retry before showing initials.
    team1_id = match.get("O1I")
    team2_id = match.get("O2I")
    team1_id_logo = _888starz_logo_url({"O1I": team1_id}, "O1IMG", "O1I")
    team2_id_logo = _888starz_logo_url({"O2I": team2_id}, "O2IMG", "O2I")
    return {
        "team1_logo": team1_logo,
        "team2_logo": team2_logo,
        "team1_logo_fallback": team1_id_logo if team1_id_logo != team1_logo else "",
        "team2_logo_fallback": team2_id_logo if team2_id_logo != team2_logo else "",
        "league_logo": _logo_relay_url("championship", match.get("LI"),
                                       _feed_logo_file(match, "CHIMG"),
                                       match.get("L") or match.get("LE") or ""),
        "sport_logo": sport_logo,
    }


def _same_origin_888starz_logo(url):
    """Validate URLs for the same-origin proxy or trusted CORS logo relay."""
    try:
        parsed = urllib.parse.urlparse(str(url or ""))
        if (parsed.scheme == "https" and parsed.hostname == "logo-shield-buddy.lovable.app"
                and parsed.port is None and parsed.username is None
                and parsed.path in ("/api/logo/team", "/api/logo/championship")
                and parsed.query and not parsed.fragment):
            return urllib.parse.urlunparse(parsed._replace(fragment=""))
        if parsed.scheme != "https" or parsed.hostname != "888starz.bet":
            return ""
        asset_path = parsed.path.lstrip("/")
        if not (re.fullmatch(r"sfiles/(?:logo_teams|logo_leagues)/[A-Za-z0-9][A-Za-z0-9._-]{0,127}", asset_path)
                or re.fullmatch(r"genfiles/cms/[A-Za-z0-9][A-Za-z0-9._-]{0,127}", asset_path)):
            return ""
        return "/api/888starz-logo/" + urllib.parse.quote(asset_path, safe="/._-")
    except (TypeError, ValueError):
        return ""


@app.route('/api/888starz-logo/<path:asset_path>')
def proxy_888starz_logo(asset_path):
    """Serve known public logo assets same-origin so browser canvas can export them."""
    if not (re.fullmatch(r"sfiles/(?:logo_teams|logo_leagues)/[A-Za-z0-9][A-Za-z0-9._-]{0,127}", asset_path)
            or re.fullmatch(r"genfiles/cms/[A-Za-z0-9][A-Za-z0-9._-]{0,127}", asset_path)):
        return "Logo introuvable", 404
    try:
        upstream = requests.get(
            "https://888starz.bet/" + asset_path,
            headers={"Accept": "image/avif,image/webp,image/png,image/*,*/*;q=0.8",
                     "User-Agent": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/139.0.0.0 Mobile Safari/537.36",
                     "Referer": "https://888starz.bet/"},
            timeout=6,
        )
        content_type = upstream.headers.get("Content-Type", "").split(";", 1)[0].lower()
        image_signatures = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")
        is_image = content_type.startswith("image/") or any(
            upstream.content.startswith(signature) for signature in image_signatures)
        if upstream.status_code != 200 or not is_image:
            return "Logo introuvable", 404
        if not content_type.startswith("image/"):
            content_type = "image/png" if upstream.content.startswith(image_signatures[0]) else "image/jpeg"
        return Response(upstream.content, mimetype=content_type,
                        headers={"Cache-Control": "public, max-age=86400"})
    except requests.RequestException:
        return "Logo temporairement indisponible", 502


def _match_1x2_odds(match):
    """Return the complete available 1/X/2 quote set from the compact 888Starz feed."""
    labels = {1: "1", 2: "X", 3: "2"}
    odds = {}
    groups = []
    for entry in match.get("E", []) if isinstance(match.get("E"), list) else []:
        if isinstance(entry, dict):
            groups.append(entry)
    for event in match.get("AE", []) if isinstance(match.get("AE"), list) else []:
        if isinstance(event, dict):
            groups.append(event)
    for group in groups:
        if group.get("G") == 1 and group.get("T") in labels and group.get("C") is not None:
            odds[labels[group["T"]]] = group.get("C")
        markets = group.get("ME", [])
        if isinstance(markets, list):
            for market in markets:
                if isinstance(market, dict) and market.get("G", group.get("G")) == 1 and market.get("T") in labels and market.get("C") is not None:
                    odds[labels[market["T"]]] = market.get("C")
    return [{"label": label, "cote": odds[label]} for label in ("1", "X", "2") if label in odds]


def _match_1x2_odds_map(match):
    """Return the live 888Starz 1/X/2 prices in the format used by providers."""
    return {item["label"]: item["cote"] for item in _match_1x2_odds(match)}


def _valid_decimal_odds(value):
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) and parsed > 1 else None
    except (TypeError, ValueError):
        return None


def _match_bookmaker_odds(match, family, selection, line=None):
    """Resolve the selected market's offered 888Starz price, never a model price."""
    # Un seul résolveur pour tous les marchés : la cote attachée est toujours
    # celle de l'issue demandée (côté, ligne, score), jamais le premier prix du
    # groupe. Handicap, totaux par équipe et 1X2 passent par la même porte.
    quote = resolve_market_quote(match, family, selection, line)
    return quote.get("odds") if quote.get("status") == "matched" else None


def _match_competition(match):
    """Read the compact 888Starz competition field, with legacy aliases."""
    for key in ("L", "LE"):
        value = match.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "–"


def _render_feed_logo(url, alt="", fallback=None, class_name="feed-logo", image_fallback=None):
    """Render a 888Starz CDN image and a local letter fallback without mirror hosts."""
    fallback_html = html.escape(str(fallback or ""))
    if not url:
        return f'<span class="{class_name}">{fallback_html}</span>' if fallback is not None else ""
    # Réutilise le relais même origine déjà employé dans le coupon et son image.
    url = _same_origin_888starz_logo(url) or url
    image_fallback = _same_origin_888starz_logo(image_fallback)
    error_handler = (f"if(this.dataset.fallback && !this.dataset.triedFallback){{this.dataset.triedFallback='1';this.src=this.dataset.fallback}}else{{this.hidden=true;this.nextElementSibling.hidden=false}}"
                     if image_fallback else "this.hidden=true;this.nextElementSibling.hidden=false")
    image = (
        f'<img src="{html.escape(url, quote=True)}" alt="{html.escape(str(alt), quote=True)}" '
        f'data-fallback="{html.escape(image_fallback, quote=True)}" '
        'loading="lazy" decoding="async" '
        f'onerror="{error_handler}">'
    )
    if fallback is None:
        return f'<span class="{class_name}">{image}</span>'
    return f'<span class="{class_name}">{image}<span class="feed-logo-fallback" hidden>{fallback_html}</span></span>'


def _feed_scoreboard(match):
    """Score du flux via la règle unique de VERITAS : jamais de zéro inventé."""
    return feed_rules.scores(match)


def _refresh_live_matches(cache_path, cache_max_age):
    """Telecharge le flux 888Starz ; repli disque ou erreur exploitable."""
    global _MATCH_FEED_MEMORY, _MATCH_FEED_MEMORY_AT, _MATCH_FEED_MEMORY_SOURCE
    global _MATCH_FEED_MEMORY_STALE, _MATCH_FEED_LAST_FAILURE
    now = datetime.datetime.now(datetime.timezone.utc)
    proxies = {"http": MATCH_FEED_PROXY, "https": MATCH_FEED_PROXY} if MATCH_FEED_PROXY else None
    try:
        response = requests.get(
            MATCH_API_URL,
            headers={**MATCH_API_HEADERS, "Referer": "https://888starz.bet/"},
            proxies=proxies,
            timeout=12,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("Success") is not True:
            raise ValueError("Le flux 888Starz n'a pas confirmé Success=true")
        matches = payload.get("Value")
        if not isinstance(matches, list):
            raise ValueError("Le champ Value du flux 888Starz n'est pas un tableau")

        fetched_at = datetime.datetime.now(datetime.timezone.utc)
        source = "888starz"
        with _MATCH_FEED_LOCK:
            _MATCH_FEED_MEMORY = matches
            _MATCH_FEED_MEMORY_AT = fetched_at
            _MATCH_FEED_MEMORY_SOURCE = source
            _MATCH_FEED_MEMORY_STALE = False
            _MATCH_FEED_LAST_FAILURE = None
        try:
            os.makedirs(app.instance_path, exist_ok=True)
            temp_path = cache_path + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as cache_file:
                json.dump({"fetched_at": fetched_at.isoformat(), "source": source,
                           "matches": matches}, cache_file)
            os.replace(temp_path, cache_path)
        except (OSError, TypeError, ValueError) as cache_error:
            app.logger.warning("Impossible d'écrire le cache 888Starz: %s", cache_error)
        return matches, False, fetched_at, source
    except Exception as feed_error:
        failure = f"888Starz: {feed_error}"
        app.logger.warning("Échec du flux %s", failure)

    try:
        with open(cache_path, "r", encoding="utf-8") as cache_file:
            cached = json.load(cache_file)
        fetched_at = datetime.datetime.fromisoformat(cached["fetched_at"])
        matches = cached["matches"]
        source = cached.get("source")
        if source != "888starz":
            raise ValueError("Cache ignoré : il ne provient pas de 888Starz")
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=datetime.timezone.utc)
        if isinstance(matches, list) and now - fetched_at <= cache_max_age:
            with _MATCH_FEED_LOCK:
                _MATCH_FEED_MEMORY = matches
                _MATCH_FEED_MEMORY_AT = fetched_at
                _MATCH_FEED_MEMORY_SOURCE = source
                _MATCH_FEED_MEMORY_STALE = True
                _MATCH_FEED_LAST_FAILURE = None
            app.logger.warning(
                "Les flux sont indisponibles; utilisation du cache de %s (%s)",
                source, fetched_at.isoformat())
            return matches, True, fetched_at, source
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        pass
    failure_message = "Flux 888Starz indisponible; " + failure
    with _MATCH_FEED_LOCK:
        _MATCH_FEED_LAST_FAILURE = failure_message
        if _MATCH_FEED_MEMORY is not None:
            _MATCH_FEED_MEMORY_STALE = True
    raise requests.RequestException(failure_message)


def _background_refresh_live_matches(cache_path, cache_max_age):
    global _MATCH_FEED_REFRESHING
    try:
        _refresh_live_matches(cache_path, cache_max_age)
    except Exception:
        pass
    finally:
        with _MATCH_FEED_LOCK:
            _MATCH_FEED_REFRESHING = False


def fetch_live_matches(with_metadata=False):
    """Sert le cache 888Starz et rafraichit en tache de fond a l'expiration."""
    global _MATCH_FEED_LAST_ATTEMPT_AT, _MATCH_FEED_LAST_FAILURE, _MATCH_FEED_REFRESHING
    cache_path = os.path.join(app.instance_path, "live_matches_cache.json")
    cache_max_age = datetime.timedelta(hours=6)
    now = datetime.datetime.now(datetime.timezone.utc)
    start_refresh = False
    refresh_now = False
    with _MATCH_FEED_LOCK:
        has_memory = _MATCH_FEED_MEMORY is not None
        due = (not _MATCH_FEED_LAST_ATTEMPT_AT or
               now - _MATCH_FEED_LAST_ATTEMPT_AT >= MATCH_FEED_MIN_INTERVAL)
        if has_memory:
            cached_matches = _MATCH_FEED_MEMORY
            metadata = (_MATCH_FEED_MEMORY_STALE, _MATCH_FEED_MEMORY_AT,
                        _MATCH_FEED_MEMORY_SOURCE)
            if due and not _MATCH_FEED_REFRESHING:
                _MATCH_FEED_LAST_ATTEMPT_AT = now
                _MATCH_FEED_REFRESHING = True
                start_refresh = True
        elif not due:
            if _MATCH_FEED_LAST_FAILURE:
                raise requests.RequestException(_MATCH_FEED_LAST_FAILURE)
        else:
            _MATCH_FEED_LAST_ATTEMPT_AT = now
            _MATCH_FEED_LAST_FAILURE = None
            refresh_now = True
    if has_memory:
        if start_refresh:
            threading.Thread(
                target=_background_refresh_live_matches,
                args=(cache_path, cache_max_age),
                name="live-feed-refresh", daemon=True).start()
        return (cached_matches, *metadata) if with_metadata else cached_matches
    if not refresh_now:
        raise requests.RequestException("Flux 888Starz indisponible")
    matches, stale, fetched_at, source = _refresh_live_matches(cache_path, cache_max_age)
    metadata = (stale, fetched_at, source)
    return (matches, *metadata) if with_metadata else matches


@app.route("/api/feed")
def api_live_feed():
    """Relais serveur du flux 888Starz, avec un cache HTTP court côté client."""
    try:
        matches, is_stale, updated_at, source = fetch_live_matches(with_metadata=True)
        response = jsonify(
            Success=True,
            Value=matches,
            source=source,
            stale=is_stale,
            updated_at=updated_at.isoformat() if updated_at else None,
        )
        response.headers["Cache-Control"] = "public, max-age=5"
        response.headers["X-Match-Feed-Source"] = "888Starz"
        return response
    except requests.RequestException as feed_error:
        response = jsonify(Success=False, Value=[], error=str(feed_error))
        response.status_code = 503
        response.headers["Cache-Control"] = "no-store"
        response.headers["Retry-After"] = str(int(MATCH_FEED_MIN_INTERVAL.total_seconds()))
        return response


def real_feed_matches():
    """Flux réel général + grandes ligues, fusionnés sans doublon.

    Les grandes ligues (Premier League, Liga, Serie A, Bundesliga, Ligue 1,
    coupes européennes, Eredivisie) viennent d'un flux séparé 888starz et
    complètent la liste. Un match déjà publié par le flux général garde sa
    version (et ses cotes) ; la comparaison se fait sur les deux noms et
    l'horaire, à une demi-heure près.
    """
    try:
        matches, is_stale, updated_at, source = sport_reel.fetch_real_matches(
            with_metadata=True)
    except requests.RequestException:
        try:
            extra = top_leagues.fetch_matches()
        except Exception:
            extra = []
        if not extra:
            raise
        return ([dict(item) for item in sorted(extra, key=lambda row: row.get("S") or 0)],
                False, top_leagues.utcnow(), "Grandes ligues 888starz")
    try:
        extra = top_leagues.fetch_matches()
    except Exception:
        extra = []
    if not extra:
        return matches, is_stale, updated_at, source
    # `sport_reel` rend sa liste de cache : on travaille sur une copie pour
    # ne pas y injecter les grandes ligues (le coupon lit le même cache).
    matches = list(matches)
    known_ids = {item.get("I") for item in matches}
    index = {}
    for item in matches:
        index.setdefault(top_leagues.fixture_key(item), []).append(item.get("S") or 0)
    added = 0
    for match in extra:
        if match.get("I") in known_ids:
            continue
        slots = index.get(top_leagues.fixture_key(match)) or []
        if any(abs(slot - (match.get("S") or 0)) <= top_leagues.WINDOW for slot in slots):
            continue
        matches.append(match)
        known_ids.add(match.get("I"))
        slots.append(match.get("S") or 0)
        index[top_leagues.fixture_key(match)] = slots
        added += 1
    if not added:
        return matches, is_stale, updated_at, source
    ordered = sorted(
        matches,
        key=lambda item: (0 if item.get("SC", {}).get("CPS") else 1, item.get("S") or 0),
    )
    return ordered, is_stale, updated_at, f"{source} + grandes ligues 888starz"


def fetch_world_matches(world):
    """Flux du monde demandé : « real », « fifa » ou « pes ».

    Le foot réel est déjà réécrit au schéma de la carte par `sport_reel`, pour
    que l'accueil, l'API et l'application lisent exactement les mêmes champs.
    Les grandes ligues s'ajoutent avec le même schéma. Le PES vient de son
    propre flux cyber (sport 144) et garde le même schéma de carte.
    """
    if world == "real":
        return real_feed_matches()
    if world == "pes":
        return pes_feed.fetch_matches(with_metadata=True)
    return fetch_live_matches(with_metadata=True)


@app.route("/api/feed/real")
def api_real_feed():
    """Matchs de football réel dans le schéma compact de la carte."""
    try:
        matches, is_stale, updated_at, source = real_feed_matches()
    except requests.RequestException as feed_error:
        response = jsonify(Success=False, Value=[], error=str(feed_error))
        response.status_code = 503
        response.headers["Cache-Control"] = "no-store"
        response.headers["Retry-After"] = "5"
        return response
    response = jsonify(
        Success=True,
        Value=matches,
        world="real",
        source=source,
        stale=is_stale,
        updated_at=updated_at.isoformat() if updated_at else None,
    )
    response.headers["Cache-Control"] = "public, max-age=5"
    response.headers["X-Match-Feed-Source"] = sport_reel.SOURCES[0][0]
    return response


@app.route("/api/feed/pes")
def api_pes_feed():
    """Matchs PES (sport 144) dans le schéma compact de la carte."""
    try:
        matches, is_stale, updated_at, source = pes_feed.fetch_matches(with_metadata=True)
    except requests.RequestException as feed_error:
        response = jsonify(Success=False, Value=[], error=str(feed_error))
        response.status_code = 503
        response.headers["Cache-Control"] = "no-store"
        response.headers["Retry-After"] = "5"
        return response
    response = jsonify(
        Success=True,
        Value=matches,
        world="pes",
        source=source,
        stale=is_stale,
        updated_at=updated_at.isoformat() if updated_at else None,
    )
    response.headers["Cache-Control"] = "public, max-age=5"
    response.headers["X-Match-Feed-Source"] = source or pes_feed.SPORT_NAME
    return response


def _pes_feed_match(match_id):
    """Match PES par identifiant, avec l'état du flux pour le diagnostic."""
    try:
        matches, is_stale, updated_at, source = pes_feed.fetch_matches(with_metadata=True)
    except requests.RequestException:
        return None, True, None, None
    match = next((m for m in matches
                  if str(m.get("I")) == str(match_id)), None)
    return match, is_stale, updated_at, source


def _pes_market_rows(match, engine_entry=None):
    """Sélections cotées d'un match PES, enrichies des probabilités moteur.

    Sans moteur (fiche gratuite), seules les cotes du flux sont renvoyées :
    les probabilités restent la partie payante de l'analyse.
    """
    rows = []
    for row in pes_feed.market_selections(match):
        item = {
            "family": row["family"],
            "market": row["market"],
            "selection": row["selection"],
            "side": row["side"],
            "line": row.get("line"),
            "line_text": pes_feed._line_text(
                row.get("line"), signed=row.get("family") == "handicap"),
            "odds": row["C"],
        }
        if engine_entry is not None:
            quote = solana_pes_api.lookup(engine_entry, row.get("T"), row.get("line"))
            item["probability"] = (round(float(quote["probability"]), 4)
                                   if quote else None)
            item["fair_odds"] = quote.get("fair_odds") if quote else None
            item["value"] = bool(quote.get("value")) if quote else False
            item["model"] = quote is not None
        rows.append(item)
    return rows


def _pes_book_odds(match_id, market, selection, side, line):
    """Cote du flux pour une sélection PES, quand le client n'en a pas résolue.

    Le ticket de l'application connaît le libellé affiché, pas toujours la
    cote (handicap, pair/impair, score exact, totaux par équipe). On
    reconvertit la demande en couple (Type, Param) — la même conversion que
    le code — puis on cherche la ligne du flux qui produit ce couple.
    """
    try:
        matches = pes_feed.fetch_matches()
    except requests.RequestException:
        return None
    match = next((m for m in matches if str(m.get("I")) == str(match_id)), None)
    if match is None:
        return None
    base = {
        "match_id": match_id, "home": match.get("O1"), "away": match.get("O2"),
        "market": market, "selection": selection, "side": side or "",
        "line": line, "is_pes": True,
    }
    target, _ = selection_to_leg(base)
    if target is None:
        return None
    for row in pes_feed.market_selections(match):
        candidate = dict(base)
        candidate.update({
            "market": row["market"], "market_key": row["family"],
            "selection": row["selection"], "side": row["side"],
            "line": row.get("line"),
        })
        leg, _ = selection_to_leg(candidate)
        if leg == target:
            return row.get("C")
    return None


@app.route('/api/pes/match/<int:match_id>')
@limiter.limit("60 per minute")
def api_pes_match(match_id):
    """Fiche d'un match PES : carte du flux et toutes ses sélections cotées."""
    match, is_stale, updated_at, source = _pes_feed_match(match_id)
    if match is None:
        return jsonify(Success=False, Value=None,
                       error="Ce match n'est plus dans le flux PES."), 404
    response = jsonify(Success=True, Value={
        "match": match,
        "markets": _pes_market_rows(match),
        "stale": bool(is_stale),
        "updated_at": updated_at.isoformat() if updated_at else None,
        "source": source or pes_feed.SPORT_NAME,
    })
    response.headers["Cache-Control"] = "public, max-age=5"
    return response


@app.route('/api/pes/match/<int:match_id>/prediction', methods=['GET', 'POST'])
@limiter.limit("20 per minute")
def api_pes_match_prediction(match_id):
    """Analyse Solana PES d'un match, débitée après confirmation (essai/crédit)."""
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False, error="Connectez-vous pour consulter cette prédiction."), 401
    # L'identifiant est namespacé : les ids PES et FIFA partagent le même
    # espace numérique, sans préfixe un essai PES débloquerait le match FIFA
    # qui porte le même nombre.
    access_key = f"pes-{match_id}"
    access = prediction_access_for(user, access_key)
    if access == "disabled":
        return jsonify(success=False, error="Ce compte est désactivé. Contactez l’administrateur."), 403
    if access == "no_credits":
        return jsonify(success=False,
                       error="Aucun crédit de prédiction disponible. Contactez l’administrateur pour recharger votre solde.",
                       credits_remaining=prediction_credit_balance(user.id)), 403
    # Analyse servie sans nouveau débit : le client doit dire pourquoi, au lieu
    # de laisser croire que la prédiction est devenue gratuite.
    free_reason = {"unlimited": "admin",
                   "same_trial": "trial_used",
                   "same_credit": "already_unlocked"}.get(access)

    confirmation_key = f"pes_prediction_confirmation_{match_id}"
    if access in ("trial", "credit") and request.method == "GET":
        token = secrets.token_urlsafe(32)
        session[confirmation_key] = {
            "token": token, "user_id": user.id,
            "access": access, "created_at": time.time(),
        }
        if access == "trial":
            message = "Cette analyse de match PES utilise votre prédiction d’essai gratuite. Confirmer pour lancer Solana PES ?"
        else:
            message = ("L’analyse Solana PES de ce match utilisera 1 crédit de prédiction. "
                       f"Solde actuel : {prediction_credit_balance(user.id)}. Aucun crédit ne sera débité avant confirmation.")
        return jsonify(success=True, confirmation_required=True, confirmation_token=token,
                       trial_prediction=access == "trial", credits_to_use=0 if access == "trial" else 1,
                       credits_remaining=prediction_credit_balance(user.id), message=message)

    if access in ("trial", "credit"):
        body = request.get_json(silent=True) or {}
        pending = session.get(confirmation_key) or {}
        token = str(body.get("confirmation_token") or "")
        token_valid = bool(
            token and pending.get("token") == token
            and str(pending.get("user_id")) == str(user.id)
            and pending.get("access") == access
            and time.time() - float(pending.get("created_at") or 0) <= 900
        )
        if not token_valid:
            session.pop(confirmation_key, None)
            return jsonify(success=False,
                           error="Cette confirmation a expiré. Relancez l’analyse du match PES."), 409
        session.pop(confirmation_key, None)

    match, is_stale, feed_updated_at, feed_source = _pes_feed_match(match_id)
    if match is None:
        return jsonify(success=False, error="Ce match n'est plus dans le flux PES."), 404
    if is_stale:
        return jsonify(success=False, error="Le flux PES est ancien ; l’analyse est suspendue."), 503
    try:
        engine_live = solana_pes_api.live()
    except solana_pes_api.SolanaPesError as exc:
        app.logger.info("Solana PES indisponible pour match %s: %s", match_id, exc)
        return jsonify(success=False, error=str(exc)), 503
    engine_entry = (engine_live.get("index") or {}).get(str(match_id))
    if not engine_entry or not engine_entry.get("markets"):
        return jsonify(success=False,
                       error="Le moteur Solana PES ne publie pas d’analyse pour ce match. Aucun crédit n’a été débité."), 422

    rows = _pes_market_rows(match, engine_entry)
    modeled = [row for row in rows if row.get("model")]
    if not modeled:
        return jsonify(success=False,
                       error="Le moteur Solana PES ne couvre aucune cote de ce match. Aucun crédit n’a été débité."), 422

    # Marchés groupés par famille puis par nom, dans l'ordre du flux.
    markets = []
    groups = {}
    for row in rows:
        key = (row["family"], row["market"])
        group = groups.get(key)
        if group is None:
            group = {"key": row["family"], "nom": row["market"], "selections": []}
            groups[key] = group
            markets.append(group)
        group["selections"].append({
            "cle": f"{row['market']} · {row['selection']}",
            "choix": row["selection"],
            "ligne": row.get("line_text") or None,
            "cote": row["odds"],
            "probabilite": row.get("probability"),
            "cote_juste": row.get("fair_odds"),
            "value": row.get("value", False),
            "model": row.get("model", False),
        })

    def _best(candidates):
        return (max(candidates,
                    key=lambda row: (row.get("probability") or 0.0,
                                     -(row.get("odds") or 99.0)))
                if candidates else None)

    primary_row = (_best([row for row in modeled if row["family"] == "1x2"])
                   or _best(modeled))
    primary = None
    if primary_row is not None:
        primary = {
            "choix": primary_row["selection"],
            "marche": primary_row["market"],
            "cote": primary_row["odds"],
            "probabilite": primary_row.get("probability"),
            "cote_juste": primary_row.get("fair_odds"),
            "value": primary_row.get("value", False),
        }

    # ---- Rendu identique à la page pronostic FIFA/CALIBRE ----
    # Les sélections Solana PES sont aplaties dans le même contrat que les
    # recommandations CALIBRE : render_match_section produit alors exactement
    # le même HTML, donc le même écran dans l'application, ticket code
    # bookmaker inclus.
    pes_layout_family = {
        "1x2": "1X2",
        "double_chance": "Double chance",
        "total": "Total de buts",
        "team1_total": "Total équipe domicile",
        "team2_total": "Total équipe extérieur",
        "btts": "Les deux équipes marquent",
        "handicap": "Handicap",
        "parity": "Pair / impair",
        "correct_score": "Score exact",
    }

    def _pes_layout_selection(row):
        side = str(row.get("side") or "").strip()
        if row["family"] == "1x2":
            return {"1": "home", "X": "draw", "2": "away"}.get(side, side)
        if row["family"] == "parity":
            return {"pair": "even", "impair": "odd"}.get(side, side)
        return side

    def _pes_pick(row):
        family = pes_layout_family.get(row["family"], row["market"])
        # Le score exact n'a pas de ligne : sa sélection « 3-4 » est encodée
        # en paramètre 3.004 par le endpoint code bookmaker.
        return {
            "family": family, "market": family,
            "selection": _pes_layout_selection(row),
            "raw_selection": _pes_layout_selection(row),
            "line": None if row["family"] == "correct_score" else row.get("line"),
            "probability": row.get("probability"),
            "fair_odds": row.get("fair_odds"),
            "book_odds": row.get("odds"),
            "provider_count": 1, "provider_total": 1,
            "single_source_ok": True,
            "providers": ["Solana PES"],
            "evidence": {"source": "Solana PES",
                         "data_updated_at": engine_live.get("fetched_at")},
        }

    layout_picks = [_pes_pick(row) for row in modeled]
    code_families = set(pes_layout_family.values())
    recommendations = [pick for pick in layout_picks if pick["family"] in code_families]
    # Le score exact est volumineux : seules les issues les plus probables
    # sont montrées, comme le font les fournisseurs FIFA.
    market_probabilities = [
        pick for pick in layout_picks
        if pick["family"] != "Score exact"
    ] + sorted(
        (pick for pick in layout_picks if pick["family"] == "Score exact"),
        key=lambda pick: pick.get("probability") or 0.0, reverse=True,
    )[:12]
    primary_pick = (_pes_pick(primary_row) if primary_row is not None else None)

    home_name = str(match.get("O1") or "Domicile")
    away_name = str(match.get("O2") or "Extérieur")
    feed_odds_1x2 = pes_feed.odds_1x2(match) or {}
    analysis = {
        "single_engine": "Solana PES · football virtuel",
        "providers": [{
            "name": "Solana PES", "ok": True,
            "explanation": "Probabilités du modèle Solana PES pour ce match virtuel.",
            "picks": recommendations[:6],
        }],
        "recommendations": recommendations,
        "market_probabilities": market_probabilities,
        "primary_pick": primary_pick,
        "expected_goals": [],
        "providers_ok": 1, "providers_total": 1, "minimum_odds": 1.0,
        "provenance": {
            "source": "Moteur Solana PES",
            "calculated_at": engine_live.get("fetched_at"),
            "feed": {"source": feed_source or pes_feed.SPORT_NAME,
                     "updated_at": (feed_updated_at.isoformat() if feed_updated_at else None),
                     "stale": bool(is_stale)},
            "input": {
                "league": str(match.get("L") or match.get("LE") or "PES"),
                "home": home_name, "away": away_name,
                "odds_1x2": {
                    "home_1": feed_odds_1x2.get(1),
                    "draw_N": feed_odds_1x2.get(2),
                    "away_2": feed_odds_1x2.get(3),
                },
            },
        },
    }
    prediction_html = ('<div id="prediction-zone">'
                       + render_match_section(analysis, home_name, away_name)
                       + "</div>")

    charged = True
    if access == "trial":
        charged = record_free_prediction(user, access_key)
    elif access == "credit":
        charged = consume_prediction_credit(user, access_key)
    if not charged:
        return jsonify(success=False,
                       error="Le crédit ou l’essai n’a pas pu être confirmé. Aucun crédit n’a été débité."), 409
    record_prediction_consultations(user.id, [access_key])
    response = jsonify(success=True, match=match,
                       prediction_html=prediction_html,
                       prediction={
                           "engine": "Solana PES",
                           "engine_info": engine_live.get("engine") or {},
                           "generated_at": engine_live.get("fetched_at"),
                           "markets": markets,
                           "primary": primary,
                       },
                       credit_charged=access == "credit", trial_prediction=access == "trial",
                       access=access, free_reason=free_reason,
                       credits_remaining=prediction_credit_balance(user.id))
    response.headers["Cache-Control"] = "private, max-age=60"
    return response


@app.route('/api/sega/match/<string:match_id>/access', methods=['GET', 'POST'])
@limiter.limit("20 per minute")
def api_sega_match_access(match_id):
    """Protège l'analyse locale SEGA par les mêmes crédits que FIFA/PES.

    Le modèle SEGA reste exécuté dans l'application, mais l'autorisation et le
    débit sont centralisés ici : un client ne peut donc plus contourner le
    compte, l'essai gratuit ou le solde de crédits.
    """
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False, error="Connectez-vous pour consulter cette prédiction."), 401
    clean_id = str(match_id).strip()
    if not re.fullmatch(r"sega-\d+", clean_id):
        return jsonify(success=False, error="Identifiant de match SEGA invalide."), 400
    access_key = clean_id
    access = prediction_access_for(user, access_key)
    if access == "disabled":
        return jsonify(success=False, error="Ce compte est désactivé. Contactez l’administrateur."), 403
    if access == "no_credits":
        return jsonify(success=False,
                       error="Aucun crédit de prédiction disponible. Contactez l’administrateur pour recharger votre solde.",
                       credits_remaining=prediction_credit_balance(user.id)), 403
    free_reason = {"unlimited": "admin", "same_trial": "trial_used",
                   "same_credit": "already_unlocked"}.get(access)
    confirmation_key = f"sega_prediction_confirmation_{clean_id}"
    if access in ("trial", "credit") and request.method == "GET":
        token = secrets.token_urlsafe(32)
        session[confirmation_key] = {"token": token, "user_id": user.id,
                                     "access": access, "created_at": time.time()}
        message = ("Cette analyse SEGA utilise votre prédiction d’essai gratuite. "
                   "Confirmer pour lancer le modèle SEGA ?" if access == "trial" else
                   "L’analyse SEGA de ce match utilisera 1 crédit de prédiction. "
                   f"Solde actuel : {prediction_credit_balance(user.id)}. Aucun crédit ne sera débité avant confirmation.")
        return jsonify(success=True, confirmation_required=True, confirmation_token=token,
                       trial_prediction=access == "trial", credits_to_use=0 if access == "trial" else 1,
                       credits_remaining=prediction_credit_balance(user.id), message=message)
    if access in ("trial", "credit"):
        body = request.get_json(silent=True) or {}
        pending = session.get(confirmation_key) or {}
        valid = bool(body.get("confirmation_token") and
                     body.get("confirmation_token") == pending.get("token") and
                     str(pending.get("user_id")) == str(user.id) and
                     pending.get("access") == access and
                     time.time() - float(pending.get("created_at") or 0) <= 900)
        session.pop(confirmation_key, None)
        if not valid:
            return jsonify(success=False, error="Cette confirmation a expiré. Relancez l’analyse SEGA."), 409
    charged = True
    if access == "trial":
        charged = record_free_prediction(user, access_key)
    elif access == "credit":
        charged = consume_prediction_credit(user, access_key)
    if not charged:
        return jsonify(success=False, error="Le crédit ou l’essai n’a pas pu être confirmé. Aucun crédit n’a été débité."), 409
    record_prediction_consultations(user.id, [access_key])
    return jsonify(success=True, credit_charged=access == "credit",
                   trial_prediction=access == "trial", access=access,
                   free_reason=free_reason,
                   credits_remaining=prediction_credit_balance(user.id))


@app.route("/api/real/leagues")
def api_real_leagues():
    """Ligues qui ont au moins un match réel dans la fenêtre du coupon.

    Sert au formulaire du coupon : l'utilisateur ne peut cocher qu'une ligue
    qui a réellement une rencontre à venir dans les 24 heures, avec le nombre
    de matchs disponibles. Une ligue absente ici ne peut pas produire de jambe.
    """
    try:
        matches, is_stale, updated_at, source = real_feed_matches()
    except requests.RequestException as feed_error:
        response = jsonify(Success=False, Value=[], error=str(feed_error))
        response.status_code = 503
        response.headers["Cache-Control"] = "no-store"
        response.headers["Retry-After"] = "5"
        return response
    now = datetime.datetime.now(datetime.timezone.utc).timestamp()
    rows = league_match_counts(matches,
                               now + REAL_COUPON_MIN_LEAD_SECONDS,
                               now + REAL_COUPON_HORIZON_SECONDS)
    response = jsonify(
        Success=True,
        Value=rows,
        window_hours=REAL_COUPON_HORIZON_SECONDS // 3600,
        min_lead_minutes=REAL_COUPON_MIN_LEAD_SECONDS // 60,
        stale=is_stale,
        updated_at=updated_at.isoformat() if updated_at else None,
    )
    response.headers["Cache-Control"] = "public, max-age=30"
    return response


@app.route("/healthz", methods=["GET", "HEAD"])
def render_health_check():
    """Render liveness check: keep platform health independent from 888Starz."""
    return jsonify(status="ok"), 200


REAL_MATCH_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/static/assets/favicon-2026.png" type="image/png">
<link rel="preconnect" href="https://logo-shield-buddy.lovable.app">
<title>{{ team1 }} – {{ team2 }} · ORACXPRED</title>
<style>
  body{margin:0;padding:14px 12px 132px;background:#f5f6fa;color:#303954}
  .rm-wrap{max-width:560px;margin:0 auto}
  .rm-back{display:inline-flex;align-items:center;gap:6px;margin:0 0 10px;padding:7px 11px;border-radius:999px;
    border:1px solid #e4e7f0;background:#fff;color:#657086;font-size:13px;font-weight:800;text-decoration:none}
  .rm-panel{background:#fff;border:1px solid #e4e7f0;border-radius:16px;
    box-shadow:0 5px 18px rgba(34,43,75,.065);padding:14px 15px}
  .rm-head{border-left:4px solid #8ee04a;padding-left:15px}
  .rm-league{display:flex;align-items:center;gap:7px;color:#657086;font-size:12px;font-weight:700;min-width:0}
  .rm-league img{width:20px;height:20px;object-fit:contain;flex:none}
  .rm-league-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .rm-pill{flex:none;margin-left:auto;padding:3px 8px;border-radius:999px;background:#eefbe3;color:#3f7d16;
    font-size:10px;font-weight:900;letter-spacing:.06em}
  .rm-kick{margin-top:5px;color:#8992a6;font-size:12px}
  .rm-scoreline{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:10px;margin-top:13px}
  .rm-team{display:flex;flex-direction:column;align-items:center;gap:7px;text-align:center;
    font-size:13px;font-weight:800;line-height:1.25;min-width:0}
  .rm-team span{max-width:100%;overflow-wrap:anywhere}
  .rm-team .team-logo{display:grid;place-items:center;width:54px;height:54px;border-radius:50%;
    background:#f3f5fa;font-size:18px;font-weight:900;color:#8992a6}
  .rm-team .team-logo img{width:46px;height:46px;object-fit:contain}
  .rm-mid{display:flex;flex-direction:column;align-items:center;gap:5px}
  .rm-score{padding:6px 12px;border-radius:12px;background:#f2f4fa;font-size:25px;font-weight:900;letter-spacing:.02em}
  .rm-state{font-size:11px;font-weight:800;color:#657086;text-align:center}
  .rm-state.live{color:#c0392b}
  .rm-halves{display:flex;justify-content:center;flex-wrap:wrap;gap:6px;margin-top:12px}
  .rm-chip{padding:4px 9px;border-radius:999px;background:#f2f4fa;color:#657086;font-size:11px;font-weight:800}
  .rm-title{margin:18px 0 8px;color:#8992a6;font-size:11px;font-weight:900;letter-spacing:.1em;text-transform:uppercase}
  .rm-stat{padding:7px 0;border-bottom:1px solid #f0f2f7}
  .rm-stat:last-child{border-bottom:0;padding-bottom:0}
  .rm-stat-head{display:grid;grid-template-columns:44px 1fr 44px;align-items:center;gap:8px;font-size:12px}
  .rm-stat-head b{font-size:13px;text-align:center;color:#303954}
  .rm-stat-head span{text-align:center;color:#657086;font-weight:700}
  .rm-bar{display:flex;height:5px;margin-top:5px;border-radius:999px;overflow:hidden;background:#eef0f5}
  .rm-bar i{display:block;height:100%}
  .rm-bar .home{background:#8ee04a}
  .rm-bar .away{background:#9aa6bd}
  .rm-info{display:grid;grid-template-columns:1fr 1fr;gap:8px}
  .rm-info div{padding:8px 10px;border-radius:10px;background:#f7f8fc;font-size:12px}
  .rm-info b{display:block;margin-bottom:2px;color:#8992a6;font-size:10px;font-weight:800;
    letter-spacing:.06em;text-transform:uppercase}
  .rm-odds{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;padding:10px}
  .rm-odd{padding:8px;border-radius:10px;background:#f7f8fc;text-align:center}
  .rm-odd span{color:#8992a6;font-size:11px;font-weight:800}
  .rm-odd b{display:block;margin-top:2px;font-size:16px}
  .rm-note{margin:14px 0 0;padding:11px;border-radius:11px;background:#f1f4f9;color:#657086;
    font-size:12px;font-weight:700;text-align:center;line-height:1.45}
  .rm-calibre-summary{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:0 0 10px}
  .rm-calibre-stat{padding:9px 10px;border-radius:10px;background:#f7f8fc;font-size:11px;color:#657086}
  .rm-calibre-stat b{display:block;margin-top:3px;color:#303954;font-size:14px}
  .rm-calibre-auto{border-left:3px solid #8ee04a;margin:10px 0;padding:10px 12px;border-radius:8px;background:#f4faed}
  .rm-calibre-auto b{display:block;margin-top:3px;color:#303954}
  .rm-calibre-market{margin:7px 0;border:1px solid #e4e7f0;border-radius:11px;background:#fff;overflow:hidden}
  .rm-calibre-market summary{padding:10px 12px;cursor:pointer;font-size:12px;font-weight:900}
  .rm-calibre-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:8px;align-items:center;
    padding:8px 12px;border-top:1px solid #f0f2f7;font-size:11px}
  .rm-calibre-row b{font-size:12px}
  .rm-calibre-note{font-size:11px;color:#657086;line-height:1.45;margin:8px 0 0}
  .rm-calibre-error{color:#9d3b45}
  .rm-calibre-confirm{display:block;width:100%;margin:10px 0 0;padding:12px;border:0;border-radius:10px;background:#5968ce;color:#fff;font-size:12px;font-weight:900;cursor:pointer}
  .rm-calibre-confirm:disabled{opacity:.65;cursor:wait}
  .rm-xg{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:10px;text-align:center}
  .rm-xg b{display:block;font-size:23px;line-height:1.2}
  .rm-xg span{color:#657086;font-size:11px;font-weight:800}
  .rm-xg i{font-style:normal;color:#8992a6;font-size:10px;font-weight:900;letter-spacing:.1em;text-transform:uppercase}
  .rm-tl{display:flex;flex-direction:column}
  .rm-tl-row{display:flex;gap:8px;align-items:baseline;padding:6px 0 6px 8px;
    border-bottom:1px solid #f0f2f7;font-size:12px;box-shadow:inset 3px 0 0 #d7dce8}
  .rm-tl-row:last-child{border-bottom:0}
  .rm-tl-row.home{box-shadow:inset 3px 0 0 #8ee04a}
  .rm-tl-row.away{box-shadow:inset 3px 0 0 #7aa0ff}
  .rm-tl-min{flex:none;width:40px;text-align:right;color:#8992a6;font-weight:900;
    font-variant-numeric:tabular-nums}
  .rm-tl-text{flex:1;min-width:0;color:#657086;line-height:1.35}
  .rm-tl-text b{color:#303954}
  .rm-tl-text i{font-style:normal;color:#8992a6}
  .rm-tl-score{flex:none;font-style:normal;font-weight:900;color:#303954;
    font-variant-numeric:tabular-nums}
  .rm-mom-head{display:flex;justify-content:space-between;gap:8px;font-size:11px;font-weight:800;color:#657086}
  .rm-mom-head b{color:#303954}
  .rm-mom-svg{display:block;width:100%;height:64px;margin:8px 0 2px;border-radius:8px;
    background:linear-gradient(180deg,#eef7ea 0 50%,#eef2fb 50% 100%)}
  .rm-mom-zero{stroke:#d7dce8;stroke-width:1}
  .rm-mom-seg{stroke-width:1.3;stroke-linecap:round}
  .rm-mom-seg.up{stroke:#4fa92e}
  .rm-mom-seg.down{stroke:#5a78d6}
  .rm-mom-foot{display:flex;justify-content:space-between;font-size:10px;font-weight:800;color:#8992a6}
  .rm-shots-head{display:flex;justify-content:space-between;gap:8px;font-size:11px;font-weight:800;
    color:#657086;margin-bottom:6px}
  .rm-shots-head b{color:#303954}
  .rm-shot-svg{display:block;width:100%;height:auto;border-radius:12px}
  .rm-shot-pitch{fill:#16703c}
  .rm-shot-box,.rm-shot-six,.rm-shot-spot,.rm-shot-goal{fill:none;
    stroke:rgba(255,255,255,.55);stroke-width:.8}
  .rm-shot-spot{fill:rgba(255,255,255,.7);stroke:none}
  .rm-shot-goal{stroke:#fff;stroke-width:1.6}
  .rm-shot-dot{stroke-width:.9}
  .rm-shot-dot.goal{fill:#c6f56e;stroke:#0f2a12}
  .rm-shot-dot.on{fill:rgba(255,255,255,.18);stroke:#fff}
  .rm-shot-dot.off{fill:rgba(255,255,255,.32);stroke:rgba(255,255,255,.6)}
  .rm-sub{margin:12px 0 6px;color:#657086;font-size:12px;font-weight:900}
  .rm-lineups summary{cursor:pointer;font-weight:900;font-size:13px;color:#303954}
  .rm-lineup-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:10px}
  .rm-lineup{font-size:12px;min-width:0}
  .rm-lineup b{display:block;margin-bottom:4px;font-size:12px}
  .rm-lineup li{list-style:none;padding:2px 0;color:#657086;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .rm-lineup li em{font-style:normal;display:inline-block;min-width:20px;color:#8992a6;font-weight:800}
  .rm-h2h{display:flex;justify-content:space-between;gap:10px;padding:6px 0;
    border-bottom:1px solid #f0f2f7;font-size:12px}
  .rm-h2h:last-child{border-bottom:0;padding-bottom:0}
  .rm-h2h-date{color:#8992a6;font-weight:800;flex:none}
  .rm-h2h span:last-child{text-align:right}
  .rm-legend{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px}
  .rm-legend-item{display:inline-flex;align-items:center;gap:5px;padding:3px 8px;border-radius:999px;
    background:#f2f4fa;color:#4a5568;font-size:10px;font-weight:800}
  .rm-legend-item i{width:8px;height:8px;border-radius:50%;background:#8ee04a}
  .rm-legend-item.away i{background:#7aa0ff}
  .rm-pitch-wrap{perspective:1000px;margin:2px 0 0;padding:0 2px}
  .rm-pitch{position:relative;height:380px;border-radius:16px;
    transform:rotateX(24deg);transform-origin:50% 100%;transform-style:preserve-3d;
    background:repeating-linear-gradient(0deg,rgba(255,255,255,.05) 0 34px,transparent 34px 68px),
      linear-gradient(180deg,#1e8a4c 0%,#15703c 55%,#126234 100%);
    box-shadow:0 22px 34px rgba(15,30,20,.45),inset 0 0 0 1px rgba(255,255,255,.08)}
  .rm-pitch::before{content:"";position:absolute;inset:9px;border:2px solid rgba(255,255,255,.38);
    border-radius:6px}
  .rm-pitch::after{content:"";position:absolute;left:50%;top:50%;width:78px;height:78px;
    margin:-39px 0 0 -39px;border:2px solid rgba(255,255,255,.38);border-radius:50%}
  .rm-pitch-line{position:absolute;left:8px;right:8px;top:50%;height:2px;background:rgba(255,255,255,.38)}
  .rm-player{position:absolute;transform:translate(-50%,-50%) translateZ(16px) rotateX(-24deg);
    display:flex;flex-direction:column;align-items:center;gap:2px;pointer-events:none}
  .rm-player b{display:grid;place-items:center;width:26px;height:26px;border-radius:50%;
    background:#8ee04a;color:#0f2a12;font-size:11px;font-weight:900;box-shadow:0 3px 6px rgba(0,0,0,.4)}
  .rm-player.away b{background:#7aa0ff;color:#101a33}
  .rm-player i{font-style:normal;font-size:9px;font-weight:700;line-height:1.1;color:#fff;
    max-width:66px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
    background:rgba(6,22,14,.62);padding:1px 5px;border-radius:6px}
  html[data-theme="dark"] .rm-legend-item{background:#1b2338;color:#c3c9f8}
  .rm-missing{max-width:480px;margin:40px auto;text-align:center}
  html[data-theme="dark"] body{background:#0b0f1a;color:#e6ebf5}
  html[data-theme="dark"] .rm-back,html[data-theme="dark"] .rm-panel{background:#141a29;border-color:#26304a;color:#e6ebf5}
  html[data-theme="dark"] .rm-league,html[data-theme="dark"] .rm-kick,html[data-theme="dark"] .rm-stat-head span{color:#94a0b6}
  html[data-theme="dark"] .rm-pill{background:#1c2a16;color:#a8e07b}
  html[data-theme="dark"] .rm-team .team-logo{background:#1b2338;color:#94a0b6}
  html[data-theme="dark"] .rm-score,html[data-theme="dark"] .rm-chip{background:#1b2338;color:#c3c9f8}
  html[data-theme="dark"] .rm-state{color:#94a0b6}
  html[data-theme="dark"] .rm-stat{border-color:#202a42}
  html[data-theme="dark"] .rm-stat-head b{color:#eef2fb}
  html[data-theme="dark"] .rm-bar{background:#202a42}
  html[data-theme="dark"] .rm-info div,html[data-theme="dark"] .rm-odd{background:#101625;color:#dbe2f0}
  html[data-theme="dark"] .rm-note{background:#141a29;color:#94a0b6}
  html[data-theme="dark"] .rm-calibre-stat{background:#101625;color:#94a0b6}
  html[data-theme="dark"] .rm-calibre-stat b,html[data-theme="dark"] .rm-calibre-auto b{color:#eef2fb}
  html[data-theme="dark"] .rm-calibre-auto{background:#1c2a16}
  html[data-theme="dark"] .rm-calibre-market{background:#141a29;border-color:#26304a}
  html[data-theme="dark"] .rm-calibre-row{border-color:#202a42}
  html[data-theme="dark"] .rm-calibre-note{color:#94a0b6}
  html[data-theme="dark"] .rm-xg span,html[data-theme="dark"] .rm-sub,
  html[data-theme="dark"] .rm-lineup li{color:#94a0b6}
  html[data-theme="dark"] .rm-lineup li em,html[data-theme="dark"] .rm-h2h-date{color:#7c88a0}
  html[data-theme="dark"] .rm-lineups summary{color:#eef2fb}
  html[data-theme="dark"] .rm-h2h{border-color:#202a42}
  html[data-theme="dark"] .rm-tl-row{border-color:#202a42;box-shadow:inset 3px 0 0 #26304a}
  html[data-theme="dark"] .rm-tl-row.home{box-shadow:inset 3px 0 0 #8ee04a}
  html[data-theme="dark"] .rm-tl-row.away{box-shadow:inset 3px 0 0 #7aa0ff}
  html[data-theme="dark"] .rm-tl-min{color:#7c88a0}
  html[data-theme="dark"] .rm-tl-text{color:#94a0b6}
  html[data-theme="dark"] .rm-tl-text b,html[data-theme="dark"] .rm-tl-score,
  html[data-theme="dark"] .rm-mom-head b,html[data-theme="dark"] .rm-shots-head b{color:#eef2fb}
  html[data-theme="dark"] .rm-mom-svg{background:linear-gradient(180deg,#14251a 0 50%,#131a2d 50% 100%)}
  html[data-theme="dark"] .rm-mom-zero{stroke:#202a42}
</style>
</head>
<body>
<main class="rm-wrap">
  <a class="rm-back" href="{{ url_for('home', world='real') }}">← Matchs réels</a>
  <section class="rm-panel rm-head">
    <div class="rm-league">
      {{ league_logo_html|safe }}
      <span class="rm-league-name">{{ league }}</span>
      <span class="rm-pill">RÉEL</span>
    </div>
    <div class="rm-kick">{{ kickoff_text }}</div>
    <div class="rm-scoreline">
      <div class="rm-team">{{ team1_logo_html|safe }}<span>{{ team1 }}</span></div>
      <div class="rm-mid">
        <span class="rm-score">{{ score_text }}</span>
        <span class="rm-state{% if live %} live{% endif %}">{{ state_text }}</span>
      </div>
      <div class="rm-team">{{ team2_logo_html|safe }}<span>{{ team2 }}</span></div>
    </div>
    {% if halves %}
    <div class="rm-halves">
      {% for half in halves %}<span class="rm-chip">{{ half.name }} · {{ half.s1 }}–{{ half.s2 }}</span>{% endfor %}
    </div>
    {% endif %}
  </section>
  <h2 class="rm-title">Verdict CALIBRE · 9 marchés</h2>
  <section class="rm-panel" id="calibre-prediction" aria-live="polite">
    <p class="rm-note">Vérification des équipes et chargement de l’analyse…</p>
  </section>
  <h2 class="rm-title">Marché 1X2</h2>
  {% if has_odds %}
  <section class="rm-panel rm-odds">
    {% for odd in odds_rows %}
    <div class="rm-odd"><span>{{ odd.label }}</span><b>{{ odd.value if odd.value else '—' }}</b></div>
    {% endfor %}
  </section>
  {% else %}
  <p class="rm-note">Cotes 1X2 indisponibles pour ce match.</p>
  {% endif %}
  {% if stat_rows %}
  <h2 class="rm-title">Statistiques</h2>
  <section class="rm-panel">
    {% for row in stat_rows %}
    <div class="rm-stat">
      <div class="rm-stat-head"><b>{{ row.s1 or '–' }}</b><span>{{ row.name }}</span><b>{{ row.s2 or '–' }}</b></div>
      {% if row.p1 is not none %}<div class="rm-bar"><i class="home" style="width:{{ row.p1 }}%"></i><i class="away" style="width:{{ row.p2 }}%"></i></div>{% endif %}
    </div>
    {% endfor %}
  </section>
  {% endif %}
  {% if fotmob %}
  <h2 class="rm-title">Complément FotMob</h2>
  {% if fotmob.xg %}
  <section class="rm-panel rm-xg">
    <div><span>{{ team1 }}</span><b>{{ '%.2f'|format(fotmob.xg.home) }}</b></div>
    <i>xG</i>
    <div><span>{{ team2 }}</span><b>{{ '%.2f'|format(fotmob.xg.away) }}</b></div>
  </section>
  {% endif %}
  {% if fotmob.timeline %}
  <h3 class="rm-sub">Feuille de match</h3>
  <section class="rm-panel rm-tl">
    {% for item in fotmob.timeline %}
    <div class="rm-tl-row {{ item.side }}">
      <b class="rm-tl-min">{{ item.minute }}'</b>
      <span class="rm-tl-text"><b>{{ item.label }}</b>{% if item.player %} {{ item.player }}{% endif %}{% if item.detail %} · <i>{{ item.detail }}</i>{% endif %}</span>
      {% if item.score %}<em class="rm-tl-score">{{ item.score }}</em>{% endif %}
    </div>
    {% endfor %}
  </section>
  {% endif %}
  {% if fotmob.momentum %}
  <h3 class="rm-sub">Qui pousse</h3>
  <section class="rm-panel rm-mom">
    <div class="rm-mom-head">
      <span>{{ team1 }}</span><b>{{ fotmob.momentum.home_share }} % du temps</b><span>{{ team2 }}</span>
    </div>
    <svg class="rm-mom-svg" viewBox="0 0 100 40" preserveAspectRatio="none" role="img" aria-label="Pression du match, minute par minute">
      <line class="rm-mom-zero" x1="0" y1="20" x2="100" y2="20"></line>
      {% for seg in fotmob.momentum.segments %}<line class="rm-mom-seg {{ seg.cls }}" x1="{{ seg.x1 }}" y1="{{ seg.y1 }}" x2="{{ seg.x2 }}" y2="{{ seg.y2 }}" vector-effect="non-scaling-stroke"></line>{% endfor %}
    </svg>
    <div class="rm-mom-foot"><span>0'</span><span>{{ fotmob.momentum.max_minute }}'</span></div>
  </section>
  {% endif %}
  {% for side in fotmob.shots or [] %}
  <h3 class="rm-sub">Tirs · {{ side.team }}</h3>
  <section class="rm-panel rm-shots">
    <div class="rm-shots-head"><span>{{ side.count }} tirs · {{ side.on_target }} cadrés</span><b>xG {{ '%.2f'|format(side.xg) }}</b></div>
    <svg class="rm-shot-svg" viewBox="0 0 100 68" role="img" aria-label="Carte des tirs de {{ side.team }}">
      <rect class="rm-shot-pitch" x="0" y="0" width="100" height="68" rx="6"></rect>
      <rect class="rm-shot-box" x="68.6" y="13.8" width="31.4" height="40.4"></rect>
      <rect class="rm-shot-six" x="89.5" y="24.8" width="10.5" height="18.4"></rect>
      <circle class="rm-shot-spot" cx="79.05" cy="34" r="0.9"></circle>
      <line class="rm-shot-goal" x1="100" y1="30.3" x2="100" y2="37.7"></line>
      {% for point in side.points %}<circle class="rm-shot-dot {{ point.cls }}" cx="{{ point.x }}" cy="{{ point.y }}" r="{{ point.r }}"><title>{{ point.label }}</title></circle>{% endfor %}
    </svg>
  </section>
  {% endfor %}
  {% for group in fotmob.groups %}
  <h3 class="rm-sub">{{ group.title }}</h3>
  <section class="rm-panel">
    {% for row in group.rows %}
    <div class="rm-stat">
      <div class="rm-stat-head"><b>{{ row.s1 or '–' }}</b><span>{{ row.name }}</span><b>{{ row.s2 or '–' }}</b></div>
      {% if row.p1 is not none %}<div class="rm-bar"><i class="home" style="width:{{ row.p1 }}%"></i><i class="away" style="width:{{ row.p2 }}%"></i></div>{% endif %}
    </div>
    {% endfor %}
  </section>
  {% endfor %}
  {% if fotmob.lineups %}
  <h3 class="rm-sub">Compositions</h3>
  <div class="rm-legend">
    {% for team in fotmob.lineups %}
    <span class="rm-legend-item {{ team.side }}"><i></i>{{ team.team }} · {{ team.formation }}</span>
    {% endfor %}
  </div>
  {% if fotmob.pitch %}
  <section class="rm-pitch-wrap">
    <div class="rm-pitch">
      <span class="rm-pitch-line"></span>
      {% for team in fotmob.lineups %}
        {% for player in team.players %}
        <span class="rm-player {{ team.side }}" style="left:{{ player.px }}%;top:{{ player.py }}%">
          <b>{{ player.number }}</b><i>{{ player.short }}</i>
        </span>
        {% endfor %}
      {% endfor %}
    </div>
  </section>
  {% endif %}
  <details class="rm-panel rm-lineups">
    <summary>Liste des joueurs</summary>
    <div class="rm-lineup-grid">
      {% for team in fotmob.lineups %}
      <div class="rm-lineup">
        <b>{{ team.team }}{% if team.formation %} · {{ team.formation }}{% endif %}</b>
        <ul style="margin:0;padding:0">
          {% for player in team.players %}<li><em>{{ player.number }}</em>{{ player.name }}</li>{% endfor %}
        </ul>
      </div>
      {% endfor %}
    </div>
  </details>
  {% endif %}
  {% if fotmob.h2h %}
  <h3 class="rm-sub">Confrontations</h3>
  <section class="rm-panel">
    {% for game in fotmob.h2h %}
    <div class="rm-h2h"><span class="rm-h2h-date">{{ game.date }}</span><span>{{ game.home }} <b>{{ game.score }}</b> {{ game.away }}</span></div>
    {% endfor %}
  </section>
  {% endif %}
  {% endif %}
  {% if info_rows %}
  <h2 class="rm-title">Autour du terrain</h2>
  <section class="rm-panel rm-info">
    {% for item in info_rows %}<div><b>{{ item.label }}</b>{{ item.value }}</div>{% endfor %}
  </section>
  {% endif %}
</main>
<script>
(function(){
  const matchId={{ match_id|tojson }};
  const root=document.getElementById('calibre-prediction');
  const text=(tag,value,className)=>{const node=document.createElement(tag);if(className)node.className=className;node.textContent=value==null?'—':String(value);return node};
  const mountPrediction=html=>{root.innerHTML=html||'';root.querySelectorAll('script').forEach(old=>{const script=document.createElement('script');script.textContent=old.textContent;old.replaceWith(script)})};
  const fetchPrediction=async(method='GET',body=null)=>{const response=await fetch('/api/real/match/'+encodeURIComponent(matchId)+'/prediction',{method,headers:{Accept:'application/json','Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,cache:'no-store'});return {ok:response.ok,data:await response.json()}};
  fetch('/api/real/match/'+encodeURIComponent(matchId)+'/prediction',{headers:{Accept:'application/json'},cache:'no-store'})
    .then(async response=>({ok:response.ok,data:await response.json()}))
    .then(({ok,data})=>{
      if(ok&&data.confirmation_required){
        root.replaceChildren();root.append(text('p',data.message,'rm-note'));
        const button=text('button',data.trial_prediction?'Confirmer l’essai gratuit':'Confirmer et utiliser 1 crédit','rm-calibre-confirm');button.type='button';
        button.addEventListener('click',async()=>{button.disabled=true;button.textContent='Analyse CALIBRE en cours…';try{const result=await fetchPrediction('POST',{confirmation_token:data.confirmation_token});if(!result.ok||!result.data.success)throw new Error(result.data.error||'Analyse indisponible.');mountPrediction(result.data.prediction_html)}catch(error){root.replaceChildren(text('p',error.message||'Analyse indisponible.','rm-note rm-calibre-error'))}});
        root.append(button);return;
      }
      if(!ok||!data.success){root.append(text('p',data.error||'Prédiction indisponible.', 'rm-note rm-calibre-error'));return;}
      mountPrediction(data.prediction_html);
    }).catch(()=>{root.replaceChildren(text('p','CALIBRE est momentanément indisponible. Réessayez plus tard.','rm-note rm-calibre-error'))});
})();
</script>
</body>
</html>
"""

REAL_MATCH_MISSING_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Match introuvable · ORACXPRED</title>
<style>
  body{margin:0;padding:40px 18px;background:#f5f6fa;color:#303954;font-family:system-ui,sans-serif}
  main{max-width:480px;margin:0 auto;text-align:center}
  h1{margin:0 0 8px;font-size:21px}
  p{margin:0 0 18px;color:#657086;font-size:14px;line-height:1.5}
  a{display:inline-block;padding:11px 16px;border-radius:11px;background:#667eea;color:#fff;
    font-size:13px;font-weight:800;text-decoration:none}
  html[data-theme="dark"] body{background:#0b0f1a;color:#e6ebf5}
  html[data-theme="dark"] p{color:#94a0b6}
</style></head>
<body><main>
  <h1>Ce match n'est plus dans le flux</h1>
  <p>Le direct ne publie que les matchs en cours et à venir. Le match a peut-être pris fin, ou l'identifiant n'existe pas.</p>
  <a href="{{ back }}">Voir les matchs réels</a>
</main></body></html>
"""


def _real_stat_rows(stats):
    """Ajoute la part de chaque camp pour dessiner les barres de statistiques."""
    rows = []
    for item in stats or []:
        try:
            home = float(str(item.get("s1", "")).replace(",", "."))
            away = float(str(item.get("s2", "")).replace(",", "."))
        except (TypeError, ValueError):
            home = away = None
        total = (home or 0) + (away or 0)
        rows.append({
            "name": item.get("name", ""),
            "s1": item.get("s1", ""),
            "s2": item.get("s2", ""),
            "p1": round(home / total * 100, 1) if home is not None and total > 0 else None,
            "p2": round(away / total * 100, 1) if away is not None and total > 0 else None,
        })
    return rows


def _real_context_rows(detail):
    """Contexte du terrain, sans ligne vide."""
    rows = []
    if detail.get("stage"):
        rows.append({"label": "Journée", "value": detail["stage"]})
    venue = " · ".join(part for part in (detail.get("stadium"), detail.get("city"),
                                         detail.get("country")) if part)
    if venue:
        rows.append({"label": "Stade", "value": venue})
    weather = " · ".join(part for part in (detail.get("weather"), detail.get("temperature"))
                         if part)
    if weather:
        rows.append({"label": "Météo", "value": weather})
    if detail.get("wind"):
        rows.append({"label": "Vent", "value": detail["wind"]})
    humid = detail.get("humidity")
    if humid:
        rows.append({"label": "Humidité", "value": f"{humid} %"})
    if detail.get("pressure"):
        rows.append({"label": "Pression", "value": f"{detail['pressure']} mmHg"})
    return rows


def _real_odds_rows(match):
    """1/X/2 du match réel : type 1 domicile, 2 nul, 3 extérieur."""
    odds = {}
    for entry in match.get("E") or []:
        if not isinstance(entry, dict) or entry.get("G") != 1:
            continue
        price = entry.get("C")
        if price is None:
            continue
        odds[str(entry.get("T"))] = str(price)
    return [{"label": "1", "value": odds.get("1")},
            {"label": "X", "value": odds.get("2")},
            {"label": "2", "value": odds.get("3")}]


FOTMOB_LABELS = {
    "goal": "But",
    "own_goal": "But contre son camp",
    "yellow": "Carton jaune",
    "red": "Carton rouge",
    "sub": "Entrée",
    "var": "VAR",
}


def _fotmob_timeline(events):
    """Feuille de match : minute, fait, joueur et score après le but.

    Les scores publiés par FotMob sont ceux d'avant le fait : on les avance
    nous-mêmes sur les buts pour que la ligne raconte le score réel.
    """
    rows = []
    score_home = score_away = None
    for event in events or []:
        home, away = event.get("home_score"), event.get("away_score")
        if isinstance(home, int) and isinstance(away, int):
            score_home, score_away = home, away
        kind = event.get("kind")
        label = FOTMOB_LABELS.get(kind)
        if not label:
            continue
        score = ""
        if kind in ("goal", "own_goal") and score_home is not None:
            scoring = event.get("side")
            if kind == "own_goal":
                scoring = "away" if scoring == "home" else "home"
            if scoring == "home":
                score_home += 1
            elif scoring == "away":
                score_away += 1
            score = f"{score_home}–{score_away}"
        detail = event.get("detail") or ""
        rows.append({
            "minute": event.get("minute") or "",
            "kind": kind,
            "label": label,
            "player": event.get("player") or "",
            "detail": f"sortie de {detail}" if kind == "sub" and detail else "",
            "side": event.get("side") or "",
            "score": score,
        })
    return rows


def _fotmob_momentum(points):
    """Tracé de la pression : un segment par minute, vert au domicile.

    On ne compte comme « dominées » que les minutes franches (±10) pour ne
    pas appeler domination un match où les deux camps se neutralisent.
    """
    if not points:
        return None
    home_minutes = sum(1 for point in points if point["value"] >= 10)
    away_minutes = sum(1 for point in points if point["value"] <= -10)
    decided = home_minutes + away_minutes
    last = max(90.0, max(float(point["minute"]) for point in points))
    segments = []
    for before, after in zip(points, points[1:]):
        value = before["value"] + after["value"]
        segments.append({
            "x1": round(before["minute"] / last * 100, 1),
            "y1": round(20 - before["value"] * 0.2, 1),
            "x2": round(after["minute"] / last * 100, 1),
            "y2": round(20 - after["value"] * 0.2, 1),
            "cls": "up" if value >= 0 else "down",
        })
    return {
        "segments": segments,
        "home_share": round(home_minutes / decided * 100) if decided else 50,
        "max_minute": int(round(last)),
    }


def _fotmob_shots(shots, team1, team2):
    """Tirs convertis pour un demi-terrain : but à droite, xG = taille.

    FotMob donne des mètres : x avance vers le but adverse (105 = ligne de
    but), y traverse le terrain (68 = largeur). On ramène x à 0-100 depuis
    la ligne médiane et on garde y tel quel, dans un cadre 100 × 68.
    """
    if not shots:
        return None
    sides = []
    for side, name in (("home", team1), ("away", team2)):
        items = [shot for shot in shots if shot.get("side") == side]
        if not items:
            continue
        points = []
        total = 0.0
        on_target = 0
        for shot in items:
            try:
                xg = max(0.0, float(shot.get("xg") or 0.0))
                depth = (float(shot.get("x") or 0) - 52.5) / 52.5 * 100
                width = float(shot.get("y") or 0)
            except (TypeError, ValueError):
                continue
            total += xg
            result = shot.get("result")
            reached = bool(shot.get("on_target")) or result in ("Goal", "Post")
            if result == "Goal":
                cls = "goal"
            elif reached:
                cls = "on"
            else:
                cls = "off"
            if reached or result == "Goal":
                on_target += 1
            points.append({
                "x": round(min(100.0, max(0.0, depth)), 1),
                "y": round(min(68.0, max(0.0, width)), 1),
                "r": round(1.3 + min(xg, 1.0) * 4.4, 2),
                "cls": cls,
                "label": f"{shot.get('minute') or ''}' {shot.get('player') or ''} · xG {xg:.2f}",
            })
        sides.append({
            "team": name,
            "count": len(items),
            "on_target": on_target,
            "xg": round(total, 2),
            "points": points,
        })
    return sides or None


def _real_fotmob_context(match, detail):
    """Complément FotMob : xG, statistiques, compositions et confrontations.

    Renvoie None si FotMob ne connaît pas le match ; la fiche garde alors
    exactement son contenu d'avant. Les statistiques ne sont reprises que
    si le flux 1xPlatform n'en fournit pas déjà pour éviter les doublons.
    """
    try:
        block = fotmob.enrich(match.get("O1E") or match.get("O1"),
                              match.get("O2E") or match.get("O2"),
                              match.get("S"))
    except Exception:
        block = None
    if not block:
        return None
    groups = []
    if not detail.get("stats"):
        for group in block.get("stats") or []:
            rows = [{"name": row.get("label", ""),
                     "s1": row.get("home", ""),
                     "s2": row.get("away", "")}
                    for row in group.get("rows") or []]
            groups.append({"title": group.get("title") or "Statistiques",
                           "rows": _real_stat_rows(rows)})
    lineups = []
    pitch_ready = True
    for side in ("home", "away"):
        team = (block.get("lineups") or {}).get(side)
        if not team:
            continue
        players = []
        for player in team.get("starters") or []:
            pos_x, pos_y = player.get("x"), player.get("y")
            try:
                # Marge intérieure : un joueur ne doit jamais toucher le bord.
                pitch_x = round(8 + float(pos_x) * 84, 1)
                pitch_y = (round(8 + float(pos_y) * 38, 1) if side == "away"
                           else round(92 - float(pos_y) * 38, 1))
            except (TypeError, ValueError):
                pitch_x = pitch_y = None
                pitch_ready = False
            full_name = player.get("name") or ""
            players.append({
                "name": full_name,
                "short": full_name.split()[-1] if " " in full_name else full_name,
                "number": player.get("number") or "",
                "rating": player.get("rating"),
                "px": pitch_x,
                "py": pitch_y,
            })
        lineups.append({"side": side,
                        "team": team.get("team") or "",
                        "formation": team.get("formation") or "",
                        "players": players})
    if len(lineups) < 2:
        pitch_ready = False
    feed_names = {str(item.get("name") or "").strip().lower()
                  for item in detail.get("stats") or []}
    return {
        # Le flux publie déjà un xG en direct : on ne l'affiche pas deux fois.
        "xg": None if {"xg", "xgo"} & feed_names else block.get("xg"),
        "groups": groups,
        "lineups": lineups,
        "pitch": bool(pitch_ready),
        "h2h": block.get("h2h") or [],
        "timeline": _fotmob_timeline(block.get("timeline")),
        "momentum": _fotmob_momentum(block.get("momentum")),
        "shots": _fotmob_shots(block.get("shots"),
                               str(match.get("O1") or "Domicile"),
                               str(match.get("O2") or "Extérieur")),
        "confidence": block.get("confidence"),
        "league": block.get("league") or "",
    }


def _real_match_page_context(payload):
    match = payload["match"]
    detail = payload["detail"]
    team1 = str(match.get("O1") or "Domicile")
    team2 = str(match.get("O2") or "Extérieur")
    logo_assets = {key: _same_origin_888starz_logo(value)
                   for key, value in _match_logo_assets(match).items()}
    score1, score2 = _feed_scoreboard(match)
    live = bool(match.get("SC", {}).get("CPS"))
    try:
        kickoff_text = datetime.datetime.fromtimestamp(
            float(match.get("S")), datetime.timezone.utc).strftime("%d/%m/%Y · %H:%M UTC")
    except (TypeError, ValueError, OSError):
        kickoff_text = "Horaire indisponible"
    state_parts = []
    if live and detail.get("phase"):
        state_parts.append(detail["phase"])
    if detail.get("minute") is not None:
        state_parts.append(f"{detail['minute']}'")
    state_text = " · ".join(state_parts) if state_parts else (
        "Coup d'envoi" if not live else "En cours")
    odds_rows = _real_odds_rows(match)
    return {
        "match_id": str(match.get("I") or ""),
        "team1": team1,
        "team2": team2,
        "league": _match_competition(match),
        "league_logo_html": _render_feed_logo(
            logo_assets["league_logo"], _match_competition(match), None, "league-logo"),
        "team1_logo_html": _render_feed_logo(
            logo_assets["team1_logo"], team1, team1.strip()[:1].upper() or "?",
            "team-logo", team1.strip()[:1].upper() or "?"),
        "team2_logo_html": _render_feed_logo(
            logo_assets["team2_logo"], team2, team2.strip()[:1].upper() or "?",
            "team-logo", team2.strip()[:1].upper() or "?"),
        "score_text": "– : –" if score1 is None or score2 is None else f"{score1} : {score2}",
        "state_text": state_text,
        "kickoff_text": kickoff_text,
        "live": live,
        "halves": detail.get("halves") or [],
        "stat_rows": _real_stat_rows(detail.get("stats")),
        "info_rows": _real_context_rows(detail),
        "odds_rows": odds_rows,
        "has_odds": any(row["value"] for row in odds_rows),
        "fotmob": _real_fotmob_context(match, detail),
    }


@app.route('/api/real/match/<int:match_id>')
@limiter.limit("60 per minute")
def api_real_match(match_id):
    """Fiche complète du match réel, dans le même vocabulaire que la carte."""
    try:
        payload = sport_reel.fetch_real_detail(match_id)
    except requests.RequestException as feed_error:
        response = jsonify(Success=False, Value=None, error=str(feed_error))
        response.status_code = 503
        response.headers["Cache-Control"] = "no-store"
        return response
    if not payload:
        # Un match de grande ligue n'existe pas dans le flux général : sa
        # fiche se limite à ce que GetChampZip publie, sans cotes inventées.
        payload = top_leagues.detail(match_id)
    if not payload:
        return jsonify(Success=False, Value=None,
                       error="Ce match n'est plus dans le flux"), 404
    # Le complément FotMob (xG, compositions, confrontations) suit la même
    # règle que la page web : absent si le match n'est pas retrouvé, jamais
    # bloquant pour la fiche elle-même.
    try:
        payload["fotmob"] = _real_fotmob_context(payload.get("match") or {},
                                                 payload.get("detail") or {})
    except Exception:
        payload["fotmob"] = None
    response = jsonify(Success=True, Value=payload)
    response.headers["Cache-Control"] = "public, max-age=5"
    return response


@app.route('/api/real/match/<int:match_id>/prediction', methods=['GET', 'POST'])
@limiter.limit("20 per minute")
def api_real_match_prediction(match_id):
    """Paid single-match CALIBRE analysis, charged only after user confirmation."""
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False, error="Connectez-vous pour consulter cette prédiction."), 401
    access = prediction_access_for(user, str(match_id))
    if access == "disabled":
        return jsonify(success=False, error="Ce compte est désactivé. Contactez l’administrateur."), 403
    if access == "no_credits":
        return jsonify(success=False,
                       error="Aucun crédit de prédiction disponible. Contactez l’administrateur pour recharger votre solde.",
                       credits_remaining=prediction_credit_balance(user.id)), 403
    # Analyse servie sans nouveau débit : le client doit dire pourquoi, au lieu
    # de laisser croire que la prédiction est devenue gratuite.
    free_reason = {"unlimited": "admin",
                   "same_trial": "trial_used",
                   "same_credit": "already_unlocked"}.get(access)

    confirmation_key = f"real_prediction_confirmation_{match_id}"
    if access in ("trial", "credit") and request.method == "GET":
        token = secrets.token_urlsafe(32)
        session[confirmation_key] = {
            "token": token, "user_id": user.id,
            "access": access, "created_at": time.time(),
        }
        if access == "trial":
            message = "Cette première analyse de match réel utilise votre prédiction d’essai gratuite. Confirmer pour lancer CALIBRE ?"
        else:
            message = ("Lancer l’analyse CALIBRE de ce match réel utilisera 1 crédit de prédiction. "
                       f"Solde actuel : {prediction_credit_balance(user.id)}. Aucun crédit ne sera débité avant confirmation.")
        return jsonify(success=True, confirmation_required=True, confirmation_token=token,
                       trial_prediction=access == "trial", credits_to_use=0 if access == "trial" else 1,
                       credits_remaining=prediction_credit_balance(user.id), message=message)

    if access in ("trial", "credit"):
        body = request.get_json(silent=True) or {}
        pending = session.get(confirmation_key) or {}
        token = str(body.get("confirmation_token") or "")
        token_valid = bool(
            token and pending.get("token") == token
            and str(pending.get("user_id")) == str(user.id)
            and pending.get("access") == access
            and time.time() - float(pending.get("created_at") or 0) <= 900
        )
        if not token_valid:
            session.pop(confirmation_key, None)
            return jsonify(success=False,
                           error="Cette confirmation a expiré. Relancez l’analyse du match réel."), 409
        session.pop(confirmation_key, None)

    try:
        payload = sport_reel.fetch_real_detail(match_id)
    except requests.RequestException:
        return jsonify(success=False, error="Le flux du match réel est momentanément indisponible."), 503
    if not payload:
        if top_leagues.detail(match_id):
            return jsonify(success=False,
                           error="Ce match est publié par les grandes ligues sans cotes : "
                                 "l’analyse CALIBRE nécessite des cotes disponibles. "
                                 "Aucun crédit n’a été débité."), 422
        return jsonify(success=False, error="Ce match n'est plus dans le flux réel."), 404
    if payload.get("stale"):
        return jsonify(success=False, error="Le flux du match est ancien ; l’analyse est suspendue."), 503
    try:
        prediction = calibre_api.predict_match(payload.get("match") or {})
    except calibre_api.CalibreError as exc:
        app.logger.info("CALIBRE refuse match réel %s: %s", match_id, exc)
        return jsonify(success=False, error=str(exc)), 422
    recommendations = calibre_api.recommendations(prediction)
    if not recommendations:
        return jsonify(success=False,
                       error="CALIBRE n’a publié aucune sélection exploitable. Aucun crédit n’a été débité."), 503
    match = payload.get("match") or {}
    try:
        expected_goals = [[float((prediction.get("buts_attendus") or {}).get("domicile")),
                           float((prediction.get("buts_attendus") or {}).get("exterieur"))]]
    except (TypeError, ValueError):
        expected_goals = []
    calibre_layout = {
        "single_engine": "CALIBRE · football réel",
        "providers_ok": 1, "providers_total": 1, "minimum_odds": 1.0,
        "providers": [{"name": "CALIBRE", "ok": True,
                       "level": (prediction.get("fiabilite") or {}).get("niveau"),
                       "samples": ((prediction.get("match") or {}).get("ligue") or {}).get("matchs"),
                       "explanation": (prediction.get("fiabilite") or {}).get("explication"),
                       "expected_goals_source": (prediction.get("fiabilite") or {}).get("source_buts_attendus"),
                       "data_updated_at": (prediction.get("model") or {}).get("data_updated_at"),
                       "data_warning": (prediction.get("model") or {}).get("data_warning"),
                       "picks": recommendations}],
        "recommendations": recommendations, "market_probabilities": recommendations,
        "primary_pick": next((row for row in recommendations if row.get("calibre_auto")), None),
        "expected_goals": expected_goals,
        "provenance": {"source": "Flux de matchs réels", "calculated_at": prediction.get("generated_at"),
                       "feed": {"source": "Football réel", "updated_at": prediction.get("generated_at")},
                       "input": {"league": match.get("LE") or match.get("L") or "Compétition",
                                 "home": match.get("O1E") or match.get("O1") or "Domicile",
                                 "away": match.get("O2E") or match.get("O2") or "Extérieur"}},
    }
    prediction_html = render_match_section(
        calibre_layout, match.get("O1E") or match.get("O1") or "Domicile",
        match.get("O2E") or match.get("O2") or "Extérieur")
    charged = True
    if access == "trial":
        charged = record_free_prediction(user, str(match_id))
    elif access == "credit":
        charged = consume_prediction_credit(user, str(match_id))
    if not charged:
        return jsonify(success=False,
                       error="Le crédit ou l’essai n’a pas pu être confirmé. Aucun crédit n’a été débité."), 409
    record_prediction_consultations(user.id, [str(match_id)])
    response = jsonify(success=True, prediction=prediction, recommendations=recommendations,
                       prediction_html=prediction_html,
                       credit_charged=access == "credit", trial_prediction=access == "trial",
                       access=access, free_reason=free_reason,
                       credits_remaining=prediction_credit_balance(user.id))
    response.headers["Cache-Control"] = "private, max-age=60"
    return response


@app.route('/real/<int:match_id>')
@limiter.limit("30 per minute")
def real_match_details(match_id):
    """Fiche du match réel : chronomètre, statistiques, terrain et marché 1X2."""
    try:
        payload = sport_reel.fetch_real_detail(match_id)
    except requests.RequestException:
        payload = None
    if not payload:
        payload = top_leagues.detail(match_id)
    if not payload:
        response = Response(render_template_string(
            REAL_MATCH_MISSING_TEMPLATE, back=url_for('home', world='real')),
            status=404, mimetype="text/html")
        response.headers["Cache-Control"] = "no-store"
        return response
    response = Response(render_template_string(
        REAL_MATCH_TEMPLATE, **_real_match_page_context(payload)), mimetype="text/html")
    response.headers["Cache-Control"] = "no-store"
    return response


def match_feed_unavailable_page(retry_url, page_name):
    """Return a human-readable temporary-unavailability page without leaking traces."""
    return render_template_string("""
    <!doctype html><html lang="fr"><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{{ page_name }} temporairement indisponible</title>
    <style>
      *{box-sizing:border-box} body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;
        font:16px/1.55 system-ui,sans-serif;color:#eaf2fa;background:#101a28}
      main{width:min(560px,100%);padding:32px;border-radius:20px;background:linear-gradient(145deg,#1b2d42,#172335);
        border:1px solid #355069;box-shadow:0 22px 60px #0005}
      .icon{font-size:30px}.tag{margin:12px 0;color:#80e7c2;font-size:11px;font-weight:800;letter-spacing:.14em;text-transform:uppercase}
      h1{margin:0 0 10px;font-size:25px} p{color:#b4c5d6;margin:0 0 22px}
      a{display:inline-block;padding:11px 17px;border-radius:10px;color:#10231f;background:#74e7c3;text-decoration:none;font-weight:800}
      small{display:block;margin-top:18px;color:#8299ad}
    </style></head><body><main><div class="icon">📡</div><div class="tag">Flux bookmaker momentanément indisponible</div>
      <h1>{{ page_name }} non chargé</h1>
      <p>Le flux de matchs 888starz n’a pas répondu à temps. Réessayez dans quelques instants; les détails et les cotes seront rechargés dès que le flux sera disponible.</p>
      <a href="{{ retry_url }}">Réessayer</a>
      <small>Aucun pronostic n’a été calculé sur des données de match manquantes.</small>
    </main></body></html>
    """, retry_url=retry_url, page_name=page_name), 503

# Enregistrer les blueprints avant la creation/migration des tables : tous
# les modeles sont ainsi connus et une seule passe suffit.
try:
    from admin_routes import admin_bp
    from user_routes import user_bp
    from assistant_routes import assistant_bp
    from api_routes import api_bp
    app.register_blueprint(admin_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(assistant_bp)
    app.register_blueprint(api_bp)
    # Limites ciblées : elles protègent l'authentification et les écritures
    # administrateur sans bloquer les pages publiques ni leurs rafraîchissements.
    for endpoint, rate in (("user.user_login", "5 per minute"),
                           ("user.user_register", "5 per hour"),
                           ("user_login", "5 per minute"),
                           ("admin.login", "5 per minute"),
                           ("mobile_api.account_credits_export", "20 per hour")):
        view = app.view_functions.get(endpoint)
        if view:
            app.view_functions[endpoint] = limiter.limit(rate)(view)
    limited_admin_endpoints = set()
    for rule in app.url_map.iter_rules():
        endpoint = rule.endpoint
        if (endpoint.startswith("admin.") and endpoint != "admin.login" and
                "POST" in rule.methods and endpoint not in limited_admin_endpoints):
            view = app.view_functions.get(endpoint)
            if view:
                app.view_functions[endpoint] = limiter.limit("30 per minute")(view)
                limited_admin_endpoints.add(endpoint)
except ImportError as e:
    print(f"⚠️ Impossible de charger les blueprints: {e}")


def _schema_columns():
    """Colonnes presentes par table, en un seul aller-retour si possible."""
    if db.engine.dialect.name == "sqlite":
        from sqlalchemy import inspect
        inspector = inspect(db.engine)
        return {name: {column["name"] for column in inspector.get_columns(name)}
                for name in inspector.get_table_names()}
    from sqlalchemy import bindparam, text
    table_names = [table.name for table in db.metadata.sorted_tables]
    if not table_names:
        return {}
    # pg_catalog direct : information_schema.columns recompose ses vues sur
    # tous les schemas visibles et peut depasser plusieurs secondes au demarrage.
    statement = text(
        "SELECT c.relname, a.attname "
        "FROM pg_catalog.pg_class c "
        "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
        "JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid "
        "WHERE n.nspname = ANY(current_schemas(false)) "
        "AND c.relkind IN ('r', 'p') "
        "AND c.relname IN :table_names "
        "AND a.attnum > 0 AND NOT a.attisdropped"
    ).bindparams(bindparam("table_names", expanding=True))
    with db.engine.connect() as connection:
        rows = connection.execute(statement, {"table_names": table_names}).all()
    columns = defaultdict(set)
    for table_name, column_name in rows:
        columns[table_name].add(column_name)
    return columns


def _migrate_schema():
    """Cree les tables absentes et applique les ALTER en un seul lot."""
    schema = _schema_columns()
    missing_tables = [table for table in db.metadata.sorted_tables
                      if table.name not in schema]
    if missing_tables:
        db.metadata.create_all(bind=db.engine, tables=missing_tables,
                               checkfirst=False)
    present = set(schema) | {table.name for table in missing_tables}
    ddl = []
    if "users" in schema:
        columns = schema["users"]
        binary_type = db.LargeBinary().compile(dialect=db.engine.dialect)
        if "profile_photo_data" not in columns:
            ddl.append(f"ALTER TABLE users ADD COLUMN profile_photo_data {binary_type}")
        if "profile_photo_mimetype" not in columns:
            ddl.append("ALTER TABLE users ADD COLUMN profile_photo_mimetype VARCHAR(80)")
        if "last_seen_at" not in columns:
            ddl.append("ALTER TABLE users ADD COLUMN last_seen_at TIMESTAMP")
        if "device_key" not in columns:
            ddl.append("ALTER TABLE users ADD COLUMN device_key VARCHAR(80)")
    if "users" in present:
        ddl.append("CREATE INDEX IF NOT EXISTS ix_users_device_key ON users (device_key)")
    if "free_prediction_access" in schema:
        columns = schema["free_prediction_access"]
        if "device_key" not in columns:
            ddl.append(
                "ALTER TABLE free_prediction_access ADD COLUMN device_key VARCHAR(80)")
    if "free_prediction_access" in present:
        ddl.append(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_free_prediction_access_device_key "
            "ON free_prediction_access (device_key)")
    if "tracked_predictions" in schema:
        columns = schema["tracked_predictions"]
        for name, ddl_type in (
            ("odds_snapshot", "TEXT"),
            ("market_quote_snapshot", "TEXT"),
            ("provider_count", "INTEGER"),
            ("provider_total", "INTEGER"),
            ("logos_snapshot", "TEXT"),
        ):
            if name not in columns:
                ddl.append(
                    f"ALTER TABLE tracked_predictions ADD COLUMN {name} {ddl_type}")
    if "push_preferences" in schema:
        if "match_results" not in schema["push_preferences"]:
            ddl.append(
                "ALTER TABLE push_preferences ADD COLUMN match_results "
                "BOOLEAN NOT NULL DEFAULT TRUE")
    if "push_devices" in schema:
        columns = schema["push_devices"]
        if "app_version" not in columns:
            ddl.append("ALTER TABLE push_devices ADD COLUMN app_version VARCHAR(40)")
        if "app_version_code" not in columns:
            ddl.append("ALTER TABLE push_devices ADD COLUMN app_version_code INTEGER")
    if ddl:
        with db.engine.begin() as connection:
            for statement in ddl:
                connection.exec_driver_sql(statement)


def _run_startup_backfills():
    """Rattrapage des donnees historiques, hors du chemin de demarrage."""
    try:
        from oracxpred_utils import migrate_profile_photos_to_database
        migrated_photos = migrate_profile_photos_to_database()
        if migrated_photos:
            print(f"✅ {migrated_photos} photo(s) de profil migrée(s) dans la base de données")
    except Exception as e:
        print(f"⚠️ Erreur lors de la migration des photos de profil: {e}")
    try:
        from oracxpred_utils import initialize_user_unique_ids
        initialize_user_unique_ids()
    except Exception as e:
        print(f"⚠️ Erreur lors de l'initialisation des unique_id: {e}")


def _deferred_startup_postgres():
    """Migration de schema et rattrapages hors du chemin d'import."""
    with app.app_context():
        try:
            _migrate_schema()
        except Exception as e:
            print(f"?? Erreur lors de la cr?ation/migration des tables: {e}")
        _run_startup_backfills()


_is_sqlite_database = app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite")

if _is_sqlite_database:
    with app.app_context():
        try:
            from check_and_fix_db import check_and_fix_database
            check_and_fix_database(app)
        except Exception as e:
            print(f"?? Erreur lors de la v?rification: {e}")
        try:
            _migrate_schema()
        except Exception as e:
            print(f"?? Erreur lors de la cr?ation/migration des tables: {e}")
        _run_startup_backfills()
else:
    # La migration et les rattrapages ne doivent pas retarder le premier octet.
    threading.Thread(target=_deferred_startup_postgres,
                     name="startup-db", daemon=True).start()

# ========== FONCTIONS UTILITAIRES ==========

def get_current_user():
    """Récupère l'utilisateur actuellement connecté"""
    if session.get('user_id'):
        return User.query.get(session.get('user_id'))
    return None


@app.before_request
def restore_persistent_login():
    """Restore a valid login cookie on any page after closing/reopening the browser."""
    if session.get('user_id'):
        return None

    token = request.cookies.get('persistent_session_token')
    if not token:
        return None

    user = get_user_from_session_token(token)
    if user and user.is_active:
        session['user_id'] = user.id
        session['username'] = user.username
        session['persistent_token'] = token
        session.permanent = True
    return None


app.before_request(attach_device_identity)
app.after_request(persist_device_cookie)


@app.errorhandler(404)
def api_not_found(error):
    """Les clients mobiles doivent recevoir du JSON, jamais une page HTML."""
    if request.path.startswith('/api/'):
        return jsonify(success=False, error='Ressource introuvable.'), 404
    return error


@app.errorhandler(405)
def api_method_not_allowed(error):
    if request.path.startswith('/api/'):
        return jsonify(success=False, error='Méthode non autorisée.'), 405
    return error

def require_login(f):
    """Décorateur pour exiger une connexion"""
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user or not user.is_active:
            # Les clients Android ne doivent jamais recevoir la page HTML de
            # connexion à la place d'une réponse API exploitable.
            if request.path.startswith('/api/'):
                return jsonify(success=False, error='Authentification requise.'), 401
            return redirect(url_for('user_login'))
        touch_user_activity(user)
        return f(*args, **kwargs)
    return decorated_function

def require_paid_access(f):
    """Décorateur pour exiger un accès payant"""
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user:
            return redirect(url_for('user_login'))
        if not user.can_view_predictions():
            session['error_message'] = "Aucun crédit de prédiction disponible. Contactez l'administrateur pour recharger votre solde."
            return redirect(url_for('subscription_plans'))
        return f(*args, **kwargs)
    return decorated_function


def prediction_credit_balance(user_id):
    balance = PredictionCreditBalance.query.filter_by(user_id=user_id).first()
    return balance.credits if balance else 0


def record_prediction_consultations(user_id, match_ids):
    """Persist unique match predictions displayed to this user on the current UTC day."""
    if not user_id:
        return
    today = datetime.datetime.utcnow().date()
    match_ids = {str(match_id).strip() for match_id in match_ids if match_id is not None and str(match_id).strip()}
    if not match_ids:
        return
    try:
        for match_id in match_ids:
            exists = PredictionConsultation.query.filter_by(
                user_id=user_id, match_id=match_id, consulted_on=today
            ).first()
            if not exists:
                db.session.add(PredictionConsultation(
                    user_id=user_id, match_id=match_id, consulted_on=today,
                    consulted_at=datetime.datetime.utcnow(),
                ))
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Impossible d'enregistrer les consultations de prédictions du jour")


def consume_prediction_credit(user, match_id):
    """Débite atomiquement un crédit pour une nouvelle prédiction de match."""
    match_id = str(match_id)
    if CreditPredictionAccess.query.filter_by(user_id=user.id, match_id=match_id).first():
        return True
    try:
        changed = (PredictionCreditBalance.query.filter_by(user_id=user.id)
                   .filter(PredictionCreditBalance.credits > 0)
                   .update({PredictionCreditBalance.credits: PredictionCreditBalance.credits - 1},
                           synchronize_session=False))
        if changed != 1:
            db.session.rollback()
            return False
        db.session.add(CreditPredictionAccess(user_id=user.id, match_id=match_id))
        db.session.add(PredictionCreditTransaction(
            user_id=user.id, amount=-1, reason="prediction", match_id=match_id))
        db.session.commit()
        return True
    except Exception:
        db.session.rollback()
        return bool(CreditPredictionAccess.query.filter_by(user_id=user.id, match_id=match_id).first())


def prediction_contact_html():
    contact = prediction_contact_details()
    whatsapp = (f'<a href="{contact["url"]}" target="_blank" rel="noopener">Contacter l’administrateur sur WhatsApp</a>'
                if contact["url"] else '<p>Contact WhatsApp de l’administrateur non configuré.</p>')
    return (
        '<section style="margin:20px 0;padding:22px;border-radius:12px;'
        'background:#fff7ed;color:#7c2d12;text-align:center">'
        '<h3>Plus de prédictions disponibles</h3>'
        '<p>Contactez l’administrateur pour créditer votre compte :</p>'
        '<p><strong>10 PREDICTIONS : 750 FCFA</strong><br><strong>20 PREDICTIONS : 1500 FCFA</strong></p>'
        f'{whatsapp}'
        + (f'<p><a href="{contact["custom_url"]}" target="_blank" rel="noopener">Discuter d’une offre personnalisée avec l’administrateur</a></p>' if contact["custom_url"] else '')
        + '</section>'
    )

@app.route('/coupon')
def coupon_generator():
    """Native Flask-rendered Luna coupon generator."""
    return render_template_string(COUPON_TEMPLATE)


@app.route('/suivi')
@require_login
def tracking_page():
    """Responsive player dashboard for automatic and coupon predictions."""
    return render_template_string(TRACKING_TEMPLATE)


ANDROID_APP_UPDATED = '30/10/2026'
ANDROID_APK_DIR = os.path.join(app.static_folder, 'downloads')
ANDROID_APK_FILE = ANDROID_APK_FILENAME


def _android_apk_path():
    return os.path.join(ANDROID_APK_DIR, ANDROID_APK_FILE)


@app.route('/telecharger')
def android_download_page():
    """Public install page for the ORACXPRED Android application."""
    size_mb = None
    app_updated = ANDROID_APP_UPDATED
    try:
        apk_path = _android_apk_path()
        size_mb = f"{os.path.getsize(apk_path) / (1024 * 1024):.1f}".replace('.', ',')
        # La date suit le fichier publié : plus de date oubliée à la main.
        app_updated = datetime.datetime.fromtimestamp(
            os.path.getmtime(apk_path)).strftime('%d/%m/%Y')
    except OSError:
        pass
    return render_template_string(
        DOWNLOAD_TEMPLATE,
        app_version=ANDROID_APP_VERSION,
        app_package=ANDROID_APP_PACKAGE,
        app_updated=app_updated,
        app_size_mb=size_mb,
        app_notes=android_release_notes(),
        apk_available=os.path.isfile(_android_apk_path()),
    )


@app.route('/telecharger/oracxpred.apk')
def android_apk_download():
    if not os.path.isfile(_android_apk_path()):
        return redirect(url_for('android_download_page'))
    return send_from_directory(
        ANDROID_APK_DIR,
        ANDROID_APK_FILE,
        mimetype='application/vnd.android.package-archive',
        as_attachment=True,
        download_name=f'ORACXPRED-{ANDROID_APP_VERSION}.apk',
        max_age=0,
        conditional=True,
    )


@app.route('/contest')
@require_login
def contest_page():
    """AI Engines Contest and Leaderboard page."""
    return render_template_string(CONTEST_TEMPLATE)


@app.route('/api/contest/leaderboard')
def api_contest_leaderboard():
    """API endpoint to get the engine leaderboard."""
    try:
        contest_service = EngineContestService(db)
        leaderboard = contest_service.get_leaderboard(period='all_time')
        return jsonify(success=True, leaderboard=leaderboard)
    except Exception as e:
        app.logger.error(f"Error getting leaderboard: {e}")
        return jsonify(success=False, error=str(e)), 500


@app.route('/api/contest/duels')
def api_contest_duels():
    """API endpoint to get recent engine duels."""
    try:
        contest_service = EngineContestService(db)
        duels = contest_service.get_recent_duels(limit=20)
        return jsonify(success=True, duels=duels)
    except Exception as e:
        app.logger.error(f"Error getting duels: {e}")
        return jsonify(success=False, error=str(e)), 500


@app.route('/api/contest/stats')
def api_contest_stats():
    """API endpoint to get contest statistics."""
    try:
        reconciliation_service = EngineReconciliationService(db)
        stats = reconciliation_service.get_reconciliation_status()
        return jsonify(success=True, stats=stats)
    except Exception as e:
        app.logger.error(f"Error getting contest stats: {e}")
        return jsonify(success=False, error=str(e)), 500


@app.route('/api/contest/reconcile', methods=['POST'])
@limiter.limit("30 per minute")
def api_contest_reconcile():
    """API endpoint to trigger manual reconciliation."""
    try:
        reconciliation_service = EngineReconciliationService(db)
        stats = reconciliation_service.auto_reconcile_finished_matches(hours_back=24)
        return jsonify(success=True, stats=stats)
    except Exception as e:
        app.logger.error(f"Error in manual reconciliation: {e}")
        return jsonify(success=False, error=str(e)), 500


@app.route('/api/tracking/data')
@require_login
def api_tracking_data():
    try:
        user = get_current_user()
        reveal_all = bool(user and user.is_admin)
        revealed = set()
        if user and not reveal_all:
            revealed = {row.match_id for row in
                        CreditPredictionAccess.query.filter_by(user_id=user.id).all()}
            revealed |= {row.match_id for row in
                         FreePredictionAccess.query.filter_by(user_id=user.id).all()}
        data = tracking_data(
            status=request.args.get("status", "all"),
            league=request.args.get("league", "all"),
            limit=request.args.get("limit", 500),
            user_id=session.get("user_id"),
            revealed_match_ids=revealed,
            reveal_all=reveal_all)
        data["followed_matches"] = followed_matches_data(session.get("user_id"))
        return jsonify(success=True, **data)
    except (TypeError, ValueError):
        return jsonify(success=False, error="Filtres de suivi invalides."), 400


@app.route('/api/matches/<int:match_id>/follow', methods=['GET', 'POST', 'DELETE'])
@require_login
@limiter.limit("20 per minute")
def api_follow_match(match_id):
    user_id = session.get("user_id")
    match_key = str(match_id)
    follow = UserMatchFollow.query.filter_by(user_id=user_id, match_id=match_key).first()
    if request.method == 'GET':
        return jsonify(success=True, followed=follow is not None)
    if request.method == 'DELETE':
        if follow:
            db.session.delete(follow)
            db.session.commit()
        return jsonify(success=True, followed=False)
    if follow:
        return jsonify(success=True, followed=True, message="Ce match est déjà dans votre suivi.")

    payload = request.get_json(silent=True) or {}
    home, away = str(payload.get("home") or "").strip(), str(payload.get("away") or "").strip()
    if not home or not away:
        return jsonify(success=False, error="Les informations du match sont incomplètes."), 400
    try:
        odds = payload.get("odds_snapshot") or []
        logos = payload.get("logos_snapshot") or {}
        if not isinstance(odds, list) or not isinstance(logos, dict):
            raise ValueError
        kickoff_ts = float(payload.get("kickoff_ts") or 0)
        kickoff = (datetime.datetime.fromtimestamp(kickoff_ts, datetime.timezone.utc).replace(tzinfo=None)
                   if kickoff_ts > 0 else None)
    except (TypeError, ValueError, OverflowError, OSError):
        return jsonify(success=False, error="Les informations de suivi sont invalides."), 400
    follow = UserMatchFollow(
        user_id=user_id, match_id=match_key, home=home[:200], away=away[:200],
        league=str(payload.get("league") or "Football virtuel")[:200], kickoff=kickoff,
        odds_snapshot=json.dumps(odds, ensure_ascii=False),
        logos_snapshot=json.dumps(logos, ensure_ascii=False),
    )
    db.session.add(follow)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        follow = UserMatchFollow.query.filter_by(user_id=user_id, match_id=match_key).first()
        if not follow:
            app.logger.exception("Impossible d’enregistrer le suivi du match %s", match_key)
            return jsonify(success=False, error="Impossible d’enregistrer ce match pour le moment."), 409
    return jsonify(success=True, followed=True, message="Match ajouté à votre suivi.")


@app.route('/api/public/hooks/sync-tracking', methods=['POST'])
@limiter.limit("30 per minute")
def api_sync_tracking():
    """Sync current 888Starz results; cron callers may authenticate with a secret."""
    user = get_current_user()
    expected_secret = os.getenv("TRACKING_CRON_SECRET", "").strip()
    authorization = request.headers.get("Authorization", "").strip()
    bearer_secret = authorization[7:].strip() if authorization[:7].lower() == "bearer " else ""
    custom_secret = request.headers.get("X-Tracking-Cron-Secret", "").strip()
    cron_ok = any(
        candidate and secrets.compare_digest(candidate, expected_secret)
        for candidate in (bearer_secret, custom_secret)
    ) if expected_secret else False
    if not cron_ok and (not user or not user.is_active):
        if not expected_secret:
            return jsonify(success=False, error="Le secret du cron n'est pas configuré sur le serveur."), 503
        return jsonify(success=False, error="Secret du cron absent ou incorrect."), 401
    if not _TRACKING_SYNC_LOCK.acquire(blocking=False):
        return jsonify(success=True, busy=True, analyzed=0, saved=0, settled=0)
    try:
        matches, feed_is_stale, feed_updated_at, _feed_source = fetch_live_matches(with_metadata=True)
        result = sync_tracking(matches, analyze_match, analyze_limit=3,
                               stale=feed_is_stale, observed_at=feed_updated_at)
        # Les coupons CALIBRE portent des matchs du flux réel. Leur règlement
        # suit le même cycle que l'historique, sans lancer l'analyse virtuelle.
        real_refresh = {}
        try:
            real_matches, real_stale, real_updated_at, _real_source = sport_reel.fetch_real_matches(
                with_metadata=True)
            if not real_stale:
                real_refresh = refresh_saved_results(real_matches, stale=False, observed_at=real_updated_at)
        except requests.RequestException as exc:
            app.logger.info("Flux réel ignoré pendant le suivi: %s", type(exc).__name__)
        # Les coupons SEGA suivent le même cycle : le flux 1xBet n'est lu que
        # lorsqu'une sélection SEGA reste ouverte.
        sega_refresh = {}
        try:
            if sega_tracking.open_sega_picks():
                sega_matches, sega_stale, sega_updated_at, _sega_source = sega_feed.fetch_fresh(
                    with_metadata=True)
                if sega_matches and not sega_stale:
                    sega_refresh = refresh_saved_results(
                        sega_matches, stale=False, observed_at=sega_updated_at,
                        source=sega_feed.SOURCE_NAME)
        except Exception as exc:
            app.logger.info("Flux SEGA ignoré pendant le suivi: %s", type(exc).__name__)
        # La synchronisation manuelle doit solder elle aussi : sans cela, un
        # utilisateur qui actualise verrait les scores sans les statuts réglés
        # jusqu'au prochain passage du cron.
        pending_pushes = []
        match_pushes = []
        result["settled"] = int(result.get("settled") or 0) + int(real_refresh.get("settled") or 0)
        result["settled"] += int(sega_refresh.get("settled") or 0)
        result["settled"] += _settle_saved_rows(pending_pushes, match_pushes)
        db.session.commit()
        notify_settled_coupons(pending_pushes)
        notify_match_results(match_pushes)
        return jsonify(success=True, **result)
    except requests.RequestException as exc:
        app.logger.warning("Échec du flux pendant la synchronisation du suivi: %s", exc)
        return jsonify(success=False, error="Le flux 888Starz est momentanément indisponible."), 503
    except Exception:
        db.session.rollback()
        app.logger.exception("Échec de synchronisation du suivi")
        return jsonify(success=False, error="La synchronisation du suivi a échoué."), 500
    finally:
        _TRACKING_SYNC_LOCK.release()


_COUPON_REFRESH_LOCK = threading.Lock()
_COUPON_REFRESH_LAST_AT = None


def _refresh_coupon_history_async():
    """Actualise les résultats archivés hors de la requête pour un historique rapide."""
    global _COUPON_REFRESH_LAST_AT
    now = datetime.datetime.now(datetime.timezone.utc)
    if _COUPON_REFRESH_LAST_AT and (now - _COUPON_REFRESH_LAST_AT).total_seconds() < 120:
        return
    if not _COUPON_REFRESH_LOCK.acquire(blocking=False):
        return
    _COUPON_REFRESH_LAST_AT = now

    def worker():
        try:
            with app.app_context():
                try:
                    matches, stale, observed_at, _source = fetch_live_matches(with_metadata=True)
                except requests.RequestException:
                    refresh_saved_results([])
                    matches, stale, observed_at = [], True, None
                except Exception:
                    db.session.rollback()
                    app.logger.exception("Échec de l’actualisation du flux virtuel dans l’historique")
                    matches, stale, observed_at = [], True, None
                if matches:
                    refresh_saved_results(matches, stale=stale, observed_at=observed_at)
                try:
                    real_matches, real_stale, real_observed_at, _real_source = sport_reel.fetch_real_matches(
                        with_metadata=True)
                    if real_matches and not real_stale:
                        refresh_saved_results(real_matches, stale=False, observed_at=real_observed_at)
                except requests.RequestException as exc:
                    app.logger.info("Flux réel indisponible pour l’historique: %s", type(exc).__name__)
                except Exception:
                    db.session.rollback()
                    app.logger.exception("Impossible d'actualiser les résultats de l'historique des coupons")
                try:
                    if sega_tracking.open_sega_picks():
                        sega_matches, sega_stale, sega_observed_at, _sega_source = sega_feed.fetch_fresh(
                            with_metadata=True)
                        if sega_matches and not sega_stale:
                            refresh_saved_results(
                                sega_matches, stale=False, observed_at=sega_observed_at,
                                source=sega_feed.SOURCE_NAME)
                except Exception as exc:
                    app.logger.info("Flux SEGA indisponible pour l’historique: %s", type(exc).__name__)
                finally:
                    db.session.remove()
        finally:
            _COUPON_REFRESH_LOCK.release()

    threading.Thread(target=worker, daemon=True, name="coupon-history-refresh").start()


@app.route('/api/coupon/history')
@require_login
def api_coupon_history():
    _refresh_coupon_history_async()
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = max(1, min(20, int(request.args.get("per_page", 10))))
    except (TypeError, ValueError):
        return jsonify(success=False, error="Page d’historique invalide."), 400
    query = TrackingCoupon.query.filter_by(user_id=get_current_user().id)
    total = query.count()
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    coupons = (query.order_by(TrackingCoupon.created_at.desc(), TrackingCoupon.id.desc())
               .offset((page - 1) * per_page).limit(per_page).all())
    result = []
    for coupon in coupons:
        picks = coupon.picks.order_by(TrackedPrediction.id.asc()).all()
        real_pick_odds = [_valid_decimal_odds(pick.book_odds) for pick in picks]
        fair_pick_odds = [_valid_decimal_odds(pick.fair_odds) for pick in picks]
        real_total_odds = (math.prod(real_pick_odds)
                           if real_pick_odds and all(real_pick_odds) else None)
        fair_total_odds = (math.prod(fair_pick_odds)
                           if fair_pick_odds and all(fair_pick_odds) else None)
        statuses = [pick.status for pick in picks]
        summary = {key: statuses.count(key) for key in (
            "won", "lost", "pending", "void", "unknown",
            "half_won", "half_lost", "unverifiable", "review_required")}
        match_ids = {pick.match_id for pick in picks}
        observations_by_match = defaultdict(list)
        if match_ids:
            observations = (TrackingMatchObservation.query
                            .filter(TrackingMatchObservation.match_id.in_(match_ids))
                            .order_by(TrackingMatchObservation.observed_at.asc(),
                                      TrackingMatchObservation.id.asc()).all())
            for observation in observations:
                observations_by_match[observation.match_id].append({
                    "home_score": observation.home_score, "away_score": observation.away_score,
                    "state": observation.state, "observed_at": observation.observed_at.isoformat(),
                    "source": observation.source,
                })
        result.append({
            "id": coupon.id, "code": coupon.code, "market": coupon.market,
            "match_count": coupon.match_count, "total_odds": real_total_odds,
            "fair_total_odds": fair_total_odds,
            "avg_probability": coupon.avg_probability, "status": coupon.status,
            "created_at": coupon.created_at.isoformat(),
            "result_summary": summary,
            "picks": [{"home": pick.home, "away": pick.away, "league": pick.league,
                       "kickoff": pick.kickoff.isoformat() if pick.kickoff else None,
                       "market": pick.market, "selection": pick.selection,
                       "probability": pick.probability, "confidence": pick.confidence,
                       "odds": pick.book_odds or pick.fair_odds,
                       "fair_odds": pick.fair_odds, "book_odds": pick.book_odds,
                       "odds_snapshot": json.loads(pick.odds_snapshot) if pick.odds_snapshot else [],
                       "market_quote_snapshot": (json.loads(pick.market_quote_snapshot)
                                                  if pick.market_quote_snapshot else None),
                       "logos_snapshot": json.loads(pick.logos_snapshot) if pick.logos_snapshot else {},
                       "provider_count": pick.provider_count, "provider_total": pick.provider_total,
                       "agreement": (f"{pick.provider_count}/{pick.provider_total}"
                                     if pick.provider_total else None),
                       "prediction_created_at": pick.created_at.isoformat() if pick.created_at else None,
                       "status": pick.status, "home_score": pick.home_score,
                       "away_score": pick.away_score,
                       "timeline": observations_by_match.get(pick.match_id, []),
                       "settled_at": pick.settled_at.isoformat() if pick.settled_at else None}
                      for pick in picks],
        })
    return jsonify(success=True, coupons=result,
                   pagination={"page": page, "per_page": per_page, "total": total, "pages": pages})


@app.route('/api/coupon/history/export.csv')
@require_login
def api_coupon_history_export():
    """Export this player's coupon performance and pick-level audit rows as CSV."""
    start_text, end_text = request.args.get("from", "").strip(), request.args.get("to", "").strip()
    try:
        start = datetime.datetime.strptime(start_text, "%Y-%m-%d") if start_text else None
        end = datetime.datetime.strptime(end_text, "%Y-%m-%d") + datetime.timedelta(days=1) if end_text else None
    except ValueError:
        return jsonify(success=False, error="Dates invalides. Utilisez le format AAAA-MM-JJ."), 400
    if start and end and start >= end:
        return jsonify(success=False, error="La date de début doit précéder la date de fin."), 400
    query = TrackingCoupon.query.filter_by(user_id=get_current_user().id)
    if start:
        query = query.filter(TrackingCoupon.created_at >= start)
    if end:
        query = query.filter(TrackingCoupon.created_at < end)
    coupons = query.order_by(TrackingCoupon.created_at.desc()).all()
    all_picks = [pick for coupon in coupons for pick in coupon.picks.order_by(TrackedPrediction.id.asc()).all()]
    counts = {key: sum(pick.status == key for pick in all_picks)
              for key in ("won", "lost", "pending", "void", "unknown")}
    decided = counts["won"] + counts["lost"]
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\r\n")
    writer.writerow(["BILAN COUPONS ORACXPRED"])
    writer.writerow(["Période UTC", start_text or "Début", end_text or "Aujourd’hui"])
    writer.writerow(["Coupons", len(coupons)])
    writer.writerow(["Sélections", len(all_picks)])
    writer.writerow(["Gagnées", counts["won"]])
    writer.writerow(["Perdues", counts["lost"]])
    writer.writerow(["En attente", counts["pending"]])
    writer.writerow(["Remboursées / nulles", counts["void"]])
    writer.writerow(["À vérifier", counts["unknown"]])
    writer.writerow(["Taux de réussite des sélections décidées", f"{counts['won'] / decided:.1%}" if decided else "N/A"])
    writer.writerow([])
    writer.writerow(["Code coupon", "Créé le UTC", "Marché coupon", "Équipe domicile", "Équipe extérieure",
                     "Ligue", "Coup d’envoi UTC", "Marché", "Sélection initiale", "Probabilité initiale",
                     "Cote réelle Relay à la création", "Indicateur Relay", "Cote juste initiale",
                     "Cotes 1X2 au coupon", "Score final", "Résultat"])
    def csv_safe(value):
        if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
            return "'" + value
        return value
    for coupon in coupons:
        for pick in coupon.picks.order_by(TrackedPrediction.id.asc()).all():
            odds = json.loads(pick.odds_snapshot) if pick.odds_snapshot else []
            market_quote = json.loads(pick.market_quote_snapshot) if pick.market_quote_snapshot else {}
            odds_text = " | ".join(f"{odd.get('label')} {odd.get('cote')}" for odd in odds if isinstance(odd, dict))
            score = (f"{pick.home_score} : {pick.away_score}"
                     if pick.home_score is not None and pick.away_score is not None else "")
            writer.writerow([csv_safe(coupon.code), coupon.created_at.isoformat(), csv_safe(coupon.market),
                             csv_safe(pick.home), csv_safe(pick.away), csv_safe(pick.league),
                             pick.kickoff.isoformat() if pick.kickoff else "", csv_safe(pick.market),
                             csv_safe(pick.selection), f"{pick.probability * 100:.1f}%",
                             pick.book_odds or "", csv_safe(market_quote.get("indicator") or ""),
                             pick.fair_odds or "", csv_safe(odds_text), score, csv_safe(pick.status)])
    response = Response("\ufeff" + output.getvalue(), mimetype="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=oracxpred-bilan-coupons.csv"
    return response


def coupon_league_matches(matches, family):
    """Filter feed fixtures by the game's league family selected in the coupon UI."""
    family = (family or "Toutes").strip().lower()
    if family in ("", "toutes"):
        return matches
    filtered = []
    for match in matches:
        league = f"{match.get('L') or ''} {match.get('LE') or ''}".lower()
        if family == "rush":
            matches_family = "rush" in league
        elif family == "penalty":
            matches_family = "penalty" in league
        elif family == "highscore":
            matches_family = "highscore" in league or "high score" in league
        elif family == "classic":
            matches_family = not any(token in league for token in ("rush", "penalty", "highscore", "high score"))
        else:
            matches_family = False
        if matches_family:
            filtered.append(match)
    return filtered


def coupon_market_matches(recommendation, market, auto_type):
    """Match a normalized prediction market with the user's coupon market filter."""
    family = str(recommendation.get("family") or "").strip().lower()
    target = str(auto_type if market == "Auto" else market or "").strip().lower()
    
    # Mapping des noms de famille anglais vers français (pour ORACXPRED/MASTER)
    family_mapping = {
        "1x2": "1x2",
        "one_x_two": "1x2",
        "one x two": "1x2",
        "vainqueur 1x2": "1x2",
        "match_result": "1x2",
        "match result": "1x2",
        "winner": "1x2",
        "double_chance": "double chance",
        "double chance": "double chance",
        "total_goals": "total de buts",
        "total goals": "total de buts",
        "total buts": "total de buts",
        "over_under": "total de buts",
        "over/under": "total de buts",
        "over / under": "total de buts",
        "plus / moins": "total de buts",
        "total": "total de buts",
        "btts": "les deux marquent",
        "both_teams_to_score": "les deux marquent",
        "both teams to score": "les deux marquent",
        "exact_score": "score exact",
        "correct_score": "score exact",
        "score": "score exact",
        "handicap": "handicap",
        "team_totals": "total individuel",
        "team_total_home": "total équipe domicile",
        "team_totals_home": "total équipe domicile",
        "total_home": "total équipe domicile",
        "team_total_away": "total équipe extérieur",
        "team_totals_away": "total équipe extérieur",
        "total_away": "total équipe extérieur",
        "parity": "pair / impair",
        "odd_even": "pair / impair"
    }
    
    # Convertir le family en français si nécessaire
    family_normalized = family_mapping.get(family, family)
    family_normalized = " ".join(family_normalized.replace("_", " ").split())
    
    if market == "Auto" and target.startswith("automatique"):
        return True
    if target in ("jouables ≥1.50", "jouables >=1.50", ""):
        return True
    if target in ("1x2", "vainqueur 1x2"):
        return family_normalized == "1x2"
    if target in ("over / under", "total de buts"):
        return family_normalized in ("total", "total de buts")
    if target == "double chance":
        return family_normalized == "double chance"
    if target == "total individuel domicile":
        return family_normalized in ("total équipe domicile", "total individuel domicile", "team total home")
    if target == "total individuel extérieur":
        return family_normalized in ("total équipe extérieur", "total individuel extérieur", "team total away")
    if target == "pair / impair":
        return family_normalized in ("pair / impair", "pair/impair")
    if target == "les deux marquent":
        return family_normalized in ("btts", "les deux équipes marquent", "les deux marquent")
    if target == "handicap":
        return family_normalized == "handicap"
    if target == "score exact":
        return family_normalized == "score exact"
    return False


FAMILY_DISPLAY_LABELS = {
    "1x2": "1X2", "one x two": "1X2", "vainqueur 1x2": "1X2",
    "match result": "1X2", "winner": "1X2",
    "total": "Total de buts", "total de buts": "Total de buts",
    "total goals": "Total de buts", "total buts": "Total de buts",
    "over under": "Total de buts", "over/under": "Total de buts",
    "over / under": "Total de buts", "plus / moins": "Total de buts",
    "btts": "Les deux marquent", "both teams to score": "Les deux marquent",
    "les deux marquent": "Les deux marquent",
    "les deux équipes marquent": "Les deux marquent",
    "double chance": "Double chance",
    "pair / impair": "Pair / impair", "pair/impair": "Pair / impair",
    "parity": "Pair / impair", "odd even": "Pair / impair",
    "score exact": "Score exact", "exact score": "Score exact",
    "correct score": "Score exact", "score": "Score exact",
    "handicap": "Handicap",
    "team totals": "Total équipe", "total individuel": "Total équipe",
    "team total home": "Total équipe domicile",
    "team totals home": "Total équipe domicile",
    "total home": "Total équipe domicile",
    "total équipe domicile": "Total équipe domicile",
    "total individuel domicile": "Total équipe domicile",
    "team total away": "Total équipe extérieur",
    "team totals away": "Total équipe extérieur",
    "total away": "Total équipe extérieur",
    "total équipe extérieur": "Total équipe extérieur",
    "total équipe exterieur": "Total équipe extérieur",
    "total individuel extérieur": "Total équipe extérieur",
}


def canonical_market_label(family):
    """Return the stable French label shown on a coupon leg.

    Providers spell the same market several ways (« total de buts »,
    « Total de buts », « TOTAL_GOALS »); one coupon must not name one market
    differently depending on which engine picked the leg.
    """
    raw = " ".join(str(family or "").strip().split())
    if not raw:
        return "Marché"
    key = " ".join(raw.lower().replace("_", " ").split())
    return FAMILY_DISPLAY_LABELS.get(key, raw)


MODEL_PRICE_EXCEPTION_FAMILIES = {
    "pair / impair", "pair/impair", "parité",
    "score exact", "exact score", "correct score",
}

MODEL_QUOTE_NOTICE = (
    "Exception modèle : Pair/Impair et Score exact ne sont pas publiés par 888starz. "
    "Ces jambes affichent la cote modèle et ne sont pas jouables telles quelles "
    "chez le bookmaker ; les autres marchés gardent une cote réelle.")

# Le coupon réel ne pose plus de question d'heure : il couvre la journée. On
# écarte seulement les coups d'envoi trop proches (le temps de générer le code
# et de le poser chez le bookmaker) et ceux au-delà d'un jour, pour que le
# coupon puisse encore être suivi.
REAL_COUPON_MIN_LEAD_SECONDS = 15 * 60
REAL_COUPON_HORIZON_SECONDS = 24 * 3600

# Délai minimum avant le coup d'envoi, par monde. Le coupon doit laisser le
# temps de confirmer puis de poser le code chez le bookmaker : un match FIFA
# qui commence dans deux minutes serait déjà lancé au moment du débit. Le
# joueur peut demander plus de marge, jamais moins que le plancher du monde.
COUPON_MIN_LEAD_CHOICES = (5, 10, 15, 30)
COUPON_MIN_LEAD_FLOOR_MINUTES = {"real": 15, "fifa": 5, "pes": 5}
COUPON_DEFAULT_MIN_LEAD_MINUTES = {"real": 15, "fifa": 10, "pes": 10}
COUPON_HORIZON_SECONDS = {"real": 24 * 3600, "fifa": 6 * 3600, "pes": 24 * 3600}


def coupon_world_for_engine(engine):
    """Monde du coupon déduit du moteur demandé."""
    if engine == "calibre":
        return "real"
    if engine == "pes":
        return "pes"
    return "fifa"


def coupon_kickoff_rule(engine, requested_minutes=None):
    """Règle de coup d'envoi réellement appliquée au coupon.

    ``requested_minutes`` vient du formulaire. Il ne peut ni descendre sous le
    plancher du monde (le temps de confirmer et de poser le code) ni dépasser
    le dernier choix proposé. La réponse renvoie toujours les deux valeurs pour
    que l'interface n'affiche jamais un délai qui n'a pas filtré le coupon.
    """
    world = coupon_world_for_engine(engine)
    floor = COUPON_MIN_LEAD_FLOOR_MINUTES[world]
    default = COUPON_DEFAULT_MIN_LEAD_MINUTES[world]
    try:
        requested = int(requested_minutes) if requested_minutes not in (None, "") else default
    except (TypeError, ValueError):
        requested = default
    applied = max(floor, min(COUPON_MIN_LEAD_CHOICES[-1], requested))
    return {
        "world": world,
        "requested_min_lead_minutes": requested,
        "applied_min_lead_minutes": applied,
        "floor_minutes": floor,
        "horizon_minutes": COUPON_HORIZON_SECONDS[world] // 60,
        "choices": list(COUPON_MIN_LEAD_CHOICES),
    }


def coupon_kickoff_allowed(kickoff, now, min_lead_seconds, horizon_seconds):
    """Un coup d'envoi est sélectionnable s'il est assez loin et dans l'horizon."""
    if not kickoff or kickoff < now:
        return False
    if kickoff < now + min_lead_seconds:
        return False
    if horizon_seconds and kickoff > now + horizon_seconds:
        return False
    return True


def coupon_picks_too_late(picks, now, min_lead_minutes):
    """Jambes dont le coup d'envoi est devenu trop proche avant confirmation.

    Le jeton de confirmation vit quinze minutes : un match FIFA retenu à onze
    minutes du coup d'envoi peut avoir commencé au moment du débit. Ces jambes
    doivent être refusées sans consommer de crédit.
    """
    try:
        lead = max(0, int(min_lead_minutes))
    except (TypeError, ValueError):
        lead = 0
    limit = now + lead * 60
    late = []
    for pick in picks or ():
        if not isinstance(pick, dict):
            continue
        try:
            kickoff = float(pick.get("kickoff_ts") or 0)
        except (TypeError, ValueError):
            kickoff = 0
        if kickoff and kickoff < limit:
            late.append(pick)
    return late


def spread_over_day(matches, limit):
    """Échantillon réparti sur toute la journée, un match par heure d'abord.

    Les premiers matchs de la liste sont tous ceux de l'après-midi : les
    prendre tels quels revient à ignorer la soirée. On alterne donc les heures
    de coup d'envoi, puis on complète par les seconds matchs de chaque heure,
    et ainsi de suite jusqu'à la limite.
    """
    if limit <= 0 or len(matches) <= limit:
        return list(matches)
    buckets = {}
    for match in matches:
        try:
            hour = int(float(match.get("S") or 0)) // 3600
        except (TypeError, ValueError):
            hour = 0
        buckets.setdefault(hour, []).append(match)
    hours = sorted(buckets)
    if limit < len(hours):
        # Plus d'heures que de places : on choisit des heures réparties sur
        # toute la plage, sans laisser la soirée de côté.
        span = (len(hours) - 1) / (limit - 1)
        chosen = [buckets[hours[int(round(index * span))]][0]
                  for index in range(limit)]
        chosen.sort(key=lambda item: float(item.get("S") or 0))
        return chosen
    chosen = []
    position = 0
    while len(chosen) < limit:
        added = False
        for hour in sorted(buckets):
            bucket = buckets[hour]
            if position < len(bucket) and len(chosen) < limit:
                chosen.append(bucket[position])
                added = True
        if not added:
            break
        position += 1
    chosen.sort(key=lambda item: float(item.get("S") or 0))
    return chosen


def best_spread_selection(candidates, count):
    """Meilleures lectures de la journée, une jambe par heure en priorité.

    Une fois le vivier analysé, l'ordre chronologique ne décide plus : la
    jambe retenue est la plus probable. Pour que le coupon s'étale sur la
    soirée, on prend d'abord une jambe par heure de coup d'envoi, puis on
    complète avec les meilleures restantes quand les heures manquent.
    """
    ranked = sorted(
        candidates,
        key=lambda pick: (
            float(pick.get("probability") or 0),
            float(pick.get("edge") or -1),
        ),
        reverse=True,
    )
    chosen = []
    chosen_ids = set()
    used_hours = set()
    for pick in ranked:
        hour = int(pick.get("kickoff_ts") or 0) // 3600
        if hour in used_hours:
            continue
        chosen.append(pick)
        chosen_ids.add(id(pick))
        used_hours.add(hour)
        if len(chosen) >= count:
            break
    if len(chosen) < count:
        for pick in ranked:
            if id(pick) in chosen_ids:
                continue
            chosen.append(pick)
            chosen_ids.add(id(pick))
            if len(chosen) >= count:
                break
    chosen.sort(key=lambda pick: int(pick.get("kickoff_ts") or 0))
    return chosen


def coupon_league_labels(raw):
    """Ligues choisies dans le formulaire du coupon, sans doublon.

    Une liste vide (ou « Toutes ») signifie : aucune restriction, tout le
    vivier réel est disponible.
    """
    labels = []
    seen = set()
    if not isinstance(raw, (list, tuple)):
        return labels
    for item in raw:
        label = str(item or "").strip()
        if not label:
            continue
        if label.casefold() in ("toutes", "toutes les ligues"):
            continue
        if label not in seen:
            seen.add(label)
            labels.append(label[:120])
    return labels


def coupon_league_board(matches, labels):
    """Ne garde que les matchs des ligues choisies ; liste vide = toutes."""
    if not labels:
        return list(matches)
    wanted = set(labels)
    return [match for match in matches if _match_competition(match) in wanted]


def league_match_counts(matches, floor, ceiling):
    """Nombre de matchs réels à venir par ligue, dans la fenêtre du coupon."""
    counts = {}
    for match in matches:
        if not isinstance(match, dict) or not match.get("REAL"):
            continue
        try:
            kickoff = float(match.get("S") or 0)
        except (TypeError, ValueError):
            continue
        if not kickoff or kickoff < floor or kickoff > ceiling:
            continue
        if feed_rules.finish_evidence(match):
            continue
        label = _match_competition(match)
        counts[label] = counts.get(label, 0) + 1
    rows = [{"league": label, "matches": count}
            for label, count in counts.items()]
    rows.sort(key=lambda row: (-row["matches"], row["league"]))
    return rows


def _coupon_market_key(value):
    """Normalize a market or family name for comparisons."""
    return " ".join(str(value or "").strip().lower().replace("_", " ").split())


def coupon_market_eligible(recommendation, market, auto_type):
    """Apply the selected market family and require a real offered price.

    A model fair price is not a bet: without the bookmaker's quote the leg
    cannot be played, and the combined coupon odds would be fictitious.

    Exception assumée : Pair/Impair et Score exact ne sont jamais publiés par
    888starz (groupes 74/75 et 76/77 absents du flux). Quand l'utilisateur
    choisit explicitement l'un de ces deux marchés, la jambe est acceptée sur
    la cote modèle, et le coupon le dit. Les autres filtres, « Jouables »
    compris, continuent d'exiger une cote bookmaker réelle.
    """
    if not coupon_market_matches(recommendation, market, auto_type):
        return False
    family = _coupon_market_key(recommendation.get("family"))
    target = _coupon_market_key(auto_type if market == "Auto" else market)
    model_exception = (family in MODEL_PRICE_EXCEPTION_FAMILIES
                       and target in MODEL_PRICE_EXCEPTION_FAMILIES)
    book_odds = _valid_decimal_odds(recommendation.get("book_odds"))
    if book_odds is None:
        # Hors exception, aucune cote modèle ne remplace une cote proposée.
        if not model_exception:
            return False
        if _valid_decimal_odds(recommendation.get("fair_odds")) is None:
            return False
    if family == "handicap":
        # A team-only handicap is not an exact bet until its signed Relay line
        # is known; the matching quote is already required above.
        if recommendation.get("line") is None:
            return False
    if target in ("jouables ≥1.50", "jouables >=1.50"):
        return book_odds is not None and book_odds >= 1.50
    return True


def coupon_code_ready(selected, selection, bookmaker_odds, market="Auto"):
    """La jambe retenue peut-elle réellement devenir un code bookmaker ?

    Même porte que la création du code, appliquée au moment du choix pour le
    football réel comme pour le FIFA virtuel : Pair/Impair et Score exact ne
    sont publiés que par le flux PES, donc les retenir ailleurs produisait un
    coupon impossible à convertir. Le PES suit son propre parcours.
    """
    family = selected.get("family") or market
    return can_build_code({
        "market": canonical_market_label(family),
        "market_key": market_key_for(family, selection),
        "side": side_for(selection),
        "line": selected.get("line"),
        "book_odds": bookmaker_odds,
    })


def _optional_epoch(value):
    """Borne epoch optionnelle du coupon : secondes finies, sinon ``None``.

    Le client envoie la fenêtre dans son propre fuseau (« dès 14 h » veut dire
    14 h chez lui) ; le serveur ne compare que des nombres.
    """
    if value in (None, ""):
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if math.isfinite(seconds) else None


def _kickoff_window_payload(kickoff_from, kickoff_to):
    """Fenêtre horaire telle que le client l'a demandée, pour l'afficher."""
    if kickoff_from is None and kickoff_to is None:
        return None
    return {"from": kickoff_from, "to": kickoff_to}


# Marchés PES : le flux publie 17 groupes (jusqu'à 58 sélections par match),
# mais chaque rencontre n'en cote qu'une partie. Ces tables disent quelle
# famille de groupe répond à chaque filtre du formulaire.
PES_MARKET_FAMILIES = {
    "1X2": ("1x2",),
    "Double chance": ("double_chance",),
    "Over / Under": ("total",),
    "Total individuel domicile": ("team1_total",),
    "Total individuel extérieur": ("team2_total",),
    "Les deux marquent": ("btts",),
    "Handicap": ("handicap",),
    "Pair / Impair": ("parity",),
    "Score exact": ("correct_score",),
}
PES_AUTO_FAMILIES = {
    # Sans modèle, « meilleure valeur » ne peut pas exister : on garde le
    # favori 1X2, comme avant l'ouverture des autres marchés.
    "Automatique (meilleure valeur)": ("1x2",),
    "Vainqueur 1X2": ("1x2",),
    "Double chance": ("double_chance",),
    "Total de buts": ("total",),
    "Total individuel domicile": ("team1_total",),
    "Total individuel extérieur": ("team2_total",),
    "Pair / Impair": ("parity",),
    "Les deux marquent": ("btts",),
    "Handicap": ("handicap",),
    "Score exact": ("correct_score",),
}
# « Jouables » balaie tout le catalogue PES, y compris des marchés que le
# bookmaker ne sait pas recevoir dans un code (tirs au but, mi-temps…). On le
# borne aux familles que la page propose et que le convertisseur accepte :
# sinon l'option par défaut produisait des coupons sans code possible.
PES_CODE_FAMILIES = ("1x2", "double_chance", "total", "team1_total",
                     "team2_total", "parity", "btts", "handicap",
                     "correct_score")
PES_VALUE_MIN_ODDS = 1.50


def pes_market_available(market, auto_type=None):
    """Le filtre demandé a-t-il une famille de marchés dans le flux PES ?"""
    if market in {"Jouables ≥1.50", "Auto"}:
        return market == "Jouables ≥1.50" or auto_type in PES_AUTO_FAMILIES
    return market in PES_MARKET_FAMILIES


def _pes_families(market, auto_type=None):
    if market == "Jouables ≥1.50":
        # Toutes les familles cotées, mais seulement celles que la page
        # propose et que le convertisseur en code sait traduire.
        return PES_CODE_FAMILIES
    if market == "Auto":
        return PES_AUTO_FAMILIES.get(auto_type or "", ("1x2",))
    return PES_MARKET_FAMILIES.get(market, ("1x2",))


def _pes_model_selection(match, families, min_odds, engine_index):
    """Meilleure sélection du moteur Solana PES dans la famille demandée.

    À défaut de probabilité publiée pour ce match, rend le favori du bookmaker
    de la famille : aucune probabilité n'est inventée, et la jambe est marquée
    « moteur indisponible, cote seule ».
    """
    entry = engine_index.get(str(match.get("I"))) if engine_index else None
    best_model = None
    best_book = None
    for row in pes_feed.market_selections(match):
        if families is not None and row["family"] not in families:
            continue
        odds = _valid_decimal_odds(row.get("C"))
        if odds is None or odds < min_odds:
            continue
        candidate = dict(row)
        candidate["C"] = odds
        quote = solana_pes_api.lookup(entry, row.get("T"), row.get("line"))
        if quote:
            candidate["probability"] = round(float(quote["probability"]), 4)
            candidate["fair_odds"] = float(
                quote.get("fair_odds") or round(1 / candidate["probability"], 3))
            if best_model is None or candidate["probability"] > best_model["probability"]:
                best_model = candidate
        elif best_book is None or odds < best_book["C"]:
            best_book = candidate
    return best_model or best_book


def pes_coupon_picks(matches, count, market="1X2", auto_type=None, min_probability=None):
    """Jambes PES choisies par le modèle Solana PES.

    Dans la famille de marché demandée, la jambe est la sélection que le modèle
    juge la plus probable, payée à la cote réellement publiée par le flux. Le
    seuil de risque ne garde d'abord que les matchs qui l'atteignent ; s'il n'en
    reste pas assez, les meilleures jambes restantes complètent le coupon et la
    route renvoie le seuil réellement utilisé. Sans moteur, le coupon retombe
    sur le favori du bookmaker, signalé « moteur indisponible, cote seule ».
    Aucun match en cours n'entre dans un coupon : seul le pré-match est coté.
    """
    families = _pes_families(market, auto_type)
    min_odds = (PES_VALUE_MIN_ODDS if market == "Jouables ≥1.50"
                else pes_feed.MIN_PLAYABLE_ODDS)
    try:
        threshold = max(0.0, min(1.0, float(min_probability or 0.0)))
    except (TypeError, ValueError):
        threshold = 0.0
    engine_index = {}
    try:
        engine_index = solana_pes_api.live().get("index") or {}
    except solana_pes_api.SolanaPesError as exc:
        app.logger.warning("Solana PES indisponible: %s", exc)
    now = time.time()
    upcoming = []
    for match in matches:
        try:
            kickoff_ts = int(float(match.get("S") or 0))
        except (TypeError, ValueError):
            continue
        # Un coupon se joue avant le coup d'envoi : les rencontres déjà
        # commencées sont écartées, sans fenêtre horaire imposée.
        if kickoff_ts <= now:
            continue
        upcoming.append((kickoff_ts, match))
    upcoming.sort(key=lambda item: item[0])
    candidates = []
    seen_pairs = set()
    for kickoff_ts, match in upcoming:
        # En mode Penalty la même affiche revient toutes les quelques minutes :
        # un coupon ne répète pas deux fois la même rencontre.
        pair = (str(match.get("O1") or "").casefold(),
                str(match.get("O2") or "").casefold())
        if pair in seen_pairs:
            continue
        selection = _pes_model_selection(match, families, min_odds, engine_index)
        if selection is None:
            continue
        seen_pairs.add(pair)
        candidates.append((kickoff_ts, match, selection))
    strict, loose = [], []
    for item in candidates:
        probability = item[2].get("probability")
        (strict if probability is not None and probability >= threshold else loose).append(item)
    picks = []
    for kickoff_ts, match, quote in (strict + loose)[:max(0, count)]:
        odds = quote["C"]
        probability = quote.get("probability")
        modeled = probability is not None
        kickoff_label = datetime.datetime.fromtimestamp(
            kickoff_ts, datetime.timezone.utc).strftime("%d/%m · %H:%M UTC")
        display_selection = quote["selection"]
        logo_assets = _match_logo_assets(match)
        picks.append({
            "match_id": str(match.get("I")),
            "is_real_match": False,
            "is_pes": True,
            "home": str(match.get("O1") or ""),
            "away": str(match.get("O2") or ""),
            "home_logo": _same_origin_888starz_logo(logo_assets["team1_logo"]),
            "away_logo": _same_origin_888starz_logo(logo_assets["team2_logo"]),
            "home_logo_fallback": _same_origin_888starz_logo(logo_assets["team1_logo_fallback"]),
            "away_logo_fallback": _same_origin_888starz_logo(logo_assets["team2_logo_fallback"]),
            "league_logo": _same_origin_888starz_logo(logo_assets["league_logo"]),
            "logos_snapshot": {
                "home_logo": _same_origin_888starz_logo(logo_assets["team1_logo"]),
                "away_logo": _same_origin_888starz_logo(logo_assets["team2_logo"]),
                "league_logo": _same_origin_888starz_logo(logo_assets["league_logo"]),
            },
            "odds_1x2": _match_1x2_odds(match),
            "league": str(match.get("LE") or match.get("L") or "PES virtuel"),
            "kickoff": kickoff_label,
            "market": quote["market"],
            "market_key": quote["family"],
            "raw_selection": quote["side"],
            "display_selection": display_selection,
            "side": side_for(quote["side"]),
            "line": quote["line"],
            "kickoff_ts": kickoff_ts,
            "selection": display_selection,
            # La probabilité vient du moteur Solana PES ; la cote reste celle
            # du flux. Sans probabilité publiée, la jambe est une cote seuls.
            "probability": (round(float(probability) * 100, 1) if modeled else None),
            "fair_odds": (round(float(quote["fair_odds"]), 2) if modeled else None),
            "book_odds": round(odds, 3),
            "model_odds_only": False,
            "odds_only": not modeled,
            "bookmaker_market_indicator": None,
            "bookmaker_market_status": None,
            "bookmaker_odds_candidates": [],
            "edge": (round(float(probability) - 1 / odds, 4) if modeled else None),
            "value": (round(odds * float(probability) - 1, 4) if modeled else None),
            "evidence": ({"source": "Solana PES"} if modeled else None),
            "confidence": None,
            "provider_count": 1 if modeled else 0,
            "provider_total": 1 if modeled else 0,
            "providers": (["Solana PES"] if modeled else ["PES · cotes bookmaker"]),
            "agreement": ("1/1" if modeled else None),
            "prediction_engine": ("Solana PES" if modeled else "PES · cotes bookmaker"),
            "requested_engine": "pes",
            "actual_engine": "pes",
            "fallback_used": False,
            "used_fallback": False,
        })
    return picks


@app.route('/api/coupon/generate', methods=['POST'])
@limiter.limit("10 per minute")
def api_generate_coupon():
    """Generate one real, API-backed recommendation per requested fixture."""
    user = get_current_user()
    access_state = prediction_access_for(user, "coupon")
    if access_state == "login":
        return jsonify(success=False, error="Connectez-vous pour générer un coupon."), 401
    if access_state == "disabled":
        return jsonify(success=False, error="Ce compte est désactivé. Contactez l'administrateur."), 403
    payload = request.get_json(silent=True) or {}
    try:
        match_count = max(1, min(10, int(payload.get("count", 3))))
        minimum_probability = max(0.0, min(1.0, float(payload.get("risk_threshold", 55)) / 100))
        prediction_engine = str(payload.get("prediction_engine", "old")).strip().lower()
        if prediction_engine not in {"old", "oracxpred", "master", "pitch", "auto", "calibre", "solana", "pes"}:
            raise ValueError("Moteur de prédiction inconnu")
    except (TypeError, ValueError):
        return jsonify(success=False, error="Paramètres de coupon invalides."), 400
    # Plage de coups d'envoi demandée (« dès 14 h » jusqu'à la fin de la
    # journée locale). Absente, le coupon garde son comportement d'avant.
    kickoff_from = _optional_epoch(payload.get("kickoff_from"))
    kickoff_to = _optional_epoch(payload.get("kickoff_to"))
    for raw, parsed in ((payload.get("kickoff_from"), kickoff_from),
                        (payload.get("kickoff_to"), kickoff_to)):
        if raw not in (None, "") and parsed is None:
            return jsonify(success=False, error="Fenêtre horaire invalide."), 400
    if kickoff_from is not None and kickoff_to is not None and kickoff_to <= kickoff_from:
        return jsonify(success=False, error="Fenêtre horaire invalide."), 400
    # Délai minimum avant le coup d'envoi : la valeur du formulaire est bornée
    # par le plancher du monde, et la réponse renvoie toujours la valeur qui a
    # réellement filtré le vivier.
    kickoff_rule = coupon_kickoff_rule(prediction_engine, payload.get("min_lead_minutes"))

    if payload.get("confirm") is True:
        token = str(payload.get("confirmation_token") or "")
        pending_record = PendingCoupon.query.filter_by(token=token, user_id=user.id).first() if token else None
        if not pending_record or (datetime.datetime.utcnow() - pending_record.created_at).total_seconds() > 900:
            if pending_record:
                db.session.delete(pending_record)
                db.session.commit()
            return jsonify(success=False, error="Cette confirmation a expiré. Relancez l’analyse du coupon."), 400
        pending = json.loads(pending_record.payload)
        confirmed_picks = [pick for pick in pending.get("picks", [])
                           if isinstance(pick, dict) and pick.get("match_id")]
        pending_access = pending.get("access_state")
        if not confirmed_picks:
            return jsonify(success=False,
                           error="Aucune prédiction valide dans ce coupon."), 409
        # Un coupon FIFA peut avoir été préparé onze minutes avant le coup
        # d'envoi puis confirmé après le début du match. On revérifie le délai
        # avant tout débit : une jambe devenue injouable ne doit rien coûter.
        pending_rule = pending.get("kickoff_rule") or {}
        applied_lead = pending_rule.get("applied_min_lead_minutes")
        if applied_lead is not None:
            late_picks = coupon_picks_too_late(
                confirmed_picks,
                datetime.datetime.now(datetime.timezone.utc).timestamp(),
                applied_lead)
            if late_picks:
                db.session.delete(pending_record)
                db.session.commit()
                return jsonify(
                    success=False,
                    error=("Ce coupon contient un match dont le coup d’envoi est trop "
                           f"proche (délai de sécurité : {int(applied_lead)} minutes). "
                           "Aucun crédit n’a été débité ; relancez l’analyse."),
                    kickoff_rule=pending_rule), 409
        # Réclamer le jeton dans la même transaction que le débit évite qu'un
        # double clic ou deux requêtes simultanées débitent deux fois ce coupon.
        claimed = (PendingCoupon.query.filter_by(id=pending_record.id, user_id=user.id)
                   .delete(synchronize_session=False))
        if claimed != 1:
            db.session.rollback()
            return jsonify(success=False,
                           error="Cette confirmation a déjà été traitée. Actualisez le coupon."), 409
        if pending_access == "trial":
            # L'essai gratuit reste limité à une prédiction et est marqué seulement
            # après la confirmation explicite de l'utilisateur.
            if len(confirmed_picks) != 1 or not record_free_prediction(
                    user, str(confirmed_picks[0]["match_id"]), commit=False):
                db.session.rollback()
                return jsonify(success=False,
                               error="L’essai gratuit a déjà été utilisé. Contactez l’administrateur pour obtenir des crédits."), 409
        elif pending_access == "credit" and not user.is_admin:
            # Un coupon est une nouvelle consommation : même un match déjà débloqué
            # coûte un crédit à chaque génération confirmée. Le débit groupé et la
            # suppression du jeton sont validés dans la même transaction.
            credits_to_use = len(confirmed_picks)
            try:
                changed = (PredictionCreditBalance.query.filter_by(user_id=user.id)
                           .filter(PredictionCreditBalance.credits >= credits_to_use)
                           .update({PredictionCreditBalance.credits:
                                    PredictionCreditBalance.credits - credits_to_use},
                                   synchronize_session=False))
                if changed != 1:
                    db.session.rollback()
                    return jsonify(success=False,
                                   error="Solde insuffisant. Aucun crédit n’a été débité."), 409
                for pick in confirmed_picks:
                    match_key = str(pick["match_id"])
                    db.session.add(PredictionCreditTransaction(
                        user_id=user.id, amount=-1, reason="coupon", match_id=match_key))
                    if not CreditPredictionAccess.query.filter_by(
                            user_id=user.id, match_id=match_key).first():
                        db.session.add(CreditPredictionAccess(user_id=user.id, match_id=match_key))
            except Exception:
                db.session.rollback()
                app.logger.exception("Échec du débit atomique du coupon")
                return jsonify(success=False,
                               error="Le débit du coupon a échoué. Aucun crédit n’a été consommé."), 409
        elif pending_access != "unlimited" or not user.is_admin:
            db.session.rollback()
            return jsonify(success=False,
                           error="Accès au coupon expiré ou invalide. Relancez la génération."), 403
        saved_coupon = save_tracked_coupon(
            user.id, confirmed_picks, pending.get("market_label") or pending.get("market") or "Automatique")
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Échec de validation de la confirmation du coupon")
            return jsonify(success=False,
                           error="La confirmation n’a pas pu être enregistrée. Réessayez."), 409
        record_prediction_consultations(user.id, [pick.get("match_id") for pick in confirmed_picks])
        try:
            announce_coupon_created(
                user.id, saved_coupon, confirmed_picks,
                pending.get("market_label") or "Automatique",
                pending.get("risk_threshold"))
        except Exception:
            app.logger.exception("Push de confirmation du coupon impossible")
        total_odds = (math.prod(_valid_decimal_odds(pick.get("book_odds")) for pick in confirmed_picks)
                      if all(_valid_decimal_odds(pick.get("book_odds")) for pick in confirmed_picks)
                      else None)
        fair_total_odds = (math.prod(_valid_decimal_odds(pick.get("fair_odds")) for pick in confirmed_picks)
                           if all(_valid_decimal_odds(pick.get("fair_odds")) for pick in confirmed_picks)
                           else None)
        return jsonify(success=True, picks=confirmed_picks, providers=pending.get("providers", []),
                       market_diagnostics=pending.get("market_diagnostics", []),
                       engine=pending.get("engine_trace", {}),
                       feed=pending.get("feed", {}), analyzed=pending.get("analyzed", 0),
                       total_odds=round(total_odds, 2) if total_odds else None,
                       fair_total_odds=round(fair_total_odds, 2) if fair_total_odds else None,
                       total_odds_source=(("Cotes bookmaker PES"
                                           if any(pick.get("odds_only") for pick in confirmed_picks)
                                           else "Starz Relay Dash") if total_odds else None),
                       confirmation_required=False,
                       coupon_code=saved_coupon.code if saved_coupon else None,
                       credits_remaining=prediction_credit_balance(user.id),
                       risk_threshold_requested=pending.get(
                           "risk_threshold_requested", pending.get("risk_threshold")),
                       risk_threshold_applied=pending.get("risk_threshold"),
                       risk_threshold_adapted=(pending.get("risk_threshold_requested")
                                               not in (None, pending.get("risk_threshold"))),
                       kickoff_rule=pending.get("kickoff_rule"),
                       model_odds_only=any(bool(pick.get("model_odds_only"))
                                           for pick in confirmed_picks),
                       quote_notice=(MODEL_QUOTE_NOTICE
                                     if any(bool(pick.get("model_odds_only"))
                                            for pick in confirmed_picks) else None))

    if payload.get("cancel_confirmation") is True:
        token = str(payload.get("confirmation_token") or "")
        pending_record = PendingCoupon.query.filter_by(token=token, user_id=user.id).first() if token else None
        if pending_record:
            db.session.delete(pending_record)
            db.session.commit()
        return jsonify(success=True, cancelled=True)

    if access_state == "trial":
        match_count = 1
    elif access_state == "credit":
        # Ne pas proposer plus de prédictions que le solde disponible.
        match_count = min(match_count, prediction_credit_balance(user.id))

    league_family = str(payload.get("league", "Toutes"))[:40]
    market = str(payload.get("market", "Jouables ≥1.50"))[:60]
    auto_type = str(payload.get("auto_type", "Automatique (meilleure valeur)"))[:60]
    valid_markets = {"Jouables ≥1.50", "Auto", "1X2", "Over / Under", "Pair / Impair", "Score exact",
                     "Double chance", "Total individuel domicile", "Total individuel extérieur",
                     "Les deux marquent", "Handicap"}
    valid_auto_types = {
        "Automatique (meilleure valeur)", "Vainqueur 1X2", "Double chance", "Total de buts",
        "Total individuel domicile", "Total individuel extérieur", "Pair / Impair",
        "Les deux marquent", "Handicap", "Score exact",
    }
    if market not in valid_markets or (market == "Auto" and auto_type not in valid_auto_types):
        return jsonify(success=False, error="Le filtre de marché sélectionné est invalide."), 400
    # Seuil demandé par l'utilisateur, avant toute adaptation par marché : la
    # réponse renvoie les deux valeurs pour que l'interface n'affiche jamais un
    # seuil qui n'a pas réellement filtré le coupon.
    requested_risk_threshold = round(minimum_probability * 100)
    if prediction_engine == "pes":
        # Le flux cyber publie un catalogue de marchés, mais chaque rencontre
        # n'en cote qu'une partie : le coupon n'accepte qu'un filtre adossé à
        # une famille réellement publiée.
        if not pes_market_available(market, auto_type):
            quoted = " · ".join(PES_MARKET_FAMILIES)
            return jsonify(success=False,
                           error=("Le coupon PES ne cote que les marchés publiés "
                                  f"par le flux : {quoted}.")), 400
        # Le seuil est appliqué par le moteur Solana PES dans pes_coupon_picks.
        # S'il ne peut pas l'être (moteur indisponible, ou marché trop serré),
        # la réponse renvoie le seuil réellement utilisé.
    # Un score exact dépasse rarement 15 % : les seuils génériques 40/55/70 %
    # rendraient ce marché structurellement impossible à jouer.
    target_market = auto_type if market == "Auto" else market
    score_exact_market = str(target_market).strip().lower() in {"score exact", "exact score", "correct score"}
    if score_exact_market and prediction_engine != "pes":
        if minimum_probability >= 0.70:
            minimum_probability = 0.15
        elif minimum_probability >= 0.55:
            minimum_probability = 0.10
        else:
            minimum_probability = 0.06
    applied_risk_threshold = round(minimum_probability * 100)
    risk_threshold_fields = {
        "risk_threshold_requested": requested_risk_threshold,
        "risk_threshold_applied": applied_risk_threshold,
        "risk_threshold_adapted": applied_risk_threshold != requested_risk_threshold,
    }
    feed_is_stale = False
    feed_updated_at = None
    feed_source = None
    try:
        if prediction_engine == "calibre":
            matches, feed_is_stale, feed_updated_at, feed_source = sport_reel.fetch_real_matches(
                with_metadata=True)
        elif prediction_engine == "pes":
            matches, feed_is_stale, feed_updated_at, feed_source = pes_feed.fetch_matches(
                with_metadata=True)
        else:
            matches, feed_is_stale, feed_updated_at, feed_source = fetch_live_matches(with_metadata=True)
    except requests.RequestException:
        matches = []
    if prediction_engine == "pes" and not feed_source:
        feed_source = "PES indisponible"
    if prediction_engine == "calibre" and feed_is_stale:
        return jsonify(success=False,
                       error="Le flux de football réel est ancien ; aucun coupon CALIBRE n’est généré."), 503
    feed_metadata = {
        "source": feed_source or "indisponible",
        "stale": bool(feed_is_stale),
        "updated_at": feed_updated_at.isoformat() if feed_updated_at else None,
    }
    now = datetime.datetime.now(datetime.timezone.utc).timestamp()
    # Monde réel : plus de plage horaire choisie par l'utilisateur. Le coupon
    # couvre la journée, en écartant les matchs qui commencent dans moins de
    # quinze minutes et ceux qui sont au-delà de vingt-quatre heures.
    real_day_coupon = prediction_engine == "calibre"
    # Le plancher et le plafond s'appliquent aux trois mondes : le réel garde
    # ses quinze minutes par défaut, le FIFA et le PES suivent la règle renvoyée
    # au client. Un match trop proche serait déjà lancé au moment du débit.
    implicit_floor = now + kickoff_rule["applied_min_lead_minutes"] * 60
    implicit_ceiling = now + kickoff_rule["horizon_minutes"] * 60
    if prediction_engine not in {"calibre", "pes"}:
        # PES a ses propres championnats : les familles de ligues réelles ou
        # FIFA ne s'y appliquent pas.
        matches = coupon_league_matches(matches, league_family)
    # Monde réel : les ligues cochées dans le formulaire restreignent le vivier
    # avant la répartition de la journée. Sans choix, tout le flux reste ouvert.
    real_leagues = (coupon_league_labels(payload.get("leagues"))
                    if real_day_coupon else [])
    if real_leagues:
        matches = coupon_league_board(matches, real_leagues)
    if access_state == "no_credits":
        contact = prediction_contact_details()
        return jsonify(success=False,
                       error="Aucun crédit de prédiction disponible. Contactez l’administrateur pour recharger votre solde.",
                       contact=contact), 403
    upcoming = []
    excluded_too_soon = 0
    excluded_too_far = 0
    for match in matches:
        if not isinstance(match, dict) or not match.get("I") or not match.get("O1") or not match.get("O2"):
            continue
        if prediction_engine == "calibre" and not match.get("REAL"):
            continue
        try:
            kickoff = float(match.get("S") or 0)
        except (TypeError, ValueError):
            kickoff = 0
        if not kickoff or kickoff < now or feed_rules.finish_evidence(match):
            continue
        # Les versions installées qui envoient encore une plage horaire
        # gardent leur choix, sans jamais passer sous le plancher implicite.
        if kickoff_from is not None and kickoff < kickoff_from:
            continue
        if kickoff_to is not None and kickoff > kickoff_to:
            continue
        if kickoff < implicit_floor:
            excluded_too_soon += 1
            continue
        if kickoff > implicit_ceiling:
            excluded_too_far += 1
            continue
        upcoming.append(match)
    upcoming.sort(key=lambda match: float(match.get("S") or 0))
    feed_metadata["kickoff_exclusions"] = {"too_soon": excluded_too_soon,
                                           "too_far": excluded_too_far}
    # Pair/Impair et Score exact ne sont jamais publiés par le flux 888starz
    # (aucun groupe 74/75 ni 76/77 sur les relevés complets). Exception assumée :
    # quand l'un de ces marchés est choisi explicitement, la jambe est acceptée
    # sur la cote modèle et le coupon l'indique, au lieu de bloquer la demande.
    target_key = " ".join(str(target_market).strip().lower().split())
    if not upcoming:
        applied_lead = kickoff_rule["applied_min_lead_minutes"]
        horizon_hours = kickoff_rule["horizon_minutes"] // 60
        if excluded_too_soon and not excluded_too_far:
            message = (f"{excluded_too_soon} match(s) écarté(s) : le coup d’envoi est dans "
                       f"moins de {applied_lead} minutes. Réessayez un peu plus tard.")
        elif excluded_too_far and not excluded_too_soon:
            message = (f"{excluded_too_far} match(s) écarté(s) : le coup d’envoi dépasse "
                       f"l’horizon de {horizon_hours} heures.")
        elif real_day_coupon and real_leagues:
            message = (f"Aucun match à venir dans les ligues choisies sur les prochaines "
                       f"{horizon_hours} heures ; les coups d’envoi à moins de "
                       f"{applied_lead} minutes sont écartés.")
        elif real_day_coupon:
            message = (f"Aucun match ne commence dans les prochaines {horizon_hours} heures ; "
                       f"les coups d’envoi à moins de {applied_lead} minutes sont écartés.")
        elif prediction_engine == "pes":
            message = ("Aucun match PES à venir pour le moment. "
                       "Le flux virtuel republie ses rencontres en continu ; réessayez dans quelques minutes.")
        elif kickoff_from is not None or kickoff_to is not None:
            message = "Aucun match ne commence dans la plage horaire demandée."
        else:
            message = (f"Aucun match FIFA à venir dans l’horizon de {horizon_hours} heures "
                       "pour cette famille de ligue.")
        return jsonify(success=True, picks=[], providers=[], feed=feed_metadata, total_odds=None,
                       requested_engine=prediction_engine,
                       kickoff_window=kickoff_window_payload(kickoff_from, kickoff_to),
                       kickoff_rule=kickoff_rule,
                       message=message)

    picks = []
    provider_summary = {}
    analyzed_count = 0
    market_diagnostics = []
    model_quote_exception = False
    calibre_analyses = {}
    solana_analyses = {}
    # Un modèle de ligue publie la même table de total pour tous ses matchs : la
    # répéter sur trois rencontres du même championnat ne donne pas trois
    # informations, mais une seule habillée trois fois. Une ligne de total est
    # donc retenue une fois par coupon et par ligue.
    taken_totals = set()
    def pitch_plan_for(match):
        from league_model_map import league_plan
        return league_plan(match.get("L") or match.get("LE") or "")

    pitch_reliability_cache = {}

    def pitch_reliability_of(label):
        """Fiabilité déclarée par le service pour un libellé de ligue."""
        if label not in pitch_reliability_cache:
            import pitch_oracle
            pitch_reliability_cache[label] = pitch_oracle.reliability(label)
        return pitch_reliability_cache[label]

    def pitch_label(match):
        """Libellé Pitch Oracle le mieux prouvé pour le marché demandé.

        Le service publie parfois le même championnat sous deux noms, avec deux
        modèles. On garde celui qui prouve le marché du filtre ; sinon le plus
        gros entraînement. Aucun marché absent de l'API n'est sollicité : la
        table des filtres a déjà écarté les autres.
        """
        plan = pitch_plan_for(match)
        labels = plan.get("pitch_labels") or []
        if not labels:
            return (plan.get("providers") or {}).get("Pitch Oracle") or None
        wanted = pitch_market_for_filter(market, auto_type) or "*"
        return prefer_pitch_label(labels, wanted, pitch_reliability_of)

    def pitch_reliability(match):
        """Fiabilité déclarée pour le modèle Pitch Oracle retenu sur ce match."""
        label = pitch_label(match)
        return pitch_reliability_of(label) if label else None

    def pitch_predictor(match):
        """Interroge Pitch Oracle seul, avec les cotes réelles du flux Relay."""
        import pitch_oracle
        label = pitch_label(match)
        if not label:
            plan = pitch_plan_for(match)
            raise PredictionEngineError(
                (plan.get("skipped") or {}).get("Pitch Oracle")
                or "Ligue non reconnue par Pitch Oracle")
        try:
            raw = pitch_oracle.predict_or_raise(label, match.get("O1"), match.get("O2"),
                                                pitch_oracle.odds_payload(match))
        except Exception as exc:
            # La raison technique du service reste dans le journal ; l'utilisateur
            # reçoit le motif en français, sans détail interne du fournisseur.
            app.logger.warning("Pitch Oracle indisponible (match=%s, ligue=%s, type=%s)",
                               match.get("I"), label, type(exc).__name__)
            raise PredictionEngineError(
                "Pitch Oracle n'a pas répondu pour cette rencontre") from exc
        # Le détail complet (toutes les lignes de total publiées, fiabilité
        # déclarée, preuve du backtest) voyage avec l'analyse : il ne sert pas
        # seulement à choisir une jambe.
        raw = dict(raw)
        raw["_detail"] = pitch_oracle.describe(raw, match)
        raw["_detail"]["reliability"] = pitch_reliability_of(label)
        raw["_detail"]["odds_used"] = pitch_oracle.odds_payload(match)
        return raw

    def analyze_for_coupon(match, engine):
        if engine == "calibre":
            analysis = calibre_analyses.get(str(match.get("I")))
            if analysis is not None:
                return analysis
            return {
                "providers": [{"name": "CALIBRE", "ok": False}],
                "recommendations": [], "engine": "CALIBRE",
                "requested_engine": "calibre", "actual_engine": "calibre",
                "fallback_used": False, "status": "error",
                "error": "CALIBRE n’a pas fourni de résultat validé pour ce match.",
            }
        if engine == "solana":
            analysis = solana_analyses.get(str(match.get("I")))
            if analysis is not None:
                return analysis
            return {
                "providers": [{"name": "Solana 1X", "ok": False}],
                "recommendations": [], "engine": "Solana 1X",
                "requested_engine": "solana", "actual_engine": "solana",
                "fallback_used": False, "status": "error",
                "error": "Solana 1X ne suit pas ce match pour le moment.",
            }
        enriched_match = dict(match)
        enriched_match["_odds_1x2"] = _match_1x2_odds_map(match)
        try:
            from oracxpred_engine import analyze_match_oracxpred
            from hybrid_prediction_engine import OracxpredMasterClient
            return route_coupon_engine(
                enriched_match, engine,
                old_analyzer=analyze_match,
                oracxpred_analyzer=analyze_match_oracxpred,
                master_predictor=OracxpredMasterClient.predict,
                pitch_predictor=pitch_predictor,
            )
        except Exception as exc:
            app.logger.warning("Analyse coupon indisponible (moteur=%s, match=%s, type=%s)",
                               engine, match.get("I"), type(exc).__name__)
            # Un PredictionEngineError est déjà un motif français, borné et sans
            # détail interne : c'est la vraie cause, elle doit rester visible.
            reason = (str(exc).strip() if isinstance(exc, PredictionEngineError)
                      and str(exc).strip() else
                      "Le moteur demandé n’a pas fourni d’analyse exploitable.")
            return {
                "providers": [], "recommendations": [], "engine": engine,
                "requested_engine": engine, "actual_engine": None,
                "fallback_used": False, "status": "error",
                "error": reason,
            }

    def price_candidates(match, analysis):
        """Attache la cote Relay réelle à chaque sélection avant tout filtrage."""
        rows = analysis.get("recommendations", [])
        for item in rows:
            item["book_odds"] = (item.get("book_odds") if prediction_engine in {"calibre", "solana"} else None) or _match_bookmaker_odds(
                match, item.get("family"), item.get("selection"), item.get("line"))
        return rows

    def admissible_rows(rows, league_label):
        """Sélections qui passent le quorum, le seuil, le marché et le doublon."""
        eligible = [item for item in rows
                    if quorum_ok(item)
                    and float(item.get("probability") or 0) >= minimum_probability
                    and coupon_market_eligible(item, market, auto_type)]
        usable = [item for item in eligible
                  if not is_redundant_total(item, league_label, taken_totals)]
        return eligible, usable

    def record_providers(analysis):
        for provider in analysis.get("providers", []):
            if not isinstance(provider, dict):
                continue
            name = str(provider.get("name") or "Source")
            summary = provider_summary.setdefault(name, {"ok": 0, "failed": 0})
            summary["ok" if provider.get("ok") else "failed"] += 1

    # Libérer la connexion SQL avant les appels CALIBRE externes.
    db.session.remove()
    real_walk_pool = None
    if prediction_engine == "calibre":
        pool_limit = max(12, min(50, match_count * 10))
        # Couvrir toute la journée, pas seulement les premiers coups d'envoi :
        # à 8 h du matin, la liste commence par les matchs de l'après-midi.
        calibre_batch = (spread_over_day(upcoming, pool_limit)
                         if real_day_coupon else upcoming[:pool_limit])
        real_walk_pool = calibre_batch if real_day_coupon else None
        try:
            batch_predictions = calibre_api.predict_batch(
                calibre_batch,
                common={"cote_min": 1.5, "auto": "auto"},
            )
            for match, prediction in zip(calibre_batch, batch_predictions):
                match_id = str(match.get("I"))
                if not prediction.get("ok"):
                    calibre_analyses[match_id] = {
                        "providers": [{"name": "CALIBRE", "ok": False}],
                        "recommendations": [], "engine": "CALIBRE",
                        "requested_engine": "calibre", "actual_engine": "calibre",
                        "fallback_used": False, "status": "error",
                        "error": str(prediction.get("error") or "Match refusé par CALIBRE."),
                    }
                    continue
                calibre_analyses[match_id] = {
                    "providers": [{"name": "CALIBRE", "ok": True}],
                    "recommendations": calibre_api.recommendations(prediction),
                    "calibre_prediction": prediction,
                    "engine": "CALIBRE " + str((prediction.get("model") or {}).get("model_version") or ""),
                    "requested_engine": "calibre", "actual_engine": "calibre",
                    "fallback_used": False, "status": "success",
                    "generated_at": prediction.get("generated_at"),
                    "data_timestamp": (prediction.get("model") or {}).get("data_updated_at"),
                }
        except calibre_api.CalibreError as exc:
            app.logger.warning("CALIBRE lot indisponible: %s", exc)
            for match in calibre_batch:
                calibre_analyses[str(match.get("I"))] = {
                    "providers": [{"name": "CALIBRE", "ok": False}],
                    "recommendations": [], "engine": "CALIBRE",
                    "requested_engine": "calibre", "actual_engine": "calibre",
                    "fallback_used": False, "status": "error", "error": str(exc),
                }

    # Solana 1X publie ses probabilités par le même identifiant de match que le
    # flux : un seul appel couvre tout le lot, et l'analyse de chaque affiche
    # reste un simple appariement, sans requête supplémentaire.
    if prediction_engine == "solana":
        try:
            solana_feed = solana_api.predictions("prematch")
        except solana_api.SolanaError as exc:
            app.logger.warning("Solana 1X lot indisponible: %s", exc)
            solana_feed = None
            solana_failure = str(exc)
        else:
            solana_failure = None
        solana_model = (solana_feed or {}).get("model") or {}
        solana_meta = {
            "version": solana_model.get("version"),
            "generated_at": (solana_feed or {}).get("generated_at"),
            "model": solana_model,
        }
        for match in upcoming:
            if solana_failure:
                solana_analyses[str(match.get("I"))] = {
                    "providers": [{"name": "Solana 1X", "ok": False}],
                    "recommendations": [], "engine": "Solana 1X",
                    "requested_engine": "solana", "actual_engine": "solana",
                    "fallback_used": False, "status": "error",
                    "error": solana_failure,
                }
            else:
                solana_analyses[str(match.get("I"))] = solana_api.analysis_for(
                    match, solana_feed.get("index") or {}, solana_meta)

    # La session SQL tient une connexion Supabase pendant toute la requête.
    # On la rend avant les appels externes, sinon le pool (2+3) sature
    # et la génération répond 500. Les matchs sont analysés un par un :
    # le pool de threads se fermait au milieu et refusait la suite.
    # PES : la probabilité vient du moteur Solana PES, apparié par identifiant
    # de match ; la cote reste celle du flux. Sans moteur joignable, la jambe
    # retombe sur le favori du bookmaker et le coupon le signale.
    if prediction_engine == "pes":
        picks = pes_coupon_picks(upcoming, match_count, market=market,
                                 auto_type=auto_type,
                                 min_probability=minimum_probability)
        analyzed_count = len(upcoming)
        model_probabilities = [float(pick["probability"]) for pick in picks
                               if pick.get("probability") is not None]
        if not model_probabilities:
            applied_risk_threshold = 0
        elif all(p >= requested_risk_threshold for p in model_probabilities):
            applied_risk_threshold = requested_risk_threshold
        else:
            # Le seuil demandé n'a pas pu être tenu : la réponse annonce le
            # minimum réellement présent dans le coupon, jamais un seuil fictif.
            applied_risk_threshold = int(math.floor(min(model_probabilities)))
        risk_threshold_fields = {
            "risk_threshold_requested": requested_risk_threshold,
            "risk_threshold_applied": applied_risk_threshold,
            "risk_threshold_adapted": applied_risk_threshold != requested_risk_threshold,
        }
        if not picks:
            feed_metadata["pes_note"] = ("aucune sélection exploitable pour ce marché "
                                         "sur les matchs à venir")
    offset = 0
    # Chaque jambe exige désormais une cote réelle : le générateur peut devoir
    # examiner plus d'affiches avant d'en trouver assez. Borner ce parcours
    # évite de dépasser le délai d'attente du client quand le marché n'est pas
    # coté par le relais.
    max_analyzed_matches = max(12, min(50, match_count * 10))
    # Le monde réel examine tout le vivier réparti sur la journée, puis garde
    # les meilleures lectures : s'arrêter aux premiers matchs voudrait dire
    # ignorer la soirée. Les autres moteurs conservent leur parcours borné.
    collect_full_board = real_walk_pool is not None
    walk_pool = real_walk_pool if collect_full_board else upcoming
    analyzed_limit = len(walk_pool) if collect_full_board else max_analyzed_matches
    while (prediction_engine != "pes"
           and offset < len(walk_pool)
           and (collect_full_board or len(picks) < match_count)
           and analyzed_count < analyzed_limit):
        batch_size = 3 if collect_full_board else min(3, match_count - len(picks))
        batch = walk_pool[offset:offset + batch_size]
        offset += len(batch)
        # Auto choisit son moteur match par match : aucune analyse n'est lancée
        # ici pour lui, sinon « auto » serait passé au routeur comme un moteur.
        results = ([None] * len(batch) if prediction_engine == "auto"
                   else [analyze_for_coupon(match, prediction_engine) for match in batch])
        for match, initial_analysis in zip(batch, results):
            analyzed_count += 1
            analysis = initial_analysis
            league_label = str(match.get("L") or match.get("LE") or "")
            used_fallback = False
            if prediction_engine == "auto":
                # Un seul moteur par jambe : le premier qui fournit une sélection
                # admissible gagne, et c'est son nom qui est affiché.
                analysis = route_auto_engine(
                    match, market=market, auto_type=auto_type,
                    reliability=pitch_reliability(match),
                    analyze=lambda engine: analyze_for_coupon(match, engine),
                    is_usable=lambda candidate: bool(admissible_rows(
                        price_candidates(match, candidate), league_label)[1]),
                )
                recommendations = price_candidates(match, analysis)
                record_providers(analysis)
            else:
                recommendations = price_candidates(match, analysis)
                market_candidates = [item for item in recommendations
                                     if coupon_market_matches(item, market, auto_type)]
                # Deux sources concordantes, ou une seule qui apporte la preuve
                # chiffrée de sa valeur sur cette ligue : les deux admettent une jambe.
                market_candidates_with_quorum = [item for item in market_candidates
                                                  if quorum_ok(item)
                                                  and (item.get("probability") or 0) >= minimum_probability
                                                  and coupon_market_eligible(item, market, auto_type)]
                # Les moteurs avancés ne couvrent pas tous les marchés. Pour les filtres
                # absents ou sans sélection admissible, compléter par le moteur partagé.
                # Le quorum, le seuil de risque et le marché restent vérifiés ensuite.
                if prediction_engine not in {"old", "calibre", "solana"} and not market_candidates_with_quorum:
                    requested_status = analysis.get("status", "unavailable")
                    fallback_analysis = analyze_for_coupon(match, "old")
                    fallback_candidates = [item for item in fallback_analysis.get("recommendations", [])
                                           if coupon_market_matches(item, market, auto_type)]
                    if fallback_candidates:
                        analysis = fallback_analysis
                        analysis["fallback_used"] = True
                        analysis["engine"] = "Rapide · APIs (secours explicite)"
                        analysis["requested_engine"] = prediction_engine
                        analysis["actual_engine"] = analysis.get("actual_engine") or "old"
                        analysis["primary_engine_status"] = requested_status
                        analysis["fallback_reason"] = "aucune sélection admissible du moteur demandé"
                        recommendations = price_candidates(match, analysis)
                        used_fallback = True
                record_providers(analysis)
            # Une jambe est admissible quand deux sources concordent, ou quand
            # la source unique apporte une preuve statistique mesurée.
            eligible, usable = admissible_rows(recommendations, league_label)
            diagnostic_candidates = [item for item in recommendations
                                     if coupon_market_matches(item, market, auto_type)]
            max_provider_count = max((int(item.get("provider_count", 0) or 0)
                                      for item in diagnostic_candidates), default=0)
            if not diagnostic_candidates:
                diagnostic_reason = "marché absent des réponses des modules"
            elif not any(quorum_ok(item) for item in diagnostic_candidates):
                diagnostic_reason = ("consensus insuffisant : deux sources concordantes requises, "
                                     "ou une source unique apportant la preuve de sa fiabilité")
            elif not eligible:
                unresolved_handicap = [item for item in diagnostic_candidates
                                       if "handicap" in str(item.get("family") or "").lower()]
                if unresolved_handicap and any(item.get("line") is None for item in unresolved_handicap):
                    diagnostic_reason = "ligne handicap absente : préciser P avec G=2 et T=7 (domicile) ou T=8 (extérieur)"
                elif unresolved_handicap and any(not item.get("book_odds") for item in unresolved_handicap):
                    diagnostic_reason = "cote Relay introuvable pour l’indicateur handicap G=2/T=7 ou T=8 et la ligne P demandée"
                elif not any(_valid_decimal_odds(item.get("book_odds"))
                             for item in diagnostic_candidates):
                    if target_key in {"pair / impair", "pair/impair", "parité",
                                      "score exact", "exact score", "correct score"}:
                        diagnostic_reason = ("marché non coté par 888starz : exception modèle "
                                             "active, mais aucune sélection au-dessus du seuil")
                    else:
                        diagnostic_reason = ("aucune cote réelle Starz Relay pour ce marché : "
                                             "la jambe n’est pas jouable")
                else:
                    diagnostic_reason = "sélections sous le seuil de risque ou sans cote réelle admissible"
            elif not usable:
                diagnostic_reason = ("cette ligne de total est déjà retenue pour un autre match "
                                     "de la même ligue")
            else:
                diagnostic_reason = "marché disponible et consensus admissible"
            reason = (analysis.get("error") or analysis.get("unavailable_reason")
                      or diagnostic_reason)
            if (analysis.get("auto_reason") and not usable
                    and analysis.get("auto_engine") is None):
                # Pour Auto, la cause utile est le parcours des moteurs, pas le
                # dernier constat du moteur large.
                reason = f"{analysis['auto_reason']} · {reason}"
            market_diagnostics.append({
                "match_id": str(match.get("I")),
                "home": str(match.get("O1") or ""),
                "away": str(match.get("O2") or ""),
                "market": auto_type if market == "Auto" else market,
                "provider_count": max_provider_count,
                "provider_total": max((int(item.get("provider_total", 0) or 0)
                                        for item in diagnostic_candidates), default=0),
                "status": "available" if usable else "unavailable",
                "reason": reason,
                "requested_engine": prediction_engine,
                "actual_engine": analysis.get("actual_engine"),
                "fallback_used": bool(analysis.get("fallback_used")),
                "analysis_status": analysis.get("status", "unavailable"),
                "primary_engine_status": analysis.get("primary_engine_status"),
                "fallback_reason": analysis.get("fallback_reason"),
                "auto_engine": analysis.get("auto_engine"),
                "auto_reason": analysis.get("auto_reason"),
                "auto_attempts": analysis.get("auto_attempts"),
            })
            if not usable:
                continue
            # CALIBRE et Solana classent leurs sélections par valeur
            # (cote x probabilité - 1), ce qui pousse au coupon vers les grosses
            # cotes. Au coupon, la jambe retenue est la plus probable du vivier
            # déjà filtré ; la valeur ne départage plus que les égalités.
            if prediction_engine in {"calibre", "solana"}:
                selected = max(usable, key=lambda item: (
                    float(item.get("probability") or 0),
                    1 if (item.get("calibre_value") or 0) > 0 else 0,
                    float(item.get("calibre_value") or -1),
                ), default=None)
            else:
                selected = rank_for_coupon(
                    usable, prefer_edge=any(item.get("evidence") for item in usable),
                    score_exact_market=bool(score_exact_market))
            if selected is None:
                continue
            try:
                kickoff_label = datetime.datetime.fromtimestamp(
                    float(match.get("S")), datetime.timezone.utc).strftime("%d/%m · %H:%M UTC")
            except (TypeError, ValueError, OSError):
                kickoff_label = "Hora indisponible"
            selection = str(selected.get("selection") or "")
            selection_labels = {
                "home": str(match.get("O1")), "away": str(match.get("O2")), "draw": "Match nul",
                "1": str(match.get("O1")), "2": str(match.get("O2")),
                "x": "Match nul", "n": "Match nul",
                "over": "Plus", "under": "Moins", "yes": "Oui", "no": "Non",
                "even": "Pair", "odd": "Impair", "pair": "Pair", "impair": "Impair",
            }
            display_selection = selection_labels.get(selection.lower(), selection)
            line = selected.get("line")
            if line is not None and selection.lower() in ("over", "under"):
                display_selection = f"{display_selection} de {line} buts"
            market_quote = resolve_market_quote(
                match, selected.get("family"), selection, line)
            is_handicap = "handicap" in str(selected.get("family") or "").lower()
            if is_handicap and line is not None:
                try:
                    numeric_line = float(line)
                    display_selection = (f"{display_selection} (0)"
                                         if abs(numeric_line) < 1e-9
                                         else f"{display_selection} ({numeric_line:+g})")
                except (TypeError, ValueError):
                    display_selection = f"{display_selection} ({line})"
            fair_odds = selected.get("fair_odds")
            # CALIBRE et Solana renvoient la cote réelle qu'on leur a transmise
            # (flux du bookmaker) ; le Relay ne connaît pas toutes les lignes
            # (handicap quart, total quart) et laisserait alors la jambe sans
            # prix.
            bookmaker_odds = (
                selected.get("book_odds") if prediction_engine in {"calibre", "solana"} else None
            ) or _match_bookmaker_odds(
                match, selected.get("family"), selection, selected.get("line"))
            if market_quote.get("status") == "matched":
                bookmaker_odds = market_quote.get("odds")
            # Un coupon doit toujours pouvoir devenir un code : une jambe dont
            # le marché n'est pas convertible ou dont le prix manque est
            # écartée maintenant, pas au moment où l'utilisateur demande le
            # code. Vrai pour le football réel comme pour le FIFA virtuel.
            if not coupon_code_ready(selected, selection, bookmaker_odds, market):
                if market_diagnostics:
                    market_diagnostics[-1]["status"] = "unavailable"
                    market_diagnostics[-1]["reason"] = (
                        "marché non convertible en code bookmaker : "
                        "la jambe ne pourrait pas être posée chez le bookmaker")
                continue
            # Le rendement espéré ne dépend que du prix réellement proposé :
            #   edge  = probabilité du modèle − probabilité implicite de la cote
            #   value = cote × probabilité du modèle − 1
            # Il est recalculé ici, à la seconde où la jambe est choisie, et
            # n'est jamais hérité d'une réponse mise en cache.
            try:
                offered_price = float(bookmaker_odds) if bookmaker_odds else None
                model_probability = float(selected.get("probability") or 0)
            except (TypeError, ValueError):
                offered_price = None
                model_probability = 0.0
            if offered_price and offered_price > 1 and model_probability > 0:
                pick_edge = round(model_probability - 1 / offered_price, 4)
                pick_value = round(offered_price * model_probability - 1, 4)
            else:
                pick_edge = None
                pick_value = None
            logo_assets = _match_logo_assets(match)
            picks.append({
                "match_id": str(match.get("I")),
                "is_real_match": bool(match.get("REAL")),
                "home": str(match.get("O1")), "away": str(match.get("O2")),
                "home_logo": _same_origin_888starz_logo(logo_assets["team1_logo"]),
                "away_logo": _same_origin_888starz_logo(logo_assets["team2_logo"]),
                "home_logo_fallback": _same_origin_888starz_logo(logo_assets["team1_logo_fallback"]),
                "away_logo_fallback": _same_origin_888starz_logo(logo_assets["team2_logo_fallback"]),
                "league_logo": _same_origin_888starz_logo(logo_assets["league_logo"]),
                "logos_snapshot": {
                    "home_logo": _same_origin_888starz_logo(logo_assets["team1_logo"]),
                    "away_logo": _same_origin_888starz_logo(logo_assets["team2_logo"]),
                    "league_logo": _same_origin_888starz_logo(logo_assets["league_logo"]),
                },
                "odds_1x2": _match_1x2_odds(match),
                "league": str(match.get("LE") or match.get("L") or "Football réel"),
                "kickoff": kickoff_label,
                "market": canonical_market_label(selected.get("family") or market),
                "market_key": market_key_for(selected.get("family"), selection),
                "raw_selection": selection,
                "display_selection": display_selection,
                "side": side_for(selection),
                "line": selected.get("line"),
                "kickoff_ts": int(float(match.get("S") or 0)),
                "selection": display_selection,
                "probability": round(float(selected.get("probability", 0)) * 100, 1),
                "fair_odds": round(float(fair_odds), 2) if fair_odds else None,
                "book_odds": round(float(bookmaker_odds), 3) if bookmaker_odds else None,
                # Pair/Impair et Score exact ne sont pas cotés par 888starz :
                # la jambe porte alors la seule cote modèle, et le coupon le dit.
                "model_odds_only": bool(
                    not bookmaker_odds
                    and _coupon_market_key(selected.get("family"))
                    in MODEL_PRICE_EXCEPTION_FAMILIES),
                "bookmaker_market_indicator": (
                    market_quote.get("indicator") if market_quote.get("status") == "matched" else None),
                "bookmaker_market_status": market_quote.get("status"),
                "bookmaker_odds_candidates": ([
                    {"source": item.get("source"), "indicator": item.get("indicator"),
                     "side": item.get("side"), "line": item.get("line"), "odds": item.get("odds")}
                    for item in market_quote.get("candidates", [])
                ]),
                "edge": pick_edge,
                "value": pick_value,
                "evidence": selected.get("evidence"),
                "confidence": selected.get("confidence"),
                "provider_count": int(selected.get("provider_count", 0)),
                "provider_total": int(selected.get("provider_total", 0)),
                "providers": selected.get("providers") or [],
                "agreement": (f"{int(selected.get('provider_count') or 0)}/"
                              f"{int(selected.get('provider_total') or 0)}"
                              if selected.get("provider_total") else None),
                "prediction_engine": analysis.get("engine") or prediction_engine,
                "calibre_key": selected.get("calibre_key"),
                "calibre_value": selected.get("calibre_value"),
                "requested_engine": prediction_engine,
                "actual_engine": analysis.get("actual_engine"),
                "auto_engine": analysis.get("auto_engine"),
                "auto_reason": analysis.get("auto_reason"),
                "fallback_used": bool(analysis.get("fallback_used") or used_fallback),
                "analysis_generated_at": analysis.get("generated_at"),
                "analysis_data_timestamp": analysis.get("data_timestamp"),
                "primary_engine_status": analysis.get("primary_engine_status"),
                "fallback_reason": analysis.get("fallback_reason"),
                "used_fallback": used_fallback,
                "odds_1x2": _match_1x2_odds(match),
            })
            if picks[-1].get("model_odds_only"):
                model_quote_exception = True
            if " ".join(str(selected.get("family") or "").replace("_", " ").lower().split()) in (
                    "total", "total de buts", "total goals", "total buts",
                    "over under", "over/under", "over / under", "plus / moins"):
                taken_totals.add((league_label, line, selection.lower()))
        if not collect_full_board and len(picks) >= match_count:
            break
    if collect_full_board and len(picks) > match_count:
        picks = best_spread_selection(picks, match_count)
    picks = picks[:match_count]
    # Répartition réelle des moteurs sur les jambes retenues : avec Auto, un même
    # coupon peut mêler Pitch Oracle et le consensus, et le coupon doit le dire.
    engine_mix = {}
    for pick in picks:
        engine_key = str(pick.get("actual_engine") or "")
        if not engine_key or engine_key == "auto":
            continue
        row = engine_mix.setdefault(engine_key, {
            "engine": engine_key, "label": pick.get("prediction_engine") or engine_key,
            "legs": 0})
        row["legs"] += 1
    engine_trace = {
        "requested_engine": prediction_engine,
        "actual_engines": sorted({pick.get("actual_engine") for pick in picks
                                   if pick.get("actual_engine")}),
        "engine_mix": sorted(engine_mix.values(),
                             key=lambda row: (-row["legs"], row["engine"])),
        "auto_routes": [{"match_id": row["match_id"], "engine": row.get("auto_engine"),
                         "reason": row.get("auto_reason")}
                        for row in market_diagnostics if row.get("auto_attempts")],
        "fallback_used": any(bool(row.get("fallback_used")) for row in market_diagnostics),
        "analysis_statuses": {
            status: sum(1 for row in market_diagnostics if row.get("analysis_status") == status)
            for status in sorted({row.get("analysis_status") for row in market_diagnostics
                                  if row.get("analysis_status")})
        },
    }
    feed_metadata["analysis_calculated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    total_odds = (math.prod(_valid_decimal_odds(pick.get("book_odds")) for pick in picks)
                  if picks and all(_valid_decimal_odds(pick.get("book_odds")) for pick in picks)
                  else None)
    fair_total_odds = (math.prod(_valid_decimal_odds(pick.get("fair_odds")) for pick in picks)
                       if picks and all(_valid_decimal_odds(pick.get("fair_odds")) for pick in picks)
                       else None)
    providers = [{"name": name, **stats} for name, stats in provider_summary.items()]
    credits_to_use = 1 if access_state == "trial" else len(picks)
    if picks and access_state in ("trial", "credit") and credits_to_use > 0:
        # Une seule confirmation en attente par utilisateur : un ancien bouton
        # encore affiché dans un autre onglet ne doit pas débiter après coup.
        PendingCoupon.query.filter_by(user_id=user.id).delete(synchronize_session=False)
        confirmation_token = secrets.token_urlsafe(32)
        pending_payload = {
            "picks": picks, "providers": providers, "feed": feed_metadata,
            "market_diagnostics": market_diagnostics,
            "engine_trace": engine_trace,
            "analyzed": analyzed_count, "access_state": access_state,
            "market": market, "auto_type": auto_type,
            "market_label": auto_type if market == "Auto" else market,
            "risk_threshold": applied_risk_threshold,
            "risk_threshold_requested": requested_risk_threshold,
            "kickoff_rule": kickoff_rule,
        }
        db.session.add(PendingCoupon(token=confirmation_token, user_id=user.id,
                                     payload=json.dumps(pending_payload, ensure_ascii=False)))
        db.session.commit()
        return jsonify(success=True, providers=providers, feed=feed_metadata,
                       engine=engine_trace,
                       analyzed=analyzed_count, selections_count=len(picks),
                       confirmation_required=True, confirmation_token=confirmation_token,
                       trial_prediction=access_state == "trial",
                       credits_to_use=credits_to_use,
                       credits_remaining=prediction_credit_balance(user.id),
                       model_odds_only=model_quote_exception,
                       quote_notice=(MODEL_QUOTE_NOTICE if model_quote_exception else None),
                       kickoff_rule=kickoff_rule,
                       **risk_threshold_fields)
    saved_coupon = None
    if picks:
        # Un échec d'archivage ne doit pas masquer un coupon déjà calculé :
        # l'utilisateur reçoit ses sélections, l'incident reste dans les logs.
        try:
            saved_coupon = save_tracked_coupon(user.id, picks, auto_type if market == "Auto" else market)
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Échec de la sauvegarde du coupon")
            saved_coupon = None
        if saved_coupon:
            record_prediction_consultations(user.id, [pick.get("match_id") for pick in picks])
            try:
                announce_coupon_created(
                    user.id, saved_coupon, picks,
                    auto_type if market == "Auto" else market,
                    applied_risk_threshold)
            except Exception:
                app.logger.exception("Push de confirmation du coupon impossible")
    return jsonify(success=True, picks=picks, providers=providers, feed=feed_metadata,
                   engine=engine_trace,
                   market_diagnostics=market_diagnostics,
                   kickoff_window=kickoff_window_payload(kickoff_from, kickoff_to),
                   analyzed=analyzed_count, total_odds=round(total_odds, 2) if total_odds else None,
                   fair_total_odds=round(fair_total_odds, 2) if fair_total_odds else None,
                   total_odds_source=(("Cotes bookmaker PES"
                                       if prediction_engine == "pes"
                                       else "Starz Relay Dash") if total_odds else None),
                   coupon_code=saved_coupon.code if saved_coupon else None,
                   confirmation_required=False,
                   model_odds_only=model_quote_exception,
                   quote_notice=(MODEL_QUOTE_NOTICE if model_quote_exception else None),
                   kickoff_rule=kickoff_rule,
                   **risk_threshold_fields,
                   message=("" if picks else
                            ("Le flux PES ne publie aucune cote exploitable pour ce marché pour le moment."
                             if prediction_engine == "pes" else
                             "Aucun pari ne respecte ces filtres pour les matchs analysés. Essayez un autre marché ou un risque plus élevé.")))


@app.route('/api/sega/coupon/access', methods=['POST'])
@limiter.limit("10 per minute")
def api_sega_coupon_access():
    """Confirme, débite et enregistre un coupon SEGA comme FIFA/PES.

    Les sélections sont calculées par le modèle SEGA embarqué dans l'app, puis
    contrôlées ici : marché convertible en code bookmaker, cote valide, match
    unique. Le coupon est ensuite archivé et suivi côté serveur comme les
    autres mondes, avec essai gratuit, crédits et confirmation explicite.
    """
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False, error="Connectez-vous pour générer un coupon."), 401
    payload = request.get_json(silent=True) or {}
    if payload.get("cancel_confirmation") is True:
        token = str(payload.get("confirmation_token") or "")
        pending_record = PendingCoupon.query.filter_by(token=token, user_id=user.id).first() if token else None
        if pending_record:
            db.session.delete(pending_record)
            db.session.commit()
        return jsonify(success=True, cancelled=True)

    if payload.get("confirm") is True:
        token = str(payload.get("confirmation_token") or "")
        pending_record = PendingCoupon.query.filter_by(token=token, user_id=user.id).first() if token else None
        if not pending_record or (datetime.datetime.utcnow() - pending_record.created_at).total_seconds() > 900:
            if pending_record:
                db.session.delete(pending_record)
                db.session.commit()
            return jsonify(success=False,
                           error="Cette confirmation a expiré. Relancez le coupon SEGA."), 409
        pending = json.loads(pending_record.payload)
        confirmed_picks = [pick for pick in pending.get("picks", [])
                           if isinstance(pick, dict) and pick.get("match_id")]
        pending_access = pending.get("access_state")
        if not confirmed_picks:
            db.session.delete(pending_record)
            db.session.commit()
            return jsonify(success=False, error="Aucune sélection SEGA valide dans ce coupon."), 409
        claimed = (PendingCoupon.query.filter_by(id=pending_record.id, user_id=user.id)
                   .delete(synchronize_session=False))
        if claimed != 1:
            db.session.rollback()
            return jsonify(success=False,
                           error="Cette confirmation a déjà été traitée. Relancez le coupon SEGA."), 409
        credit_keys = ["sega-" + str(pick.get("game_id") or pick.get("match_id")) for pick in confirmed_picks]
        if pending_access == "trial":
            if len(confirmed_picks) != 1 or not record_free_prediction(
                    user, credit_keys[0], commit=False):
                db.session.rollback()
                return jsonify(success=False,
                               error="L’essai gratuit a déjà été utilisé. Contactez l’administrateur pour obtenir des crédits."), 409
        elif pending_access == "credit" and not user.is_admin:
            credits_to_use = len(confirmed_picks)
            try:
                changed = (PredictionCreditBalance.query.filter_by(user_id=user.id)
                           .filter(PredictionCreditBalance.credits >= credits_to_use)
                           .update({PredictionCreditBalance.credits:
                                    PredictionCreditBalance.credits - credits_to_use},
                                   synchronize_session=False))
                if changed != 1:
                    db.session.rollback()
                    return jsonify(success=False,
                                   error="Solde insuffisant. Aucun crédit n’a été débité."), 409
                for key in credit_keys:
                    db.session.add(PredictionCreditTransaction(
                        user_id=user.id, amount=-1, reason="coupon", match_id=key))
                    if not CreditPredictionAccess.query.filter_by(
                            user_id=user.id, match_id=key).first():
                        db.session.add(CreditPredictionAccess(user_id=user.id, match_id=key))
            except Exception:
                db.session.rollback()
                app.logger.exception("Échec du débit atomique du coupon SEGA")
                return jsonify(success=False,
                               error="Le débit du coupon a échoué. Aucun crédit n’a été consommé."), 409
        elif pending_access != "unlimited" or not user.is_admin:
            db.session.rollback()
            return jsonify(success=False,
                           error="Accès au coupon SEGA expiré ou invalide. Relancez la génération."), 403
        saved_coupon = save_tracked_coupon(user.id, confirmed_picks, "SEGA Football")
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Échec de validation de la confirmation du coupon SEGA")
            return jsonify(success=False,
                           error="La confirmation n’a pas pu être enregistrée. Réessayez."), 409
        record_prediction_consultations(user.id, credit_keys)
        try:
            announce_coupon_created(user.id, saved_coupon, confirmed_picks,
                                    "SEGA Football", pending.get("risk_threshold", 55))
        except Exception:
            app.logger.exception("Push de confirmation du coupon SEGA impossible")
        total_odds = (math.prod(_valid_decimal_odds(pick.get("book_odds")) for pick in confirmed_picks)
                      if all(_valid_decimal_odds(pick.get("book_odds")) for pick in confirmed_picks)
                      else None)
        fair_total_odds = (math.prod(_valid_decimal_odds(pick.get("fair_odds")) for pick in confirmed_picks)
                           if all(_valid_decimal_odds(pick.get("fair_odds")) for pick in confirmed_picks)
                           else None)
        sega_risk = pending.get("risk_threshold", 55)
        sega_risk_requested = pending.get("risk_threshold_requested", sega_risk)
        return jsonify(success=True, is_sega=True, picks=confirmed_picks,
                       selections_count=len(confirmed_picks),
                       total_odds=round(total_odds, 2) if total_odds else None,
                       fair_total_odds=round(fair_total_odds, 2) if fair_total_odds else None,
                       total_odds_source="Cotes du flux SEGA",
                       confirmation_required=False,
                       coupon_code=saved_coupon.code if saved_coupon else None,
                       credits_remaining=prediction_credit_balance(user.id),
                       credit_charged=pending_access == "credit" and not user.is_admin,
                       trial_prediction=pending_access == "trial",
                       risk_threshold_requested=sega_risk_requested,
                       risk_threshold_applied=sega_risk,
                       risk_threshold_adapted=sega_risk_requested != sega_risk,
                       kickoff_rule=pending.get("kickoff_rule") or {},
                       engine=pending.get("engine_trace") or {},
                       message="")

    raw_picks = payload.get("picks")
    if not isinstance(raw_picks, list) or not raw_picks:
        return jsonify(success=False, error="Coupon SEGA invalide."), 400
    sega_risk_raw = payload.get("risk_threshold")
    sega_risk = int(sega_risk_raw) if str(sega_risk_raw).isdigit() and int(sega_risk_raw) in (40, 55, 70) else 55
    sega_kickoff = payload.get("kickoff_rule") if isinstance(payload.get("kickoff_rule"), dict) else {}
    sega_engine = payload.get("engine") if isinstance(payload.get("engine"), dict) else {
        "requested_engine": "sega", "actual_engines": ["SEGA"], "fallback_used": False}
    picks = []
    rejected = []
    seen_games = set()
    for row in raw_picks[:10]:
        if not isinstance(row, dict):
            continue
        pick = dict(row)
        raw_match_id = str(pick.get("match_id") or pick.get("sega_match_id") or "").strip()
        raw_game_id = str(pick.get("game_id") or "").strip()
        game_id = raw_game_id if raw_game_id.isdigit() else raw_match_id.replace("sega-", "", 1)
        if not game_id.isdigit() or int(game_id) <= 0 or int(game_id) in seen_games:
            continue
        game_id = int(game_id)
        pick["is_sega"] = True
        pick["is_pes"] = False
        pick["prediction_engine"] = "SEGA"
        pick["engine"] = "SEGA"
        pick["match_id"] = str(game_id)
        pick["game_id"] = game_id
        pick["sega_match_id"] = f"sega-{game_id}"
        side = str(pick.get("side") or pick.get("raw_selection") or "").strip().upper()
        pick["side"] = side
        pick["raw_selection"] = side
        pick["display_selection"] = str(pick.get("display_selection") or pick.get("selection") or "")
        leg, reason = selection_to_leg(pick)
        odds = _valid_decimal_odds(pick.get("book_odds")) or _valid_decimal_odds(pick.get("coef"))
        if leg is None or not odds or odds <= 1:
            rejected.append(reason or "cote invalide")
            continue
        pick["book_odds"] = round(float(odds), 3)
        if not pick.get("kickoff_ts"):
            pick["kickoff_ts"] = 0
        if not pick.get("probability") and pick.get("probability") != 0:
            pick["probability"] = None
        seen_games.add(game_id)
        picks.append(pick)
    if not picks:
        detail = f" ({rejected[0]})" if rejected else ""
        return jsonify(success=False,
                       error="Aucune sélection SEGA convertible en code bookmaker" + detail + "."), 422
    access = prediction_access_for(user, "coupon")
    if access == "disabled":
        return jsonify(success=False, error="Ce compte est désactivé. Contactez l’administrateur."), 403
    if access == "no_credits":
        return jsonify(success=False, error="Aucun crédit de prédiction disponible.",
                       credits_remaining=prediction_credit_balance(user.id)), 403
    if access == "trial":
        picks = picks[:1]
    elif access == "credit" and not user.is_admin:
        balance = prediction_credit_balance(user.id)
        picks = picks[:max(0, balance)]
    if not picks:
        return jsonify(success=False, error="Aucun crédit de prédiction disponible.",
                       credits_remaining=prediction_credit_balance(user.id)), 403

    if access == "unlimited":
        saved_coupon = save_tracked_coupon(user.id, picks, "SEGA Football")
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Échec de la sauvegarde du coupon SEGA")
            return jsonify(success=False,
                           error="Le coupon SEGA n’a pas pu être enregistré. Réessayez."), 409
        total_odds = (math.prod(_valid_decimal_odds(pick.get("book_odds")) for pick in picks)
                      if all(_valid_decimal_odds(pick.get("book_odds")) for pick in picks)
                      else None)
        fair_total_odds = (math.prod(_valid_decimal_odds(pick.get("fair_odds")) for pick in picks)
                           if all(_valid_decimal_odds(pick.get("fair_odds")) for pick in picks)
                           else None)
        return jsonify(success=True, is_sega=True, picks=picks,
                       selections_count=len(picks),
                       total_odds=round(total_odds, 2) if total_odds else None,
                       fair_total_odds=round(fair_total_odds, 2) if fair_total_odds else None,
                       total_odds_source="Cotes du flux SEGA",
                       confirmation_required=False,
                       coupon_code=saved_coupon.code if saved_coupon else None,
                       credits_remaining=prediction_credit_balance(user.id),
                       credit_charged=False, trial_prediction=False,
                       risk_threshold_requested=sega_risk,
                       risk_threshold_applied=sega_risk,
                       risk_threshold_adapted=False,
                       kickoff_rule=sega_kickoff,
                       engine=sega_engine,
                       free_reason="admin", message="")

    PendingCoupon.query.filter_by(user_id=user.id).delete(synchronize_session=False)
    confirmation_token = secrets.token_urlsafe(32)
    pending_payload = {
        "picks": picks, "access_state": access,
        "market_label": "SEGA Football", "risk_threshold": sega_risk,
        "risk_threshold_requested": sega_risk,
        "kickoff_rule": sega_kickoff, "engine_trace": sega_engine,
    }
    db.session.add(PendingCoupon(token=confirmation_token, user_id=user.id,
                                 payload=json.dumps(pending_payload, ensure_ascii=False)))
    db.session.commit()
    trial = access == "trial"
    credits_to_use = 1 if trial else len(picks)
    return jsonify(success=True, confirmation_required=True,
                   confirmation_token=confirmation_token,
                   trial_prediction=trial, credits_to_use=credits_to_use,
                   credits_remaining=prediction_credit_balance(user.id),
                   selections_count=len(picks),
                   allowed_match_ids=[pick["match_id"] for pick in picks],
                   message=("Ce coupon SEGA utilise votre essai gratuit sur une sélection."
                            if trial else
                            f"Ce coupon SEGA utilisera {len(picks)} crédit(s) de prédiction. Aucun débit avant confirmation."))


@app.route('/api/sega/coupon/bookmaker-code', methods=['POST'])
@limiter.limit("5 per minute")
def api_sega_coupon_bookmaker_code():
    """Crée le même code 1xPlatform pour un coupon SEGA local.

    Les sélections sont calculées dans l'application, mais le code est bien
    généré par le serveur de coupons afin de garder les mêmes marques et les
    mêmes contrôles que FIFA/PES.
    """
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False, error="Connectez-vous pour générer un code bookmaker."), 401
    payload = request.get_json(silent=True) or {}
    try:
        bookmaker = normalize_bookmaker(payload.get("bookmaker"))
    except CouponBuildError as exc:
        return jsonify(success=False, error=str(exc)), 400
    raw_picks = payload.get("picks")
    if not isinstance(raw_picks, list) or not raw_picks:
        return jsonify(success=False, error="Ce coupon SEGA ne contient aucune sélection."), 422
    picks = []
    for row in raw_picks[:10]:
        if not isinstance(row, dict) or not row.get("is_sega"):
            continue
        row = dict(row)
        row["is_sega"] = True
        picks.append(row)
    if not picks:
        return jsonify(success=False, error="Les sélections SEGA sont invalides."), 422
    try:
        result = generate_bookmaker_coupon(picks, bookmaker=bookmaker)
    except Exception:
        app.logger.exception("Échec de la génération du code SEGA")
        return jsonify(success=False, error="La création du code bookmaker a échoué. Réessayez."), 502
    return jsonify(result), (200 if result.get("success") else (422 if result.get("unsupported") else 502))


@app.route('/api/coupon/<string:code>/bookmaker-code', methods=['POST'])
@limiter.limit("5 per minute")
def api_coupon_bookmaker_code(code):
    """Transforme un coupon confirmé en code partageable sur l'une des quatre
    marques 1xPlatform : 888starz, 1xBet, Coldbet ou Paripesa."""
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False,
                       error="Connectez-vous pour générer un code bookmaker."), 401
    coupon = TrackingCoupon.query.filter_by(code=code).first()
    if not coupon:
        return jsonify(success=False, error="Coupon introuvable."), 404
    if coupon.user_id and coupon.user_id != user.id and not user.is_admin:
        return jsonify(success=False,
                       error="Ce coupon appartient à un autre compte."), 403

    payload = request.get_json(silent=True) or {}
    try:
        bookmaker = normalize_bookmaker(payload.get("bookmaker"))
    except CouponBuildError as exc:
        return jsonify(success=False, error=str(exc)), 400

    picks = coupon.picks.order_by(TrackedPrediction.id.asc()).all()
    if not picks:
        return jsonify(success=False,
                       error="Ce coupon ne contient aucune sélection."), 422

    try:
        result = generate_bookmaker_coupon(picks, bookmaker=bookmaker)
    except Exception:
        app.logger.exception("Échec de la génération du code bookmaker (coupon=%s)", code)
        return jsonify(success=False,
                       error="La création du code bookmaker a échoué. Réessayez."), 502

    if result.get("success"):
        return jsonify(result), 200
    # Un marché non convertible est une erreur de contenu (422) ; un refus du
    # bookmaker ou un réseau bloqué reste une erreur de passerelle (502).
    status = 422 if result.get("unsupported") else 502
    return jsonify(result), status


@app.route('/api/match/<string:match_id>/bookmaker-code', methods=['POST'])
@limiter.limit("5 per minute")
def api_match_bookmaker_code(match_id):
    """Crée un code 888starz, 1xBet, Coldbet ou Paripesa pour le seul
    pronostic d'un match."""
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False,
                       error="Connectez-vous pour générer un code bookmaker."), 401
    payload = request.get_json(silent=True) or {}
    try:
        bookmaker = normalize_bookmaker(payload.get("bookmaker"))
    except CouponBuildError as exc:
        return jsonify(success=False, error=str(exc)), 400
    market = str(payload.get("market") or "").strip()
    selection = str(payload.get("selection") or "").strip()
    if not market or not selection:
        return jsonify(success=False,
                       error="Ce match n’a pas de pronostic à convertir en code."), 422
    line = payload.get("line")
    # Score exact : le flux encode « 3-4 » en paramètre 3.004 ; quand la ligne
    # n'est pas transmise, on la reconstruit depuis le libellé du score.
    if line in (None, ""):
        score_match = re.match(r"^\s*(\d{1,2})\s*[-–:]\s*(\d{1,2})\s*$", selection)
        if score_match:
            line = int(score_match.group(1)) + int(score_match.group(2)) / 1000.0
    is_pes = bool(payload.get("is_pes"))
    is_sega = bool(payload.get("is_sega"))
    book_odds = payload.get("book_odds")
    if book_odds in (None, "") and is_pes:
        # L'app ne résout pas toujours la cote d'un marché PES : on la
        # relit dans le flux pour que la jambe parte avec son prix réel.
        book_odds = _pes_book_odds(match_id, market, selection,
                                   payload.get("side"), line)
    pick = {
        "match_id": match_id,
        "game_id": payload.get("game_id"),
        "home": payload.get("home") or "Domicile",
        "away": payload.get("away") or "Extérieur",
        "market": market,
        "selection": selection,
        "side": payload.get("side") or "",
        "line": line,
        "book_odds": book_odds,
        # Les marchés pair/impair et score exact ne sont cotés que par le
        # flux PES : sans ce marqueur, leur conversion est refusée.
        "is_pes": is_pes,
        "is_sega": is_sega,
    }
    try:
        result = generate_bookmaker_coupon([pick], bookmaker=bookmaker)
    except Exception:
        app.logger.exception(
            "Échec de la génération du code bookmaker (match=%s)", match_id)
        return jsonify(success=False,
                       error="La création du code bookmaker a échoué. Réessayez."), 502
    if result.get("success"):
        return jsonify(result), 200
    status = 422 if result.get("unsupported") else 502
    return jsonify(result), status


@app.route('/')
def home():
    try:
        selected_sport = request.args.get("sport", "").strip()
        selected_league = request.args.get("league", "").strip()
        selected_status = request.args.get("status", "").strip()
        # Trois mondes séparés : football réel (1xPlatform), FIFA virtuel et
        # PES virtuel (flux cyber 888starz). Le réel est le monde par défaut ;
        # si son flux tombe, on retombe sur le FIFA en le disant, jamais en
        # mélangeant les mondes.
        selected_world = request.args.get("world", "").strip().lower()
        if selected_world not in ("real", "fifa", "pes"):
            selected_world = "real"
        world_fallback = False

        feed_unavailable = False
        try:
            try:
                matches, feed_is_stale, feed_updated_at, feed_source = fetch_world_matches(selected_world)
            except requests.RequestException as world_error:
                if selected_world != "real":
                    raise
                app.logger.warning("Football réel indisponible, repli FIFA: %s", world_error)
                world_fallback = True
                selected_world = "fifa"
                matches, feed_is_stale, feed_updated_at, feed_source = fetch_live_matches(with_metadata=True)
        except requests.RequestException as feed_error:
            # Render should keep serving the site even when the external feed is down.
            app.logger.warning("Accueil affiché sans flux %s: %s", selected_world, feed_error)
            matches = []
            feed_is_stale = False
            feed_updated_at = None
            feed_source = "PES indisponible" if selected_world == "pes" else "888Starz indisponible"
            feed_unavailable = True

        sports_detected = set()
        leagues_detected = set()
        data = []

        for match in matches:
            try:
                if not isinstance(match, dict):
                    continue
                league = _match_competition(match)
                team1 = match.get("O1") if isinstance(match.get("O1"), str) else "–"
                team2 = match.get("O2") if isinstance(match.get("O2"), str) else "–"
                logo_assets = _match_logo_assets(match)
                # Le serveur relaie les logos 888Starz pour éviter les blocages
                # d'intégration directe du CDN dans le navigateur.
                logo_assets = {key: _same_origin_888starz_logo(value)
                               for key, value in logo_assets.items()}
                if selected_world == "real":
                    # Les identifiants réels ne sont pas des fichiers 888Starz :
                    # un repli `/api/888starz-logo/...` ne ferait que des 404.
                    logo_assets["team1_logo_fallback"] = ""
                    logo_assets["team2_logo_fallback"] = ""
                sport = detect_sport(league).strip()
                sports_detected.add(sport)
                leagues_detected.add(league)

                match_ts = match.get("S", 0)
                try:
                    match_ts = float(match_ts)
                except (TypeError, ValueError):
                    match_ts = 0
                from datetime import timezone
                match_time = (
                    datetime.datetime.fromtimestamp(match_ts, timezone.utc).strftime('%d/%m/%Y %H:%M')
                    if match_ts else "–"
                )
                match_is_future = match_ts > datetime.datetime.now(timezone.utc).timestamp() if match_ts else False

                # --- Score --- (structure corrigée selon l'API)
                # Aucun zéro par défaut : un score absent reste inconnu.
                score1, score2 = _feed_scoreboard(match)

                # Détermination du statut
                statut = "À venir"
                is_live = False
                is_finished = False
                is_upcoming = False

                # 🎮 LOGIQUE STATUTS : une fin de match n'est retenue que sur un
                # marqueur explicite du flux ; ni l'heure théorique ni HS ne prouvent rien.
                finished_by_feed = bool(feed_rules.finish_evidence(match))
                started_by_feed = feed_rules.is_started(match)
                if finished_by_feed:
                    # Match terminé
                    statut = "TERMINÉ"
                    is_finished = True
                    is_live = False
                    is_upcoming = False
                elif match_is_future:
                    # 🎯 MATCH DANS LE FUTUR - PAS ENCORE DÉBUTÉ
                    statut = "PAS DÉBUTÉ"
                    is_upcoming = True
                    is_live = False
                    is_finished = False
                elif started_by_feed:
                    # Match en cours
                    statut = "EN COURS"
                    is_live = True
                    is_finished = False
                    is_upcoming = False
                else:
                    # Match pas encore débuté (fallback)
                    statut = "PAS DÉBUTÉ"
                    is_upcoming = True
                    is_live = False
                    is_finished = False

                if selected_sport and sport != selected_sport:
                    continue
                if selected_league and league != selected_league:
                    continue
                if selected_status == "live" and not is_live:
                    continue
                if selected_status == "finished" and not is_finished:
                    continue
                if selected_status == "upcoming" and not is_upcoming:
                    continue

                # --- Cotes ---
                odds_data = [{"type": odd["label"], "cote": odd["cote"]}
                             for odd in _match_1x2_odds(match)]
                if not odds_data:
                    formatted_odds = ["Pas de cotes disponibles"]
                else:
                    formatted_odds = [f"{od['type']}: {od['cote']}" for od in odds_data]
                odds_by_type = {
                    key: next((od["cote"] for od in odds_data if od["type"] == key), None)
                    for key in ("1", "X", "2")
                }

                # Les systèmes de prédiction sont désactivés.
                prediction = "Prédictions désactivées"

                # --- Météo --- (Structure corrigée, souvent absente dans l'API)
                # La météo n'est pas toujours disponible dans cette API
                temp = "–"
                humid = "–"

                # Essayer de récupérer les données météo si disponibles
                meteo_data = match.get("MIS", [])
                if meteo_data and isinstance(meteo_data, list):
                    temp = next((item.get("V", "–") for item in meteo_data if isinstance(item, dict) and item.get("K") == 9), "–")
                    humid = next((item.get("V", "–") for item in meteo_data if isinstance(item, dict) and item.get("K") == 27), "–")

                data.append({
                    "team1": team1,
                    "team2": team2,
                    **logo_assets,
                    "team1_initial": str(team1 or "?").strip()[:1].upper() or "?",
                    "team2_initial": str(team2 or "?").strip()[:1].upper() or "?",
                    "score1": score1,
                    "score2": score2,
                    "league": league,
                    "sport": sport,
                    "status": statut,
                    "datetime": match_time,
                    "temp": temp,
                    "humid": humid,
                    "odds": formatted_odds,
                    "odds_by_type": odds_by_type,
                    "prediction": prediction,
                    # La fiche détaillée n'existe que pour le monde FIFA : un
                    # match réel n'a pas de page de pronostics à ouvrir, et un
                    # match PES n'a ni modèle ni fiche de pronostics.
                    "id": match.get("I", None) if selected_world == "fifa" else None,
                    "real_id": match.get("I", None) if selected_world == "real" else None,
                    "is_pes": selected_world == "pes",
                    "has_started": is_live or is_finished,
                    "is_live": is_live,
                    "is_finished": is_finished,
                })
            except Exception as e:
                print(f"Erreur lors du traitement d'un match: {e}")
                continue

        # --- Pagination ---
        try:
            page = int(request.args.get('page', 1))
        except:
            page = 1
        per_page = 20
        total = len(data)
        total_pages = max(1, (total + per_page - 1) // per_page)
        page = min(max(page, 1), total_pages)
        data_paginated = data[(page-1)*per_page:page*per_page]

        # Récupérer les informations de l'utilisateur connecté
        current_user = get_current_user()
        # Les pronostics ne sont plus proposés; les cotes restent visibles.
        can_view_predictions = False
        
        return render_template_string(TEMPLATE, data=data_paginated,
            sports=sorted(sports_detected),
            leagues=sorted(leagues_detected),
            selected_sport=selected_sport or "Tous",
            selected_league=selected_league or "Toutes",
            selected_status=selected_status or "Tous",
            selected_world=selected_world,
            world_fallback=world_fallback,
            page=page,
            total_pages=total_pages,
            current_user=current_user,
            can_view_predictions=can_view_predictions,
            trial_available=bool(
                current_user and not current_user.is_admin and
                not FreePredictionAccess.query.filter_by(user_id=current_user.id).first()
            ),
            feed_is_stale=feed_is_stale,
            feed_source=feed_source,
            feed_updated_at=feed_updated_at.strftime('%d/%m/%Y %H:%M UTC') if feed_updated_at else '',
            feed_unavailable=feed_unavailable,
        )

    except Exception as e:
        app.logger.exception("Échec de chargement du flux des matchs sur la page d'accueil")
        return match_feed_unavailable_page(url_for('home'), "La liste des matchs")

# ========== ROUTES ADMIN + UTILISATEURS ==========

def is_admin():
    """Vérifie les droits du compte connecté sur la session commune."""
    user_id = session.get('user_id')
    if user_id:
        try:
            user = User.query.get(user_id)
            if user and user.is_admin:
                # Vérifier is_active si la colonne existe
                try:
                    if hasattr(user, 'is_active') and not user.is_active:
                        return False
                except:
                    pass
                return True
        except Exception:
            pass
    return False


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Route admin login - redirige vers la connexion unifiée"""
    return redirect(url_for('user_login'))


@app.route('/admin/logout')
def admin_logout():
    """Route admin logout - redirige vers le blueprint si disponible"""
    try:
        from admin_routes import admin_bp
        return admin_bp.view_functions['admin_logout']()
    except (ImportError, KeyError):
        # Fallback sur l'ancien système
        session.pop('user_id', None)
        session.pop('username', None)
        session.pop('is_admin', None)
        return redirect(url_for('home'))


@app.route('/admin/dashboard')
def admin_dashboard():
    if not is_admin():
        return redirect(url_for('user_login'))

    users = User.query.order_by(User.created_at.desc()).all()
    credit_balances = {b.user_id: max(0, int(b.credits or 0)) for b in PredictionCreditBalance.query.all()}
    today = datetime.utcnow().date()
    return render_template_string(
        ADMIN_DASHBOARD_TEMPLATE,
        users=users,
        credit_balances=credit_balances,
        active_users=sum(1 for user in users if user.is_active),
        inactive_users=sum(1 for user in users if not user.is_active),
        total_credits=sum(credit_balances.values()),
        new_users_today=sum(1 for user in users if user.created_at and user.created_at.date() == today),
        unread_notifications=Notification.query.filter_by(is_read=False).count(),
    )


@app.route('/admin/user/<int:user_id>/delete', methods=['POST'])
def admin_delete_user(user_id):
    if not is_admin():
        return redirect(url_for('user_login'))

    user = User.query.get_or_404(user_id)
    admin_user = User.query.get(session.get('user_id'))
    if user.is_admin:
        return redirect(url_for('admin.admin_users', error='admin'))

    username = user.username
    try:
        purge_user(user, fallback_admin_id=admin_user.id if admin_user else None)
    except UserPurgeError as exc:
        print(f"❌ Suppression de {username} impossible : {exc}")
        return redirect(url_for('admin.admin_users', error='purge'))
    log_action('admin_action', f"Compte supprimé définitivement: {username}",
               admin_id=admin_user.id if admin_user else None, severity='warning')
    return redirect(url_for('admin.admin_users', deleted='1'))


@app.route('/admin/user/<int:user_id>/toggle_admin', methods=['POST'])
def admin_toggle_admin(user_id):
    if not is_admin():
        return redirect(url_for('user_login'))

    user = User.query.get_or_404(user_id)
    admin_user = User.query.get(session.get('user_id'))
    if user.id == admin_user.id:
        return redirect(url_for('admin.admin_users'))
    old_status = user.is_admin
    user.is_admin = not user.is_admin
    db.session.commit()
    log_action('admin_action', f"Changement statut admin pour {user.username}: {'Promu admin' if user.is_admin else 'Rétrogradé'}", 
               admin_id=admin_user.id if admin_user else None, user_id=user_id, severity='warning')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/user/<int:user_id>/approve', methods=['POST'])
def admin_approve_user(user_id):
    """Approuver un utilisateur"""
    if not is_admin():
        return redirect(url_for('user_login'))
    
    user = User.query.get_or_404(user_id)
    admin_user = User.query.get(session.get('user_id'))
    user.is_approved = True
    db.session.commit()
    log_action('admin_action', f"Utilisateur approuvé: {user.username}", 
               admin_id=admin_user.id if admin_user else None, user_id=user_id, severity='info')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/user/<int:user_id>/set_plan', methods=['POST'])
def admin_set_plan(user_id):
    """Ancienne route conservée pour compatibilité; l'accès se gère désormais en crédits."""
    if not is_admin():
        return redirect(url_for('user_login'))
    return redirect(url_for('admin.admin_users'))


# ==================== ORACXPRED ENGINE TEST ROUTES ====================

def _log_prediction_test(user, route):
    """Trace les essais moteur pour la surveillance quotidienne des comptes."""
    log_action('prediction_test', f"Test moteur: {route}",
               user_id=user.id, admin_id=user.id, severity='info')


@app.route('/admin/test-oracxpred')
def test_oracxpred():
    """Endpoint de test pour le moteur ORACXPRED"""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))
    
    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403
    
    try:
        # Test avec un match réel
        result = analyze_match_oracxpred(
            home="Bayern Munich",
            away="Real Madrid",
            league="FIFA23. Penalty",
            home_slug="bayern-munich",
            away_slug="real-madrid",
            bookmaker_odds={"1": 2.25, "X": 7.50, "2": 2.15}
        )
        _log_prediction_test(user, 'test-oracxpred')
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/admin/oracxpred-health')
def oracxpred_health():
    """Healthcheck des 5 APIs de prédiction ORACXPRED"""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))
    
    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403
    
    try:
        system = OracxpredSystem()
        health = system.run_healthcheck()
        return jsonify(health)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/admin/test-smart-selector')
def test_smart_selector():
    """Endpoint de test pour le Smart Market Selector"""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))

    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403

    try:
        # Test avec un match réel
        result = analyze_match_with_smart_selector(
            home="Bayern Munich",
            away="Real Madrid",
            league="FIFA23. Penalty",
            home_slug="bayern-munich",
            away_slug="real-madrid",
            bookmaker_odds={"1": 2.25, "X": 7.50, "2": 2.15},
            selection_mode="weighted_random"
        )
        _log_prediction_test(user, 'test-smart-selector')
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/admin/test-hybrid-master')
def test_hybrid_master():
    """Endpoint de test pour le moteur hybride (MASTER only - rapide)"""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))

    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403

    try:
        # Test avec ORACXPRED/MASTER only (rapide, ~3s)
        result = analyze_match_hybrid(
            league="FC26. Penalty",
            home="Bayern Munich",
            away="Real Madrid",
            home_slug="bayern-munich",
            away_slug="real-madrid",
            odds_1x2={"1": 2.25, "X": 7.50, "2": 2.15},
            use_local=False  # MASTER only
        )
        _log_prediction_test(user, 'test-hybrid-master')
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/admin/test-hybrid-full')
def test_hybrid_full():
    """Endpoint de test pour le moteur hybride (MASTER + LOCAL - complet mais lent)"""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))

    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403

    try:
        # Test avec MASTER + LOCAL (complet, ~10s)
        result = analyze_match_hybrid(
            league="FC26. Penalty",
            home="Bayern Munich",
            away="Real Madrid",
            home_slug="bayern-munich",
            away_slug="real-madrid",
            odds_1x2={"1": 2.25, "X": 7.50, "2": 2.15},
            use_local=True  # MASTER + LOCAL
        )
        _log_prediction_test(user, 'test-hybrid-full')
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/admin/hybrid-health')
def hybrid_health():
    """Healthcheck du moteur hybride"""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))

    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403

    try:
        engine = HybridPredictionEngine()
        health = engine.healthcheck()
        return jsonify(health)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/admin/calibre-health')
def calibre_health():
    """Healthcheck de l'API CALIBRE (football réel uniquement)."""
    if not session.get('user_id'):
        return redirect(url_for('user_login'))

    user = User.query.get(session['user_id'])
    if not user or not user.is_admin:
        return jsonify({"error": "Admin only"}), 403

    try:
        payload = calibre_api.health(force=True)
        payload["ok"] = True
        payload["min_reliability"] = calibre_api.MIN_RELIABILITY or None
        return jsonify(payload)
    except calibre_api.CalibreError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 503
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500


# Route d'inscription gérée par user_bp
# Conservée pour compatibilité mais redirige vers le blueprint
@app.route('/register', methods=['GET', 'POST'])
def user_register():
    from user_routes import user_bp
    # Rediriger vers le blueprint
    return user_bp.view_functions['user_register']()


# Route de connexion gérée par user_bp
@app.route('/login', methods=['GET', 'POST'])
def user_login():
    from user_routes import user_bp
    return user_bp.view_functions['user_login']()


# Route de déconnexion gérée par user_bp
@app.route('/logout')
def user_logout():
    from user_routes import user_bp
    return user_bp.view_functions['user_logout']()


PREDICTION_CREDITS_TEMPLATE = """<!doctype html><html lang="fr"><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Crédits de prédiction · ORACXPRED</title>
<style>*{box-sizing:border-box}body{margin:0;min-height:100vh;padding:clamp(16px,4vw,38px);background:#f3f5fa;color:#20283a;font:16px system-ui,-apple-system,Segoe UI,sans-serif;display:grid;place-items:center}.card{width:min(760px,100%);background:#fff;border:1px solid #e5e8f1;border-radius:22px;padding:clamp(22px,5vw,46px);box-shadow:0 14px 44px #1f294112}a{color:#5b61bf}.eyebrow{color:#6654b3;font-weight:800;letter-spacing:.12em;text-transform:uppercase}h1{font-size:clamp(30px,6vw,46px);margin:12px 0}.muted{color:#748096;line-height:1.65}.balance{padding:15px 18px;margin:22px 0;background:#f4f3ff;border:1px solid #e8e4fb;border-radius:14px}.prices{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:24px 0}.price{padding:20px;border:1px solid #e5e8f1;border-radius:16px;background:#fafbfe}.price b{display:block;color:#6654b3;font-size:clamp(20px,4vw,25px);margin:8px 0}.button{display:inline-flex;justify-content:center;padding:14px 20px;background:linear-gradient(135deg,#667eea,#764ba2);color:#fff;border-radius:12px;text-decoration:none;font-weight:800;margin-top:8px}.button:hover{filter:brightness(1.06)}.foot{margin-top:24px;font-size:13px;color:#929bad}</style></head><body><main class="card"><div class="eyebrow">ORACXPRED · prédictions</div><h1>Des prédictions à la carte</h1>
<p class="muted">Votre compte reçoit une prédiction d’essai. Ensuite, l’administrateur ajoute des prédictions à votre solde après votre demande WhatsApp.</p>
{% if current_user %}<div class="balance">Solde actuel : <strong>{{ credits }} prédiction{{ 's' if credits != 1 else '' }}</strong> · Essai gratuit : {{ 'déjà utilisé' if trial_used else 'disponible' }}</div>
<p class="foot" style="margin-top:0"><a href="/api/account/credits/export.csv">Exporter mon historique de crédits (CSV)</a></p>{% else %}<div class="balance">Connectez-vous ou créez un compte pour recevoir votre prédiction d’essai.</div>{% endif %}
<div class="prices"><section class="price"><span>OFFRE</span><b>10 PREDICTIONS</b><span>750 FCFA</span></section><section class="price"><span>OFFRE</span><b>20 PREDICTIONS</b><span>1500 FCFA</span></section><section class="price"><span>OFFRE PERSONNALISÉE</span><b>À discuter</b><span>Échange direct avec l’administrateur</span></section></div>
{% if contact.url %}<a class="button" href="{{ contact.url }}" target="_blank" rel="noopener">Choisir une offre WhatsApp</a>{% elif contact.number %}<p>WhatsApp : +{{ contact.number }}</p>{% endif %}
{% if contact.custom_url %}<p><a href="{{ contact.custom_url }}" target="_blank" rel="noopener">Discuter d’une offre personnalisée avec l’administrateur</a></p>{% endif %}
<p class="foot">L’administrateur crédite votre compte après confirmation. <a href="/">Retour aux matchs</a></p></main></body></html>"""

@app.route('/subscription')
def subscription_plans():
    """Page des crédits prépayés, les anciens abonnements ne gèrent plus l'accès."""
    current_user = get_current_user()
    trial_used = trial_already_used(current_user)
    credits = prediction_credit_balance(current_user.id) if current_user else 0
    return render_template_string(PREDICTION_CREDITS_TEMPLATE, current_user=current_user,
                                  trial_used=trial_used, credits=credits,
                                  contact=prediction_contact_details())

@app.route('/admin/oracx-admin')
def oracx_admin():
    """Interface admin séparée ORACX-ADMIN"""
    if not is_admin():
        return redirect(url_for('user_login'))
    
    # Récupérer les statistiques
    total_users = User.query.count()
    active_subscriptions = sum(b.credits for b in PredictionCreditBalance.query.all())
    pending_approvals = 0  # L'approbation des comptes n'est plus requise.
    recent_logs = SystemLog.query.order_by(SystemLog.created_at.desc()).limit(50).all()
    
    return render_template_string(ORACX_ADMIN_TEMPLATE,
        total_users=total_users,
        active_subscriptions=active_subscriptions,
        pending_approvals=pending_approvals,
        recent_logs=recent_logs
    )

def detect_sport(league_name):
    league = league_name.lower()
    if any(word in league for word in ["wta", "atp", "tennis"]):
        return "Tennis"
    elif any(word in league for word in ["basket", "nbl", "nba", "ipbl"]):
        return "Basketball"
    elif "hockey" in league:
        return "Hockey"
    elif any(word in league for word in ["tbl", "table"]):
        return "Table Basketball"
    elif "cricket" in league:
        return "Cricket"
    else:
        return "Football"

def traduire_pari(nom, valeur=None):
    """Traduit le nom d'un pari alternatif et sa valeur en français."""
    nom_str = str(nom).lower() if nom else ""
    valeur_str = str(valeur) if valeur is not None else ""
    valeur_str_lower = valeur_str.lower()
    # Cas Oui/Non
    if valeur_str_lower in ["yes", "oui"]:
        choix = "Oui"
    elif valeur_str_lower in ["no", "non"]:
        choix = "Non"
    else:
        choix = valeur_str
    if "total" in nom_str:
        if "over" in nom_str or "over" in valeur_str_lower or "+" in valeur_str:
            return ("Plus de buts", choix)
        elif "under" in nom_str or "under" in valeur_str_lower or "-" in valeur_str:
            return ("Moins de buts", choix)
        else:
            return ("Total buts", choix)
    elif "both teams to score" in nom_str:
        return ("Les deux équipes marquent", choix)
    elif "handicap" in nom_str:
        return ("Handicap", choix)
    elif "double chance" in nom_str:
        return ("Double chance", choix)
    elif "draw no bet" in nom_str:
        return ("Remboursé si match nul", choix)
    elif "odd/even" in nom_str or "odd" in nom_str or "even" in nom_str:
        return ("Nombre de buts pair/impair", choix)
    elif "clean sheet" in nom_str:
        return ("Clean sheet (équipe ne prend pas de but)", choix)
    elif "correct score" in nom_str:
        return ("Score exact", choix)
    elif "win to nil" in nom_str:
        return ("Gagne sans encaisser de but", choix)
    elif "first goal" in nom_str:
        return ("Première équipe à marquer", choix)
    elif "to win" in nom_str:
        return ("Pour gagner", choix)
    else:
        return (nom_str.capitalize(), choix)

def detecter_contexte_pari(match_data):
    """Détecte le contexte du pari (match complet, mi-temps, etc.) basé sur les données du match"""
    # Analyser les indicateurs de contexte dans les données
    tn = match_data.get("TN", "").lower()
    tns = match_data.get("TNS", "").lower()
    sc = match_data.get("SC", {})
    cps = sc.get("CPS", "").lower()

    # Détection du contexte
    if "1st half" in tns or "première" in tn or "1ère" in cps:
        return "première_mi_temps"
    elif "2nd half" in tns or "deuxième" in tn or "2ème" in cps:
        return "deuxième_mi_temps"
    elif "half" in tns or "mi-temps" in tn:
        return "mi_temps"
    else:
        return "match_complet"

def traduire_pari_type_groupe(type_pari, groupe, param, team1=None, team2=None, contexte="match_complet"):
    """
    Traduit le type de pari selon T, G et P (structure BetB2B du flux 888Starz).

    STRUCTURE CANONIQUE DU FLUX :
    ===========================
    Groupe 1 (1X2) : T=1→Victoire O1, T=2→Nul, T=3→Victoire O2
    Groupe 2 (Handicap asiatique) : T=7→O1, T=8→O2 (avec P=handicap)
    Groupe 8 (Handicap européen) : T=4→O1(-1), T=5→O1(+1), T=6→O2(0)
    Groupe 17 (Over/Under) : T=9→Over, T=10→Under (avec P=seuil)
    Groupe 19 (Pair/Impair) : T=180→Pair, T=181→Impair
    Groupe 62 (Corners) : T=14→Over corners, T=13→Under corners

    CHAMPS CONTEXTUELS :
    ===================
    - O1, O2 : Noms des équipes
    - TN/TNS : Période ("Mi-temps", "Match entier", etc.)
    - P : Paramètre (handicap, seuil, etc.)
    - G : Groupe du marché
    - T : Type de pari dans le groupe
    - C : Cote
    """

    # Suffixe de contexte
    contexte_suffix = {
        "première_mi_temps": " (1ère mi-temps)",
        "deuxième_mi_temps": " (2ème mi-temps)",
        "mi_temps": " (mi-temps)",
        "match_complet": ""
    }.get(contexte, "")

    # Groupe 1 - Résultat 1X2
    if groupe == 1:
        if type_pari == 1:
            return f"Victoire {team1} (O1){contexte_suffix}"
        elif type_pari == 2:
            return f"Match nul{contexte_suffix}"
        elif type_pari == 3:
            return f"Victoire {team2} (O2){contexte_suffix}"
        return f"1X2{contexte_suffix}"

    # Groupe 2 - Handicap asiatique (MAPPING OFFICIEL)
    if groupe == 2:
        if param is not None:
            if type_pari == 7:  # T=7 → Pari sur Équipe 1 (O1)
                return f"Handicap asiatique {team1} ({param:+g}) - Pari sur O1{contexte_suffix}"
            elif type_pari == 8:  # T=8 → Pari sur Équipe 2 (O2)
                return f"Handicap asiatique {team2} ({param:+g}) - Pari sur O2{contexte_suffix}"
            else:
                return f"Handicap asiatique ({param:+g}) - Type T{type_pari}{contexte_suffix}"
        return f"Handicap asiatique{contexte_suffix}"

    # Groupe 8 - Handicap européen (MAPPING CANONIQUE)
    if groupe == 8:
        if type_pari == 4:  # T=4 → Victoire Équipe 1 avec handicap -1
            return f"Handicap européen {team1} (-1) - {team1} doit gagner par 2+ buts{contexte_suffix}"
        elif type_pari == 5:  # T=5 → Victoire Équipe 1 avec +1
            return f"Handicap européen {team1} (+1) - {team1} gagne ou nul{contexte_suffix}"
        elif type_pari == 6:  # T=6 → Victoire Équipe 2 avec handicap 0
            return f"Handicap européen {team2} (0) - {team2} gagne ou nul{contexte_suffix}"
        else:
            return f"Handicap européen - Type T{type_pari}{contexte_suffix}"

    # Groupe 17 - Over/Under (MAPPING OFFICIEL)
    if groupe == 17:
        if param is not None:
            seuil = abs(float(param))
            total_text = "TOTAL du match" if contexte == "match_complet" else f"TOTAL {contexte.replace('_', ' ')}"
            if type_pari == 9:  # T=9 → Over (Plus de) - TOTAL
                return f"Plus de {seuil} buts ({total_text})"
            elif type_pari == 10:  # T=10 → Under (Moins de) - TOTAL
                return f"Moins de {seuil} buts ({total_text})"
            else:
                return f"Total {seuil} buts - Type T{type_pari}{contexte_suffix}"
        return f"Over/Under (TOTAL){contexte_suffix}"

    # Groupe 62 - Corners (MAPPING CANONIQUE)
    if groupe == 62:
        if param is not None:
            seuil = abs(float(param))
            if type_pari == 14:  # T=14 → Plus de X corners
                return f"Plus de {seuil} corners{contexte_suffix}"
            elif type_pari == 13:  # T=13 → Moins de X corners
                return f"Moins de {seuil} corners{contexte_suffix}"
            else:
                return f"Total {seuil} corners - T{type_pari}{contexte_suffix}"
        return f"Total corners{contexte_suffix}"

    # Autres groupes Over/Under possibles
    if groupe in [5, 12]:
        if param is not None:
            seuil = abs(float(param))
            if type_pari == 9:
                return f"Plus de {seuil} buts (TOTAL du match)"
            elif type_pari == 10:
                return f"Moins de {seuil} buts (TOTAL du match)"
            else:
                return f"Total {seuil} buts - G{groupe} T{type_pari}"
        return "Plus/Moins de buts"
    # Double chance - Groupe 3
    if groupe == 3:
        if type_pari == 1:
            return f"Double chance: {team1} ou Match nul"
        elif type_pari == 2:
            return f"Double chance: {team2} ou Match nul"
        elif type_pari == 3:
            return f"Double chance: {team1} ou {team2}"
        return "Double chance"

    # Score exact - Groupe 15
    if groupe == 15:
        if param is not None:
            return f"Score exact {param} ({team1} vs {team2})"
        return f"Score exact ({team1} vs {team2})"

    # Groupe 19 - Pair/Impair (MAPPING OFFICIEL)
    if groupe == 19:
        if type_pari == 180:  # T=180 → Total de buts pair
            return "Total de buts PAIR (0, 2, 4, 6...)"
        elif type_pari == 181:  # T=181 → Total de buts impair
            return "Total de buts IMPAIR (1, 3, 5, 7...)"
        elif type_pari == 1:  # Fallback pour ancienne logique
            return "Les deux équipes marquent: OUI"
        elif type_pari == 2:  # Fallback pour ancienne logique
            return "Les deux équipes marquent: NON"
        else:
            return f"Pair/Impair - Type T{type_pari}"

    # Nombre de buts par équipe - Groupes spécifiques
    if groupe in [20, 21, 22]:
        if param is not None:
            seuil = abs(float(param))
            if type_pari == 1:
                return f"Plus de {seuil} buts pour {team1}"
            elif type_pari == 2:
                return f"Moins de {seuil} buts pour {team1}"
        return f"Buts marqués par {team1}"

    if groupe in [23, 24, 25]:
        if param is not None:
            seuil = abs(float(param))
            if type_pari == 1:
                return f"Plus de {seuil} buts pour {team2}"
            elif type_pari == 2:
                return f"Moins de {seuil} buts pour {team2}"
        return f"Buts marqués par {team2}"

    # Mi-temps/Fin de match - Groupe 4
    if groupe == 4:
        if type_pari == 1:
            return f"Mi-temps: {team1} / Fin: {team1}"
        elif type_pari == 2:
            return f"Mi-temps: {team1} / Fin: Match nul"
        elif type_pari == 3:
            return f"Mi-temps: {team1} / Fin: {team2}"
        elif type_pari == 4:
            return f"Mi-temps: Match nul / Fin: {team1}"
        elif type_pari == 5:
            return f"Mi-temps: Match nul / Fin: Match nul"
        elif type_pari == 6:
            return f"Mi-temps: Match nul / Fin: {team2}"
        elif type_pari == 7:
            return f"Mi-temps: {team2} / Fin: {team1}"
        elif type_pari == 8:
            return f"Mi-temps: {team2} / Fin: Match nul"
        elif type_pari == 9:
            return f"Mi-temps: {team2} / Fin: {team2}"
        return "Mi-temps/Fin de match"

    # Fallback avec informations de debug
    return f"Pari G{groupe}-T{type_pari}" + (f"-P{param}" if param is not None else "")

@app.route('/api/match/<int:match_id>/patterno-explain', methods=['POST'])
def api_patterno_match_explain(match_id):
    user = get_current_user()
    if not user or not user.is_active:
        return jsonify(success=False, error="Connectez-vous pour demander une explication."), 401
    access = prediction_access_for(user, str(match_id))
    if access not in ("unlimited", "same_trial", "same_credit"):
        return jsonify(success=False,
                       error="Consultez d’abord la prédiction de ce match pour demander son explication."), 403
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = {}
    question = str(payload.get("question") or "").strip()
    if len(question) > 600:
        return jsonify(success=False, error="La question ne doit pas dépasser 600 caractères."), 400
    try:
        matches, _stale, _updated_at, _source = fetch_live_matches(with_metadata=True)
        match = next((item for item in matches if str(item.get("I")) == str(match_id)), None)
        if not match:
            return jsonify(success=False, error="Ce match n’est plus disponible dans le flux."), 404
        explanation = explain_patterno(match.get("O1", ""), match.get("O2", ""), question)
        return jsonify(success=True, explanation=explanation)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400
    except Exception as exc:
        app.logger.warning("Échec de l'explication Patterno pour le match %s: %s", match_id, exc)
        return jsonify(success=False,
                       error="L’explication Patterno est momentanément indisponible. Réessayez plus tard."), 503


@app.route('/match/<int:match_id>', methods=['GET', 'POST'])
@limiter.limit("30 per minute")
def match_details(match_id):
    # Les détails du match sont consultables sans abonnement aux prédictions.
    route_match_id = str(match_id)
    try:
        matches, feed_is_stale, feed_updated_at, feed_source = fetch_live_matches(with_metadata=True)
        match = next((m for m in matches if str(m.get("I")) == str(match_id)), None)
        if not match:
            return f"Aucun match trouvé pour l'identifiant {match_id}"
        # Infos principales
        team1 = match.get("O1", "–")
        team2 = match.get("O2", "–")
        logo_assets = _match_logo_assets(match)
        team1_initial = str(team1 or "?").strip()[:1].upper() or "?"
        team2_initial = str(team2 or "?").strip()[:1].upper() or "?"
        league = _match_competition(match)
        sport = detect_sport(league)
        team1_logo_html = _render_feed_logo(logo_assets["team1_logo"], team1, team1_initial, "team-logo", logo_assets["team1_logo_fallback"])
        team2_logo_html = _render_feed_logo(logo_assets["team2_logo"], team2, team2_initial, "team-logo", logo_assets["team2_logo_fallback"])
        league_logo_html = _render_feed_logo(logo_assets["league_logo"], league, class_name="competition-logo")
        sport_logo_html = _render_feed_logo(logo_assets["sport_logo"], sport, class_name="competition-logo")
        # Scores (structure corrigée) — un score absent reste inconnu.
        score1, score2 = _feed_scoreboard(match)
        score_text = "– : –" if score1 is None or score2 is None else f"{score1} : {score2}"

        # EXTRACTION DU TEMPS DE JEU (MINUTE)
        minute = 0
        sc = match.get("SC", {})
        if not isinstance(sc, dict):
            sc = {}

        # Récupération du temps (TS = timestamp en secondes)
        if "TS" in sc and isinstance(sc["TS"], int):
            minute = sc["TS"] // 60
        elif "T" in match and isinstance(match["T"], int):
            minute = match["T"]

        # S'assurer que minute est un entier valide
        try:
            minute = int(minute) if minute is not None else 0
        except (ValueError, TypeError):
            minute = 0

        # 🎮 CALCUL DU STATUT DU MATCH : la fin vient du flux, jamais du temps.
        finished_by_feed = bool(feed_rules.finish_evidence(match))
        started_by_feed = feed_rules.is_started(match)
        if finished_by_feed:
            statut_match = "TERMINÉ"
        elif started_by_feed:
            statut_match = "EN COURS"
        else:
            statut_match = "PAS DÉBUTÉ"

        # 🎮 CALCUL DES HEURES POUR MATCH FIFA (HEURE DÉBUT FIXE)
        from datetime import datetime as datetime_class, timedelta as timedelta_class
        import os
        import json

        # Heure actuelle
        maintenant = datetime_class.now()

        # 🎮 DURÉES RÉELLES FIFA (CORRECTES)
        # Détecter le type de match (normal ou penalty)
        is_penalty_match = "penalty" in league.lower() or "pen" in league.lower() or "shootout" in league.lower()

        if is_penalty_match:
            # Match FIFA penalty : 1.5 minutes réelles
            duree_totale_minutes_reelles = 1.5
            ratio_temps = 1.5 / 90  # 90 minutes FIFA = 1.5 minutes réelles
        else:
            # Match FIFA normal : 7 minutes réelles
            duree_totale_minutes_reelles = 7
            ratio_temps = 7 / 90  # 90 minutes FIFA = 7 minutes réelles

        # 🕐 SYSTÈME D'HEURE DE DÉBUT FIXE
        # Créer un ID unique pour ce match
        match_key = f"{team1}_{team2}_{league}".replace(" ", "_")
        heures_matches_file = "heures_matches.json"

        # Charger les heures de début sauvegardées
        heures_matches = {}
        if os.path.exists(heures_matches_file):
            try:
                with open(heures_matches_file, 'r') as f:
                    heures_matches = json.load(f)
            except:
                heures_matches = {}

        # Calculer les minutes réelles écoulées
        minutes_reelles_ecoulees = minute * ratio_temps

        # Déterminer l'heure de début
        if match_key in heures_matches and minute > 0:
            # Utiliser l'heure de début sauvegardée
            heure_debut = datetime_class.fromisoformat(heures_matches[match_key])
        elif minute > 0:
            # Première fois qu'on voit ce match en cours - calculer et sauvegarder
            heure_debut = maintenant - timedelta_class(minutes=minutes_reelles_ecoulees)
            heures_matches[match_key] = heure_debut.isoformat()
            # Sauvegarder
            try:
                with open(heures_matches_file, 'w') as f:
                    json.dump(heures_matches, f)
            except:
                pass
        else:
            # Match pas encore commencé
            heure_debut = maintenant + timedelta_class(seconds=30)
            # Ne pas sauvegarder car le match n'a pas commencé

        # Calculer l'heure de fin
        heure_fin = heure_debut + timedelta_class(minutes=duree_totale_minutes_reelles)

        # Calculer la durée écoulée et restante
        if minute > 0:
            # Recalculer les minutes réelles basées sur l'heure de début fixe
            temps_ecoule_reel = maintenant - heure_debut
            minutes_reelles_ecoulees_actuelles = temps_ecoule_reel.total_seconds() / 60

            if is_penalty_match:
                duree_match = f"{minute}' FIFA ({minutes_reelles_ecoulees_actuelles:.1f}min / 1.5min)"
            else:
                duree_match = f"{minute}' FIFA ({minutes_reelles_ecoulees_actuelles:.1f}min / 7min)"
        else:
            if is_penalty_match:
                duree_match = f"0' FIFA (0min / 1.5min)"
            else:
                duree_match = f"0' FIFA (0min / 7min)"

        # Formatage des heures pour l'affichage
        heure_debut = heure_debut.strftime("%H:%M:%S")
        heure_fin = heure_fin.strftime("%H:%M:%S")

        # Ajustement si le match est terminé
        if finished_by_feed:
            if is_penalty_match:
                duree_match = "TERMINÉ (1.5min)"
            else:
                duree_match = "TERMINÉ (7min)"
            heure_fin = maintenant.strftime("%H:%M:%S")

            # Nettoyer l'entrée du match terminé
            if match_key in heures_matches:
                del heures_matches[match_key]
                try:
                    with open(heures_matches_file, 'w') as f:
                        json.dump(heures_matches, f)
                except:
                    pass
        # Statistiques avancées (structure corrigée)
        stats = []
        sc = match.get("SC", {})

        # Essayer différentes structures pour les statistiques
        if "ST" in sc:
            st = sc["ST"]
            if isinstance(st, list) and len(st) > 0:
                if isinstance(st[0], dict) and "Value" in st[0]:
                    stat_values = st[0]["Value"]
                    if isinstance(stat_values, list):
                        for stat in stat_values:
                            if not isinstance(stat, dict):
                                continue
                            nom = stat.get("N", "Statistique")
                            s1 = stat.get("S1", "0")
                            s2 = stat.get("S2", "0")
                            stats.append({"nom": nom, "s1": s1, "s2": s2})
                elif isinstance(st[0], dict):
                    # Structure alternative
                    for key, value in st[0].items():
                        if isinstance(value, dict) and "S1" in value and "S2" in value:
                            stats.append({"nom": key, "s1": value["S1"], "s2": value["S2"]})

        # Si pas de statistiques, ajouter des stats basiques
        if not stats:
            stats = [
                {"nom": "Score", "s1": "–" if score1 is None else str(score1), "s2": "–" if score2 is None else str(score2)},
                {"nom": "Statut", "s1": "–", "s2": "–"}
            ]
        # Explication prédiction (simple)
        explication = "La prédiction est basée sur les cotes et les statistiques principales (tirs, possession, etc.)."  # Peut être enrichi
        # Prédiction 1X2
        odds_data = []
        for o in match.get("E", []):
            if o.get("G") == 1 and o.get("T") in [1, 2, 3] and o.get("C") is not None:
                odds_data.append({
                    "type": {1: "1", 2: "X", 3: "2"}.get(o.get("T")),
                    "cote": o.get("C")
                })
        if not odds_data:
            for ae in match.get("AE", []):
                if ae.get("G") == 1:
                    for o in ae.get("ME", []):
                        if o.get("T") in [1, 2, 3] and o.get("C") is not None:
                            odds_data.append({
                                "type": {1: "1", 2: "X", 3: "2"}.get(o.get("T")),
                                "cote": o.get("C")
                            })
        # Une confirmation explicite est requise avant toute nouvelle consommation.
        current_user = get_current_user()
        prediction_access = prediction_access_for(current_user, route_match_id)
        reusable_access = prediction_access in ("unlimited", "same_trial", "same_credit")
        chargeable_access = prediction_access in ("trial", "credit")
        confirmation_token = session.get('prediction_confirmation_token')
        if request.method == 'POST' and chargeable_access:
            if not confirmation_token or request.form.get('confirmation_token') != confirmation_token:
                prediction_section_html = (
                    '<section style="margin:20px 0;padding:18px;border-radius:12px;'
                    'background:#fff7ed;color:#7c2d12;text-align:center">'
                    '<h3>Confirmation expirée</h3><p>La prédiction n’a pas été consultée ni débitée. '
                    '<a href="' + url_for('match_details', match_id=int(route_match_id)) + '">Réessayez</a>.</p></section>'
                )
            else:
                session.pop('prediction_confirmation_token', None)
                prediction_analysis = analyze_match(match, include_history_context=True)
                prediction_analysis.setdefault("provenance", {})["feed"] = {
                    "source": feed_source, "stale": bool(feed_is_stale),
                    "updated_at": feed_updated_at.isoformat() if feed_updated_at else None,
                }
                consensus_available = prediction_analysis.get("has_consensus", False)
                rendered_prediction = render_match_section(prediction_analysis, team1, team2, route_match_id)
                charged = True
                if consensus_available and prediction_access == "trial":
                    charged = record_free_prediction(current_user, route_match_id)
                elif consensus_available and prediction_access == "credit":
                    charged = consume_prediction_credit(current_user, route_match_id)
                if consensus_available and charged:
                    record_prediction_consultations(current_user.id, [route_match_id])
                if not consensus_available:
                    prediction_section_html = (
                        '<section style="margin:20px 0;padding:18px;border-radius:12px;'
                        'background:#fff7ed;color:#7c2d12;text-align:center">'
                        '<h3>Consensus IA indisponible</h3><p>Les moteurs ne sont pas encore d’accord. '
                        'Aucun crédit n’a été utilisé.</p>'
                        '<a href="' + url_for('match_details', match_id=int(route_match_id)) + '">Réessayer plus tard</a></section>'
                        + rendered_prediction
                    )
                elif not charged:
                    prediction_section_html = prediction_contact_html()
                else:
                    prediction_section_html = rendered_prediction
                    if prediction_access == "trial":
                        prediction_section_html = (
                            '<div style="margin:12px 0;padding:12px 16px;border-radius:10px;'
                            'background:#ecfdf5;color:#166534;font-weight:600">'
                            'Prédiction d’essai utilisée. Pour continuer, choisissez un forfait ci-dessous.'
                            '</div>' + prediction_contact_html() + prediction_section_html
                        )
                    else:
                        prediction_section_html = (
                            f'<div style="margin:12px 0;padding:12px 16px;border-radius:10px;'
                            f'background:#ecfdf5;color:#166534;font-weight:600">'
                            f'1 prédiction utilisée · solde restant : {prediction_credit_balance(current_user.id)}.'
                            f'</div>' + prediction_section_html
                        )
        elif reusable_access:
            prediction_analysis = analyze_match(match, include_history_context=True)
            prediction_analysis.setdefault("provenance", {})["feed"] = {
                "source": feed_source, "stale": bool(feed_is_stale),
                "updated_at": feed_updated_at.isoformat() if feed_updated_at else None,
            }
            prediction_section_html = render_match_section(prediction_analysis, team1, team2, route_match_id)
            if prediction_analysis.get("has_consensus") and current_user:
                record_prediction_consultations(current_user.id, [route_match_id])
        elif chargeable_access:
            confirmation_token = secrets.token_urlsafe(32)
            session['prediction_confirmation_token'] = confirmation_token
            is_trial_charge = prediction_access == 'trial'
            price = 'votre prédiction d’essai gratuite' if is_trial_charge else '1 prédiction de votre solde'
            heading = '🎁 Votre prédiction d’essai gratuite' if is_trial_charge else '🎯 Confirmer la consultation'
            detail = ('Cette prédiction vous est offerte. Confirmez pour l’afficher : '
                      'aucun crédit ni paiement n’est débité.' if is_trial_charge else
                      f'Afficher cette prédiction utilisera {price}. Aucun débit ne sera fait avant votre confirmation.')
            balance_note = (f'<p>Solde actuel : <strong>{prediction_credit_balance(current_user.id)} prédiction(s)</strong>.</p>'
                            if not is_trial_charge else
                            '<p>Votre essai est utilisable une seule fois, sur le match de votre choix.</p>')
            prediction_section_html = (
                '<section style="margin:20px 0;padding:22px;border-radius:14px;'
                'background:#f8fafc;color:#172033;text-align:center;border:1px solid #cbd5e1">'
                f'<h3>{heading}</h3>'
                f'<p>{detail}</p>'
                + balance_note +
                f'<form method="post" action="{url_for("match_details", match_id=int(route_match_id))}">'
                f'<input type="hidden" name="confirmation_token" value="{confirmation_token}">'
                '<button type="submit" style="padding:12px 20px;border:0;border-radius:9px;'
                'background:#a3e635;color:#17200f;font-weight:800;cursor:pointer">'
                'Confirmer et afficher la prédiction</button></form></section>'
            )
        elif prediction_access == "login":
            prediction_section_html = (
                '<section style="margin:20px 0;padding:22px;border-radius:12px;'
                'background:#f1f5f9;color:#172033;text-align:center">'
                '<h3>🎯 Votre prédiction gratuite</h3><p>Connectez-vous ou créez un compte '
                'pour recevoir votre première prédiction gratuite.</p>'
                '<a href="/login">Se connecter</a> · <a href="/register">Créer un compte</a></section>'
            )
        elif prediction_access == "disabled":
            prediction_section_html = '<p>Ce compte est désactivé. Contactez l’administrateur.</p>'
        else:
            prediction_section_html = prediction_contact_html()
        prediction_section_html = f'<div class="detail-prediction" id="prediction-zone">{prediction_section_html}</div>'
        # --- Paris alternatifs ---
        paris_alternatifs = []
        # 1. E (marchés principaux et alternatifs)
        for o in match.get("E", []):
            if o.get("C") is not None:
                type_pari = o.get("T")
                groupe = o.get("G")
                param = o.get("P") if "P" in o else None
                # Détecter le contexte du match
                contexte = detecter_contexte_pari(match)
                nom_traduit = traduire_pari_type_groupe(type_pari, groupe, param, team1, team2, contexte)
                valeur = param if param is not None else ""
                cote = o.get("C")

                # Debug info pour mieux comprendre les types
                debug_info = ""
                if groupe in [8, 17, 62, 5, 12]:  # Groupes Over/Under
                    debug_info = f" [G{groupe}-T{type_pari}-P{param}]"

                paris_alternatifs.append({
                    "nom": nom_traduit + debug_info,
                    "valeur": valeur,
                    "cote": cote,
                    "raw_data": {"G": groupe, "T": type_pari, "P": param}  # Pour debug
                })
        # 2. AE (marchés alternatifs étendus)
        for ae in match.get("AE", []):
            if isinstance(ae, dict):
                for o in ae.get("ME", []) if isinstance(ae.get("ME"), list) else []:
                    if isinstance(o, dict) and o.get("C") is not None:
                        type_pari = o.get("T")
                        groupe = o.get("G", ae.get("G"))
                        param = o.get("P") if "P" in o else None
                        # Détecter le contexte du match
                        contexte = detecter_contexte_pari(match)
                        nom_traduit = traduire_pari_type_groupe(type_pari, groupe, param, team1, team2, contexte)
                        valeur = param if param is not None else ""
                        cote = o.get("C")

                        # Debug info pour mieux comprendre les types
                        debug_info = ""
                        if groupe in [8, 17, 62, 5, 12]:  # Groupes Over/Under
                            debug_info = f" [G{groupe}-T{type_pari}-P{param}]"

                        paris_alternatifs.append({
                            "nom": nom_traduit + debug_info,
                            "valeur": valeur,
                            "cote": cote,
                            "raw_data": {"G": groupe, "T": type_pari, "P": param}  # Pour debug
                        })
        # Conserver toutes les cotes reçues : la page détail et son export doivent
        # refléter les marchés complets du flux, y compris Pair/Impair et 1X2.
        unique_odds = {}
        for pari in paris_alternatifs:
            raw = pari.get("raw_data", {})
            key = (raw.get("G"), raw.get("T"), str(raw.get("P")), str(pari.get("cote")))
            unique_odds[key] = pari
        paris_alternatifs = list(unique_odds.values())

        # DEBUG : Afficher les vrais paris extraits de l'API
        debug_vrais_paris = f"🔍 DEBUG - VRAIS PARIS EXTRAITS DE L'API ({len(paris_alternatifs)} paris) :<br>"
        for i, pari in enumerate(paris_alternatifs[:10]):  # Afficher les 10 premiers
            debug_vrais_paris += f"• {pari['nom']} | Cote: {pari['cote']} | Raw: G{pari['raw_data']['G']}-T{pari['raw_data']['T']}-P{pari['raw_data'].get('P', 'N/A')}<br>"
        paris_alternatifs_filtres = paris_alternatifs

        # 🎯 TRANSFORMATION COMPLÈTE - TOUS LES BOTS SPÉCIALISÉS PARIS ALTERNATIFS UNIQUEMENT
        print(f"🎲 ACTIVATION DE TOUS LES BOTS POUR PARIS ALTERNATIFS UNIQUEMENT")
        print(f"📊 {len(paris_alternatifs_filtres)} paris alternatifs détectés de l'API")

        # 💰 FILTRAGE DES COTES ENTRE 1.399 ET 3.0
        paris_cotes_valides = []
        if 'paris_alternatifs_filtres' in locals() and isinstance(paris_alternatifs_filtres, list):
            for p in paris_alternatifs_filtres:
                try:
                    cote = float(p.get('cote', 0))
                    if 1.399 <= cote <= 3.0:
                        paris_cotes_valides.append(p)
                except:
                    continue

        print(f"💰 {len(paris_cotes_valides)} paris avec cotes valides (1.399-3.0)")

        # 🌐 BOTS DÉSACTIVÉS - PRÊT POUR API EXTERNE
        bot_unifie = {'decision': 'API EXTERNE', 'confiance': 0}
        bot_ia = {'decision': 'API EXTERNE', 'confiance': 0}
        bot_probabilites = {'decision': 'API EXTERNE', 'confiance': 0}
        bot_value = {'opportunities': [], 'decision': 'API EXTERNE'}
        bot_stats = {'decision': 'API EXTERNE', 'confiance': 0}

        # 🎯 MAÎTRE DES PRONOSTICS - DÉCISION FINALE (API EXTERNE)
        decision_maitre = {
            'decision_finale': {
                'action': 'EN ATTENTE API EXTERNE',
                'source': 'API_EXTERN',
                'status': 'PENDING_CONFIGURATION'
            }
        }

        # 🔄 COMPATIBILITÉ AVEC L'ANCIEN SYSTÈME (API EXTERNE)
        prediction_alt = {'decision': 'API EXTERNE', 'confiance': 0}
        value_bets = []
        evolution_cotes = {'evolution': 'API EXTERNE', 'tendance': 'PENDING'}
        ia_analyse = {'bot_name': 'API EXTERNE', 'confiance_globale': 0}

        # 🌐 PRÉDICTIONS VIA API EXTERNE (mode activé)
        if PREDICTION_APIS_AVAILABLE:
            try:
                apis = PredictionAPIs()
                
                # Préparer les données de cotes pour les APIs
                odds_data = []
                if 'paris_cotes_valides' in locals() and isinstance(paris_cotes_valides, list):
                    for p in paris_cotes_valides:
                        if isinstance(p, dict):
                            odds_data.append({
                                'T': 1,  # 1X2
                                'C': p.get('cote', 0)
                            })
                
                # Récupérer toutes les prédictions
                predictions = apis.get_all_predictions(team1, team2, league, odds_data)
                
                if predictions:
                    # Créer le consensus
                    consensus = apis.create_consensus(predictions)
                    
                    # Filtrer par cote minimum (>= 1.5)
                    filtered_consensus = apis.filter_by_min_odds(consensus)
                    
                    if filtered_consensus:
                        # Construire la prédiction finale
                        prediction_quantique = {
                            'prediction_finale': {
                                'resultat': f"Consensus {filtered_consensus['1x2']['winner']}",
                                'score': filtered_consensus['overall_confidence'] * 100,
                                'confiance': filtered_consensus['overall_confidence'] * 100,
                                'niveau': '✅ CONSENSUS API EXTERNE',
                                'recommandation': f"PARIS SUR {filtered_consensus['1x2']['winner']}",
                                'meilleur_pari': {
                                    'pari': f"1X2: {filtered_consensus['1x2']['winner']}",
                                    'type': 'CONSENSUS_1X2',
                                    'confiance': filtered_consensus['overall_confidence'] * 100
                                }
                            },
                            'facteurs_quantiques': {
                                'source': 'CONSENSUS_API',
                                'status': 'ACTIVE',
                                'providers': filtered_consensus['providers'],
                                'providers_count': filtered_consensus['providers_count']
                            }
                        }
                        
                        rapport_alliance = {
                            'prediction_alliance': f"CONSENSUS {filtered_consensus['1x2']['winner']}",
                            'score_alliance': filtered_consensus['overall_confidence'] * 100,
                            'niveau_alliance': '✅ CONSENSUS FORTE' if filtered_consensus['overall_confidence'] > 0.6 else '⚠️ CONSENSUS MODÉRÉ',
                            'recommandation': f"PARIS SUR {filtered_consensus['1x2']['winner']}",
                            'systeme_dominant': 'Consensus API',
                            'convergence': '✅ CONSENSUS ÉTABLI',
                            'details_systemes': {
                                '1x2': filtered_consensus['1x2'],
                                'totals': filtered_consensus['totals'],
                                'btts': filtered_consensus['btts'],
                                'correct_score': filtered_consensus['correct_score']
                            },
                            'meta': {
                                'systemes_actifs': filtered_consensus['providers_count'],
                                'methode': 'CONSENSUS_API',
                                'version': 'CONSENSUS-2024'
                            }
                        }
                        
                        print(f"[API EXTERNE] Consensus établi avec {filtered_consensus['providers_count']} providers")
                    else:
                        # Pas de consensus valide (cotes < 1.5)
                        prediction_quantique = {
                            'prediction_finale': {
                                'resultat': '⚠️ PAS DE VALIDITÉ (COTES < 1.5)',
                                'score': 0,
                                'confiance': 0,
                                'niveau': '⚠️ COTES INSUFFISANTES',
                                'recommandation': 'ATTENDEZ DES COTES >= 1.5',
                                'meilleur_pari': {
                                    'pari': 'En attente',
                                    'type': 'NO_VALUE',
                                    'confiance': 0
                                }
                            },
                            'facteurs_quantiques': {
                                'source': 'CONSENSUS_API',
                                'status': 'NO_VALUE'
                            }
                        }
                        
                        rapport_alliance = {
                            'prediction_alliance': 'PAS DE VALIDITÉ',
                            'score_alliance': 0,
                            'niveau_alliance': '⚠️ COTES INSUFFISANTES',
                            'recommandation': 'ATTENDEZ DES COTES >= 1.5',
                            'systeme_dominant': 'Aucun',
                            'convergence': '❌ PAS DE CONSENSUS',
                            'details_systemes': {},
                            'meta': {
                                'systemes_actifs': 0,
                                'methode': 'CONSENSUS_API',
                                'version': 'CONSENSUS-2024'
                            }
                        }
                else:
                    # Erreur lors de l'appel aux APIs
                    prediction_quantique = {
                        'prediction_finale': {
                            'resultat': '❌ ERREUR API',
                            'score': 0,
                            'confiance': 0,
                            'niveau': '❌ ERREUR',
                            'recommandation': 'VÉRIFIEZ LES APIS',
                            'meilleur_pari': {
                                'pari': 'Erreur',
                                'type': 'ERROR',
                                'confiance': 0
                            }
                        },
                        'facteurs_quantiques': {
                            'source': 'CONSENSUS_API',
                            'status': 'ERROR'
                        }
                    }
                    
                    rapport_alliance = {
                        'prediction_alliance': 'ERREUR API',
                        'score_alliance': 0,
                        'niveau_alliance': '❌ ERREUR',
                        'recommandation': 'VÉRIFIEZ LES APIS',
                        'systeme_dominant': 'Aucun',
                        'convergence': '❌ ERREUR',
                        'details_systemes': {},
                        'meta': {
                            'systemes_actifs': 0,
                            'methode': 'CONSENSUS_API',
                            'version': 'CONSENSUS-2024'
                        }
                    }
            except Exception as e:
                print(f"[ERREUR] lors de l'appel aux APIs: {e}")
                prediction_quantique = {
                    'prediction_finale': {
                        'resultat': '❌ ERREUR SYSTÈME',
                        'score': 0,
                        'confiance': 0,
                        'niveau': '❌ ERREUR',
                        'recommandation': 'ERREUR TECHNIQUE',
                        'meilleur_pari': {
                            'pari': 'Erreur',
                            'type': 'ERROR',
                            'confiance': 0
                        }
                    },
                    'facteurs_quantiques': {
                        'source': 'CONSENSUS_API',
                        'status': 'SYSTEM_ERROR'
                    }
                }
                
                rapport_alliance = {
                    'prediction_alliance': 'ERREUR SYSTÈME',
                    'score_alliance': 0,
                    'niveau_alliance': '❌ ERREUR',
                    'recommandation': 'ERREUR TECHNIQUE',
                    'systeme_dominant': 'Aucun',
                    'convergence': '❌ ERREUR',
                    'details_systemes': {},
                    'meta': {
                        'systemes_actifs': 0,
                        'methode': 'CONSENSUS_API',
                        'version': 'CONSENSUS-2024'
                    }
                }
        else:
            # Module non disponible
            prediction_quantique = {
                'prediction_finale': {
                    'resultat': '⚠️ MODULE API NON DISPONIBLE',
                    'score': 0,
                    'confiance': 0,
                    'niveau': '⚠️ MODULE MANQUANT',
                    'recommandation': 'MOTEUR HISTORIQUE RETIRÉ',
                    'meilleur_pari': {
                        'pari': 'Module absent',
                        'type': 'MODULE_MISSING',
                        'confiance': 0
                    }
                },
                'facteurs_quantiques': {
                    'source': 'CONSENSUS_API',
                    'status': 'MODULE_MISSING'
                }
            }
            
            rapport_alliance = {
                'prediction_alliance': 'MODULE NON DISPONIBLE',
                'score_alliance': 0,
                'niveau_alliance': '⚠️ MODULE MANQUANT',
                'recommandation': 'MOTEUR HISTORIQUE RETIRÉ',
                'systeme_dominant': 'Aucun',
                'convergence': '❌ MODULE MANQUANT',
                'details_systemes': {},
                'meta': {
                    'systemes_actifs': 0,
                    'methode': 'CONSENSUS_API',
                    'version': 'CONSENSUS-2024'
                }
            }

        # HTML pour les value bets avec calculateur de mise
        value_bets_html = ""
        if value_bets:
            value_bets_html = "<div class='value-bet-section'><h3>🎲 OPPORTUNITÉS DÉTECTÉES (VALUE BETTING)</h3>"
            for vb in value_bets:
                # Adaptation pour la nouvelle structure des bots
                if isinstance(vb, dict):
                    # Nouvelle structure des bots alternatifs
                    if 'nom' in vb:
                        nom_pari = vb['nom']
                        cote_pari = vb.get('cote', 0)
                        confiance = vb.get('confiance', 50)
                        value_score = vb.get('value', 10)

                        # Calcul des probabilités
                        prob_bookmaker = (1 / float(cote_pari)) * 100 if cote_pari > 0 else 50
                        prob_reelle = min(confiance + 10, 95)  # Estimation basée sur la confiance

                        # Calculer la mise optimale (bankroll par défaut: 1000€)
                        bankroll_defaut = 1000
                        kelly = calculer_mise_optimale_kelly(bankroll_defaut, prob_reelle, float(cote_pari))

                        value_bets_html += f"""
                        <div class='value-bet-item'>
                            <div style='display: flex; justify-content: space-between; align-items: center;'>
                                <div>
                                    <strong>{nom_pari}</strong><br>
                                    <small>Cote: {cote_pari} | Prob. Bookmaker: {prob_bookmaker:.1f}% | Notre Estimation: {prob_reelle:.1f}%</small>
                                </div>
                                <div class='value-percentage'>+{value_score:.1f}%</div>
                            </div>
                            <div style='margin-top: 10px; padding: 8px; background: rgba(255,255,255,0.2); border-radius: 4px;'>
                                🎯 <strong>OPPORTUNITÉ VALUE</strong> - Valeur positive détectée !<br>
                                💰 <strong>Mise optimale (Kelly):</strong> {kelly['mise_recommandee']}€ ({kelly['pourcentage_bankroll']}% du bankroll) - {kelly['recommandation']}
                            </div>
                        </div>"""
                    # Ancienne structure (compatibilité)
                    elif 'pari' in vb:
                        pari = vb['pari']

                        # Calculer la mise optimale (bankroll par défaut: 1000€)
                        bankroll_defaut = 1000
                        kelly = calculer_mise_optimale_kelly(bankroll_defaut, vb['prob_reelle'], vb['cote'])

                        value_bets_html += f"""
                        <div class='value-bet-item'>
                            <div style='display: flex; justify-content: space-between; align-items: center;'>
                                <div>
                                    <strong>{pari['nom']}</strong><br>
                                    <small>Cote: {vb['cote']} | Prob. Bookmaker: {vb['prob_bookmaker']:.1f}% | Notre Estimation: {vb['prob_reelle']:.1f}%</small>
                                </div>
                                <div class='value-percentage'>+{vb['valeur']:.1f}%</div>
                            </div>
                            <div style='margin-top: 10px; padding: 8px; background: rgba(255,255,255,0.2); border-radius: 4px;'>
                                🎯 <strong>{vb['recommandation']}</strong> - Valeur positive détectée !<br>
                                💰 <strong>Mise optimale (Kelly):</strong> {kelly['mise_recommandee']}€ ({kelly['pourcentage_bankroll']}% du bankroll) - {kelly['recommandation']}
                            </div>
                        </div>"""
            value_bets_html += "</div>"
        else:
            value_bets_html = "<div style='background: #f39c12; color: white; padding: 15px; border-radius: 8px; margin: 20px 0;'>⚠️ Aucune opportunité de value betting détectée pour le moment</div>"

        # HTML pour l'évolution des cotes
        evolution_html = "<div style='background: #34495e; color: white; padding: 20px; border-radius: 12px; margin: 20px 0;'>"
        evolution_html += "<h3>📈 ÉVOLUTION DES COTES TEMPS RÉEL</h3>"
        evolutions = evolution_cotes if isinstance(evolution_cotes, list) else []
        for evo in evolutions:
            if not isinstance(evo, dict):
                continue
            evolution_html += f"""
            <div style='background: rgba(255,255,255,0.1); margin: 10px 0; padding: 15px; border-radius: 8px;'>
                <strong>{evo['pari']}</strong><br>
                <span style='font-size: 18px;'>{evo['cote_precedente']} → {evo['cote_actuelle']} ({evo['variation']:+.1f}%)</span>
                <span style='margin-left: 15px; font-weight: bold;'>{evo['tendance']}</span>
            </div>"""
        evolution_html += "</div>"

        # HTML pour l'IA multi-facteurs
        ia_html = f"""
        <div style='background: linear-gradient(135deg, #e74c3c 0%, #c0392b 100%); color: white; padding: 20px; border-radius: 12px; margin: 20px 0;'>
            <h3>🤖 IA PRÉDICTIVE MULTI-FACTEURS</h3>
            <div style='display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-top: 15px;'>
                <div>
                    <div style='font-size: 36px; font-weight: bold; text-align: center;'>{ia_analyse.get('confiance_globale', 50)}/100</div>
                    <div style='text-align: center; margin-top: 10px;'>
                        <strong>Bot: {ia_analyse.get('bot_name', 'IA Multi')}</strong><br>
                        <span style='background: rgba(255,255,255,0.2); padding: 5px 10px; border-radius: 15px; font-size: 14px;'>
                            {ia_analyse.get('specialite', 'Analyse IA')}
                        </span>
                    </div>
                </div>
                <div>
                    <div style='margin-bottom: 8px;'>🎲 Paris Analysés: {len(ia_analyse.get('paris_recommandes', []))}</div>
                    <div style='margin-bottom: 8px;'>💰 Confiance Globale: {ia_analyse.get('confiance_globale', 50)}%</div>
                    <div style='margin-bottom: 8px;'>🎯 Spécialité: {ia_analyse.get('specialite', 'IA Multi')}</div>
                    <div style='margin-bottom: 8px;'>🤖 Bot: {ia_analyse.get('bot_name', 'IA Alternatifs')}</div>
                </div>
            </div>
        </div>"""

        # HTML pour le Maître des Pronostics
        maitre_html = ""
        if 'decision_finale' in decision_maitre and decision_maitre['decision_finale'].get('action') != 'AUCUN_PARI':
            decision_finale = decision_maitre['decision_finale']
            analyse_bots = decision_maitre.get('analyse_bots', {})

            maitre_html = f"""
            <div style='background: linear-gradient(135deg, #ff6b6b 0%, #ee5a24 100%); padding: 25px; border-radius: 15px; margin: 20px 0; color: white; box-shadow: 0 10px 30px rgba(255, 107, 107, 0.3);'>
                <h3 style='margin: 0 0 20px 0; font-size: 20px; text-align: center;'>🎯 MAÎTRE DES PRONOSTICS</h3>
                <div style='display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; margin-bottom: 20px;'>
                    <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 10px;'>
                        <div style='font-size: 48px; font-weight: bold; margin-bottom: 10px;'>{decision_finale.get('confiance_numerique', 0)}%</div>
                        <div style='font-size: 14px; opacity: 0.9;'>CONFIANCE MAÎTRE</div>
                    </div>
                    <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 10px;'>
                        <div style='font-size: 20px; font-weight: bold; margin-bottom: 10px;'>{decision_finale.get('cote', 'N/A')}</div>
                        <div style='font-size: 14px; opacity: 0.9;'>COTE CHOISIE</div>
                    </div>
                    <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 10px;'>
                        <div style='font-size: 18px; font-weight: bold; margin-bottom: 10px;'>{analyse_bots.get('consensus', 'N/A')}</div>
                        <div style='font-size: 14px; opacity: 0.9;'>CONSENSUS BOTS</div>
                    </div>
                </div>
                <div style='background: rgba(0,0,0,0.2); padding: 15px; border-radius: 8px; text-align: center; margin-bottom: 15px;'>
                    <div style='font-size: 16px; font-weight: bold; margin-bottom: 5px;'>{decision_finale.get('pari_choisi', 'Aucun pari')}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>{decision_finale.get('type_pari', '')} | {decision_finale.get('niveau_confiance', '')}</div>
                </div>
                <div style='background: rgba(255,255,255,0.1); padding: 15px; border-radius: 8px; text-align: center;'>
                    <strong>{decision_finale.get('action', '')}</strong>
                </div>
                <div style='margin-top: 15px; font-size: 12px; text-align: center; opacity: 0.8;'>
                    🤖 {analyse_bots.get('nb_bots_consultes', 0)} Bots Consultés | 🤝 {analyse_bots.get('nb_bots_accord', 0)} Bots d'Accord | 🎲 Cotes 1.399-3.0
                </div>
            </div>"""

        # HTML pour le système quantique révolutionnaire
        pred_quantique = prediction_quantique['prediction_finale']
        quantique_html = f"""
        <div style='background: linear-gradient(135deg, #8e44ad 0%, #3498db 50%, #e74c3c 100%); color: white; padding: 25px; border-radius: 15px; margin: 20px 0; box-shadow: 0 10px 30px rgba(0,0,0,0.3);'>
            <h3>🚀 SYSTÈME QUANTIQUE RÉVOLUTIONNAIRE</h3>
            <div style='display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; margin-top: 20px;'>
                <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 10px;'>
                    <div style='font-size: 48px; font-weight: bold; margin-bottom: 10px;'>{pred_quantique['score']}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>SCORE QUANTIQUE</div>
                </div>
                <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 10px;'>
                    <div style='font-size: 48px; font-weight: bold; margin-bottom: 10px;'>{pred_quantique['confiance']}%</div>
                    <div style='font-size: 14px; opacity: 0.9;'>CONFIANCE</div>
                </div>
                <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 10px;'>
                    <div style='font-size: 18px; font-weight: bold; margin-bottom: 10px;'>{pred_quantique['resultat']}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>PRÉDICTION</div>
                </div>
            </div>
            <div style='margin-top: 20px; padding: 15px; background: rgba(0,0,0,0.2); border-radius: 8px; text-align: center;'>
                <strong>{pred_quantique['niveau']}</strong> - {pred_quantique['recommandation']}
            </div>
            <div style='margin-top: 15px; font-size: 12px; text-align: center; opacity: 0.8;'>
                {' '.join([f"🎲 {prediction_quantique['facteurs_quantiques'].get('paris_analyses', 0)} Paris Analysés |",
                          f"💰 {prediction_quantique['facteurs_quantiques'].get('opportunites_detectees', 0)} Opportunités |",
                          f"🎯 {prediction_quantique['facteurs_quantiques'].get('types_paris', 0)} Types Paris"]) if isinstance(prediction_quantique.get('facteurs_quantiques'), dict) else f"🌐 Source: {prediction_quantique['facteurs_quantiques'].get('source', 'API')} | Status: {prediction_quantique['facteurs_quantiques'].get('status', 'UNKNOWN')}"}
            </div>
        </div>"""

        # HTML pour l'Alliance de tous les systèmes
        details_systems = rapport_alliance.get('details_systemes', {})
        
        # Construire les détails HTML
        details_html = ""
        if details_systems.get('1x2'):
            winner_1x2 = details_systems['1x2']['winner']
            conf_1x2 = details_systems['1x2']['confidence']
            details_html += f"<div style='background: rgba(255,255,255,0.1); padding: 15px; border-radius: 10px;'><strong>🎯 1X2:</strong><br>{winner_1x2} ({conf_1x2:.1%})</div>"
        if details_systems.get('totals'):
            winner_totals = details_systems['totals']['winner']
            conf_totals = details_systems['totals']['confidence']
            details_html += f"<div style='background: rgba(255,255,255,0.1); padding: 15px; border-radius: 10px;'><strong>📊 Totals:</strong><br>{winner_totals} ({conf_totals:.1%})</div>"
        if details_systems.get('btts'):
            winner_btts = details_systems['btts']['winner']
            conf_btts = details_systems['btts']['confidence']
            details_html += f"<div style='background: rgba(255,255,255,0.1); padding: 15px; border-radius: 10px;'><strong>⚽ BTTS:</strong><br>{winner_btts} ({conf_btts:.1%})</div>"
        
        systems_actifs = rapport_alliance.get('meta', {}).get('systemes_actifs', 0)
        methode = rapport_alliance.get('meta', {}).get('methode', 'UNKNOWN')
        version = rapport_alliance.get('meta', {}).get('version', 'UNKNOWN')
        
        alliance_html = f"""
        <div style='background: linear-gradient(135deg, #ff6b6b 0%, #4ecdc4 25%, #45b7d1 50%, #96ceb4 75%, #feca57 100%); color: white; padding: 30px; border-radius: 20px; margin: 25px 0; box-shadow: 0 15px 40px rgba(0,0,0,0.4); border: 3px solid #fff;'>
            <h3 style='text-align: center; font-size: 28px; margin-bottom: 25px; text-shadow: 2px 2px 4px rgba(0,0,0,0.5);'>🤝 ALLIANCE DE TOUS LES SYSTÈMES</h3>

            <div style='display: grid; grid-template-columns: 1fr 1fr 1fr 1fr; gap: 20px; margin-bottom: 25px;'>
                <div style='text-align: center; background: rgba(255,255,255,0.15); padding: 20px; border-radius: 15px; backdrop-filter: blur(10px);'>
                    <div style='font-size: 42px; font-weight: bold; margin-bottom: 10px; text-shadow: 1px 1px 2px rgba(0,0,0,0.5);'>{rapport_alliance['score_alliance']}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>SCORE ALLIANCE</div>
                </div>
                <div style='text-align: center; background: rgba(255,255,255,0.15); padding: 20px; border-radius: 15px; backdrop-filter: blur(10px);'>
                    <div style='font-size: 18px; font-weight: bold; margin-bottom: 10px;'>{rapport_alliance['systeme_dominant']}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>SYSTÈME DOMINANT</div>
                </div>
                <div style='text-align: center; background: rgba(255,255,255,0.15); padding: 20px; border-radius: 15px; backdrop-filter: blur(10px);'>
                    <div style='font-size: 18px; font-weight: bold; margin-bottom: 10px;'>{rapport_alliance['convergence']}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>CONVERGENCE</div>
                </div>
                <div style='text-align: center; background: rgba(255,255,255,0.15); padding: 20px; border-radius: 15px; backdrop-filter: blur(10px);'>
                    <div style='font-size: 18px; font-weight: bold; margin-bottom: 10px;'>{systems_actifs}</div>
                    <div style='font-size: 14px; opacity: 0.9;'>SYSTÈMES ACTIFS</div>
                </div>
            </div>

            <div style='background: rgba(0,0,0,0.3); padding: 20px; border-radius: 15px; margin-bottom: 20px; text-align: center;'>
                <div style='font-size: 24px; font-weight: bold; margin-bottom: 10px;'>{rapport_alliance['prediction_alliance']}</div>
                <div style='font-size: 18px; margin-bottom: 15px;'>{rapport_alliance['niveau_alliance']}</div>
                <div style='font-size: 16px; background: rgba(255,255,255,0.2); padding: 10px; border-radius: 8px;'>
                    💰 {rapport_alliance['recommandation']}
                </div>
            </div>

            <div style='display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 15px; font-size: 14px;'>
                {details_html}
            </div>

            <div style='margin-top: 20px; text-align: center; font-size: 12px; opacity: 0.8;'>
                🌟 Méthode: {methode} | Version: {version} | Providers: {systems_actifs}
            </div>
        </div>"""
        try:
            kickoff_ts = float(match.get("S") or 0)
            kickoff_label = datetime.datetime.fromtimestamp(
                kickoff_ts, datetime.timezone.utc).strftime("%d/%m/%Y · %H:%M UTC") if kickoff_ts else "Horaire indisponible"
        except (TypeError, ValueError, OSError):
            kickoff_label = "Horaire indisponible"
        visible_prediction = locals().get("prediction_analysis")
        image_predictions = []
        if isinstance(visible_prediction, dict):
            raw_recommendations = visible_prediction.get("recommendations")
            candidates = [pick for pick in raw_recommendations if isinstance(pick, dict)
                          and pick.get("fair_odds") is not None] if isinstance(raw_recommendations, list) else []
            # La carte met en avant un seul choix : la probabilité la plus
            # élevée parmi les marchés soutenus par au moins deux moteurs.
            supported_candidates = [pick for pick in candidates
                                    if int(pick.get("provider_count", 0) or 0) >= 2]
            eligible_candidates = supported_candidates or candidates
            def image_pick_rank(pick):
                try:
                    probability = float(pick.get("probability", 0) or 0)
                except (TypeError, ValueError):
                    probability = 0.0
                try:
                    agreement = int(pick.get("provider_count", 0) or 0)
                except (TypeError, ValueError):
                    agreement = 0
                try:
                    coverage = agreement / max(1, int(pick.get("provider_total", 0) or 0))
                except (TypeError, ValueError):
                    coverage = 0.0
                # Keep the export identical to the visible "Choix du consensus":
                # agreement first, then probability, then coverage.
                return agreement, probability, coverage
            selected_image_pick = max(eligible_candidates, key=image_pick_rank) if eligible_candidates else None
            selection_labels = {
                "home": str(team1), "1": str(team1), "away": str(team2), "2": str(team2),
                "draw": "Match nul", "x": "Match nul", "even": "Pair", "odd": "Impair",
                "yes": "Oui", "no": "Non", "over": "Plus", "under": "Moins",
            }
            if selected_image_pick:
                pick = selected_image_pick
                raw_selection = str(pick.get("selection", ""))
                family = str(pick.get("family", "Marché"))
                market = family
                line = pick.get("line")
                if line not in (None, ""):
                    market += f" · {line}"
                try:
                    probability = round(float(pick.get("probability", 0)) * 100, 1)
                    fair_odds = round(float(pick["fair_odds"]), 2)
                    selection = selection_labels.get(raw_selection.lower(), raw_selection)
                    family_lower = family.lower()
                    if line not in (None, "") and ("total" in family_lower or family_lower in ("over / under", "over-under")):
                        direction = "Plus" if raw_selection.lower() in ("over", "plus", "more") else "Moins"
                        selection = f"{direction} de {line} buts"
                    image_predictions.append({
                        "market": market,
                        "selection": selection,
                        "probability": probability,
                        "fair_odds": fair_odds,
                        "book_odds": _match_bookmaker_odds(
                            match, pick.get("family"), raw_selection, pick.get("line")),
                        "agreement": f"{pick.get('provider_count', 0)}/{pick.get('provider_total', 0)} modèles",
                        "providers": pick.get("providers") or [],
                    })
                except (TypeError, ValueError):
                    image_predictions = []
        model_count = (sum(1 for provider in visible_prediction.get("providers", [])
                           if isinstance(provider, dict) and provider.get("ok"))
                       if isinstance(visible_prediction, dict) else 0)
        match_image_payload = {
            "home": str(team1), "away": str(team2), "league": str(league), "sport": str(sport),
            "status": str(statut_match), "score": score_text,
            "kickoff": kickoff_label,
            "home_logo": _same_origin_888starz_logo(logo_assets["team1_logo"]),
            "away_logo": _same_origin_888starz_logo(logo_assets["team2_logo"]),
            "home_logo_fallback": _same_origin_888starz_logo(logo_assets["team1_logo_fallback"]),
            "away_logo_fallback": _same_origin_888starz_logo(logo_assets["team2_logo_fallback"]),
            "league_logo": _same_origin_888starz_logo(logo_assets["league_logo"]),
            "odds_1x2": _match_1x2_odds(match),
            "predictions": image_predictions,
            "model_count": model_count,
            "prediction_analyzed": isinstance(visible_prediction, dict),
        }
        match_image_json = json.dumps(match_image_payload, ensure_ascii=True).replace("<", "\\u003c")
        match_follow_payload = {
            "match_id": route_match_id, "home": str(team1), "away": str(team2),
            "league": str(league), "kickoff_ts": kickoff_ts if kickoff_ts else None,
            "odds_snapshot": _match_1x2_odds(match),
            "logos_snapshot": {
                "home_logo": _same_origin_888starz_logo(logo_assets["team1_logo"]),
                "away_logo": _same_origin_888starz_logo(logo_assets["team2_logo"]),
                "league_logo": _same_origin_888starz_logo(logo_assets["league_logo"]),
            },
        }
        match_follow_json = json.dumps(match_follow_payload, ensure_ascii=True).replace("<", "\\u003c")
        match_follow_script = r'''<script>
        (function(){
          function initMatchFollow(){
            const button=document.getElementById('follow-match-button');
            const state=document.getElementById('follow-match-state');
            const dataNode=document.getElementById('match-follow-data');
            if(!button||!state||!dataNode)return;
            let data;
            try{data=JSON.parse(dataNode.textContent||'{}')}catch(_){state.textContent='Impossible de lire les informations de suivi.';return}
            if(!data.match_id)return;
            const endpoint='/api/matches/'+encodeURIComponent(data.match_id)+'/follow';
            async function readResult(response){
              const contentType=response.headers.get('content-type')||'';
              if(!contentType.includes('application/json'))throw new Error(response.status===401?'Connectez-vous pour suivre ce match.':'Réponse invalide du serveur.');
              const result=await response.json();
              if(!response.ok)throw new Error(result.error||'Action impossible.');
              return result;
            }
            function apply(result){
              button.dataset.followed=String(Boolean(result.followed));
              button.textContent=result.followed?'✓ Match suivi':'☆ Suivre ce match';
              button.classList.toggle('is-following',Boolean(result.followed));
            }
            async function sync(){
              try{apply(await readResult(await fetch(endpoint,{headers:{Accept:'application/json'}})))}
              catch(error){state.textContent=error.message||'Suivi momentanément indisponible.'}
            }
            button.addEventListener('click',async function(){
              if(button.disabled)return;
              button.disabled=true;state.textContent='';
              try{
                const followed=button.dataset.followed==='true';
                const response=await fetch(endpoint,{method:followed?'DELETE':'POST',headers:{'Content-Type':'application/json','Accept':'application/json'},body:followed?undefined:JSON.stringify(data)});
                const result=await readResult(response);apply(result);
                state.textContent=result.message||(result.followed?'Match ajouté à votre suivi.':'Match retiré de votre suivi.');
              }catch(error){state.textContent=error.message||'Impossible de modifier le suivi.'}
              finally{button.disabled=false}
            });
            sync();
          }
          if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initMatchFollow,{once:true});
          else initMatchFollow();
        })();
        </script>'''
        match_image_script = r'''<script>
          (function(){
            const button=document.getElementById('create-match-image');
            if(!button)return;
            const data=JSON.parse(document.getElementById('match-image-data').textContent);
            const loadImage=(src,fallback)=>new Promise(resolve=>{if(!src&&!fallback)return resolve(null);const img=new Image();img.crossOrigin='anonymous';img.onload=()=>resolve(img);img.onerror=()=>{if(fallback&&img.src!==new URL(fallback,location.href).href){img.src=fallback}else resolve(null)};img.src=src||fallback});
            const fit=(ctx,value,max)=>{let text=String(value||'');while(text.length>3&&ctx.measureText(text).width>max)text=text.slice(0,-2)+'…';return text};
            button.addEventListener('click',async()=>{
              button.disabled=true;button.textContent='Création de l’image…';
              try{
                const [homeLogo,awayLogo,leagueLogo,brandLogo]=await Promise.all([loadImage(data.home_logo,data.home_logo_fallback),loadImage(data.away_logo,data.away_logo_fallback),loadImage(data.league_logo),loadImage('/static/assets/oracxpred-icon-192.webp')]);
                const pick=(data.predictions||[])[0],width=1080,height=800,canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
                const ctx=canvas.getContext('2d');
                const box=(x,y,w,h,r,fill,stroke)=>{ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fillStyle=fill;ctx.fill();if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=2;ctx.stroke()}};
                const text=(value,x,y,font,color,align='left',max=900)=>{ctx.font=font;ctx.fillStyle=color;ctx.textAlign=align;ctx.fillText(fit(ctx,value,max),x,y,max);ctx.textAlign='left'};
                ctx.fillStyle='#eef0f8';ctx.fillRect(0,0,width,height);box(26,24,1028,712,28,'#fff','#e2e5ef');
                const grad=ctx.createLinearGradient(38,40,1042,390);grad.addColorStop(0,'#5969d1');grad.addColorStop(1,'#764ca1');box(42,40,996,360,24,grad);
                text('ORACXPRED  ·  PRÉDICTION IA',78,86,'800 24px Arial','#fff');
                if(leagueLogo){ctx.save();ctx.beginPath();ctx.arc(982,75,21,0,Math.PI*2);ctx.clip();ctx.drawImage(leagueLogo,961,54,42,42);ctx.restore()}
                text((data.league||'Compétition')+'  ·  '+(data.sport||'Football'),78,124,'700 17px Arial','#eceaff','left',840);
                text((data.kickoff||'Horaire indisponible')+'  ·  '+(data.status||''),78,153,'600 13px Arial','#deddf8','left',900);
                const drawLogo=(img,cx,cy,name)=>{ctx.beginPath();ctx.arc(cx,cy,45,0,Math.PI*2);ctx.fillStyle='#fff';ctx.fill();ctx.strokeStyle='#ffffffaa';ctx.lineWidth=3;ctx.stroke();if(img){ctx.save();ctx.beginPath();ctx.arc(cx,cy,39,0,Math.PI*2);ctx.clip();ctx.drawImage(img,cx-39,cy-39,78,78);ctx.restore()}else{text(String(name||'?').trim().slice(0,1).toUpperCase(),cx,cy+10,'800 30px Arial','#5965b7','center',60)}};
                drawLogo(homeLogo,210,244,data.home);drawLogo(awayLogo,870,244,data.away);
                text(data.home||'Domicile',270,237,'800 25px Arial','#fff','left',280);
                text(data.score||'– : –',540,251,'900 32px Arial','#fff','center',170);
                text(data.away||'Extérieur',810,237,'800 25px Arial','#fff','right',280);
                box(70,316,940,52,13,'#ffffff20','#ffffff44');
                text(pick?'PRÉDICTION RETENUE PAR LES MODÈLES':data.prediction_analyzed?'AUCUNE SÉLECTION DISPONIBLE':'PRÉDICTION NON CONSULTÉE',94,349,'800 13px Arial','#fff','left',720);
                text((data.model_count||0)+' moteurs actifs',986,349,'700 12px Arial','#eeedff','right',210);
                if(pick){
                  box(62,385,956,205,18,'#f4f5fc','#dfe2f0');
                  text(pick.market||'Marché retenu',92,426,'800 16px Arial','#707991','left',640);
                  text(pick.selection||'—',92,487,'900 39px Arial','#303954','left',650);
                  text((pick.probability??'—')+'%',980,484,'900 54px Arial','#5364c9','right',250);
                  text('Accord '+(pick.agreement||'à confirmer'),92,532,'700 15px Arial','#626d83','left',520);
                  text('Cote réelle '+(pick.book_odds??'—'),980,532,'800 15px Arial','#5364c9','right',300);
                  box(92,551,856,9,5,'#dfe2ee');box(92,551,856*Math.max(0,Math.min(100,Number(pick.probability)||0))/100,9,5,'#6978da');
                }else{
                  box(62,385,956,205,18,'#f6f7fb','#e4e6f0');
                  text(data.prediction_analyzed?'Aucun choix consensuel disponible pour ce match.':'Consulte d’abord la prédiction pour inclure la sélection des modèles.',92,470,'600 18px Arial','#66718a','left',900);
                }
                text('COTES 1X2 DU MATCH',68,637,'800 12px Arial','#59647d');
                const odds=data.odds_1x2||[];odds.slice(0,3).forEach((odd,index)=>{const x=64+index*320;box(x,651,300,48,11,'#f1f2fa','#e2e5ef');text(odd.label,x+16,681,'700 13px Arial','#737e94');text(String(odd.cote??'—'),x+282,682,'900 18px Arial','#5364c9','right',120)});
                const modelNames=(pick&&pick.providers&&pick.providers.length?pick.providers.join(' · '):((data.model_count||0)+' modèles actifs'));
                text('Générée le '+new Date().toLocaleString('fr-FR',{dateStyle:'medium',timeStyle:'short'})+' · Modèles : '+modelNames,540,730,'600 11px Arial','#8c95a8','center',900);
                if(brandLogo){ctx.drawImage(brandLogo,62,744,34,34)}text('ORACXPRED · Analyses des moteurs IA',104,765,'600 11px Arial','#8c95a8','left',800);
                const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));if(!blob)throw new Error('PNG indisponible');
                const preview=document.getElementById('match-image-preview'),download=document.getElementById('download-match-image');if(preview.dataset.url)URL.revokeObjectURL(preview.dataset.url);const url=URL.createObjectURL(blob);preview.dataset.url=url;preview.src=url;preview.hidden=false;download.href=url;download.hidden=false;button.textContent='Image créée ✓';
              }catch(error){button.textContent='Réessayer';document.getElementById('match-image-error').textContent=error.message||'Impossible de créer l’image'}finally{button.disabled=false}
            });
          })();
        </script>'''
        # HTML avec tableau des paris alternatifs
        return f'''
        <!DOCTYPE html>
        <html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
            <meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Détails du match - Système Pro</title>
            <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>

            <style>
                body {{ font-family: Arial; padding: 20px; background: #f4f4f4; }}
                .container {{ max-width: 800px; margin: auto; background: white; border-radius: 10px; box-shadow: 0 2px 8px #ccc; padding: 20px; }}
                h2 {{ text-align: center; }}
                .chart-tabs, .chart-container, .prediction-tabs, .prediction-container {{ display: none !important; }}
                .stats-table, .alt-table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
                .stats-table th, .stats-table td, .alt-table th, .alt-table td {{ border: 1px solid #ccc; padding: 8px; text-align: center; }}
                .back-btn {{ margin-bottom: 20px; display: inline-block; }}
                .feed-stale-note {{ margin: 10px 0 18px; padding: 10px 14px; border-radius: 10px; background: #fff4dd; color: #76510d; font-size: 13px; }}
                .highlight-pred {{ background: #eaf6fb; color: #2980b9; font-weight: bold; padding: 10px; border-radius: 6px; margin-bottom: 15px; }}
                .contact-box {{ background: #f0f8ff; border: 1.5px solid #2980b9; border-radius: 8px; margin-top: 30px; padding: 18px; text-align: center; font-size: 17px; }}
                .contact-box a {{ color: #1565c0; font-weight: bold; text-decoration: none; }}
                .match-overview {{ margin:16px 0 12px; padding:15px 17px; border:1px solid #e4e7f0; border-radius:16px; background:#fff; box-shadow:0 5px 18px rgba(34,43,75,.06); }}
                .match-overview-meta {{ display:flex; justify-content:space-between; align-items:center; gap:8px; color:#737e94; font-size:11px; }}
                .match-overview-title {{ margin:12px 0 0; display:grid; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); align-items:center; gap:12px; color:#303954; font-size:16px; font-weight:800; }}
                .match-overview-title > span:first-child {{ text-align:left; }} .match-overview-title > span:last-child {{ text-align:right; }}
                .match-overview-score {{ min-width:80px; padding:8px 12px; border-radius:10px; background:#f1f2fc; color:#515db3; text-align:center; font-size:19px; font-weight:900; white-space:nowrap; }}
                .match-overview-team {{ min-width:0; display:flex; align-items:center; gap:9px; overflow-wrap:anywhere; }}
                .match-overview-team.away {{ flex-direction:row-reverse; text-align:right; }}
                .team-logo {{ width:34px; height:34px; flex:0 0 34px; display:inline-flex; align-items:center; justify-content:center; overflow:hidden; border-radius:50%; background:#f1f2fc; color:#5965b7; font-size:13px; font-weight:850; }}
                .team-logo img {{ display:block; width:100%; height:100%; padding:3px; object-fit:contain; }}
                .team-logo .feed-logo-fallback {{ display:inline-flex; width:100%; height:100%; align-items:center; justify-content:center; }}
                .match-overview-competition {{ display:inline-flex; align-items:center; gap:6px; min-width:0; }}
                .match-overview-competition .competition-logo img {{ width:18px; height:18px; object-fit:contain; }}
                .match-time-card {{ margin:10px 0 15px; padding:10px 12px; border:1px solid #e2e5ef; border-radius:12px; background:#f8f9fc; color:#59657d; text-align:center; }}
                .match-time-card > div {{ gap:8px!important; }} .match-time-card > div > div {{ padding:4px; }}
                .match-time-card .time-value {{ color:#515db3; font-size:14px!important; }}
                .detail-shell {{ max-width:900px; }}
                .detail-shell h3 {{ margin:16px 0 8px; }}
                .detail-shell .stats-table {{ margin-top:8px; }}
                .detail-shell .back-btn {{ display:inline-flex; align-items:center; padding:7px 11px; border-radius:9px; background:#f1f2fc; color:#515db3; text-decoration:none; font-size:12px; font-weight:700; }}
                .detail-shell .back-btn:hover {{ background:#e7e9fa; }}
                .match-image-tools {{ display:flex; gap:8px; flex-wrap:wrap; margin:12px 0; }}
                .match-image-tools button,.match-image-tools a {{ display:inline-flex; align-items:center; justify-content:center; padding:10px 14px; border:0; border-radius:10px; background:linear-gradient(135deg,#667eea,#764ba2); color:#fff; font-size:13px; font-weight:800; text-decoration:none; cursor:pointer; }}
                .match-image-tools a {{ background:#eef0ff; color:#515db3; }}
                .follow-match-actions {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin:12px 0; }}
                .follow-match-btn {{ min-height:42px; padding:10px 16px; border:1px solid #dfe3ef; border-radius:12px; background:#fff; color:#5362c1; font-weight:800; cursor:pointer; }}
                .follow-match-btn.is-following {{ background:#eef8f2; border-color:#b9e4c8; color:#237449; }}
                .follow-match-state {{ color:#738096; font-size:12px; }}
                .match-image-preview {{ display:block; width:100%; height:auto; margin:10px 0 18px; border:1px solid #e5e7f1; border-radius:14px; box-shadow:0 8px 24px rgba(35,43,75,.1); }}
                .match-image-preview[hidden] {{ display:none !important; }}
                .detail-analytics {{ margin:14px 0; border:1px solid #e2e5ef; border-radius:13px; background:#fff; overflow:hidden; }}
                .detail-analytics > summary {{ display:flex; align-items:center; justify-content:space-between; gap:10px; padding:13px 15px; cursor:pointer; color:#34405a; font-weight:800; list-style:none; }}
                .detail-analytics > summary::-webkit-details-marker {{ display:none; }}
                .detail-analytics > summary::after {{ content:'＋'; color:#5969d1; font-size:18px; }}
                .detail-analytics[open] > summary::after {{ content:'−'; }}
                .detail-analytics[open] > :not(summary) {{ margin-left:14px; margin-right:14px; }}

                /* Styles pour les graphiques avancés */
                .chart-tabs {{ display: flex; margin: 20px 0; border-bottom: 2px solid #ddd; }}
                .tab-btn {{ background: none; border: none; padding: 12px 20px; cursor: pointer; font-size: 16px; font-weight: bold; color: #666; transition: all 0.3s; }}
                .tab-btn:hover {{ background: #f0f0f0; color: #2980b9; }}
                .tab-btn.active {{ color: #2980b9; border-bottom: 3px solid #2980b9; background: #f8f9fa; }}
                .chart-container {{ display: none; margin: 20px 0; padding: 20px; background: #f9f9f9; border-radius: 8px; }}
                .chart-container.active {{ display: block; }}
                .chart-title {{ text-align: center; font-size: 18px; font-weight: bold; margin-bottom: 15px; color: #2c3e50; }}
                .chart-legend {{ display: flex; justify-content: center; gap: 20px; margin-bottom: 15px; }}
                .legend-item {{ display: flex; align-items: center; gap: 8px; }}
                .legend-color {{ width: 20px; height: 20px; border-radius: 3px; }}
                .chart-stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; margin-top: 20px; }}
                .stat-card {{ background: white; padding: 15px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); text-align: center; }}
                .stat-value {{ font-size: 24px; font-weight: bold; color: #2980b9; }}
                .stat-label {{ font-size: 14px; color: #666; margin-top: 5px; }}

                /* Styles pour les prédictions IA */
                .prediction-summary {{ margin-top: 20px; padding: 20px; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); border-radius: 12px; color: white; }}
                .prediction-item {{ display: flex; justify-content: space-between; align-items: center; margin: 10px 0; padding: 10px; background: rgba(255,255,255,0.1); border-radius: 8px; }}
                .prediction-label {{ font-weight: bold; }}
                .prediction-value {{ font-size: 18px; font-weight: bold; }}
                .confidence-bar {{ width: 100%; height: 8px; background: rgba(255,255,255,0.3); border-radius: 4px; margin-top: 5px; }}
                .confidence-fill {{ height: 100%; background: linear-gradient(90deg, #ff6b6b, #feca57, #48dbfb, #ff9ff3); border-radius: 4px; transition: width 0.5s ease; }}

                /* Styles pour les scénarios */
                .scenario-controls {{ text-align: center; margin-top: 20px; }}
                .sim-btn {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; border: none; padding: 12px 24px; margin: 0 10px; border-radius: 25px; cursor: pointer; font-weight: bold; transition: transform 0.2s; }}
                .sim-btn:hover {{ transform: translateY(-2px); box-shadow: 0 4px 12px rgba(0,0,0,0.2); }}
                .scenario-result {{ margin-top: 15px; padding: 15px; background: #f8f9fa; border-radius: 8px; border-left: 4px solid #2980b9; }}

                /* Styles pour Value Betting */
                .value-bet-section {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 20px; border-radius: 12px; margin: 20px 0; }}
                .value-bet-item {{ background: rgba(255,255,255,0.1); margin: 10px 0; padding: 15px; border-radius: 8px; border-left: 4px solid #ffd700; }}
                .value-percentage {{ font-size: 24px; font-weight: bold; color: #ffd700; }}
                .auto-refresh-indicator {{ position: fixed; top: 10px; right: 10px; background: #27ae60; color: white; padding: 8px 15px; border-radius: 20px; font-size: 12px; }}
                .refresh-countdown {{ font-weight: bold; }}

                /* Styles pour les prédictions spécialisées */
                .prediction-tabs {{ display: flex; flex-wrap: wrap; margin: 20px 0; border-bottom: 2px solid #ddd; gap: 5px; }}
                .pred-tab-btn {{ background: none; border: none; padding: 10px 15px; cursor: pointer; font-size: 14px; font-weight: bold; color: #666; transition: all 0.3s; border-radius: 8px 8px 0 0; }}
                .pred-tab-btn:hover {{ background: #f0f0f0; color: #2980b9; }}
                .pred-tab-btn.active {{ color: #2980b9; border-bottom: 3px solid #2980b9; background: #f8f9fa; }}
                .prediction-container {{ display: none; margin: 20px 0; padding: 20px; background: #f9f9f9; border-radius: 8px; }}
                .prediction-container.active {{ display: block; }}
                .pred-table {{ width: 100%; border-collapse: collapse; margin-top: 15px; }}
                .pred-table th {{ background: #2980b9; color: white; padding: 12px; text-align: left; }}
                .pred-table td {{ padding: 10px; border-bottom: 1px solid #ddd; }}
                .pred-table tr:hover {{ background: #f0f8ff; }}
                .probability-bar {{ width: 100%; height: 20px; background: #e0e0e0; border-radius: 10px; overflow: hidden; }}
                .probability-fill {{ height: 100%; background: linear-gradient(90deg, #e74c3c, #f39c12, #f1c40f, #2ecc71); transition: width 0.5s ease; }}
                .prediction-badge {{ padding: 4px 8px; border-radius: 12px; font-size: 12px; font-weight: bold; color: white; }}
                .badge-high {{ background: #27ae60; }}
                .badge-medium {{ background: #f39c12; }}
                .badge-low {{ background: #e74c3c; }}

                /* 📱 RESPONSIVE POUR PAGE DÉTAILS ANDROID */
                @media (max-width: 800px) {{
                    .container {{ padding: 10px; }}
                    h2 {{ font-size: 20px; margin: 10px 0; }}

                    /* Informations du match */
                    p {{ font-size: 14px; line-height: 1.4; }}

                    /* Heures de match responsive */
                    div[style*="grid-template-columns: 1fr 1fr 1fr"] {{
                        display: flex !important;
                        flex-direction: column !important;
                        gap: 10px !important;
                    }}

                    /* Tableaux responsive */
                    .stats-table, .alt-table {{
                        font-size: 12px;
                        overflow-x: auto;
                        display: block;
                        white-space: nowrap;
                    }}

                    .stats-table th, .stats-table td,
                    .alt-table th, .alt-table td {{
                        padding: 8px 4px;
                        font-size: 11px;
                    }}

                    /* Onglets responsive */
                    .chart-tabs, .prediction-tabs {{
                        flex-wrap: wrap;
                        gap: 5px;
                    }}

                    .tab-btn, .pred-tab-btn {{
                        padding: 8px 12px;
                        font-size: 12px;
                        margin: 2px;
                    }}

                    /* Graphiques responsive */
                    .chart-container {{
                        padding: 10px;
                        overflow-x: auto;
                    }}

                    /* Cartes de stats */
                    .chart-stats {{
                        grid-template-columns: 1fr 1fr !important;
                        gap: 10px;
                    }}

                    .stat-card {{
                        padding: 10px;
                    }}

                    .stat-value {{
                        font-size: 18px;
                    }}

                    /* Prédictions responsive */
                    .prediction-summary {{
                        padding: 15px;
                        margin-top: 15px;
                    }}

                    .prediction-item {{
                        flex-direction: column;
                        align-items: flex-start;
                        gap: 5px;
                    }}

                    /* Boutons responsive */
                    .sim-btn {{
                        padding: 10px 15px;
                        margin: 5px;
                        font-size: 14px;
                    }}

                    /* Auto-refresh indicator */
                    .auto-refresh-indicator {{
                        font-size: 12px;
                        padding: 6px 12px;
                        top: 5px;
                        right: 5px;
                    }}

                    /* Bouton retour */
                    .back-btn {{
                        font-size: 14px;
                        padding: 8px 15px;
                    }}
                }}

                /* 📱 TRÈS PETITS ÉCRANS (< 480px) */
                @media (max-width: 480px) {{
                    .container {{ padding: 5px; }}
                    h2 {{ font-size: 18px; }}

                    /* Stats en une colonne */
                    .chart-stats {{
                        grid-template-columns: 1fr !important;
                    }}

                    /* Tableaux en scroll horizontal */
                    .stats-table, .alt-table {{
                        font-size: 10px;
                    }}

                    .stats-table th, .stats-table td,
                    .alt-table th, .alt-table td {{
                        padding: 6px 3px;
                        font-size: 10px;
                    }}

                    /* Onglets plus petits */
                    .tab-btn, .pred-tab-btn {{
                        padding: 6px 8px;
                        font-size: 11px;
                    }}

                    /* Prédictions plus compactes */
                    .prediction-summary {{
                        padding: 10px;
                        font-size: 14px;
                    }}

                    .sim-btn {{
                        padding: 8px 12px;
                        font-size: 12px;
                        width: 100%;
                        margin: 3px 0;
                    }}
                }}
                @media (max-width: 800px) {{
                    .match-time-card > div {{ display:grid!important; grid-template-columns:repeat(3,minmax(0,1fr))!important; flex-direction:row!important; gap:4px!important; }}
                    .match-overview-title {{ gap:6px; font-size:14px; }}
                    .match-overview-score {{ min-width:65px; padding:7px 8px; font-size:16px; }}
                }}
                @media (max-width: 430px) {{
                    .match-overview {{ padding:12px; }}
                    .match-overview-meta {{ font-size:10px; }}
                    .match-overview-title {{ grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); gap:4px; font-size:12px; }}
                    .match-overview-score {{ min-width:58px; font-size:14px; }}
                    .match-time-card {{ padding:8px 5px; }}
                    .match-time-card > div > div {{ padding:2px!important; }}
                }}
                /* Page détail: hiérarchie unifiée, interactions compactes, mobile d’abord. */
                body {{ padding:0!important; background:#f3f4f8!important; color:#20283a; }}
                body .container.detail-shell {{ width:min(100%,1080px); max-width:1080px; min-height:100vh; margin:0 auto; padding:0 24px 72px; border-radius:0; background:#f7f8fc; box-shadow:none; }}
                .detail-topbar {{ display:flex; align-items:center; justify-content:space-between; gap:18px; padding:18px 0 13px; border-bottom:1px solid #e6e8f0; }}
                .detail-brand {{ display:grid; gap:3px; flex:none; }} .detail-brand a {{ color:#29324b; font-size:17px; font-weight:950; letter-spacing:.07em; text-decoration:none; }} .detail-brand span {{ color:#8992a5; font-size:10px; }}
                .detail-top-actions {{ display:flex; align-items:center; justify-content:flex-end; gap:8px; flex-wrap:wrap; }}
                .detail-shell .back-btn,.detail-coupon-btn,.follow-match-btn {{ display:inline-flex; min-height:40px; align-items:center; justify-content:center; gap:7px; padding:9px 13px; border:1px solid #e2e5ef; border-radius:12px; background:#fff; color:#5965c7; font-size:12px; font-weight:800; text-decoration:none; cursor:pointer; transition:transform .16s ease,box-shadow .16s ease,background .16s ease; }}
                .detail-shell .back-btn:hover,.detail-coupon-btn:hover,.follow-match-btn:hover {{ transform:translateY(-1px); box-shadow:0 5px 15px #27345114; }}
                .detail-coupon-btn {{ border-color:transparent; background:linear-gradient(135deg,#6676df,#7651a8); color:#fff; }}
                .follow-match-actions {{ display:flex; align-items:center; gap:6px; margin:0; }} .follow-match-btn {{ min-height:40px; }} .follow-match-btn.is-following {{ background:#eef8f2; border-color:#b9e4c8; color:#237449; }} .follow-match-state {{ color:#738096; font-size:11px; }} .follow-match-state:empty {{ display:none; }}
                .detail-jump-nav {{ position:sticky; top:0; z-index:30; display:flex; gap:6px; margin:0 -2px 16px; padding:9px 2px; overflow-x:auto; border-bottom:1px solid #e7e9f1; background:#f7f8fcf2; backdrop-filter:blur(12px); scrollbar-width:none; }} .detail-jump-nav::-webkit-scrollbar {{ display:none; }} .detail-jump-nav a {{ flex:none; padding:8px 12px; border:1px solid transparent; border-radius:999px; color:#667087; font-size:11px; font-weight:800; text-decoration:none; }} .detail-jump-nav a:hover {{ border-color:#e0e3f2; background:#fff; color:#5965c7; }}
                .match-overview {{ margin:0 0 12px; padding:clamp(18px,3vw,30px); border:1px solid #e2e5ef; border-radius:22px; background:linear-gradient(145deg,#fff 40%,#f3f2ff); box-shadow:0 10px 30px #20283a0b; }}
                .match-overview-meta {{ color:#737e94; font-size:11px; }} .match-overview-meta strong {{ flex:none; }} .match-overview-competition {{ max-width:78%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
                .match-status-badge {{ display:inline-flex; align-items:center; gap:6px; padding:7px 10px; border-radius:999px; background:#f1f2f8; color:#626d82; font-size:10px; font-weight:900; white-space:nowrap; }} .match-status-badge.live {{ background:#fff0f0; color:#b83f50; }} .match-status-badge.live::before {{ content:''; width:7px; height:7px; border-radius:50%; background:#df4b5b; box-shadow:0 0 0 4px #df4b5b20; }} .match-status-badge.finished {{ background:#edf8f2; color:#24734d; }} .match-status-badge.upcoming {{ background:#f0efff; color:#6256a8; }}
                .match-overview-title {{ grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); gap:clamp(10px,3vw,30px); margin:22px 0 16px; font-size:clamp(17px,2.6vw,25px); }} .match-overview-team {{ gap:12px; }} .match-overview-team span:last-child {{ line-height:1.2; }} .team-logo {{ width:clamp(44px,6vw,62px); height:clamp(44px,6vw,62px); flex-basis:clamp(44px,6vw,62px); background:#f1f2fa; color:#5965c7; }} .match-overview-score {{ min-width:94px; padding:12px 16px; border:1px solid #e5e6f4; border-radius:16px; background:#f1f1fb; color:#4f5bb4; font-size:clamp(20px,3vw,29px); }}
                .match-overview-foot {{ display:flex; align-items:center; justify-content:space-between; gap:10px; padding-top:12px; border-top:1px solid #e9eaf2; color:#7e879a; font-size:10px; }} .match-overview-foot button {{ flex:none; border:0; background:transparent; color:#5965c7; font:inherit; font-weight:800; cursor:pointer; }} .match-overview-foot button:disabled {{ opacity:.5; }}
                .match-time-card {{ margin:0 0 14px; padding:13px 16px; border-color:#e4e6ef; border-radius:16px; background:#fff; text-align:left; }} .match-time-card > div {{ gap:10px!important; }} .match-time-card > div > div {{ padding:7px 10px!important; border-radius:11px; background:#f7f8fc; text-align:center; }} .match-time-card > div > div > div:first-child {{ color:#858da0; font-size:10px!important; font-weight:800; letter-spacing:.06em; }} .match-time-card .time-value {{ color:#4e5bb1; font-size:14px!important; }}
                .detail-prediction {{ scroll-margin-top:70px; }} .detail-shell .match-prediction-layout {{ margin:14px 0; }}
                .detail-share-card {{ margin:14px 0; padding:18px; border:1px solid #e2e5ef; border-radius:18px; background:#fff; box-shadow:0 7px 20px #20283a08; }} .detail-share-card h2 {{ margin:4px 0; color:#26304a; text-align:left; font-size:17px; }} .detail-share-card p {{ margin:4px 0 0; color:#7e879a; font-size:12px; }} .detail-eyebrow {{ color:#6873cb; font-size:9px; font-weight:900; letter-spacing:.12em; }} .match-image-tools {{ display:flex; gap:8px; flex-wrap:wrap; margin:12px 0 0; }} .match-image-tools button,.match-image-tools a {{ min-height:42px; padding:10px 14px; border:0; border-radius:11px; background:linear-gradient(135deg,#6676df,#7651a8); color:#fff; font-size:12px; font-weight:850; text-decoration:none; cursor:pointer; }} .match-image-tools a {{ background:#f0efff; color:#565fb3; }} .match-image-tools .share-secondary {{ border:1px solid #e3e5ef; background:#fff; color:#667087; }} .match-image-tools button:disabled {{ opacity:.6; cursor:wait; }} .match-image-error {{ min-height:0; color:#b44b4b!important; }} .match-image-error:empty {{ display:none; }} .match-image-preview {{ display:block; max-width:720px; margin:14px auto 0; border-radius:14px; }} .match-image-preview[hidden] {{ display:none!important; }}
                .detail-analytics {{ scroll-margin-top:70px; margin:14px 0; border-color:#e2e5ef; border-radius:16px; }} .detail-analytics > summary {{ min-height:52px; color:#33405a; }} .detail-analytics > h3 {{ color:#35405a; font-size:15px; text-align:left; }} .detail-shell .stats-table,.detail-shell .alt-table {{ border-collapse:separate; border-spacing:0; overflow:hidden; border-radius:12px; background:#fff; }} .detail-shell .stats-table th,.detail-shell .alt-table th {{ background:#f0efff; color:#505c9e; }} .detail-shell .stats-table td,.detail-shell .alt-table td {{ border-color:#e8eaf1; color:#4c566d; }} .detail-shell .contact-box {{ display:none!important; }}
                @media(max-width:700px) {{ body .container.detail-shell {{ padding:0 14px 58px; }} .detail-topbar {{ align-items:flex-start; flex-direction:column; gap:10px; padding:14px 0 11px; }} .detail-brand {{ display:flex; align-items:baseline; gap:8px; }} .detail-top-actions {{ display:grid; width:100%; grid-template-columns:auto 1fr; gap:7px; }} .detail-top-actions > .detail-coupon-btn {{ grid-column:1/-1; }} .detail-top-actions > .follow-match-actions {{ min-width:0; }} .detail-top-actions .follow-match-btn {{ width:100%; min-height:40px; padding:8px; }} .detail-shell .back-btn {{ min-height:40px; }} .detail-jump-nav {{ margin-bottom:12px; }} .match-overview {{ border-radius:18px; padding:15px; }} .match-overview-meta {{ align-items:flex-start; }} .match-overview-title {{ margin:17px 0 13px; gap:7px; font-size:14px; }} .match-overview-team {{ gap:7px; }} .match-overview-team.away {{ flex-direction:column; text-align:right; }} .match-overview-team.home {{ flex-direction:column; align-items:flex-start; }} .match-overview-team.away > span:last-child {{ text-align:right; }} .team-logo {{ width:40px; height:40px; flex-basis:40px; }} .match-overview-score {{ min-width:65px; padding:9px 7px; border-radius:12px; font-size:18px; }} .match-overview-foot {{ align-items:flex-start; flex-wrap:wrap; }} .match-time-card {{ padding:9px 7px; }} .match-time-card > div {{ grid-template-columns:repeat(3,minmax(0,1fr))!important; gap:4px!important; }} .match-time-card > div > div {{ padding:7px 3px!important; }} .match-time-card .time-value {{ font-size:12px!important; }} .detail-share-card {{ padding:15px; }} .match-image-tools > * {{ flex:1 1 auto; }} .match-image-tools a[hidden] {{ display:none!important; }} .detail-analytics[open] > :not(summary) {{ margin-left:9px; margin-right:9px; }} }}
                @media(max-width:380px) {{ body .container.detail-shell {{ padding-right:10px; padding-left:10px; }} .match-overview-title {{ gap:4px; font-size:12px; }} .team-logo {{ width:34px; height:34px; flex-basis:34px; }} .match-overview-score {{ min-width:56px; font-size:15px; }} .detail-top-actions .back-btn,.detail-top-actions .follow-match-btn,.detail-coupon-btn {{ font-size:10px; }} }}
            </style>
        </head><body>
                <div class="container detail-shell">
                <header class="detail-topbar">
                    <div class="detail-brand"><a href="/">ORACXPRED</a><span>Centre de match</span></div>
                    <div class="detail-top-actions">
                        <a href="/" class="back-btn">← Matchs</a>
                        <div class="follow-match-actions">{('<button type="button" class="follow-match-btn" id="follow-match-button">☆ Suivre</button>' if get_current_user() else '<a class="follow-match-btn" href="/login">Connectez-vous pour suivre</a>')}<span class="follow-match-state" id="follow-match-state" role="status" aria-live="polite"></span></div>
                        <a href="/coupon" class="detail-coupon-btn">✦ Générer un coupon</a>
                    </div>
                </header>
                <script type="application/json" id="match-follow-data">{match_follow_json}</script>
                {match_follow_script}
                {f'<div class="feed-stale-note">Flux {feed_source} utilisé · données du {feed_updated_at.strftime("%d/%m/%Y %H:%M UTC")}{" (cache ancien)" if feed_is_stale else ""}</div>' if feed_source != '888starz' and feed_updated_at else ''}
                <nav class="detail-jump-nav" aria-label="Sections du détail"><a href="#match-card">Match</a><a href="#prediction-zone">Prédictions</a><a href="#detail-image">Image</a><a href="#detail-analytics">Cotes & données</a></nav>
                <div class="match-overview" id="match-card">
                    <div class="match-overview-meta"><span class="match-overview-competition">{league_logo_html}{html.escape(str(league))} · {sport_logo_html}{html.escape(str(sport))}</span><strong id="match-status-live" class="match-status-badge {'live' if 'EN COURS' in statut_match else 'finished' if statut_match == 'TERMINÉ' else 'upcoming'}">{statut_match}</strong></div>
                    <h1 class="match-overview-title"><span class="match-overview-team home">{team1_logo_html}<span>{html.escape(str(team1))}</span></span><span class="match-overview-score" id="match-score-live">{score_text}</span><span class="match-overview-team away">{team2_logo_html}<span>{html.escape(str(team2))}</span></span></h1>
                    <div class="match-overview-foot"><span>{html.escape(kickoff_label)}</span><span id="match-updated-label">Flux 888Starz · actualisé à l’ouverture</span><button type="button" id="refresh-match-score" aria-label="Actualiser le score">↻ Actualiser</button></div>
                </div>
                <script>(function(){{const data=JSON.parse(document.getElementById('match-follow-data').textContent),score=document.getElementById('match-score-live'),status=document.getElementById('match-status-live'),updated=document.getElementById('match-updated-label'),refresh=document.getElementById('refresh-match-score');if(!score||!status)return;async function refreshScore(){{if(document.hidden)return;if(refresh)refresh.disabled=true;try{{const response=await fetch('/api/feed',{{headers:{{Accept:'application/json'}},cache:'no-store'}});if(!response.ok)throw new Error();const feed=await response.json(),match=(feed.Value||[]).find(item=>String(item.I)===String(data.match_id));if(!match)throw new Error();const sc=match.SC&&typeof match.SC==='object'?match.SC:{{}},fs=sc.FS&&typeof sc.FS==='object'?sc.FS:{{}},parse=value=>value===null||value===undefined||value===''?null:Number(value),periods=Array.isArray(sc.PS)?sc.PS:[],marks=new RegExp('['+String.fromCharCode(768)+'-'+String.fromCharCode(879)+']','g'),norm=v=>String(v||'').normalize('NFKD').replace(marks,'').toLowerCase().replace(/[^0-9a-z]+/g,' ').trim(),cps=norm(sc.CPS),inner=norm(sc.I),terminal=match.F===true||cps==='jeu termine'||cps==='match termine'||inner==='jeu termine'||inner==='match termine',live=cps==='1ere mi temps'||cps==='2eme mi temps',nextStatus=terminal?'TERMINÉ':live?'EN COURS':'PAS DÉBUTÉ';let home=null,away=null;if(fs.hasOwnProperty('S1')||fs.hasOwnProperty('S2')){{const h=parse(fs.S1??fs['1']),a=parse(fs.S2??fs['2']);if((h===null||Number.isFinite(h))&&(a===null||Number.isFinite(a))){{home=h===null?0:h;away=a===null?0:a}}}}if(home===null&&periods.length){{let ph=0,pa=0,pn=0;periods.forEach(p=>{{const v=p&&typeof p.Value==='object'&&p.Value?p.Value:null;if(!v)return;pn++;const vh=parse(v.S1),va=parse(v.S2);ph+=Number.isFinite(vh)?vh:0;pa+=Number.isFinite(va)?va:0}});if(pn>=(terminal?2:1)){{home=ph;away=pa}}}}if(home!==null&&away!==null)score.textContent=(live||terminal)?home+' : '+away:'– : –';status.textContent=nextStatus;status.className='match-status-badge '+(terminal?'finished':live?'live':'upcoming');if(updated)updated.textContent=(feed.stale?'Cache 888Starz · ':'Flux actualisé · ')+new Date(feed.updated_at||Date.now()).toLocaleTimeString('fr-FR',{{hour:'2-digit',minute:'2-digit'}})}}catch(_){{if(updated)updated.textContent='Actualisation momentanément indisponible'}}finally{{if(refresh)refresh.disabled=false}}}}if(refresh)refresh.addEventListener('click',refreshScore);setInterval(refreshScore,30000);document.addEventListener('visibilitychange',()=>{{if(!document.hidden)refreshScore()}})}})();</script>

                <!-- 🕐 HEURES DE COMMENCEMENT ET FIN -->
                <div class='match-time-card'>
                    <div style='display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; align-items: center;'>
                        <div>
                            <div style='font-size: 14px; opacity: 0.9; margin-bottom: 5px;'>🕐 DÉBUT</div>
                            <div class='time-value' style='font-size: 18px; font-weight: bold;' id='heure-debut'>{heure_debut}</div>
                        </div>
                        <div>
                            <div style='font-size: 14px; opacity: 0.9; margin-bottom: 5px;'>⏱️ DURÉE</div>
                            <div class='time-value' style='font-size: 18px; font-weight: bold;' id='duree-match'>{duree_match}</div>
                        </div>
                        <div>
                            <div style='font-size: 14px; opacity: 0.9; margin-bottom: 5px;'>🕐 FIN PRÉVUE</div>
                            <div class='time-value' style='font-size: 18px; font-weight: bold;' id='heure-fin'>{heure_fin}</div>
                        </div>
                    </div>
                </div>

                {prediction_section_html}
                <section class="detail-share-card" id="detail-image">
                    <div><span class="detail-eyebrow">À PARTAGER</span><h2>Votre carte du match</h2><p>Les équipes, les logos et le conseil des modèles dans une image nette.</p></div>
                    <div class="match-image-tools">
                        <button type="button" id="create-match-image">✦ Créer l’image</button>
                        <a id="download-match-image" hidden download="oracxpred-match.png">Télécharger le PNG</a>
                        <button type="button" id="copy-match-link" class="share-secondary">Copier le lien</button>
                    </div>
                    <p id="match-image-error" class="match-image-error" role="status"></p>
                    <img id="match-image-preview" class="match-image-preview" alt="Carte du match générée" hidden>
                </section>
                <script type="application/json" id="match-image-data">{match_image_json}</script>
                {match_image_script}
                <script>(function(){{const button=document.getElementById('copy-match-link');if(button)button.addEventListener('click',async()=>{{try{{await navigator.clipboard.writeText(location.href);button.textContent='Lien copié ✓'}}catch(_){{button.textContent='Copie indisponible'}}setTimeout(()=>button.textContent='Copier le lien',2200)}})}})();</script>
                <details class="detail-analytics" id="detail-analytics">
                <summary>Données du match et toutes les cotes</summary>
                <h3>Statistiques principales</h3>
                <table class="stats-table">
                    <tr><th>Statistique</th><th>{team1}</th><th>{team2}</th></tr>
                    {''.join(f'<tr><td>{s["nom"]}</td><td>{s["s1"]}</td><td>{s["s2"]}</td></tr>' for s in stats)}
                </table>
                <h3>📊 Analytics Avancées</h3>

                <!-- Onglets pour les différents graphiques -->
                <div class="chart-tabs">
                    <button class="tab-btn active" onclick="showChart('stats')">📊 Statistiques</button>
                    <button class="tab-btn" onclick="showChart('odds')">💰 Évolution Cotes</button>
                    <button class="tab-btn" onclick="showChart('comparison')">⚖️ Comparaison</button>
                </div>

                <!-- Conteneurs des graphiques -->
                <div id="statsChart-container" class="chart-container active">
                    <canvas id="statsChart" height="300"></canvas>
                </div>

                <div id="oddsChart-container" class="chart-container">
                    <canvas id="oddsChart" height="300"></canvas>
                </div>

                <div id="comparisonChart-container" class="chart-container">
                    <canvas id="comparisonChart" height="300"></canvas>
                </div>
                <h3>📊 Cotes réelles du bookmaker</h3>
                <table class="alt-table">
                    <tr><th>Marché / option</th><th>Valeur</th><th>Cote complète</th></tr>
                    {''.join(f'<tr><td>{p["nom"]}</td><td>{p["valeur"]}</td><td>{p["cote"]}</td></tr>' for p in paris_alternatifs_filtres)}
                </table>
                </details>
                <div class="contact-box">
                    <b>Contact & Services :</b><br>
                    📬 Inbox Telegram : <a href="https://t.me/Roidesombres225" target="_blank">@Roidesombres225</a><br>
                    📢 Canal Telegram : <a href="https://t.me/SOLITAIREHACK" target="_blank">SOLITAIREHACK</a><br>
                    🎨 Je suis aussi concepteur graphique et créateur de logiciels.<br>
                    <span style="color:#2980b9;">Vous avez un projet en tête ? Contactez-moi, je suis là pour vous !</span>
                </div>
            </div>
            <script>
                // Données pour tous les graphiques
                const labels = { [repr(s['nom']) for s in stats] };
                const data1 = { [float(s['s1']) if s['s1'].replace('.', '', 1).isdigit() else 0 for s in stats] };
                const data2 = { [float(s['s2']) if s['s2'].replace('.', '', 1).isdigit() else 0 for s in stats] };

                // Couleurs thématiques
                const colors = {{
                    team1: ['rgba(52, 152, 219, 0.8)', 'rgba(52, 152, 219, 0.3)'],
                    team2: ['rgba(231, 76, 60, 0.8)', 'rgba(231, 76, 60, 0.3)'],
                    accent: ['rgba(46, 204, 113, 0.8)', 'rgba(155, 89, 182, 0.8)', 'rgba(241, 196, 15, 0.8)']
                }};

                let charts = {{}};

                // Fonction pour changer d'onglet
                function showChart(chartType) {{
                    // Masquer tous les conteneurs
                    document.querySelectorAll('.chart-container').forEach(c => c.classList.remove('active'));
                    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));

                    // Afficher le conteneur sélectionné
                    document.getElementById(chartType + 'Chart-container').classList.add('active');
                    event.target.classList.add('active');

                    // Créer le graphique si pas encore fait
                    if (!charts[chartType]) {{
                        createChart(chartType);
                    }}
                }}

                // Fonction pour créer les différents graphiques
                function createChart(type) {{
                    const ctx = document.getElementById(type + 'Chart').getContext('2d');

                    switch(type) {{
                        case 'stats':
                            charts.stats = new Chart(ctx, {{
                                type: 'bar',
                                data: {{
                                    labels: labels,
                                    datasets: [
                                        {{
                                            label: '{team1}',
                                            data: data1,
                                            backgroundColor: colors.team1[0],
                                            borderColor: colors.team1[0],
                                            borderWidth: 2
                                        }},
                                        {{
                                            label: '{team2}',
                                            data: data2,
                                            backgroundColor: colors.team2[0],
                                            borderColor: colors.team2[0],
                                            borderWidth: 2
                                        }}
                                    ]
                                }},
                                options: {{
                                    responsive: true,
                                    plugins: {{
                                        title: {{ display: true, text: '📊 Comparaison des Statistiques', font: {{ size: 16 }} }},
                                        legend: {{ position: 'top' }}
                                    }},
                                    scales: {{
                                        y: {{ beginAtZero: true }}
                                    }}
                                }}
                            }});
                            break;

                        case 'odds':
                            // Simulation d'évolution des cotes
                            const oddsData = {{
                                labels: ['Début', '15min', '30min', '45min', 'Mi-temps', '60min', '75min', '90min'],
                                team1Odds: [2.1, 2.0, 1.9, 1.8, 1.85, 1.9, 2.0, 2.1],
                                team2Odds: [3.2, 3.3, 3.4, 3.6, 3.5, 3.3, 3.1, 2.9],
                                drawOdds: [3.1, 3.2, 3.3, 3.4, 3.3, 3.2, 3.0, 3.1]
                            }};

                            charts.odds = new Chart(ctx, {{
                                type: 'line',
                                data: {{
                                    labels: oddsData.labels,
                                    datasets: [
                                        {{
                                            label: '{team1} Victoire',
                                            data: oddsData.team1Odds,
                                            borderColor: colors.team1[0],
                                            backgroundColor: colors.team1[1],
                                            tension: 0.4,
                                            fill: false
                                        }},
                                        {{
                                            label: '{team2} Victoire',
                                            data: oddsData.team2Odds,
                                            borderColor: colors.team2[0],
                                            backgroundColor: colors.team2[1],
                                            tension: 0.4,
                                            fill: false
                                        }},
                                        {{
                                            label: 'Match Nul',
                                            data: oddsData.drawOdds,
                                            borderColor: colors.accent[0],
                                            backgroundColor: 'rgba(46, 204, 113, 0.1)',
                                            tension: 0.4,
                                            fill: false
                                        }}
                                    ]
                                }},
                                options: {{
                                    responsive: true,
                                    plugins: {{
                                        title: {{ display: true, text: '💰 Évolution des Cotes en Temps Réel', font: {{ size: 16 }} }},
                                        legend: {{ position: 'top' }}
                                    }},
                                    scales: {{
                                        y: {{
                                            beginAtZero: false,
                                            title: {{ display: true, text: 'Cotes' }}
                                        }},
                                        x: {{
                                            title: {{ display: true, text: 'Temps de jeu' }}
                                        }}
                                    }}
                                }}
                            }});
                            break;

                        case 'predictions':
                            // Graphique radar pour les prédictions
                            const predictionData = {{
                                labels: ['Attaque', 'Défense', 'Milieu', 'Forme', 'Historique', 'Cotes'],
                                team1Values: [
                                    Math.max(0, Math.min(10, (data1.reduce((a,b) => a+b, 0) / data1.length) || 5)),
                                    Math.max(0, Math.min(10, 8 - (data2.reduce((a,b) => a+b, 0) / data2.length) || 3)),
                                    Math.max(0, Math.min(10, (data1[1] || 5))),
                                    Math.max(0, Math.min(10, 7)),
                                    Math.max(0, Math.min(10, 6)),
                                    Math.max(0, Math.min(10, 7))
                                ],
                                team2Values: [
                                    Math.max(0, Math.min(10, (data2.reduce((a,b) => a+b, 0) / data2.length) || 5)),
                                    Math.max(0, Math.min(10, 8 - (data1.reduce((a,b) => a+b, 0) / data1.length) || 3)),
                                    Math.max(0, Math.min(10, (data2[1] || 5))),
                                    Math.max(0, Math.min(10, 6)),
                                    Math.max(0, Math.min(10, 7)),
                                    Math.max(0, Math.min(10, 6))
                                ]
                            }};

                            charts.predictions = new Chart(ctx, {{
                                type: 'radar',
                                data: {{
                                    labels: predictionData.labels,
                                    datasets: [
                                        {{
                                            label: '{team1}',
                                            data: predictionData.team1Values,
                                            borderColor: colors.team1[0],
                                            backgroundColor: colors.team1[1],
                                            pointBackgroundColor: colors.team1[0],
                                            pointBorderColor: '#fff',
                                            pointHoverBackgroundColor: '#fff',
                                            pointHoverBorderColor: colors.team1[0]
                                        }},
                                        {{
                                            label: '{team2}',
                                            data: predictionData.team2Values,
                                            borderColor: colors.team2[0],
                                            backgroundColor: colors.team2[1],
                                            pointBackgroundColor: colors.team2[0],
                                            pointBorderColor: '#fff',
                                            pointHoverBackgroundColor: '#fff',
                                            pointHoverBorderColor: colors.team2[0]
                                        }}
                                    ]
                                }},
                                options: {{
                                    responsive: true,
                                    plugins: {{
                                        title: {{ display: true, text: '🎯 Analyse Prédictive Multi-Facteurs', font: {{ size: 16 }} }},
                                        legend: {{ position: 'top' }}
                                    }},
                                    scales: {{
                                        r: {{
                                            beginAtZero: true,
                                            max: 10,
                                            ticks: {{ stepSize: 2 }}
                                        }}
                                    }}
                                }}
                            }});
                            break;

                        case 'comparison':
                            // Graphique en secteurs pour la comparaison globale
                            const totalTeam1 = data1.reduce((a,b) => a+b, 0) || 1;
                            const totalTeam2 = data2.reduce((a,b) => a+b, 0) || 1;
                            const totalBoth = totalTeam1 + totalTeam2;

                            charts.comparison = new Chart(ctx, {{
                                type: 'doughnut',
                                data: {{
                                    labels: ['{team1}', '{team2}', 'Équilibré'],
                                    datasets: [{{
                                        data: [
                                            Math.round((totalTeam1 / totalBoth) * 100),
                                            Math.round((totalTeam2 / totalBoth) * 100),
                                            Math.round(Math.abs(totalTeam1 - totalTeam2) / totalBoth * 20)
                                        ],
                                        backgroundColor: [
                                            colors.team1[0],
                                            colors.team2[0],
                                            colors.accent[1]
                                        ],
                                        borderWidth: 3,
                                        borderColor: '#fff'
                                    }}]
                                }},
                                options: {{
                                    responsive: true,
                                    plugins: {{
                                        title: {{ display: true, text: '⚖️ Répartition des Forces', font: {{ size: 16 }} }},
                                        legend: {{ position: 'bottom' }},
                                        tooltip: {{
                                            callbacks: {{
                                                label: function(context) {{
                                                    return context.label + ': ' + context.parsed + '%';
                                                }}
                                            }}
                                        }}
                                    }}
                                }}
                            }});
                            break;

                        case 'aiPredictions':
                            // Système de prédiction IA unifié
                            const aiData = generateUnifiedAIPredictions(data1, data2);

                            charts.aiPredictions = new Chart(ctx, {{
                                type: 'bar',
                                data: {{
                                    labels: ['Statistique', 'Analyse Cotes', 'Machine Learning', 'Analyse Forme', 'CONSENSUS IA'],
                                    datasets: [
                                        {{
                                            label: 'Probabilité {team1} (%)',
                                            data: aiData.team1Probabilities,
                                            backgroundColor: colors.team1[0],
                                            borderColor: colors.team1[0],
                                            borderWidth: 2
                                        }},
                                        {{
                                            label: 'Probabilité {team2} (%)',
                                            data: aiData.team2Probabilities,
                                            backgroundColor: colors.team2[0],
                                            borderColor: colors.team2[0],
                                            borderWidth: 2
                                        }},
                                        {{
                                            label: 'Probabilité Match Nul (%)',
                                            data: aiData.drawProbabilities,
                                            backgroundColor: colors.accent[0],
                                            borderColor: colors.accent[0],
                                            borderWidth: 2
                                        }}
                                    ]
                                }},
                                options: {{
                                    responsive: true,
                                    plugins: {{
                                        title: {{ display: true, text: '🤖 Délibération Collective - Tous les Systèmes Votent Ensemble', font: {{ size: 16 }} }},
                                        legend: {{ position: 'top' }}
                                    }},
                                    scales: {{
                                        y: {{
                                            beginAtZero: true,
                                            max: 100,
                                            title: {{ display: true, text: 'Probabilité (%)' }}
                                        }}
                                    }},
                                    animation: {{
                                        duration: 2000,
                                        easing: 'easeInOutQuart'
                                    }}
                                }}
                            }});

                            // Afficher le résumé unifié des prédictions
                            displayPredictionSummary(aiData);
                            break;

                        case 'scenarios':
                            // Simulation de scénarios de match
                            const scenarioData = runMatchSimulation();

                            charts.scenarios = new Chart(ctx, {{
                                type: 'line',
                                data: {{
                                    labels: scenarioData.timeline,
                                    datasets: [
                                        {{
                                            label: 'Probabilité Victoire {team1}',
                                            data: scenarioData.team1Evolution,
                                            borderColor: colors.team1[0],
                                            backgroundColor: colors.team1[1],
                                            tension: 0.4,
                                            fill: true
                                        }},
                                        {{
                                            label: 'Probabilité Victoire {team2}',
                                            data: scenarioData.team2Evolution,
                                            borderColor: colors.team2[0],
                                            backgroundColor: colors.team2[1],
                                            tension: 0.4,
                                            fill: true
                                        }}
                                    ]
                                }},
                                options: {{
                                    responsive: true,
                                    plugins: {{
                                        title: {{ display: true, text: '🎲 Évolution des Probabilités en Temps Réel', font: {{ size: 16 }} }},
                                        legend: {{ position: 'top' }}
                                    }},
                                    scales: {{
                                        y: {{
                                            beginAtZero: true,
                                            max: 100,
                                            title: {{ display: true, text: 'Probabilité (%)' }}
                                        }},
                                        x: {{
                                            title: {{ display: true, text: 'Temps de jeu (minutes)' }}
                                        }}
                                    }}
                                }}
                            }});
                            break;
                    }}
                }}

                // Système de prédiction IA unifié
                function generateUnifiedAIPredictions(data1, data2) {{
                    const total1 = data1.reduce((a,b) => a+b, 0) || 1;
                    const total2 = data2.reduce((a,b) => a+b, 0) || 1;

                    // Système 1: Algorithme statistique
                    const statProb1 = Math.min(85, Math.max(15, (total1 / (total1 + total2)) * 100));
                    const statProb2 = Math.min(85, Math.max(15, (total2 / (total1 + total2)) * 100));
                    const statDraw = Math.max(10, 100 - statProb1 - statProb2);

                    // Système 2: Analyse des cotes (simulation)
                    const oddsProb1 = Math.min(80, Math.max(20, statProb1 + Math.random() * 20 - 10));
                    const oddsProb2 = Math.min(80, Math.max(20, statProb2 + Math.random() * 20 - 10));
                    const oddsDraw = Math.max(15, 100 - oddsProb1 - oddsProb2);

                    // Système 3: Machine Learning (simulation avancée)
                    const mlProb1 = Math.min(90, Math.max(10, statProb1 + Math.random() * 30 - 15));
                    const mlProb2 = Math.min(90, Math.max(10, statProb2 + Math.random() * 30 - 15));
                    const mlDraw = Math.max(5, 100 - mlProb1 - mlProb2);

                    // Système 4: Analyse de forme (simulation)
                    const formeProb1 = Math.min(85, Math.max(15, statProb1 + Math.random() * 25 - 12.5));
                    const formeProb2 = Math.min(85, Math.max(15, statProb2 + Math.random() * 25 - 12.5));
                    const formeDraw = Math.max(10, 100 - formeProb1 - formeProb2);

                    // Consensus IA unifié (moyenne pondérée avec poids optimisés)
                    const consensusProb1 = (statProb1 * 0.25 + oddsProb1 * 0.35 + mlProb1 * 0.25 + formeProb1 * 0.15);
                    const consensusProb2 = (statProb2 * 0.25 + oddsProb2 * 0.35 + mlProb2 * 0.25 + formeProb2 * 0.15);
                    const consensusDraw = (statDraw * 0.25 + oddsDraw * 0.35 + mlDraw * 0.25 + formeDraw * 0.15);

                    // Identifier les 2 meilleures options
                    const options = [
                        {{ name: '{team1}', prob: consensusProb1, type: 'team1' }},
                        {{ name: '{team2}', prob: consensusProb2, type: 'team2' }},
                        {{ name: 'Match Nul', prob: consensusDraw, type: 'draw' }}
                    ].sort((a, b) => b.prob - a.prob);

                    const option1 = options[0];
                    const option2 = options[1];

                    return {{
                        team1Probabilities: [statProb1, oddsProb1, mlProb1, formeProb1, consensusProb1],
                        team2Probabilities: [statProb2, oddsProb2, mlProb2, formeProb2, consensusProb2],
                        drawProbabilities: [statDraw, oddsDraw, mlDraw, formeDraw, consensusDraw],
                        consensus: {{
                            team1: consensusProb1,
                            team2: consensusProb2,
                            draw: consensusDraw,
                            confidence: Math.min(95, Math.max(60, 75 + Math.random() * 20))
                        }},
                        topOptions: {{
                            option1: {{ ...option1, confidence: Math.min(95, option1.prob * 0.9) }},
                            option2: {{ ...option2, confidence: Math.min(90, option2.prob * 0.85) }}
                        }}
                    }};
                }}

                // Fonction de compatibilité (garde l'ancien nom)
                function generateAIPredictions(data1, data2) {{
                    return generateUnifiedAIPredictions(data1, data2);
                }}

                function displayPredictionSummary(aiData) {{
                    const summary = document.getElementById('predictionSummary');

                    // Vérifier si nous avons les nouvelles données unifiées
                    if (aiData.topOptions) {{
                        displayUnifiedPredictionSummary(aiData);
                        return;
                    }}

                    // Affichage classique pour compatibilité
                    const winner = aiData.consensus.team1 > aiData.consensus.team2 ? '{team1}' : '{team2}';
                    const winnerProb = Math.max(aiData.consensus.team1, aiData.consensus.team2);

                    summary.innerHTML = `
                        <div class="prediction-item">
                            <span class="prediction-label">🏆 Vainqueur Prédit:</span>
                            <span class="prediction-value">${{winner}} (${{winnerProb.toFixed(1)}}%)</span>
                        </div>
                        <div class="confidence-bar">
                            <div class="confidence-fill" style="width: ${{aiData.consensus.confidence}}%"></div>
                        </div>
                        <div class="prediction-item">
                            <span class="prediction-label">🎯 Confiance IA:</span>
                            <span class="prediction-value">${{aiData.consensus.confidence.toFixed(1)}}%</span>
                        </div>
                        <div class="prediction-item">
                            <span class="prediction-label">⚖️ Probabilité Match Nul:</span>
                            <span class="prediction-value">${{aiData.consensus.draw.toFixed(1)}}%</span>
                        </div>
                    `;
                }}

                function displayUnifiedPredictionSummary(aiData) {{
                    const summary = document.getElementById('predictionSummary');

                    // Simuler une décision collective des systèmes
                    const collectiveDecision = simulateCollectiveDecision(aiData);

                    summary.innerHTML = `
                        <div style="text-align: center; margin-bottom: 20px;">
                            <h4 style="color: white; margin-bottom: 15px;">🤖 DÉCISION COLLECTIVE DES SYSTÈMES IA</h4>
                            <p style="font-size: 14px; opacity: 0.9; margin: 0;">Tous les algorithmes délibèrent ensemble pour une décision unique</p>
                        </div>

                        <div class="prediction-item" style="background: rgba(255,255,255,0.15); border-radius: 12px; margin-bottom: 15px; padding: 15px;">
                            <div style="text-align: center; margin-bottom: 10px;">
                                <span style="font-size: 24px;">${{collectiveDecision.icon}}</span>
                                <h5 style="color: white; margin: 5px 0;">${{collectiveDecision.status}}</h5>
                            </div>

                            <div style="text-align: center; margin-bottom: 15px;">
                                <div style="font-size: 18px; font-weight: bold; margin-bottom: 5px;">
                                    ${{collectiveDecision.decision}}
                                </div>
                                <div style="font-size: 14px; opacity: 0.9;">
                                    Cote: ${{collectiveDecision.odds}} | Confiance: ${{collectiveDecision.confidence}}%
                                </div>
                            </div>

                            <div class="confidence-bar" style="margin: 10px 0;">
                                <div class="confidence-fill" style="width: ${{collectiveDecision.confidence}}%; background: ${{collectiveDecision.confidenceColor}};"></div>
                            </div>

                            <div style="text-align: center; margin-top: 15px; padding-top: 15px; border-top: 1px solid rgba(255,255,255,0.3);">
                                <div style="font-weight: bold; margin-bottom: 8px;">🎯 ACTION RECOMMANDÉE:</div>
                                <div style="font-size: 16px; color: ${{collectiveDecision.actionColor}};">
                                    ${{collectiveDecision.action}}
                                </div>
                            </div>
                        </div>

                        <div class="prediction-item" style="background: rgba(255,255,255,0.1); border-radius: 8px; padding: 12px;">
                            <div style="text-align: center; margin-bottom: 10px;">
                                <strong>📊 VOTES DES SYSTÈMES:</strong>
                            </div>
                            <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; font-size: 14px;">
                                ${{collectiveDecision.votes.map(vote => `
                                    <div style="display: flex; justify-content: space-between; align-items: center;">
                                        <span>${{vote.system}}:</span>
                                        <span>${{vote.vote}}</span>
                                    </div>
                                `).join('')}}
                            </div>
                        </div>
                    `;
                }}

                function simulateCollectiveDecision(aiData) {{
                    const option1 = aiData.topOptions.option1;
                    const option2 = aiData.topOptions.option2;

                    // Simuler les votes des 4 systèmes
                    const systems = ['Statistique', 'Cotes', 'ML', 'Forme'];
                    const votes = [];
                    let votesForOption1 = 0;

                    systems.forEach(system => {{
                        // Probabilité de voter pour option1 basée sur sa probabilité
                        const voteForOption1 = Math.random() < (option1.prob / 100);
                        if (voteForOption1) {{
                            votesForOption1++;
                            votes.push({{ system, vote: `✅ ${{option1.name}}` }});
                        }} else {{
                            votes.push({{ system, vote: `🔄 ${{option2.name}}` }});
                        }}
                    }});

                    // Déterminer le type de consensus
                    let status, icon, confidence, confidenceColor, action, actionColor;

                    if (votesForOption1 >= 4) {{
                        status = "CONSENSUS UNANIME";
                        icon = "🎯";
                        confidence = Math.min(95, option1.confidence + 15);
                        confidenceColor = "linear-gradient(90deg, #27ae60, #2ecc71)";
                        action = "MISE FORTEMENT RECOMMANDÉE";
                        actionColor = "#27ae60";
                    }} else if (votesForOption1 >= 3) {{
                        status = "MAJORITÉ FORTE";
                        icon = "✅";
                        confidence = Math.min(90, option1.confidence + 10);
                        confidenceColor = "linear-gradient(90deg, #2980b9, #3498db)";
                        action = "MISE RECOMMANDÉE";
                        actionColor = "#2980b9";
                    }} else if (votesForOption1 >= 2) {{
                        status = "MAJORITÉ SIMPLE";
                        icon = "⚖️";
                        confidence = Math.min(75, option1.confidence);
                        confidenceColor = "linear-gradient(90deg, #f39c12, #e67e22)";
                        action = "MISE MODÉRÉE";
                        actionColor = "#f39c12";
                    }} else {{
                        status = "SYSTÈMES DIVISÉS";
                        icon = "🤔";
                        confidence = Math.min(60, Math.max(option1.confidence, option2.confidence));
                        confidenceColor = "linear-gradient(90deg, #e74c3c, #c0392b)";
                        action = "PRUDENCE RECOMMANDÉE";
                        actionColor = "#e74c3c";
                    }}

                    const chosenOption = votesForOption1 >= 2 ? option1 : option2;

                    return {{
                        status,
                        icon,
                        decision: chosenOption.name,
                        odds: chosenOption.prob ? (1 / (chosenOption.prob / 100)).toFixed(2) : 'N/A',
                        confidence: confidence.toFixed(1),
                        confidenceColor,
                        action,
                        actionColor,
                        votes
                    }};
                }}

                function getRecommendationText(option1, option2) {{
                    const diff = option1.prob - option2.prob;

                    if (diff > 25) {{
                        return `Mise principale sur ${{option1.name}}`;
                    }} else if (diff > 15) {{
                        return `Favoriser ${{option1.name}}, surveiller ${{option2.name}}`;
                    }} else if (diff > 8) {{
                        return `Combinaison équilibrée possible`;
                    }} else {{
                        return `Match très ouvert, prudence recommandée`;
                    }}
                }}

                function runMatchSimulation() {{
                    const timeline = [];
                    const team1Evolution = [];
                    const team2Evolution = [];

                    // Simulation minute par minute
                    for (let minute = 0; minute <= 90; minute += 10) {{
                        timeline.push(minute);

                        // Facteurs d'évolution
                        const fatigue = minute / 90;
                        const pressure = minute > 70 ? (minute - 70) / 20 : 0;

                        // Probabilités évolutives
                        let prob1 = 45 + Math.sin(minute / 30) * 15 + Math.random() * 10 - 5;
                        let prob2 = 35 + Math.cos(minute / 25) * 10 + Math.random() * 10 - 5;

                        // Ajustements selon le contexte
                        if (minute > 60) {{
                            prob1 += pressure * 10;
                            prob2 -= fatigue * 5;
                        }}

                        team1Evolution.push(Math.min(80, Math.max(20, prob1)));
                        team2Evolution.push(Math.min(80, Math.max(20, prob2)));
                    }}

                    return {{ timeline, team1Evolution, team2Evolution }};
                }}

                function runSimulation() {{
                    if (charts.scenarios) {{
                        charts.scenarios.destroy();
                        createChart('scenarios');
                    }}
                }}

                function showProbabilities() {{
                    const finalProb1 = charts.scenarios.data.datasets[0].data.slice(-1)[0];
                    const finalProb2 = charts.scenarios.data.datasets[1].data.slice(-1)[0];
                    const drawProb = 100 - finalProb1 - finalProb2;

                    alert(`📊 Probabilités Finales:\\n\\n🔵 {team1}: ${{finalProb1.toFixed(1)}}%\\n🔴 {team2}: ${{finalProb2.toFixed(1)}}%\\n⚪ Match Nul: ${{drawProb.toFixed(1)}}%`);
                }}

                // Fonction pour changer de catégorie de prédiction
                function showPredictionCategory(category) {{
                    // Masquer tous les conteneurs
                    document.querySelectorAll('.prediction-container').forEach(c => c.classList.remove('active'));
                    document.querySelectorAll('.pred-tab-btn').forEach(b => b.classList.remove('active'));

                    // Afficher le conteneur sélectionné
                    document.getElementById(category + '-container').classList.add('active');
                    event.target.classList.add('active');
                }}

                // Données des prédictions générées côté serveur (toutes les prédictions pour le centre spécialisé)
                const predictionsData = [
                    {''.join([f'''{{
                        nom: "{p['nom']}",
                        valeur: "{p['valeur']}",
                        cote: {p['cote']}
                    }},''' for p in paris_alternatifs])}
                ];

                // Fonction pour organiser les prédictions par catégorie
                function organizePredictions() {{
                    console.log('📊 Données de prédictions:', predictionsData);

                    // Catégoriser les prédictions
                    const categories = {{
                        'pair-impair': [],
                        'corners': [],
                        'mi-temps': [],
                        'handicaps': [],
                        'totaux': [],
                        'autres': []
                    }};

                    predictionsData.forEach(pred => {{
                        const nom = pred.nom.toLowerCase();
                        console.log('🔍 Analyse prédiction:', nom);

                        // Catégorisation améliorée
                        if (nom.includes('pair') || nom.includes('impair')) {{
                            categories['pair-impair'].push(pred);
                            console.log('✅ Pair/Impair:', nom);
                        }} else if (nom.includes('corner')) {{
                            categories['corners'].push(pred);
                            console.log('✅ Corners:', nom);
                        }} else if (nom.includes('mi-temps') || nom.includes('mi temps') || nom.includes('(1ère') || nom.includes('(2ème') || nom.includes('première') || nom.includes('deuxième')) {{
                            categories['mi-temps'].push(pred);
                            console.log('✅ Mi-temps:', nom);
                        }} else if (nom.includes('handicap')) {{
                            categories['handicaps'].push(pred);
                            console.log('✅ Handicap:', nom);
                        }} else if (nom.includes('plus de') || nom.includes('moins de') || nom.includes('over') || nom.includes('under') || (nom.includes('total') && nom.includes('but'))) {{
                            categories['totaux'].push(pred);
                            console.log('✅ Totaux:', nom);
                        }} else {{
                            categories['autres'].push(pred);
                            console.log('✅ Autres:', nom);
                        }}
                    }});

                    // Remplir chaque catégorie
                    Object.keys(categories).forEach(category => {{
                        const container = document.getElementById(category + '-content');
                        if (container) {{
                            if (categories[category].length === 0) {{
                                container.innerHTML = '<tr><td colspan="5" style="text-align: center; color: #666; font-style: italic;">Aucune prédiction disponible pour cette catégorie</td></tr>';
                            }} else {{
                                container.innerHTML = categories[category].map(pred => {{
                                    const probability = calculateProbability(pred.cote);
                                    const badge = getProbabilityBadge(probability);
                                    const predictionText = generateSmartPrediction(pred, '{team1}', '{team2}');

                                    return `
                                        <tr>
                                            <td><strong>${{pred.nom}}</strong></td>
                                            <td>${{pred.valeur || '–'}}</td>
                                            <td><span style="font-weight: bold; color: #2980b9;">${{pred.cote}}</span></td>
                                            <td>${{predictionText}}</td>
                                            <td>
                                                <div class="probability-bar">
                                                    <div class="probability-fill" style="width: ${{probability}}%"></div>
                                                </div>
                                                <span class="prediction-badge ${{badge.class}}">${{probability.toFixed(1)}}%</span>
                                            </td>
                                        </tr>
                                    `;
                                }}).join('');
                            }}
                        }}
                    }});

                    // Afficher le nombre de prédictions par catégorie dans les onglets
                    Object.keys(categories).forEach(category => {{
                        const tabBtn = document.querySelector(`[onclick="showPredictionCategory('${{category}}')"]`);
                        if (tabBtn) {{
                            const count = categories[category].length;
                            const originalText = tabBtn.textContent.split(' (')[0];
                            tabBtn.textContent = `${{originalText}} (${{count}})`;
                        }}
                    }});
                }}

                // Calculer la probabilité basée sur la cote
                function calculateProbability(cote) {{
                    return Math.min(95, Math.max(5, (1 / parseFloat(cote)) * 100));
                }}

                // Obtenir le badge de probabilité
                function getProbabilityBadge(probability) {{
                    if (probability >= 70) return {{ class: 'badge-high', text: 'Élevée' }};
                    if (probability >= 40) return {{ class: 'badge-medium', text: 'Moyenne' }};
                    return {{ class: 'badge-low', text: 'Faible' }};
                }}

                // Générer une prédiction intelligente
                function generateSmartPrediction(pred, team1, team2) {{
                    const nom = pred.nom.toLowerCase();
                    const cote = parseFloat(pred.cote);

                    if (nom.includes('pair')) {{
                        return cote < 2.0 ? "🔢 Résultat pair très probable" : "🔢 Résultat pair possible";
                    }} else if (nom.includes('impair')) {{
                        return cote < 2.0 ? "🔢 Résultat impair très probable" : "🔢 Résultat impair possible";
                    }} else if (nom.includes('corner')) {{
                        return cote < 2.0 ? "⚽ Prédiction corners favorable" : "⚽ Prédiction corners risquée";
                    }} else if (nom.includes('mi-temps')) {{
                        return cote < 2.5 ? "⏰ Prédiction mi-temps solide" : "⏰ Prédiction mi-temps incertaine";
                    }} else if (nom.includes('handicap')) {{
                        return cote < 2.0 ? "⚖️ Handicap avantageux" : "⚖️ Handicap risqué";
                    }} else if (nom.includes('plus de') || nom.includes('moins de')) {{
                        return cote < 1.8 ? "📊 Prédiction totaux très fiable" : "📊 Prédiction totaux modérée";
                    }}

                    return cote < 2.0 ? "✅ Prédiction favorable" : "⚠️ Prédiction risquée";
                }}

                // Initialiser le premier graphique et les prédictions
                document.addEventListener('DOMContentLoaded', function() {{
                    createChart('stats');
                    startAutoRefreshDetails();
                }});

                // Mettre à jour l'aperçu unifié avec décision collective
                function updateUnifiedPreview() {{
                    const preview = document.getElementById('unified-prediction-preview');
                    if (!preview) return;

                    // Simuler l'analyse collective
                    setTimeout(() => {{
                        const aiData = generateUnifiedAIPredictions(data1, data2);
                        const collectiveDecision = simulateCollectiveDecision(aiData);

                        preview.innerHTML = `
                            <div style="text-align: center; margin-bottom: 15px;">
                                <div style="font-size: 32px; margin-bottom: 8px;">${{collectiveDecision.icon}}</div>
                                <div style="font-size: 16px; font-weight: bold; margin-bottom: 5px;">
                                    ${{collectiveDecision.status}}
                                </div>
                                <div style="font-size: 18px; font-weight: bold; color: #fff;">
                                    ${{collectiveDecision.decision}}
                                </div>
                            </div>

                            <div style="display: flex; justify-content: space-around; align-items: center; margin: 15px 0; font-size: 14px;">
                                <div>
                                    <strong>Cote:</strong> ${{collectiveDecision.odds}}
                                </div>
                                <div>
                                    <strong>Confiance:</strong> ${{collectiveDecision.confidence}}%
                                </div>
                            </div>

                            <div style="margin: 15px 0;">
                                <div style="background: rgba(255,255,255,0.2); border-radius: 10px; height: 8px; overflow: hidden;">
                                    <div style="height: 100%; background: ${{collectiveDecision.confidenceColor}}; width: ${{collectiveDecision.confidence}}%; transition: width 1s ease;"></div>
                                </div>
                            </div>

                            <div style="text-align: center; margin-top: 15px; padding-top: 15px; border-top: 1px solid rgba(255,255,255,0.3);">
                                <div style="font-size: 14px; font-weight: bold; color: ${{collectiveDecision.actionColor}};">
                                    🎯 ${{collectiveDecision.action}}
                                </div>
                            </div>
                        `;
                    }}, 1500);
                }}

                // Mettre à jour l'aperçu du système alternatif
                function updateAlternativePreview() {{
                    const preview = document.getElementById('alternative-prediction-preview');
                    if (!preview) return;

                    // Simuler l'analyse spécialisée pour paris alternatifs
                    setTimeout(() => {{
                        // Simuler différents types de paris alternatifs
                        const alternativeTypes = [
                            {{ name: 'Plus de 2.5 buts', category: 'Totaux', confidence: 85, icon: '⚽' }},
                            {{ name: 'Handicap -1 Équipe 1', category: 'Handicaps', confidence: 78, icon: '⚖️' }},
                            {{ name: 'Plus de 9 corners', category: 'Corners', confidence: 72, icon: '🚩' }},
                            {{ name: 'Total buts impair', category: 'Pair/Impair', confidence: 68, icon: '🔢' }}
                        ];

                        // Choisir aléatoirement une option
                        const chosenOption = alternativeTypes[Math.floor(Math.random() * alternativeTypes.length)];

                        // Simuler les votes des systèmes spécialisés
                        const specializedSystems = ['Analyseur Totaux', 'Analyseur Handicaps', 'Analyseur Corners', 'Analyseur Forme'];
                        const votes = specializedSystems.map(system => {{
                            const vote = Math.random() > 0.3; // 70% de chance de voter pour
                            return {{ system: system.replace('Analyseur ', ''), vote: vote ? '✓' : '✗' }};
                        }});

                        const votesFor = votes.filter(v => v.vote === '✓').length;

                        let consensusType, consensusIcon, consensusColor;
                        if (votesFor >= 3) {{
                            consensusType = "CONSENSUS FORT";
                            consensusIcon = "🎯";
                            consensusColor = "#27ae60";
                        }} else if (votesFor >= 2) {{
                            consensusType = "MAJORITÉ";
                            consensusIcon = "✅";
                            consensusColor = "#2980b9";
                        }} else {{
                            consensusType = "DIVISION";
                            consensusIcon = "⚖️";
                            consensusColor = "#f39c12";
                        }}

                        preview.innerHTML = `
                            <div style="text-align: center; margin-bottom: 15px;">
                                <div style="font-size: 32px; margin-bottom: 8px;">${{consensusIcon}}</div>
                                <div style="font-size: 16px; font-weight: bold; margin-bottom: 5px; color: ${{consensusColor}};">
                                    ${{consensusType}} (PARIS ALTERNATIFS)
                                </div>
                                <div style="font-size: 18px; font-weight: bold; color: #fff;">
                                    ${{chosenOption.icon}} ${{chosenOption.name}}
                                </div>
                            </div>

                            <div style="display: flex; justify-content: space-around; align-items: center; margin: 15px 0; font-size: 14px;">
                                <div>
                                    <strong>Catégorie:</strong> ${{chosenOption.category}}
                                </div>
                                <div>
                                    <strong>Confiance:</strong> ${{chosenOption.confidence}}%
                                </div>
                            </div>

                            <div style="margin: 15px 0;">
                                <div style="background: rgba(255,255,255,0.2); border-radius: 10px; height: 8px; overflow: hidden;">
                                    <div style="height: 100%; background: linear-gradient(90deg, ${{consensusColor}}, #fff); width: ${{chosenOption.confidence}}%; transition: width 1s ease;"></div>
                                </div>
                            </div>

                            <div style="text-align: center; margin-top: 15px; padding-top: 15px; border-top: 1px solid rgba(255,255,255,0.3);">
                                <div style="font-size: 12px; margin-bottom: 8px;">
                                    <strong>📊 Votes Systèmes Spécialisés:</strong>
                                </div>
                                <div style="display: flex; justify-content: space-around; font-size: 12px;">
                                    ${{votes.map(v => `<span>${{v.system}}: ${{v.vote}}</span>`).join('')}}
                                </div>
                            </div>
                        `;
                    }}, 2000); // Délai différent pour montrer les deux systèmes
                }}

                // Système de rafraîchissement automatique pour la page de détails
                let detailsRefreshInterval;
                let isRefreshingDetails = false;

                async function silentRefreshDetails() {{
                    if (isRefreshingDetails) return;
                    isRefreshingDetails = true;

                    try {{
                        // Récupérer l'ID du match depuis l'URL
                        const pathParts = window.location.pathname.split('/');
                        const matchId = pathParts[pathParts.length - 1];

                        // Faire la requête AJAX optimisée pour les détails
                        const response = await fetch(`/match/${{matchId}}`, {{
                            method: 'GET',
                            headers: {{
                                'X-Requested-With': 'XMLHttpRequest',
                                'Cache-Control': 'no-cache, no-store, must-revalidate',
                                'Pragma': 'no-cache',
                                'Expires': '0',
                                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
                            }},
                            cache: 'no-store',
                            credentials: 'same-origin',
                            timeout: 10000
                        }});

                        if (response.ok) {{
                            const newContent = await response.text();

                            // Parser le nouveau contenu
                            const parser = new DOMParser();
                            const newDoc = parser.parseFromString(newContent, 'text/html');

                            // Mettre à jour les éléments dynamiques
                            updateMatchDetails(newDoc);

                            // Indicateur visuel discret
                            showDetailsRefreshIndicator();
                        }}
                    }} catch (error) {{
                        console.log('Rafraîchissement détails échoué:', error);
                    }} finally {{
                        isRefreshingDetails = false;
                    }}
                }}

                function updateMatchDetails(newDoc) {{
                    // Mettre à jour le score (chercher dans le titre h1)
                    const currentTitle = document.querySelector('h1');
                    const newTitle = newDoc.querySelector('h1');
                    if (currentTitle && newTitle && currentTitle.textContent !== newTitle.textContent) {{
                        currentTitle.textContent = newTitle.textContent;
                        currentTitle.style.animation = 'pulse 0.5s ease-in-out';
                    }}

                    // Mettre à jour les informations du match
                    const currentMatchInfo = document.querySelector('.match-info');
                    const newMatchInfo = newDoc.querySelector('.match-info');
                    if (currentMatchInfo && newMatchInfo) {{
                        currentMatchInfo.innerHTML = newMatchInfo.innerHTML;
                    }}

                    // Mettre à jour les cotes principales (chercher dans le contenu)
                    const currentOddsSection = document.querySelector('h3:contains("Cotes principales")');
                    const newOddsSection = newDoc.querySelector('h3:contains("Cotes principales")');
                    if (currentOddsSection && newOddsSection) {{
                        const currentOddsContent = currentOddsSection.nextElementSibling;
                        const newOddsContent = newOddsSection.nextElementSibling;
                        if (currentOddsContent && newOddsContent) {{
                            currentOddsContent.innerHTML = newOddsContent.innerHTML;
                        }}
                    }}

                    // Mettre à jour le tableau des paris alternatifs
                    const currentAltTable = document.querySelector('.alt-table');
                    const newAltTable = newDoc.querySelector('.alt-table');
                    if (currentAltTable && newAltTable) {{
                        currentAltTable.innerHTML = newAltTable.innerHTML;
                    }}

                    // Mettre à jour les statistiques et recréer les graphiques
                    const currentStatsTable = document.querySelector('table');
                    const newStatsTable = newDoc.querySelector('table');
                    if (currentStatsTable && newStatsTable) {{
                        // Extraire les nouvelles données pour les graphiques
                        const newRows = newStatsTable.querySelectorAll('tr');
                        if (newRows.length > 1) {{
                            // Recréer tous les graphiques avec les nouvelles données
                            Object.keys(charts).forEach(chartKey => {{
                                if (charts[chartKey]) {{
                                    charts[chartKey].destroy();
                                    delete charts[chartKey];
                                }}
                            }});

                            // Recréer le graphique actuel
                            const activeTab = document.querySelector('.tab-btn.active');
                            if (activeTab) {{
                                const chartType = activeTab.onclick.toString().match(/showChart\\('(.+?)'\\)/)[1];
                                createChart(chartType);
                            }}
                        }}
                    }}
                }}

                function showDetailsRefreshIndicator() {{
                    const indicator = document.createElement('div');
                    indicator.style.cssText = `
                        position: fixed;
                        top: 10px;
                        right: 10px;
                        background: rgba(52, 152, 219, 0.9);
                        color: white;
                        padding: 5px 10px;
                        border-radius: 15px;
                        font-size: 12px;
                        z-index: 9999;
                        opacity: 0;
                        transition: opacity 0.3s ease;
                    `;
                    indicator.textContent = '📊 Données mises à jour';
                    document.body.appendChild(indicator);

                    // Animation d'apparition/disparition
                    setTimeout(() => indicator.style.opacity = '1', 10);
                    setTimeout(() => {{
                        indicator.style.opacity = '0';
                        setTimeout(() => document.body.removeChild(indicator), 300);
                    }}, 2000);
                }}

                function startAutoRefreshDetails() {{
                    if (detailsRefreshInterval) {{
                        clearInterval(detailsRefreshInterval);
                    }}
                    detailsRefreshInterval = setInterval(silentRefreshDetails, 30000); // 30 secondes
                }}

                function stopAutoRefreshDetails() {{
                    if (detailsRefreshInterval) {{
                        clearInterval(detailsRefreshInterval);
                        detailsRefreshInterval = null;
                    }}
                }}

                // Gestion de la visibilité de la page
                document.addEventListener('visibilitychange', function() {{
                    if (document.hidden) {{
                        stopAutoRefreshDetails();
                    }} else {{
                        startAutoRefreshDetails();
                    }}
                }});

                // Arrêter avant de quitter la page
                window.addEventListener('beforeunload', function() {{
                    stopAutoRefreshDetails();
                }});
            </script>

            <style>
                @keyframes pulse {{
                    0% {{ transform: scale(1); }}
                    50% {{ transform: scale(1.05); }}
                    100% {{ transform: scale(1); }}
                }}
            </style>
        </body></html>
        '''
    except Exception as e:
        app.logger.exception("Erreur lors de l'affichage des détails du match %s", match_id)
        return match_feed_unavailable_page(url_for('match_details', match_id=match_id), "Les détails du match")

# ========== TEMPLATES ADMIN & UTILISATEURS ==========
# La connexion administrateur utilise la page commune /login.
ADMIN_DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Admin Dashboard - ORACXPRED</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            padding: 20px;
        }
        .header {
            background: white;
            border-radius: 20px;
            padding: 30px;
            margin-bottom: 30px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.2);
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 20px;
        }
        .header h1 {
            color: #333;
            font-size: 36px;
            font-weight: 700;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        .top-links {
            display: flex;
            gap: 15px;
            flex-wrap: wrap;
        }
        .top-links a {
            padding: 12px 24px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            text-decoration: none;
            border-radius: 12px;
            font-weight: 600;
            transition: all 0.3s;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.3);
        }
        .top-links a:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.5);
        }
        .stats-bar {
            display: flex;
            gap: 20px;
            margin-bottom: 30px;
            flex-wrap: wrap;
        }
        .stat-card {
            background: white;
            border-radius: 16px;
            padding: 25px;
            flex: 1;
            min-width: 200px;
            box-shadow: 0 8px 30px rgba(0,0,0,0.1);
            text-align: center;
            animation: fadeIn 0.5s ease-out;
        }
        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(20px); }
            to { opacity: 1; transform: translateY(0); }
        }
        .stat-number {
            font-size: 42px;
            font-weight: 700;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        .stat-label {
            color: #666;
            font-size: 14px;
            margin-top: 8px;
            font-weight: 600;
        }
        .table-container {
            background: white;
            border-radius: 20px;
            padding: 30px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.2);
            overflow-x: auto;
        }
        table { 
            width: 100%;
            border-collapse: collapse;
        }
        th, td { 
            padding: 16px;
            text-align: left;
            border-bottom: 1px solid #f0f0f0;
        }
        th { 
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            font-weight: 600;
            font-size: 14px;
            text-transform: uppercase;
            letter-spacing: 1px;
        }
        tr:hover {
            background: #f8f9ff;
            transition: background 0.2s;
        }
        .avatar { 
            width: 50px;
            height: 50px;
            border-radius: 50%;
            object-fit: cover;
            border: 3px solid #e0e0e0;
            box-shadow: 0 2px 8px rgba(0,0,0,0.1);
        }
        .default-avatar {
            width: 50px;
            height: 50px;
            border-radius: 50%;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            display: flex;
            align-items: center;
            justify-content: center;
            color: white;
            font-size: 20px;
            font-weight: 700;
        }
        .badge-admin { 
            background: linear-gradient(135deg, #4caf50 0%, #45a049 100%);
            color: white;
            padding: 6px 14px;
            border-radius: 20px;
            font-size: 12px;
            font-weight: 600;
            display: inline-block;
            box-shadow: 0 2px 8px rgba(76, 175, 80, 0.3);
        }
        .badge-user { 
            background: linear-gradient(135deg, #2196f3 0%, #1976d2 100%);
            color: white;
            padding: 6px 14px;
            border-radius: 20px;
            font-size: 12px;
            font-weight: 600;
            display: inline-block;
            box-shadow: 0 2px 8px rgba(33, 150, 243, 0.3);
        }
        .actions { 
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
        }
        .btn { 
            padding: 8px 16px;
            border-radius: 8px;
            border: none;
            cursor: pointer;
            font-size: 13px;
            font-weight: 600;
            transition: all 0.3s;
        }
        .btn-danger { 
            background: linear-gradient(135deg, #f44336 0%, #d32f2f 100%);
            color: white;
            box-shadow: 0 2px 8px rgba(244, 67, 54, 0.3);
        }
        .btn-danger:hover {
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(244, 67, 54, 0.5);
        }
        .btn-toggle { 
            background: linear-gradient(135deg, #2196f3 0%, #1976d2 100%);
            color: white;
            box-shadow: 0 2px 8px rgba(33, 150, 243, 0.3);
        }
        .btn-toggle:hover {
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(33, 150, 243, 0.5);
        }
        .empty-state {
            text-align: center;
            padding: 60px 20px;
            color: #999;
        }
        .empty-state-icon {
            font-size: 64px;
            margin-bottom: 20px;
        }
        @media (max-width: 768px) {
            .header { flex-direction: column; text-align: center; }
            .header h1 { font-size: 28px; }
            table { font-size: 14px; }
            th, td { padding: 12px 8px; }
            .actions { flex-direction: column; }
            .btn { width: 100%; }
        }
    </style>
</head>
<body>
    <div class="header">
        <h1>🛡️ Panel Administration ORACXPRED</h1>
        <div class="top-links">
            <a href="/">← Retour au site</a>
            <a href="/admin/users">👥 Gestion des comptes</a>
            <a href="/admin/notifications">🔔 Notifications</a>
            <a href="/admin/logout">Déconnexion</a>
        </div>
    </div>
    
    <div class="stats-bar">
        <div class="stat-card">
            <div class="stat-number">{{ active_users }}</div>
            <div class="stat-label">Utilisateurs actifs</div>
        </div>
        <div class="stat-card">
            <div class="stat-number">{{ total_credits }}</div>
            <div class="stat-label">Crédits en circulation</div>
        </div>
        <div class="stat-card">
            <div class="stat-number">{{ new_users_today }}</div>
            <div class="stat-label">Nouveaux comptes aujourd’hui</div>
        </div>
        <div class="stat-card">
            <div class="stat-number">{{ inactive_users }}</div>
            <div class="stat-label">Comptes désactivés</div>
        </div>
        <div class="stat-card">
            <div class="stat-number">{{ unread_notifications }}</div>
            <div class="stat-label">Notifications à traiter</div>
        </div>
    </div>
    
    <div class="table-container">
        {% if users %}
        <table>
            <thead>
                <tr>
                    <th>ID</th>
                    <th>Avatar</th>
                    <th>Username</th>
                    <th>Email</th>
                    <th>Rôle</th>
                    <th>Prédictions disponibles</th>
                    <th>Créé le</th>
                    <th>Dernière connexion</th>
                    <th>Dernière activité</th>
                    <th>Statut</th>
                    <th>Actions</th>
                </tr>
            </thead>
            <tbody>
                {% for u in users %}
                <tr>
                    <td><strong>#{{ u.id }}</strong></td>
                    <td>
                        {% if u.has_profile_photo_data or u.profile_photo %}
                            <img src="{{ url_for('user.profile_avatar', user_id=u.id) }}" alt="avatar" class="avatar">
                        {% else %}
                            <img src="{{ url_for('static', filename='assets/oracxpred-icon-192.webp') }}" alt="Logo ORACXPRED" class="avatar default-avatar-image">
                        {% endif %}
                    </td>
                    <td><strong>{{ u.username }}</strong></td>
                <td>{{ u.email or '—' }}</td>
                <td>
                    {% if u.is_admin %}
                        <span class="badge-admin">👑 Admin</span>
                    {% else %}
                        <span class="badge-user">👤 User</span>
                    {% endif %}
                </td>
                <td>
                    <strong>{{ credit_balances.get(u.id, 0) }}</strong>
                </td>
                <td>{{ u.created_at.strftime('%d/%m/%Y') if u.created_at else '—' }}</td>
                <td>{% if u.last_login_at %}<time data-utc="{{ u.last_login_at.isoformat() }}Z">{{ u.last_login_at.strftime('%d/%m/%Y %H:%M') }}</time>{% else %}Jamais{% endif %}</td>
                <td>{% if u.last_seen_at %}<time data-utc="{{ u.last_seen_at.isoformat() }}Z">{{ u.last_seen_at.strftime('%d/%m/%Y %H:%M') }}</time>{% else %}—{% endif %}</td>
                <td>{% if u.is_active %}<span class="badge-user">Actif</span>{% else %}<span class="badge-admin">Désactivé</span>{% endif %}</td>
                <td class="actions">
                    {% if not u.is_admin %}
                    <form method="post" action="/admin/user/{{ u.id }}/toggle_active" style="display:inline;">
                        <button class="btn btn-toggle" type="submit">{% if u.is_active %}⏸ Désactiver{% else %}▶ Réactiver{% endif %}</button>
                    </form>
                    <form method="post" action="/admin/user/{{ u.id }}/reset-free-prediction" style="display:inline;">
                        <button class="btn btn-toggle admin-action--trial" type="submit">🎯 Réinitialiser l’essai</button>
                    </form>
                    {% endif %}
                    {% if not u.is_admin %}<form method="post" action="/admin/user/{{ u.id }}/add-prediction-credits" style="display:inline;">
                        <input type="hidden" name="return_to" value="/admin/dashboard">
                        <button class="btn btn-toggle admin-action--credit" type="submit" name="credits" value="10">+10 · 750 FCFA</button>
                        <button class="btn btn-toggle admin-action--credit" type="submit" name="credits" value="20">+20 · 1500 FCFA</button>
                    </form>{% endif %}
                    {% if not u.is_admin %}<form method="post" action="/admin/user/{{ u.id }}/add-prediction-credits" style="display:inline;">
                        <input type="hidden" name="return_to" value="/admin/dashboard">
                        <input type="number" name="custom_credits" min="1" max="1000" placeholder="Crédits personnalisés" required>
                        <button class="btn btn-toggle admin-action--custom" type="submit">Ajouter après accord</button>
                    </form>{% endif %}
                    {% if not u.is_admin %}<form method="post" action="/admin/user/{{ u.id }}/remove-prediction-credits" style="display:inline;">
                        <input type="hidden" name="return_to" value="/admin/dashboard">
                        <input type="number" name="credits" min="1" max="1000" placeholder="Crédits à retirer" required>
                        <button class="btn btn-danger" type="submit" onclick="return confirm('Retirer ces crédits ?')">Retirer</button>
                    </form>{% endif %}
                    {% if not u.is_admin %}
                    <form method="post" action="/admin/user/{{ u.id }}/delete" style="display:inline;">
                        <button class="btn btn-danger" type="submit" onclick="return confirm('Êtes-vous sûr de vouloir supprimer cet utilisateur ?')">🗑️ Supprimer</button>
                    </form>
                    {% endif %}
                    <form method="post" action="/admin/user/{{ u.id }}/toggle_admin" style="display:inline;">
                        <button class="btn btn-toggle admin-action--role" type="submit">
                            {% if u.is_admin %}⬇️ Retirer Admin{% else %}⬆️ Rendre Admin{% endif %}
                        </button>
                    </form>
                </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
        {% else %}
        <div class="empty-state">
            <div class="empty-state-icon">👥</div>
            <h2>Aucun utilisateur</h2>
            <p>Il n'y a pas encore d'utilisateurs dans le système.</p>
        </div>
        {% endif %}
    </div>
<script>
// Les heures sont stockées en UTC : l'administrateur doit voir l'heure de son appareil.
document.querySelectorAll('time[data-utc]').forEach(function (node) {
    var date = new Date(node.getAttribute('data-utc'));
    if (!date || isNaN(date.getTime())) return;
    node.textContent = date.toLocaleString('fr-FR', {
        day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit'
    });
    node.title = 'Heure locale de votre appareil';
});
</script>
</body>
</html>"""

USER_REGISTER_TEMPLATE = """<!DOCTYPE html>
<html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Inscription - ORACXPRED</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            display: flex;
            justify-content: center;
            align-items: center;
            padding: 20px;
        }
        .logo-container {
            text-align: center;
            margin-bottom: 30px;
        }
        .logo-main {
            font-size: 56px;
            font-weight: 900;
            color: #fff;
            text-shadow: 0 4px 20px rgba(0,0,0,0.3);
            letter-spacing: 4px;
            margin-bottom: 8px;
        }
        .logo-sub {
            font-size: 28px;
            font-weight: 300;
            color: rgba(255,255,255,0.9);
            text-shadow: 0 2px 10px rgba(0,0,0,0.2);
            letter-spacing: 6px;
        }
        .container { 
            background: white;
            padding: 40px;
            border-radius: 24px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
            max-width: 500px;
            width: 100%;
            animation: slideUp 0.5s ease-out;
        }
        @keyframes slideUp {
            from {
                opacity: 0;
                transform: translateY(30px);
            }
            to {
                opacity: 1;
                transform: translateY(0);
            }
        }
        h2 { 
            text-align: center;
            margin-bottom: 30px;
            color: #333;
            font-size: 32px;
            font-weight: 700;
        }
        .form-group { 
            margin-bottom: 20px;
        }
        label { 
            display: block;
            margin-bottom: 8px;
            color: #555;
            font-weight: 600;
            font-size: 14px;
        }
        input[type="text"], 
        input[type="password"],
        input[type="email"] { 
            width: 100%;
            padding: 14px 16px;
            border: 2px solid #e0e0e0;
            border-radius: 12px;
            font-size: 16px;
            transition: all 0.3s;
        }
        input[type="text"]:focus,
        input[type="password"]:focus,
        input[type="email"]:focus {
            outline: none;
            border-color: #667eea;
            box-shadow: 0 0 0 4px rgba(102, 126, 234, 0.1);
        }
        .btn { 
            width: 100%;
            padding: 16px;
            border: none;
            border-radius: 12px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            font-weight: 600;
            font-size: 18px;
            cursor: pointer;
            margin-top: 10px;
            transition: all 0.3s;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.3);
        }
        .btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.5);
        }
        .error { 
            background: linear-gradient(135deg, #ff6b6b 0%, #ee5a6f 100%);
            color: white;
            padding: 14px;
            border-radius: 12px;
            margin-bottom: 20px;
            text-align: center;
            font-weight: 600;
            box-shadow: 0 4px 15px rgba(255, 107, 107, 0.3);
        }
        .links { 
            text-align: center;
            margin-top: 25px;
            padding-top: 25px;
            border-top: 2px solid #f0f0f0;
        }
        .links a { 
            color: #667eea;
            text-decoration: none;
            font-weight: 600;
            font-size: 15px;
            transition: all 0.3s;
        }
        .links a:hover {
            text-decoration: underline;
            color: #764ba2;
        }
        .back-link {
            text-align: center;
            margin-top: 20px;
        }
        .back-link a {
            color: rgba(255,255,255,0.9);
            text-decoration: none;
            font-size: 14px;
        }
        .back-link a:hover {
            text-decoration: underline;
        }
        @media (max-width: 600px) {
            .logo-main { font-size: 40px; }
            .logo-sub { font-size: 20px; }
            .container { padding: 30px 20px; }
        }
    </style>
</head>
<body>
    <div>
        <div class="logo-container">
            <div class="logo-main">ORACXPRED</div>
            <div class="logo-sub">METAPHORE</div>
        </div>
        <div class="container">
            <h2>📝 Créer un compte</h2>
            <div style="margin-bottom:20px;padding:15px 17px;border-radius:14px;background:#f4f5ff;border:1px solid #e3e6ff;text-align:center">
                <strong style="display:block;color:#4d58ab;font-size:15px;margin-bottom:5px">🎁 1 prédiction d’essai par téléphone</strong>
                <span style="color:#5b6478;font-size:13px;line-height:1.5">Dès votre inscription, ouvrez un match et confirmez : votre première prédiction est offerte, sans paiement. Un téléphone peut créer deux comptes maximum et l’essai n’est offert qu’une fois par téléphone.</span>
            </div>
            {% if error %}
            <div class="error">{{ error }}</div>
            {% endif %}
            <form method="POST" enctype="multipart/form-data">
                <div class="form-group">
                    <label for="username">👤 Nom d'utilisateur</label>
                    <input type="text" id="username" name="username" required autofocus>
                </div>
                <div class="form-group">
                    <label for="email">📧 Email (optionnel)</label>
                    <input type="email" id="email" name="email">
                </div>
                <div class="form-group">
                    <label for="profile_photo">🖼️ Photo de profil (optionnel)</label>
                    <input type="file" id="profile_photo" name="profile_photo" accept="image/*" style="padding: 8px; width: 100%; border: 2px solid #e0e0e0; border-radius: 12px; font-size: 14px;">
                    <small style="color: #666; font-size: 12px; display: block; margin-top: 5px;">
                        Formats acceptés: JPG, PNG, GIF, WEBP (max 5 MB)
                    </small>
                </div>
                <div class="form-group">
                    <label for="password">🔒 Mot de passe</label>
                    <input type="password" id="password" name="password" required>
                </div>
                <div class="form-group">
                    <label for="confirm_password">🔒 Confirmer le mot de passe</label>
                    <input type="password" id="confirm_password" name="confirm_password" required>
                </div>
                <button type="submit" class="btn">✨ S'inscrire</button>
            </form>
            <div class="links">
                <a href="/login">Déjà un compte ? Se connecter</a>
            </div>
        </div>
        <div class="back-link">
            <a href="/">← Retour à l'accueil</a>
        </div>
    </div>
</body>
</html>"""

USER_LOGIN_TEMPLATE = """<!DOCTYPE html>
<html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Connexion - ORACXPRED</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            display: flex;
            justify-content: center;
            align-items: center;
            padding: 20px;
        }
        .logo-container {
            text-align: center;
            margin-bottom: 30px;
        }
        .logo-main {
            font-size: 56px;
            font-weight: 900;
            color: #fff;
            text-shadow: 0 4px 20px rgba(0,0,0,0.3);
            letter-spacing: 4px;
            margin-bottom: 8px;
        }
        .logo-sub {
            font-size: 28px;
            font-weight: 300;
            color: rgba(255,255,255,0.9);
            text-shadow: 0 2px 10px rgba(0,0,0,0.2);
            letter-spacing: 6px;
        }
        .container { 
            background: white;
            padding: 40px;
            border-radius: 24px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
            max-width: 500px;
            width: 100%;
            animation: slideUp 0.5s ease-out;
        }
        @keyframes slideUp {
            from {
                opacity: 0;
                transform: translateY(30px);
            }
            to {
                opacity: 1;
                transform: translateY(0);
            }
        }
        h2 { 
            text-align: center;
            margin-bottom: 30px;
            color: #333;
            font-size: 32px;
            font-weight: 700;
        }
        .form-group { 
            margin-bottom: 20px;
        }
        label { 
            display: block;
            margin-bottom: 8px;
            color: #555;
            font-weight: 600;
            font-size: 14px;
        }
        input[type="text"], 
        input[type="password"] { 
            width: 100%;
            padding: 14px 16px;
            border: 2px solid #e0e0e0;
            border-radius: 12px;
            font-size: 16px;
            transition: all 0.3s;
        }
        input[type="text"]:focus,
        input[type="password"]:focus {
            outline: none;
            border-color: #667eea;
            box-shadow: 0 0 0 4px rgba(102, 126, 234, 0.1);
        }
        .btn { 
            width: 100%;
            padding: 16px;
            border: none;
            border-radius: 12px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            font-weight: 600;
            font-size: 18px;
            cursor: pointer;
            margin-top: 10px;
            transition: all 0.3s;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.3);
        }
        .btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.5);
        }
        .error { 
            background: linear-gradient(135deg, #ff6b6b 0%, #ee5a6f 100%);
            color: white;
            padding: 14px;
            border-radius: 12px;
            margin-bottom: 20px;
            text-align: center;
            font-weight: 600;
            box-shadow: 0 4px 15px rgba(255, 107, 107, 0.3);
        }
        .links { 
            text-align: center;
            margin-top: 25px;
            padding-top: 25px;
            border-top: 2px solid #f0f0f0;
        }
        .links a { 
            color: #667eea;
            text-decoration: none;
            font-weight: 600;
            font-size: 15px;
            transition: all 0.3s;
        }
        .links a:hover {
            text-decoration: underline;
            color: #764ba2;
        }
        .back-link {
            text-align: center;
            margin-top: 20px;
        }
        .back-link a {
            color: rgba(255,255,255,0.9);
            text-decoration: none;
            font-size: 14px;
        }
        .back-link a:hover {
            text-decoration: underline;
        }
        @media (max-width: 600px) {
            .logo-main { font-size: 40px; }
            .logo-sub { font-size: 20px; }
            .container { padding: 30px 20px; }
        }
    </style>
</head>
<body>
    <div>
        <div class="logo-container">
            <div class="logo-main">ORACXPRED</div>
            <div class="logo-sub">METAPHORE</div>
        </div>
        <div class="container">
            <h2>🔑 Connexion</h2>
            <div style="margin-bottom:20px;padding:16px 18px;border-radius:14px;background:#f4f5ff;border:1px solid #e3e6ff;text-align:center">
                <strong style="display:block;color:#4d58ab;font-size:16px;margin-bottom:6px">🎁 1 prédiction d’essai offerte à l’inscription</strong>
                <p style="color:#5b6478;font-size:13px;line-height:1.5;margin-bottom:12px">Chaque compte reçoit une prédiction gratuite : inscrivez-vous, ouvrez un match et confirmez pour l’utiliser. Aucun paiement.</p>
                <a href="/register" class="btn" style="display:inline-block;margin-top:0;padding:13px 22px;text-decoration:none;font-size:15px">Créer mon compte gratuit</a>
            </div>
            {% if error %}
            <div class="error">{{ error }}</div>
            {% endif %}
            <form method="POST">
                <div class="form-group">
                    <label for="username">👤 Nom d'utilisateur</label>
                    <input type="text" id="username" name="username" required autofocus>
                </div>
                <div class="form-group">
                    <label for="password">🔒 Mot de passe</label>
                    <input type="password" id="password" name="password" required>
                </div>
                <button type="submit" class="btn">✨ Se connecter</button>
            </form>
            <div class="links">
                <a href="/register">Créer un compte</a>
            </div>
        </div>
        <div class="back-link">
            <a href="/">← Retour à l'accueil</a>
        </div>
    </div>
</body>
</html>"""

SUBSCRIPTION_PLANS_TEMPLATE = """<!DOCTYPE html>
<html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Plans d'Abonnement - ORACXPRED</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            padding: 20px;
        }
        .logo-container {
            text-align: center;
            margin-bottom: 40px;
        }
        .logo-main {
            font-size: 56px;
            font-weight: 900;
            color: #fff;
            text-shadow: 0 4px 20px rgba(0,0,0,0.3);
            letter-spacing: 4px;
            margin-bottom: 8px;
        }
        .logo-sub {
            font-size: 28px;
            font-weight: 300;
            color: rgba(255,255,255,0.9);
            text-shadow: 0 2px 10px rgba(0,0,0,0.2);
            letter-spacing: 6px;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
        }
        .error-box {
            background: linear-gradient(135deg, #ff6b6b 0%, #ee5a6f 100%);
            color: white;
            padding: 20px;
            border-radius: 12px;
            margin-bottom: 30px;
            text-align: center;
            font-weight: 600;
            box-shadow: 0 4px 15px rgba(255, 107, 107, 0.3);
        }
        .plans-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 30px;
            margin-bottom: 40px;
        }
        .plan-card {
            background: white;
            border-radius: 20px;
            padding: 40px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.2);
            text-align: center;
            transition: transform 0.3s;
            position: relative;
            overflow: hidden;
        }
        .plan-card:hover {
            transform: translateY(-10px);
        }
        .plan-card.featured {
            border: 4px solid #667eea;
            transform: scale(1.05);
        }
        .plan-badge {
            position: absolute;
            top: 20px;
            right: -30px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 8px 40px;
            transform: rotate(45deg);
            font-size: 12px;
            font-weight: 700;
        }
        .plan-name {
            font-size: 32px;
            font-weight: 700;
            margin-bottom: 10px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        .plan-price {
            font-size: 48px;
            font-weight: 900;
            color: #333;
            margin: 20px 0;
        }
        .plan-price .currency {
            font-size: 24px;
            vertical-align: top;
        }
        .plan-features {
            list-style: none;
            margin: 30px 0;
            text-align: left;
        }
        .plan-features li {
            padding: 12px 0;
            border-bottom: 1px solid #f0f0f0;
            font-size: 16px;
        }
        .plan-features li:before {
            content: "✓ ";
            color: #4caf50;
            font-weight: 700;
            margin-right: 10px;
        }
        .plan-btn {
            width: 100%;
            padding: 16px;
            border: none;
            border-radius: 12px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            font-weight: 600;
            font-size: 18px;
            cursor: pointer;
            transition: all 0.3s;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.3);
        }
        .plan-btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.5);
        }
        .plan-btn.secondary {
            background: #e0e0e0;
            color: #666;
        }
        .back-link {
            text-align: center;
            margin-top: 30px;
        }
        .back-link a {
            color: rgba(255,255,255,0.9);
            text-decoration: none;
            font-size: 16px;
            font-weight: 600;
        }
        .back-link a:hover {
            text-decoration: underline;
        }
        @media (max-width: 768px) {
            .logo-main { font-size: 40px; }
            .logo-sub { font-size: 20px; }
            .plans-grid { grid-template-columns: 1fr; }
            .plan-card.featured { transform: scale(1); }
        }
    </style>
</head>
<body>
    <div class="logo-container">
        <div class="logo-main">ORACXPRED</div>
        <div class="logo-sub">METAPHORE</div>
    </div>
    <div class="container">
        {% if error_message %}
        <div class="error-box">{{ error_message }}</div>
        {% endif %}
        
        <div class="plans-grid">
            <div class="plan-card">
                <div class="plan-name">🆓 Gratuit</div>
                <div class="plan-price"><span class="currency">0€</span>/mois</div>
                <ul class="plan-features">
                    <li>Accès de base</li>
                    <li>Matchs en direct</li>
                    <li>Fonctionnalités limitées</li>
                    <li>Aucune prédiction</li>
                </ul>
                <button class="plan-btn secondary" disabled>Plan actuel</button>
            </div>
            
            <div class="plan-card featured">
                <div class="plan-badge">POPULAIRE</div>
                <div class="plan-name">💎 Premium</div>
                <div class="plan-price"><span class="currency">29€</span>/mois</div>
                <ul class="plan-features">
                    <li>Toutes les prédictions avancées</li>
                    <li>Consensus et confiance</li>
                    <li>Cotes exploitables</li>
                    <li>Historique personnel</li>
                    <li>Graphiques complets</li>
                    <li>Favoris illimités</li>
                </ul>
                {% if current_user %}
                    <a href="/admin/oracx-admin?action=upgrade&plan=premium" class="plan-btn" style="display:block; text-decoration:none; color:white;">
                        Contactez l'admin pour activer
                    </a>
                {% else %}
                    <a href="/register" class="plan-btn" style="display:block; text-decoration:none; color:white;">
                        S'inscrire
                    </a>
                {% endif %}
            </div>
            
            <div class="plan-card">
                <div class="plan-name">👑 VIP</div>
                <div class="plan-price"><span class="currency">79€</span>/mois</div>
                <ul class="plan-features">
                    <li>Toutes les fonctionnalités Premium</li>
                    <li>Support prioritaire</li>
                    <li>Accès API exclusif</li>
                    <li>Analytics avancés</li>
                    <li>Alertes en temps réel</li>
                    <li>Conseils personnalisés</li>
                </ul>
                {% if current_user %}
                    <a href="/admin/oracx-admin?action=upgrade&plan=vip" class="plan-btn" style="display:block; text-decoration:none; color:white;">
                        Contactez l'admin pour activer
                    </a>
                {% else %}
                    <a href="/register" class="plan-btn" style="display:block; text-decoration:none; color:white;">
                        S'inscrire
                    </a>
                {% endif %}
            </div>
        </div>
        
        <div class="back-link">
            <a href="/">← Retour à l'accueil</a>
        </div>
    </div>
</body>
</html>"""

ORACX_ADMIN_TEMPLATE = """<!DOCTYPE html>
<html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>ORACX-ADMIN - Interface d'Administration</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { 
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #1a1a2e;
            color: #fff;
            min-height: 100vh;
            padding: 20px;
        }
        .header {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            border-radius: 20px;
            padding: 30px;
            margin-bottom: 30px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.3);
        }
        .header h1 {
            font-size: 42px;
            font-weight: 700;
            margin-bottom: 10px;
        }
        .header p {
            opacity: 0.9;
            font-size: 16px;
        }
        .stats-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        .stat-card {
            background: #16213e;
            border-radius: 16px;
            padding: 25px;
            border: 2px solid #0f3460;
            transition: all 0.3s;
        }
        .stat-card:hover {
            border-color: #667eea;
            transform: translateY(-5px);
        }
        .stat-value {
            font-size: 48px;
            font-weight: 700;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        .stat-label {
            font-size: 14px;
            opacity: 0.8;
            margin-top: 10px;
        }
        .logs-section {
            background: #16213e;
            border-radius: 20px;
            padding: 30px;
            margin-bottom: 30px;
            border: 2px solid #0f3460;
        }
        .logs-section h2 {
            margin-bottom: 20px;
            font-size: 28px;
        }
        .log-entry {
            background: #0f3460;
            padding: 15px;
            border-radius: 12px;
            margin-bottom: 10px;
            border-left: 4px solid #667eea;
            font-size: 14px;
        }
        .log-entry.error { border-left-color: #f44336; }
        .log-entry.warning { border-left-color: #ff9800; }
        .log-entry.info { border-left-color: #2196f3; }
        .log-time {
            opacity: 0.6;
            font-size: 12px;
            margin-bottom: 5px;
        }
        .actions {
            display: flex;
            gap: 15px;
            flex-wrap: wrap;
        }
        .action-btn {
            padding: 14px 28px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            text-decoration: none;
            border-radius: 12px;
            font-weight: 600;
            transition: all 0.3s;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.3);
        }
        .action-btn:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.5);
        }
        .action-btn.secondary {
            background: #424242;
        }
    </style>
</head>
<body>
    <div class="header">
        <h1>🛡️ ORACX-ADMIN</h1>
        <p>Interface d'administration sécurisée pour ORACXPRED Métaphore</p>
    </div>
    
    <div class="stats-grid">
        <div class="stat-card">
            <div class="stat-value">{{ total_users }}</div>
            <div class="stat-label">Total Utilisateurs</div>
        </div>
        <div class="stat-card">
            <div class="stat-value">{{ active_subscriptions }}</div>
            <div class="stat-label">Prédictions restantes</div>
        </div>
    </div>
    
    <div class="actions">
        <a href="/admin/dashboard" class="action-btn">📊 Dashboard Complet</a>
        <a href="/" class="action-btn secondary">← Retour au site</a>
        <a href="/admin/logout" class="action-btn secondary">Déconnexion</a>
    </div>
    
    <div class="logs-section">
        <h2>📋 Logs Système Récents</h2>
        {% if recent_logs %}
            {% for log in recent_logs %}
            <div class="log-entry {{ log.severity }}">
                <div class="log-time">{{ log.created_at.strftime('%d/%m/%Y %H:%M:%S') if log.created_at else 'Récent' }}</div>
                <div><strong>[{{ log.action_type.upper() }}]</strong> {{ log.message }}</div>
            </div>
            {% endfor %}
        {% else %}
            <div class="log-entry info">Aucun log pour le moment</div>
        {% endif %}
    </div>
</body>
</html>"""

TEMPLATE = """<!DOCTYPE html>
<html><head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8"><link rel="preconnect" href="https://logo-shield-buddy.lovable.app">
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>ORACXPRED — Matchs en direct & Prédictions</title>
    <style>
        body { font-family: Arial, sans-serif; padding: 20px; background: #f4f4f4; }
        h2 { text-align: center; }
        form { text-align: center; margin-bottom: 20px; }
        label { font-weight: bold; margin-right: 10px; }
        select { padding: 12px; margin: 0 10px; font-size: 16px; border-radius: 6px; border: 1px solid #2c3e50; background: #fff; color: #2c3e50; }
        select:focus { outline: 2px solid #2980b9; }
        /* 📱 RESPONSIVE OPTIMISÉ POUR ANDROID */
        @media (max-width: 800px) {
            body { padding: 10px; font-size: 14px; }
            h2 { font-size: 20px; margin: 10px 0; }
        }

        /* 📱 OPTIMISATIONS SPÉCIFIQUES ANDROID */
        @media (max-width: 480px) {
            body { padding: 5px; }
            h2 { font-size: 18px; }
        }
        /* Flux de matchs en cartes centrées, inspiré du design de référence. */
        .match-filters { max-width:760px; margin:0 auto 14px; padding:10px 12px; display:flex; justify-content:center; align-items:center; flex-wrap:wrap; gap:6px 10px; background:#fff; border:1px solid #e7e9f2; border-radius:14px; box-shadow:0 5px 18px rgba(35,43,75,.06); }
        .match-filters label { margin:0 2px 0 6px; color:#657086; font-size:12px; }
        .match-filters select { width:auto; min-width:120px; max-width:220px; margin:0; padding:8px 30px 8px 10px; border:1px solid #e1e4ee; border-radius:9px; background:#f8f9fc; color:#303954; font-size:13px; }
        .matches-heading { margin:10px auto 12px; color:#303954; font-size:22px; }
        .world-switch { position:sticky; top:8px; z-index:25; display:flex; gap:6px; max-width:520px; margin:0 auto 10px; padding:4px; border:1px solid #e7e9f2; border-radius:999px; background:#fff; box-shadow:0 5px 18px rgba(35,43,75,.06); }
        .world-switch a { flex:1 1 0; display:flex; justify-content:center; align-items:center; gap:7px; padding:9px 12px; border-radius:999px; color:#657086; font-size:13px; font-weight:800; text-decoration:none; }
        .world-switch a .dot { width:8px; height:8px; border-radius:50%; }
        .world-switch a.real .dot { background:#8ee04a; }
        .world-switch a.virt .dot { background:#8b6cf5; }
        .world-switch a.pes .dot { background:#f0a83c; }
        .world-switch a.active.real { background:#eefbe3; color:#3f7d16; }
        .world-switch a.active.virt { background:#efe9ff; color:#5a3fb8; }
        .world-switch a.active.pes { background:#fff3e0; color:#9a5b00; }
        .fixture-card.world-real, .fixture-card.world-virt { position:relative; overflow:hidden; }
        .fixture-card.world-real::before, .fixture-card.world-virt::before { content:""; position:absolute; left:0; top:0; bottom:0; width:4px; }
        .fixture-card.world-real::before { background:#8ee04a; }
        .fixture-card.world-virt::before { background:#8b6cf5; }
        .fixture-card.world-pes::before { background:#f0a83c; }
        .fixture-world { flex:none; padding:4px 7px; border-radius:999px; font-size:11px; font-weight:800; letter-spacing:.05em; }
        .fixture-card.world-real .fixture-world { background:#eefbe3; color:#3f7d16; }
        .fixture-card.world-virt .fixture-world { background:#efe9ff; color:#5a3fb8; }
        .fixture-card.world-pes .fixture-world { background:#fff3e0; color:#9a5b00; }
        html[data-theme="dark"] .world-switch { background:#141a29; border-color:#26304a; box-shadow:none; }
        html[data-theme="dark"] .world-switch a { color:#94a0b6; }
        html[data-theme="dark"] .world-switch a.active.real { background:#1c2a16; color:#a8e07b; }
        html[data-theme="dark"] .world-switch a.active.virt { background:#232044; color:#c3b8f5; }
        html[data-theme="dark"] .world-switch a.active.pes { background:#33240f; color:#f5c57a; }
        html[data-theme="dark"] .fixture-card.world-real .fixture-world { background:#1c2a16; color:#a8e07b; }
        html[data-theme="dark"] .fixture-card.world-virt .fixture-world { background:#232044; color:#c3b8f5; }
        html[data-theme="dark"] .fixture-card.world-pes .fixture-world { background:#33240f; color:#f5c57a; }
        .pagination { display:flex; justify-content:center; align-items:center; gap:10px; margin:12px auto 14px; color:#657086; font-size:12px; }
        .pagination form { margin:0!important; }
        .pagination button { padding:7px 12px!important; margin:0!important; min-width:unset!important; border-radius:9px!important; background:#eef0ff!important; color:#515db3!important; font-size:12px!important; }
        .matches-content { display:flex; flex-direction:column; align-items:center; gap:10px; width:100%; margin:0 auto; padding:0; }
        .fixture-card { box-sizing:border-box; width:min(100%,520px); margin:0 auto; padding:13px 15px 14px; border:1px solid #e4e7f0; border-radius:16px; background:#fff; box-shadow:0 5px 18px rgba(34,43,75,.065); color:#303954; position:relative; }
        .fixture-top,.fixture-foot,.fixture-odds { display:flex; align-items:center; justify-content:space-between; gap:8px; }
        .fixture-league { min-width:0; display:flex; align-items:center; gap:6px; overflow:hidden; color:#657086; font-size:11px; font-weight:800; letter-spacing:.045em; line-height:1.3; text-transform:uppercase; }
        .fixture-league img { width:17px; height:17px; flex:0 0 17px; object-fit:contain; }
        .fixture-league span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
        .fixture-status { flex:none; padding:4px 8px; border-radius:999px; background:#f0edff; color:#6254b5; font-size:11px; font-weight:800; text-transform:uppercase; }
        .fixture-card.is-live .fixture-status { background:#fff1ed; color:#c65e47; }
        .fixture-time { margin-top:3px; color:#8992a6; font-size:11px; }
        .fixture-scoreline { display:grid; grid-template-columns:minmax(0,1fr) auto minmax(0,1fr); align-items:center; gap:12px; margin:12px 0 11px; }
        .fixture-team { min-width:0; display:flex; align-items:center; gap:8px; overflow:hidden; color:#303954; font-size:15px; font-weight:800; }
        .fixture-team-name { min-width:0; overflow-wrap:anywhere; line-height:1.25; }
        .fixture-team-away { flex-direction:row-reverse; justify-content:flex-start; text-align:right; }
        .fixture-team .team-logo { width:30px; height:30px; flex:0 0 30px; display:inline-flex; align-items:center; justify-content:center; overflow:hidden; border-radius:50%; background:#f1f2fc; color:#5965b7; font-size:12px; font-weight:850; }
        .fixture-team .team-logo img { display:block; width:100%; height:100%; padding:3px; object-fit:contain; }
        .fixture-team .feed-logo-fallback { display:inline-flex; width:100%; height:100%; align-items:center; justify-content:center; }
        .fixture-score { min-width:78px; padding:7px 10px; border-radius:10px; background:#f4f5fb; color:#505cae; font-size:17px; font-weight:900; text-align:center; white-space:nowrap; }
        .fixture-odds { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:7px; }
        .fixture-odd { display:flex; justify-content:space-between; align-items:center; gap:5px; padding:7px 9px; border:1px solid #e9eaf2; border-radius:9px; background:#f8f9fc; color:#657086; font-size:11px; }
        .fixture-odd b { color:#515db3; font-size:12px; }
        .fixture-detail { display:flex; justify-content:center; align-items:center; gap:7px; margin-top:10px; padding:9px 12px; border-radius:10px; background:linear-gradient(135deg,#667eea,#764ba2); color:#fff; font-size:12px; font-weight:800; text-decoration:none; }
        .fixture-actions { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:10px; position:relative; z-index:2; }
        .fixture-actions .fixture-detail { margin-top:0; }
        .fixture-actions .fixture-detail.secondary { background:#eef0f5; color:#59657a; }
        .fixture-detail:hover { color:#fff; filter:brightness(1.05); }
        .fixture-detail.disabled { background:#eef0f5; color:#8992a6; }
        .fixture-open { position:absolute; inset:0; z-index:1; border-radius:16px; }
        .fixture-open:focus-visible { outline:3px solid rgba(91,100,216,.28); outline-offset:2px; }
        @media(max-width:560px) {
            body { padding:8px; }
            .main-logo-container { padding:20px 12px; margin:-8px -8px 14px; }
            .main-logo-main { font-size:40px; letter-spacing:3px; }
            .main-logo-sub { font-size:19px; letter-spacing:4px; }
            .matches-heading { font-size:18px; }
            .match-filters { justify-content:stretch; gap:6px; padding:9px; }
            .match-filters label { flex:0 0 auto; font-size:11px; }
            .match-filters select { flex:1 1 38%; min-width:0; max-width:none; font-size:12px; }
            .fixture-card { padding:12px; border-radius:14px; }
            .fixture-team { font-size:13px; gap:6px; }
            .fixture-team .team-logo { width:26px; height:26px; flex:0 0 26px; font-size:11px; }
            .fixture-scoreline { gap:7px; }
            .fixture-score { min-width:66px; font-size:15px; }
        }
        /* Loader */
        #loader { display: none; position: fixed; left: 0; top: 0; width: 100vw; height: 100vh; background: rgba(255,255,255,0.7); z-index: 9999; justify-content: center; align-items: center; }
        #loader .loader-brand { width:92px; height:92px; border-radius:26px; animation:loader-pulse 1.2s ease-in-out infinite; box-shadow:0 12px 34px rgba(91,100,216,.28); }
        @keyframes loader-pulse { 50% { transform:scale(.94); opacity:.82; } }
        /* Focus visible for accessibility */
        a:focus, button:focus, select:focus { outline: 2px solid #27ae60; }
        .contact-box { background: #ff1744; border: 4px solid #ff1744; border-radius: 16px; margin: 40px auto 0 auto; padding: 28px; text-align: center; font-size: 22px; font-weight: bold; color: #fff; max-width: 650px; box-shadow: 0 0 24px 8px #ff1744, 0 0 60px 10px #fff3; text-shadow: 0 0 8px #fff, 0 0 16px #ff1744; letter-spacing: 1px; }
        .contact-box a { color: #fff; font-weight: bold; text-decoration: underline; font-size: 26px; text-shadow: 0 0 8px #fff, 0 0 16px #ff1744; }
        .contact-box .icon { font-size: 32px; vertical-align: middle; margin-right: 10px; filter: drop-shadow(0 0 6px #fff); }
        
        /* Logo ORACXPRED + METAPHORE */
        .main-logo-container {
            text-align: center;
            padding: 40px 20px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            margin: -20px -20px 30px -20px;
            box-shadow: 0 4px 20px rgba(0,0,0,0.1);
        }
        .main-logo-mark {
            display: block;
            width: 96px;
            height: 96px;
            margin: 0 auto 14px;
            border-radius: 26px;
            box-shadow: 0 14px 34px rgba(11,15,26,.38);
        }
        .main-logo-main {
            font-size: 64px;
            font-weight: 900;
            color: #fff;
            text-shadow: 0 4px 20px rgba(0,0,0,0.3);
            letter-spacing: 6px;
            margin-bottom: 10px;
            text-transform: uppercase;
        }
        .main-logo-sub {
            font-size: 32px;
            font-weight: 300;
            color: rgba(255,255,255,0.95);
            text-shadow: 0 2px 10px rgba(0,0,0,0.2);
            letter-spacing: 10px;
            text-transform: uppercase;
        }
        
        /* Profil présenté comme une vraie carte sociale (couverture, avatar, identité, actions). */
        .user-profile-section {
            position: relative;
            display: block;
            overflow: hidden;
            max-width: 1100px;
            margin: 0 auto 26px;
            padding: 0;
            color: #20283a;
            background: #fff;
            border: 1px solid #e5e8f1;
            border-radius: 18px;
            box-shadow: 0 8px 28px rgba(31, 41, 65, .09);
            animation: slideInDown .45s ease-out;
        }
        .profile-cover {
            position: relative;
            height: 118px;
            overflow: hidden;
            background: linear-gradient(120deg, #667eea 0%, #7165c7 50%, #8755a5 100%);
        }
        .profile-cover::before, .profile-cover::after {
            position: absolute;
            content: '';
            border: 1px solid rgba(255,255,255,.18);
            border-radius: 50%;
        }
        .profile-cover::before { width: 190px; height: 190px; right: 10%; top: -120px; }
        .profile-cover::after { width: 120px; height: 120px; right: 5%; top: 42px; }
        .profile-content { padding: 0 24px 20px; }
        .profile-identity-row { display:flex; align-items:flex-end; gap:16px; min-height:76px; }
        .profile-avatar-wrap { flex:none; margin-top:-48px; position:relative; z-index:1; }
        @keyframes slideInDown {
            from {
                opacity: 0;
                transform: translateY(-30px);
            }
            to {
                opacity: 1;
                transform: translateY(0);
            }
        }
        .user-avatar {
            width: 92px;
            height: 92px;
            border-radius: 50%;
            border: 4px solid #fff;
            object-fit: cover;
            box-shadow: 0 4px 16px rgba(25,35,60,.2);
            background:#eef0fa;
        }
        .user-info {
            flex: 1;
            min-width:0;
            padding: 10px 0 4px;
        }
        .user-name {
            color:#20283a;
            font-size: 23px;
            font-weight: 800;
            line-height:1.2;
            margin-bottom: 5px;
        }
        .user-details {
            color:#657086;
            font-size: 13px;
            overflow-wrap:anywhere;
            margin-top: 4px;
        }
        .user-actions {
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
            align-items:center;
            margin-left:auto;
            padding-bottom:7px;
        }
        .user-btn {
            display:inline-flex;
            align-items:center;
            justify-content:center;
            padding: 10px 16px;
            background: #eef0ff;
            color: #4d58ab;
            text-decoration: none;
            border-radius: 10px;
            font-weight: 700;
            font-size: 13px;
            transition: background .2s, transform .2s;
            border: 1px solid #e0e3ff;
        }
        .user-btn:hover {
            background: #e3e6ff;
            transform: translateY(-1px);
        }
        .user-btn.logout { background:#fff; color:#657086; border-color:#e5e8f1; }
        .trial-banner { display:flex; align-items:center; justify-content:space-between; gap:16px; margin:12px 0 16px; padding:16px 20px; border-radius:16px; background:linear-gradient(135deg,#f0fdf4,#eef2ff); border:1px solid #c7e5b5; box-shadow:0 8px 22px rgba(34,72,18,.08); }
        .trial-banner-text { display:flex; flex-direction:column; gap:5px; min-width:0; }
        .trial-banner-text strong { color:#2f5d14; font-size:15px; }
        .trial-banner-text span { color:#4e5f43; font-size:13px; line-height:1.5; }
        .trial-banner-cta { flex:none; padding:11px 18px; border-radius:11px; background:#a3e635; color:#17200f; font-size:13px; font-weight:800; text-decoration:none; box-shadow:0 6px 16px rgba(124,194,31,.35); }
        .trial-banner-cta:hover { filter:brightness(1.05); }
        .trial-banner--intro { background:linear-gradient(135deg,#f4f5ff,#eef2ff); border-color:#d9dfff; }
        .trial-banner--intro .trial-banner-text strong { color:#4d58ab; }
        @media(max-width:560px) { .trial-banner { flex-direction:column; align-items:flex-start; padding:14px 16px; } .trial-banner-cta { width:100%; text-align:center; } }
        .profile-facts { display:flex; flex-wrap:wrap; gap:8px 18px; padding:10px 0 0 108px; border-top:1px solid #edf0f5; }
        .profile-fact { color:#738096; font-size:12px; }
        .profile-fact strong { color:#48536a; font-weight:650; }
        .profile-role { display:inline-flex; align-items:center; gap:5px; margin-left:7px; padding:4px 8px; border-radius:20px; background:#f0edff; color:#6654b3; font-size:10px; font-weight:800; vertical-align:middle; }
        .profile-guest { display:flex; align-items:center; justify-content:space-between; gap:16px; padding:23px 26px; }
        .profile-guest .user-name { margin:0; }
        .profile-guest .user-info { padding:0; }
        .profile-guest .user-actions { padding:0; }
        @media (max-width:560px) {
            .profile-cover { height:96px; }
            .profile-content { padding:0 15px 15px; }
            .profile-identity-row { align-items:center; flex-wrap:wrap; gap:8px 12px; padding-bottom:8px; }
            .profile-avatar-wrap { margin-top:-38px; }
            .user-avatar,.default-avatar { width:74px; height:74px; font-size:30px; }
            .user-info { padding:8px 0 0; }
            .user-name { font-size:20px; }
            .profile-identity-row .user-info { flex:1 1 calc(100% - 90px); }
            .user-actions { width:100%; margin:0; padding:3px 0 8px; }
            .user-actions .user-btn { flex:1; }
            .profile-facts { padding:10px 0 0; gap:7px 14px; }
            .profile-guest { align-items:flex-start; flex-direction:column; padding:19px; }
            .profile-guest .user-actions { width:100%; }
        }
        /* Barre de compte compacte : les matchs restent visibles dès l'arrivée sur mobile. */
        .user-profile-section {
            display:flex;
            align-items:center;
            max-width:1100px;
            min-height:64px;
            margin:0 auto 14px;
            border-radius:14px;
            animation:none;
        }
        .profile-cover,.profile-facts { display:none!important; }
        .profile-content { width:100%; padding:9px 14px; }
        .profile-identity-row { min-height:0; align-items:center; gap:10px; }
        .profile-avatar-wrap { width:42px; height:42px; margin:0; }
        .user-avatar,.profile-avatar-wrap .default-avatar {
            box-sizing:border-box;
            display:flex;
            width:42px;
            height:42px;
            align-items:center;
            justify-content:center;
            border:1px solid #e5e8f1;
            border-radius:50%;
            background:#eef0fa;
            box-shadow:none;
            color:#657086;
            font-size:18px;
            object-fit:cover;
        }
        .user-info { min-width:0; padding:0; }
        .user-name { margin:0; font-size:14px; line-height:1.2; }
        .user-details { overflow:hidden; max-width:260px; color:#738096; font-size:11px; text-overflow:ellipsis; white-space:nowrap; }
        .profile-role { margin-left:4px; padding:3px 6px; font-size:9px; }
        .user-actions { flex:none; gap:6px; margin-left:auto; padding:0; }
        .user-btn { padding:7px 10px; border-radius:9px; font-size:11px; }
        .profile-guest { justify-content:space-between; padding:9px 14px; }
        .profile-guest .user-info { text-align:left!important; }
        @media(max-width:560px) {
            .main-logo-container { padding:16px 12px; margin:-8px -8px 10px; }
            .main-logo-main { font-size:32px; letter-spacing:2px; margin-bottom:4px; }
            .main-logo-sub { font-size:14px; letter-spacing:5px; }
            .main-logo-container > a { margin-top:6px!important; padding:7px 10px!important; }
            .user-profile-section { margin-bottom:10px; }
            .profile-content { padding:8px 10px; }
            .profile-identity-row { flex-wrap:nowrap; gap:8px; padding:0; }
            .profile-avatar-wrap { flex:0 0 38px; width:38px; height:38px; }
            .user-avatar,.profile-avatar-wrap .default-avatar { width:38px; height:38px; font-size:16px; }
            .profile-identity-row .user-info { flex:1 1 auto; }
            .user-details { max-width:145px; }
            .user-actions { width:auto; flex:0 0 auto; gap:5px; }
            .user-actions .user-btn { flex:0 0 auto; padding:7px 8px; font-size:10px; }
            .profile-role { display:none; }
            .profile-guest { flex-direction:row; align-items:center; padding:8px 10px; }
            .profile-guest .user-actions { width:auto; }
        }
        .default-avatar[hidden] { display:none!important; }
        .default-avatar {
            width: 92px;
            height: 92px;
            border-radius: 50%;
            background: #eef0fa;
            color:#657086;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 36px;
            border: 4px solid #fff;
            box-shadow: 0 4px 16px rgba(25,35,60,.2);
        }
        
        /* Section Admin */
        .admin-section {
            background: white;
            border-radius: 20px;
            padding: 25px;
            margin-bottom: 30px;
            box-shadow: 0 8px 30px rgba(0,0,0,0.1);
            text-align: center;
            animation: fadeIn 0.5s ease-out;
        }
        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(10px); }
            to { opacity: 1; transform: translateY(0); }
        }
        .admin-section h3 {
            color: #333;
            margin-bottom: 20px;
            font-size: 26px;
            font-weight: 700;
        }
        .admin-links {
            display: flex;
            justify-content: center;
            gap: 15px;
            flex-wrap: wrap;
        }
        .admin-btn {
            padding: 14px 28px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            text-decoration: none;
            border-radius: 12px;
            font-weight: 600;
            font-size: 16px;
            transition: all 0.3s;
            display: inline-block;
            box-shadow: 0 4px 15px rgba(102, 126, 234, 0.3);
        }
        .admin-btn:hover {
            transform: translateY(-3px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.5);
        }
        .admin-status {
            margin-top: 15px;
            padding: 12px 20px;
            background: linear-gradient(135deg, #4caf50 0%, #45a049 100%);
            border-radius: 12px;
            color: white;
            font-weight: 600;
            display: inline-block;
            box-shadow: 0 4px 15px rgba(76, 175, 80, 0.3);
        }
        .admin-status.logged-out {
            background: linear-gradient(135deg, #ff9800 0%, #f57c00 100%);
            box-shadow: 0 4px 15px rgba(255, 152, 0, 0.3);
        }
        
        @media (max-width: 800px) {
            .main-logo-mark {
                width: 76px;
                height: 76px;
                border-radius: 21px;
                margin-bottom: 10px;
            }
            .main-logo-main {
                font-size: 42px;
                letter-spacing: 3px;
            }
            .main-logo-sub {
                font-size: 22px;
                letter-spacing: 5px;
            }
            .admin-links {
                flex-direction: column;
            }
            .admin-btn {
                width: 100%;
            }
        }
    </style>
    <script>
        document.addEventListener('DOMContentLoaded', function() {
            var forms = document.querySelectorAll('form');
            forms.forEach(function(form) {
                if (form.id === 'oracx-chat-form' || form.closest('#oracx-chat-panel')) return;
                form.addEventListener('submit', function() {
                    document.getElementById('loader').style.display = 'flex';
                });
            });
        });
    </script>
</head><body>
    <div id="loader" role="status" aria-live="polite"><img class="loader-brand" src="{{ url_for('static', filename='assets/oracxpred-icon-192.webp') }}" alt="ORACXPRED"></div>
    
    <!-- Logo ORACXPRED + METAPHORE -->
    <div class="main-logo-container">
        <img class="main-logo-mark" src="{{ url_for('static', filename='assets/oracxpred-icon-192.webp') }}" alt="Logo ORACXPRED">
        <div class="main-logo-main">ORACXPRED</div>
        <div class="main-logo-sub">METAPHORE</div>
    <a href="/coupon" style="display:inline-flex;align-items:center;margin:8px 0 0;padding:9px 14px;border-radius:10px;background:linear-gradient(135deg,#667eea,#764ba2);color:#fff;font-size:12px;font-weight:800;text-decoration:none;box-shadow:0 4px 14px #667eea55;">✦ Générateur de coupons Luna</a>
    <a href="/suivi" style="display:inline-flex;align-items:center;margin:8px 0 0 6px;padding:9px 14px;border-radius:10px;background:#eef0ff;color:#515db3;font-size:12px;font-weight:800;text-decoration:none;">Suivi des prédictions</a>
    <a href="/telecharger" style="display:inline-flex;align-items:center;gap:6px;margin:8px 0 0 6px;padding:9px 14px;border-radius:10px;background:#ffffff;color:#4a55c4;font-size:12px;font-weight:800;text-decoration:none;box-shadow:0 4px 14px #29366f33;">⬇ Application Android</a>
    </div>

    <style>
        .telegram-promo-shell{width:min(100%,1100px);margin:0 auto 18px;padding:0 2px}
        .telegram-promo-shell[hidden]{display:none!important}
        .telegram-promo{position:relative;display:flex;align-items:center;gap:14px;overflow:hidden;padding:15px 17px;border:1px solid #6688b955;border-radius:17px;background:radial-gradient(ellipse at 90% 0,#39aefc22,transparent 42%),linear-gradient(115deg,#14253b,#17233a 58%,#102d3d);color:#f4f7ff;box-shadow:0 8px 24px #14294b18}
        .telegram-promo:after{position:absolute;right:-32px;bottom:-76px;width:150px;height:150px;border-radius:50%;background:#38a9e824;content:"";pointer-events:none}
        .telegram-promo-icon{display:grid;place-items:center;flex:none;width:46px;height:46px;border:1px solid #ffffff25;border-radius:15px;background:linear-gradient(145deg,#42b5f1,#168bd0);box-shadow:0 6px 18px #168bd033}
        .telegram-promo-icon svg{width:25px;height:25px;fill:#fff}
        .telegram-promo-copy{position:relative;z-index:1;flex:1;min-width:0}
        .telegram-promo-eyebrow{color:#91d8fb;font-size:9px;font-weight:850;letter-spacing:.13em;text-transform:uppercase}
        .telegram-promo-title{margin:2px 0 3px;color:#fff;font-size:15px;font-weight:850;line-height:1.2}
        .telegram-promo-description{margin:0;color:#c2d0e1;font-size:11px;line-height:1.45}
        .telegram-promo-handle{display:inline-block;margin-top:5px;color:#a9e1ff;font-size:10px;font-weight:750}
        .telegram-promo-actions{position:relative;z-index:1;display:flex;flex:none;align-items:center;gap:10px}
        .telegram-promo-join{display:inline-flex;min-height:42px;align-items:center;justify-content:center;gap:7px;padding:10px 14px;border:0;border-radius:11px;background:linear-gradient(100deg,#39a9e8,#55c6ea);color:#082035;font-size:11px;font-weight:850;text-decoration:none;white-space:nowrap;box-shadow:0 5px 15px #208ac333}
        .telegram-promo-join:hover{filter:brightness(1.08);text-decoration:none}
        .telegram-promo-dismiss{padding:8px 2px;border:0;background:transparent;color:#afbed0;font-size:10px;text-decoration:underline;text-underline-offset:3px;white-space:nowrap}
        @media(max-width:620px){.telegram-promo-shell{margin-bottom:12px;padding:0 10px}.telegram-promo{align-items:flex-start;gap:10px;padding:12px;border-radius:15px}.telegram-promo-icon{width:39px;height:39px;border-radius:12px}.telegram-promo-title{font-size:13px}.telegram-promo-description{font-size:10px}.telegram-promo-actions{position:absolute;right:10px;bottom:10px;gap:8px}.telegram-promo-join{min-height:36px;padding:8px 10px;font-size:10px}.telegram-promo-dismiss{font-size:9px}.telegram-promo-copy{padding-bottom:39px}}
    </style>
    <aside class="telegram-promo-shell" id="telegram-promo" aria-label="Promotion du canal Telegram">
        <div class="telegram-promo">
            <div class="telegram-promo-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M21.7 4.3 18.5 20c-.2 1.1-.8 1.4-1.7.9l-4.7-3.5-2.3 2.2c-.3.3-.5.5-1 .5l.3-4.8 8.8-8c.4-.3-.1-.5-.6-.2L6.4 14.3l-4.6-1.4c-1-.3-1-1 .2-1.5L20 4.1c.9-.3 1.8.2 1.7.2Z"/></svg></div>
            <div class="telegram-promo-copy">
                <div class="telegram-promo-eyebrow">À retrouver sur Telegram</div>
                <h2 class="telegram-promo-title">Rejoins le canal SOLITAIREHACKGENIUS</h2>
                <p class="telegram-promo-description">Ouvre le canal Telegram et retrouve ses publications directement depuis le site.</p>
                <span class="telegram-promo-handle">@SOLITAIREHACKGENIUS</span>
            </div>
            <div class="telegram-promo-actions">
                <a class="telegram-promo-join" href="https://t.me/SOLITAIREHACKGENIUS" target="_blank" rel="noopener noreferrer">Rejoindre sur Telegram <span aria-hidden="true">↗</span></a>
                <button class="telegram-promo-dismiss" id="telegram-promo-dismiss" type="button" aria-label="Masquer la promotion Telegram">Masquer</button>
            </div>
        </div>
    </aside>
    <script>
        (function(){
            var card=document.getElementById('telegram-promo');
            var dismiss=document.getElementById('telegram-promo-dismiss');
            if(!card||!dismiss)return;
            try{if(window.localStorage.getItem('oracxpred-telegram-promo-hidden')==='1')card.hidden=true}catch(_){}
            dismiss.addEventListener('click',function(){
                card.hidden=true;
                try{window.localStorage.setItem('oracxpred-telegram-promo-hidden','1')}catch(_){}
            });
        })();
    </script>
    {% if feed_unavailable %}
    <div role="status" style="max-width:1100px;margin:0 auto 18px;padding:12px 15px;border-radius:10px;background:#fff4dd;color:#76510d;font-size:13px;">
        Le site reste disponible, mais le flux de matchs 888Starz ne répond pas actuellement. Aucun match n’est affiché pour le moment.
        <a href="/" style="margin-left:8px;color:#515db3;font-weight:800;">Réessayer</a>
    </div>
    {% elif feed_is_stale %}
    <div role="status" style="max-width:1100px;margin:0 auto 18px;padding:11px 15px;border-radius:10px;background:#fff4dd;color:#76510d;font-size:13px;">
        Flux 888Starz indisponible : affichage du dernier cache reçu{% if feed_updated_at %} le {{ feed_updated_at }}{% endif %}.
    </div>
    {% endif %}
    
    <!-- Section Profil Utilisateur -->
    {% if current_user %}
    <div class="user-profile-section">
        <div class="profile-cover" aria-hidden="true"></div>
        <div class="profile-content">
          <div class="profile-identity-row">
            <div class="profile-avatar-wrap">
            {% if current_user.profile_photo_data or current_user.profile_photo %}
                <img src="{{ url_for('user.profile_avatar', user_id=current_user.id) }}" alt="" class="user-avatar" onerror="this.hidden=true;this.nextElementSibling.hidden=false">
                <img src="{{ url_for('static', filename='assets/oracxpred-icon-192.webp') }}" alt="Logo ORACXPRED" class="user-avatar default-avatar-image" hidden>
            {% else %}
                <img src="{{ url_for('static', filename='assets/oracxpred-icon-192.webp') }}" alt="Logo ORACXPRED" class="user-avatar default-avatar-image">
            {% endif %}
            </div>
            <div class="user-info">
            <div class="user-name">{{ current_user.username }}</div>
            <div class="user-details">{{ current_user.email or 'Bienvenue dans votre espace ORACXPRED' }}
                {% if current_user.is_admin %}<span class="profile-role">♛ Administrateur</span>{% endif %}
            </div>
            </div>
            <div class="user-actions">
                <a href="/profile" class="user-btn">Voir mon profil</a>
                <a href="/logout" class="user-btn logout">Déconnexion</a>
            </div>
          </div>
          <div class="profile-facts">
            <span class="profile-fact"><strong>Inscrit depuis</strong> {{ current_user.created_at.strftime('%d/%m/%Y') if current_user.created_at else 'Récemment' }}</span>
            <span class="profile-fact"><strong>Compte</strong> {{ 'Administrateur' if current_user.is_admin else 'Membre' }}</span>
            <span class="profile-fact"><strong>Essai gratuit</strong> {{ 'Administrateur · illimité' if current_user.is_admin else ('Disponible · 1 prédiction' if trial_available else 'Utilisé') }}</span>
          </div>
        </div>
    </div>
    {% if trial_available %}
    <div class="trial-banner" role="status">
        <div class="trial-banner-text">
            <strong>🎁 Votre prédiction d’essai gratuite est disponible</strong>
            <span>Ouvrez n’importe quel match puis confirmez : cette prédiction vous est offerte, une seule fois, sans paiement.</span>
        </div>
        <a href="#matches-list" class="trial-banner-cta">Choisir un match</a>
    </div>
    {% endif %}
    {% else %}
    <div class="user-profile-section profile-guest">
        <div class="user-info" style="text-align: center;">
            <div class="user-name">Bienvenue sur ORACXPRED</div>
            <div class="user-details">Connectez-vous pour accéder à votre profil</div>
        </div>
        <div class="user-actions">
            <a href="/login" class="user-btn">Connexion</a>
            <a href="/register" class="user-btn">Inscription</a>
        </div>
    </div>
    <div class="trial-banner trial-banner--intro" role="status">
        <div class="trial-banner-text">
            <strong>🎁 1 prédiction d’essai offerte à l’inscription</strong>
            <span>Créez votre compte : une prédiction vous est offerte. Ouvrez ensuite un match et confirmez pour en profiter.</span>
        </div>
        <a href="/register" class="trial-banner-cta">Créer mon compte</a>
    </div>
    {% endif %}
    
    <!-- Les outils admin apparaissent dans l'espace commun après connexion admin. -->
    {% if current_user and current_user.is_admin %}
    <div class="admin-section">
        <h3>🛡️ Espace administrateur</h3>
        <div class="admin-status">
            ✅ Connecté en tant que : <strong>{{ current_user.username }}</strong>
        </div>
        <div class="admin-links">
            <a href="/admin/dashboard" class="admin-btn">📊 Dashboard Admin</a>
            <a href="/admin/users" class="admin-btn">👥 Gestion des comptes</a>
            <a href="/admin/matchs-collectes" class="admin-btn">🎮 Matchs collectés</a>
            <a href="/admin/veritas" class="admin-btn">🔍 Vérification VERITAS</a>
        </div>
    </div>
    {% endif %}
    
    <h2 class="matches-heading" id="matches-list">📊 Matchs en direct <span>· {{ 'Football réel' if selected_world == 'real' else ('PES virtuel' if selected_world == 'pes' else 'FIFA virtuel') }} / {{ selected_sport }} / {{ selected_league }} / {{ selected_status }}</span></h2>

    <nav class="world-switch" aria-label="Monde de compétition">
        <a class="real{% if selected_world == 'real' %} active{% endif %}" href="{{ url_for('home', world='real') }}"><span class="dot" aria-hidden="true"></span>Football réel</a>
        <a class="virt{% if selected_world == 'fifa' %} active{% endif %}" href="{{ url_for('home', world='fifa') }}"><span class="dot" aria-hidden="true"></span>FIFA virtuel</a>
        <a class="pes{% if selected_world == 'pes' %} active{% endif %}" href="{{ url_for('home', world='pes') }}"><span class="dot" aria-hidden="true"></span>PES virtuel</a>
    </nav>
    {% if world_fallback %}
    <div role="status" style="max-width:520px;margin:0 auto 10px;padding:9px 12px;border:1px solid #f0d9b5;border-radius:10px;background:#fff8ec;color:#8a5a12;font-size:12px;">
        Le football réel est momentanément indisponible : le FIFA virtuel est affiché à la place.
    </div>
    {% endif %}

    <form method="get" class="match-filters" aria-label="Filtres de matchs">
        <input type="hidden" name="world" value="{{ selected_world }}">
        <label for="sport-select">Sport :</label>
        <select id="sport-select" name="sport" onchange="this.form.submit()" aria-label="Filtrer par sport">
            <option value="">Tous</option>
            {% for s in sports %}
                <option value="{{s}}" {% if s == selected_sport %}selected{% endif %}>{{s}}</option>
            {% endfor %}
        </select>
        <label for="league-select">Ligue :</label>
        <select id="league-select" name="league" onchange="this.form.submit()" aria-label="Filtrer par ligue">
            <option value="">Toutes</option>
            {% for l in leagues %}
                <option value="{{l}}" {% if l == selected_league %}selected{% endif %}>{{l}}</option>
            {% endfor %}
        </select>
        <label for="status-select">Statut :</label>
        <select id="status-select" name="status" onchange="this.form.submit()" aria-label="Filtrer par statut">
            <option value="">Tous</option>
            <option value="live" {% if selected_status == "live" %}selected{% endif %}>En direct</option>
            <option value="upcoming" {% if selected_status == "upcoming" %}selected{% endif %}>À venir</option>
            <option value="finished" {% if selected_status == "finished" %}selected{% endif %}>Terminé</option>
        </select>
    </form>

    <div class="pagination">
        <form method="get" style="display:inline;" aria-label="Page précédente">
            <input type="hidden" name="world" value="{{ selected_world }}">
            <input type="hidden" name="sport" value="{{ selected_sport if selected_sport != 'Tous' else '' }}">
            <input type="hidden" name="league" value="{{ selected_league if selected_league != 'Toutes' else '' }}">
            <input type="hidden" name="status" value="{{ selected_status if selected_status != 'Tous' else '' }}">
            <button type="submit" name="page" value="{{ page-1 }}" {% if page <= 1 %}disabled{% endif %} aria-label="Page précédente">Page précédente</button>
        </form>
        <span aria-live="polite">Page {{ page }} / {{ total_pages }}</span>
        <form method="get" style="display:inline;" aria-label="Page suivante">
            <input type="hidden" name="world" value="{{ selected_world }}">
            <input type="hidden" name="sport" value="{{ selected_sport if selected_sport != 'Tous' else '' }}">
            <input type="hidden" name="league" value="{{ selected_league if selected_league != 'Toutes' else '' }}">
            <input type="hidden" name="status" value="{{ selected_status if selected_status != 'Tous' else '' }}">
            <button type="submit" name="page" value="{{ page+1 }}" {% if page >= total_pages %}disabled{% endif %} aria-label="Page suivante">Page suivante</button>
        </form>
    </div>

    <section class="matches-content" aria-label="Liste des matchs">
        {% if not data %}
        <div role="status" style="grid-column:1/-1;padding:22px;text-align:center;color:#657086;">
            {% if feed_unavailable %}Les matchs réapparaîtront dès que le flux sera joignable.{% else %}Aucun match ne correspond aux filtres sélectionnés.{% endif %}
        </div>
        {% endif %}
        {% for m in data %}
        <article class="fixture-card{% if m.is_live %} is-live{% endif %}{% if selected_world == 'real' %} world-real{% elif selected_world == 'pes' %} world-pes{% else %} world-virt{% endif %}">
            {% if m.real_id %}<a class="fixture-open" href="/real/{{ m.real_id }}" aria-label="Voir le match {{ m.team1 }} contre {{ m.team2 }}"></a>{% endif %}
            <div class="fixture-top">
                <span class="fixture-league">
                    {% if m.league_logo %}<img src="{{ m.league_logo }}" alt="" width="17" height="17" loading="lazy" decoding="async" fetchpriority="low" onerror="this.hidden=true">{% endif %}
                    {% if m.sport_logo %}<img src="{{ m.sport_logo }}" alt="" width="17" height="17" loading="lazy" decoding="async" fetchpriority="low" onerror="this.hidden=true">{% endif %}
                    <span>{{ m.league }} · {{ m.sport }}</span>
                </span>
                <span class="fixture-world">{{ 'RÉEL' if selected_world == 'real' else ('PES' if selected_world == 'pes' else 'VIRTUEL') }}</span>
                <span class="fixture-status">{{ m.status }}</span>
            </div>
            <div class="fixture-time">{{ m.datetime }}</div>
            <div class="fixture-scoreline">
                <div class="fixture-team">
                    {% if m.team1_logo %}<span class="team-logo"><img src="{{ m.team1_logo }}" alt="{{ m.team1 }}" data-fallback="{{ m.team1_logo_fallback }}" width="30" height="30" loading="lazy" decoding="async" fetchpriority="low" onerror="if(this.dataset.fallback&&!this.dataset.triedFallback){this.dataset.triedFallback='1';this.src=this.dataset.fallback}else{this.hidden=true;this.nextElementSibling.hidden=false}"><span class="feed-logo-fallback" hidden>{{ m.team1_initial }}</span></span>
                    {% else %}<span class="team-logo">{{ m.team1_initial }}</span>{% endif %}
                    <span class="fixture-team-name">{{ m.team1 }}</span>
                </div>
                <div class="fixture-score">{{ m.score1 if m.has_started and m.score1 is not none else '–' }} : {{ m.score2 if m.has_started and m.score2 is not none else '–' }}</div>
                <div class="fixture-team fixture-team-away">
                    {% if m.team2_logo %}<span class="team-logo"><img src="{{ m.team2_logo }}" alt="{{ m.team2 }}" data-fallback="{{ m.team2_logo_fallback }}" width="30" height="30" loading="lazy" decoding="async" fetchpriority="low" onerror="if(this.dataset.fallback&&!this.dataset.triedFallback){this.dataset.triedFallback='1';this.src=this.dataset.fallback}else{this.hidden=true;this.nextElementSibling.hidden=false}"><span class="feed-logo-fallback" hidden>{{ m.team2_initial }}</span></span>
                    {% else %}<span class="team-logo">{{ m.team2_initial }}</span>{% endif %}
                    <span class="fixture-team-name">{{ m.team2 }}</span>
                </div>
            </div>
            <div class="fixture-odds" aria-label="Cotes 1X2">
                <div class="fixture-odd"><span>1</span><b>{{ m.odds_by_type['1'] or '—' }}</b></div>
                <div class="fixture-odd"><span>X</span><b>{{ m.odds_by_type['X'] or '—' }}</b></div>
                <div class="fixture-odd"><span>2</span><b>{{ m.odds_by_type['2'] or '—' }}</b></div>
            </div>
            {% if selected_world == 'real' and m.real_id %}<div class="fixture-actions">
                <a class="fixture-detail" href="/real/{{ m.real_id }}#calibre-prediction">Analyser ce match <span aria-hidden="true">→</span></a>
                <a class="fixture-detail secondary" href="/real/{{ m.real_id }}">Détails <span aria-hidden="true">→</span></a>
            </div>
            {% elif m.id %}<a class="fixture-detail" href="/match/{{ m.id }}">PRÉDICTIONS <span aria-hidden="true">→</span></a>
            {% elif m.is_pes %}<span class="fixture-detail disabled">Cotes du flux · coupon Solana PES</span>
            {% else %}<span class="fixture-detail disabled">Détails indisponibles</span>{% endif %}
        </article>
        {% endfor %}
    </section>
    <div class="contact-box">
        <span class="icon">📬</span> Inbox Telegram : <a href="https://t.me/Roidesombres225" target="_blank">@Roidesombres225</a><br>
        <span class="icon">📢</span> Canal Telegram : <a href="https://t.me/SOLITAIREHACK" target="_blank">SOLITAIREHACK</a><br>
        <span class="icon">🎨</span> Je suis aussi concepteur graphique et créateur de logiciels.<br>
        <span style="color:#d84315; font-size:22px; font-weight:bold;">Vous avez un projet en tête ? Contactez-moi, je suis là pour vous !</span>
    </div>

    <!-- Système de rafraîchissement automatique silencieux -->
    <script>
        let refreshInterval;
        let isRefreshing = false;

        // Fonction de rafraîchissement silencieux
        async function silentRefresh() {
            if (isRefreshing) return;
            isRefreshing = true;

            try {
                // Récupérer les paramètres actuels
                const urlParams = new URLSearchParams(window.location.search);
                const currentWorld = urlParams.get('world') || 'real';
                const currentPage = urlParams.get('page') || '1';
                const currentSport = urlParams.get('sport') || '';
                const currentLeague = urlParams.get('league') || '';
                const currentStatus = urlParams.get('status') || '';

                // Le serveur ne renvoie que la liste des matchs (fragment).
                const refreshUrl = `/?world=${currentWorld}&page=${currentPage}&sport=${currentSport}&league=${currentLeague}&status=${currentStatus}&fragment=1`;

                // Faire la requête AJAX optimisée
                const response = await fetch(refreshUrl, {
                    method: 'GET',
                    headers: {
                        'X-Requested-With': 'XMLHttpRequest',
                        'Accept': 'text/html'
                    },
                    cache: 'no-store',
                    credentials: 'same-origin'
                });

                if (response.ok) {
                    const newContent = await response.text();

                    // Parser le nouveau contenu
                    const parser = new DOMParser();
                    const newDoc = parser.parseFromString(newContent, 'text/html');

                    // Mettre à jour seulement le contenu des matchs
                    const currentMatchesContainer = document.querySelector('.matches-content');
                    const newMatchesContainer = newDoc.querySelector('.matches-content');

                    if (currentMatchesContainer && newMatchesContainer) {
                        // Vérifier si le contenu a changé
                        if (currentMatchesContainer.innerHTML !== newMatchesContainer.innerHTML) {
                            // Sauvegarder la position de scroll
                            const scrollPosition = window.pageYOffset;

                            // Remplacer le contenu
                            currentMatchesContainer.innerHTML = newMatchesContainer.innerHTML;

                            // Restaurer la position de scroll
                            window.scrollTo(0, scrollPosition);

                            // Indicateur visuel de succès
                            showRefreshIndicator('success', '🔄 Données mises à jour');
                        }
                    }
                }
            } catch (error) {
                console.log('❌ Rafraîchissement AJAX échoué:', error);

                // Indicateur d'erreur
                showRefreshIndicator('error', '❌ Erreur de connexion');

                // Mettre à jour le statut de connexion
                const statusIndicator = document.getElementById('connection-status');
                if (statusIndicator) {
                    statusIndicator.style.background = 'rgba(231, 76, 60, 0.8)';
                    statusIndicator.textContent = '🔴 Déconnecté';
                }

                // Retry automatique après 10 secondes en cas d'erreur
                setTimeout(() => {
                    if (!isRefreshing) {
                        console.log('🔄 Tentative de reconnexion...');
                        showRefreshIndicator('loading', '🔄 Reconnexion...');
                        silentRefresh();
                    }
                }, 10000);

            } finally {
                isRefreshing = false;
            }
        }

        // Indicateur visuel avec statut AJAX
        function showRefreshIndicator(type = 'success', message = '🔄 Mis à jour') {
            const indicator = document.createElement('div');

            const colors = {
                success: 'rgba(46, 204, 113, 0.9)',
                error: 'rgba(231, 76, 60, 0.9)',
                loading: 'rgba(52, 152, 219, 0.9)',
                warning: 'rgba(241, 196, 15, 0.9)'
            };

            indicator.style.cssText = `
                position: fixed;
                top: 10px;
                right: 10px;
                background: ${colors[type]};
                color: white;
                padding: 8px 15px;
                border-radius: 20px;
                font-size: 13px;
                font-weight: bold;
                z-index: 9999;
                opacity: 0;
                transition: all 0.3s ease;
                box-shadow: 0 4px 12px rgba(0,0,0,0.2);
            `;
            indicator.textContent = message;
            document.body.appendChild(indicator);

            // Animation d'apparition/disparition
            setTimeout(() => indicator.style.opacity = '1', 10);
            setTimeout(() => {
                indicator.style.opacity = '0';
                setTimeout(() => {
                    if (document.body.contains(indicator)) {
                        document.body.removeChild(indicator);
                    }
                }, 300);
            }, type === 'error' ? 3000 : 1500);
        }

        // Indicateur de statut de connexion
        function showConnectionStatus() {
            const statusIndicator = document.createElement('div');
            statusIndicator.id = 'connection-status';
            statusIndicator.style.cssText = `
                position: fixed;
                bottom: 10px;
                right: 10px;
                background: rgba(46, 204, 113, 0.8);
                color: white;
                padding: 5px 10px;
                border-radius: 15px;
                font-size: 11px;
                z-index: 9998;
                opacity: 0.7;
            `;
            statusIndicator.textContent = '🟢 Connecté';
            document.body.appendChild(statusIndicator);
        }

        // Démarrer le rafraîchissement automatique
        function startAutoRefresh() {
            // Arrêter le précédent interval s'il existe
            if (refreshInterval) {
                clearInterval(refreshInterval);
            }

            // Démarrer le nouveau cycle de rafraîchissement
            refreshInterval = setInterval(silentRefresh, 30000); // 30 secondes
        }

        // Arrêter le rafraîchissement
        function stopAutoRefresh() {
            if (refreshInterval) {
                clearInterval(refreshInterval);
                refreshInterval = null;
            }
        }

        // Gestion de la visibilité de la page
        document.addEventListener('visibilitychange', function() {
            if (document.hidden) {
                stopAutoRefresh();
            } else {
                startAutoRefresh();
            }
        });

        // Démarrer au chargement de la page
        document.addEventListener('DOMContentLoaded', function() {
            showConnectionStatus();
            startAutoRefresh();
        });

        // Arrêter avant de quitter la page
        window.addEventListener('beforeunload', function() {
            stopAutoRefresh();
        });
    </script>
</body></html>"""

def generer_prediction_lisible(nom, valeur, team1, team2):
    """🎯 AFFICHAGE DES PARIS 100% API RÉELLE - AUCUNE GÉNÉRATION ARTIFICIELLE"""

    # IMPORTANT : Cette fonction affiche uniquement les marchés reçus du flux bookmaker.
    # Aucun pari n'est généré artificiellement - tout vient directement de l'API

    nom_lower = nom.lower()

    # Identification des équipes dans les paris API
    if team1.lower() in nom_lower:
        equipe_icon = f"🔵 {team1}"
    elif team2.lower() in nom_lower:
        equipe_icon = f"🔴 {team2}"
    else:
        equipe_icon = "🎯 GLOBAL"

    # Classification des types de paris API
    if "total" in nom_lower and ("buts" in nom_lower or "goals" in nom_lower):
        if "mi temps" in nom_lower or "mi-temps" in nom_lower:
            return f"⚽ TOTAL BUTS MI-TEMPS (API): {nom}"
        else:
            return f"⚽ TOTAL BUTS MATCH (API): {nom}"

    elif "handicap" in nom_lower:
        return f"⚖️ HANDICAP {equipe_icon} (API): {nom}"

    elif "score exact" in nom_lower:
        return f"🎯 SCORE EXACT {equipe_icon} (API): {nom}"

    elif "corners" in nom_lower:
        return f"🚩 CORNERS (API): {nom}"

    elif "pair" in nom_lower or "impair" in nom_lower:
        if "pair" in nom_lower:
            return f"🔢 PAIR (API): {nom} - Résultat: 0, 2, 4, 6..."
        else:
            return f"🔢 IMPAIR (API): {nom} - Résultat: 1, 3, 5, 7..."

    elif "mi-temps" in nom_lower or "mi temps" in nom_lower:
        return f"⏰ MI-TEMPS (API): {nom}"

    elif "plus de" in nom_lower or "moins de" in nom_lower:
        return f"📊 SEUIL (API): {nom}"

    elif "victoire" in nom_lower:
        return f"🏆 VICTOIRE {equipe_icon} (API): {nom}"

    else:
        return f"🎲 PARI API RÉEL: {nom}"

# === SYSTÈME DE PRÉDICTION INTELLIGENT SANS HISTORIQUE ===

def calculer_probabilites_depuis_cotes(odds_data):
    """NOUVELLE FONCTION : Calcule les vraies probabilités depuis les cotes de l'API"""
    probabilites = {}

    if not odds_data:
        return {"1": 33.33, "X": 33.33, "2": 33.33}  # Équilibré par défaut

    # Extraire les cotes 1X2
    cotes = {}
    for odd in odds_data:
        if isinstance(odd, dict) and 'type' in odd and 'cote' in odd:
            if odd['type'] in ['1', '2', 'X']:
                try:
                    cotes[odd['type']] = float(odd['cote'])
                except (ValueError, TypeError):
                    continue

    if not cotes:
        return {"1": 33.33, "X": 33.33, "2": 33.33}

    # Convertir les cotes en probabilités implicites
    total_probabilite_inverse = 0
    probabilites_brutes = {}

    for type_pari, cote in cotes.items():
        if cote > 0:
            prob_implicite = (1 / cote) * 100
            probabilites_brutes[type_pari] = prob_implicite
            total_probabilite_inverse += prob_implicite

    # Normaliser pour que la somme = 100%
    if total_probabilite_inverse > 0:
        for type_pari, prob in probabilites_brutes.items():
            probabilites[type_pari] = (prob / total_probabilite_inverse) * 100

    return probabilites

def calculer_force_equipe_depuis_cotes(odds_data, equipe_type="1"):
    """NOUVELLE FONCTION : Calcule la force d'une équipe depuis ses vraies cotes"""
    probabilites = calculer_probabilites_depuis_cotes(odds_data)

    # Récupérer la probabilité de victoire de l'équipe
    prob_victoire = probabilites.get(equipe_type, 33.33)

    # Convertir la probabilité en distribution de buts
    if prob_victoire >= 60:  # Très favori
        return [5, 15, 30, 35, 15]  # Très offensive
    elif prob_victoire >= 45:  # Favori
        return [10, 25, 35, 25, 5]  # Offensive
    elif prob_victoire >= 30:  # Équilibré
        return [20, 35, 30, 15, 0]  # Moyenne
    else:  # Outsider
        return [35, 40, 20, 5, 0]   # Défensive

def detecter_value_bets(paris_alternatifs, odds_data):
    """🎲 DÉTECTION D'OPPORTUNITÉS - VALUE BETTING PROFESSIONNEL"""
    value_bets = []

    if not paris_alternatifs:
        return value_bets

    for pari in paris_alternatifs:
        try:
            cote_bookmaker = float(pari.get('cote', 0))
            if cote_bookmaker <= 1.0:
                continue

            # Probabilité implicite du bookmaker
            prob_bookmaker = (1 / cote_bookmaker) * 100

            # Notre estimation de probabilité (plus sophistiquée)
            prob_reelle = estimer_probabilite_reelle(pari, odds_data)

            # Calcul de la valeur (Value = (Prob_réelle * Cote) - 1)
            valeur = (prob_reelle / 100 * cote_bookmaker) - 1

            # Si valeur > 0, c'est un value bet !
            if valeur > 0.05:  # Minimum 5% de valeur
                value_bets.append({
                    'pari': pari,
                    'valeur': valeur * 100,  # En pourcentage
                    'prob_bookmaker': prob_bookmaker,
                    'prob_reelle': prob_reelle,
                    'cote': cote_bookmaker,
                    'recommandation': 'EXCELLENT' if valeur > 0.15 else 'BON' if valeur > 0.10 else 'CORRECT'
                })
        except (ValueError, TypeError):
            continue

    # Trier par valeur décroissante
    value_bets.sort(key=lambda x: x['valeur'], reverse=True)
    return value_bets[:5]  # Top 5 des meilleures opportunités

def estimer_probabilite_reelle(pari, odds_data):
    """Estime la vraie probabilité d'un pari basée sur notre analyse"""
    nom_pari = pari.get('nom', '').lower()

    # Probabilités basées sur les cotes 1X2
    probabilites_1x2 = calculer_probabilites_depuis_cotes(odds_data)

    # Estimation selon le type de pari
    if 'plus de' in nom_pari and 'buts' in nom_pari:
        # Pour les totaux, analyser la force offensive des équipes
        prob_1 = probabilites_1x2.get('1', 33)
        prob_2 = probabilites_1x2.get('2', 33)

        # Plus les équipes sont fortes, plus de buts probables
        if prob_1 > 50 or prob_2 > 50:  # Une équipe très favorite
            return 65  # Plus probable d'avoir beaucoup de buts
        elif prob_1 > 40 and prob_2 > 40:  # Match équilibré entre fortes équipes
            return 70
        else:
            return 45

    elif 'moins de' in nom_pari and 'buts' in nom_pari:
        # Inverse de "plus de"
        prob_plus = estimer_probabilite_reelle({'nom': nom_pari.replace('moins de', 'plus de')}, odds_data)
        return 100 - prob_plus

    elif 'corner' in nom_pari:
        # Les corners dépendent du style de jeu
        return 55  # Estimation moyenne

    elif 'impair' in nom_pari or 'pair' in nom_pari:
        return 50  # 50/50 par nature

    else:
        # Pour les autres paris, utiliser la probabilité implicite
        cote = float(pari.get('cote', 2.0))
        return (1 / cote) * 100

def calculer_mise_optimale_kelly(bankroll, probabilite_reelle, cote_bookmaker):
    """💰 CALCULATEUR DE MISE OPTIMALE - KELLY CRITERION"""
    try:
        # Convertir la probabilité en décimal
        p = probabilite_reelle / 100

        # Probabilité de perte
        q = 1 - p

        # Gain net en cas de victoire (cote - 1)
        b = cote_bookmaker - 1

        # Formule de Kelly : f = (bp - q) / b
        kelly_fraction = (b * p - q) / b

        # Sécurité : ne jamais miser plus de 5% du bankroll
        kelly_fraction = min(kelly_fraction, 0.05)

        # Si Kelly négatif, ne pas parier
        if kelly_fraction <= 0:
            return {
                'mise_recommandee': 0,
                'pourcentage_bankroll': 0,
                'kelly_fraction': kelly_fraction,
                'recommandation': 'NE PAS PARIER - Pas de valeur positive'
            }

        mise_optimale = bankroll * kelly_fraction

        return {
            'mise_recommandee': round(mise_optimale, 2),
            'pourcentage_bankroll': round(kelly_fraction * 100, 2),
            'kelly_fraction': kelly_fraction,
            'recommandation': 'EXCELLENT' if kelly_fraction > 0.03 else 'BON' if kelly_fraction > 0.01 else 'PRUDENT'
        }

    except (ValueError, ZeroDivisionError):
        return {
            'mise_recommandee': 0,
            'pourcentage_bankroll': 0,
            'kelly_fraction': 0,
            'recommandation': 'ERREUR DE CALCUL'
        }

def analyser_evolution_cotes_temps_reel(paris_alternatifs):
    """📈 ANALYSE D'ÉVOLUTION DES COTES (simulation temps réel)"""
    evolution = []

    for pari in paris_alternatifs[:5]:  # Top 5 paris
        cote_actuelle = float(pari.get('cote', 2.0))

        # Simulation d'évolution (en réalité, il faudrait stocker l'historique)
        import random
        variation = random.uniform(-0.15, 0.15)  # ±15% de variation
        cote_precedente = cote_actuelle * (1 - variation)

        tendance = "📈 HAUSSE" if cote_actuelle > cote_precedente else "📉 BAISSE" if cote_actuelle < cote_precedente else "➡️ STABLE"

        evolution.append({
            'pari': pari['nom'],
            'cote_actuelle': cote_actuelle,
            'cote_precedente': round(cote_precedente, 2),
            'variation': round(variation * 100, 1),
            'tendance': tendance
        })

    return evolution

def ia_prediction_multi_facteurs(team1, team2, league, odds_data, score1=0, score2=0, minute=0):
    """🤖 IA PRÉDICTIVE AVANCÉE - ANALYSE MULTI-FACTEURS"""

    # Facteur 1: Analyse des cotes (poids: 40%)
    probabilites_cotes = calculer_probabilites_depuis_cotes(odds_data)
    score_cotes = max(probabilites_cotes.values()) if probabilites_cotes else 50

    # Facteur 2: Contexte temps réel (poids: 30%)
    score_temps_reel = analyser_contexte_temps_reel(score1, score2, minute)

    # Facteur 3: Force des équipes selon les noms (poids: 20%)
    score_equipes = analyser_force_noms_equipes(team1, team2, league)

    # Facteur 4: Conditions de match (poids: 10%)
    score_conditions = analyser_conditions_match(league, minute)

    # Score final pondéré
    score_final = (
        score_cotes * 0.40 +
        score_temps_reel * 0.30 +
        score_equipes * 0.20 +
        score_conditions * 0.10
    )

    # Déterminer la prédiction
    if score_final >= 75:
        confiance = "TRÈS ÉLEVÉE"
        recommandation = "MISE FORTE RECOMMANDÉE"
    elif score_final >= 60:
        confiance = "ÉLEVÉE"
        recommandation = "MISE RECOMMANDÉE"
    elif score_final >= 45:
        confiance = "MODÉRÉE"
        recommandation = "MISE PRUDENTE"
    else:
        confiance = "FAIBLE"
        recommandation = "ÉVITER"

    return {
        'score_final': round(score_final, 1),
        'confiance_globale': round(score_final, 1),  # Compatibilité avec nouveaux bots
        'confiance': confiance,
        'recommandation': recommandation,
        'bot_name': 'IA MULTI-FACTEURS',
        'specialite': 'ANALYSE MULTI-FACTEURS AVANCÉE',
        'facteurs': {
            'cotes': round(score_cotes, 1),
            'temps_reel': round(score_temps_reel, 1),
            'equipes': round(score_equipes, 1),
            'conditions': round(score_conditions, 1)
        }
    }

def analyser_contexte_temps_reel(score1, score2, minute):
    """Analyse le contexte temps réel du match"""
    total_buts = score1 + score2

    if minute == 0:
        return 50  # Début de match, neutre
    elif minute < 30:
        # Début de match, analyser le rythme
        if total_buts >= 2:
            return 75  # Match offensif
        elif total_buts == 1:
            return 60  # Rythme normal
        else:
            return 45  # Match fermé
    elif minute < 60:
        # Mi-temps, analyser l'intensité
        if total_buts >= 3:
            return 80  # Match très ouvert
        elif total_buts >= 2:
            return 65  # Match équilibré
        else:
            return 40  # Match défensif
    else:
        # Fin de match, analyser les besoins
        if abs(score1 - score2) <= 1:
            return 70  # Match serré, intensité élevée
        else:
            return 35  # Match plié

def analyser_force_noms_equipes(team1, team2, league):
    """Analyse la force des équipes selon leurs noms et ligue"""
    equipes_top = ["real madrid", "barcelona", "psg", "manchester city", "liverpool", "bayern", "juventus"]
    ligues_top = ["premier league", "la liga", "serie a", "bundesliga", "ligue 1", "champions league"]

    team1_lower = team1.lower()
    team2_lower = team2.lower()
    league_lower = league.lower()

    score = 50  # Base

    # Bonus pour équipes top
    if any(top in team1_lower for top in equipes_top):
        score += 15
    if any(top in team2_lower for top in equipes_top):
        score += 15

    # Bonus pour ligues top
    if any(top in league_lower for top in ligues_top):
        score += 10

    return min(score, 90)

def analyser_conditions_match(league, minute):
    """Analyse les conditions générales du match"""
    score = 50

    # Bonus selon la ligue
    if "champions league" in league.lower():
        score += 20  # Matches de haut niveau
    elif any(top in league.lower() for top in ["premier", "la liga", "serie a", "bundesliga"]):
        score += 15

    # Ajustement selon le moment du match
    if 70 <= minute <= 85:
        score += 10  # Moment crucial
    elif minute > 90:
        score += 15  # Prolongations, intensité max

    return min(score, 85)

def analyser_cotes(odds_data, team1, team2):
    """Analyse les cotes pour générer une prédiction"""
    if not odds_data:
        return "Match équilibré"

    cotes = {}
    for odd in odds_data:
        if isinstance(odd, dict) and 'type' in odd and 'cote' in odd:
            if odd['type'] in ['1', '2', 'X']:
                try:
                    cotes[odd['type']] = float(odd['cote'])
                except (ValueError, TypeError):
                    continue

    if not cotes:
        return "Données insuffisantes"

    # Trouver le favori (cote la plus basse)
    favori = min(cotes.items(), key=lambda x: x[1])

    if favori[0] == '1':
        confiance = min(90, int(100 - (favori[1] - 1) * 30))
        return f"{team1} favori (confiance: {confiance}%)"
    elif favori[0] == '2':
        confiance = min(90, int(100 - (favori[1] - 1) * 30))
        return f"{team2} favori (confiance: {confiance}%)"
    else:
        return "Match nul probable"

class SystemePredictionUnifie:
    """🎯 Système de prédiction unifié 100% API - TOTAUX UNIQUEMENT DE L'API"""

    def __init__(self, team1, team2, league, odds_data, sport, paris_alternatifs=None):
        self.team1 = team1
        self.team2 = team2
        self.league = league
        self.odds_data = odds_data or []
        self.sport = sport
        # IMPORTANT : Utilise UNIQUEMENT les paris de l'API
        self.paris_alternatifs = paris_alternatifs or []
        print(f"🎯 SystemePredictionUnifie initialisé avec {len(self.paris_alternatifs)} paris API")

        # Calculer les forces des équipes DEPUIS LES VRAIES COTES
        self.force1 = calculer_force_equipe_depuis_cotes(odds_data, "1")
        self.force2 = calculer_force_equipe_depuis_cotes(odds_data, "2")

        # Analyser les cotes une seule fois
        self.analyse_cotes = self._analyser_cotes_detaillee()

        # Identifier les 1-2 meilleures options
        self.options_principales = self._identifier_options_principales()

    def _analyser_cotes_detaillee(self):
        """Analyse détaillée des cotes pour tous les marchés"""
        analyse = {
            'cotes_1x2': {},
            'favori': None,
            'confiance_favori': 0,
            'equilibre_match': 'moyen'
        }

        # Analyser les cotes 1X2
        for odd in self.odds_data:
            if isinstance(odd, dict) and 'type' in odd and 'cote' in odd:
                if odd['type'] in ['1', '2', 'X']:
                    try:
                        analyse['cotes_1x2'][odd['type']] = float(odd['cote'])
                    except (ValueError, TypeError):
                        continue

        if analyse['cotes_1x2']:
            # Trouver le favori
            favori = min(analyse['cotes_1x2'].items(), key=lambda x: x[1])
            analyse['favori'] = favori[0]
            analyse['confiance_favori'] = min(95, int(100 - (favori[1] - 1) * 25))

            # Déterminer l'équilibre du match
            cotes_values = list(analyse['cotes_1x2'].values())
            ecart_max = max(cotes_values) - min(cotes_values)
            if ecart_max < 0.5:
                analyse['equilibre_match'] = 'très_equilibre'
            elif ecart_max < 1.0:
                analyse['equilibre_match'] = 'equilibre'
            elif ecart_max < 2.0:
                analyse['equilibre_match'] = 'moyen'
            else:
                analyse['equilibre_match'] = 'desequilibre'

        return analyse

    def _identifier_options_principales(self):
        """Identifie les 1-2 meilleures options à analyser ensemble - BASÉ SUR LES VRAIES COTES"""
        options = []

        # Option 1: Résultat 1X2 (TOUJOURS le favori selon les cotes réelles)
        if self.analyse_cotes['cotes_1x2']:
            # Trouver le VRAI favori selon les cotes (cote la plus faible = plus probable)
            cotes_triees = sorted(self.analyse_cotes['cotes_1x2'].items(), key=lambda x: x[1])
            vrai_favori = cotes_triees[0][0]  # Type avec la cote la plus faible
            cote_favori = cotes_triees[0][1]

            # FORCER le système à prédire le favori selon les cotes
            if vrai_favori == '1':
                option1 = {
                    'type': 'resultat_1x2',
                    'prediction': f"Victoire {self.team1}",
                    'cote': cote_favori,
                    'confiance': min(95, int((1 / cote_favori) * 100)),  # Confiance basée sur la cote
                    'equipe_cible': self.team1
                }
            elif vrai_favori == '2':
                option1 = {
                    'type': 'resultat_1x2',
                    'prediction': f"Victoire {self.team2}",
                    'cote': cote_favori,
                    'confiance': min(95, int((1 / cote_favori) * 100)),
                    'equipe_cible': self.team2
                }
            else:  # X (nul)
                option1 = {
                    'type': 'resultat_1x2',
                    'prediction': "Match nul",
                    'cote': cote_favori,
                    'confiance': min(95, int((1 / cote_favori) * 100)),
                    'equipe_cible': None
                }
            options.append(option1)
        else:
            # Fallback si pas de cotes disponibles
            option1 = {
                'type': 'resultat_1x2',
                'prediction': f"Victoire {self.team1}",
                'cote': 2.0,
                'confiance': 50,
                'equipe_cible': self.team1
            }
            options.append(option1)

        # Option 2: Meilleur pari alternatif (si disponible)
        if self.paris_alternatifs:
            # Filtrer les paris intéressants (cote entre 1.5 et 3.0)
            paris_interessants = [
                p for p in self.paris_alternatifs
                if 1.5 <= float(p.get("cote", 999)) <= 3.0
            ]

            if paris_interessants:
                # Prendre le pari avec la meilleure cote (plus faible = plus probable)
                meilleur_pari = min(paris_interessants, key=lambda x: float(x["cote"]))

                option2 = {
                    'type': 'pari_alternatif',
                    'prediction': meilleur_pari['nom'],
                    'cote': float(meilleur_pari['cote']),
                    'confiance': min(90, int((1 / float(meilleur_pari['cote'])) * 100)),
                    'equipe_cible': self._detecter_equipe_cible(meilleur_pari['nom']),
                    'details': meilleur_pari
                }
                options.append(option2)

        return options[:2]  # Maximum 2 options

    def _detecter_equipe_cible(self, nom_pari):
        """Détecte quelle équipe est ciblée par un pari"""
        nom_lower = nom_pari.lower()
        if self.team1.lower() in nom_lower:
            return self.team1
        elif self.team2.lower() in nom_lower:
            return self.team2
        elif "o1" in nom_lower or "équipe 1" in nom_lower:
            return self.team1
        elif "o2" in nom_lower or "équipe 2" in nom_lower:
            return self.team2
        return None

    def generer_prediction_unifiee(self):
        """Génère une prédiction unifiée où tous les systèmes prennent une décision ensemble"""
        if not self.options_principales:
            return "Données insuffisantes pour une prédiction fiable"

        # PHASE 1: Collecte des données par tous les systèmes
        donnees_globales = self._collecter_donnees_tous_systemes()

        # PHASE 2: Délibération collective des systèmes
        decision_collective = self._deliberation_collective(donnees_globales)

        # PHASE 3: Génération de la recommandation finale unique
        return self._generer_decision_finale(decision_collective)

    def _collecter_donnees_tous_systemes(self):
        """Phase 1: Tous les systèmes collectent leurs données sur toutes les options"""
        donnees = {
            'options': self.options_principales,
            'systemes': {
                'statistique': {},
                'cotes': {},
                'simulation': {},
                'forme': {}
            },
            'contexte_match': {
                'equilibre': self.analyse_cotes['equilibre_match'],
                'favori': self.analyse_cotes['favori'],
                'confiance_favori': self.analyse_cotes['confiance_favori']
            }
        }

        # Chaque système analyse toutes les options
        for option in self.options_principales:
            option_id = option['type'] + '_' + str(option['cote'])

            donnees['systemes']['statistique'][option_id] = self._analyse_statistique(option)
            donnees['systemes']['cotes'][option_id] = self._analyse_cotes_option(option)
            donnees['systemes']['simulation'][option_id] = self._simulation_monte_carlo(option)
            donnees['systemes']['forme'][option_id] = self._analyse_forme(option)

        return donnees

    def _deliberation_collective(self, donnees):
        """Phase 2: Délibération collective où tous les systèmes débattent ensemble"""

        # Chaque système vote pour sa meilleure option
        votes_systemes = {}

        for nom_systeme, analyses in donnees['systemes'].items():
            # Trouver la meilleure option selon ce système
            meilleure_option = None
            meilleur_score = 0

            for option_id, analyse in analyses.items():
                score = analyse['probabilite'] * (analyse['confiance'] / 100)
                if score > meilleur_score:
                    meilleur_score = score
                    meilleure_option = option_id

            votes_systemes[nom_systeme] = {
                'option_preferee': meilleure_option,
                'score': meilleur_score,
                'confiance': analyses[meilleure_option]['confiance'] if meilleure_option else 0
            }

        # Négociation entre systèmes pour trouver un consensus
        consensus = self._negociation_consensus(votes_systemes, donnees)

        return consensus

    def _negociation_consensus(self, votes_systemes, donnees):
        """Négociation entre systèmes pour arriver à un consensus"""

        # Compter les votes pour chaque option
        compteur_votes = {}
        scores_cumules = {}

        for vote in votes_systemes.values():
            option = vote['option_preferee']
            if option:
                compteur_votes[option] = compteur_votes.get(option, 0) + 1
                scores_cumules[option] = scores_cumules.get(option, 0) + vote['score']

        # Si unanimité ou majorité claire
        if compteur_votes:
            option_majoritaire = max(compteur_votes.items(), key=lambda x: x[1])

            # Vérifier si c'est un consensus fort (3+ systèmes d'accord)
            if option_majoritaire[1] >= 3:
                decision_type = "CONSENSUS_FORT"
                confiance_collective = 85 + (option_majoritaire[1] * 5)
            elif option_majoritaire[1] >= 2:
                decision_type = "MAJORITE"
                confiance_collective = 70 + (option_majoritaire[1] * 5)
            else:
                decision_type = "DIVISION"
                confiance_collective = 50

            # Trouver l'option correspondante
            option_choisie = None
            for option in donnees['options']:
                option_id = option['type'] + '_' + str(option['cote'])
                if option_id == option_majoritaire[0]:
                    option_choisie = option
                    break

            return {
                'option_finale': option_choisie,
                'type_decision': decision_type,
                'confiance_collective': min(95, confiance_collective),
                'votes_detail': votes_systemes,
                'score_final': scores_cumules.get(option_majoritaire[0], 0)
            }

        # Aucun consensus - prendre la première option par défaut
        return {
            'option_finale': donnees['options'][0] if donnees['options'] else None,
            'type_decision': "DEFAUT",
            'confiance_collective': 30,
            'votes_detail': votes_systemes,
            'score_final': 0
        }

    def _analyse_statistique(self, option):
        """Système de prédiction statistique"""
        if option['type'] == 'resultat_1x2':
            # Calculer les probabilités basées sur les forces
            total_force = sum(self.force1) + sum(self.force2)
            prob_team1 = (sum(self.force1) / total_force) * 100
            prob_team2 = (sum(self.force2) / total_force) * 100

            if option['equipe_cible'] == self.team1:
                probabilite = prob_team1
            elif option['equipe_cible'] == self.team2:
                probabilite = prob_team2
            else:  # Match nul
                probabilite = max(15, 100 - prob_team1 - prob_team2)
        else:
            # Pour les paris alternatifs, utiliser la cote comme base
            probabilite = min(85, (1 / option['cote']) * 100)

        return {
            'probabilite': probabilite,
            'confiance': min(90, probabilite * 0.9),
            'recommandation': 'favorable' if probabilite > 60 else 'neutre' if probabilite > 40 else 'defavorable'
        }

    def _analyse_cotes_option(self, option):
        """Analyse basée sur les cotes du marché"""
        cote = option['cote']
        probabilite_implicite = (1 / cote) * 100

        # Ajuster selon l'équilibre du match
        if self.analyse_cotes['equilibre_match'] == 'très_equilibre':
            ajustement = 0.95
        elif self.analyse_cotes['equilibre_match'] == 'equilibre':
            ajustement = 1.0
        elif self.analyse_cotes['equilibre_match'] == 'desequilibre':
            ajustement = 1.1
        else:
            ajustement = 1.05

        probabilite_ajustee = min(95, probabilite_implicite * ajustement)

        return {
            'probabilite': probabilite_ajustee,
            'confiance': min(85, probabilite_ajustee * 0.85),
            'recommandation': 'favorable' if cote < 2.0 else 'neutre' if cote < 2.5 else 'defavorable'
        }

    def _simulation_monte_carlo(self, option):
        """NOUVELLE MÉTHODE : Utilise les VRAIES COTES au lieu de simulations aléatoires"""

        # NOUVELLE MÉTHODE : Utiliser les vraies probabilités des cotes
        probabilites = calculer_probabilites_depuis_cotes(self.odds_data)

        if option['type'] == 'resultat_1x2':
            if option['equipe_cible'] == self.team1:
                probabilite = probabilites.get('1', 33.33)
            elif option['equipe_cible'] == self.team2:
                probabilite = probabilites.get('2', 33.33)
            elif option['equipe_cible'] is None:  # Match nul
                probabilite = probabilites.get('X', 33.33)
            else:
                probabilite = 50.0
        else:
            # Pour les autres types de paris, utiliser la cote directement
            if 'cote' in option and option['cote'] > 0:
                probabilite = (1 / option['cote']) * 100
            else:
                probabilite = 50.0

        return {
            'probabilite': probabilite,
            'confiance': min(80, probabilite * 0.8),
            'recommandation': 'favorable' if probabilite > 55 else 'neutre' if probabilite > 35 else 'defavorable'
        }

    def _analyse_forme(self, option):
        """Analyse de la forme des équipes"""
        # Simuler une analyse de forme basée sur la ligue et les noms d'équipes
        if option['equipe_cible'] == self.team1:
            force_relative = sum(self.force1) / (sum(self.force1) + sum(self.force2))
        elif option['equipe_cible'] == self.team2:
            force_relative = sum(self.force2) / (sum(self.force1) + sum(self.force2))
        else:
            force_relative = 0.33  # Match nul

        probabilite = force_relative * 100

        return {
            'probabilite': probabilite,
            'confiance': min(75, probabilite * 0.75),
            'recommandation': 'favorable' if probabilite > 50 else 'neutre' if probabilite > 30 else 'defavorable'
        }

    def _generer_decision_finale(self, decision_collective):
        """Phase 3: Génération de la décision finale unique"""

        if not decision_collective['option_finale']:
            return "❌ AUCUN CONSENSUS: Les systèmes n'arrivent pas à s'accorder"

        option = decision_collective['option_finale']
        type_decision = decision_collective['type_decision']
        confiance = decision_collective['confiance_collective']

        # Icône selon le type de décision
        if type_decision == "CONSENSUS_FORT":
            icone = "🎯"
            statut = "CONSENSUS UNANIME"
        elif type_decision == "MAJORITE":
            icone = "✅"
            statut = "MAJORITÉ D'ACCORD"
        elif type_decision == "DIVISION":
            icone = "⚖️"
            statut = "SYSTÈMES DIVISÉS"
        else:
            icone = "❓"
            statut = "DÉCISION PAR DÉFAUT"

        # Déterminer l'action recommandée
        if confiance >= 80:
            action = "MISE RECOMMANDÉE"
        elif confiance >= 65:
            action = "MISE MODÉRÉE"
        elif confiance >= 50:
            action = "MISE PRUDENTE"
        else:
            action = "ÉVITER CE PARI"

        # Équipe cible si applicable
        equipe_info = f" sur {option['equipe_cible']}" if option['equipe_cible'] else ""

        # Détail des votes pour transparence
        votes_detail = []
        for systeme, vote in decision_collective['votes_detail'].items():
            if vote['option_preferee']:
                votes_detail.append(f"{systeme.title()}: ✓")
            else:
                votes_detail.append(f"{systeme.title()}: ✗")

        return (f"{icone} {statut}: {option['prediction']}{equipe_info} | "
                f"Cote: {option['cote']} | Confiance: {confiance:.1f}% | "
                f"🎯 ACTION: {action} | "
                f"📊 Votes: [{', '.join(votes_detail)}]")

class SystemePredictionParisAlternatifs:
    """Système de prédiction spécialisé UNIQUEMENT pour les paris alternatifs"""

    def __init__(self, team1, team2, league, paris_alternatifs, sport="Football", score1=0, score2=0, minute=0):
        self.team1 = team1
        self.team2 = team2
        self.league = league
        self.paris_alternatifs = paris_alternatifs or []
        self.sport = sport

        # DONNÉES TEMPS RÉEL DU MATCH
        self.score1 = score1  # Score actuel équipe 1
        self.score2 = score2  # Score actuel équipe 2
        self.minute = minute  # Minute de jeu actuelle
        self.total_buts_actuels = score1 + score2  # Total buts déjà marqués

        # Calculer les forces des équipes DEPUIS LES VRAIES COTES (pas disponibles ici, utiliser défaut)
        # TODO: Passer les odds_data au système alternatif
        self.force1 = [20, 35, 30, 15, 0]  # Défaut équilibré
        self.force2 = [20, 35, 30, 15, 0]  # Défaut équilibré

        # Analyser et catégoriser les paris alternatifs
        self.categories_paris = self._categoriser_paris_alternatifs()

        # Identifier les meilleures options par catégorie (en tenant compte du contexte temps réel)
        self.meilleures_options = self._identifier_meilleures_options_alternatives()

    def _categoriser_paris_alternatifs(self):
        """Catégorise les paris alternatifs par type"""
        categories = {
            'totaux': [],      # Over/Under buts
            'handicaps': [],   # Handicaps asiatiques/européens
            'corners': [],     # Paris sur les corners
            'pair_impair': [], # Pair/Impair
            'mi_temps': [],    # Paris mi-temps
            'equipes': [],     # Paris spécifiques aux équipes
            'autres': []       # Autres types
        }

        for pari in self.paris_alternatifs:
            nom = pari.get('nom', '').lower()

            if any(mot in nom for mot in ['plus de', 'moins de', 'total', 'over', 'under']):
                if 'corner' in nom:
                    categories['corners'].append(pari)
                else:
                    categories['totaux'].append(pari)
            elif 'handicap' in nom:
                categories['handicaps'].append(pari)
            elif any(mot in nom for mot in ['pair', 'impair', 'even', 'odd']):
                categories['pair_impair'].append(pari)
            elif any(mot in nom for mot in ['mi-temps', 'half', '1ère', '2ème']):
                categories['mi_temps'].append(pari)
            elif any(equipe in nom for equipe in [self.team1.lower(), self.team2.lower(), 'o1', 'o2']):
                categories['equipes'].append(pari)
            else:
                categories['autres'].append(pari)

        return categories

    def _identifier_meilleures_options_alternatives(self):
        """Identifie les 2 meilleures options parmi TOUS les paris alternatifs"""
        options_evaluees = []

        for categorie, paris in self.categories_paris.items():
            for pari in paris:
                try:
                    cote = float(pari.get('cote', 999))
                    # Filtrer les cotes intéressantes (entre 1.4 et 4.0)
                    if 1.4 <= cote <= 4.0:
                        evaluation = self._evaluer_pari_alternatif(pari, categorie)
                        options_evaluees.append({
                            'pari': pari,
                            'categorie': categorie,
                            'evaluation': evaluation,
                            'cote': cote
                        })
                except (ValueError, TypeError):
                    continue

        # Trier par score d'évaluation et prendre les 2 meilleures
        options_evaluees.sort(key=lambda x: x['evaluation']['score_global'], reverse=True)
        return options_evaluees[:2]

    def _evaluer_pari_alternatif(self, pari, categorie):
        """Évalue un pari alternatif selon plusieurs critères"""
        nom = pari.get('nom', '').lower()
        cote = float(pari.get('cote', 999))

        # Score de base selon la cote (plus la cote est faible, plus c'est probable)
        score_cote = min(100, (1 / cote) * 100)

        # Bonus selon la catégorie et le contexte
        bonus_categorie = 0

        if categorie == 'totaux':
            # Analyser si c'est cohérent avec les forces d'équipes
            if 'plus de' in nom:
                # Plus les équipes sont offensives, plus c'est probable
                force_offensive = (sum(self.force1[2:]) + sum(self.force2[2:])) / 2
                bonus_categorie = force_offensive * 0.3
            else:  # moins de
                force_defensive = (self.force1[0] + self.force1[1] + self.force2[0] + self.force2[1]) / 4
                bonus_categorie = force_defensive * 0.3

        elif categorie == 'handicaps':
            # Analyser l'équilibre des forces
            diff_forces = abs(sum(self.force1) - sum(self.force2))
            if diff_forces > 20:  # Match déséquilibré
                bonus_categorie = 15
            else:
                bonus_categorie = 5

        elif categorie == 'corners':
            # Les matchs offensifs génèrent plus de corners
            force_offensive_totale = sum(self.force1[2:]) + sum(self.force2[2:])
            bonus_categorie = min(20, force_offensive_totale * 0.2)

        elif categorie == 'pair_impair':
            # Légèrement favoriser "impair" dans les matchs équilibrés
            if 'impair' in nom:
                bonus_categorie = 8
            else:
                bonus_categorie = 5

        elif categorie == 'equipes':
            # Favoriser l'équipe la plus forte
            if any(mot in nom for mot in [self.team1.lower(), 'o1']):
                if sum(self.force1) > sum(self.force2):
                    bonus_categorie = 15
                else:
                    bonus_categorie = -10
            elif any(mot in nom for mot in [self.team2.lower(), 'o2']):
                if sum(self.force2) > sum(self.force1):
                    bonus_categorie = 15
                else:
                    bonus_categorie = -10

        # Score final
        score_global = score_cote + bonus_categorie

        return {
            'score_cote': score_cote,
            'bonus_categorie': bonus_categorie,
            'score_global': min(100, max(0, score_global)),
            'probabilite_estimee': min(95, score_global),
            'confiance': min(90, score_cote * 0.8 + bonus_categorie * 0.5)
        }

    def generer_decision_collective_alternative(self):
        """Génère une décision collective spécialisée pour les paris alternatifs"""
        if not self.meilleures_options:
            return "❌ AUCUN PARI ALTERNATIF INTÉRESSANT TROUVÉ"

        # Phase 1: Collecte des données spécialisées
        donnees_alternatives = self._collecter_donnees_alternatives()

        # Phase 2: Délibération spécialisée
        decision_alternative = self._deliberation_alternative(donnees_alternatives)

        # Phase 3: Recommandation finale alternative
        return self._generer_recommandation_alternative(decision_alternative)

    def _collecter_donnees_alternatives(self):
        """Collecte spécialisée pour les paris alternatifs"""
        donnees = {
            'options': self.meilleures_options,
            'systemes_specialises': {
                'analyseur_totaux': {},
                'analyseur_handicaps': {},
                'analyseur_corners': {},
                'analyseur_forme': {}
            },
            'contexte_match': {
                'style_jeu_team1': self._analyser_style_jeu(self.team1, self.force1),
                'style_jeu_team2': self._analyser_style_jeu(self.team2, self.force2),
                'equilibre_forces': abs(sum(self.force1) - sum(self.force2))
            }
        }

        # Chaque système spécialisé analyse les options
        for option in self.meilleures_options:
            option_id = f"{option['categorie']}_{option['cote']}"

            donnees['systemes_specialises']['analyseur_totaux'][option_id] = self._analyse_totaux(option)
            donnees['systemes_specialises']['analyseur_handicaps'][option_id] = self._analyse_handicaps(option)
            donnees['systemes_specialises']['analyseur_corners'][option_id] = self._analyse_corners(option)
            donnees['systemes_specialises']['analyseur_forme'][option_id] = self._analyse_forme_alternative(option)

        return donnees

    def _analyser_style_jeu(self, team, force):
        """Analyse le style de jeu d'une équipe"""
        total_force = sum(force)
        if total_force == 0:
            return "equilibre"

        # Calculer les pourcentages
        defensif = (force[0] + force[1]) / total_force
        offensif = (force[3] + force[4]) / total_force

        if offensif > 0.6:
            return "tres_offensif"
        elif offensif > 0.4:
            return "offensif"
        elif defensif > 0.6:
            return "tres_defensif"
        elif defensif > 0.4:
            return "defensif"
        else:
            return "equilibre"

    def _analyse_totaux(self, option):
        """Système spécialisé pour l'analyse des totaux - PREND EN COMPTE LE SCORE ACTUEL"""
        # Vérification de sécurité pour la structure
        if 'pari' in option:
            pari = option['pari']
            nom = pari.get('nom', '').lower()
        elif 'nom' in option:
            # Nouvelle structure directe
            nom = option.get('nom', '').lower()
            pari = option
        else:
            return {'probabilite': 50, 'recommandation': 'neutre', 'details': 'Structure inconnue'}

        # ANALYSE TEMPS RÉEL : Score actuel + prédiction du reste du match
        buts_restants_team1 = 0
        buts_restants_team2 = 0

        # Estimer les buts restants selon le temps écoulé
        if self.minute > 0 and self.minute < 90:
            temps_restant_ratio = (90 - self.minute) / 90
            # Prédire les buts restants proportionnellement au temps
            buts_restants_team1 = random.choices([0, 1, 2], weights=[0.6, 0.3, 0.1])[0] * temps_restant_ratio
            buts_restants_team2 = random.choices([0, 1, 2], weights=[0.6, 0.3, 0.1])[0] * temps_restant_ratio

        # TOTAL FINAL PRÉDIT = Score actuel + Buts restants estimés
        total_final_predit = self.total_buts_actuels + buts_restants_team1 + buts_restants_team2

        if 'plus de' in nom:
            # Extraire le seuil (ex: "plus de 2.5")
            seuil_match = re.search(r'(\d+\.?\d*)', nom)
            if seuil_match:
                seuil = float(seuil_match.group(1))

                # LOGIQUE TEMPS RÉEL STRICTE
                if self.total_buts_actuels >= seuil:
                    # Seuil déjà atteint !
                    probabilite = 95
                elif self.total_buts_actuels + 1 >= seuil and self.minute < 70:
                    # Très proche du seuil avec beaucoup de temps
                    probabilite = 80
                elif self.total_buts_actuels + 1 >= seuil and self.minute < 85:
                    # Proche du seuil avec un peu de temps
                    probabilite = 65
                elif self.minute > 80 and (seuil - self.total_buts_actuels) > 1:
                    # Fin de match, seuil loin d'être atteint
                    probabilite = 15
                elif total_final_predit > seuil:
                    # Prédiction positive
                    probabilite = 60
                else:
                    # Peu probable
                    probabilite = 30
            else:
                probabilite = 60

        elif 'moins de' in nom:
            seuil_match = re.search(r'(\d+\.?\d*)', nom)
            if seuil_match:
                seuil = float(seuil_match.group(1))

                # LOGIQUE TEMPS RÉEL STRICTE
                if self.total_buts_actuels >= seuil:
                    # Seuil déjà dépassé !
                    probabilite = 5
                elif self.minute > 80 and self.total_buts_actuels < seuil - 1:
                    # Fin de match, seuil loin d'être atteint
                    probabilite = 90
                elif self.minute > 70 and self.total_buts_actuels < seuil:
                    # Fin de match approche, seuil pas encore atteint
                    probabilite = 75
                elif total_final_predit < seuil:
                    # Prédiction positive
                    probabilite = 65
                else:
                    # Peu probable
                    probabilite = 35
            else:
                probabilite = 40
        else:
            probabilite = 50

        return {
            'probabilite': probabilite,
            'confiance': min(95, probabilite * 0.9),
            'recommandation': 'favorable' if probabilite > 65 else 'neutre' if probabilite > 45 else 'defavorable',
            'contexte_temps_reel': f"Score: {self.score1}-{self.score2} ({self.total_buts_actuels} buts) - {self.minute}'"
        }

    def _analyse_handicaps(self, option):
        """Système spécialisé pour l'analyse des handicaps"""
        # Vérification de sécurité pour la structure
        if 'pari' in option:
            pari = option['pari']
            nom = pari.get('nom', '').lower()
        elif 'nom' in option:
            nom = option.get('nom', '').lower()
            pari = option
        else:
            return {'probabilite': 50, 'recommandation': 'neutre', 'details': 'Structure inconnue'}

        # Analyser la différence de force entre les équipes
        force_team1 = sum(self.force1)
        force_team2 = sum(self.force2)
        diff_force = force_team1 - force_team2

        probabilite = 50  # Base

        if 'handicap' in nom:
            if any(mot in nom for mot in [self.team1.lower(), 'o1']):
                # Handicap sur team1
                if diff_force > 10:  # Team1 plus forte
                    probabilite = 75
                elif diff_force > 0:
                    probabilite = 65
                else:
                    probabilite = 35
            elif any(mot in nom for mot in [self.team2.lower(), 'o2']):
                # Handicap sur team2
                if diff_force < -10:  # Team2 plus forte
                    probabilite = 75
                elif diff_force < 0:
                    probabilite = 65
                else:
                    probabilite = 35

        return {
            'probabilite': probabilite,
            'confiance': min(80, probabilite * 0.8),
            'recommandation': 'favorable' if probabilite > 60 else 'neutre' if probabilite > 40 else 'defavorable'
        }

    def _analyse_corners(self, option):
        """Système spécialisé pour l'analyse des corners - PREND EN COMPTE LE TEMPS DE JEU"""
        # Vérification de sécurité pour la structure
        if 'pari' in option:
            pari = option['pari']
            nom = pari.get('nom', '').lower()
        elif 'nom' in option:
            nom = option.get('nom', '').lower()
            pari = option
        else:
            return {'probabilite': 50, 'recommandation': 'neutre', 'details': 'Structure inconnue'}

        # Les corners dépendent du style offensif des équipes
        style1 = self._analyser_style_jeu(self.team1, self.force1)
        style2 = self._analyser_style_jeu(self.team2, self.force2)

        # Calculer le nombre de corners probable pour le match complet
        corners_base = 8  # Moyenne pour 90 minutes

        if style1 in ['tres_offensif', 'offensif']:
            corners_base += 2
        if style2 in ['tres_offensif', 'offensif']:
            corners_base += 2

        # AJUSTEMENT TEMPS RÉEL : Estimer les corners selon le temps écoulé
        if self.minute > 0:
            # Estimer les corners déjà joués (approximation)
            corners_actuels_estimes = int((self.minute / 90) * corners_base)
            corners_restants_estimes = corners_base - corners_actuels_estimes
        else:
            corners_restants_estimes = corners_base

        probabilite = 50
        if 'plus de' in nom:
            seuil_match = re.search(r'(\d+)', nom)
            if seuil_match:
                seuil = int(seuil_match.group(1))

                # LOGIQUE TEMPS RÉEL pour corners
                if self.minute > 70:
                    # Fin de match - se baser sur l'estimation finale
                    corners_finaux_estimes = corners_actuels_estimes + corners_restants_estimes
                    probabilite = 80 if corners_finaux_estimes > seuil else 20
                else:
                    # Match en cours - plus conservateur
                    probabilite = 70 if corners_base > seuil else 35

        elif 'moins de' in nom:
            seuil_match = re.search(r'(\d+)', nom)
            if seuil_match:
                seuil = int(seuil_match.group(1))

                # LOGIQUE TEMPS RÉEL pour corners
                if self.minute > 70:
                    # Fin de match - se baser sur l'estimation finale
                    corners_finaux_estimes = corners_actuels_estimes + corners_restants_estimes
                    probabilite = 80 if corners_finaux_estimes < seuil else 20
                else:
                    # Match en cours - plus conservateur
                    probabilite = 70 if corners_base < seuil else 35

        return {
            'probabilite': probabilite,
            'confiance': min(80, probabilite * 0.8),
            'recommandation': 'favorable' if probabilite > 65 else 'neutre' if probabilite > 45 else 'defavorable',
            'contexte_temps_reel': f"Minute {self.minute} - Corners estimés: {corners_base}"
        }

    def _analyse_forme_alternative(self, option):
        """Système spécialisé pour l'analyse de forme alternative"""
        # Vérification de sécurité pour la structure
        if 'pari' in option:
            pari = option['pari']
        elif 'nom' in option:
            pari = option
        else:
            return {'probabilite': 50, 'recommandation': 'neutre', 'details': 'Structure inconnue'}

        categorie = option.get('categorie', 'autre')

        # Analyser selon la catégorie
        if categorie == 'pair_impair':
            # Dans les matchs équilibrés, légèrement plus de chance d'impair
            equilibre = abs(sum(self.force1) - sum(self.force2))
            if 'impair' in pari.get('nom', '').lower():
                probabilite = 55 if equilibre < 15 else 50
            else:
                probabilite = 45 if equilibre < 15 else 50
        elif categorie == 'equipes':
            # Analyser quelle équipe est favorisée
            if any(mot in pari.get('nom', '').lower() for mot in [self.team1.lower(), 'o1']):
                probabilite = 60 if sum(self.force1) > sum(self.force2) else 40
            else:
                probabilite = 60 if sum(self.force2) > sum(self.force1) else 40
        else:
            probabilite = 55  # Neutre pour les autres catégories

        return {
            'probabilite': probabilite,
            'confiance': min(70, probabilite * 0.7),
            'recommandation': 'favorable' if probabilite > 55 else 'neutre' if probabilite > 45 else 'defavorable'
        }

    def _deliberation_alternative(self, donnees):
        """Délibération spécialisée pour les paris alternatifs"""
        votes_systemes = {}

        # Chaque système spécialisé vote
        for nom_systeme, analyses in donnees['systemes_specialises'].items():
            meilleure_option = None
            meilleur_score = 0

            for option_id, analyse in analyses.items():
                score = analyse['probabilite'] * (analyse['confiance'] / 100)
                if score > meilleur_score:
                    meilleur_score = score
                    meilleure_option = option_id

            votes_systemes[nom_systeme] = {
                'option_preferee': meilleure_option,
                'score': meilleur_score,
                'confiance': analyses[meilleure_option]['confiance'] if meilleure_option else 0
            }

        # Négociation pour consensus
        return self._negociation_consensus_alternative(votes_systemes, donnees)

    def _negociation_consensus_alternative(self, votes_systemes, donnees):
        """Négociation spécialisée pour les paris alternatifs"""
        compteur_votes = {}
        scores_cumules = {}

        for vote in votes_systemes.values():
            option = vote['option_preferee']
            if option:
                compteur_votes[option] = compteur_votes.get(option, 0) + 1
                scores_cumules[option] = scores_cumules.get(option, 0) + vote['score']

        if compteur_votes:
            option_majoritaire = max(compteur_votes.items(), key=lambda x: x[1])

            # Déterminer le type de consensus
            if option_majoritaire[1] >= 3:
                decision_type = "CONSENSUS_ALTERNATIF_FORT"
                confiance_collective = 80 + (option_majoritaire[1] * 5)
            elif option_majoritaire[1] >= 2:
                decision_type = "MAJORITE_ALTERNATIVE"
                confiance_collective = 65 + (option_majoritaire[1] * 5)
            else:
                decision_type = "DIVISION_ALTERNATIVE"
                confiance_collective = 45

            # Trouver l'option correspondante
            option_choisie = None
            for option in donnees['options']:
                option_id = f"{option['categorie']}_{option['cote']}"
                if option_id == option_majoritaire[0]:
                    option_choisie = option
                    break

            return {
                'option_finale': option_choisie,
                'type_decision': decision_type,
                'confiance_collective': min(90, confiance_collective),
                'votes_detail': votes_systemes,
                'score_final': scores_cumules.get(option_majoritaire[0], 0)
            }

        return {
            'option_finale': donnees['options'][0] if donnees['options'] else None,
            'type_decision': "DEFAUT_ALTERNATIF",
            'confiance_collective': 30,
            'votes_detail': votes_systemes,
            'score_final': 0
        }

    def _generer_recommandation_alternative(self, decision):
        """Génère la recommandation finale pour les paris alternatifs"""
        if not decision['option_finale']:
            return "❌ AUCUN CONSENSUS SUR LES PARIS ALTERNATIFS"

        option = decision['option_finale']
        # Vérification de sécurité pour la structure
        if 'pari' in option:
            pari = option['pari']
        elif 'nom' in option:
            pari = option
        else:
            return "❌ STRUCTURE DE DONNÉES INVALIDE"

        type_decision = decision['type_decision']
        confiance = decision['confiance_collective']

        # Icône selon le type de décision
        if type_decision == "CONSENSUS_ALTERNATIF_FORT":
            icone = "🎯"
            statut = "CONSENSUS FORT (PARIS ALTERNATIFS)"
        elif type_decision == "MAJORITE_ALTERNATIVE":
            icone = "✅"
            statut = "MAJORITÉ (PARIS ALTERNATIFS)"
        else:
            icone = "⚖️"
            statut = "DIVISION (PARIS ALTERNATIFS)"

        # Action recommandée
        if confiance >= 75:
            action = "PARI ALTERNATIF FORTEMENT RECOMMANDÉ"
        elif confiance >= 60:
            action = "PARI ALTERNATIF RECOMMANDÉ"
        elif confiance >= 45:
            action = "PARI ALTERNATIF MODÉRÉ"
        else:
            action = "ÉVITER CE PARI ALTERNATIF"

        # Détail des votes
        votes_detail = []
        for systeme, vote in decision['votes_detail'].items():
            nom_court = systeme.replace('analyseur_', '').title()
            if vote['option_preferee']:
                votes_detail.append(f"{nom_court}: ✓")
            else:
                votes_detail.append(f"{nom_court}: ✗")

        return (f"{icone} {statut}: {pari['nom']} | "
                f"Cote: {pari['cote']} | Confiance: {confiance:.1f}% | "
                f"🎯 ACTION: {action} | "
                f"📊 Votes: [{', '.join(votes_detail)}] | "
                f"🏷️ Catégorie: {option['categorie'].title()}")

    def _analyser_cotes_detaillee(self):
        """Analyse détaillée des cotes pour tous les marchés"""
        analyse = {
            'cotes_1x2': {},
            'favori': None,
            'confiance_favori': 0,
            'equilibre_match': 'moyen'
        }

        # Analyser les cotes 1X2
        for odd in self.odds_data:
            if isinstance(odd, dict) and 'type' in odd and 'cote' in odd:
                if odd['type'] in ['1', '2', 'X']:
                    try:
                        analyse['cotes_1x2'][odd['type']] = float(odd['cote'])
                    except (ValueError, TypeError):
                        continue

        if analyse['cotes_1x2']:
            # Trouver le favori
            favori = min(analyse['cotes_1x2'].items(), key=lambda x: x[1])
            analyse['favori'] = favori[0]
            analyse['confiance_favori'] = min(95, int(100 - (favori[1] - 1) * 25))

            # Déterminer l'équilibre du match
            cotes_values = list(analyse['cotes_1x2'].values())
            ecart_max = max(cotes_values) - min(cotes_values)
            if ecart_max < 0.5:
                analyse['equilibre_match'] = 'très_equilibre'
            elif ecart_max < 1.0:
                analyse['equilibre_match'] = 'equilibre'
            elif ecart_max < 2.0:
                analyse['equilibre_match'] = 'moyen'
            else:
                analyse['equilibre_match'] = 'desequilibre'

        return analyse




    def _detecter_equipe_cible(self, nom_pari):
        """Détecte quelle équipe est ciblée par un pari"""
        nom_lower = nom_pari.lower()
        if self.team1.lower() in nom_lower:
            return self.team1
        elif self.team2.lower() in nom_lower:
            return self.team2
        elif "o1" in nom_lower or "équipe 1" in nom_lower:
            return self.team1
        elif "o2" in nom_lower or "équipe 2" in nom_lower:
            return self.team2
        return None

    def generer_prediction_unifiee(self):
        """Génère une prédiction unifiée où tous les systèmes prennent une décision ensemble"""
        if not self.options_principales:
            return "Données insuffisantes pour une prédiction fiable"

        # PHASE 1: Collecte des données par tous les systèmes
        donnees_globales = self._collecter_donnees_tous_systemes()

        # PHASE 2: Délibération collective des systèmes
        decision_collective = self._deliberation_collective(donnees_globales)

        # PHASE 3: Génération de la recommandation finale unique
        return self._generer_decision_finale(decision_collective)

    def _analyser_option_complete(self, option):
        """Analyse complète d'une option avec tous les systèmes de prédiction"""
        analyse = {
            'option': option,
            'systemes': {}
        }

        # Système 1: Analyse statistique
        analyse['systemes']['statistique'] = self._analyse_statistique(option)

        # Système 2: Analyse des cotes
        analyse['systemes']['cotes'] = self._analyse_cotes_option(option)

        # Système 3: Simulation Monte Carlo
        analyse['systemes']['simulation'] = self._simulation_monte_carlo(option)

        # Système 4: Analyse de forme (basée sur la ligue et les équipes)
        analyse['systemes']['forme'] = self._analyse_forme(option)

        # Consensus final
        analyse['consensus'] = self._calculer_consensus(analyse['systemes'])

        return analyse

    def _analyse_statistique(self, option):
        """Système de prédiction statistique"""
        if option['type'] == 'resultat_1x2':
            # Calculer les probabilités basées sur les forces
            total_force = sum(self.force1) + sum(self.force2)
            prob_team1 = (sum(self.force1) / total_force) * 100
            prob_team2 = (sum(self.force2) / total_force) * 100

            if option['equipe_cible'] == self.team1:
                probabilite = prob_team1
            elif option['equipe_cible'] == self.team2:
                probabilite = prob_team2
            else:  # Match nul
                probabilite = max(15, 100 - prob_team1 - prob_team2)
        else:
            # Pour les paris alternatifs, utiliser la cote comme base
            probabilite = min(85, (1 / option['cote']) * 100)

        return {
            'probabilite': probabilite,
            'confiance': min(90, probabilite * 0.9),
            'recommandation': 'favorable' if probabilite > 60 else 'neutre' if probabilite > 40 else 'defavorable'
        }

    def _analyse_cotes_option(self, option):
        """Analyse basée sur les cotes du marché"""
        cote = option['cote']
        probabilite_implicite = (1 / cote) * 100

        # Ajuster selon l'équilibre du match
        if self.analyse_cotes['equilibre_match'] == 'très_equilibre':
            ajustement = 0.95
        elif self.analyse_cotes['equilibre_match'] == 'equilibre':
            ajustement = 1.0
        elif self.analyse_cotes['equilibre_match'] == 'desequilibre':
            ajustement = 1.1
        else:
            ajustement = 1.05

        probabilite_ajustee = min(95, probabilite_implicite * ajustement)

        return {
            'probabilite': probabilite_ajustee,
            'confiance': min(85, probabilite_ajustee * 0.85),
            'recommandation': 'favorable' if cote < 2.0 else 'neutre' if cote < 2.5 else 'defavorable'
        }

    def _simulation_monte_carlo(self, option):
        """Simulation Monte Carlo pour prédire l'issue"""
        simulations = 1000
        succes = 0

        for _ in range(simulations):
            # Simuler un match
            buts1 = random.choices([0, 1, 2, 3, 4], weights=self.force1)[0]
            buts2 = random.choices([0, 1, 2, 3, 4], weights=self.force2)[0]

            # Vérifier si l'option est réalisée
            if option['type'] == 'resultat_1x2':
                if option['equipe_cible'] == self.team1 and buts1 > buts2:
                    succes += 1
                elif option['equipe_cible'] == self.team2 and buts2 > buts1:
                    succes += 1
                elif option['equipe_cible'] is None and buts1 == buts2:
                    succes += 1
            else:
                # Pour les paris alternatifs, simulation simplifiée
                if random.random() < (1 / option['cote']):
                    succes += 1

        probabilite = (succes / simulations) * 100

        return {
            'probabilite': probabilite,
            'confiance': min(80, probabilite * 0.8),
            'recommandation': 'favorable' if probabilite > 55 else 'neutre' if probabilite > 35 else 'defavorable'
        }

    def _analyse_forme(self, option):
        """Analyse de la forme des équipes"""
        # Simuler une analyse de forme basée sur la ligue et les noms d'équipes
        if option['equipe_cible'] == self.team1:
            force_relative = sum(self.force1) / (sum(self.force1) + sum(self.force2))
        elif option['equipe_cible'] == self.team2:
            force_relative = sum(self.force2) / (sum(self.force1) + sum(self.force2))
        else:
            force_relative = 0.33  # Match nul

        probabilite = force_relative * 100

        return {
            'probabilite': probabilite,
            'confiance': min(75, probabilite * 0.75),
            'recommandation': 'favorable' if probabilite > 50 else 'neutre' if probabilite > 30 else 'defavorable'
        }

    def _calculer_consensus(self, systemes):
        """Calcule le consensus de tous les systèmes"""
        probabilites = [s['probabilite'] for s in systemes.values()]
        confiances = [s['confiance'] for s in systemes.values()]

        # Moyenne pondérée (plus de poids aux systèmes avec plus de confiance)
        poids_total = sum(confiances)
        if poids_total > 0:
            probabilite_consensus = sum(p * c for p, c in zip(probabilites, confiances)) / poids_total
            confiance_consensus = sum(confiances) / len(confiances)
        else:
            probabilite_consensus = sum(probabilites) / len(probabilites)
            confiance_consensus = 50

        # Déterminer la recommandation finale
        if probabilite_consensus > 65:
            recommandation = 'très_favorable'
        elif probabilite_consensus > 50:
            recommandation = 'favorable'
        elif probabilite_consensus > 35:
            recommandation = 'neutre'
        else:
            recommandation = 'defavorable'

        return {
            'probabilite': probabilite_consensus,
            'confiance': confiance_consensus,
            'recommandation': recommandation
        }

    def _collecter_donnees_tous_systemes(self):
        """Phase 1: Tous les systèmes collectent leurs données sur toutes les options"""
        donnees = {
            'options': self.options_principales,
            'systemes': {
                'statistique': {},
                'cotes': {},
                'simulation': {},
                'forme': {}
            },
            'contexte_match': {
                'equilibre': self.analyse_cotes['equilibre_match'],
                'favori': self.analyse_cotes['favori'],
                'confiance_favori': self.analyse_cotes['confiance_favori']
            }
        }

        # Chaque système analyse toutes les options
        for option in self.options_principales:
            option_id = option['type'] + '_' + str(option['cote'])

            donnees['systemes']['statistique'][option_id] = self._analyse_statistique(option)
            donnees['systemes']['cotes'][option_id] = self._analyse_cotes_option(option)
            donnees['systemes']['simulation'][option_id] = self._simulation_monte_carlo(option)
            donnees['systemes']['forme'][option_id] = self._analyse_forme(option)

        return donnees

    def _deliberation_collective(self, donnees):
        """Phase 2: Délibération collective où tous les systèmes débattent ensemble"""

        # Chaque système vote pour sa meilleure option
        votes_systemes = {}

        for nom_systeme, analyses in donnees['systemes'].items():
            # Trouver la meilleure option selon ce système
            meilleure_option = None
            meilleur_score = 0

            for option_id, analyse in analyses.items():
                score = analyse['probabilite'] * (analyse['confiance'] / 100)
                if score > meilleur_score:
                    meilleur_score = score
                    meilleure_option = option_id

            votes_systemes[nom_systeme] = {
                'option_preferee': meilleure_option,
                'score': meilleur_score,
                'confiance': analyses[meilleure_option]['confiance'] if meilleure_option else 0
            }

        # Négociation entre systèmes pour trouver un consensus
        consensus = self._negociation_consensus(votes_systemes, donnees)

        return consensus

    def _negociation_consensus(self, votes_systemes, donnees):
        """Négociation entre systèmes pour arriver à un consensus"""

        # Compter les votes pour chaque option
        compteur_votes = {}
        scores_cumules = {}

        for nom_systeme, vote in votes_systemes.items():
            option = vote['option_preferee']
            if option:
                compteur_votes[option] = compteur_votes.get(option, 0) + 1
                scores_cumules[option] = scores_cumules.get(option, 0) + vote['score']

        # Si unanimité ou majorité claire
        if compteur_votes:
            option_majoritaire = max(compteur_votes.items(), key=lambda x: x[1])

            # Vérifier si c'est un consensus fort (3+ systèmes d'accord)
            if option_majoritaire[1] >= 3:
                decision_type = "CONSENSUS_FORT"
                confiance_collective = 85 + (option_majoritaire[1] * 5)
            elif option_majoritaire[1] >= 2:
                decision_type = "MAJORITE"
                confiance_collective = 70 + (option_majoritaire[1] * 5)
            else:
                decision_type = "DIVISION"
                confiance_collective = 50

            # Trouver l'option correspondante
            option_choisie = None
            for option in donnees['options']:
                option_id = option['type'] + '_' + str(option['cote'])
                if option_id == option_majoritaire[0]:
                    option_choisie = option
                    break

            return {
                'option_finale': option_choisie,
                'type_decision': decision_type,
                'confiance_collective': min(95, confiance_collective),
                'votes_detail': votes_systemes,
                'score_final': scores_cumules.get(option_majoritaire[0], 0)
            }

        # Aucun consensus - prendre la première option par défaut
        return {
            'option_finale': donnees['options'][0] if donnees['options'] else None,
            'type_decision': "DEFAUT",
            'confiance_collective': 30,
            'votes_detail': votes_systemes,
            'score_final': 0
        }

    def _generer_decision_finale(self, decision_collective):
        """Phase 3: Génération de la décision finale unique"""

        if not decision_collective['option_finale']:
            return "❌ AUCUN CONSENSUS: Les systèmes n'arrivent pas à s'accorder"

        option = decision_collective['option_finale']
        type_decision = decision_collective['type_decision']
        confiance = decision_collective['confiance_collective']

        # Icône selon le type de décision
        if type_decision == "CONSENSUS_FORT":
            icone = "🎯"
            statut = "CONSENSUS UNANIME"
        elif type_decision == "MAJORITE":
            icone = "✅"
            statut = "MAJORITÉ D'ACCORD"
        elif type_decision == "DIVISION":
            icone = "⚖️"
            statut = "SYSTÈMES DIVISÉS"
        else:
            icone = "❓"
            statut = "DÉCISION PAR DÉFAUT"

        # Déterminer l'action recommandée
        if confiance >= 80:
            action = "MISE RECOMMANDÉE"
        elif confiance >= 65:
            action = "MISE MODÉRÉE"
        elif confiance >= 50:
            action = "MISE PRUDENTE"
        else:
            action = "ÉVITER CE PARI"

        # Équipe cible si applicable
        equipe_info = f" sur {option['equipe_cible']}" if option['equipe_cible'] else ""

        # Détail des votes pour transparence
        votes_detail = []
        for systeme, vote in decision_collective['votes_detail'].items():
            if vote['option_preferee']:
                votes_detail.append(f"{systeme.title()}: ✓")
            else:
                votes_detail.append(f"{systeme.title()}: ✗")

        return (f"{icone} {statut}: {option['prediction']}{equipe_info} | "
                f"Cote: {option['cote']} | Confiance: {confiance:.1f}% | "
                f"🎯 ACTION: {action} | "
                f"📊 Votes: [{', '.join(votes_detail)}]")

def generer_prediction_intelligente(team1, team2, league, odds_data, sport):
    """Les moteurs de prédiction sont désactivés dans l'application."""
    return "Prédictions désactivées"

def generer_predictions_alternatives(team1, team2, league, paris_alternatifs, odds_data, score1=0, score2=0, minute=0):
    """Les moteurs de prédiction sont désactivés dans l'application."""
    return "Prédictions désactivées"

    # Ancien moteur conservé ci-dessous pour référence, sans appel possible.
    # VÉRIFICATION CRITIQUE : Y a-t-il des vrais paris alternatifs ?
    if not paris_alternatifs or len(paris_alternatifs) == 0:
        return "❌ AUCUN PARI ALTERNATIF DISPONIBLE dans l'API du bookmaker"

    # SYSTÈME 1: Système unifié original (pour référence/comparaison)
    systeme_unifie_original = SystemePredictionUnifie(team1, team2, league, odds_data, "football", paris_alternatifs)
    prediction_unifiee_originale = systeme_unifie_original.generer_prediction_unifiee()

    # SYSTÈME 2: Analyse UNIQUEMENT les vrais paris alternatifs disponibles
    systeme_alternatif = SystemePredictionParisAlternatifs(team1, team2, league, paris_alternatifs, "Football", score1, score2, minute)
    decision_alternative = systeme_alternatif.generer_decision_collective_alternative()

    # AFFICHAGE DES VRAIS PARIS DISPONIBLES
    vrais_paris = []
    for pari in paris_alternatifs[:3]:  # Afficher les 3 premiers
        nom = pari.get('nom', 'Pari inconnu')
        cote = pari.get('cote', 0)
        vrais_paris.append(f"{nom} (cote: {cote})")

    liste_vrais_paris = " | ".join(vrais_paris)
    contexte_temps_reel = f"⏱️ TEMPS RÉEL: {score1}-{score2} ({score1+score2} buts) - {minute}'"

    return f"🤖 SYSTÈME UNIFIÉ GÉNÉRAL: {prediction_unifiee_originale} | 🎲 SYSTÈME UNIFIÉ ALTERNATIFS: {decision_alternative} | 📋 VRAIS PARIS DISPONIBLES: {liste_vrais_paris} | {contexte_temps_reel}"

class AllianceSystemesPrediction:
    """🤝 ALLIANCE DE TOUS LES SYSTÈMES DE PRÉDICTION - MODE API EXTERNE"""

    def __init__(self, team1, team2, league, odds_data, paris_alternatifs, score1=0, score2=0, minute=0):
        self.team1 = team1
        self.team2 = team2
        self.league = league
        self.odds_data = odds_data
        self.paris_alternatifs = paris_alternatifs
        self.score1 = score1
        self.score2 = score2
        self.minute = minute

    def generer_alliance_complete(self):
        """🌐 ALLIANCE VIA API EXTERNE"""
        return {
            'prediction_alliance': 'MODE API EXTERNE',
            'score_alliance': 0.0,
            'niveau_alliance': '⏳ EN ATTENTE DES API',
            'recommandation': 'INTEGRATION DES API DE PRÉDICTION REQUISE',
            'systeme_dominant': 'API Externe',
            'convergence': '⏳ EN ATTENTE',
            'details_systemes': {
                'api_externe': {'prediction': 'En attente de configuration', 'confiance': 0},
                'status': 'PENDING_API_SETUP'
            },
            'meta': {
                'systemes_actifs': 0,
                'methode': 'API_EXTERN',
                'version': 'API-2024'
            }
        }


# ========== ROUTES POUR LES MATCHS COLLECTÉS - SYSTÈME ORACXPRED ==========

@app.route("/matchs-collectes")
def matchs_collectes():
    """Page publique des matchs collectés - Preuve de crédibilité du système"""
    
    # Récupérer les paramètres de filtrage et pagination
    page = request.args.get('page', 1, type=int)
    per_page = 20
    jeu_filter = request.args.get('jeu', 'all')
    statut_filter = request.args.get('statut', 'all')
    sort_by = request.args.get('sort', 'created_at_desc')
    
    # Construire la requête
    query = CollectedMatch.query
    
    # Appliquer les filtres
    if jeu_filter != 'all':
        query = query.filter(CollectedMatch.jeu == jeu_filter)
    
    if statut_filter != 'all':
        query = query.filter(CollectedMatch.statut == statut_filter)
    
    # Appliquer le tri
    if sort_by == 'created_at_desc':
        query = query.order_by(CollectedMatch.created_at.desc())
    elif sort_by == 'created_at_asc':
        query = query.order_by(CollectedMatch.created_at.asc())
    elif sort_by == 'heure_debut_desc':
        query = query.order_by(CollectedMatch.heure_debut.desc())
    elif sort_by == 'heure_debut_asc':
        query = query.order_by(CollectedMatch.heure_debut.asc())
    elif sort_by == 'jeu':
        query = query.order_by(CollectedMatch.jeu, CollectedMatch.created_at.desc())
    elif sort_by == 'statut':
        query = query.order_by(CollectedMatch.statut, CollectedMatch.created_at.desc())
    
    # Paginer
    matches_pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    matches = matches_pagination.items
    
    # Statistiques pour la page
    stats = {
        'total_matches': CollectedMatch.query.count(),
        'en_attente': CollectedMatch.query.filter_by(statut='en_attente').count(),
        'en_cours': CollectedMatch.query.filter_by(statut='en_cours').count(),
        'termine': CollectedMatch.query.filter_by(statut='termine').count(),
        'annule': CollectedMatch.query.filter_by(statut='annule').count(),
        'fifa': CollectedMatch.query.filter_by(jeu='FIFA').count(),
        'efootball': CollectedMatch.query.filter_by(jeu='eFootball').count(),
        'fc': CollectedMatch.query.filter_by(jeu='FC').count(),
        'last_24h': CollectedMatch.query.filter(
            CollectedMatch.created_at >= datetime.datetime.now() - datetime.timedelta(hours=24)
        ).count()
    }
    
    # Activité récente (logs)
    recent_logs = MatchCollectionLog.query.order_by(MatchCollectionLog.created_at.desc()).limit(5).all()
    
    template = '''
    <!DOCTYPE html>
    <html lang="fr">
    <head><link rel="icon" href="/static/assets/favicon-2026.png" type="image/png"><link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png"><link rel="manifest" href="/static/manifest.webmanifest"><meta name="theme-color" content="#5b64d8">
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Matchs Collectés - ORACXPRED</title>
        <style>
            * { margin: 0; padding: 0; box-sizing: border-box; }
            body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); min-height: 100vh; }
            .container { max-width: 1200px; margin: 0 auto; padding: 20px; }
            .header { text-align: center; color: white; margin-bottom: 30px; }
            .header h1 { font-size: 2.5em; margin-bottom: 10px; text-shadow: 2px 2px 4px rgba(0,0,0,0.3); }
            .header p { font-size: 1.2em; opacity: 0.9; }
            .stats-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 15px; margin-bottom: 30px; }
            .stat-card { background: rgba(255,255,255,0.95); padding: 20px; border-radius: 15px; text-align: center; box-shadow: 0 8px 32px rgba(0,0,0,0.1); backdrop-filter: blur(10px); }
            .stat-number { font-size: 2em; font-weight: bold; color: #667eea; margin-bottom: 5px; }
            .stat-label { color: #666; font-size: 0.9em; }
            .filters { background: rgba(255,255,255,0.95); padding: 20px; border-radius: 15px; margin-bottom: 30px; box-shadow: 0 8px 32px rgba(0,0,0,0.1); }
            .filter-row { display: flex; gap: 15px; flex-wrap: wrap; align-items: center; margin-bottom: 15px; }
            .filter-group { display: flex; flex-direction: column; min-width: 150px; }
            .filter-group label { font-weight: bold; margin-bottom: 5px; color: #333; }
            .filter-group select, .filter-group select { padding: 8px 12px; border: 2px solid #ddd; border-radius: 8px; font-size: 14px; }
            .matches-grid { display: grid; gap: 20px; margin-bottom: 30px; }
            .matches-grid { max-width:540px; margin:0 auto 20px; gap:10px; }
            .match-card { background:#fff; padding:14px; border:1px solid #e4e7f0; border-radius:16px; box-shadow:0 5px 18px rgba(34,43,75,.07); transition:transform .18s ease,box-shadow .18s ease; }
            .match-card:hover { transform:translateY(-2px); box-shadow:0 8px 24px rgba(34,43,75,.1); }
            .match-header { display:flex; justify-content:space-between; align-items:center; margin-bottom:9px; }
            .match-teams { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; }
            .team { text-align: center; flex: 1; }
            .team-name { font-weight:800; font-size:14px; color:#303954; }
            .vs { color:#667eea; font-weight:800; margin:0 10px; }
            .score { font-size:21px; font-weight:900; color:#515db3; }
            .match-info { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px; margin-top:8px; }
            .info-item { padding:7px; border-radius:9px; background:#f8f9fc; text-align:center; }
            .info-label { font-size:9px; color:#8992a6; margin-bottom:2px; }
            .info-value { overflow-wrap:anywhere; font-size:11px; font-weight:750; color:#303954; }
            .status-badge { padding: 4px 12px; border-radius: 20px; font-size: 0.8em; font-weight: bold; text-transform: uppercase; }
            .status-en_attente { background: #fff3cd; color: #856404; }
            .status-en_cours { background: #cce5ff; color: #004085; }
            .status-termine { background: #d4edda; color: #155724; }
            .status-annule { background: #f8d7da; color: #721c24; }
            .game-badge { padding: 4px 12px; border-radius: 15px; font-size: 0.8em; font-weight: bold; background: #667eea; color: white; }
            .pagination { display: flex; justify-content: center; gap: 10px; margin-top: 30px; }
            .pagination a { padding: 10px 15px; background: rgba(255,255,255,0.95); color: #667eea; text-decoration: none; border-radius: 8px; transition: all 0.3s ease; }
            .pagination a:hover { background: #667eea; color: white; }
            .pagination .current { background: #667eea; color: white; }
            .activity-log { background: rgba(255,255,255,0.95); padding: 20px; border-radius: 15px; margin-top: 30px; }
            .log-item { padding: 10px; border-left: 4px solid #667eea; margin-bottom: 10px; background: rgba(102,126,234,0.1); }
            .log-time { font-size: 0.8em; color: #666; }
            .log-message { color: #333; margin-top: 2px; }
            .footer { text-align: center; color: white; margin-top: 40px; opacity: 0.8; }
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>🎮 Matchs Collectés ORACXPRED</h1>
                <p>Base de données vivante - Preuve de crédibilité de notre IA prédictive</p>
            </div>
            
            <div class="stats-grid">
                <div class="stat-card">
                    <div class="stat-number">{{ stats.total_matches }}</div>
                    <div class="stat-label">Total Matchs</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.en_cours }}</div>
                    <div class="stat-label">En Cours</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.termine }}</div>
                    <div class="stat-label">Terminés</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.last_24h }}</div>
                    <div class="stat-label">Dernières 24h</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.fifa }}</div>
                    <div class="stat-label">FIFA</div>
                </div>
                <div class="stat-card">
                    <div class="stat-number">{{ stats.efootball }}</div>
                    <div class="stat-label">eFootball</div>
                </div>
            </div>
            
            <div class="filters">
                <form method="GET">
                    <div class="filter-row">
                        <div class="filter-group">
                            <label>Jeu</label>
                            <select name="jeu">
                                <option value="all" {% if jeu_filter == 'all' %}selected{% endif %}>Tous les jeux</option>
                                <option value="FIFA" {% if jeu_filter == 'FIFA' %}selected{% endif %}>FIFA</option>
                                <option value="eFootball" {% if jeu_filter == 'eFootball' %}selected{% endif %}>eFootball</option>
                                <option value="FC" {% if jeu_filter == 'FC' %}selected{% endif %}>FC</option>
                            </select>
                        </div>
                        <div class="filter-group">
                            <label>Statut</label>
                            <select name="statut">
                                <option value="all" {% if statut_filter == 'all' %}selected{% endif %}>Tous les statuts</option>
                                <option value="en_attente" {% if statut_filter == 'en_attente' %}selected{% endif %}>En attente</option>
                                <option value="en_cours" {% if statut_filter == 'en_cours' %}selected{% endif %}>En cours</option>
                                <option value="termine" {% if statut_filter == 'termine' %}selected{% endif %}>Terminé</option>
                                <option value="annule" {% if statut_filter == 'annule' %}selected{% endif %}>Annulé</option>
                            </select>
                        </div>
                        <div class="filter-group">
                            <label>Trier par</label>
                            <select name="sort">
                                <option value="created_at_desc" {% if sort_by == 'created_at_desc' %}selected{% endif %}>Plus récents</option>
                                <option value="created_at_asc" {% if sort_by == 'created_at_asc' %}selected{% endif %}>Plus anciens</option>
                                <option value="heure_debut_desc" {% if sort_by == 'heure_debut_desc' %}selected{% endif %}>Début plus récent</option>
                                <option value="heure_debut_asc" {% if sort_by == 'heure_debut_asc' %}selected{% endif %}>Début plus ancien</option>
                                <option value="jeu" {% if sort_by == 'jeu' %}selected{% endif %}>Jeu</option>
                                <option value="statut" {% if sort_by == 'statut' %}selected{% endif %}>Statut</option>
                            </select>
                        </div>
                        <div class="filter-group">
                            <label>&nbsp;</label>
                            <button type="submit" style="padding: 10px 20px; background: #667eea; color: white; border: none; border-radius: 8px; cursor: pointer; font-weight: bold;">Appliquer</button>
                        </div>
                    </div>
                </form>
            </div>
            
            <div class="matches-grid">
                {% for match in matches %}
                <div class="match-card">
                    <div class="match-header">
                        <span class="game-badge">{{ match.jeu }}</span>
                        <span class="status-badge status-{{ match.statut }}">{{ match.statut.replace('_', ' ') }}</span>
                    </div>
                    
                    <div class="match-teams">
                        <div class="team">
                            <div class="team-name">{{ match.equipe_domicile }}</div>
                        </div>
                        <div class="vs">VS</div>
                        <div class="team">
                            <div class="team-name">{{ match.equipe_exterieur }}</div>
                        </div>
                    </div>
                    
                    {% if match.score_domicile is not none %}
                    <div style="text-align: center; margin-bottom: 15px;">
                        <span class="score">{{ match.score_domicile }} - {{ match.score_exterieur }}</span>
                        {% if match.equipe_gagnante %}
                        <div style="margin-top: 5px; color: #155724; font-weight: bold;">🏆 {{ match.equipe_gagnante }}</div>
                        {% endif %}
                    </div>
                    {% endif %}
                    
                    <div class="match-info">
                        <div class="info-item">
                            <div class="info-label">Début</div>
                            <div class="info-value">{{ match.heure_debut.strftime('%d/%m %H:%M') if match.heure_debut else 'N/A' }}</div>
                        </div>
                        {% if match.heure_fin %}
                        <div class="info-item">
                            <div class="info-label">Fin</div>
                            <div class="info-value">{{ match.heure_fin.strftime('%d/%m %H:%M') }}</div>
                        </div>
                        {% endif %}
                        <div class="info-item">
                            <div class="info-label">Source</div>
                            <div class="info-value">{{ match.source_donnees or 'N/A' }}</div>
                        </div>
                        <div class="info-item">
                            <div class="info-label">ID</div>
                            <div class="info-value" style="font-size: 0.8em;">{{ match.unique_match_id[:8] }}...</div>
                        </div>
                    </div>
                </div>
                {% endfor %}
            </div>
            
            {% if matches_pagination.pages > 1 %}
            <div class="pagination">
                {% if matches_pagination.has_prev %}
                <a href="?page={{ matches_pagination.prev_num }}&jeu={{ jeu_filter }}&statut={{ statut_filter }}&sort={{ sort_by }}">«</a>
                {% endif %}
                
                {% for p in matches_pagination.iter_pages() %}
                    {% if p %}
                        {% if p == matches_pagination.page %}
                        <span class="current">{{ p }}</span>
                        {% else %}
                        <a href="?page={{ p }}&jeu={{ jeu_filter }}&statut={{ statut_filter }}&sort={{ sort_by }}">{{ p }}</a>
                        {% endif %}
                    {% else %}
                    <span>...</span>
                    {% endif %}
                {% endfor %}
                
                {% if matches_pagination.has_next %}
                <a href="?page={{ matches_pagination.next_num }}&jeu={{ jeu_filter }}&statut={{ statut_filter }}&sort={{ sort_by }}">»</a>
                {% endif %}
            </div>
            {% endif %}
            
            {% if recent_logs %}
            <div class="activity-log">
                <h3 style="margin-bottom: 15px; color: #333;">📊 Activité Récente du Système</h3>
                {% for log in recent_logs %}
                <div class="log-item">
                    <div class="log-time">{{ log.created_at.strftime('%d/%m %H:%M:%S') }}</div>
                    <div class="log-message">{{ log.message }}</div>
                </div>
                {% endfor %}
            </div>
            {% endif %}
            
            <div class="footer">
                <p>🤖 ORACXPRED - Système de collecte automatique • Données en temps réel</p>
                <p style="font-size: 0.9em; margin-top: 5px;">Powered by Advanced AI Technology</p>
            </div>
        </div>
    </body>
    </html>
    '''
    
    return render_template_string(template, 
        matches=matches, 
        matches_pagination=matches_pagination,
        stats=stats, 
        recent_logs=recent_logs,
        jeu_filter=jeu_filter,
        statut_filter=statut_filter,
        sort_by=sort_by
    )


@app.route("/api/matchs-collectes")
def api_matchs_collectes():
    """API JSON pour les matchs collectés"""
    
    # Paramètres
    limit = request.args.get('limit', 50, type=int)
    jeu_filter = request.args.get('jeu')
    statut_filter = request.args.get('statut')
    
    # Construire la requête
    query = CollectedMatch.query
    
    if jeu_filter:
        query = query.filter(CollectedMatch.jeu == jeu_filter)
    
    if statut_filter:
        query = query.filter(CollectedMatch.statut == statut_filter)
    
    # Limiter et ordonner
    matches = query.order_by(CollectedMatch.created_at.desc()).limit(limit).all()
    
    # Retourner en JSON
    return {
        'success': True,
        'data': [match.to_dict() for match in matches],
        'count': len(matches),
        'filters': {
            'jeu': jeu_filter,
            'statut': statut_filter,
            'limit': limit
        }
    }


@app.route("/api/collecte-stats")
def api_collecte_stats():
    """API pour les statistiques de collecte"""
    
    try:
        # Importer le collecteur si disponible
        from match_collector import MatchCollector
        collector = MatchCollector("simulated", 30)
        stats = collector.get_statistics()
        
        return {
            'success': True,
            'data': stats
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': str(e)
        }


def _announce_android_update_async():
    """Prévient par push qu'une nouvelle version Android vient d'être publiée.

    Lancé uniquement en production : une exécution locale partagerait la base
    et annoncerait une version encore absente du serveur.
    """
    if not _is_production:
        return

    def worker():
        import time as _time
        _time.sleep(8)
        with app.app_context():
            try:
                from push_notifications import announce_app_update
                result = announce_app_update()
                if result.get("users") or result.get("seeded"):
                    app.logger.info("Annonce de version Android : %s", result)
            except Exception:
                db.session.rollback()
                app.logger.exception("Annonce de la version Android impossible")

    threading.Thread(target=worker, daemon=True, name="android-update-announce").start()


_announce_android_update_async()


if __name__ == "__main__":
    # Configuration pour Render
    port = int(os.environ.get("PORT", 10000))
    host = os.environ.get("HOST", "0.0.0.0")

    print("🚀 SYSTÈME DE PRÉDICTION RÉVOLUTIONNAIRE")
    print("=" * 50)
    print(f"⚽ Application démarrée sur {host}:{port}")

    print("🌐 Mode API externe activé - Prêt pour intégration des API de prédiction")

    print("🎯 Toutes les fonctionnalités sont opérationnelles !")

    print("🎯 Toutes les fonctionnalités sont opérationnelles !")
    print("=" * 50)

    # Le flux SEGA ne montre l'état terminé que quelques secondes : le poller
    # capture la fin des matchs suivis sans dépendre de la cadence des crons.
    sega_tracking.start_poller(app)

    try:
        app.run(host=host, port=port, debug=False, threaded=True)
    except Exception as e:
        print(f"❌ Erreur de démarrage: {e}")
        import traceback
        traceback.print_exc()
