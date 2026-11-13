"""Tests du client Pitch Oracle : bornes de jeu, jointure des cotes, ligues.

Aucun appel réseau : le transport est simulé et le relais de cotes est remplacé
par un tableau de prix connu. Ce qui est vérifié ici est la règle de calcul, pas
la disponibilité du service.
"""

import unittest
from unittest import mock

import pitch_oracle
import relay_odds


TOTAL_LINES = {"expected": 14.5, "lines": [
    {"line": 0.5, "over": 0.9978, "under": 0.0022},
    {"line": 2.5, "over": 0.9718, "under": 0.0282},
    {"line": 10.5, "over": 0.9, "under": 0.1},
    {"line": 11.5, "over": 0.86, "under": 0.14},
    {"line": 12.5, "over": 0.7889, "under": 0.2111},
    {"line": 13.5, "over": 0.6903, "under": 0.3097},
    {"line": 14.5, "over": 0.5464, "under": 0.4536},
    {"line": 15.5, "over": 0.3991, "under": 0.6009},
    {"line": 16.5, "over": 0.2265, "under": 0.7735},
    {"line": 17.5, "over": 0.1052, "under": 0.8948},
    {"line": 21.5, "over": 0.016, "under": 0.984},
    {"line": 25.5, "over": 0.0002, "under": 0.9998},
]}

# Table d'une ligue peu marquante, pour vérifier que les lignes suivent bien le
# total attendu au lieu de remonter mécaniquement la table publiée.
LOW_SCORING_TOTAL = {"expected": 2.5, "lines": [
    {"line": 0.5, "over": 0.94, "under": 0.06},
    {"line": 1.5, "over": 0.72, "under": 0.28},
    {"line": 2.5, "over": 0.51, "under": 0.49},
    {"line": 3.5, "over": 0.31, "under": 0.69},
    {"line": 4.5, "over": 0.17, "under": 0.83},
    {"line": 5.5, "over": 0.08, "under": 0.92},
]}

# Prix réellement détachés par le relais pour un même match, par ligne et par côté.
PRICES = {
    (12.5, "plus"): 1.675, (12.5, "moins"): 2.21,
    (13.5, "plus"): 1.54, (13.5, "moins"): 2.49,
    (14.5, "plus"): 2.16, (14.5, "moins"): 1.72,
    (15.5, "plus"): 2.93, (15.5, "moins"): 1.44,
    (16.5, "plus"): 4.22,
}


def fake_resolve(match, family, selection, line=None):
    price = PRICES.get((float(line) if line is not None else None, selection))
    if price is None:
        return {"status": "quote_not_found", "odds": None, "candidates": []}
    return {"status": "matched", "odds": price,
            "indicator": f"G17/T{9 if selection == 'plus' else 10}/P{float(line):+g}"}


class TradeableLinesTests(unittest.TestCase):
    def test_only_the_undecided_band_keeps_a_place_in_the_coupon(self):
        rows = pitch_oracle.tradeable_lines(TOTAL_LINES)
        self.assertEqual([row["line"] for row in rows], [14.5, 13.5, 15.5, 12.5])

    def test_the_band_is_anchored_on_the_expected_total_not_on_the_table_order(self):
        rows = pitch_oracle.tradeable_lines(LOW_SCORING_TOTAL, limit=3)
        # La table publiée commencerait à 1,5 ; le total attendu replace 2,5 en tête.
        self.assertEqual([row["line"] for row in rows], [2.5, 1.5, 3.5])

    def test_a_line_inside_the_band_but_far_from_the_expected_total_is_not_shown(self):
        shifted = dict(TOTAL_LINES, expected=16.5)
        rows = pitch_oracle.tradeable_lines(shifted, limit=1)
        self.assertEqual([row["line"] for row in rows], [16.5])

    def test_the_publication_limit_and_the_distance_are_both_respected(self):
        self.assertEqual(len(pitch_oracle.tradeable_lines(TOTAL_LINES, limit=2)), 2)
        self.assertEqual(pitch_oracle.tradeable_lines({}), [])
        self.assertEqual(pitch_oracle.tradeable_lines({"lines": [{"line": 3.5}]}), [])

    def test_an_answer_without_expected_total_still_sorts_by_the_published_order(self):
        without_expected = {"lines": TOTAL_LINES["lines"]}
        rows = pitch_oracle.tradeable_lines(without_expected, limit=2)
        self.assertEqual([row["line"] for row in rows], [12.5, 13.5])


class TotalEdgesTests(unittest.TestCase):
    def setUp(self):
        self.original = relay_odds.resolve_market_quote
        pitch_oracle.resolve_market_quote = fake_resolve

    def tearDown(self):
        pitch_oracle.resolve_market_quote = self.original

    def test_only_priced_lines_are_returned_and_arithmetic_is_the_published_one(self):
        rows = pitch_oracle.total_edges({"I": 1}, TOTAL_LINES["lines"])
        self.assertTrue(rows)
        for row in rows:
            price, probability = row["book_odds"], row["probability"]
            self.assertAlmostEqual(row["edge"], probability - 1 / price, places=4)
            self.assertAlmostEqual(row["value"], price * probability - 1, places=4)
            self.assertAlmostEqual(row["fair_odds"], 1 / probability, places=3)
            self.assertIn("G17/", row["indicator"])

    def test_the_best_value_is_first_and_the_list_stays_bounded(self):
        rows = pitch_oracle.total_edges({"I": 1}, TOTAL_LINES["lines"])
        self.assertEqual(rows[0]["line"], 12.5)
        self.assertEqual(rows[0]["side"], "over")
        self.assertEqual(rows[0]["label"], "Plus de 12,5 buts".replace("12,5", "12.5"))
        self.assertTrue(all(a["value"] >= b["value"] for a, b in zip(rows, rows[1:])))
        self.assertLessEqual(len(rows), 12)

    def test_a_line_the_bookmaker_does_not_offer_is_not_an_opportunity(self):
        rows = pitch_oracle.total_edges({"I": 1}, [{"line": 19.5, "over": 0.5, "under": 0.5}])
        self.assertEqual(rows, [])

    def test_an_unpriced_answer_never_reaches_the_interface(self):
        rows = pitch_oracle.total_edges({"I": 1}, [{"line": 3.5, "over": None, "under": None}])
        self.assertEqual(rows, [])


class OddsPayloadTests(unittest.TestCase):
    MATCH = {"O1": "Arsenal", "O2": "Chelsea", "E": [
        {"G": 1, "ME": [{"G": 1, "T": 1, "C": 2.05}, {"G": 1, "T": 2, "C": 8.58},
                        {"G": 1, "T": 3, "C": 2.11}]},
        {"G": 17, "ME": [{"G": 17, "T": 9, "P": 13.5, "C": 1.54},
                         {"G": 17, "T": 10, "P": 13.5, "C": 2.49}]},
    ]}

    def test_the_three_one_x_two_prices_are_sent_in_the_shape_the_service_reads(self):
        self.assertEqual(pitch_oracle.one_x_two_odds(self.MATCH),
                         {"1": 2.05, "2": 2.11, "X": 8.58})

    def test_an_incomplete_one_x_two_is_not_silently_padded(self):
        partial = {"O1": "A", "O2": "B", "E": [
            {"G": 1, "ME": [{"G": 1, "T": 1, "C": 2.05}, {"G": 1, "T": 3, "C": 2.11}]}]}
        self.assertEqual(pitch_oracle.one_x_two_odds(partial), {})

    def test_total_prices_are_not_sent_because_lines_are_chosen_after_the_answer(self):
        # Le service accepte bien over_under (vérifié le 2026-11-12), mais les
        # lignes affichées sont retenues après sa réponse : les envoyer
        # demanderait de connaître la sélection avant de poser la question.
        payload = pitch_oracle.odds_payload(self.MATCH)
        self.assertIn("1x2", payload)
        self.assertNotIn("total", payload)
        # Aucun score exact n'est détaché dans ce relais : rien n'est inventé.
        self.assertNotIn("exact_scores", payload)

    def test_a_price_outside_the_service_bounds_never_reaches_the_request(self):
        # Une seule cote hors bornes fait répondre 400 sur toute la requête :
        # le fournisseur disparaîtrait de l'analyse pour une valeur aberrante.
        out_of_bounds = {"O1": "A", "O2": "B", "E": [
            {"G": 1, "ME": [{"G": 1, "T": 1, "C": 10000}, {"G": 1, "T": 2, "C": 8.58},
                            {"G": 1, "T": 3, "C": 2.11}]}]}
        self.assertEqual(pitch_oracle.one_x_two_odds(out_of_bounds), {})
        dropped = {"E": [{"G": 76, "ME": [{"G": 76, "P": "2-1", "C": 12000}]}]}
        self.assertEqual(pitch_oracle.exact_score_odds(dropped), {})
        kept = {"E": [{"G": 76, "ME": [{"G": 76, "P": "2-1", "C": 8.5}]}]}
        self.assertEqual(pitch_oracle.exact_score_odds(kept), {"2-1": 8.5})


class DescribeTests(unittest.TestCase):
    ANSWER = {"status": "ok", "family": "cycle10", "model_version": "20261103",
              "home_team": "A", "away_team": "B",
              "history": {"home_matches": 10, "away_matches": 10},
              "markets": {
                  "1x2": {"available": True, "reliable": True, "source": "model", "pick": "2",
                          "probs": {"1": 0.4115, "2": 0.523, "X": 0.0655},
                          "picks": {"2": {"odd": 2.11, "edge": 0.05, "value": 0.1,
                                          "implied_prob": 0.4739}}},
                  "total": TOTAL_LINES,
                  "odd_even": {"available": True, "reliable": False, "source": "model",
                               "pick": "impair", "probs": {"pair": 0.4508, "impair": 0.5492}},
                  "exact_score": {"available": True, "reliable": False, "source": "model",
                                  "method": "poisson_regression",
                                  "top5": [{"score": "2:1", "prob": 0.0745}]},
              }}

    def setUp(self):
        self.original = relay_odds.resolve_market_quote
        pitch_oracle.resolve_market_quote = fake_resolve

    def tearDown(self):
        pitch_oracle.resolve_market_quote = self.original

    def test_every_market_the_service_answers_is_kept_with_its_own_verdict(self):
        block = pitch_oracle.describe(self.ANSWER, {"I": 1})
        self.assertEqual(sorted(block["markets"]),
                         ["1x2", "exact_score", "odd_even", "total"])
        self.assertTrue(block["markets"]["1x2"]["reliable"])
        # Un marché que le service ne garantit pas reste visible, jamais masqué.
        self.assertFalse(block["markets"]["odd_even"]["reliable"])
        self.assertEqual(block["markets"]["exact_score"]["top_scores"][0]["score"], "2:1")

    def test_the_price_the_service_itself_scored_is_passed_through(self):
        edge = pitch_oracle.describe(self.ANSWER)["markets"]["1x2"]["edges"][0]
        self.assertEqual(edge["side"], "away")
        self.assertEqual(edge["book_odds"], 2.11)
        self.assertEqual(edge["edge"], 0.05)

    def test_the_total_table_keeps_every_line_and_marks_only_the_playable_ones(self):
        block = pitch_oracle.describe(self.ANSWER, {"I": 1})["markets"]["total"]
        self.assertEqual(len(block["lines"]), len(TOTAL_LINES["lines"]))
        self.assertEqual([row["line"] for row in block["playable"]], [14.5, 13.5, 15.5, 12.5])
        self.assertTrue(block["edges"])
        self.assertEqual(block["best"], block["edges"][0])

    def test_a_response_without_markets_produces_an_empty_block_and_no_crash(self):
        self.assertEqual(pitch_oracle.describe({})["markets"], {})
        self.assertEqual(pitch_oracle.describe(None)["markets"], {})


class TransportTests(unittest.TestCase):
    """Le cache et la tolérance aux pannes sont la raison d'être du client."""

    class FakeResponse:
        def __init__(self, payload, ok=True, status_code=200):
            self._payload = payload
            self.ok = ok
            self.status_code = status_code

        def json(self):
            return self._payload

    class FakeRequests:
        """Remplace le module `requests` : seul le vrai `_request` sait cacher."""

        def __init__(self, payload, ok=True, status_code=200):
            self.payload = payload
            self.ok = ok
            self.status_code = status_code
            self.calls = []

        def get(self, url, params=None, timeout=None):
            self.calls.append(("GET", url, params))
            return TransportTests.FakeResponse(self.payload, self.ok, self.status_code)

        def post(self, url, json=None, timeout=None):
            self.calls.append(("POST", url, json))
            return TransportTests.FakeResponse(self.payload, self.ok, self.status_code)

    def setUp(self):
        self.calls = []
        self.original = pitch_oracle._request
        self.original_requests = pitch_oracle.requests
        self.original_cache = dict(pitch_oracle._CACHE)
        pitch_oracle._CACHE.clear()

    def tearDown(self):
        pitch_oracle._request = self.original
        pitch_oracle.requests = self.original_requests
        pitch_oracle._CACHE.clear()
        pitch_oracle._CACHE.update(self.original_cache)

    def test_health_never_raises_and_returns_none_on_a_dead_service(self):
        def boom(*args, **kwargs):
            raise RuntimeError("502")
        pitch_oracle._request = boom
        self.assertIsNone(pitch_oracle.health())
        self.assertEqual(pitch_oracle.leagues(), [])
        self.assertEqual(pitch_oracle.metrics(), {})
        self.assertIsNone(pitch_oracle.predict("Ligue", "A", "B"))

    def test_predict_or_raise_keeps_the_reason_visible_for_the_interface(self):
        def unavailable(*args, **kwargs):
            raise RuntimeError("Ligue inconnue (404) : league not trained")
        pitch_oracle._request = unavailable
        with self.assertRaises(RuntimeError) as caught:
            pitch_oracle.predict_or_raise("Ligue", "A", "B")
        self.assertIn("404", str(caught.exception))

    def test_a_fixture_without_teams_is_refused_before_any_request(self):
        pitch_oracle._request = lambda *a, **k: self.fail("une requête a été envoyée")
        with self.assertRaises(RuntimeError):
            pitch_oracle.predict_or_raise("Ligue", "", "B")

    def test_the_same_fixture_is_answered_once_from_the_cache(self):
        fake = self.FakeRequests({"status": "ok"})
        pitch_oracle.requests = fake
        pitch_oracle.predict("Ligue", "A", "B")
        pitch_oracle.predict("Ligue", "A", "B")
        self.assertEqual(len(fake.calls), 1)
        pitch_oracle.predict("Ligue", "A", "C")
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(fake.calls[0][0], "POST")

    def test_the_real_priced_request_is_the_one_sent_to_the_service(self):
        fake = self.FakeRequests({"status": "ok"})
        pitch_oracle.requests = fake
        pitch_oracle.predict_or_raise("Ligue", "A", "B", {"1x2": {"1": 2.05}})
        self.assertEqual(fake.calls[0][2], {
            "league": "Ligue", "home_team": "A", "away_team": "B",
            "odds": {"1x2": {"1": 2.05}}})

    def test_a_refusal_from_the_service_is_not_cached_as_an_answer(self):
        pitch_oracle.requests = self.FakeRequests(
            {"error": "league not trained"}, ok=False, status_code=404)
        with self.assertRaises(RuntimeError):
            pitch_oracle.predict_or_raise("Ligue Inconnue", "A", "B")
        self.assertEqual(pitch_oracle._CACHE, {})


class LeagueCatalogTests(unittest.TestCase):
    """Le plan de ligue se lit dans un catalogue fourni, sans appel réseau."""

    def setUp(self):
        import league_model_map
        self.map = league_model_map

    def plan(self, feed, labels, canonical):
        catalogs = {"Pitch Oracle": {self.map._key(name): name for name in labels}}
        with mock.patch.object(self.map, "_catalogs", return_value=(catalogs, set())), \
                mock.patch.object(self.map, "canonical_league", return_value=canonical):
            return self.map.league_plan(feed)

    def test_only_a_league_the_service_can_answer_is_declared_known(self):
        self.assertTrue(self.plan("FC 24. 4x4. Championnat d'Angleterre",
                                  ["FC 24. 4x4. England Championship"],
                                  "FC 24. 4x4. England Championship")["known"])
        self.assertFalse(self.plan("FIFA18. Penalty", ["FC 26. Spain Championship"],
                                   "FIFA18. Penalty")["known"])

    def test_a_french_feed_label_is_translated_back_for_the_service(self):
        plan = self.plan("FC 25. Championnat d'Italie",
                         ["FC 25. Italy Championship"], "FC 25. Italy Championship")
        self.assertEqual(plan["providers"].get("Pitch Oracle"),
                         "FC 25. Italy Championship")
        self.assertTrue(plan["known"])

    def test_a_league_outside_the_catalog_is_declared_unknown_not_guessed(self):
        plan = self.plan("Championnat d'Angleterre D9", ["FC 26. Spain Championship"],
                         "Championnat d'Angleterre D9")
        self.assertIsNone(plan.get("providers", {}).get("Pitch Oracle"))


class PitchLabelCatalogTests(unittest.TestCase):
    """Un même championnat peut être publié sous plusieurs libellés.

    Les deux entrées gardent des modèles distincts : il faut donc toutes les
    conserver jusqu'au choix par marché, au lieu de s'arrêter au premier libellé
    trouvé dans le catalogue.
    """

    def setUp(self):
        import league_model_map
        self.map = league_model_map

    def catalog(self, *names):
        return {self.map._key(name): name for name in names}

    def test_the_french_label_and_its_translation_are_both_kept(self):
        catalog = self.catalog("FC 26. Championnat d'Espagne", "FC 26. Spain Championship")
        self.assertEqual(self.map._published_labels("FC 26. Championnat d'Espagne", catalog),
                         ["FC 26. Championnat d'Espagne", "FC 26. Spain Championship"])

    def test_ligue_europa_resolves_to_the_published_europe_league(self):
        catalog = self.catalog("FC 26. Europe League")
        self.assertEqual(self.map._published_labels("FC 26. Ligue Europa", catalog),
                         ["FC 26. Europe League"])

    def test_a_translated_only_league_is_still_reachable(self):
        catalog = self.catalog("FC 25. Italy Championship")
        self.assertEqual(self.map._published_labels("FC 25. Championnat d'Italie", catalog),
                         ["FC 25. Italy Championship"])

    def test_league_plan_publishes_every_pitch_label(self):
        catalogs = {"Pitch Oracle": self.catalog(
            "FC 26. Championnat d'Espagne", "FC 26. Spain Championship")}
        with mock.patch.object(self.map, "_catalogs", return_value=(catalogs, set())), \
                mock.patch.object(self.map, "canonical_league",
                                  return_value="FC 26. Spain Championship"):
            plan = self.map.league_plan("FC 26. Championnat d'Espagne")
        self.assertEqual(plan["pitch_labels"],
                         ["FC 26. Championnat d'Espagne", "FC 26. Spain Championship"])
        self.assertEqual(plan["providers"]["Pitch Oracle"],
                         "FC 26. Championnat d'Espagne")


if __name__ == "__main__":
    unittest.main()
