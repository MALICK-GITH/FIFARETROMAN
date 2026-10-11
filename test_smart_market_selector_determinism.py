import unittest

from smart_market_selector import SmartMarketSelector


class SmartMarketSelectorTests(unittest.TestCase):
    def setUp(self):
        self.markets = [
            {"family": "1X2", "status": "CONSENSUS_REACHED", "top_selection": "home",
             "consensus_probability": 0.58, "contributing_providers": ["a", "b"],
             "is_value_bet": False, "disagreement_std": 0.03, "effective_sample_size": 2.0},
            {"family": "BTTS", "status": "CONSENSUS_REACHED", "top_selection": "yes",
             "consensus_probability": 0.68, "contributing_providers": ["a", "b", "c"],
             "is_value_bet": True, "disagreement_std": 0.01, "effective_sample_size": 2.5},
            {"family": "SCORE", "status": "NO_CONSENSUS", "consensus_probability": 0.99},
        ]

    def test_default_is_repeatable_and_selects_highest_score(self):
        selector = SmartMarketSelector()
        first = selector.select_market(self.markets)
        for _ in range(10):
            self.assertEqual(selector.select_market(self.markets), first)
        self.assertEqual(first["selected_market"]["family"], "BTTS")
        self.assertEqual(first["selection_mode"], "best")

    def test_no_consensus_never_becomes_a_selection(self):
        result = SmartMarketSelector().select_market([self.markets[-1]])
        self.assertIsNone(result)

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            SmartMarketSelector("weighted-ish")


if __name__ == "__main__":
    unittest.main()
