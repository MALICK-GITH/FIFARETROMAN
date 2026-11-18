"""FotMob : feuille de match, tirs et momentum, sans aucun appel réseau."""

import unittest

import fifa1
import fotmob


HEADER = {"teams": [{"id": 1, "name": "Domicile"}, {"id": 2, "name": "Extérieur"}]}

CONTENT = {
    "matchFacts": {"events": {"events": [
        {"type": "Half", "time": 45},
        {"type": "Goal", "time": 11, "player": {"name": "A"},
         "isHome": True, "homeScore": 0, "awayScore": 0},
        {"type": "Card", "time": 45, "overloadTime": 2, "card": "Yellow",
         "player": {"name": "B"}, "isHome": False,
         "homeScore": 1, "awayScore": 0},
        {"type": "Substitution", "time": 60, "isHome": True,
         "swap": [{"name": "Entrant"}, {"name": "Sortant"}]},
        {"type": "VAR", "time": 70, "player": {"name": "C"}, "isHome": False},
        # But contre son camp côté extérieur : le domicile marque.
        {"type": "Goal", "time": 90, "overloadTime": 6, "ownGoal": True,
         "player": {"name": "D"}, "isHome": False,
         "homeScore": 1, "awayScore": 1},
    ]}},
}

SHOTS = [
    {"side": "home", "x": 90.0, "y": 34.0, "xg": 0.5, "minute": "11",
     "player": "A", "result": "Goal", "on_target": True},
    {"side": "home", "x": 60.0, "y": 10.0, "xg": 0.05, "minute": "20",
     "player": "B", "result": "Miss", "on_target": False},
    {"side": "away", "x": 100.0, "y": 34.0, "xg": 0.8, "minute": "80",
     "player": "C", "result": "AttemptSaved", "on_target": True},
]


class TimelineTests(unittest.TestCase):
    def test_faits_utiles_seulement(self):
        rows = fotmob._timeline(CONTENT)
        self.assertEqual([row["kind"] for row in rows],
                         ["goal", "yellow", "sub", "var", "own_goal"])
        self.assertEqual(rows[1]["minute"], "45 + 2")
        self.assertEqual(rows[2]["player"], "Entrant")
        self.assertEqual(rows[2]["detail"], "Sortant")

    def test_score_avance_apres_le_but(self):
        rows = fifa1._fotmob_timeline(fotmob._timeline(CONTENT))
        self.assertEqual(rows[0]["score"], "1–0")
        self.assertEqual(rows[1]["score"], "")
        self.assertEqual(rows[2]["detail"], "sortie de Sortant")
        # But contre son camp : le score monte pour le camp d'en face.
        self.assertEqual(rows[-1]["score"], "2–1")

    def test_libelle_francais(self):
        rows = fifa1._fotmob_timeline(fotmob._timeline(CONTENT))
        self.assertEqual([row["label"] for row in rows],
                         ["But", "Carton jaune", "Entrée", "VAR",
                          "But contre son camp"])


class ShotTests(unittest.TestCase):
    def test_camps_et_coordonnees(self):
        shots = fotmob._shots({"shotmap": {"Periods": {"All": [
            {"teamId": 1, "x": 90.0, "y": 34.0, "expectedGoals": 0.5,
             "min": 11, "playerName": "A", "eventType": "Goal",
             "isOnTarget": True},
            {"teamId": 2, "x": 80.0, "y": 40.0, "expectedGoals": 0.1,
             "min": 22, "playerName": "B", "eventType": "Miss",
             "isOnTarget": False},
        ]}}}, HEADER)
        self.assertEqual([shot["side"] for shot in shots], ["home", "away"])
        self.assertEqual(shots[0]["minute"], "11")
        self.assertEqual(shots[1]["xg"], 0.1)

    def test_demi_terrain_et_comptage(self):
        sides = fifa1._fotmob_shots(SHOTS, "Domicile", "Extérieur")
        self.assertEqual([side["team"] for side in sides],
                         ["Domicile", "Extérieur"])
        home, away = sides
        self.assertEqual(home["count"], 2)
        self.assertEqual(home["on_target"], 1)
        self.assertAlmostEqual(home["xg"], 0.55)
        self.assertEqual(away["count"], 1)
        # x = 90 m sur 105 : la profondeur est ramenée depuis la médiane.
        self.assertAlmostEqual(home["points"][0]["x"], 71.4, places=1)
        self.assertEqual(home["points"][0]["cls"], "goal")
        self.assertEqual(home["points"][1]["cls"], "off")
        self.assertEqual(away["points"][0]["cls"], "on")


class MomentumTests(unittest.TestCase):
    def test_pas_de_tendance_sans_assez_de_points(self):
        self.assertIsNone(fotmob._momentum({"momentum": True}))
        self.assertIsNone(fotmob._momentum(
            {"momentum": {"main": {"data": [{"minute": n, "value": 0}
                                            for n in range(9)]}}}))

    def test_valeurs_bornees(self):
        points = fotmob._momentum({"momentum": {"main": {"data": [
            {"minute": 1, "value": 400}, {"minute": 2, "value": -400},
        ] + [{"minute": n, "value": 0} for n in range(3, 12)]}}})
        self.assertEqual(points[0]["value"], 100)
        self.assertEqual(points[1]["value"], -100)

    def test_part_de_domination_et_segments(self):
        points = [{"minute": minute, "value": 50 if minute < 10 else -50}
                  for minute in range(20)]
        momentum = fifa1._fotmob_momentum(points)
        self.assertEqual(momentum["home_share"], 50)
        self.assertEqual(momentum["max_minute"], 90)
        self.assertEqual(len(momentum["segments"]), 19)
        self.assertEqual(momentum["segments"][0]["cls"], "up")
        self.assertEqual(momentum["segments"][-1]["cls"], "down")
        # Une minute à +50 est au-dessus de la ligne médiane (y < 20).
        self.assertLess(momentum["segments"][0]["y1"], 20)


if __name__ == "__main__":
    unittest.main()
