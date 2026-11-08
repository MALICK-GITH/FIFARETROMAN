"""Server-side aggregation for the match prediction providers."""

from concurrent.futures import ThreadPoolExecutor
import copy
import html
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv
from patterno_api import match_context as patterno_match_context, predict_match as patterno_predict
from league_model_map import league_plan
import pitch_oracle

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


SCORE_LEAGUE_URL = "https://score-league-api.lovable.app/api/public/predict"
GURU_URL = "https://ai-fifa-guru.lovable.app/api/public/predict"
PARITY_URL = "https://fifa-ai-trainer.lovable.app/api/public/predict"
FURY_X1_URL = os.getenv(
    "FURY_X1_API_URL",
    "https://fury-insight-api.lovable.app/api/public/v1/predict",
).strip()
MIN_FAIR_ODDS = 1.50
TIMEOUT_SECONDS = 12
_CACHE_TTL_SECONDS = 180
_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _post_json(url, payload, headers=None):
    response = requests.post(url, json=payload, headers=headers or {}, timeout=TIMEOUT_SECONDS)
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not response.ok:
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            error = error.get("code") or error.get("message")
        raise RuntimeError(str(error or f"HTTP {response.status_code}"))
    if not isinstance(data, dict):
        raise RuntimeError("Réponse JSON invalide")
    return data


def _get_json(url, params):
    response = requests.get(url, params=params, timeout=TIMEOUT_SECONDS)
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not response.ok or not isinstance(data, dict):
        raise RuntimeError(f"HTTP {response.status_code} · réponse JSON invalide")
    return data


def _market_key(family, line=None):
    raw = str(family or "").strip().lower()
    if raw in {"1x2", "matchwinner", "match winner", "winner"}:
        family = "1X2"
    elif "double" in raw:
        family = "Double chance"
    elif ("team total" in raw or "total home" in raw or "total away" in raw
          or "total équipe" in raw):
        family = "Total équipe domicile" if "home" in raw or "domicile" in raw else "Total équipe extérieur"
    elif "btts" in raw or "both teams" in raw:
        family = "Les deux équipes marquent"
    elif "parity" in raw or "odd" in raw or "even" in raw or "pair" in raw or "impair" in raw:
        family = "Pair / impair"
    elif "correct" in raw or "score" in raw:
        family = "Score exact"
    elif "handicap" in raw:
        family = "Handicap"
    elif "over" in raw or "under" in raw or "total" in raw or "goals" in raw:
        family = "Total de buts"
    else:
        family = str(family or "Marché")
    try:
        line_number = float(line)
        line_text = str(int(line_number)) if line_number.is_integer() else f"{line_number:g}"
    except (TypeError, ValueError):
        line_text = str(line).strip() if line not in (None, "") else ""
    return family, line_text


def _add_market(markets, provider, family, selection, probability, line=None, confidence=None):
    try:
        probability = float(probability)
    except (TypeError, ValueError):
        return
    # APIs are inconsistent: some return fractions (0.65), others percentages (65).
    # Convert percentage values before validation so they are not silently discarded.
    if 1 < probability <= 100:
        probability /= 100
    if not 0 <= probability <= 1 or not selection:
        return
    if confidence is not None:
        try:
            confidence = float(confidence)
            if 1 < confidence <= 100:
                confidence /= 100
            if not 0 <= confidence <= 1:
                confidence = None
        except (TypeError, ValueError):
            confidence = None
    normalized_family, line_text = _market_key(family, line)
    selection = str(selection).strip()
    selection_key = re.sub(r"\s+", " ", selection.lower().strip())
    if normalized_family == "1X2":
        selection = {
            "1": "home", "1x": "home", "home": "home", "home win": "home", "domicile": "home",
            "x": "draw", "n": "draw", "nul": "draw", "draw": "draw", "tie": "draw",
            "2": "away", "away": "away", "away win": "away", "extérieur": "away", "exterieur": "away",
        }.get(selection_key, selection_key)
    elif normalized_family in {"Pair / impair", "Les deux équipes marquent"}:
        selection = {
            "pair": "even", "even": "even", "impair": "odd", "odd": "odd",
            "yes": "yes", "oui": "yes", "no": "no", "non": "no",
        }.get(selection_key, selection_key)
    elif normalized_family == "Score exact":
        score_match = re.fullmatch(r"\s*(\d+)\s*[-:]\s*(\d+)\s*", selection)
        if score_match:
            selection = f"{score_match.group(1)}-{score_match.group(2)}"
    else:
        selection = selection_key
    key = (normalized_family, line_text)
    market = markets.setdefault(key, {})
    market.setdefault(str(selection), {})[provider] = {
        "probability": probability,
        "confidence": confidence,
    }


def _api_probability(value):
    """Normalize an API probability supplied as a fraction or percentage."""
    try:
        probability = float(value)
    except (TypeError, ValueError):
        return None
    if 1 < probability <= 100:
        probability /= 100
    return probability if 0 <= probability <= 1 else None


def _normalize_complete_distributions(markets):
    """Normalize complete mutually exclusive outcome sets per provider.

    Overlapping markets (for example double chance) and truncated exact-score lists
    are intentionally left untouched.
    """
    exclusive = {
        "1X2": {"home", "draw", "away"},
        "Total de buts": {"over", "under"},
        "Les deux équipes marquent": {"yes", "no"},
        "Pair / impair": {"even", "odd"},
        "Handicap": {"home", "away"},
        "Total équipe domicile": {"over", "under"},
        "Total équipe extérieur": {"over", "under"},
    }
    for (family, _line), outcomes in markets.items():
        required = exclusive.get(family)
        if not required or not required.issubset(outcomes):
            continue
        providers = set.union(*(set(outcomes[name]) for name in required))
        for provider in providers:
            if not all(provider in outcomes[name] for name in required):
                for name in required:
                    outcomes[name].pop(provider, None)
                continue
            entries = [outcomes[name][provider] for name in required]
            total = sum(entry["probability"] for entry in entries)
            if total > 0:
                for entry in entries:
                    entry["probability"] /= total


def _positive_int(value):
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def fixture_recognition(provider, data):
    """Tell whether a provider resolved the fixture it answered about.

    Every public endpoint answers even when it does not know the teams: it then
    returns a league-agnostic fallback distribution, identical from one match to
    the next. Such an answer is not a prediction about the requested match, so it
    must never take part in the coupon quorum.
    """
    data = data if isinstance(data, dict) else {}
    if provider == "Patterno":
        prediction = data.get("prediction") or {}
        if _positive_int(prediction.get("sample")) > 0:
            return True, ""
        return False, "Patterno : aucun historique pour ces équipes, prédiction générique ignorée"
    if provider == "Score League IA":
        known = data.get("knownTeams") or {}
        if known.get("home") and known.get("away"):
            return True, ""
        return False, "Score League : équipe(s) non reconnue(s), prédiction générique ignorée"
    if provider == "FIFA Guru":
        predictions = data.get("predictions")
        prediction = predictions[0] if isinstance(predictions, list) and predictions else {}
        teams = (prediction.get("teams") if isinstance(prediction, dict) else None) or data.get("teams") or {}
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        if (home.get("matched") and away.get("matched")
                and _positive_int(home.get("samples")) > 0 and _positive_int(away.get("samples")) > 0):
            return True, ""
        return False, "FIFA Guru : équipe(s) non reconnue(s), prédiction générique ignorée"
    if provider == "ParityAI":
        prediction = data.get("prediction") or {}
        matched = prediction.get("matched") or data.get("matched") or {}
        if matched.get("home") and matched.get("away") and matched.get("league"):
            return True, ""
        return False, "ParityAI : équipe(s) ou ligue non reconnue(s), prédiction générique ignorée"
    if provider == "FURY X1":
        recognition = data.get("recognition") or {}
        home = recognition.get("homeTeam") or {}
        away = recognition.get("awayTeam") or {}
        quality = data.get("dataQuality") if isinstance(data.get("dataQuality"), dict) else {}
        # `formatMatch: fallback` signifie que FURY a utilisé un modèle standard
        # à la place du modèle de la ligue : la prédiction ne décrit pas le match.
        if quality.get("formatMatch") not in (None, "exact"):
            return False, "FURY X1 : modèle de ligue indisponible, prédiction générique ignorée"
        if home.get("resolved") and away.get("resolved"):
            return True, ""
        return False, "FURY X1 : équipe(s) non reconnue(s), prédiction générique ignorée"
    if provider == "Pitch Oracle":
        if str(data.get("status") or "").strip().lower() not in {"ok", "success", "true"}:
            return False, "Pitch Oracle : le service n'a pas confirmé la prise en charge de ce match"
        history = data.get("history") if isinstance(data.get("history"), dict) else {}
        if (_positive_int(history.get("home_matches")) > 0
                and _positive_int(history.get("away_matches")) > 0):
            return True, ""
        # `history` à zéro d'un côté : le modèle répond avec une distribution
        # hors équipes, identique d'un match à l'autre.
        return False, "Pitch Oracle : aucun historique pour ces équipes, prédiction générique ignorée"
    return True, ""


def _drop_provider(markets, provider):
    """Remove every market entry contributed by a provider."""
    for key in list(markets):
        outcomes = markets[key]
        for selection in list(outcomes):
            outcomes[selection].pop(provider, None)
            if not outcomes[selection]:
                del outcomes[selection]
        if not outcomes:
            del markets[key]


def _consume_patterno(data, markets):
    prediction = data.get("prediction") or {}
    if not prediction:
        raise RuntimeError("Aucune prédiction Patterno reçue")
    confidence = _api_probability(prediction.get("confidence"))
    for key, selection in (("homeWin", "home"), ("draw", "draw"), ("awayWin", "away")):
        probability = _api_probability(prediction.get(key))
        _add_market(markets, "Patterno", "1X2", selection, probability, confidence=confidence)
    for line in (1.5, 2.5, 3.5, 4.5):
        probability = _api_probability(prediction.get(f"over{str(line).replace('.', '')}"))
        if probability is not None:
            _add_market(markets, "Patterno", "Total de buts", "over", probability, line)
            _add_market(markets, "Patterno", "Total de buts", "under", 1 - probability, line)
    btts = _api_probability(prediction.get("btts"))
    if btts is not None:
        _add_market(markets, "Patterno", "BTTS", "yes", btts)
        _add_market(markets, "Patterno", "BTTS", "no", 1 - btts)
    for item in prediction.get("scores") or []:
        if isinstance(item, dict):
            probability = _api_probability(item.get("prob"))
            _add_market(markets, "Patterno", "Score exact", item.get("score"), probability)
    return {
        "expected": {"home": prediction.get("lambdaHome"), "away": prediction.get("lambdaAway")},
        "level": "Poisson · données Patterno",
        "samples": prediction.get("sample"),
        "quality": f"Confiance {prediction.get('confidence')}%" if confidence is not None else None,
        "explanation": "",
    }


def _consume_guru(data, markets):
    predictions = data.get("predictions") or []
    if not predictions or not isinstance(predictions[0], dict):
        raise RuntimeError("Aucun match reconnu par FIFA Guru")
    prediction = predictions[0]
    model = prediction.get("model") or {}
    recommendation = prediction.get("recommendation") or {}
    confidence = recommendation.get("confidenceScore")
    markets_data = prediction.get("markets") or {}
    # Le schéma public actuel emploie `markets.1X2`; garder les anciens noms
    # pour ne pas casser une réponse provenant d'un déploiement précédent.
    winner = markets_data.get("1X2") or markets_data.get("matchWinner") or {}
    for selection in ("home", "draw", "away"):
        _add_market(markets, "FIFA Guru", "1X2", selection, winner.get(selection), confidence=confidence)
    for selection, probability in (markets_data.get("doubleChance") or {}).items():
        _add_market(markets, "FIFA Guru", "Double chance", selection, probability, confidence=confidence)
    btts = markets_data.get("bothTeamsToScore") or {}
    for selection in ("yes", "no"):
        _add_market(markets, "FIFA Guru", "BTTS", selection, btts.get(selection), confidence=confidence)
    totals = markets_data.get("overUnder") or markets_data.get("totals") or []
    if isinstance(totals, dict):
        totals = [totals]
    for item in totals:
        if isinstance(item, dict):
            for selection in ("over", "under"):
                _add_market(markets, "FIFA Guru", "Total de buts", selection,
                            item.get(selection), item.get("line"), confidence)
    parity = markets_data.get("parity") or prediction.get("parity") or {}
    for selection in ("even", "odd"):
        _add_market(markets, "FIFA Guru", "Pair / impair", selection,
                    parity.get(selection), confidence=confidence)
    for item in markets_data.get("correctScore") or []:
        if isinstance(item, dict):
            _add_market(markets, "FIFA Guru", "Score exact", item.get("score"), item.get("probability"), confidence=confidence)
    for side, values in (markets_data.get("teamTotals") or {}).items():
        for item in values or []:
            if isinstance(item, dict):
                for selection in ("over", "under"):
                    _add_market(markets, "FIFA Guru", f"Total {side}", selection,
                                item.get(selection), item.get("line"), confidence)
    for item in markets_data.get("handicaps") or []:
        if isinstance(item, dict):
            for selection in ("home", "away"):
                _add_market(markets, "FIFA Guru", "Handicap", selection,
                            item.get(selection), item.get("line"), confidence)
    expected = prediction.get("expectedGoals") or {}
    factors = (recommendation.get("confidenceFactors") or recommendation.get("factors") or {})
    team_samples = factors.get("teamSamples") or {}
    try:
        sample_count = int(team_samples.get("home", factors.get("homeSample", 0)) or 0) + int(
            team_samples.get("away", factors.get("awaySample", 0)) or 0)
    except (TypeError, ValueError):
        sample_count = 0
    head_to_head = prediction.get("headToHead")
    confidence_label = recommendation.get("confidence")
    quality_parts = []
    if confidence_label:
        quality_parts.append(f"Confiance {confidence_label}")
    if factors.get("leagueKnown") is not None:
        quality_parts.append("Ligue reconnue" if factors["leagueKnown"] else "Modèle global")
    h2h_summary = None
    if isinstance(head_to_head, dict):
        h2h_count = head_to_head.get("matches") or factors.get("h2hMatches")
        if h2h_count:
            quality_parts.append(f"{h2h_count} confrontations")
        try:
            h2h_summary = {
                "matches": int(h2h_count or 0),
                "home_wins": int(head_to_head.get("winsHome", head_to_head.get("homeWins", 0)) or 0),
                "draws": int(head_to_head.get("draws", 0) or 0),
                "away_wins": int(head_to_head.get("winsAway", head_to_head.get("awayWins", 0)) or 0),
                "avg_goals": float(head_to_head.get("avgGoals", 0) or 0),
                "recent": head_to_head.get("last") or head_to_head.get("lastMatches") or [],
            }
        except (TypeError, ValueError):
            h2h_summary = None
    value_bets = []
    value_market_labels = {
        1: "1X2 · domicile", 2: "1X2 · nul", 3: "1X2 · extérieur",
        4: "Double chance · 1X", 5: "Double chance · 12", 6: "Double chance · X2",
        7: "Handicap · domicile", 8: "Handicap · extérieur",
        9: "Total · plus", 10: "Total · moins",
        11: "Total domicile · plus", 12: "Total domicile · moins",
        13: "Total extérieur · plus", 14: "Total extérieur · moins",
    }
    for item in prediction.get("valueBets") or []:
        if not isinstance(item, dict):
            continue
        try:
            market_type = int(item.get("marketType"))
            edge = float(item.get("edge"))
            model_probability = float(item.get("modelProbability"))
            offered_odds = float(item.get("offeredOdds"))
            fair_odds = float(item.get("fairOdds"))
        except (TypeError, ValueError):
            continue
        if market_type not in value_market_labels or offered_odds <= 1 or not 0 <= model_probability <= 1:
            continue
        value_bets.append({"market": value_market_labels[market_type], "market_type": market_type,
                           "offered_odds": offered_odds, "probability": model_probability,
                           "fair_odds": fair_odds, "edge": edge, "line": item.get("line")})
    return {
        "expected": expected,
        "level": model.get("level") or prediction.get("league") or "AI FIFA Guru · modèle public",
        "samples": model.get("matches") or sample_count or (prediction.get("teams", {}).get("home", {}).get("samples")),
        "quality": " · ".join(quality_parts) or None,
        "explanation": prediction.get("explanation") or "",
        "value_bets": value_bets,
        "head_to_head": h2h_summary,
        "confidence_score": recommendation.get("confidenceScore"),
        "confidence_factors": factors,
    }


def _consume_score_league(data, markets):
    if not isinstance(data.get("winner"), dict) or not isinstance(data.get("totalGoals"), dict):
        raise RuntimeError("Réponse Score League incomplète")
    winner = data.get("winner") or {}
    for selection in ("home", "draw", "away"):
        _add_market(markets, "Score League IA", "1X2", selection, winner.get(selection))
    double_chance = data.get("doubleChance") or {}
    for selection, field in (("1X", "homeOrDraw"), ("12", "homeOrAway"), ("X2", "drawOrAway")):
        _add_market(markets, "Score League IA", "Double chance", selection, double_chance.get(field))
    for item in (data.get("totalGoals") or {}).get("overUnder") or []:
        if isinstance(item, dict):
            for selection in ("over", "under"):
                _add_market(markets, "Score League IA", "Total de buts", selection,
                            item.get(selection), item.get("line"))
    parity = data.get("parity") or {}
    for selection in ("even", "odd"):
        _add_market(markets, "Score League IA", "Pair / impair", selection, parity.get(selection))
    btts = data.get("btts") or {}
    for selection in ("yes", "no"):
        _add_market(markets, "Score League IA", "BTTS", selection, btts.get(selection))
    exact = data.get("exactScore") or {}
    scores = exact.get("top") or ([exact.get("best")] if exact.get("best") else [])
    for item in scores:
        if isinstance(item, dict):
            _add_market(markets, "Score League IA", "Score exact", item.get("score"), item.get("probability"))
    info = data.get("modelInfo") or {}
    known = data.get("knownTeams") or {}
    return {
        "expected": data.get("expectedGoals") or {},
        "level": data.get("leagueModelUsed") or "modèle global",
        "samples": info.get("leagueMatches") or info.get("trainMatches"),
        "quality": "Équipes reconnues" if known.get("home") and known.get("away") else "Équipe(s) non reconnue(s)",
        "explanation": "",
    }


def _consume_parity(data, markets):
    prediction = data.get("prediction") or {}
    result = prediction.get("result") or {}
    probabilities = result.get("probabilities") or {}
    for selection in ("home", "draw", "away"):
        _add_market(markets, "ParityAI", "1X2", selection, probabilities.get(selection))
    for selection, probability in (result.get("doubleChance") or {}).items():
        _add_market(markets, "ParityAI", "Double chance", selection, probability)
    btts = result.get("bothTeamsToScore") or {}
    for selection in ("yes", "no"):
        _add_market(markets, "ParityAI", "BTTS", selection, btts.get(selection))
    totals = prediction.get("totalGoals") or {}
    for item in totals.get("lines") or []:
        if isinstance(item, dict):
            for selection in ("over", "under"):
                _add_market(markets, "ParityAI", "Total", selection, item.get(selection), item.get("line"))
    parity = prediction.get("parity") or {}
    for selection, probability in (parity.get("probabilities") or {}).items():
        _add_market(markets, "ParityAI", "Pair / impair", selection, probability)
    for item in prediction.get("correctScore") or []:
        if isinstance(item, dict):
            _add_market(markets, "ParityAI", "Score exact", item.get("score"), item.get("probability"))
    expected = prediction.get("expectedGoals") or {}
    model = prediction.get("model") or {}
    return {
        "expected": expected,
        "level": model.get("version"),
        "samples": model.get("matches"),
        "quality": None,
        "explanation": "",
    }


def _fury_probability(value):
    """Convert probabilities expressed as fractions, percentages, or percent strings."""
    if isinstance(value, str):
        value = value.strip().replace("%", "")
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if 1 < value <= 100:
        value /= 100
    return value if 0 <= value <= 1 else None


def _consume_fury_x1(data, markets):
    """Normalize the Fury X1 API Lab response into the shared market model."""
    prediction = data.get("prediction") if isinstance(data.get("prediction"), dict) else {}
    model = data.get("model") if isinstance(data.get("model"), dict) else {}
    ensemble = data.get("ensemble") if isinstance(data.get("ensemble"), dict) else {}
    expected = (prediction.get("expectedGoals") or data.get("expectedGoals") or
                ensemble.get("blendedExpectedGoals") or {})
    confidence = _fury_probability(prediction.get("confidence", data.get("confidence")))

    metrics = prediction.get("marketMetrics") or data.get("marketMetrics") or []
    if isinstance(metrics, dict):
        metrics = [dict(value, market=key) if isinstance(value, dict) else
                   {"market": key, "probability": value} for key, value in metrics.items()]
    for item in metrics:
        if not isinstance(item, dict):
            continue
        label = str(item.get("family") or item.get("market") or item.get("label") or item.get("name") or "").strip()
        probability = _fury_probability(item.get("probability", item.get("prob")))
        item_confidence = _fury_probability(item.get("confidence"))
        line = item.get("line")
        selection = str(item.get("selection") or item.get("pick") or "").strip().lower()
        normalized = f"{label} {selection}".lower().replace("· hors seuil 1.80", "").strip()
        if line is None:
            match_line = re.search(
                r"(?:over/under\s+(?:over|under)|over|under|total(?: de buts)?|team total\s+(?:home|away)\s+(?:over|under)|handicap)\s+(-?\d+(?:\.\d+)?)",
                normalized,
            )
            if match_line:
                line = match_line.group(1)
        if normalized.startswith("1x2"):
            selection = next((side for side in ("home", "draw", "away") if side in normalized), selection)
            family = "1X2"
        elif normalized.startswith("double chance"):
            selection = next((pick for pick in ("1x", "12", "x2") if pick in normalized), selection)
            family = "Double chance"
        elif normalized.startswith("draw no bet"):
            selection = next((side for side in ("home", "away") if side in normalized), selection)
            family = "Draw no bet"
        elif normalized.startswith("team total"):
            side = "home" if "home" in normalized else "away" if "away" in normalized else ""
            selection = next((side_pick for side_pick in ("over", "under") if side_pick in normalized), selection)
            family = f"Total équipe {side}" if side else "Total équipe"
        elif normalized.startswith("over/under") or normalized.startswith("total"):
            selection = next((side for side in ("over", "under") if side in normalized), selection)
            family = "Total de buts"
        elif normalized.startswith("btts") or normalized.startswith("both teams"):
            selection = "yes" if "yes" in normalized else "no" if "no" in normalized else selection
            family = "BTTS"
        elif normalized.startswith("odd/even") or normalized.startswith("pair / impair"):
            if selection in ("even", "pair"):
                selection = "even"
            elif selection in ("odd", "impair"):
                selection = "odd"
            else:
                selection = "even" if "even" in normalized or "pair" in normalized else "odd" if "odd" in normalized or "impair" in normalized else selection
            family = "Pair / impair"
        elif normalized.startswith("handicap"):
            selection = next((side for side in ("home", "away") if side in normalized), selection)
            family = "Handicap"
        elif normalized.startswith("correct score") or normalized.startswith("score exact"):
            score = re.search(r"(\d+)\s*[:\-]\s*(\d+)", normalized)
            selection = f"{score.group(1)}-{score.group(2)}" if score else selection
            family = "Score exact"
        else:
            continue
        _add_market(markets, "FURY X1", family, selection, probability, line,
                    confidence=item_confidence if item_confidence is not None else confidence)

    # Also accept the compact market objects used by earlier API deployments.
    winner = prediction.get("1x2") or prediction.get("matchWinner") or {}
    for selection in ("home", "draw", "away"):
        _add_market(markets, "FURY X1", "1X2", selection,
                    _fury_probability(winner.get(selection)), confidence=confidence)
    totals = prediction.get("overUnder") or prediction.get("totals") or []
    if isinstance(totals, dict):
        totals = [{"line": line, **values} for line, values in totals.items() if isinstance(values, dict)]
    for item in totals:
        if isinstance(item, dict):
            for selection in ("over", "under"):
                _add_market(markets, "FURY X1", "Total de buts", selection,
                            _fury_probability(item.get(selection)), item.get("line"), confidence)
    btts = prediction.get("btts") or prediction.get("bothTeamsToScore") or {}
    for selection in ("yes", "no"):
        _add_market(markets, "FURY X1", "BTTS", selection,
                    _fury_probability(btts.get(selection)), confidence=confidence)
    parity = prediction.get("parity") or prediction.get("oddEven") or {}
    for selection in ("even", "odd"):
        _add_market(markets, "FURY X1", "Pair / impair", selection,
                    _fury_probability(parity.get(selection)), confidence=confidence)
    exact = prediction.get("exactScore") or prediction.get("correctScore") or {}
    scores = exact if isinstance(exact, list) else (exact.get("top") or exact.get("scores") or [])
    if isinstance(exact, dict) and (exact.get("mostLikely") or exact.get("best")):
        most_likely = exact.get("mostLikely") or exact.get("best")
        if isinstance(most_likely, dict):
            scores = list(scores) + [most_likely]
        else:
            scores = list(scores) + [{
                "score": most_likely,
                "probability": exact.get("probability", exact.get("confidence")),
            }]
    for item in scores:
        if isinstance(item, dict):
            _add_market(markets, "FURY X1", "Score exact", item.get("score"),
                        _fury_probability(item.get("probability", item.get("prob"))), confidence=confidence)

    return {
        "expected": {"home": expected.get("home", expected.get("homeGoals")),
                     "away": expected.get("away", expected.get("awayGoals"))},
        "level": model.get("profile") or model.get("level") or "FURY X1",
        "samples": model.get("trainingSamples") or model.get("matches"),
        "quality": (data.get("dataQuality") or {}).get("level") if isinstance(data.get("dataQuality"), dict) else None,
        "explanation": "",
    }

def _consume_pitch_oracle(data, markets):
    """Fold the Pitch Oracle distributions into the shared market accumulator."""
    blocks = data.get("markets") if isinstance(data.get("markets"), dict) else {}
    winner = blocks.get("1x2") if isinstance(blocks.get("1x2"), dict) else {}
    probabilities = winner.get("probs") if isinstance(winner.get("probs"), dict) else {}
    for key, selection in (("1", "home"), ("X", "draw"), ("2", "away")):
        _add_market(markets, "Pitch Oracle", "1X2", selection, probabilities.get(key))
    parity = blocks.get("odd_even") if isinstance(blocks.get("odd_even"), dict) else {}
    parity_probs = parity.get("probs") if isinstance(parity.get("probs"), dict) else {}
    for key, value in parity_probs.items():
        selection = {"pair": "even", "even": "even", "impair": "odd", "odd": "odd"}.get(str(key).strip().lower())
        if selection:
            _add_market(markets, "Pitch Oracle", "Pair / impair", selection, value)
    exact = blocks.get("exact_score") if isinstance(blocks.get("exact_score"), dict) else {}
    for row in (exact.get("top5") or []):
        if isinstance(row, dict):
            _add_market(markets, "Pitch Oracle", "Score exact", row.get("score"), row.get("prob"))
    total = blocks.get("total") if isinstance(blocks.get("total"), dict) else {}
    for row in pitch_oracle.tradeable_lines(total):
        _add_market(markets, "Pitch Oracle", "Total de buts", "over", row.get("over"), row.get("line"))
        _add_market(markets, "Pitch Oracle", "Total de buts", "under", row.get("under"), row.get("line"))

    reliability = pitch_oracle.reliability(data.get("league"))
    declared = (reliability.get("markets") or {})
    notes = []
    for market, label in (("1x2", "1X2"), ("total", "total"),
                          ("odd_even", "pair/impair"), ("exact_score", "score exact")):
        state = declared.get(market) or {}
        if not state.get("available"):
            continue
        notes.append(f"{label} {'fiable' if state.get('reliable') else 'non garanti'}")

    # Le service renvoie, pour chaque cote qu'il a reçue, l'écart et la valeur
    # correspondants. Rien n'est donc inventé : une issue sans prix fourni
    # n'apparaît pas dans la liste.
    value_bets = []
    picks = winner.get("picks") if isinstance(winner.get("picks"), dict) else {}
    for key, label in (("1", "1X2 · domicile"), ("X", "1X2 · nul"), ("2", "1X2 · extérieur")):
        priced = picks.get(key)
        if not isinstance(priced, dict) or priced.get("edge") is None or not priced.get("odd"):
            continue
        probability = probabilities.get(key)
        value_bets.append({"market": label, "offered_odds": priced.get("odd"),
                           "probability": probability,
                           "fair_odds": 1 / float(probability) if probability else None,
                           "edge": priced.get("edge"), "line": None})
    for row in (exact.get("picks") or []):
        if not isinstance(row, dict) or row.get("edge") is None or not row.get("odd"):
            continue
        score = str(row.get("score") or "").replace(":", "-")
        probability = next((item.get("prob") for item in (exact.get("top5") or [])
                            if isinstance(item, dict)
                            and str(item.get("score") or "").replace(":", "-") == score), None)
        value_bets.append({"market": f"Score exact · {score}", "offered_odds": row.get("odd"),
                           "probability": probability,
                           "fair_odds": 1 / float(probability) if probability else None,
                           "edge": row.get("edge"), "line": None})
    value_bets = [item for item in value_bets
                  if item.get("edge") is not None and item.get("offered_odds")]
    value_bets.sort(key=lambda item: float(item["edge"]), reverse=True)

    total_samples = reliability.get("n_matches")
    return {
        "expected": {},
        "level": f"Pitch Oracle · {data.get('family') or reliability.get('family') or 'modèle ligue'}",
        "samples": total_samples,
        "quality": " · ".join(notes) or None,
        "explanation": "",
        "value_bets": value_bets,
        "reliable_markets": {market: bool((state or {}).get("reliable"))
                             for market, state in declared.items()},
    }


def analyze_match(match, include_patterno_context=False):
    """Query providers and return validated individual estimates plus quorum consensus."""
    cache_key = (str(match.get("I", "")), str(match.get("O1", "")), str(match.get("O2", "")),
                 str(match.get("L") or match.get("LE") or ""), json.dumps(
                     {key: match.get(key) for key in ("E", "AE")}, sort_keys=True, default=str))
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            result = copy.deepcopy(cached[1])
        else:
            cached = None
    if cached:
        if include_patterno_context:
            context_jobs = {}
            if not result.get("patterno_context"):
                context_jobs["patterno_context"] = lambda: patterno_match_context(
                    match.get("O1", ""), match.get("O2", ""),
                    match.get("L") or match.get("LE") or "")
            if not result.get("historical_context"):
                from historical_match_api import match_history_context
                context_jobs["historical_context"] = lambda: match_history_context(
                    match.get("O1", ""), match.get("O2", ""),
                    match.get("L") or match.get("LE") or "")
            with ThreadPoolExecutor(max_workers=2) as executor:
                context_futures = {name: executor.submit(call) for name, call in context_jobs.items()}
                for name, future in context_futures.items():
                    try:
                        result[name] = future.result()
                    except Exception:
                        result[name] = None
            with _CACHE_LOCK:
                _CACHE[cache_key] = (cached[0], copy.deepcopy(result))
        result["cache_hit"] = True
        return result
    teams = {"home": match.get("O1", ""), "away": match.get("O2", ""),
             "league": match.get("L") or match.get("LE") or ""}
    # Chaque modèle publie ses ligues sous son propre libellé : sans le mapping,
    # une ligue FC 26 nommée en français tombe sur son modèle global.
    plan = league_plan(teams["league"])
    labels = plan["providers"]
    provider_results = {}
    jobs = {}
    pitch_odds = {}

    if labels.get("Patterno"):
        jobs["Patterno"] = lambda: patterno_predict(teams["home"], teams["away"])
    if labels.get("Score League IA"):
        jobs["Score League IA"] = lambda: _post_json(
            SCORE_LEAGUE_URL,
            {"league": labels["Score League IA"], "home": teams["home"], "away": teams["away"],
             "lines": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5]},
        )
    if labels.get("FIFA Guru"):
        guru_event = {key: match[key] for key in ("I", "S", "O1", "O2", "L", "E", "AE")
                      if key in match}
        guru_event["L"] = labels["FIFA Guru"]
        jobs["FIFA Guru"] = lambda: _post_json(
            GURU_URL, {"Id": 0, "Success": True, "Value": [guru_event], "explain": False},
        )
    if labels.get("ParityAI"):
        jobs["ParityAI"] = lambda: _post_json(
            PARITY_URL,
            {"league": labels["ParityAI"], "home": teams["home"], "away": teams["away"]},
        )
    if labels.get("FURY X1"):
        fury_event = {key: match[key] for key in
                      ("I", "S", "O1", "O2", "O1I", "O2I", "O1IMG", "O2IMG", "SI", "L", "LI", "CN", "CE", "E", "AE")
                      if key in match}
        fury_event["L"] = labels["FURY X1"]
        if not isinstance(fury_event.get("E"), list) or not fury_event["E"]:
            fury_event["E"] = [
                {**odd, "G": odd.get("G", group.get("G"))}
                for group in (fury_event.get("AE") or []) if isinstance(group, dict)
                for odd in (group.get("ME") or []) if isinstance(odd, dict)
            ]
        fury_headers = {"Content-Type": "application/json", "Accept": "application/json"}
        jobs["FURY X1"] = lambda: _post_json(
            FURY_X1_URL,
            {"source": "external_platform", "match": fury_event},
            fury_headers,
        )
    if labels.get("Pitch Oracle"):
        # Les cotes sont celles du flux, jamais une supposition : sans prix
        # réel, le service ne renvoie ni edge ni value et la demande reste
        # une simple distribution.
        pitch_label = labels["Pitch Oracle"]
        pitch_odds = pitch_oracle.odds_payload(match)

        def pitch_call():
            return pitch_oracle.predict_or_raise(
                pitch_label, teams["home"], teams["away"], pitch_odds)

        jobs["Pitch Oracle"] = pitch_call

    historical_context = None
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(call): name for name, call in jobs.items()}
        context_future = (executor.submit(patterno_match_context, teams["home"], teams["away"], teams["league"])
                          if include_patterno_context else None)
        history_future = None
        if include_patterno_context:
            from historical_match_api import match_history_context
            history_future = executor.submit(
                match_history_context, teams["home"], teams["away"], teams["league"])
        for future, name in ((future, name) for future, name in futures.items()):
            try:
                provider_results[name] = {"ok": True, "data": future.result()}
            except Exception as exc:
                provider_results[name] = {"ok": False, "reason": str(exc)[:180]}
        patterno_context = None
        if context_future:
            try:
                patterno_context = context_future.result()
            except Exception:
                patterno_context = None
        historical_context = None
        if history_future:
            try:
                historical_context = history_future.result()
            except Exception:
                historical_context = None
    markets = {}
    consumers = {"Patterno": _consume_patterno, "Score League IA": _consume_score_league,
                 "FIFA Guru": _consume_guru, "ParityAI": _consume_parity,
                 "FURY X1": _consume_fury_x1, "Pitch Oracle": _consume_pitch_oracle}
    provider_views = []
    expected_goals = []
    for name in ("Patterno", "Score League IA", "FIFA Guru", "ParityAI", "FURY X1", "Pitch Oracle"):
        item = provider_results.get(name) or {
            "ok": False, "reason": plan["skipped"].get(name, "Fournisseur indisponible")}
        view = {"name": name, "ok": item["ok"], "reason": item.get("reason", "")}
        if item["ok"]:
            data = item["data"]
            if data.get("success") is False or data.get("Success") is False or data.get("ok") is False:
                error = data.get("error") or data.get("message") or "Prédiction indisponible"
                view.update(ok=False, reason=str(error)[:180])
            else:
                try:
                    details = consumers[name](data, markets)
                    recognized, reason = fixture_recognition(name, data)
                    if not recognized:
                        _drop_provider(markets, name)
                        view.update(ok=False, recognized=False, reason=reason)
                    else:
                        view.update(details, recognized=True)
                        expected = details.get("expected") or {}
                        if expected.get("home") is not None and expected.get("away") is not None:
                            expected_goals.append((float(expected["home"]), float(expected["away"])))
                except Exception as exc:
                    view.update(ok=False, reason=str(exc)[:180])
        provider_views.append(view)

    # Bloc détaillé de Pitch Oracle : table complète des lignes de total, cinq
    # scores les plus probables, écarts sur cotes réelles et fiabilité déclarée
    # par le service lui-même. Il nourrit l'interface sans entrer dans le quorum.
    pitch_block = None
    pitch_view = next((view for view in provider_views
                       if view.get("name") == "Pitch Oracle" and view.get("ok")), None)
    pitch_data = (provider_results.get("Pitch Oracle") or {}).get("data")
    if pitch_view and isinstance(pitch_data, dict):
        try:
            pitch_block = pitch_oracle.describe(pitch_data, match)
            pitch_block["reliability"] = pitch_oracle.reliability(pitch_data.get("league"))
            pitch_block["odds_used"] = pitch_odds
            total = (pitch_block.get("markets") or {}).get("total") or {}
            for row in (total.get("edges") or []):
                pitch_view.setdefault("value_bets", []).append({
                    "market": f"Total · {'plus' if row.get('side') == 'over' else 'moins'}",
                    "offered_odds": row.get("book_odds"), "probability": row.get("probability"),
                    "fair_odds": row.get("fair_odds"), "edge": row.get("edge"),
                    "line": row.get("line"),
                })
            pitch_view["value_bets"] = sorted(
                pitch_view.get("value_bets") or [],
                key=lambda item: float(item.get("edge") or 0), reverse=True)[:8]
        except Exception as exc:
            pitch_block = None
            pitch_view.update(ok=False, reason=str(exc)[:180])

    _normalize_complete_distributions(markets)
    recommendations = []
    market_probabilities = []
    provider_picks = {provider["name"]: [] for provider in provider_views}
    for (family, line), outcomes in markets.items():
        averaged = []
        provider_votes = {}
        for selection, by_provider in outcomes.items():
            values = [entry["probability"] for entry in by_provider.values()]
            if values:
                averaged.append((sum(values) / len(values), selection, by_provider))
                for provider, entry in by_provider.items():
                    prior = provider_votes.get(provider)
                    if prior is None or entry["probability"] > prior[1]:
                        provider_votes[provider] = (selection, entry["probability"])
        if not averaged:
            continue
        probability, selection, votes = max(averaged, key=lambda value: value[0])
        for outcome_probability, outcome_selection, outcome_votes in averaged:
            fair_odds = 1 / outcome_probability if outcome_probability > 0 else None
            agreement = sum(1 for vote, _ in provider_votes.values() if vote == outcome_selection)
            confidences = [entry["confidence"] for entry in outcome_votes.values()
                           if entry.get("confidence") is not None]
            pick = {
                "family": family,
                "line": line,
                "selection": outcome_selection,
                "probability": outcome_probability,
                "fair_odds": fair_odds,
                "provider_count": agreement,
                "provider_total": len(provider_votes),
                "providers": sorted(outcome_votes.keys()),
                "confidence": sum(confidences) / len(confidences) if confidences else None,
            }
            market_probabilities.append(pick)
            for provider_name, entry in outcome_votes.items():
                provider_picks.setdefault(provider_name, []).append({
                    "family": family, "line": line, "selection": outcome_selection,
                    "probability": entry["probability"],
                })
            if outcome_selection == selection:
                recommendations.append(pick)
    recommendations.sort(key=lambda item: (item["provider_count"], item["probability"]), reverse=True)
    recommendations = [item for item in recommendations
                        if item["provider_count"] >= 2
                        and item["fair_odds"] is not None
                        and item["fair_odds"] >= MIN_FAIR_ODDS]
    for provider in provider_views:
        provider["picks"] = sorted(
            provider_picks.get(provider["name"], []),
            key=lambda item: item["probability"], reverse=True,
        )[:4]
    kickoff = match.get("S")
    match_context = {
        "match_id": str(match.get("I", "")),
        "home": str(match.get("O1") or ""),
        "away": str(match.get("O2") or ""),
        "league": str(match.get("L") or match.get("LE") or ""),
        "kickoff_timestamp": kickoff,
        "score": None,
        "odds_1x2": {"home_1": None, "draw_N": None, "away_2": None},
    }


    score_data = match.get("SC") if isinstance(match.get("SC"), dict) else {}
    full_score = score_data.get("FS") if isinstance(score_data.get("FS"), dict) else {}
    if full_score:
        match_context["score"] = {
            "home": full_score.get("S1", full_score.get("1")),
            "away": full_score.get("S2", full_score.get("2")),
        }
    odds_items = []
    for odd in match.get("E") or []:
        if isinstance(odd, dict) and odd.get("G") == 1:
            odds_items.append(odd)
    if not odds_items:
        for group in match.get("AE") or []:
            if isinstance(group, dict) and group.get("G") == 1:
                odds_items.extend(item for item in (group.get("ME") or []) if isinstance(item, dict))
    for odd in odds_items:
        key = {1: "home_1", 2: "draw_N", 3: "away_2"}.get(odd.get("T"))
        if key and odd.get("C") is not None:
            match_context["odds_1x2"][key] = odd.get("C")
    result = {"providers": provider_views, "recommendations": recommendations,
              "market_probabilities": market_probabilities,
              "expected_goals": expected_goals, "providers_ok": sum(p["ok"] for p in provider_views),
              "providers_recognized": sum(1 for p in provider_views if p.get("recognized")),
              "league_models": plan,
              "providers_total": len(provider_views), "minimum_odds": MIN_FAIR_ODDS,
              "has_consensus": any(item["provider_count"] >= 2 for item in recommendations),
              "patterno_context": patterno_context if include_patterno_context else None,
              "historical_context": historical_context,
              "pitch_oracle": pitch_block,
              "cache_hit": False,
              "provenance": {"calculated_at": datetime.now(timezone.utc).isoformat(),
                             "source": "888Starz", "input": match_context}}
    with _CACHE_LOCK:
        _CACHE[cache_key] = (now, result)
        for key, value in list(_CACHE.items()):
            if now - value[0] >= _CACHE_TTL_SECONDS:
                _CACHE.pop(key, None)
    return result


from prediction_layout import render_match_section
