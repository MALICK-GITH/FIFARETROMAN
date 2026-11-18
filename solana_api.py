"""Server-side adapter for the Solana 1X virtual FIFA prediction API.

Solana publishes the same G/T/P market grammar as the 888starz feed and uses
the same match identifiers, so a feed fixture can be paired with its model
row by `match_id` alone. This module refuses a match that the model did not
cover (or that belongs to a Penalty competition, whose measured accuracy is
the league baseline) instead of letting the coupon fall back silently.

Only markets the feed actually carries are mapped: 1X2, double chance, total
goals, team totals, both teams to score and the Asian handicap. Parity and
exact score are not published by Solana's live feed and stay out of reach.
"""

from __future__ import annotations

import os
import re
import threading
import time
from typing import Any

import requests


API_BASE = os.getenv(
    "SOLANA_API_BASE", "https://pitchside-league-oracle.lovable.app/api/public/v1"
).strip().rstrip("/")
TIMEOUT = (5, 25)
# Le flux est recalculé toutes les 30 s côté service : une minute de cache
# suffit à couvrir une génération de coupon sans figer une cote périmée.
PREDICTION_CACHE_SECONDS = 60
LEAGUE_CACHE_SECONDS = 6 * 60 * 60
# Même plancher de cote que le lot CALIBRE : une sélection sous 1.50 n'a pas
# sa place dans un coupon, même si le modèle la juge très probable.
MIN_BOOK_ODDS = 1.50

_LOCK = threading.RLock()
_PREDICTION_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_LEAGUE_CACHE: dict[str, Any] = {"at": 0.0, "value": None}

# (group, type) -> (famille du coupon, sélection, porte une ligne, ligne signée)
# G=8/T=4-6 est le libellé réel de Solana pour la double chance ; G=3 reste un
# alias d'ancien flux. G=2/T=7-8 porte un handicap signé, G=2854 le quart.
_MARKETS: dict[tuple[int, int], tuple[str, str, bool, bool]] = {
    (1, 1): ("1X2", "home", False, False),
    (1, 2): ("1X2", "draw", False, False),
    (1, 3): ("1X2", "away", False, False),
    (8, 4): ("Double chance", "1X", False, False),
    (8, 5): ("Double chance", "12", False, False),
    (8, 6): ("Double chance", "X2", False, False),
    (3, 4): ("Double chance", "1X", False, False),
    (3, 5): ("Double chance", "12", False, False),
    (3, 6): ("Double chance", "X2", False, False),
    (17, 9): ("Total de buts", "over", True, False),
    (17, 10): ("Total de buts", "under", True, False),
    (18, 9): ("Total de buts", "over", True, False),
    (18, 10): ("Total de buts", "under", True, False),
    (99, 3827): ("Total de buts", "over", True, False),
    (99, 3828): ("Total de buts", "under", True, False),
    (15, 11): ("Total équipe domicile", "over", True, False),
    (15, 12): ("Total équipe domicile", "under", True, False),
    (62, 13): ("Total équipe extérieur", "over", True, False),
    (62, 14): ("Total équipe extérieur", "under", True, False),
    (19, 180): ("Les deux marquent", "yes", False, False),
    (19, 181): ("Les deux marquent", "no", False, False),
    (20, 180): ("Les deux marquent", "yes", False, False),
    (20, 181): ("Les deux marquent", "no", False, False),
    (2, 7): ("Handicap", "home", True, True),
    (2, 8): ("Handicap", "away", True, True),
    (2854, 3829): ("Handicap", "home", True, True),
    (2854, 3830): ("Handicap", "away", True, True),
}


class SolanaError(RuntimeError):
    """A safe, user-readable reason why Solana produced no usable prediction."""


def _get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        response = requests.get(
            f"{API_BASE}/{path.lstrip('/')}", params=params,
            headers={"Accept": "application/json"}, timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise SolanaError("Solana 1X est injoignable pour le moment.") from exc
    if response.status_code >= 500:
        raise SolanaError("Solana 1X est momentanément indisponible.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise SolanaError("Solana 1X a renvoyé une réponse illisible.") from exc
    if not isinstance(payload, dict):
        raise SolanaError("Solana 1X a renvoyé une réponse illisible.")
    if response.status_code >= 400:
        raise SolanaError("Solana 1X a refusé la requête.")
    return payload


def predictions(status: str = "prematch", *, force: bool = False) -> dict[str, Any]:
    """Index every priced match by its match id, with a one-minute cache."""
    key = str(status or "prematch").strip().lower()
    now = time.monotonic()
    with _LOCK:
        cached = _PREDICTION_CACHE.get(key)
        if cached and not force and now - cached[0] < PREDICTION_CACHE_SECONDS:
            return cached[1]
    payload = _get("predictions", {"markets": "all", "status": key})
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise SolanaError("Solana 1X n’a pas renvoyé de liste de matchs.")
    index: dict[str, dict[str, Any]] = {}
    for match in matches:
        if not isinstance(match, dict) or match.get("match_id") in (None, ""):
            continue
        match_id = str(match.get("match_id"))
        if match_id not in index:
            index[match_id] = match
    result = {
        "index": index,
        "model": payload.get("model") if isinstance(payload.get("model"), dict) else {},
        "generated_at": payload.get("generated_at"),
    }
    with _LOCK:
        _PREDICTION_CACHE[key] = (now, result)
    return result


def _league_metrics() -> dict[str, dict[str, Any]]:
    """Measured accuracy per model id, used to label a leg honestly."""
    now = time.monotonic()
    with _LOCK:
        cached = _LEAGUE_CACHE.get("value")
        if cached is not None and now - _LEAGUE_CACHE["at"] < LEAGUE_CACHE_SECONDS:
            return cached
    metrics: dict[str, dict[str, Any]] = {}
    try:
        payload = _get("leagues")
    except SolanaError:
        payload = {}
    leagues = payload.get("leagues") if isinstance(payload, dict) else None
    for league in leagues if isinstance(leagues, list) else []:
        if not isinstance(league, dict):
            continue
        model_id = str(league.get("id") or "")
        full_time = (league.get("metrics") or {}).get("ft")
        if model_id and isinstance(full_time, dict):
            metrics[model_id] = full_time
    with _LOCK:
        _LEAGUE_CACHE["at"] = now
        _LEAGUE_CACHE["value"] = metrics
    return metrics


def _level(accuracy: float | None, baseline: float | None) -> tuple[str, float | None]:
    if accuracy is None:
        return "inconnue", None
    if baseline is not None:
        gain = accuracy - baseline
        if gain >= 0.06:
            return "bonne", round(accuracy, 4)
        if gain >= 0.02:
            return "moyenne", round(accuracy, 4)
        return "faible", round(accuracy, 4)
    return ("moyenne" if accuracy >= 0.52 else "faible"), round(accuracy, 4)


def _line_of(row: dict[str, Any], signed: bool) -> tuple[float | None, bool]:
    """Return (line, parsed) — a level handicap has no P and means 0."""
    raw = row.get("line")
    if raw is None:
        # Le handicap principal (main_line) n'a pas de P : c'est la ligne 0.
        match = re.search(r"\(\s*([+-]?\d+(?:[.,]\d+)?)\s*\)", str(row.get("label") or ""))
        if match:
            try:
                return float(match.group(1).replace(",", ".")), True
            except ValueError:
                pass
        return (0.0, True) if signed else (None, False)
    try:
        return float(raw), True
    except (TypeError, ValueError):
        return None, False


def recommendations(match_payload: dict[str, Any],
                    metrics: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Flatten Solana's market rows into the coupon's tracked-pick shape."""
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str, float | None]] = set()
    league = match_payload.get("league") or {}
    model_id = str(league.get("model_id") or "")
    full_time = (metrics or {}).get(model_id) or {}
    try:
        accuracy = float(full_time.get("acc_1x2")) if full_time.get("acc_1x2") is not None else None
        baseline = (float(full_time.get("baseline_acc_1x2"))
                    if full_time.get("baseline_acc_1x2") is not None else None)
    except (TypeError, ValueError):
        accuracy, baseline = None, None
    level, reliability = _level(accuracy, baseline)
    for row in match_payload.get("markets") or []:
        if not isinstance(row, dict):
            continue
        try:
            group = int(row.get("group", -1))
            type_id = int(row.get("type", -1))
        except (TypeError, ValueError):
            continue
        info = _MARKETS.get((group, type_id))
        if not info:
            continue
        family, selection, carries_line, signed = info
        try:
            probability = float(row.get("prob"))
            odds = float(row.get("odds"))
        except (TypeError, ValueError):
            continue
        if not 0 < probability <= 1 or odds < MIN_BOOK_ODDS:
            continue
        line: float | None = None
        if carries_line:
            line, parsed = _line_of(row, signed)
            if not parsed:
                continue
        marker = (family, selection, round(line, 2) if line is not None else None)
        # Le premier groupe rencontré gagne : G=17 avant G=18, G=8 avant G=3.
        if marker in seen:
            continue
        seen.add(marker)
        try:
            fair = float(row.get("fair_odds")) if row.get("fair_odds") is not None else None
        except (TypeError, ValueError):
            fair = None
        output.append({
            "family": family, "market": family, "selection": selection,
            "raw_selection": selection, "line": line,
            "probability": probability,
            "fair_odds": fair if fair and fair > 1 else round(1 / probability, 3),
            "book_odds": odds,
            "solana_group": group, "solana_type": type_id,
            "solana_label": str(row.get("label") or ""),
            "solana_edge": row.get("edge"), "solana_value_flag": bool(row.get("value")),
            "provider_count": 1, "provider_total": 1,
            "single_source_ok": True,
            "confidence": reliability,
            "providers": ["Solana 1X"],
            "evidence": {
                "source": "Solana 1X", "reliability": level,
                "reliability_score": reliability,
                "accuracy_1x2": accuracy, "baseline_1x2": baseline,
                "n_test": full_time.get("n_test"),
                "league_model": model_id,
            },
        })
    return output


def analysis_for(match: dict[str, Any], index: dict[str, dict[str, Any]],
                 meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the coupon analysis block for one feed fixture."""
    match_id = str(match.get("I") or "")
    payload = index.get(match_id) if isinstance(index, dict) else None
    engine = "Solana 1X" + (" " + str((meta or {}).get("version") or "")
                            if (meta or {}).get("version") else "")
    base = {
        "providers": [{"name": "Solana 1X", "ok": False}],
        "recommendations": [], "engine": engine,
        "requested_engine": "solana", "actual_engine": "solana",
        "fallback_used": False, "status": "error",
    }
    if payload is None:
        base["error"] = "Solana 1X ne suit pas ce match pour le moment."
        return base
    kind = str((payload.get("league") or {}).get("kind") or "").strip().lower()
    if kind == "penalty":
        base["error"] = ("Solana 1X ne publie aucune valeur mesurée sur les "
                         "compétitions Penalty : ce match est écarté.")
        return base
    rows = recommendations(payload, _league_metrics())
    if not rows:
        base["error"] = "Solana 1X n’a publié aucun marché jouable pour ce match."
        return base
    return {
        "providers": [{"name": "Solana 1X", "ok": True}],
        "recommendations": rows, "engine": engine,
        "requested_engine": "solana", "actual_engine": "solana",
        "fallback_used": False, "status": "success",
        "generated_at": (meta or {}).get("generated_at"),
        "data_timestamp": (meta or {}).get("model", {}).get("data_end"),
    }
