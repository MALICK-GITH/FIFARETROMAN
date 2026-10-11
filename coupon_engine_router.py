"""Explicit routing and normalization for the coupon prediction engines."""

from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional


class PredictionEngineError(RuntimeError):
    """Raised when the requested engine is unavailable or returns bad data."""


ENGINE_LABELS = {
    "old": "Rapide · APIs",
    "oracxpred": "ORACXPRED",
    "master": "ORACXPRED/MASTER",
}

FAMILY_LABELS = {
    "1X2": "1X2", "ONE_X_TWO": "1X2", "DOUBLE_CHANCE": "double chance",
    "TOTAL_GOALS": "total de buts", "TOTAL": "total de buts",
    "BTTS": "les deux marquent", "EXACT_SCORE": "score exact",
    "HANDICAP": "handicap", "TEAM_TOTALS": "total individuel",
    "TEAM_TOTALS_HOME": "total équipe domicile",
    "TEAM_TOTALS_AWAY": "total équipe extérieur", "PARITY": "pair / impair",
}


def _number_probability(value: Any) -> Optional[float]:
    try:
        probability = float(value)
    except (TypeError, ValueError):
        return None
    if probability > 1 and probability <= 100:
        probability /= 100
    return probability if 0 < probability <= 1 else None


def _normalize_oracxpred(result: Dict[str, Any]) -> Dict[str, Any]:
    recommendations = []
    for consensus in result.get("consensus") or []:
        row = consensus.__dict__ if hasattr(consensus, "__dict__") else consensus
        if not isinstance(row, dict):
            continue
        status = row.get("status")
        status = getattr(status, "value", status)
        if status != "CONSENSUS_REACHED":
            continue
        probability = _number_probability(row.get("consensus_probability"))
        selection = row.get("top_selection")
        if probability is None or not selection:
            continue
        providers = row.get("contributing_providers") or []
        recommendations.append({
            "family": FAMILY_LABELS.get(row.get("family"), row.get("family") or "1X2"),
            "line": row.get("line"), "selection": selection,
            "probability": probability,
            "fair_odds": row.get("fair_odds") or 1 / probability,
            "provider_count": len(providers),
            "provider_total": max(len(providers), int(result.get("providers_with_data") or 0)),
            "confidence": None, "providers": providers,
        })
    return {"recommendations": recommendations, "providers": result.get("providers") or []}


def _normalize_master(result: Dict[str, Any]) -> Dict[str, Any]:
    recommendations = []
    for market in result.get("markets") or []:
        if not isinstance(market, dict) or market.get("status") != "CONSENSUS":
            continue
        probability = _number_probability(market.get("probability"))
        if probability is None or not market.get("pick"):
            continue
        providers = market.get("providers") or []
        correlation = result.get("correlation") or {}
        recommendations.append({
            "family": FAMILY_LABELS.get(market.get("family"), market.get("family") or "1X2"),
            "line": market.get("line"), "selection": market["pick"],
            "probability": probability,
            "fair_odds": market.get("fairOdds") or 1 / probability,
            "provider_count": len(providers),
            "provider_total": max(len(providers), int(correlation.get("activeProviders") or 0)),
            "confidence": market.get("confidence"), "providers": providers,
        })
    providers = result.get("providers") or []
    provider_summary = [
        {"name": item.get("name") or item.get("id") or "ORACXPRED/MASTER",
         "ok": item.get("status") == "ONLINE"}
        for item in providers if isinstance(item, dict)
    ]
    if not provider_summary:
        names = sorted({name for item in recommendations for name in item["providers"]})
        provider_summary = [{"name": name, "ok": True} for name in names]
    return {"recommendations": recommendations, "providers": provider_summary}


def analyze_for_coupon(
    match: Dict[str, Any], engine: str, *, old_analyzer: Callable,
    oracxpred_analyzer: Callable, master_predictor: Callable,
) -> Dict[str, Any]:
    """Call exactly the requested engine and return a stable, auditable shape.

    No fallback is attempted here. The caller can decide whether a fallback is
    allowed and must record it explicitly.
    """
    requested = str(engine or "").strip().lower()
    if requested not in ENGINE_LABELS:
        raise ValueError("Moteur de prédiction inconnu")
    generated_at = datetime.now(timezone.utc).isoformat()
    score_context = match.get("SC") if isinstance(match.get("SC"), dict) else {}
    source_time = score_context.get("U") or match.get("U")
    try:
        if requested == "old":
            raw = old_analyzer(match)
            normalized = None
            if isinstance(raw, dict):
                recommendations = []
                rows = raw.get("recommendations") or []
                if isinstance(rows, list):
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        probability = _number_probability(row.get("probability"))
                        if probability is not None and row.get("selection"):
                            recommendations.append({**row, "probability": probability})
                normalized = {"recommendations": recommendations,
                              "providers": raw.get("providers") if isinstance(raw.get("providers"), list) else []}
        elif requested == "oracxpred":
            raw = oracxpred_analyzer(
                match.get("O1"), match.get("O2"), match.get("L") or match.get("LE") or "",
                match.get("O1") or "", match.get("O2") or "", match.get("_odds_1x2") or {},
            )
            normalized = _normalize_oracxpred(raw) if isinstance(raw, dict) else None
        else:
            raw = master_predictor(
                league=match.get("L") or match.get("LE") or "",
                home=match.get("O1"), away=match.get("O2"),
                odds_1x2=match.get("_odds_1x2") or {},
            )
            normalized = _normalize_master(raw) if isinstance(raw, dict) else None
        if normalized is None:
            raise PredictionEngineError("Réponse moteur invalide")
        return {
            **normalized,
            "engine": ENGINE_LABELS[requested],
            "requested_engine": requested,
            "actual_engine": requested,
            "fallback_used": False,
            "status": "success" if normalized.get("recommendations") else "unavailable",
            "generated_at": generated_at,
            "data_timestamp": source_time,
        }
    except Exception as exc:
        if isinstance(exc, PredictionEngineError):
            raise
        raise PredictionEngineError(f"Le moteur {requested} n'a pas pu calculer cette analyse") from exc
