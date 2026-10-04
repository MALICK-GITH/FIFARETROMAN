"""Server-side aggregation for the match prediction providers."""

from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
import re
import threading
import time
import unicodedata

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


PATTERNO_URL = "https://pattern-match-finder.lovable.app/api/public/v1/predict"
SCORE_LEAGUE_URL = "https://score-league-api.lovable.app/api/public/predict"
GURU_URL = "https://ai-fifa-guru.lovable.app/api/public/predict"
PARITY_URL = "https://fifa-ai-trainer.lovable.app/api/public/predict"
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


def _team_slug(team):
    normalized = unicodedata.normalize("NFKD", str(team or ""))
    ascii_name = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def _market_key(family, line=None):
    raw = str(family or "").strip().lower()
    if raw in {"1x2", "matchwinner", "match winner", "winner"}:
        family = "1X2"
    elif "double" in raw:
        family = "Double chance"
    elif "team total" in raw or "total home" in raw or "total away" in raw:
        family = "Total équipe domicile" if "home" in raw else "Total équipe extérieur"
    elif "over" in raw or "under" in raw or "total" in raw or "goals" in raw:
        family = "Total de buts"
    elif "btts" in raw or "both teams" in raw:
        family = "Les deux équipes marquent"
    elif "parity" in raw or "odd" in raw or "even" in raw or "pair" in raw or "impair" in raw:
        family = "Pair / impair"
    elif "correct" in raw or "score" in raw:
        family = "Score exact"
    elif "handicap" in raw:
        family = "Handicap"
    elif "team total" in raw:
        family = "Total équipe"
    else:
        family = str(family or "Marché")
    line_text = str(line).strip() if line not in (None, "") else ""
    return family, line_text


def _add_market(markets, provider, family, selection, probability, line=None, confidence=None):
    try:
        probability = float(probability)
    except (TypeError, ValueError):
        return
    if not 0 <= probability <= 1 or not selection:
        return
    normalized_family, line_text = _market_key(family, line)
    selection = str(selection).strip()
    if normalized_family == "Pair / impair":
        selection = {"pair": "even", "even": "even", "impair": "odd", "odd": "odd"}.get(
            selection.lower(), selection.lower())
    elif normalized_family == "Score exact":
        score_match = re.fullmatch(r"\s*(\d+)\s*[-:]\s*(\d+)\s*", selection)
        if score_match:
            selection = f"{score_match.group(1)}-{score_match.group(2)}"
    key = (normalized_family, line_text)
    market = markets.setdefault(key, {})
    market.setdefault(str(selection), {})[provider] = {
        "probability": probability,
        "confidence": confidence,
    }


def _consume_patterno(data, markets):
    prediction = data.get("prediction") or {}
    if not prediction:
        raise RuntimeError("Aucune prédiction Patterno reçue")
    confidence = prediction.get("confidence")
    confidence = float(confidence) / 100 if confidence is not None else None
    for key, selection in (("homeWin", "home"), ("draw", "draw"), ("awayWin", "away")):
        probability = prediction.get(key)
        if probability is not None:
            probability = float(probability) / 100
        _add_market(markets, "Patterno", "1X2", selection, probability, confidence=confidence)
    for line in (1.5, 2.5, 3.5, 4.5):
        probability = prediction.get(f"over{str(line).replace('.', '')}")
        if probability is not None:
            probability = float(probability) / 100
            _add_market(markets, "Patterno", "Total de buts", "over", probability, line)
            _add_market(markets, "Patterno", "Total de buts", "under", 1 - probability, line)
    btts = prediction.get("btts")
    if btts is not None:
        btts = float(btts) / 100
        _add_market(markets, "Patterno", "BTTS", "yes", btts)
        _add_market(markets, "Patterno", "BTTS", "no", 1 - btts)
    for item in prediction.get("scores") or []:
        if isinstance(item, dict):
            probability = item.get("prob")
            if probability is not None:
                probability = float(probability) / 100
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
    winner = markets_data.get("matchWinner") or {}
    for selection in ("home", "draw", "away"):
        _add_market(markets, "FIFA Guru", "1X2", selection, winner.get(selection), confidence=confidence)
    for selection, probability in (markets_data.get("doubleChance") or {}).items():
        _add_market(markets, "FIFA Guru", "Double chance", selection, probability, confidence=confidence)
    btts = markets_data.get("bothTeamsToScore") or {}
    for selection in ("yes", "no"):
        _add_market(markets, "FIFA Guru", "BTTS", selection, btts.get(selection), confidence=confidence)
    for group in ("totals",):
        for item in markets_data.get(group) or []:
            if isinstance(item, dict):
                for selection in ("over", "under"):
                    _add_market(markets, "FIFA Guru", group, selection, item.get(selection), item.get("line"), confidence)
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
    return {
        "expected": expected,
        "level": model.get("level") or prediction.get("league"),
        "samples": model.get("matches") or (prediction.get("teams", {}).get("home", {}).get("samples")),
        "quality": recommendation.get("confidence"),
        "explanation": prediction.get("explanation") or "",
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


def analyze_match(match):
    """Query every provider, then return a provider-weighted-by-consensus view model."""
    cache_key = (str(match.get("I", "")), str(match.get("O1", "")), str(match.get("O2", "")),
                 str(match.get("L") or match.get("LE") or ""), json.dumps(
                     {key: match.get(key) for key in ("E", "AE")}, sort_keys=True, default=str))
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1]
    teams = {"home": match.get("O1", ""), "away": match.get("O2", ""),
             "league": match.get("L") or match.get("LE") or ""}
    provider_results = {}
    jobs = {}

    jobs["Patterno"] = lambda: _get_json(
        PATTERNO_URL,
        {"home": _team_slug(teams["home"]), "away": _team_slug(teams["away"])},
    )
    jobs["Score League IA"] = lambda: _post_json(
        SCORE_LEAGUE_URL,
        {"league": teams["league"], "home": teams["home"], "away": teams["away"],
         "lines": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5]},
    )
    jobs["FIFA Guru"] = lambda: _post_json(
        GURU_URL,
        {"league": teams["league"], "home": teams["home"], "away": teams["away"]},
    )
    jobs["ParityAI"] = lambda: _post_json(
        PARITY_URL,
        {"league": teams["league"], "home": teams["home"], "away": teams["away"]},
    )

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(call): name for name, call in jobs.items()}
        for future, name in ((future, name) for future, name in futures.items()):
            try:
                provider_results[name] = {"ok": True, "data": future.result()}
            except Exception as exc:
                provider_results[name] = {"ok": False, "reason": str(exc)[:180]}

    markets = {}
    consumers = {"Patterno": _consume_patterno, "Score League IA": _consume_score_league,
                 "FIFA Guru": _consume_guru, "ParityAI": _consume_parity}
    provider_views = []
    expected_goals = []
    for name in ("Patterno", "Score League IA", "FIFA Guru", "ParityAI"):
        item = provider_results.get(name, {"ok": False, "reason": "Fournisseur indisponible"})
        view = {"name": name, "ok": item["ok"], "reason": item.get("reason", "")}
        if item["ok"]:
            data = item["data"]
            if data.get("success") is False or data.get("ok") is False:
                error = data.get("error") or data.get("message") or "Prédiction indisponible"
                view.update(ok=False, reason=str(error)[:180])
            else:
                try:
                    details = consumers[name](data, markets)
                    view.update(details)
                    expected = details.get("expected") or {}
                    if expected.get("home") is not None and expected.get("away") is not None:
                        expected_goals.append((float(expected["home"]), float(expected["away"])))
                except Exception as exc:
                    view.update(ok=False, reason=str(exc)[:180])
        provider_views.append(view)

    recommendations = []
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
        fair_odds = 1 / probability if probability > 0 else None
        agreement = sum(1 for vote, _ in provider_votes.values() if vote == selection)
        confidences = [entry["confidence"] for entry in votes.values()
                       if entry.get("confidence") is not None]
        recommendations.append({
            "family": family,
            "line": line,
            "selection": selection,
            "probability": probability,
            "fair_odds": fair_odds,
            "provider_count": agreement,
            "provider_total": len(provider_votes),
            "confidence": sum(confidences) / len(confidences) if confidences else None,
        })
    recommendations.sort(key=lambda item: (item["provider_count"], item["probability"]), reverse=True)
    recommendations = [item for item in recommendations if item["fair_odds"] >= MIN_FAIR_ODDS]
    result = {"providers": provider_views, "recommendations": recommendations,
              "expected_goals": expected_goals, "providers_ok": sum(p["ok"] for p in provider_views),
              "providers_total": len(provider_views), "minimum_odds": MIN_FAIR_ODDS,
              "has_consensus": any(item["provider_count"] >= 2 for item in recommendations)}
    with _CACHE_LOCK:
        _CACHE[cache_key] = (now, result)
        for key, value in list(_CACHE.items()):
            if now - value[0] >= _CACHE_TTL_SECONDS:
                _CACHE.pop(key, None)
    return result


def render_match_section(analysis, home, away):
    """Render the integrated multi-provider panel with escaped external content."""
    safe = html.escape
    def selection_label(selection):
        key = str(selection).strip().lower()
        aliases = {"home": home, "1": home, "away": away, "2": away,
                   "draw": "Match nul", "x": "Match nul", "even": "Pair",
                   "odd": "Impair", "yes": "Oui", "no": "Non"}
        return aliases.get(key, str(selection))

    recommendations = analysis.get("recommendations") or []
    top_pick = recommendations[0] if recommendations else None
    if top_pick and top_pick.get("provider_count", 0) >= 2:
        market_name = top_pick["family"] + (f" · {top_pick['line']}" if top_pick.get("line") else "")
        fair_odds = f"{top_pick['fair_odds']:.2f}" if top_pick.get("fair_odds") is not None else "—"
        confidence = f"{top_pick['confidence'] * 100:.0f}%" if top_pick.get("confidence") else "—"
        agreement = f"{top_pick['provider_count']}/{top_pick['provider_total']} moteurs d’accord"
        consensus_html = (
            "<div class='mp-verdict'><div><div class='mp-verdict-label'>PARI RETENU PAR LE CONSENSUS</div>"
            f"<div class='mp-verdict-market'>{safe(market_name)}</div>"
            f"<div class='mp-verdict-main'>{safe(selection_label(top_pick['selection']))}</div>"
            f"<div class='mp-verdict-meta'>{safe(agreement)} · Confiance {confidence}</div></div>"
            f"<div class='mp-verdict-odds'><small>PROBABILITÉ</small><b>{top_pick['probability'] * 100:.1f}%</b>"
            f"<small>COTE JUSTE</small><b>{fair_odds}</b></div></div>"
        )
    else:
        consensus_html = ("<div class='mp-no-verdict'><b>Pas de pari commun retenu</b>"
                          "<span>Il faut l’accord d’au moins deux moteurs pour afficher un choix du consensus.</span></div>")
    provider_cards = []
    explanations = []
    for provider in analysis["providers"]:
        status = "ACTIF" if provider["ok"] else "INDISPONIBLE"
        detail = provider.get("reason") or ""
        if provider["ok"]:
            bits = []
            if provider.get("level"):
                bits.append(str(provider["level"]))
            if provider.get("samples"):
                bits.append(f"{provider['samples']:,} matchs")
            if provider.get("quality"):
                bits.append(f"Qualité {provider['quality']}")
            detail = " · ".join(bits) or "Analyse reçue"
        provider_cards.append(
            f"<div class='mp-provider {'good' if provider['ok'] else 'bad'}'><span class='mp-dot {'on' if provider['ok'] else 'off'}'></span>"
            f"<strong>{safe(provider['name'])}</strong><span class='mp-status'>{status}</span>"
            f"<small>{safe(detail)}</small></div>"
        )
        if provider["ok"] and provider.get("explanation"):
            explanations.append(
                f"<div><b>{safe(provider['name'])} :</b> {safe(provider['explanation'])}</div>"
            )

    goal_pairs = analysis.get("expected_goals") or []
    goals_html = ""
    if goal_pairs:
        home_avg = sum(item[0] for item in goal_pairs) / len(goal_pairs)
        away_avg = sum(item[1] for item in goal_pairs) / len(goal_pairs)
        goals_html = (f"<div class='mp-goals'><span>{safe(home)} <b>{home_avg:.2f}</b></span>"
                      f"<i>Buts attendus · moyenne modèles</i>"
                      f"<span><b>{away_avg:.2f}</b> {safe(away)}</span></div>")

    def market_card(title, candidates, line_aware=False):
        if not candidates:
            return (f"<div class='mp-market'><div class='mp-market-label'>{safe(title)}</div>"
                    "<div class='mp-market-pick'>Pas de signal</div>"
                    "<div class='mp-market-meta'>Marché non couvert par les réponses IA</div></div>")
        if title == "Total de buts" and goal_pairs:
            target_line = sum(h + a for h, a in goal_pairs) / len(goal_pairs)
            chosen = max(candidates, key=lambda item: (
                item.get("provider_count", 0) >= 2,
                item.get("provider_count", 0),
                -abs(float(item.get("line") or 0) - target_line),
            ))
        else:
            chosen = max(candidates, key=lambda item: (item.get("provider_count", 0), item.get("probability", 0)))
        label = selection_label(chosen.get("selection", ""))
        if line_aware and chosen.get("line"):
            label += f" · {chosen['line']} buts"
        fair_odds = f"{chosen['fair_odds']:.2f}" if chosen.get("fair_odds") is not None else "—"
        agreement = f"{chosen.get('provider_count', 0)}/{chosen.get('provider_total', 0)} IA d’accord"
        status = "Consensus IA · au moins deux moteurs d’accord"
        pending = f"<div class='mp-market-pending'>{safe(status)}</div>"
        return (f"<div class='mp-market'><div class='mp-market-label'>{safe(title)}</div>"
                f"<div class='mp-market-pick'>{safe(label)}</div>"
                f"<div class='mp-market-meta'><span>{chosen['probability'] * 100:.1f}% · {safe(agreement)}</span>"
                f"<span>Cote juste <b>{fair_odds}</b></span></div>{pending}</div>")

    market_cards = [market_card("Victoire · 1X2", [p for p in recommendations if p["family"] == "1X2"])]
    market_cards.append(market_card("Total de buts", [p for p in recommendations if p["family"] == "Total de buts"], line_aware=True))
    market_cards.append(market_card("Total pair / impair", [p for p in recommendations if p["family"] == "Pair / impair"]))
    market_summary_html = "<div class='mp-markets'>" + "".join(market_cards) + "</div>"

    rows = []
    for pick in recommendations:
        label = pick["family"] + (f" · {pick['line']}" if pick.get("line") else "")
        odds = f"{pick['fair_odds']:.2f}" if pick.get("fair_odds") is not None else "—"
        agreement = f"{pick['provider_count']}/{pick['provider_total']} modèles d’accord"
        confidence = f"{pick['confidence'] * 100:.0f}%" if pick.get("confidence") else "—"
        rows.append(
            f"<tr><td>{safe(label)}</td><td><b>{safe(selection_label(pick['selection']))}</b></td>"
            f"<td>{pick['probability'] * 100:.1f}%</td><td>{odds}</td>"
            f"<td>{safe(agreement)}</td><td>{confidence}</td></tr>"
        )
    if rows:
        picks_html = ("<div class='mp-table-wrap'><table class='mp-table'><thead><tr>"
                      "<th>Marché</th><th>Prévision IA la plus probable</th><th>Probabilité</th><th>Cote juste</th>"
                      "<th>Accord</th><th>Confiance</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")
    else:
        picks_html = "<div class='mp-empty'>Aucun marché n’atteint actuellement la cote juste minimale de 1,50.</div>"
    explanation_html = ("<div class='mp-explanation'><strong>Lecture du modèle</strong>" + "".join(explanations) + "</div>") if explanations else ""

    return f"""
    <section class="match-prediction">
      <style>
        .match-prediction {{ margin:28px 0; padding:26px; color:#edf4ff; border-radius:20px;
          background:radial-gradient(ellipse at 10% 0%,#1d4265 0,transparent 48%),linear-gradient(140deg,#101b2d,#17283b 58%,#102b31);
          border:1px solid rgba(144,190,213,.22); box-shadow:0 18px 44px rgba(13,28,44,.18); }}
        .mp-head {{ display:flex; justify-content:space-between; gap:16px; align-items:flex-start; }}
        .mp-kicker {{ color:#6ee7c0; font-size:11px; font-weight:800; letter-spacing:.16em; text-transform:uppercase; }}
        .mp-head h3 {{ margin:7px 0 5px; color:#fff; font-size:24px; }}
        .mp-sub {{ color:#a9bdd0; font-size:13px; }}
        .mp-count {{ white-space:nowrap; border:1px solid rgba(110,231,192,.38); color:#8ff0cd; border-radius:999px;
          padding:8px 12px; font-size:12px; font-weight:700; }}
    .mp-providers {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:20px 0 16px; }}
        .mp-provider {{ display:grid; grid-template-columns:12px 1fr auto; gap:4px 8px; align-items:center;
          padding:12px; border-radius:12px; background:rgba(255,255,255,.055); border:1px solid rgba(210,230,244,.09); }}
        .mp-provider small {{ grid-column:2/4; color:#9cb2c6; overflow-wrap:anywhere; }}
        .mp-status {{ font-size:9px; color:#6ee7c0; font-weight:800; letter-spacing:.06em; }}
        .mp-provider.bad .mp-status {{ color:#ffbe83; }}
        .mp-dot {{ width:8px; height:8px; border-radius:50%; background:#738092; }}
        .mp-dot.on {{ background:#42dfa9; box-shadow:0 0 12px #42dfa9; }} .mp-dot.off {{ background:#f5a65c; }}
        .mp-goals {{ display:flex; align-items:center; justify-content:center; gap:20px; margin:15px 0 22px;
          padding:13px; border-radius:12px; background:rgba(98,177,190,.09); color:#dceaf5; }}
        .mp-goals span {{ display:flex; gap:9px; align-items:center; }} .mp-goals b {{ font-size:19px; color:#70e9c4; }}
        .mp-goals i {{ color:#9db5c9; font-size:11px; font-style:normal; }}
        .mp-verdict {{ display:flex; justify-content:space-between; align-items:center; gap:20px; margin:18px 0 22px;
          padding:20px 22px; border:1px solid rgba(110,231,192,.42); border-radius:16px;
          background:linear-gradient(115deg,rgba(28,128,105,.25),rgba(13,26,41,.72)); box-shadow:inset 3px 0 #6ee7c0; }}
        .mp-verdict-label {{ color:#79edc6; font-size:10px; font-weight:900; letter-spacing:.14em; }}
        .mp-verdict-market {{ margin-top:8px; color:#adc3d4; font-size:12px; }}
        .mp-verdict-main {{ margin-top:3px; color:#fff; font-size:27px; font-weight:850; }}
        .mp-verdict-meta {{ margin-top:7px; color:#8fe8c9; font-size:12px; font-weight:700; }}
        .mp-verdict-odds {{ display:grid; grid-template-columns:auto auto; gap:4px 14px; align-items:center; }}
        .mp-verdict-odds small {{ color:#9bb4c6; font-size:9px; font-weight:800; letter-spacing:.1em; }}
        .mp-verdict-odds b {{ color:#f4d17e; font-size:20px; text-align:right; }}
        .mp-no-verdict {{ display:grid; gap:5px; margin:18px 0 22px; padding:16px 18px; border-radius:13px;
          border:1px solid rgba(210,230,244,.15); background:rgba(255,255,255,.04); }}
        .mp-no-verdict b {{ color:#fff; }} .mp-no-verdict span {{ color:#a9bdd0; font-size:12px; }}
        .mp-markets {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin:18px 0 20px; }}
        .mp-market {{ min-width:0; padding:15px; border:1px solid rgba(210,230,244,.12); border-radius:14px;
          background:rgba(255,255,255,.045); }}
        .mp-market-label {{ color:#9db6c9; font-size:10px; font-weight:850; letter-spacing:.1em; text-transform:uppercase; }}
        .mp-market-pick {{ margin:8px 0 5px; color:#fff; font-size:19px; font-weight:850; overflow-wrap:anywhere; }}
        .mp-market-meta {{ display:flex; justify-content:space-between; gap:8px; color:#9bb1c4; font-size:10px; }}
        .mp-market-meta b {{ color:#f3ca78; }}
        .mp-market-pending {{ margin-top:7px; color:#ffcd91; font-size:10px; }}
        .mp-section-label {{ display:flex; justify-content:space-between; align-items:baseline; margin:20px 0 10px; }}
        .mp-section-label strong {{ color:#fff; font-size:15px; }} .mp-section-label span {{ color:#94aabc; font-size:11px; }}
        .mp-table-wrap {{ overflow-x:auto; border-radius:12px; border:1px solid rgba(210,230,244,.1); }}
        .mp-table {{ width:100%; border-collapse:collapse; font-size:12px; min-width:580px; }}
        .mp-table th {{ text-align:left; color:#9db6c9; font-size:10px; text-transform:uppercase; letter-spacing:.08em;
          background:rgba(4,13,23,.32); padding:12px 14px; }}
        .mp-table td {{ padding:12px 14px; border-top:1px solid rgba(210,230,244,.08); color:#d8e5ef; }}
        .mp-table tbody tr:hover {{ background:rgba(255,255,255,.04); }}
        .mp-table td:nth-child(2) b {{ color:#75e8c4; }} .mp-table td:nth-child(4) {{ font-weight:800; color:#f3ca78; }}
        .mp-empty {{ border:1px dashed rgba(210,230,244,.2); color:#b4c4d2; padding:18px; border-radius:12px; font-size:13px; }}
        .mp-explanation {{ margin-top:16px; padding:14px 16px; border-left:3px solid #70e9c4; border-radius:0 10px 10px 0;
          background:rgba(255,255,255,.045); color:#bccddd; font-size:12px; line-height:1.55; }}
        .mp-explanation strong {{ display:block; color:#83ebc9; margin-bottom:6px; }}
        .mp-foot {{ display:flex; justify-content:space-between; gap:12px; color:#8fa5b8; font-size:10px; margin-top:12px; }}
        @media(max-width:800px) {{ .mp-providers {{ grid-template-columns:repeat(2,minmax(0,1fr)); }} }}
        @media(max-width:650px) {{ .match-prediction {{ padding:17px; }} .mp-head h3 {{ font-size:20px; }}
          .mp-providers,.mp-markets {{ grid-template-columns:1fr; }} .mp-goals {{ gap:8px; flex-wrap:wrap; }} .mp-foot {{ flex-direction:column; }}
          .mp-verdict {{ align-items:flex-start; flex-direction:column; padding:17px; }} .mp-verdict-main {{ font-size:23px; }} }}
      </style>
      <div class="mp-head"><div><div class="mp-kicker">Analyse multi-modèles · serveur</div>
        <h3>Consensus prédictif IA</h3><div class="mp-sub">Patterno, Score League, FIFA Guru et ParityAI confrontent leurs marchés.</div></div>
        <div class="mp-count">{analysis['providers_ok']} / {analysis['providers_total']} moteurs</div></div>
      <div class="mp-providers">{''.join(provider_cards)}</div>
      {goals_html}
      {market_summary_html}
      {consensus_html}
      <div class="mp-section-label"><strong>Sélections par marché</strong>
        <span>Cote juste minimale : {analysis['minimum_odds']:.2f}</span></div>
      {picks_html}
      {explanation_html}
      <div class="mp-foot"><span>Consensus = moyenne des probabilités fournies par les moteurs disponibles.</span>
        <span>Probabilités statistiques, sans garantie de résultat.</span></div>
    </section>
    """
