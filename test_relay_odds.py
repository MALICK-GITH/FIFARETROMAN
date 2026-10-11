import unittest

from relay_odds import handicap_quotes, resolve_btts_quote, resolve_handicap_quote


class RelayHandicapOddsTests(unittest.TestCase):
    def setUp(self):
        self.match = {
            "O1": "Eintracht", "O2": "Lille OSC",
            "E": [
                {"G": 2, "T": 7, "P": 1.5, "C": 1.544, "CV": "1.544"},
                {"G": 2, "T": 8, "P": -1.5, "C": 2.4, "CV": "2.4"},
            ],
            "AE": [{"G": 2, "ME": [
                {"G": 2, "T": 7, "P": 1.5, "C": 1.544, "CE": 1},
                {"G": 2, "T": 7, "P": 2.5, "C": 1.32},
                {"G": 2, "T": 8, "P": -1.5, "C": 2.4, "CE": 1},
            ]}],
        }

    def test_home_side_uses_g2_t7_and_exact_line(self):
        quote = resolve_handicap_quote(self.match, "home", 1.5)
        self.assertEqual(quote["status"], "matched")
        self.assertEqual(quote["indicator"], "G2/T7/P+1.5")
        self.assertEqual(quote["odds"], 1.544)

    def test_team_name_resolves_to_home_and_candidates_are_deduplicated(self):
        quotes = handicap_quotes(self.match, "Eintracht")
        self.assertEqual([(q["line"], q["odds"]) for q in quotes], [(1.5, 1.544), (2.5, 1.32)])

    def test_away_side_uses_g2_t8(self):
        quote = resolve_handicap_quote(self.match, "Lille OSC", -1.5)
        self.assertEqual(quote["status"], "matched")
        self.assertEqual(quote["indicator"], "G2/T8/P-1.5")
        self.assertEqual(quote["odds"], 2.4)

    def test_missing_line_is_never_guessed(self):
        quote = resolve_handicap_quote(self.match, "Eintracht")
        self.assertEqual(quote["status"], "line_required")
        self.assertIsNone(quote["odds"])
        self.assertEqual(len(quote["candidates"]), 2)

    def test_unavailable_line_is_explicit(self):
        quote = resolve_handicap_quote(self.match, "home", 3.5)
        self.assertEqual(quote["status"], "quote_not_found")
        self.assertIsNone(quote["odds"])


class RelayBttsOddsTests(unittest.TestCase):
    def setUp(self):
        self.match = {
            "E": [{"G": 19, "T": 180, "C": 1.384},
                  {"G": 19, "T": 181, "C": 2.925}],
            "AE": [{"G": 19, "ME": [
                {"G": 19, "T": 180, "C": 1.384},
                {"G": 19, "T": 181, "C": 2.925},
            ]}],
        }

    def test_yes_uses_relay_price_and_indicator(self):
        quote = resolve_btts_quote(self.match, "yes")
        self.assertEqual(quote["status"], "matched")
        self.assertEqual(quote["indicator"], "G19/T180")
        self.assertEqual(quote["odds"], 1.384)

    def test_no_uses_relay_price_and_indicator(self):
        quote = resolve_btts_quote(self.match, "Non")
        self.assertEqual(quote["indicator"], "G19/T181")
        self.assertEqual(quote["odds"], 2.925)

    def test_missing_btts_price_is_explicit(self):
        quote = resolve_btts_quote({}, "Oui")
        self.assertEqual(quote["status"], "quote_not_found")
        self.assertIsNone(quote["odds"])


if __name__ == "__main__":
    unittest.main()
