"""Tests hors réseau du flux PES (sport 144)."""

import threading
import unittest
from unittest import mock

import pes_feed


def _game(**overrides):
    game = {
        "id": 772115627,
        "startTs": 1795041900,
        "opponent1": {"nameEng": "Burnley", "fullName": "Burnley",
                      "opps": [{"id": 886377, "name": "Burnley",
                                "image": "/sfiles/logo_teams/886377.png"}]},
        "opponent2": {"nameEng": "Newcastle United", "fullName": "Newcastle United",
                      "opps": [{"id": 3580391, "name": "Newcastle United",
                                "image": "/sfiles/logo_teams/newcastle.png"}]},
        "scores": {"scoreOpp1": 1, "scoreOpp2": 2, "fullScore": "1-2"},
        "eventGroups": [
            {"groupId": 1, "events": [
                [{"type": 1, "cf": 1.8}],
                [{"type": 2, "cf": 3.98}],
                [{"type": 3, "cf": 3.72}],
            ]},
            {"groupId": 17, "events": [[{"type": 9, "parameter": 4.5, "cf": 5.2}]]},
        ],
    }
    game.update(overrides)
    return game


def _liga():
    return {"id": 2210716, "name": "PES 21. Championnat d'Angleterre",
            "nameEng": "PES 21. England Championship",
            "image": "/sfiles/logo-champ/england.png"}


class NormaliseTest(unittest.TestCase):
    def test_carte_pes_avec_cotes_et_score(self):
        match = pes_feed.normalise(_game(), _liga(), now=1795041999)
        self.assertEqual(match["I"], 772115627)
        self.assertEqual(match["O1"], "Burnley")
        self.assertEqual(match["O2"], "Newcastle United")
        self.assertEqual(match["L"], "PES 21. Championnat d'Angleterre")
        self.assertEqual(match["LI"], 2210716)
        self.assertEqual(match["S"], 1795041900)
        self.assertFalse(match["REAL"])
        self.assertTrue(match["PES"])
        self.assertEqual(match["SC"], {"FS": {"S1": 1, "S2": 2}})
        self.assertEqual([entry["T"] for entry in match["E"][:3]], [1, 2, 3])
        self.assertEqual(pes_feed.odds_1x2(match), {1: 1.8, 2: 3.98, 3: 3.72})

    def test_avant_coup_denvoi_le_score_nest_pas_lu(self):
        match = pes_feed.normalise(_game(), _liga(), now=1795041000)
        self.assertEqual(match["SC"], {})

    def test_penalty_deux_camps_du_meme_nom_sont_distingues(self):
        # Relevé en direct : le nom localisé des deux camps est la série
        # (« Team Neymar »), seul le nom anglais distingue l'adversaire.
        game = _game(
            opponent1={"nameEng": "Team Neymar", "fullName": "Team Neymar",
                       "opps": [{"id": 3386411, "name": "Team Neymar",
                                 "image": "/sfiles/logo_teams/a.png"}]},
            opponent2={"nameEng": "Team Hulk", "fullName": "Team Neymar",
                       "opps": [{"id": 3386413, "name": "Team Neymar",
                                 "image": "/sfiles/logo_teams/b.png"}]},
        )
        match = pes_feed.normalise(game, _liga(), now=1795041999)
        self.assertEqual(match["O1"], "Team Neymar")
        self.assertEqual(match["O2"], "Team Hulk")

    def test_noms_differents_gardent_la_langue_du_flux(self):
        # Hors Penalty, le nom localisé reste prioritaire.
        game = _game(
            opponent1={"nameEng": "Australia", "fullName": "Australie",
                       "opps": [{"id": 1, "name": "Australie", "image": ""}]},
            opponent2={"nameEng": "Thailand", "fullName": "Thaïlande",
                       "opps": [{"id": 2, "name": "Thaïlande", "image": ""}]},
        )
        match = pes_feed.normalise(game, _liga(), now=1795041999)
        self.assertEqual((match["O1"], match["O2"]), ("Australie", "Thaïlande"))

    def test_issue_verrouillee_ecartee(self):
        game = _game(eventGroups=[
            {"groupId": 1, "events": [
                [{"type": 1, "cf": 1.8}],
                [{"type": 2, "cf": 3.98, "blocked": True}],
                [{"type": 3, "cf": 3.72}],
            ]},
        ])
        match = pes_feed.normalise(game, _liga(), now=1795041999)
        self.assertEqual(pes_feed.odds_1x2(match), {1: 1.8, 3: 3.72})

    def test_match_sans_equipe_ou_horaire_ecarte(self):
        self.assertIsNone(pes_feed.normalise(_game(startTs=None), _liga()))
        self.assertIsNone(pes_feed.normalise(_game(opponent2={}), _liga()))
        self.assertIsNone(pes_feed.normalise("pas un match", _liga()))

    def test_cote_invalide_ignoree(self):
        game = _game(eventGroups=[
            {"groupId": 1, "events": [[{"type": 1, "cf": 1.0}], [{"type": 3, "cf": 3.72}]]},
        ])
        match = pes_feed.normalise(game, _liga(), now=1795041999)
        self.assertEqual(pes_feed.odds_1x2(match), {3: 3.72})


class SourceFallbackTest(unittest.TestCase):
    def setUp(self):
        pes_feed._SOURCE["index"] = 0

    def tearDown(self):
        pes_feed._SOURCE["index"] = 0

    def test_bascule_sur_888starz_et_y_reste(self):
        calls = []

        class FakeResponse:
            status_code = 200

            def json(self):
                return {"sport": {"id": 144}, "champs": []}

        def fake_get(url, headers=None, timeout=None):
            calls.append(url)
            if "coldbet" in url:
                raise pes_feed.requests.ConnectionError("injoignable")
            return FakeResponse()

        with mock.patch.object(pes_feed.requests, "get", side_effect=fake_get):
            body = pes_feed._get()
            self.assertEqual(body["sport"]["id"], 144)
            pes_feed._get()

        self.assertEqual(pes_feed._SOURCE["index"], 1)
        self.assertTrue(calls[0].startswith("https://coldbet1f.com"))
        # `gr` doit précéder `lng`, sinon le service répond 400.
        self.assertLess(calls[0].index("gr=2178"), calls[0].index("lng=fr"))
        self.assertEqual(calls[2].count("888starz.bet"), 1)

    def test_toutes_les_sources_en_echec_levent_une_erreur_claire(self):
        with mock.patch.object(pes_feed.requests, "get",
                               side_effect=pes_feed.requests.ConnectionError("hors ligne")):
            with self.assertRaises(pes_feed.PesFeedError) as context:
                pes_feed._get()
        self.assertIn("coldbet", str(context.exception))
        self.assertIn("888starz", str(context.exception))


class CacheTest(unittest.TestCase):
    def setUp(self):
        pes_feed._CACHE.update(matches=[], at=0.0, updated_at=None,
                               stale=False, errors=[], failed_at=0.0)
        pes_feed._REFRESHING = False

    def test_rafraichissement_vide_les_champs_absents(self):
        body = {"sport": {"id": 144}, "champs": [
            {"liga": _liga(), "games": [_game()]},
            {"liga": {"id": 2155978, "name": "PES 20. Penalty"}, "games": None},
        ]}
        with mock.patch.object(pes_feed, "_get", return_value=body):
            rows = pes_feed.fetch_matches()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["I"], 772115627)
        status = pes_feed.status()
        self.assertEqual(len(status["errors"]), 1)
        self.assertIn("Penalty", status["errors"][0])

    def test_metadonnees_sur_cache_perime_ne_bloquent_pas(self):
        """Le thread qui tient le verrou ne doit pas le reprendre : la route
        PES restait figée dès que le cache dépassait dix secondes."""
        pes_feed._CACHE.update(matches=[{"I": 1}], at=0.0, stale=True,
                               updated_at=None, errors=[], failed_at=0.0)
        answer = {}

        def read():
            answer["value"] = pes_feed.fetch_matches(with_metadata=True)

        with mock.patch.object(pes_feed, "_get", return_value={"champs": []}):
            thread = threading.Thread(target=read, daemon=True,
                                      name="test-pes-lock")
            thread.start()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        matches, stale, _, source = answer["value"]
        self.assertEqual(matches, [{"I": 1}])
        self.assertTrue(stale)
        self.assertIn("PES", source)


def _rich_game(**overrides):
    """Match PES 21 complet : les 17 groupes relevés sur le flux."""
    game = _game(eventGroups=[
        {"groupId": 1, "events": [[{"type": 1, "cf": 2.4}],
                                  [{"type": 2, "cf": 3.9}],
                                  [{"type": 3, "cf": 2.49}]]},
        {"groupId": 8, "events": [[{"type": 4, "cf": 1.485}],
                                  [{"type": 5, "cf": 1.22}],
                                  [{"type": 6, "cf": 1.52}]]},
        {"groupId": 17, "events": [
            [{"type": 9, "parameter": 2.5, "cf": 1.225},
             {"type": 9, "parameter": 3.5, "cf": 1.664}],
            [{"type": 10, "parameter": 2.5, "cf": 3.71},
             {"type": 10, "parameter": 3.5, "cf": 2.056}],
        ]},
        {"groupId": 15, "events": [
            [{"type": 11, "parameter": 1.5, "cf": 1.696}],
            [{"type": 12, "parameter": 1.5, "cf": 2.01}],
        ]},
        {"groupId": 62, "events": [
            [{"type": 13, "parameter": 1.5, "cf": 2.11}],
            [{"type": 14, "parameter": 1.5, "cf": 1.64}],
        ]},
        {"groupId": 19, "events": [[{"type": 180, "cf": 1.25}],
                                   [{"type": 181, "cf": 3.5}]]},
        {"groupId": 2, "events": [[{"type": 7, "parameter": 1.5, "cf": 3.54}],
                                  [{"type": 8, "parameter": -1.5, "cf": 1.245}]]},
        {"groupId": 14, "events": [[{"type": 182, "cf": 1.84}],
                                   [{"type": 183, "cf": 1.84}]]},
        {"groupId": 136, "events": [
            [{"type": 731, "parameter": 1, "cf": 17.0}],
            [{"type": 731, "parameter": 3.004, "cf": 4.99}],
        ]},
        {"groupId": 32, "events": [[{"type": 478, "cf": 1.245}],
                                   [{"type": 479, "cf": 3.54}]]},
    ])
    game.update(overrides)
    return game


def _penalty_game(**overrides):
    game = _game(eventGroups=[
        {"groupId": 1, "events": [[{"type": 1, "cf": 2.21}],
                                  [{"type": 3, "cf": 1.605}]]},
        {"groupId": 19, "events": [
            [{"type": 11273, "parameter": 2, "cf": 1.13}],
            [{"type": 11274, "parameter": 2, "cf": 4.98}],
        ]},
        {"groupId": 776, "events": [
            [{"type": 1422, "parameter": 1, "cf": 1.55}],
            [{"type": 1423, "parameter": 1, "cf": 2.235}],
        ]},
        {"groupId": 776, "events": [
            [{"type": 1422, "parameter": 1, "cf": 1.55}],
            [{"type": 1423, "parameter": 1, "cf": 2.235}],
        ]},
    ])
    game.update(overrides)
    return game


class MarketCatalogueTest(unittest.TestCase):
    def test_tous_les_groupes_sont_conserves(self):
        match = pes_feed.normalise(_rich_game(), _liga(), now=1795041000)
        groups = {entry["G"] for entry in match["E"]}
        self.assertEqual(groups, {1, 2, 8, 14, 15, 17, 19, 32, 62, 136})
        # Le 1X2 reste en tête, dans l'ordre 1/X/2.
        self.assertEqual([entry["T"] for entry in match["E"][:3]], [1, 2, 3])
        self.assertEqual(pes_feed.odds_1x2(match), {1: 2.4, 2: 3.9, 3: 2.49})

    def test_lignes_et_libelles_officiels(self):
        match = pes_feed.normalise(_rich_game(), _liga(), now=1795041000)
        rows = pes_feed.market_selections(match)
        by_family = {}
        for row in rows:
            by_family.setdefault(row["family"], []).append(row)
        self.assertIn("Plus de 2.5 buts", [r["selection"] for r in by_family["total"]])
        self.assertEqual(by_family["total"][0]["line"], 2.5)
        self.assertIn("Burnley (+1.5)", [r["selection"] for r in by_family["handicap"]])
        self.assertIn("Newcastle United (-1.5)", [r["selection"] for r in by_family["handicap"]])
        self.assertEqual([r["selection"] for r in by_family["correct_score"]], ["1-0", "3-4"])
        self.assertEqual([r["selection"] for r in by_family["parity"]], ["Pair", "Impair"])
        self.assertEqual([r["selection"] for r in by_family["btts"]], ["Oui", "Non"])
        self.assertEqual(by_family["team1_total"][0]["market"], "Total Burnley")

    def test_penalty_lit_ses_deux_marches_propres(self):
        match = pes_feed.normalise(_penalty_game(), _liga(), now=1795041000)
        rows = pes_feed.market_selections(match)
        each = [r for r in rows if r["family"] == "each_team"]
        shootout = [r for r in rows if r["family"] == "penalty_shootout"]
        self.assertEqual(each[0]["selection"], "2 buts ou plus par équipe — Oui")
        self.assertEqual(each[0]["market"], "Chaque équipe marque N buts ou plus")
        self.assertEqual(len(shootout), 2)  # bloc dupliqué par le flux : lu une fois
        self.assertEqual(shootout[0]["selection"], "Burnley marque son 1er penalty — Oui")

    def test_favori_du_bookmaker_par_famille(self):
        match = pes_feed.normalise(_rich_game(), _liga(), now=1795041000)
        total = pes_feed.best_selection(match, ("total",))
        self.assertEqual(total["selection"], "Plus de 2.5 buts")
        self.assertEqual(total["C"], 1.225)
        # « Jouables ≥1.50 » écarte les cotes trop basses de la même famille.
        playable = pes_feed.best_selection(match, ("total",), min_odds=1.50)
        self.assertEqual(playable["selection"], "Plus de 3.5 buts")
        self.assertIsNone(pes_feed.best_selection(match, ("team1_half_win",)))

    def test_marche_sans_famille_demandee_rend_none(self):
        match = pes_feed.normalise(_penalty_game(), _liga(), now=1795041000)
        self.assertIsNone(pes_feed.best_selection(match, ("double_chance",)))
        self.assertIsNotNone(pes_feed.best_selection(match, None, 1.50))


if __name__ == "__main__":
    unittest.main()
