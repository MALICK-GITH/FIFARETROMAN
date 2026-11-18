"""Decode selected odds from the Starz Relay Dash 888Starz feed."""

from typing import Any, Dict, List, Optional


def _side(match: Dict[str, Any], selection: Any) -> Optional[str]:
    value = str(selection or "").strip().casefold()
    home = str(match.get("O1") or "").strip().casefold()
    away = str(match.get("O2") or "").strip().casefold()
    if value in {"home", "1", "o1"} or (home and value == home):
        return "HOME"
    if value in {"away", "2", "o2"} or (away and value == away):
        return "AWAY"
    return None


def handicap_quotes(match: Dict[str, Any], selection: Any) -> List[Dict[str, Any]]:
    """Return deduplicated G=2 offers for the requested team side.

    Relay's observed mapping is G=2/T=7 for O1 and G=2/T=8 for O2;
    P is the signed handicap line and C is the offered decimal price.
    """
    side = _side(match, selection)
    if not side:
        return []
    expected = {(2, 7 if side == "HOME" else 8)}
    if match.get("REAL"):
        # Le pré-match réel range les handicaps quart dans G2854/T3829-3830,
        # au lieu d'une ligne décimale dans G2/T7-8.
        expected.add((2854, 3829 if side == "HOME" else 3830))
    found = {}
    for container in (match.get("E"), match.get("AE")):
        if not isinstance(container, list):
            continue
        for item in container:
            if not isinstance(item, dict):
                continue
            rows = [item] if "C" in item else item.get("ME") or []
            for odd in rows:
                if not isinstance(odd, dict):
                    continue
                try:
                    group_id = int(odd.get("G", item.get("G", -1)))
                    type_id = int(odd.get("T", -1))
                    line = float(odd.get("P"))
                    price = float(odd.get("C"))
                except (TypeError, ValueError):
                    continue
                if (group_id, type_id) not in expected or price <= 1:
                    continue
                key = (type_id, line, price)
                found[key] = {
                    "source": "Starz Relay Dash",
                    "group_id": group_id,
                    "type_id": type_id,
                    "side": side,
                    "line": line,
                    "odds": price,
                    "indicator": f"G{group_id}/T{type_id}/P{line:+g}",
                }
    return sorted(found.values(), key=lambda quote: quote["line"])


def resolve_handicap_quote(
    match: Dict[str, Any], selection: Any, line: Any = None,
) -> Dict[str, Any]:
    """Resolve one exact handicap quote, or explicitly report why it is missing."""
    side = _side(match, selection)
    quotes = handicap_quotes(match, selection)
    if not side:
        return {"status": "side_unresolved", "odds": None, "candidates": []}
    if line is None or line == "":
        return {"status": "line_required", "odds": None, "side": side,
                "candidates": quotes}
    try:
        requested_line = float(line)
    except (TypeError, ValueError):
        return {"status": "invalid_line", "odds": None, "side": side,
                "candidates": quotes}
    quote = next((item for item in quotes if abs(item["line"] - requested_line) < 0.001), None)
    if not quote:
        return {"status": "quote_not_found", "odds": None, "side": side,
                "requested_line": requested_line, "candidates": quotes}
    return {"status": "matched", **quote, "candidates": quotes}


def resolve_team_total_quote(
    match: Dict[str, Any], selection: Any, line: Any = None, side: Any = None,
) -> Dict[str, Any]:
    """Resolve one team-total quote.

    The Relay feed publishes team totals in two groups: G=15 / T=11 (over) and
    T=12 (under) for the home team, G=62 / T=13 (over) and T=14 (under) for the
    away team. Verified on 79 priced fixtures: the home group line is lower than
    the away group line whenever the away side is favourite, and the reverse
    whenever the home side is favourite.
    """
    value = str(side or "").strip().casefold()
    home_side = value in {"home", "domicile", "o1", "1", "total équipe domicile",
                          "total individuel domicile", "team total home"}
    away_side = value in {"away", "extérieur", "exterieur", "o2", "2",
                          "total équipe extérieur", "total équipe exterieur",
                          "total individuel extérieur", "total individuel exterieur",
                          "team total away"}
    if not home_side and not away_side:
        return {"status": "side_unresolved", "odds": None, "candidates": []}
    outcome = str(selection or "").strip().casefold()
    if outcome in {"over", "plus"}:
        type_ids = {11} if home_side else {13}
    elif outcome in {"under", "moins"}:
        type_ids = {12} if home_side else {14}
    else:
        return {"status": "selection_unresolved", "odds": None, "candidates": []}
    if line is None or line == "":
        return {"status": "line_required", "odds": None, "candidates": []}
    try:
        requested_line = float(line)
    except (TypeError, ValueError):
        return {"status": "invalid_line", "odds": None, "candidates": []}
    group_id = 15 if home_side else 62
    found = {}
    for container in (match.get("E"), match.get("AE")):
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
                    odd_group = int(odd.get("G", parent.get("G", -1)))
                    type_id = int(odd.get("T", -1))
                    odd_line = float(odd.get("P", parent.get("P")))
                    price = float(odd.get("C"))
                except (TypeError, ValueError):
                    continue
                if odd_group != group_id or type_id not in type_ids or price <= 1:
                    continue
                if abs(odd_line - requested_line) >= 0.001:
                    continue
                found[(type_id, odd_line, price)] = {
                    "source": "Starz Relay Dash", "group_id": odd_group,
                    "type_id": type_id, "side": "HOME" if home_side else "AWAY",
                    "line": odd_line, "odds": price,
                    "indicator": f"G{odd_group}/T{type_id}/P{odd_line:+g}",
                }
    candidates = sorted(found.values(), key=lambda quote: quote["odds"])
    if not candidates:
        return {"status": "quote_not_found", "odds": None,
                "requested_line": requested_line, "candidates": []}
    return {"status": "matched", **candidates[0], "candidates": candidates}


def resolve_btts_quote(match: Dict[str, Any], selection: Any) -> Dict[str, Any]:
    """Resolve the exact Starz Relay Dash both-teams-to-score price."""
    value = str(selection or "").strip().casefold()
    if value in {"yes", "oui", "true"}:
        expected = {180, 1}
        label = "OUI"
    elif value in {"no", "non", "false"}:
        expected = {181, 2}
        label = "NON"
    else:
        return {"status": "selection_unresolved", "odds": None, "candidates": []}

    found = {}
    for container in (match.get("E"), match.get("AE")):
        if not isinstance(container, list):
            continue
        for item in container:
            if not isinstance(item, dict):
                continue
            rows = [item] if "C" in item else item.get("ME") or []
            for odd in rows:
                if not isinstance(odd, dict):
                    continue
                try:
                    group_id = int(odd.get("G", item.get("G", -1)))
                    type_id = int(odd.get("T", -1))
                    price = float(odd.get("C"))
                except (TypeError, ValueError):
                    continue
                if group_id not in (19, 20) or type_id not in expected or price <= 1:
                    continue
                # Prefer the explicit BetB2B yes/no types over legacy 1/2 aliases.
                found[(group_id, type_id, price)] = {
                    "source": "Starz Relay Dash",
                    "group_id": group_id,
                    "type_id": type_id,
                    "selection": label,
                    "odds": price,
                    "indicator": f"G{group_id}/T{type_id}",
                }
    candidates = sorted(found.values(), key=lambda quote: (quote["type_id"] not in (180, 181), quote["group_id"]))
    if not candidates:
        return {"status": "quote_not_found", "selection": label, "odds": None,
                "candidates": []}
    return {"status": "matched", **candidates[0], "candidates": candidates}


def resolve_market_quote(
    match: Dict[str, Any], family: Any, selection: Any, line: Any = None,
) -> Dict[str, Any]:
    """Resolve a selected market by its full Relay G/T/P identity."""
    market = str(family or "").strip().casefold().replace("_", " ")
    outcome = str(selection or "").strip().casefold()
    if "handicap" in market:
        return resolve_handicap_quote(match, selection, line)
    if market in {"btts", "les deux marquent", "les deux équipes marquent"}:
        return resolve_btts_quote(match, selection)

    group_ids = set()
    type_ids = set()
    needs_line = False
    if market in {"1x2", "one x two", "vainqueur 1x2"}:
        group_ids = {1}
        if outcome in {"draw", "nul", "match nul", "x"}:
            type_ids = {2}
        else:
            side = _side(match, selection)
            type_ids = {"HOME": {1}, "AWAY": {3}}.get(side, set())
    elif market in {"total de buts", "total goals", "total", "over / under"}:
        group_ids, needs_line = {17, 18}, True
        over_types, under_types = {9, 7}, {10, 8}
        if match.get("REAL"):
            # Les totaux quart du pré-match réel vivent dans G99/T3827-3828,
            # absents du direct et du monde virtuel.
            group_ids.add(99)
            over_types.add(3827)
            under_types.add(3828)
        type_ids = (over_types if outcome in {"over", "plus"}
                    else under_types if outcome in {"under", "moins"} else set())
    elif market in {"pair / impair", "parity"}:
        group_ids = {74, 75}
        type_ids = {1, 4, 180} if outcome in {"even", "pair"} else {2, 5, 181} if outcome in {"odd", "impair"} else set()
    elif market == "double chance":
        group_ids = {3, 8}
        type_ids = {"1x": {4}, "12": {5}, "x2": {6}}.get(outcome, set())
    elif market in {"score exact", "exact score"}:
        group_ids = {76, 77}
    elif "total individuel" in market or "total équipe" in market or "team total" in market:
        side = ("home" if any(word in market for word in ("domicile", " home"))
                else "away" if any(word in market for word in ("extérieur", "exterieur", " away"))
                else "")
        return resolve_team_total_quote(match, selection, line, side)
    else:
        return {"status": "unsupported_market", "odds": None, "candidates": []}

    if not group_ids or (market not in {"score exact", "exact score"} and not type_ids):
        return {"status": "selection_unresolved", "odds": None, "candidates": []}
    try:
        requested_line = float(line) if line is not None else None
    except (TypeError, ValueError):
        requested_line = None
    if needs_line and requested_line is None:
        return {"status": "line_required", "odds": None, "candidates": []}

    candidates = {}
    normalized_score = outcome.replace(":", "-").replace(" ", "")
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
                    type_id = int(odd.get("T", parent.get("T", -1)))
                    price = float(odd.get("C"))
                except (TypeError, ValueError):
                    continue
                if group_id not in group_ids or price <= 1:
                    continue
                if type_ids and type_id not in type_ids:
                    continue
                param = odd.get("P", parent.get("P"))
                if needs_line:
                    try:
                        if requested_line is None or abs(float(param) - requested_line) >= 0.001:
                            continue
                    except (TypeError, ValueError):
                        continue
                if market in {"score exact", "exact score"}:
                    score = str(odd.get("P") or odd.get("N") or odd.get("name") or "")
                    if score.casefold().replace(":", "-").replace(" ", "") != normalized_score:
                        continue
                indicator = f"G{group_id}/T{type_id}"
                if param is not None:
                    try:
                        indicator += f"/P{float(param):+g}"
                    except (TypeError, ValueError):
                        indicator += f"/P{param}"
                candidates[(group_id, type_id, str(param), price)] = {
                    "source": "Starz Relay Dash", "group_id": group_id,
                    "type_id": type_id, "line": param, "odds": price,
                    "indicator": indicator,
                }
    matches = list(candidates.values())
    if not matches:
        return {"status": "quote_not_found", "odds": None, "candidates": []}
    return {"status": "matched", **matches[0], "candidates": matches}
