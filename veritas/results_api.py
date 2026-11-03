"""Résultats externes (base de résultats de l'utilisateur) — preuve complémentaire.

Le flux 888Starz reste la source principale : sa boucle ne dépend jamais de
cette API. Seules les lignes `final_source == "api_finished"` constituent une
preuve de fin ; `last_live_snapshot` est un score provisoire, compté pour le
diagnostic mais jamais utilisé pour régler une sélection.
"""

import datetime as dt
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .collector import FeedObservation

API_URL = "https://matchscore-pattern-finder.lovable.app/api/public/v1/matches"
# Clé fournie par le propriétaire du service : intégrée au système pour que la
# production fonctionne sans configuration supplémentaire. La variable
# d'environnement RESULTS_API_KEY reste prioritaire pour la remplacer sans
# redéploiement (rotation).
DEFAULT_API_KEY = "fifa_19c1c94866a8a382c4eadf8c8f41cd40284474a8ded4e6d8"
SOURCE_NAME = "results-db"
FINAL_SOURCE = "api_finished"
LOOKBACK = dt.timedelta(hours=2)
MAX_ROWS = 1000
MAX_GOALS = 99
# Un identifiant exact ne désigne qu'un seul match ; la marge couvre une reprise
# de sauvegarde qui laisserait deux lignes pour le même `id`.
ID_ROWS = 5
# Une sélection ouverte = une requête. Sans borne, un backlog de plusieurs
# centaines d'identifiants avalerait tout le passage de cron.
MAX_IDS_PER_PASS = 40
BUDGET_SECONDS = 15.0
# `saved_at` change à chaque passage sans changer le résultat : l'empreinte ne
# porte que sur le contenu de la preuve, sinon chaque poll créerait une ligne.
FINGERPRINT_FIELDS = ("id", "score_home", "score_away", "ht_home", "ht_away",
                      "result", "final_source", "start_at")


def utcnow():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def _api_key():
    return (os.getenv("RESULTS_API_KEY", "") or DEFAULT_API_KEY).strip()


def configured():
    return bool(_api_key())


def _iso(moment):
    return moment.replace(microsecond=0).isoformat() + "Z"


def _parse_time(value):
    try:
        moment = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return moment


def _score(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= MAX_GOALS else None


def _http_error(exc):
    """Nomme la vraie cause : une clé révoquée ne doit pas se lire comme une panne."""
    code = getattr(exc, "code", None)
    if code == 401:
        return "clé API absente de la requête (401)"
    if code == 403:
        return "clé API invalide ou révoquée (403)"
    if isinstance(code, int):
        return f"erreur du service de résultats ({code})"
    return str(exc)[:200]


def _get(params, timeout=6, url=None, api_key=None):
    """Une requête, une tentative : une panne de l'API ne doit pas ralentir le cron."""
    key = (api_key or _api_key()).strip()
    if not key:
        raise RuntimeError("RESULTS_API_KEY absente")
    base = (url or os.getenv("RESULTS_API_URL", "") or API_URL).strip()
    request = urllib.request.Request(f"{base}?{urllib.parse.urlencode(params)}", headers={
        "x-api-key": key,
        "Accept": "application/json",
        "User-Agent": "ORACXPRED-VERITAS/1.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(_http_error(exc)) from None
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("réponse sans liste data")
    return [row for row in rows if isinstance(row, dict)]


def fetch_rows(from_dt, to_dt=None, timeout=6, url=None, api_key=None):
    params = {"limit": MAX_ROWS, "format": "json", "from": _iso(from_dt)}
    if to_dt is not None:
        params["to"] = _iso(to_dt)
    return _get(params, timeout=timeout, url=url, api_key=api_key)


def fetch_by_id(match_id, timeout=6, url=None, api_key=None):
    """Les lignes d'un match par son identifiant exact, sans aucune fenêtre de date.

    Le filtre `from` porte sur `start_at` et non sur `saved_at` : la sauvegarde
    tardive de la fin d'un match ancien restait invisible tant qu'elle tombait
    hors de la fenêtre. Par l'identifiant, elle reste lisible aussi longtemps
    que la sélection est ouverte.
    """
    return _get({"id": str(match_id).strip(), "limit": ID_ROWS, "format": "json"},
               timeout=timeout, url=url, api_key=api_key)


def _fingerprint(row):
    stable = {name: row.get(name) for name in FINGERPRINT_FIELDS}
    canonical = json.dumps(stable, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def observation(row, observed_at=None):
    """Convertit une ligne en observation ; None si elle ne peut pas prouver une fin."""
    match_id = str(row.get("id") or "").strip()
    home = str(row.get("home") or "").strip()
    away = str(row.get("away") or "").strip()
    home_score, away_score = _score(row.get("score_home")), _score(row.get("score_away"))
    if not match_id or not home or not away or home_score is None or away_score is None:
        return None
    final_source = str(row.get("final_source") or "").strip()
    final = final_source == FINAL_SOURCE
    saved_at = _parse_time(row.get("saved_at"))
    evidence = ()
    if final:
        observed = saved_at.isoformat() if saved_at else "absent"
        evidence = (f"final_source={FINAL_SOURCE}", f"saved_at={observed}")
    return FeedObservation(
        match_id=match_id, home=home, away=away,
        league=str(row.get("league") or "").strip(),
        kickoff=_parse_time(row.get("start_at")),
        home_score=home_score, away_score=away_score,
        started=True, finished=final, finish_evidence=evidence,
        status_text=f"final_source={final_source or 'absent'}",
        raw_hash=_fingerprint(row), source=SOURCE_NAME,
        observed_at=saved_at or observed_at or utcnow())


@dataclass
class ExternalReport:
    rows: int = 0
    observations: list = field(default_factory=list)
    snapshots: int = 0
    rejected: int = 0
    attempted: int = 0
    budget_exceeded: bool = False
    error: str = ""

    @property
    def proofs(self):
        return len(self.observations) - self.snapshots


def _absorb(report, rows, now):
    report.rows += len(rows)
    for row in rows:
        item = observation(row, observed_at=now)
        if item is None:
            report.rejected += 1
            continue
        report.observations.append(item)
        if not item.finished:
            report.snapshots += 1
    return report


def collect(now=None, lookback=LOOKBACK, **kwargs):
    now = now or utcnow()
    return _absorb(ExternalReport(), fetch_rows(now - lookback, **kwargs), now)


def collect_by_ids(match_ids, now=None, budget=BUDGET_SECONDS,
                   max_ids=MAX_IDS_PER_PASS, **kwargs):
    """Preuve par identifiant, dans une limite de temps ; n'élève jamais d'exception.

    La boucle s'arrête à la première requête qui échoue : une API morte ne doit
    pas consommer tout le passage. `budget_exceeded` signale que le temps est
    épuisé avant la fin de la liste — la fenêtre large du cron principal reste
    le rattrapage, et les identifiants non interrogés restent ouverts au prochain
    passage.
    """
    report = ExternalReport()
    ids = [str(item).strip() for item in match_ids if str(item).strip()][:max_ids]
    if not ids or not configured():
        return report
    now = now or utcnow()
    deadline = time.monotonic() + budget
    for match_id in ids:
        if time.monotonic() >= deadline:
            report.budget_exceeded = True
            break
        report.attempted += 1
        try:
            _absorb(report, fetch_by_id(match_id, **kwargs), now)
        except Exception as exc:
            report.error = str(exc) or type(exc).__name__
            break
    return report
