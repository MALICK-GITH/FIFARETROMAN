"""Règles de règlement des marchés — ORACXPRED VERITAS.

Fonctions pures : aucun accès base, aucun effet de bord. Le résultat d'un
marché ne dépend que du score final, de la sélection et de la ligne.

Conventions :
  - `line` est exprimée du point de vue de la sélection (une sélection
    « Eintracht -1.5 » arrive avec side=AWAY, line=-1.5).
  - une ligne absente ou non multiple de 0,25 lève MarketRuleError : le
    règlement reste alors « vérification en cours », jamais une perte.
  - les lignes quart sont découpées en deux demi-lignes, d'où les statuts
    demi-gain / demi-perte.
"""

from dataclasses import dataclass

WON = "won"
LOST = "lost"
VOID = "void"
HALF_WON = "half_won"
HALF_LOST = "half_lost"

RULE_1X2 = "1x2-v1"
RULE_DC = "dc-v1"
RULE_TOTAL = "total-v1"
RULE_PARITY = "parity-v1"
RULE_BTTS = "btts-v1"
RULE_CS = "cs-v1"
RULE_TEAM_TOTAL = "team-total-v1"
RULE_EH = "eh-v1"
RULE_AH = "ah-v1"

MARKET_KEYS = ("1x2", "dc", "total", "parity", "btts", "cs", "tt_home", "tt_away", "handicap")


class MarketRuleError(ValueError):
    """Score, ligne ou sélection insuffisants pour régler le marché."""


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    rule_version: str


_SIDES = {
    "home": "HOME", "1": "HOME", "domicile": "HOME",
    "away": "AWAY", "2": "AWAY", "exterieur": "AWAY", "extérieur": "AWAY",
    "draw": "DRAW", "x": "DRAW", "nul": "DRAW",
    "over": "OVER", "plus": "OVER", "under": "UNDER", "moins": "UNDER",
    "pair": "PAIR", "even": "PAIR", "impair": "IMPAIR", "odd": "IMPAIR",
    "yes": "YES", "oui": "YES", "no": "NO", "non": "NO",
    "1x": "1X", "12": "12", "x2": "X2",
}


def normalise_side(side):
    key = str(side or "").strip().lower()
    return _SIDES.get(key, key.upper())


def _score(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MarketRuleError(f"score {label} invalide : {value!r}")
    return value


def _scores(home, away):
    return _score(home, "domicile"), _score(away, "extérieur")


def _quarters(line):
    if line is None:
        raise MarketRuleError("ligne absente")
    try:
        value = float(line)
    except (TypeError, ValueError):
        raise MarketRuleError(f"ligne illisible : {line!r}") from None
    quarters = round(value * 4)
    if abs(value * 4 - quarters) > 1e-6:
        raise MarketRuleError(f"ligne non multiple de 0,25 : {value}")
    return quarters


def _single(adjusted):
    if adjusted > 0:
        return WON
    if adjusted < 0:
        return LOST
    return VOID


def _settle_line(adjusted, line, rule_version):
    """Règle une ligne entière, demi ou quart à partir d'une marge ajustée.

    `adjusted(ligne)` renvoie la marge de la sélection pour une ligne donnée :
    positive = gagnante, nulle = remboursée, négative = perdante.
    """
    if _quarters(line) % 2 == 0:
        status = _single(adjusted(float(line)))
        return Outcome(status, "marge nette : " + ("positive" if status == WON else "négative" if status == LOST else "nulle"), rule_version)
    low = _single(adjusted(float(line) - 0.25))
    high = _single(adjusted(float(line) + 0.25))
    if low == WON and high == WON:
        return Outcome(WON, "deux demi-lignes gagnantes", rule_version)
    if low == LOST and high == LOST:
        return Outcome(LOST, "deux demi-lignes perdantes", rule_version)
    if low == VOID and high == VOID:
        return Outcome(VOID, "deux demi-lignes remboursées", rule_version)
    if WON in (low, high):
        return Outcome(HALF_WON, "une demi-ligne gagnée, une remboursée", rule_version)
    return Outcome(HALF_LOST, "une demi-ligne perdue, une remboursée", rule_version)


def settle_1x2(side, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    if side not in ("HOME", "AWAY", "DRAW"):
        raise MarketRuleError(f"sélection 1X2 inconnue : {side}")
    outcome = "HOME" if home > away else "AWAY" if home < away else "DRAW"
    return Outcome(WON if side == outcome else LOST, f"résultat réglementaire {home}-{away}", RULE_1X2)


def settle_double_chance(side, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    outcome = "HOME" if home > away else "AWAY" if home < away else "DRAW"
    covered = {"1X": ("HOME", "DRAW"), "12": ("HOME", "AWAY"), "X2": ("DRAW", "AWAY")}
    if side not in covered:
        raise MarketRuleError(f"sélection double chance inconnue : {side}")
    return Outcome(WON if outcome in covered[side] else LOST, f"résultat réglementaire {home}-{away}", RULE_DC)


def settle_total(side, line, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    if side not in ("OVER", "UNDER"):
        raise MarketRuleError(f"sélection total inconnue : {side}")
    total = home + away
    adjusted = (lambda value: value - total) if side == "UNDER" else (lambda value: total - value)
    return _settle_line(adjusted, line, RULE_TOTAL)


def settle_team_total(side, line, score, rule_version=RULE_TEAM_TOTAL):
    score = _score(score, "équipe")
    side = normalise_side(side)
    if side not in ("OVER", "UNDER"):
        raise MarketRuleError(f"sélection total d'équipe inconnue : {side}")
    adjusted = (lambda value: value - score) if side == "UNDER" else (lambda value: score - value)
    return _settle_line(adjusted, line, rule_version)


def settle_parity(side, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    if side not in ("PAIR", "IMPAIR"):
        raise MarketRuleError(f"sélection parité inconnue : {side}")
    even = (home + away) % 2 == 0
    return Outcome(WON if even == (side == "PAIR") else LOST, f"total {home + away} buts", RULE_PARITY)


def settle_btts(side, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    if side not in ("YES", "NO"):
        raise MarketRuleError(f"sélection « les deux marquent » inconnue : {side}")
    both = home > 0 and away > 0
    return Outcome(WON if both == (side == "YES") else LOST, f"score {home}-{away}", RULE_BTTS)


def settle_exact_score(selection, home, away):
    home, away = _scores(home, away)
    raw = str(selection or "").strip().replace(":", "-").replace("–", "-")
    try:
        expected_home, expected_away = (int(part.strip()) for part in raw.split("-", 1))
    except (TypeError, ValueError):
        raise MarketRuleError(f"score exact illisible : {selection!r}") from None
    if expected_home < 0 or expected_away < 0:
        raise MarketRuleError(f"score exact incohérent : {selection!r}")
    return Outcome(WON if (expected_home, expected_away) == (home, away) else LOST,
                   f"score final {home}-{away}", RULE_CS)


def settle_european_handicap(side, line, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    if side not in ("HOME", "AWAY"):
        raise MarketRuleError(f"sélection handicap inconnue : {side}")
    if _quarters(line) % 2 != 0:
        raise MarketRuleError("ligne quart : marché asiatique, pas européen")
    diff = home - away if side == "HOME" else away - home
    return _settle_line(lambda value: diff + value, line, RULE_EH)


def settle_asian_handicap(side, line, home, away):
    home, away = _scores(home, away)
    side = normalise_side(side)
    if side not in ("HOME", "AWAY"):
        raise MarketRuleError(f"sélection handicap inconnue : {side}")
    diff = home - away if side == "HOME" else away - home
    return _settle_line(lambda value: diff + value, line, RULE_AH)


def settle_market(market_key, side, line, home, away, selection=None):
    """Point d'entrée unique : route un marché vers sa règle."""
    key = str(market_key or "").strip().lower()
    if key == "1x2":
        return settle_1x2(side, home, away)
    if key == "dc":
        return settle_double_chance(side, home, away)
    if key == "total":
        return settle_total(side, line, home, away)
    if key == "parity":
        return settle_parity(side, home, away)
    if key == "btts":
        return settle_btts(side, home, away)
    if key == "cs":
        return settle_exact_score(selection if selection is not None else side, home, away)
    if key == "tt_home":
        return settle_team_total(side, line, _scores(home, away)[0])
    if key == "tt_away":
        return settle_team_total(side, line, _scores(home, away)[1])
    if key == "handicap":
        return settle_asian_handicap(side, line, home, away)
    raise MarketRuleError(f"marché inconnu : {market_key!r}")
