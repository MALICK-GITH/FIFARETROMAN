"""Le foot réel doit sortir au format exact de la carte, sans score inventé."""

import unittest

import sport_reel


def game(**overrides):
    payload = {
        "id": 770991679,
        "kind": 1,
        "startTs": 1794693600,
        "sport": {"id": 1, "name": "Football"},
        "liga": {"id": 119577, "name": "Coupe d`Argentine",
                 "nameEng": "Argentina Cup", "countryImage": "ar.png"},
        "opponent1": {"fullName": "Club Atlético Banfield", "fullNameEng": "Banfield",
                      "opps": [{"id": 11705, "name": "Banfield", "image": "banfield.png"}]},
        "opponent2": {"fullName": "Boca Juniors", "fullNameEng": "Boca Juniors",
                      "opps": [{"id": 11706, "name": "Boca Juniors", "image": "boca.png"}]},
        "scores": {"scoreOpp1": 0, "scoreOpp2": 3, "fullScore": "0-3",
                   "currentPeriod": 2, "currentPeriodName": "2ème mi-temps"},
        "eventGroups": [
            {"groupId": 1, "events": [
                [{"type": 1, "cf": 3.4}],
                [{"type": 2, "cf": 3.1}],
                [{"type": 3, "cf": 2.2}],
            ]},
            {"groupId": 17, "events": [[{"type": 17, "cf": 1.9}]]},
        ],
    }
    payload.update(overrides)
    return payload


class NormaliseTest(unittest.TestCase):
    def test_live_match_porte_le_schema_de_la_carte(self):
        match = sport_reel.normalise(game(), live=True)
        self.assertEqual(match["I"], 770991679)
        self.assertEqual(match["SI"], 1)
        self.assertEqual(match["O1"], "Club Atlético Banfield")
        self.assertEqual(match["O2"], "Boca Juniors")
        self.assertEqual(match["L"], "Coupe d`Argentine")
        self.assertEqual(match["LE"], "Argentina Cup")
        self.assertEqual(match["LI"], "119577")
        self.assertEqual(match["S"], 1794693600)
        self.assertEqual(match["SC"], {"CPS": "2eme mi temps", "FS": {"S1": 0, "S2": 3}})
        self.assertTrue(match["REAL"])
        self.assertFalse(match["F"])

    def test_cotes_1x2_au_format_E(self):
        match = sport_reel.normalise(game(), live=True)
        self.assertEqual(match["E"], [
            {"G": 1, "T": 1, "C": 3.4},
            {"G": 1, "T": 2, "C": 3.1},
            {"G": 1, "T": 3, "C": 2.2},
        ])

    def test_logos_portent_le_nom_de_fichier_attendu_par_le_relais(self):
        """Même schéma que le virtuel : le site et l'app bâtissent l'URL eux-mêmes."""
        match = sport_reel.normalise(game(), live=True)
        self.assertEqual(match["O1IMG"], "banfield.png")
        self.assertEqual(match["O2IMG"], "boca.png")
        self.assertEqual(match["CHIMG"], "ar.png")
        self.assertEqual(match["O1I"], "11705")

    def test_logo_retire_le_chemin_du_flux(self):
        """Le relais ne sert l'écusson qu'avec un nom de fichier, pas un chemin."""
        match = sport_reel.normalise(game(
            opponent1={"fullName": "Banfield",
                       "opps": [{"id": 11705, "image": "/sfiles/logo_teams/banfield.png"}]},
            liga={"id": 119577, "name": "Coupe",
                  "countryImage": "/sfiles/logo-flag/ar.png"},
        ), live=True)
        self.assertEqual(match["O1IMG"], "banfield.png")
        self.assertEqual(match["CHIMG"], "ar.png")

    def test_score_absent_du_flux_reste_absent(self):
        match = sport_reel.normalise(game(scores={"currentPeriod": 1}), live=True)
        self.assertEqual(match["SC"], {"CPS": "1ere mi temps"})

    def test_score_lisible_par_le_collecteur_veritas(self):
        from veritas import collector
        match = sport_reel.normalise(game(), live=True)
        self.assertEqual(collector.scores(match), (0, 3))
        self.assertTrue(collector.is_started(match))

    def test_ligne_sans_score_ne_declenche_pas_un_direct(self):
        upcoming = game(scores={"scoreOpp1": 0, "scoreOpp2": 0, "fullScore": "0-0"})
        match = sport_reel.normalise(upcoming, live=False)
        self.assertEqual(match["SC"], {})

    def test_score_de_ligne_jamais_repris(self):
        upcoming = game(scores={"fullScore": "2-1"})
        self.assertEqual(sport_reel.normalise(upcoming, live=False)["SC"], {})

    def test_autre_sport_ou_sans_identifiant_est_ignore(self):
        self.assertIsNone(sport_reel.normalise(game(sport={"id": 3}), live=True))
        self.assertIsNone(sport_reel.normalise(game(id=None), live=True))

    def test_score_lu_dans_fullscore_si_les_champs_manquent(self):
        match = sport_reel.normalise(game(scores={"fullScore": "2-1", "currentPeriod": 1}),
                                     live=True)
        self.assertEqual(match["SC"]["FS"], {"S1": 2, "S2": 1})

    def test_url_de_flux_porte_les_parametres_prouves(self):
        url = sport_reel.feed_url("https://888starz.bet", sport_reel.LIVE_PATH, "2839", "233")
        for fragment in ("main-live-feed", "gr=2839", "ref=233", "selectedMs=1.1%2C2.1%2C10.1",
                         "fcountry=96", "lng=fr"):
            self.assertIn(fragment, url)


if __name__ == "__main__":
    unittest.main()
