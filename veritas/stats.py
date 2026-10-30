"""Statistiques de vérification : couverture, réussite, ROI et calibration.

Les chiffres sont calculés sur les sélections publiées (`TrackedPrediction`),
dont le statut reflète le dernier règlement VERITAS. Les règlements restent
append-only : ces fonctions ne lisent que l'état courant et n'écrivent rien.
"""

from collections import defaultdict

from models import TrackedPrediction
from .store import DECIDED

STATUSES = ("pending", "verifying", "won", "lost", "void", "half_won", "half_lost",
            "review_required", "unverifiable", "unknown")
SCORED = ("won", "half_won", "lost", "half_lost", "void")


def _odds(pick):
    for value in (getattr(pick, "book_odds", None), getattr(pick, "fair_odds", None)):
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number > 1:
            return number
    return None


def _unit_return(status, odds):
    """Résultat d'une mise de 1 unité ; None si la cote est inconnue."""
    if status == "won":
        return (odds - 1) if odds else None
    if status == "lost":
        return -1.0
    if status == "half_won":
        return ((odds - 1) / 2) if odds else None
    if status == "half_lost":
        return -0.5
    if status == "void":
        return 0.0
    return None


def probability_bucket(probability):
    try:
        pct = float(probability) * 100 if float(probability) <= 1 else float(probability)
    except (TypeError, ValueError):
        return "inconnue"
    for floor in (80, 70, 60, 50, 40):
        if pct >= floor:
            return f"{floor}-{floor + 10}" if floor < 80 else "80+"
    return "<40"


def odds_bucket(odds):
    if odds is None:
        return "sans cote"
    if odds < 1.5:
        return "1.00-1.50"
    if odds < 2.0:
        return "1.50-2.00"
    if odds < 3.0:
        return "2.00-3.00"
    return "3.00+"


def _counts(rows):
    counts = {status: 0 for status in STATUSES}
    for row in rows:
        status = row.status if row.status in counts else "unknown"
        counts[status] += 1
    return counts


def summarise(rows):
    counts = _counts(rows)
    decided = sum(counts[status] for status in DECIDED)
    scored = [row for row in rows if row.status in SCORED]
    returns, stakes = 0.0, 0
    for row in scored:
        unit = _unit_return(row.status, _odds(row))
        if unit is None:
            continue
        returns += unit
        if row.status != "void":
            stakes += 1
    odds_values = [value for value in (_odds(row) for row in rows) if value]
    return {
        "total": len(rows),
        "decided": decided,
        "coverage": (decided / len(rows)) if rows else 0.0,
        "win_rate": ((counts["won"] + 0.5 * counts["half_won"]) / decided) if decided else 0.0,
        "roi": (returns / stakes) if stakes else 0.0,
        "staked": stakes,
        "profit_units": round(returns, 2),
        "avg_odds": (sum(odds_values) / len(odds_values)) if odds_values else 0.0,
        "verified": sum(1 for row in rows if getattr(row, "settled_by", None)),
        **counts,
    }


def _group(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row) or "inconnu"].append(row)
    output = []
    for name, members in groups.items():
        summary = summarise(members)
        output.append({"key": name, **summary})
    return sorted(output, key=lambda item: (-item["total"], item["key"]))


def calibration(rows):
    """Probabilité annoncée confrontée au taux de réussite observé."""
    buckets = defaultdict(list)
    for row in rows:
        if row.status in ("won", "lost", "half_won", "half_lost"):
            buckets[probability_bucket(row.probability)].append(row)
    output = []
    brier_terms = []
    for name, members in buckets.items():
        wins = sum(1 for row in members if row.status in ("won", "half_won"))
        try:
            expected = sum(float(row.probability) for row in members) / len(members)
        except (TypeError, ValueError):
            expected = 0.0
        output.append({
            "bucket": name,
            "n": len(members),
            "predicted": expected if expected <= 1 else expected / 100,
            "observed": wins / len(members),
        })
        for row in members:
            if row.status in ("won", "lost"):
                try:
                    probability = float(row.probability)
                except (TypeError, ValueError):
                    continue
                if probability > 1:
                    probability /= 100
                brier_terms.append((probability - (1 if row.status == "won" else 0)) ** 2)
    output.sort(key=lambda item: item["bucket"])
    return {
        "buckets": output,
        "brier_score": (sum(brier_terms) / len(brier_terms)) if brier_terms else 0.0,
        "brier_n": len(brier_terms),
    }


def build_report(session=None, predictions=None):
    rows = predictions if predictions is not None else TrackedPrediction.query.all()
    decided = [row for row in rows if row.status in DECIDED]
    calibration_block = calibration(decided)
    return {
        "summary": summarise(rows),
        "calibration": calibration_block,
        "by_competition": _group(rows, lambda row: row.league),
        "by_market": _group(rows, lambda row: row.market_key),
        "by_probability": _group(rows, lambda row: probability_bucket(row.probability)),
        "by_model_version": _group(
            rows,
            lambda row: f"{row.engine or 'consensus'} v{getattr(row, 'snapshot_version', 1) or 1}"),
        "by_odds": _group(rows, lambda row: odds_bucket(_odds(row))),
        "by_rule_version": _group(rows, lambda row: getattr(row, "rule_version", None)),
    }
