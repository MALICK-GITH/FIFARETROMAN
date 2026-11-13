"""Explicit routing and normalization for the coupon prediction engines."""

from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from pitch_oracle import tradeable_lines


class PredictionEngineError(RuntimeError):
    """Raised when the requested engine is unavailable or returns bad data."""


ENGINE_LABELS = {
    "old": "Rapide · APIs",
    "oracxpred": "ORACXPRED",
    "master": "ORACXPRED/MASTER",
    "pitch": "Pitch Oracle",
}

# Un moteur mono-source n'a pas d'accord entre fournisseurs à invoquer. Il ne
# devient admissible que lorsqu'il apporte une preuve statistique à la place :
# le service se déclare fiable sur ce marché et son backtest bat la référence
# avec une probabilité critique basse.
PITCH_MAX_P_VALUE = 0.05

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


def _number(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _pitch_market_proof(block: Any) -> Optional[Dict[str, Any]]:
    """Read the self-declared statistical proof of one Pitch Oracle market.

    Returns `None` when the market is missing, untrained, or declared unreliable.
    The service measures two different things depending on the market, and both
    are accepted here:

    * a classification market (1X2, pair / impair, score exact) publishes a
      `p_value` for the gap against the reference, which must be low;
    * the total market publishes a mean absolute error instead, where lower is
      better, and proves itself when the lower bound of its improvement interval
      stays above zero.
    """
    if not isinstance(block, dict) or not block.get("available") or not block.get("reliable"):
        return None
    backtest = block.get("backtest") if isinstance(block.get("backtest"), dict) else {}
    p_value = _number(backtest.get("p_value"))
    if p_value is not None:
        if p_value >= PITCH_MAX_P_VALUE:
            return None
        return {"source": "Pitch Oracle · backtest", "kind": "précision",
                "p_value": round(p_value, 6),
                "model_accuracy": _number(backtest.get("model_acc", backtest.get("model_top1_acc"))),
                "baseline_accuracy": _number(
                    backtest.get("baseline_acc", backtest.get("baseline_top1_acc")))}
    ci_low = _number(backtest.get("diff_ci_low"))
    if ci_low is None or ci_low <= 0:
        return None
    model_error = _number(backtest.get("model_mae"))
    baseline_error = _number(backtest.get("baseline_mae"))
    improvement = (round(baseline_error - model_error, 4)
                   if None not in (model_error, baseline_error) else None)
    return {"source": "Pitch Oracle · backtest", "kind": "erreur moyenne",
            "diff_ci_low": round(ci_low, 4), "model_error": model_error,
            "baseline_error": baseline_error, "improvement": improvement,
            "model_accuracy": None, "baseline_accuracy": None}


def _normalize_pitch_oracle(result: Dict[str, Any]) -> Dict[str, Any]:
    """Turn one Pitch Oracle answer into coupon-ready recommendations.

    The service is a single league model, so there is no inter-provider agreement
    to count. Each emitted row carries the proof that replaces it, and the caller
    decides whether that proof is enough.
    """
    blocks = result.get("markets") if isinstance(result.get("markets"), dict) else {}
    recommendations = []

    def emit(family, selection, probability, line, proof):
        if probability is None or not selection:
            return
        recommendations.append({
            "family": family, "line": line, "selection": selection,
            "probability": probability,
            "fair_odds": 1 / probability if probability else None,
            "provider_count": 1, "provider_total": 1,
            "providers": ["Pitch Oracle"],
            "confidence": proof.get("model_accuracy"),
            "single_source_ok": True,
            "evidence": dict(proof),
        })

    def best_side(probabilities, wanted, default_key=None):
        """Read one probability by key, falling back to the strongest side."""
        direct = _number_probability(_number(probabilities.get(wanted)))
        if direct is not None:
            return direct, wanted
        scored = []
        for key, selection in default_key.items():
            value = _number_probability(_number(probabilities.get(key)))
            if value is not None:
                scored.append((value, selection, key))
        if not scored:
            return None, None
        value, selection, key = max(scored, key=lambda item: item[0])
        return value, key

    winner = blocks.get("1x2")
    proof = _pitch_market_proof(winner)
    if proof:
        probabilities = winner.get("probs") if isinstance(winner.get("probs"), dict) else {}
        keys = {"1": "home", "X": "draw", "2": "away"}
        value, key = best_side(probabilities, str(winner.get("pick") or ""), keys)
        if value is not None and key:
            emit("1X2", keys[key], value, None, proof)

    total = blocks.get("total")
    proof = _pitch_market_proof(total)
    if proof:
        # Une ligne à 99 % est une déclaration, pas un marché : on ne retient que
        # celles où le modèle reste indécis, exactement celles que l'interface
        # affiche, pour que le coupon et le détail du match ne se contredisent pas.
        rows = []
        for row in tradeable_lines(total):
            over = _number_probability(row.get("over"))
            under = _number_probability(row.get("under"))
            if over is None or under is None:
                continue
            rows.append((row.get("line"), over, under))
        for line, over, under in sorted(rows, key=lambda item: abs(item[1] - 0.5), reverse=True)[:3]:
            if over >= under:
                emit("Total de buts", "over", over, line, proof)
            else:
                emit("Total de buts", "under", under, line, proof)

    parity = blocks.get("odd_even")
    proof = _pitch_market_proof(parity)
    if proof:
        probabilities = parity.get("probs") if isinstance(parity.get("probs"), dict) else {}
        keys = {"pair": "even", "impair": "odd"}
        value, key = best_side(probabilities, str(parity.get("pick") or "").strip().lower(), keys)
        if value is not None and key:
            emit("Pair / impair", keys[key], value, None, proof)

    exact = blocks.get("exact_score")
    proof = _pitch_market_proof(exact)
    if proof:
        rows = [row for row in (exact.get("top5") or []) if isinstance(row, dict)]
        if rows:
            best = max(rows, key=lambda row: _number_probability(row.get("prob")) or 0)
            value = _number_probability(best.get("prob"))
            score = str(best.get("score") or "").replace(":", "-")
            if value is not None and score:
                emit("Score exact", score, value, None, proof)
    return {
        "recommendations": recommendations,
        "providers": [{"name": "Pitch Oracle", "ok": bool(recommendations)}],
        "pitch_oracle": result.get("_detail") if isinstance(result.get("_detail"), dict) else None,
        # Quand le moteur ne propose rien, la cause réelle est dite telle quelle :
        # « pas de preuve sur cette ligue » n'est pas un problème de consensus.
        "unavailable_reason": (
            None if recommendations else
            ("Pitch Oracle n'apporte la preuve de sa fiabilité sur aucun marché de cette ligue"
             if blocks else
             "Pitch Oracle n'a fourni aucun marché pour cette rencontre")),
    }


def quorum_ok(item: Any) -> bool:
    """Accept a selection backed either by two providers or by a measured proof."""
    if not isinstance(item, dict):
        return False
    try:
        count = int(item.get("provider_count") or 0)
    except (TypeError, ValueError):
        count = 0
    if count >= 2:
        return True
    return count >= 1 and bool(item.get("single_source_ok"))


def is_redundant_total(item: Any, league_label: str, taken: Any) -> bool:
    """Tell whether a total line was already taken for the same league.

    A league model publishes one total table for every fixture of that league.
    Repeating « Plus de 13,5 » on three matches of the same championship is not
    three pieces of information, it is one statement dressed up three times, and
    a combined bet would then multiply a single risk as if it were independent.
    """
    # Les moteurs n'écrivent pas tous le libellé de la même façon : MASTER et
    # ORACXPRED renvoient « total de buts » en minuscules, le moteur Rapide
    # « Total de buts ». La déduplication doit voir les deux.
    family = " ".join(str(item.get("family") or "").replace("_", " ").lower().split()) \
        if isinstance(item, dict) else ""
    if family not in ("total de buts", "total", "total goals", "total buts",
                      "over under", "over/under", "over / under", "plus / moins"):
        return False
    key = (str(league_label or ""), item.get("line"), str(item.get("selection") or "").lower())
    return key in {(tuple(row) if isinstance(row, (list, tuple)) else row) for row in (taken or ())}


AUTO_ENGINE_LABELS = {"pitch": "Pitch Oracle", "oracxpred": "Précis", "old": "Rapide"}

# Marché Pitch Oracle capable de servir chaque filtre de coupon. Un filtre absent
# (double chance, les deux marquent, handicap, totaux par équipe) n'a pas
# d'équivalent chez le service : Auto ne l'interroge alors pas du tout. La valeur
# « * » signifie que n'importe quel marché prouvé convient.
PITCH_MARKETS_BY_FILTER = {
    "auto": "*", "automatique": "*", "automatique (meilleure valeur)": "*",
    "jouables ≥1.50": "*", "jouables >=1.50": "*",
    "1x2": "1x2", "vainqueur 1x2": "1x2",
    "over / under": "total", "total de buts": "total",
    "pair / impair": "odd_even",
    "score exact": "exact_score",
}


def _filter_key(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().replace("_", " ").split())


def pitch_market_for_filter(market: Any, auto_type: Any = None) -> Optional[str]:
    """Return the Pitch Oracle market able to serve a coupon filter.

    `None` means the service publishes nothing for that filter, so Auto must not
    spend a call on it. `"*"` means any proven market will do.
    """
    target = _filter_key(market)
    if target == "auto":
        target = _filter_key(auto_type) or "automatique"
    return PITCH_MARKETS_BY_FILTER.get(target)


def pitch_supports(market: Any, auto_type: Any, reliability: Any) -> bool:
    """Tell whether Pitch Oracle proves itself on a market this filter can use."""
    wanted = pitch_market_for_filter(market, auto_type)
    if not wanted or not isinstance(reliability, dict):
        return False
    markets = reliability.get("markets")
    if not isinstance(markets, dict):
        return False
    if wanted == "*":
        return any(_pitch_market_proof(block) is not None for block in markets.values())
    return _pitch_market_proof(markets.get(wanted)) is not None


def prefer_pitch_label(labels: Any, market: Any, reliability_for: Callable[[str], Any]) -> Optional[str]:
    """Pick the duplicate catalog label that proves the requested market.

    Le service publie parfois deux modèles pour la même compétition (« FC 26.
    Championnat d'Espagne » et « FC 26. Spain Championship »). Le second peut
    porter la preuve backtest que le premier n'a pas. Le choix se fait par
    marché : la preuve demandée d'abord, puis le nombre de marchés prouvés,
    puis la taille d'entraînement. À égalité, l'ordre du catalogue est conservé.
    """
    rows = [str(label) for label in (labels or []) if label]
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0]

    def score(label):
        reliability = reliability_for(label) or {}
        markets = reliability.get("markets") if isinstance(reliability, dict) else None
        markets = markets if isinstance(markets, dict) else {}
        proven = [name for name, block in markets.items()
                  if isinstance(block, dict) and block.get("reliable")]
        target_ok = bool(proven) if market == "*" else market in proven
        try:
            size = int(reliability.get("n_matches") or 0)
        except (TypeError, ValueError, AttributeError):
            size = 0
        return (1 if target_ok else 0, len(proven), size)

    best = rows[0]
    for label in rows[1:]:
        if score(label) > score(best):
            best = label
    return best


def auto_engine_order(market: Any, auto_type: Any, reliability: Any) -> list:
    """Engines Auto may use on one fixture, best tool first.

    Pitch Oracle leads when it publishes a proven market for the filter, then
    the multi-provider consensus (Précis), then the historical shared engine
    (Rapide). Master is never automatic: it is one fast provider, not a second
    opinion.
    """
    order = ["pitch"] if pitch_supports(market, auto_type, reliability) else []
    return order + ["oracxpred", "old"]


def auto_engine_note(order: Any, chosen: Any, market: Any = None,
                     auto_type: Any = None) -> str:
    """One short sentence explaining Auto's routing for one fixture."""
    if chosen == "pitch":
        return "Pitch Oracle retenu : preuve backtest sur ce marché"
    if chosen is None:
        return "Aucune sélection admissible sur les moteurs essayés"
    parts = []
    if "pitch" not in (order or []):
        if pitch_market_for_filter(market, auto_type) is None:
            parts.append("Pitch Oracle ne couvre pas ce marché")
        else:
            parts.append("Pitch Oracle écarté : pas de preuve sur ce marché")
    else:
        parts.append("Pitch Oracle sans sélection admissible")
    if chosen == "old" and "oracxpred" in (order or []):
        parts.append("Précis sans sélection admissible")
    parts.append(f"{AUTO_ENGINE_LABELS.get(chosen, chosen)} retenu")
    return " · ".join(parts)


def analyze_auto(
    match: Dict[str, Any], *, market: Any, auto_type: Any, reliability: Any,
    analyze: Callable[[str], Dict[str, Any]],
    is_usable: Callable[[Dict[str, Any]], bool],
) -> Dict[str, Any]:
    """Run Auto's engine order on one fixture and keep the first usable leg.

    `analyze(engine)` returns the router's stable analysis shape; `is_usable`
    decides whether that answer carries a playable leg for the coupon filter.
    The answer always records what was tried, so a refusal can be explained
    without guessing. When nothing is usable, the last analysis (Rapide, the
    broadest engine) is kept for diagnostics.
    """
    order = auto_engine_order(market, auto_type, reliability)
    attempts = []
    analysis: Dict[str, Any] = {}
    chosen = None
    for engine in order:
        analysis = analyze(engine) or {}
        usable = bool(is_usable(analysis))
        attempts.append({
            "engine": engine,
            "label": AUTO_ENGINE_LABELS.get(engine, engine),
            "status": analysis.get("status", "unavailable"),
            "usable": usable,
            "reason": analysis.get("error") or analysis.get("unavailable_reason"),
        })
        if usable:
            chosen = engine
            break
    result = dict(analysis)
    result.update({
        "auto_attempts": attempts,
        "auto_engine": chosen,
        "auto_reason": auto_engine_note(order, chosen, market, auto_type),
        "auto_order": order,
    })
    return result


def rank_for_coupon(items: Any, *, prefer_edge: bool = False,
                    score_exact_market: bool = False) -> Optional[Dict[str, Any]]:
    """Pick the most interesting admissible leg of one fixture.

    `prefer_edge` is used when the source brings its own measured proof: the leg
    is then judged on what it actually returns against the bookmaker's real
    price, because a 75 % leg priced 1.20 is worth less than a 69 % leg priced
    1.65. Without a proof, the historical ranking is kept untouched.
    """
    rows = [item for item in (items or []) if isinstance(item, dict)]
    if not rows:
        return None

    def edge_of(item):
        probability = float(item.get("probability") or 0)
        try:
            price = float(item.get("book_odds") or 0)
        except (TypeError, ValueError):
            price = 0.0
        return probability - 1 / price if price > 1 and probability > 0 else None

    def rank(item):
        probability = float(item.get("probability") or 0)
        count = int(item.get("provider_count") or 0)
        if prefer_edge:
            edge = edge_of(item)
            return (1 if edge and edge > 0 else 0, edge if edge is not None else -1.0,
                    count, probability)
        return (int(bool(score_exact_market and item.get("book_odds"))), 0.0, count,
                probability)

    return max(rows, key=rank)


def analyze_for_coupon(
    match: Dict[str, Any], engine: str, *, old_analyzer: Callable,
    oracxpred_analyzer: Callable, master_predictor: Callable,
    pitch_predictor: Optional[Callable] = None,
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
        elif requested == "master":
            raw = master_predictor(
                league=match.get("L") or match.get("LE") or "",
                home=match.get("O1"), away=match.get("O2"),
                odds_1x2=match.get("_odds_1x2") or {},
            )
            normalized = _normalize_master(raw) if isinstance(raw, dict) else None
        elif requested == "pitch":
            if pitch_predictor is None:
                raise PredictionEngineError("Le moteur Pitch Oracle n'est pas disponible")
            raw = pitch_predictor(match)
            normalized = _normalize_pitch_oracle(raw) if isinstance(raw, dict) else None
        else:
            raise PredictionEngineError("Réponse moteur invalide")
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
