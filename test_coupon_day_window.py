"""Coupon réel : plus de plage choisie, la journée entière est couverte.

Deux règles y sont vérifiées sans réseau :
- le vivier analysé est réparti sur les heures de la journée, pas pris dans
  l'ordre du calendrier (sinon la soirée n'est jamais examinée) ;
- la sélection garde les meilleures lectures du jour, une jambe par heure.
"""

import datetime
import unittest

import fifa1


BASE = int(datetime.datetime(2026, 11, 18, 8, 0,
                             tzinfo=datetime.timezone.utc).timestamp())


def _board(hours, per_hour=4):
    matches = []
    for hour in hours:
        for slot in range(per_hour):
            matches.append({"I": f"{hour}-{slot}", "S": BASE + hour * 3600 + slot * 600})
    matches.sort(key=lambda match: match["S"])
    return matches


class SpreadOverDayTests(unittest.TestCase):
    def test_le_vivier_couvre_toutes_les_heures_de_la_journee(self):
        board = _board(range(12, 22))
        pool = fifa1.spread_over_day(board, 12)
        hours = sorted({(match["S"] - BASE) // 3600 for match in pool})
        self.assertEqual(hours, list(range(12, 22)))
        self.assertEqual(len(pool), 12)

    def test_une_limite_courte_prend_quand_meme_une_heure_par_tranche(self):
        board = _board(range(12, 22))
        pool = fifa1.spread_over_day(board, 5)
        hours = {(match["S"] - BASE) // 3600 for match in pool}
        self.assertEqual(len(hours), 5)

    def test_moins_de_places_que_d_heures_ne_sacrifie_pas_la_soiree(self):
        board = _board(range(8, 24))
        pool = fifa1.spread_over_day(board, 8)
        hours = {(match["S"] - BASE) // 3600 for match in pool}
        self.assertEqual(len(pool), 8)
        self.assertIn(23, hours)
        self.assertIn(8, hours)

    def test_un_vivier_plus_court_que_la_limite_reste_intact(self):
        board = _board([14, 15])
        self.assertEqual(fifa1.spread_over_day(board, 50), board)

    def test_l_ordre_chronologique_est_rendu(self):
        board = _board(range(12, 22))
        pool = fifa1.spread_over_day(board, 7)
        stamps = [match["S"] for match in pool]
        self.assertEqual(stamps, sorted(stamps))


class BestSpreadSelectionTests(unittest.TestCase):
    def _pick(self, key, hour, probability):
        return {"match_id": str(key), "kickoff_ts": BASE + hour * 3600,
                "probability": probability, "edge": 0.01}

    def test_une_jambe_par_heure_avant_de_repeter(self):
        candidates = [self._pick(0, 20, 70), self._pick(1, 20, 69),
                      self._pick(2, 17, 66), self._pick(3, 14, 60)]
        picked = fifa1.best_spread_selection(candidates, 2)
        hours = [pick["kickoff_ts"] for pick in picked]
        self.assertEqual(len({hour // 3600 for hour in hours}), 2)
        self.assertEqual({pick["match_id"] for pick in picked}, {"0", "2"})

    def test_les_meilleures_probabilites_gagnent(self):
        candidates = [self._pick(0, 14, 58), self._pick(1, 20, 71)]
        picked = fifa1.best_spread_selection(candidates, 1)
        self.assertEqual(picked[0]["match_id"], "1")

    def test_les_heures_manquantes_sont_completees(self):
        candidates = [self._pick(0, 20, 70), self._pick(1, 20, 68)]
        picked = fifa1.best_spread_selection(candidates, 2)
        self.assertEqual(len(picked), 2)
        self.assertEqual([pick["match_id"] for pick in picked], ["0", "1"])

    def test_le_coupon_sort_dans_l_ordre_des_coups_d_envoi(self):
        candidates = [self._pick(0, 20, 70), self._pick(1, 15, 60)]
        picked = fifa1.best_spread_selection(candidates, 2)
        self.assertEqual([pick["match_id"] for pick in picked], ["1", "0"])


class ImplicitWindowTests(unittest.TestCase):
    def test_plancher_et_plafond_du_coupon_reel(self):
        self.assertEqual(fifa1.REAL_COUPON_MIN_LEAD_SECONDS, 15 * 60)
        self.assertEqual(fifa1.REAL_COUPON_HORIZON_SECONDS, 24 * 3600)


if __name__ == "__main__":
    unittest.main()
