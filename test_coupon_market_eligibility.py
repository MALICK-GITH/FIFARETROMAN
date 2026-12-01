import unittest

import fifa1
from tracking_service import market_key_for


class CouponMarketEligibilityTests(unittest.TestCase):
    def test_a_leg_without_a_real_quote_is_never_eligible(self):
        leg = {"family": "1X2", "selection": "home", "book_odds": None}
        self.assertFalse(fifa1.coupon_market_eligible(leg, "1X2", ""))
        self.assertFalse(fifa1.coupon_market_eligible(
            leg, "Auto", "Automatique (meilleure valeur)"))

    def test_an_unpriced_team_total_is_rejected_even_in_auto(self):
        leg = {"family": "Total équipe domicile", "selection": "over",
               "line": 1.5, "book_odds": None}
        self.assertFalse(fifa1.coupon_market_eligible(
            leg, "Auto", "Total individuel domicile"))

    def test_a_priced_leg_is_eligible(self):
        leg = {"family": "1X2", "selection": "home", "book_odds": 1.80}
        self.assertTrue(fifa1.coupon_market_eligible(leg, "1X2", ""))

    def test_jouables_still_enforces_its_minimum_price(self):
        low = {"family": "1X2", "selection": "home", "book_odds": 1.40}
        high = {"family": "1X2", "selection": "home", "book_odds": 1.50}
        self.assertFalse(fifa1.coupon_market_eligible(low, "Jouables ≥1.50", ""))
        self.assertTrue(fifa1.coupon_market_eligible(high, "Jouables ≥1.50", ""))

    def test_handicap_still_needs_its_line(self):
        without_line = {"family": "Handicap", "selection": "home",
                        "line": None, "book_odds": 1.90}
        with_line = {"family": "Handicap", "selection": "home",
                     "line": -1, "book_odds": 1.90}
        self.assertFalse(fifa1.coupon_market_eligible(
            without_line, "Auto", "Handicap"))
        self.assertTrue(fifa1.coupon_market_eligible(
            with_line, "Auto", "Handicap"))

    def test_parity_and_exact_score_are_accepted_on_model_price_only_when_chosen(self):
        parity = {"family": "Pair / impair", "selection": "even",
                  "book_odds": None, "fair_odds": 2.05}
        exact = {"family": "Score exact", "selection": "2-1",
                 "book_odds": None, "fair_odds": 8.5}
        self.assertTrue(fifa1.coupon_market_eligible(parity, "Pair / Impair", ""))
        self.assertTrue(fifa1.coupon_market_eligible(exact, "Score exact", ""))
        self.assertTrue(fifa1.coupon_market_eligible(
            parity, "Auto", "Pair / Impair"))
        # Hors choix explicite, l'exception ne s'applique pas : un coupon
        # automatique ne doit jamais glisser une jambe sans cote réelle.
        self.assertFalse(fifa1.coupon_market_eligible(
            parity, "Auto", "Automatique (meilleure valeur)"))
        self.assertFalse(fifa1.coupon_market_eligible(parity, "Jouables ≥1.50", ""))

    def test_the_model_exception_still_needs_a_model_price(self):
        leg = {"family": "Score exact", "selection": "2-1",
               "book_odds": None, "fair_odds": None}
        self.assertFalse(fifa1.coupon_market_eligible(leg, "Score exact", ""))

    def test_the_1x2_quote_matches_the_requested_side_and_family(self):
        match = {"O1": "Bayern", "O2": "Real", "E": [{"G": 1, "ME": [
            {"T": 1, "C": 1.50}, {"T": 2, "C": 3.20}, {"T": 3, "C": 6.00}]}]}
        self.assertEqual(fifa1._match_bookmaker_odds(match, "1X2", "home"), 1.50)
        self.assertEqual(fifa1._match_bookmaker_odds(match, "1X2", "draw"), 3.20)
        self.assertEqual(fifa1._match_bookmaker_odds(match, "1X2", "away"), 6.00)
        self.assertEqual(fifa1._match_bookmaker_odds(
            match, "Vainqueur 1X2", "Real"), 6.00)


class CouponCodeReadyTests(unittest.TestCase):
    def test_model_only_markets_are_never_kept_outside_pes(self):
        for family, selection, line in (
            ("Pair / impair", "even", None),
            ("Score exact", "2-1", 2.004),
        ):
            with self.subTest(family=family):
                self.assertFalse(fifa1.coupon_code_ready(
                    {"family": family, "selection": selection, "line": line,
                     "book_odds": 2.0}, selection, 2.0, "Auto"))
                self.assertFalse(fifa1.coupon_code_ready(
                    {"family": family, "selection": selection, "line": line,
                     "book_odds": 2.0}, selection, 2.0, family))

    def test_convertible_fifa_market_is_kept(self):
        self.assertTrue(fifa1.coupon_code_ready(
            {"family": "Total de buts", "selection": "over", "line": 2.5,
             "book_odds": 1.72}, "over", 1.72, "Auto"))

    def test_a_leg_without_a_price_is_never_kept(self):
        self.assertFalse(fifa1.coupon_code_ready(
            {"family": "1X2", "selection": "home", "book_odds": None},
            "home", None, "1X2"))


class TrackingMarketKeyTests(unittest.TestCase):
    def test_team_total_labels_keep_their_own_side(self):
        for family in ("Total équipe domicile", "total equipe domicile",
                       "Total individuel domicile", "Team total home",
                       "team_total_home"):
            with self.subTest(family=family):
                self.assertEqual(market_key_for(family, "over"), "tt_home")

        for family in ("Total équipe extérieur", "Total équipe exterieur",
                       "Total individuel extérieur", "Team total away",
                       "team_total_away"):
            with self.subTest(family=family):
                self.assertEqual(market_key_for(family, "over"), "tt_away")

    def test_a_generic_team_total_is_not_settled_as_a_full_match_total(self):
        # Sans côté, le libellé ne permet pas de savoir à quelle équipe
        # comparer la ligne : il n'est pas assimilé au total du match.
        self.assertEqual(market_key_for("Total individuel", "over"), "total")
        self.assertEqual(market_key_for("Total de buts", "over"), "total")


if __name__ == "__main__":
    unittest.main()
