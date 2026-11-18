"""Coupon réel : les ligues cochées avant la génération.

Trois règles y sont vérifiées sans réseau :
- « Toutes » et les doublons ne restreignent rien ;
- une liste de ligues ne garde que leurs matchs, jamais les autres ;
- la liste proposée ne montre que des ligues qui ont réellement un match
  à venir dans la fenêtre du coupon (24 h, plancher de 15 minutes).
"""

import unittest

import fifa1


NOW = 1_795_000_000.0


def _match(mid, league, kickoff, **extra):
    match = {
        "I": mid,
        "S": kickoff,
        "O1": "Équipe A",
        "O2": "Équipe B",
        "L": league,
        "REAL": True,
        "SC": {},
        "F": False,
    }
    match.update(extra)
    return match


class LabelsTest(unittest.TestCase):
    def test_toutes_et_doublons_sont_ecartes(self):
        self.assertEqual(
            fifa1.coupon_league_labels(["Toutes", "Ligue A", "Ligue A ", "", "Ligue B"]),
            ["Ligue A", "Ligue B"],
        )

    def test_toutes_les_ligues_equivaut_a_aucune_restriction(self):
        self.assertEqual(fifa1.coupon_league_labels(["Toutes les ligues"]), [])

    def test_valeur_absente_ou_texte(self):
        self.assertEqual(fifa1.coupon_league_labels(None), [])
        self.assertEqual(fifa1.coupon_league_labels("Ligue A"), [])


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.matches = [
            _match(1, "Angleterre. Premier League", NOW + 3600),
            _match(2, "Espagne. La Liga", NOW + 7200),
            _match(3, "Italie. Série A", NOW + 10800),
        ]

    def test_sans_choix_tout_le_vivier_est_garde(self):
        self.assertEqual(fifa1.coupon_league_board(self.matches, []), self.matches)

    def test_seules_les_ligues_choisies_restent(self):
        kept = fifa1.coupon_league_board(
            self.matches, ["Angleterre. Premier League", "Italie. Série A"])
        self.assertEqual([match["I"] for match in kept], [1, 3])

    def test_le_nom_anglais_sert_quand_le_francais_manque(self):
        match = {"I": 9, "LE": "England. Premier League", "O1": "A", "O2": "B"}
        self.assertEqual(
            fifa1.coupon_league_board([match], ["England. Premier League"]), [match])
        self.assertEqual(
            fifa1.coupon_league_board([match], ["Angleterre. Premier League"]), [])


class CountsTest(unittest.TestCase):
    def test_fenetre_reelle_et_ordre_par_nombre_de_matchs(self):
        floor = NOW + fifa1.REAL_COUPON_MIN_LEAD_SECONDS
        ceiling = NOW + fifa1.REAL_COUPON_HORIZON_SECONDS
        matches = [
            _match(1, "Ligue B", floor + 600),
            _match(2, "Ligue B", floor + 3600),
            _match(3, "Ligue A", floor + 1800),
            # Hors fenêtre : trop tôt, trop tard, ou déjà terminé.
            _match(4, "Ligue A", floor - 60),
            _match(5, "Ligue A", ceiling + 60),
            _match(6, "Ligue A", floor + 900, F=True),
            # Un match virtuel ne doit jamais apparaître ici.
            _match(7, "Ligue A", floor + 900, REAL=False),
        ]
        rows = fifa1.league_match_counts(matches, floor, ceiling)
        self.assertEqual(rows, [
            {"league": "Ligue B", "matches": 2},
            {"league": "Ligue A", "matches": 1},
        ])


if __name__ == "__main__":
    unittest.main()
