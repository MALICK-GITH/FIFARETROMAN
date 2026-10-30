"""Validation des observations avant tout règlement.

Le validateur ne calcule jamais de score : il décide si l'observation est
exploitable telle quelle, si elle doit attendre, ou si elle doit passer en
revue humaine. Un doute n'est jamais converti en « perdu ».
"""

from dataclasses import dataclass

from . import markets
from .resolver import MatchIdentity, conflicts

PENDING = "pending"
VERIFYING = "verifying"
READY = "ready"
REVIEW_REQUIRED = "review_required"
UNVERIFIABLE = "unverifiable"

MAX_PLAUSIBLE_GOALS = 30
MAX_PLAUSIBLE_TOTAL = 40


@dataclass(frozen=True)
class Verdict:
    status: str
    reasons: tuple = ()

    @property
    def settleable(self) -> bool:
        return self.status == READY

    @property
    def needs_review(self) -> bool:
        return self.status == REVIEW_REQUIRED

    @property
    def unknown(self) -> bool:
        return self.status == UNVERIFIABLE


@dataclass(frozen=True)
class SettlementVerdict:
    verdict: Verdict
    outcome: markets.Outcome | None = None


def _implausible(home, away):
    if home is None or away is None:
        return False
    return home > MAX_PLAUSIBLE_GOALS or away > MAX_PLAUSIBLE_GOALS or home + away > MAX_PLAUSIBLE_TOTAL


def validate_observation(observation, previous=None, known=None) -> Verdict:
    """`previous` : dernière observation connue ; `known` : identité stockée."""
    if observation is None:
        return Verdict(UNVERIFIABLE, ("observation absente",))

    reasons = []
    if isinstance(known, MatchIdentity):
        for conflict in conflicts(MatchIdentity(
                observation.match_id, observation.home, observation.away,
                observation.league, observation.kickoff), known):
            reasons.append(f"identité incohérente : {conflict}")
    if reasons:
        return Verdict(REVIEW_REQUIRED, tuple(reasons))

    if not observation.finished:
        if observation.started:
            return Verdict(VERIFYING, ("match en cours",))
        return Verdict(PENDING, ("match pas encore commencé",))

    if not observation.scores_ready:
        return Verdict(UNVERIFIABLE, ("match terminé sans score exploitable",))

    home, away = observation.home_score, observation.away_score
    if _implausible(home, away):
        reasons.append(f"score invraisemblable {home}-{away}")
    if observation.kickoff and observation.observed_at and observation.observed_at < observation.kickoff:
        reasons.append("fin observée avant le coup d'envoi")
    if observation.period_count and not observation.periods_consistent:
        reasons.append(
            f"périodes incohérentes : {observation.period_home}-{observation.period_away} "
            f"pour {home}-{away}")
    if previous is not None:
        prev_home = getattr(previous, "home_score", None)
        prev_away = getattr(previous, "away_score", None)
        prev_finished = bool(getattr(previous, "finished", False))
        if prev_home is not None and prev_away is not None:
            if home < prev_home or away < prev_away:
                reasons.append(f"score en baisse : {prev_home}-{prev_away} puis {home}-{away}")
            elif prev_finished and (prev_home, prev_away) != (home, away):
                reasons.append(f"deux scores finaux différents : {prev_home}-{prev_away} puis {home}-{away}")
    if reasons:
        return Verdict(REVIEW_REQUIRED, tuple(reasons))
    return Verdict(READY, tuple(observation.finish_evidence))


def settle(observation, verdict, market_key, side, line=None, selection=None) -> SettlementVerdict:
    """Applique la règle du marché à une observation déjà validée."""
    if not isinstance(verdict, Verdict) or not verdict.settleable:
        return SettlementVerdict(verdict if isinstance(verdict, Verdict)
                                 else Verdict(UNVERIFIABLE, ("verdict absent",)))
    try:
        outcome = markets.settle_market(
            market_key, side, line, observation.home_score, observation.away_score,
            selection=selection)
    except markets.MarketRuleError as exc:
        return SettlementVerdict(Verdict(UNVERIFIABLE, (str(exc),)))
    return SettlementVerdict(verdict, outcome)


def summarise(verdicts) -> dict:
    counts = {}
    for verdict in verdicts:
        counts[verdict.status] = counts.get(verdict.status, 0) + 1
    return counts
