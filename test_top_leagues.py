"""Tests hors réseau du flux « grandes ligues » (top_leagues)."""

import unittest
from unittest import mock

import top_leagues


def _game(**overrides):
    game = {
        "CI": 385744564,
        "S": 1795264200,
        "O1": "Manchester City",
        "O2": "Fulham",
        "O1E": "Manchester City",
        "O2E": "Fulham",
        "O1I": 1994,
        "O2I": 1986,
        "O1IMG": ["57060f6368da70fbdfff37cb4b0280a5.png"],
        "O2IMG": ["1976.png"],
        "LI": 88637,
        "L": "Angleterre. Premier League",
        "LE": "England. Premier League",
    }
    game.update(overrides)
    return game


class NormaliseTest(unittest.TestCase):
    def test_ci_devient_identifiant_et_aucune_cote(self):
        match = top_leagues.normalise(_game(), 88637, {"L": "Angleterre. Premier League",
                                                       "LE": "England. Premier League"})
        self.assertEqual(match["I"], 385744564)
        self.assertEqual(match["S"], 1795264200)
        self.assertEqual(match["O1"], "Manchester City")
        self.assertEqual(match["O1IMG"], "57060f6368da70fbdfff37cb4b0280a5.png")
        self.assertEqual(match["E"], {})
        self.assertEqual(match["AE"], [])
        self.assertEqual(match["SC"], {})
        self.assertTrue(match["REAL"])
        self.assertEqual(match["kind"], 3)

    def test_sans_horaire_ou_equipe_le_match_est_ecarte(self):
        self.assertIsNone(top_leagues.normalise(_game(S=None), 88637, {}))
        self.assertIsNone(top_leagues.normalise(_game(O2=""), 88637, {}))
        self.assertIsNone(top_leagues.normalise("pas un match", 88637, {}))

    def test_catalogue_fournit_le_nom_localise(self):
        match = top_leagues.normalise(
            _game(L="ignored", LE="ignored"),
            88637, {"L": "Angleterre. Premier League", "LE": "England. Premier League"})
        self.assertEqual(match["L"], "Angleterre. Premier League")
        self.assertEqual(match["LE"], "England. Premier League")

    def test_apostrophe_accent_grave_devient_apostrophe(self):
        match = top_leagues.normalise(_game(), 127759, {"L": "Coupe d`Italie"})
        self.assertEqual(match["L"], "Coupe d’Italie")


class FixtureTest(unittest.TestCase):
    def test_meme_rencontre_malgre_trois_quarts_dheure(self):
        left = {"O1E": "Manchester City", "O2E": "Fulham", "S": 1795264200}
        right = {"O1E": "manchester city", "O2E": "fulham", "S": 1795264200 - 1500}
        self.assertTrue(top_leagues.matches_same_fixture(left, right))

    def test_rencontres_differentes(self):
        left = {"O1E": "Manchester City", "O2E": "Fulham", "S": 1795264200}
        self.assertFalse(top_leagues.matches_same_fixture(
            left, {"O1E": "Manchester City", "O2E": "Arsenal", "S": 1795264200}))
        self.assertFalse(top_leagues.matches_same_fixture(
            left, {"O1E": "Manchester City", "O2E": "Fulham", "S": 1795264200 + 7200}))


class SourceFallbackTest(unittest.TestCase):
    def setUp(self):
        top_leagues._SOURCE["index"] = 0

    def tearDown(self):
        top_leagues._SOURCE["index"] = 0

    def test_bascule_sur_coldbet_et_y_reste(self):
        calls = []

        class FakeResponse:
            status_code = 200

            def json(self):
                return {"Success": True, "Value": []}

        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append((url, (params or {}).get("partner")))
            if "888starz" in url:
                raise top_leagues.requests.ConnectionError("injoignable")
            return FakeResponse()

        with mock.patch.object(top_leagues.requests, "get", side_effect=fake_get):
            body = top_leagues._get(top_leagues.CATALOGUE_PATH, {"sport": 1, "lng": "fr"})
            self.assertTrue(body["Success"])
            second = top_leagues._get(top_leagues.CHAMP_PATH, {"champ": 88637, "lng": "fr"})
            self.assertTrue(second["Success"])

        self.assertEqual([partner for _url, partner in calls], ["233", "421", "421"])
        self.assertIn("coldbet", calls[1][0])
        self.assertEqual(top_leagues._SOURCE["index"], 1)

    def test_toutes_les_sources_en_echec_levent_une_erreur_claire(self):
        with mock.patch.object(top_leagues.requests, "get",
                               side_effect=top_leagues.requests.ConnectionError("hors ligne")):
            with self.assertRaises(top_leagues.TopLeagueError) as context:
                top_leagues._get(top_leagues.CHAMP_PATH, {"champ": 88637})
        self.assertIn("888starz", str(context.exception))
        self.assertIn("coldbet", str(context.exception))


class CacheTest(unittest.TestCase):
    def setUp(self):
        top_leagues._CACHE.update(matches=[], at=0.0, updated_at=None,
                                  stale=False, errors=[])
        top_leagues._CATALOGUE.update(names={}, at=0.0)
        top_leagues._REFRESHING = False

    def _payload(self, champ_id):
        if champ_id == 88637:
            return [_game()]
        if champ_id == 127733:
            # Même identifiant CI que la Premier League : le doublon est écarté.
            return [_game(CI=385744564, O1="Real Madrid", O2="Barcelona",
                          O1E="Real Madrid", O2E="Barcelona", LI=127733)]
        return []

    def test_une_erreur_de_ligue_ne_bloque_pas_les_autres(self):
        def payload(champ_id):
            if champ_id == 110163:
                raise top_leagues.TopLeagueError("HTTP 500")
            return self._payload(champ_id)

        with mock.patch.object(top_leagues, "_league_payload", side_effect=payload), \
                mock.patch.object(top_leagues, "_catalogue", return_value={}):
            rows = top_leagues.fetch_matches()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["I"], 385744564)
        status = top_leagues.status()
        self.assertEqual(len(status["errors"]), 1)
        self.assertIn("110163", status["errors"][0])

    def test_detail_retrouve_le_match_du_cache(self):
        with mock.patch.object(top_leagues, "_league_payload", side_effect=self._payload), \
                mock.patch.object(top_leagues, "_catalogue", return_value={}):
            self.assertEqual(len(top_leagues.fetch_matches()), 1)
            payload = top_leagues.detail(385744564)
            self.assertIsNotNone(payload)
            self.assertEqual(payload["match"]["O1"], "Manchester City")
            self.assertEqual(payload["detail"], {})
            self.assertIsNone(top_leagues.detail(999))


if __name__ == "__main__":
    unittest.main()
