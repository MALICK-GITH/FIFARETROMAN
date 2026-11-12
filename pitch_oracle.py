"""Serveur-side client for the public Pitch Oracle Match Lab prediction API.

Le service (`https://pitch-oracle-match-lab.lovable.app`) est gratuit et sans
clé, mais limité à 120 requêtes par minute par IP. Chaque lecture passe donc par
un cache à durée de vie bornée, et aucune fonction publique ne lève d'exception :
une panne de ce fournisseur ne doit jamais interrompre une analyse.

Capacités exposées, dans l'ordre du plus stable au plus volatile :

* `health()`       → version du modèle, date d'entraînement, fin des données ;
* `leagues()`      → catalogue des ligues avec `available`, `reliable`, `source` ;
* `metrics()`      → backtest « modèle contre référence » par ligue et par marché ;
* `predict()`      → distributions 1X2, table complète de lignes de total, pair /
                     impair, cinq scores exacts les plus probables, historique des
                     équipes et, si des cotes sont fournies, `edge` et `value`.

`edge` = probabilité du modèle − probabilité implicite de la cote.
`value` = cote × probabilité du modèle − 1, donc le rendement espéré par unité
misée. Les deux dépendent du prix proposé : ils sont recalculés à chaque demande
et ne sont jamais stockés comme une vérité permanente.
"""

from dotenv import load_dotenv
import json
import os
import threading
import time

import requests

from relay_odds import resolve_market_quote


load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

API_BASE = os.getenv(
    "PITCH_ORACLE_API_URL",
    "https://pitch-oracle-match-lab.lovable.app/api/public/v1",
).strip().rstrip("/")
PROVIDER_NAME = "Pitch Oracle"

REQUEST_TIMEOUT = 10
HEALTH_TTL_SECONDS = 5 * 60
CATALOG_TTL_SECONDS = 6 * 60 * 60
METRICS_TTL_SECONDS = 6 * 60 * 60
PREDICT_TTL_SECONDS = 120

# Marchés publiés par le service. `available` signifie « le modèle répond »,
# `reliable` signifie « le backtest montre qu'il bat la référence ».
MARKETS = ("1x2", "total", "odd_even", "exact_score")
MARKET_LABELS = {
    "1x2": "Résultat 1X2",
    "total": "Total de buts",
    "odd_even": "Pair / impair",
    "exact_score": "Score exact",
}

_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _cache_get(key, ttl):
    if ttl <= 0:
        return None
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and now - entry[0] < ttl:
            return entry[1]
    return None


def _cache_put(key, value, ttl):
    if ttl <= 0:
        return value
    now = time.monotonic()
    with _CACHE_LOCK:
        _CACHE[key] = (now, value)
        for stale_key, stale in list(_CACHE.items()):
            if now - stale[0] >= CATALOG_TTL_SECONDS:
                _CACHE.pop(stale_key, None)
    return value


def _request(path, params=None, payload=None, ttl=0, label=""):
    """Single bounded entry point: cached, typed, and raising only internally."""
    key = (path, json.dumps(params or {}, sort_keys=True, default=str),
           json.dumps(payload or {}, sort_keys=True, default=str))
    cached = _cache_get(key, ttl)
    if cached is not None:
        return cached
    url = f"{API_BASE}/{path.lstrip('/')}"
    if payload is None:
        response = requests.get(url, params=params or {}, timeout=REQUEST_TIMEOUT)
    else:
        response = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
    try:
        data = response.json()
    except ValueError:
        data = None
    if not response.ok:
        reason = None
        if isinstance(data, dict):
            reason = data.get("error") or data.get("message")
        raise RuntimeError(f"{label or path} ({response.status_code}) : "
                           f"{str(reason or 'service indisponible')[:160]}")
    if not isinstance(data, dict):
        raise RuntimeError(f"{label or path} : réponse JSON invalide")
    return _cache_put(key, data, ttl)


def health():
    """Return the service status block, or None when it cannot be reached."""
    try:
        return _request("health", ttl=HEALTH_TTL_SECONDS, label="Pitch Oracle · santé")
    except Exception:
        return None


def leagues():
    """Return the published league rows, or an empty list."""
    try:
        data = _request("leagues", ttl=CATALOG_TTL_SECONDS, label="Pitch Oracle · ligues")
    except Exception:
        return []
    rows = data.get("leagues")
    return [row for row in rows if isinstance(row, dict) and row.get("league")] if isinstance(rows, list) else []


def metrics():
    """Return the raw per-league backtest map, or an empty dict."""
    try:
        data = _request("metrics", ttl=METRICS_TTL_SECONDS, label="Pitch Oracle · métriques")
    except Exception:
        return {}
    block = data.get("leagues")
    return block if isinstance(block, dict) else {}


def league_names():
    """League labels the service actually accepts, for the mapping catalog."""
    return [str(row.get("league")) for row in leagues() if row.get("league")]


def reliability(league):
    """Describe what this service is worth on one league.

    `markets[market]` carries `available`, `reliable` and `source`, plus the
    backtest figures when `/metrics` covers the league. A league absent from the
    catalog yields `known = False` rather than an invented judgement.
    """
    wanted = str(league or "").strip()
    entry = next((row for row in leagues() if str(row.get("league")).strip() == wanted), None)
    if not entry:
        return {"league": wanted, "known": False, "markets": {}, }
    backtests = (metrics().get(wanted) or {}).get("markets") or {}
    markets = {}
    for market in MARKETS:
        backtest = backtests.get(market) if isinstance(backtests.get(market), dict) else {}
        markets[market] = {
            "available": bool((entry.get("available") or {}).get(market)),
            "reliable": bool((entry.get("reliable") or {}).get(market)),
            "source": (entry.get("source") or {}).get(market),
            "backtest": backtest,
        }
    return {
        "league": wanted,
        "known": True,
        "family": entry.get("family"),
        "status": entry.get("status"),
        "n_matches": entry.get("n_matches"),
        "n_train": (metrics().get(wanted) or {}).get("n_train"),
        "n_test": (metrics().get(wanted) or {}).get("n_test"),
        "evaluation_split": (metrics().get(wanted) or {}).get("evaluation_split"),
        "markets": markets,
    }


def predict(league, home, away, odds=None):
    """Ask for one fixture. Returns the raw response, or None on any failure."""
    try:
        return predict_or_raise(league, home, away, odds)
    except Exception:
        return None


def predict_or_raise(league, home, away, odds=None):
    """Same request, but the reason is raised so a caller can display it.

    The consensus treats a provider failure as a message next to the provider
    name; a silent `None` would show an unavailable engine without ever saying
    why.
    """
    payload = {"league": str(league or "").strip(),
               "home_team": str(home or "").strip(),
               "away_team": str(away or "").strip()}
    if not (payload["league"] and payload["home_team"] and payload["away_team"]):
        raise RuntimeError("Pitch Oracle : ligue ou équipes non fournies")
    if isinstance(odds, dict) and odds:
        payload["odds"] = odds
    return _request("predict", payload=payload, ttl=PREDICT_TTL_SECONDS,
                    label="Pitch Oracle · prédiction")


def one_x_two_odds(match):
    """Real 1X2 prices, keyed the way the service expects: 1, 2 and X."""
    match = match if isinstance(match, dict) else {}
    table = {"1": ("home", "1"), "2": ("away", "2"), "X": ("draw", "X")}
    odds = {}
    for key, (selection, _alias) in table.items():
        quote = resolve_market_quote(match, "1X2", selection)
        if quote.get("status") != "matched":
            continue
        try:
            price = float(quote.get("odds"))
        except (TypeError, ValueError):
            continue
        if 1 < price < PRICE_CEILING:
            odds[key] = round(price, 3)
    return odds if len(odds) == 3 else {}


def exact_score_odds(match, limit=8):
    """Exact-score prices offered by the bookmaker, for the `edge` calculation.

    The model announces its five most likely scores on its own; sending the
    bookmaker's first `limit` priced scores is what makes a comparison possible
    without a second round trip.
    """
    match = match if isinstance(match, dict) else {}
    odds = {}
    for container_name in ("E", "AE"):
        container = match.get(container_name)
        if not isinstance(container, list):
            continue
        for parent in container:
            if not isinstance(parent, dict):
                continue
            rows = [parent] if "C" in parent else parent.get("ME") or []
            for odd in rows:
                if not isinstance(odd, dict):
                    continue
                try:
                    group_id = int(odd.get("G", parent.get("G", -1)))
                except (TypeError, ValueError):
                    continue
                if group_id not in (76, 77):
                    continue
                score = str(odd.get("P") or odd.get("N") or odd.get("name") or "").strip()
                if not score:
                    continue
                try:
                    price = float(odd.get("C"))
                except (TypeError, ValueError):
                    continue
                if price <= 1 or price >= PRICE_CEILING:
                    continue
                normalised = score.replace(":", "-").replace(" ", "")
                if "-" not in normalised:
                    continue
                odds.setdefault(normalised, round(price, 3))
                if len(odds) >= limit:
                    return odds
    return odds


def odds_payload(match):
    """Assemble every odds block the service is able to score, from real prices."""
    blocks = {}
    one = one_x_two_odds(match)
    if one:
        blocks["1x2"] = one
    scores = exact_score_odds(match)
    if scores:
        blocks["exact_scores"] = scores
    return blocks


TRADEABLE_BAND = (0.20, 0.80)
TRADEABLE_LINES = 4

# Le service valide chaque cote reçue : en dessous de 1 ou au-delà de 10 000,
# il rejette la requête entière (400), pas seulement la sélection fautive. Une
# seule cote aberrante du flux ferait donc disparaître tout le fournisseur.
PRICE_CEILING = 10000.0


def tradeable_lines(total, band=TRADEABLE_BAND, limit=TRADEABLE_LINES):
    """Keep the total lines where the model is genuinely uncertain.

    The service publishes one probability from 0,5 to 22,5 buts. A line at 99 %
    is a statement, not a market: it is priced out of reach and carries no
    decision. The lines worth showing are the ones where both sides stay close,
    taken around the expected total the model announced.
    """
    total = total if isinstance(total, dict) else {}
    low, high = band
    try:
        expected = float(total.get("expected"))
    except (TypeError, ValueError):
        expected = None
    candidates = []
    for index, row in enumerate(total.get("lines") or []):
        if not isinstance(row, dict):
            continue
        try:
            probability = float(row.get("over"))
            line = float(row.get("line"))
        except (TypeError, ValueError):
            continue
        if not low <= probability <= high:
            continue
        distance = abs(line - expected) if expected is not None else index
        candidates.append((distance, index, line, row))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [row for _distance, _index, _line, row in candidates[:limit]]


def total_edges(match, lines, limit=12):
    """Join the bookmaker's real prices to the model's probabilities per line.

    The service does accept prices on the total market and computes its own
    picks there (verified 2026-11-12). The join is still made here because the
    lines kept for display are chosen from the model's answer, after the request,
    and the relay already carries a real price for each of them. The arithmetic
    is the same as the service's:

        value = cote × probabilité − 1

    Only lines where a price actually resolved are returned. A line without a
    price is not a missed opportunity, it is an unpriced one.
    """
    match = match if isinstance(match, dict) else {}
    rows = []
    for entry in lines or []:
        if not isinstance(entry, dict):
            continue
        line = entry.get("line")
        for side, probability_key, label in (("over", "over", "plus"),
                                             ("under", "under", "moins")):
            quote = resolve_market_quote(match, "Total de buts", label, line)
            if quote.get("status") != "matched":
                continue
            try:
                price = float(quote.get("odds"))
                probability = float(entry.get(probability_key))
            except (TypeError, ValueError):
                continue
            if price <= 1 or not 0 <= probability <= 1:
                continue
            rows.append({
                "line": line,
                "side": side,
                "label": f"{'Plus' if side == 'over' else 'Moins'} de {float(line):g} buts",
                "probability": probability,
                "book_odds": round(price, 3),
                "fair_odds": round(1 / probability, 3) if probability > 0 else None,
                "implied_probability": round(1 / price, 4),
                "edge": round(probability - 1 / price, 4),
                "value": round(price * probability - 1, 4),
                "indicator": quote.get("indicator"),
            })
        if len(rows) >= limit * 2:
            break
    rows.sort(key=lambda row: row["value"], reverse=True)
    return rows[:limit]


def describe(data, match=None):
    """Turn a raw response into the fields the site and the app can display.

    Nothing is invented here: an absent market stays absent, and a market the
    service itself calls unreliable is reported as such rather than hidden, so
    the interface can say « le modèle ne se garantit pas sur ce marché ».
    """
    data = data if isinstance(data, dict) else {}
    markets = data.get("markets") if isinstance(data.get("markets"), dict) else {}
    out = {"status": data.get("status"), "family": data.get("family"),
           "model_version": data.get("model_version"),
           "history": data.get("history") if isinstance(data.get("history"), dict) else {},
           "markets": {}}
    summary = markets.get("1x2") if isinstance(markets.get("1x2"), dict) else {}
    if summary:
        sides = {"1": ("home", data.get("home_team") or "domicile"),
                 "X": ("draw", "nul"),
                 "2": ("away", data.get("away_team") or "extérieur")}
        edges = []
        for key, row in (summary.get("picks") or {}).items():
            if not isinstance(row, dict) or row.get("edge") is None:
                continue
            side, label = sides.get(str(key), (str(key), str(key)))
            edges.append({"side": side, "label": label, "book_odds": row.get("odd"),
                          "probability": (summary.get("probs") or {}).get(key),
                          "implied_probability": row.get("implied_prob"),
                          "edge": row.get("edge"), "value": row.get("value")})
        edges.sort(key=lambda item: item.get("edge") or 0, reverse=True)
        out["markets"]["1x2"] = {
            "label": MARKET_LABELS["1x2"],
            "available": bool(summary.get("available")),
            "reliable": bool(summary.get("reliable")),
            "source": summary.get("source"),
            "pick": summary.get("pick"),
            "probabilities": summary.get("probs") or {},
            "edges": edges,
        }
    totals = markets.get("total") if isinstance(markets.get("total"), dict) else {}
    if totals:
        lines = [{"line": row.get("line"), "over": row.get("over"), "under": row.get("under")}
                 for row in (totals.get("lines") or []) if isinstance(row, dict)]
        block = {
            "label": MARKET_LABELS["total"],
            "available": bool(totals.get("available")),
            "reliable": bool(totals.get("reliable")),
            "source": totals.get("source"),
            "expected": totals.get("expected"),
            "lines": lines,
            "playable": tradeable_lines(totals),
        }
        if match:
            priced = total_edges(match, lines)
            block["edges"] = priced
            block["best"] = priced[0] if priced else None
        out["markets"]["total"] = block
    parity = markets.get("odd_even") if isinstance(markets.get("odd_even"), dict) else {}
    if parity:
        out["markets"]["odd_even"] = {
            "label": MARKET_LABELS["odd_even"],
            "available": bool(parity.get("available")),
            "reliable": bool(parity.get("reliable")),
            "source": parity.get("source"),
            "pick": parity.get("pick"),
            "probabilities": parity.get("probs") or {},
        }
    exact = markets.get("exact_score") if isinstance(markets.get("exact_score"), dict) else {}
    if exact:
        probabilities = {str(row.get("score") or "").replace(":", "-"): row.get("prob")
                         for row in (exact.get("top5") or []) if isinstance(row, dict)}
        edges = []
        for row in (exact.get("picks") or []):
            if not isinstance(row, dict) or row.get("edge") is None:
                continue
            score = str(row.get("score") or "").replace(":", "-")
            edges.append({"side": score, "label": f"Score {score.replace('-', ':')}",
                          "book_odds": row.get("odd"),
                          "probability": probabilities.get(score, row.get("prob")),
                          "implied_probability": row.get("implied_prob"),
                          "edge": row.get("edge"), "value": row.get("value")})
        edges.sort(key=lambda item: item.get("edge") or 0, reverse=True)
        out["markets"]["exact_score"] = {
            "label": MARKET_LABELS["exact_score"],
            "available": bool(exact.get("available")),
            "reliable": bool(exact.get("reliable")),
            "source": exact.get("source"),
            "method": exact.get("method"),
            "top_scores": [{"score": row.get("score"), "probability": row.get("prob")}
                           for row in (exact.get("top5") or []) if isinstance(row, dict)],
            "edges": edges,
        }
    return out
