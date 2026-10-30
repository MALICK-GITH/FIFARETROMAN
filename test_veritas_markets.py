"""Tests des règles de marché VERITAS.

Fixtures contrôlées, scores fictifs et explicitement identifiés comme tels
(scénarios d'atelier, aucun résultat sportif réel).
"""

import unittest

from veritas.markets import (
    HALF_LOST,
    HALF_WON,
    LOST,
    VOID,
    WON,
    MarketRuleError,
    normalise_side,
    settle_1x2,
    settle_asian_handicap,
    settle_btts,
    settle_double_chance,
    settle_european_handicap,
    settle_exact_score,
    settle_market,
    settle_parity,
    settle_team_total,
    settle_total,
)


class Test1X2(unittest.TestCase):
    def test_home_win(self):
        self.assertEqual(settle_1x2("HOME", 2, 1).status, WON)

    def test_home_lost(self):
        self.assertEqual(settle_1x2("HOME", 1, 2).status, LOST)

    def test_away_win(self):
        self.assertEqual(settle_1x2("AWAY", 1, 3).status, WON)

    def test_draw(self):
        self.assertEqual(settle_1x2("DRAW", 1, 1).status, WON)
        self.assertEqual(settle_1x2("X", 0, 0).status, WON)

    def test_unknown_selection_rejected(self):
        with self.assertRaises(MarketRuleError):
            settle_1x2("HOME", None, 1)


class TestDoubleChance(unittest.TestCase):
    def test_1x_on_draw(self):
        self.assertEqual(settle_double_chance("1X", 1, 1).status, WON)

    def test_1x_on_away_win(self):
        self.assertEqual(settle_double_chance("1X", 0, 2).status, LOST)

    def test_12_on_draw(self):
        self.assertEqual(settle_double_chance("12", 2, 2).status, LOST)

    def test_x2_on_draw_and_away(self):
        self.assertEqual(settle_double_chance("X2", 0, 0).status, WON)
        self.assertEqual(settle_double_chance("X2", 0, 1).status, WON)


class TestTotal(unittest.TestCase):
    def test_over(self):
        self.assertEqual(settle_total("OVER", 2.5, 2, 1).status, WON)
        self.assertEqual(settle_total("OVER", 2.5, 1, 0).status, LOST)

    def test_under(self):
        self.assertEqual(settle_total("UNDER", 2.5, 1, 0).status, WON)
        self.assertEqual(settle_total("UNDER", 2.5, 2, 2).status, LOST)

    def test_integer_line_push(self):
        self.assertEqual(settle_total("OVER", 3.0, 2, 1).status, VOID)
        self.assertEqual(settle_total("UNDER", 3.0, 1, 2).status, VOID)

    def test_quarter_line_half_won(self):
        self.assertEqual(settle_total("OVER", 2.75, 2, 1).status, HALF_WON)

    def test_quarter_line_half_lost(self):
        self.assertEqual(settle_total("OVER", 3.25, 2, 1).status, HALF_LOST)

    def test_missing_line_never_loses(self):
        with self.assertRaises(MarketRuleError):
            settle_total("OVER", None, 1, 1)

    def test_bad_line_rejected(self):
        with self.assertRaises(MarketRuleError):
            settle_total("OVER", 2.6, 1, 1)


class TestTeamTotal(unittest.TestCase):
    def test_home_team_total(self):
        self.assertEqual(settle_team_total("OVER", 1.5, 2).status, WON)
        self.assertEqual(settle_team_total("UNDER", 1.5, 2).status, LOST)


class TestParity(unittest.TestCase):
    def test_pair(self):
        self.assertEqual(settle_parity("PAIR", 1, 1).status, WON)
        self.assertEqual(settle_parity("PAIR", 2, 1).status, LOST)

    def test_impair(self):
        self.assertEqual(settle_parity("IMPAIR", 2, 1).status, WON)


class TestBtts(unittest.TestCase):
    def test_yes(self):
        self.assertEqual(settle_btts("YES", 1, 2).status, WON)
        self.assertEqual(settle_btts("YES", 0, 2).status, LOST)

    def test_no(self):
        self.assertEqual(settle_btts("NO", 3, 0).status, WON)
        self.assertEqual(settle_btts("NO", 1, 1).status, LOST)


class TestExactScore(unittest.TestCase):
    def test_won(self):
        self.assertEqual(settle_exact_score("2-1", 2, 1).status, WON)
        self.assertEqual(settle_exact_score("2:1", 2, 1).status, WON)

    def test_lost(self):
        self.assertEqual(settle_exact_score("2-1", 1, 2).status, LOST)

    def test_unreadable(self):
        with self.assertRaises(MarketRuleError):
            settle_exact_score("deux un", 2, 1)


class TestEuropeanHandicap(unittest.TestCase):
    def test_home_gives_one_and_a_half(self):
        self.assertEqual(settle_european_handicap("HOME", 1.5, 2, 0).status, WON)
        self.assertEqual(settle_european_handicap("HOME", -1.5, 2, 1).status, LOST)

    def test_away_receives(self):
        self.assertEqual(settle_european_handicap("AWAY", 1.5, 2, 1).status, WON)

    def test_integer_line_push(self):
        self.assertEqual(settle_european_handicap("HOME", 1.0, 2, 1).status, WON)
        self.assertEqual(settle_european_handicap("HOME", 1.0, 1, 2).status, VOID)

    def test_quarter_line_not_european(self):
        with self.assertRaises(MarketRuleError):
            settle_european_handicap("HOME", 0.25, 1, 1)


class TestAsianHandicap(unittest.TestCase):
    def test_whole_line(self):
        self.assertEqual(settle_asian_handicap("HOME", 1.0, 2, 1).status, WON)
        self.assertEqual(settle_asian_handicap("HOME", 1.0, 2, 0).status, WON)
        self.assertEqual(settle_asian_handicap("HOME", 1.0, 1, 2).status, VOID)

    def test_half_line(self):
        self.assertEqual(settle_asian_handicap("HOME", 0.5, 2, 1).status, WON)
        self.assertEqual(settle_asian_handicap("HOME", 0.5, 0, 0).status, WON)
        self.assertEqual(settle_asian_handicap("HOME", 0.5, 0, 1).status, LOST)

    def test_quarter_minus_quarter_on_draw(self):
        self.assertEqual(settle_asian_handicap("HOME", -0.25, 1, 1).status, HALF_LOST)

    def test_quarter_plus_quarter_on_draw(self):
        self.assertEqual(settle_asian_handicap("HOME", 0.25, 1, 1).status, HALF_WON)

    def test_quarter_minus_three_quarters_best_case(self):
        self.assertEqual(settle_asian_handicap("HOME", -0.75, 2, 1).status, HALF_WON)

    def test_quarter_minus_three_quarters_worst_case(self):
        self.assertEqual(settle_asian_handicap("HOME", -0.75, 0, 0).status, LOST)

    def test_away_quarter(self):
        self.assertEqual(settle_asian_handicap("AWAY", -0.25, 1, 1).status, HALF_LOST)
        self.assertEqual(settle_asian_handicap("AWAY", -0.25, 0, 1).status, WON)

    def test_quarter_line_is_accepted_here(self):
        self.assertEqual(settle_asian_handicap("HOME", 0.25, 2, 1).status, WON)


class TestDispatcher(unittest.TestCase):
    def test_routes_known_markets(self):
        self.assertEqual(settle_market("1x2", "HOME", None, 2, 0).status, WON)
        self.assertEqual(settle_market("total", "OVER", 2.5, 2, 1).status, WON)
        self.assertEqual(settle_market("handicap", "HOME", 1.5, 2, 0).status, WON)
        self.assertEqual(settle_market("cs", "1-0", None, 1, 0).status, WON)
        self.assertEqual(settle_market("tt_home", "OVER", 1.5, 2, 0).status, WON)
        self.assertEqual(settle_market("tt_away", "UNDER", 1.5, 2, 0).status, WON)

    def test_unknown_market_raises(self):
        with self.assertRaises(MarketRuleError):
            settle_market("corners", "OVER", 9.5, 1, 1)

    def test_rule_version_is_reported(self):
        self.assertEqual(settle_market("1x2", "HOME", None, 1, 0).rule_version, "1x2-v1")
        self.assertEqual(settle_market("handicap", "HOME", 0.25, 1, 0).rule_version, "ah-v1")


class TestInputHardening(unittest.TestCase):
    def test_none_score_raises(self):
        with self.assertRaises(MarketRuleError):
            settle_1x2("HOME", None, 1)

    def test_negative_score_raises(self):
        with self.assertRaises(MarketRuleError):
            settle_total("OVER", 2.5, -1, 1)

    def test_string_score_raises(self):
        with self.assertRaises(MarketRuleError):
            settle_parity("PAIR", "2", 1)

    def test_side_normalisation(self):
        self.assertEqual(normalise_side("1"), "HOME")
        self.assertEqual(normalise_side("Plus"), "OVER")
        self.assertEqual(normalise_side("extérieur"), "AWAY")
        self.assertEqual(settle_1x2("1", 3, 0).status, WON)


if __name__ == "__main__":
    unittest.main()
