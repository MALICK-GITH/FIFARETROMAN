"""Regression tests for the ORACXPRED consensus invariants.

These cover four defects that could silently inflate a coupon leg:
  * quorum counted prediction rows instead of independent providers;
  * double chance rows were complementary and got averaged together;
  * a truncated exact-score list was renormalised over the top 3 only;
  * one provider publishing several rows outweighed the others.
"""

import unittest

from oracxpred_engine import (
    ConsensusEngine,
    ConsensusStatus,
    EXACT_SCORE_OTHER,
    MarketFamily,
    MarketKey,
    NormalizedPrediction,
    Normalizer,
)


def prediction(provider, family, probabilities, line=None):
    return NormalizedPrediction(
        provider=provider,
        family=family,
        line=line,
        probabilities=probabilities,
    )


class QuorumTests(unittest.TestCase):
    def test_one_provider_publishing_many_rows_is_not_a_quorum(self):
        predictions = [
            prediction("ParityAI", MarketFamily.EXACT_SCORE,
                       {"2-1": 0.20, EXACT_SCORE_OTHER: 0.80}),
            prediction("ParityAI", MarketFamily.EXACT_SCORE,
                       {"1-0": 0.30, EXACT_SCORE_OTHER: 0.70}),
            prediction("ParityAI", MarketFamily.EXACT_SCORE,
                       {"1-1": 0.25, EXACT_SCORE_OTHER: 0.75}),
        ]

        result = ConsensusEngine.compute_market(
            MarketKey(MarketFamily.EXACT_SCORE), predictions)

        self.assertEqual(result.status, ConsensusStatus.INSUFFICIENT_QUORUM)
        self.assertEqual(result.contributing_providers, ["ParityAI"])
        self.assertIsNone(result.top_selection)

    def test_two_distinct_providers_reach_quorum(self):
        probabilities = {"1X": 0.70, "12": 0.80, "X2": 0.40}
        predictions = [
            prediction("ParityAI", MarketFamily.DOUBLE_CHANCE, dict(probabilities)),
            prediction("Score League Enhanced", MarketFamily.DOUBLE_CHANCE,
                       dict(probabilities)),
        ]

        result = ConsensusEngine.compute_market(
            MarketKey(MarketFamily.DOUBLE_CHANCE), predictions)

        self.assertEqual(result.status, ConsensusStatus.CONSENSUS_REACHED)
        self.assertEqual(sorted(result.contributing_providers),
                         ["ParityAI", "Score League Enhanced"])
        self.assertEqual(result.top_selection, "12")
        # Double chance is not a simplex: 0.80 must not be divided by 2.
        self.assertAlmostEqual(result.consensus_probability, 0.80)

    def test_repeated_rows_from_one_provider_no_longer_outweigh_another(self):
        # Old behaviour: (0.55 * 3 + 0.45) / 4 = 0.525 for outcome "1".
        predictions = [
            prediction("A", MarketFamily.ONE_X_TWO, {"1": 0.55, "2": 0.45}),
            prediction("A", MarketFamily.ONE_X_TWO, {"1": 0.55, "2": 0.45}),
            prediction("A", MarketFamily.ONE_X_TWO, {"1": 0.55, "2": 0.45}),
            prediction("B", MarketFamily.ONE_X_TWO, {"1": 0.45, "2": 0.55}),
        ]

        result = ConsensusEngine.compute_market(
            MarketKey(MarketFamily.ONE_X_TWO), predictions)

        self.assertEqual(result.status, ConsensusStatus.CONSENSUS_REACHED)
        self.assertAlmostEqual(result.all_probabilities["1"], 0.50)
        self.assertAlmostEqual(result.all_probabilities["2"], 0.50)


class ExactScoreTests(unittest.TestCase):
    def test_exact_score_consensus_does_not_inflate_the_top_score(self):
        distribution = {
            "2-1": 0.15,
            "1-0": 0.12,
            "1-1": 0.10,
            EXACT_SCORE_OTHER: 0.63,
        }
        predictions = [
            prediction("ParityAI", MarketFamily.EXACT_SCORE, dict(distribution)),
            prediction("Score League Enhanced", MarketFamily.EXACT_SCORE,
                       dict(distribution)),
        ]

        result = ConsensusEngine.compute_market(
            MarketKey(MarketFamily.EXACT_SCORE), predictions)

        self.assertEqual(result.status, ConsensusStatus.CONSENSUS_REACHED)
        self.assertEqual(result.top_selection, "2-1")
        # The top 3 sum to 0.37: normalising them would report ~0.405.
        self.assertAlmostEqual(result.consensus_probability, 0.15)
        self.assertAlmostEqual(sum(result.all_probabilities.values()), 1.0)

    def test_other_mass_is_never_selected(self):
        distribution = {"2-1": 0.15, EXACT_SCORE_OTHER: 0.85}
        predictions = [
            prediction("A", MarketFamily.EXACT_SCORE, dict(distribution)),
            prediction("B", MarketFamily.EXACT_SCORE, dict(distribution)),
        ]

        result = ConsensusEngine.compute_market(
            MarketKey(MarketFamily.EXACT_SCORE), predictions)

        self.assertEqual(result.status, ConsensusStatus.CONSENSUS_REACHED)
        self.assertEqual(result.top_selection, "2-1")

    def test_disjoint_score_lists_share_one_union_residual(self):
        predictions = [
            prediction("A", MarketFamily.EXACT_SCORE,
                       {"2-1": 0.20, EXACT_SCORE_OTHER: 0.80}),
            prediction("B", MarketFamily.EXACT_SCORE,
                       {"1-0": 0.20, EXACT_SCORE_OTHER: 0.80}),
        ]

        result = ConsensusEngine.compute_market(
            MarketKey(MarketFamily.EXACT_SCORE), predictions)

        self.assertEqual(result.status, ConsensusStatus.CONSENSUS_REACHED)
        # Each provider's own residual must not be added twice.
        self.assertAlmostEqual(result.all_probabilities["2-1"], 0.20)
        self.assertAlmostEqual(result.all_probabilities["1-0"], 0.20)
        self.assertAlmostEqual(result.all_probabilities[EXACT_SCORE_OTHER], 0.60)
        self.assertAlmostEqual(sum(result.all_probabilities.values()), 1.0)


class ProviderParsingTests(unittest.TestCase):
    def setUp(self):
        self.normalizer = Normalizer()

    def test_parity_double_chance_is_one_coherent_overlapping_row(self):
        data = {"prediction": {
            "result": {"doubleChance": {"1X": 0.72, "12": 0.81, "X2": 0.47}},
            "expectedGoals": {"home": 1.4, "away": 1.1},
        }}

        predictions = [item for item in self.normalizer.parse_parity_ai(data)
                       if item.family == MarketFamily.DOUBLE_CHANCE]

        self.assertEqual(len(predictions), 1)
        self.assertEqual(predictions[0].probabilities,
                         {"1X": 0.72, "12": 0.81, "X2": 0.47})

    def test_parity_exact_score_keeps_absolute_probabilities(self):
        data = {"prediction": {"correctScore": [
            {"score": "2:1", "probability": 0.15},
            {"score": "1:0", "probability": 0.10},
            {"score": "1:1", "probability": 0.08},
        ]}}

        predictions = [item for item in self.normalizer.parse_parity_ai(data)
                       if item.family == MarketFamily.EXACT_SCORE]

        self.assertEqual(len(predictions), 1)
        probabilities = predictions[0].probabilities
        self.assertAlmostEqual(probabilities["2-1"], 0.15)
        self.assertAlmostEqual(probabilities["1-0"], 0.10)
        self.assertAlmostEqual(probabilities["1-1"], 0.08)
        self.assertAlmostEqual(probabilities[EXACT_SCORE_OTHER], 0.67)
        self.assertAlmostEqual(sum(probabilities.values()), 1.0)

    def test_score_league_double_chance_is_not_halved(self):
        data = {"doubleChance": {"homeOrDraw": 0.72, "homeOrAway": 0.81,
                                 "drawOrAway": 0.47}}

        predictions = [item for item in
                       self.normalizer.parse_score_league_enhanced(data)
                       if item.family == MarketFamily.DOUBLE_CHANCE]

        self.assertEqual(len(predictions), 1)
        self.assertEqual(predictions[0].probabilities,
                         {"1X": 0.72, "12": 0.81, "X2": 0.47})

    def test_score_league_exact_score_is_not_renormalised(self):
        data = {"exactScore": {"top": [
            {"score": "2-1", "probability": 0.12},
            {"score": "1-0", "probability": 0.10},
        ]}}

        predictions = [item for item in
                       self.normalizer.parse_score_league_enhanced(data)
                       if item.family == MarketFamily.EXACT_SCORE]

        self.assertEqual(len(predictions), 1)
        probabilities = predictions[0].probabilities
        self.assertAlmostEqual(probabilities["2-1"], 0.12)
        self.assertAlmostEqual(probabilities["1-0"], 0.10)
        self.assertAlmostEqual(probabilities[EXACT_SCORE_OTHER], 0.78)


if __name__ == "__main__":
    unittest.main()
