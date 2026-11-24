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


class KickoffRuleTests(unittest.TestCase):
    def test_fifa_default_ten_minutes(self):
        rule = fifa1.coupon_kickoff_rule("old")
        self.assertEqual(rule["world"], "fifa")
        self.assertEqual(rule["applied_min_lead_minutes"], 10)
        self.assertEqual(rule["horizon_minutes"], 6 * 60)

    def test_real_keeps_fifteen_minutes(self):
        rule = fifa1.coupon_kickoff_rule("calibre", 5)
        self.assertEqual(rule["world"], "real")
        self.assertEqual(rule["applied_min_lead_minutes"], 15)
        self.assertEqual(rule["horizon_minutes"], 24 * 60)

    def test_pes_default_ten_minutes(self):
        rule = fifa1.coupon_kickoff_rule("pes")
        self.assertEqual(rule["world"], "pes")
        self.assertEqual(rule["applied_min_lead_minutes"], 10)
        self.assertEqual(rule["horizon_minutes"], 24 * 60)

    def test_client_cannot_go_below_the_floor(self):
        self.assertEqual(fifa1.coupon_kickoff_rule("old", 2)["applied_min_lead_minutes"], 5)
        self.assertEqual(fifa1.coupon_kickoff_rule("old", 0)["applied_min_lead_minutes"], 5)

    def test_client_cannot_exceed_thirty_minutes(self):
        self.assertEqual(fifa1.coupon_kickoff_rule("old", 45)["applied_min_lead_minutes"], 30)

    def test_bad_value_falls_back_to_default(self):
        self.assertEqual(fifa1.coupon_kickoff_rule("old", "abc")["applied_min_lead_minutes"], 10)


class KickoffAllowedTests(unittest.TestCase):
    def test_a_match_nine_minutes_away_is_rejected_for_ten(self):
        self.assertFalse(fifa1.coupon_kickoff_allowed(
            BASE + 9 * 60, BASE, 10 * 60, 6 * 3600))

    def test_a_match_eleven_minutes_away_is_accepted_for_ten(self):
        self.assertTrue(fifa1.coupon_kickoff_allowed(
            BASE + 11 * 60, BASE, 10 * 60, 6 * 3600))

    def test_the_boundary_is_inclusive(self):
        self.assertTrue(fifa1.coupon_kickoff_allowed(
            BASE + 10 * 60, BASE, 10 * 60, 6 * 3600))

    def test_missing_or_started_kickoff_is_rejected(self):
        self.assertFalse(fifa1.coupon_kickoff_allowed(0, BASE, 600, 3600))
        self.assertFalse(fifa1.coupon_kickoff_allowed(BASE - 1, BASE, 600, 3600))

    def test_beyond_the_horizon_is_rejected(self):
        self.assertFalse(fifa1.coupon_kickoff_allowed(
            BASE + 7 * 3600, BASE, 10 * 60, 6 * 3600))


class ConfirmationTooLateTests(unittest.TestCase):
    def test_a_pick_that_became_too_close_is_flagged(self):
        picks = [{"match_id": "a", "kickoff_ts": BASE + 4 * 60},
                 {"match_id": "b", "kickoff_ts": BASE + 30 * 60}]
        late = fifa1.coupon_picks_too_late(picks, BASE, 10)
        self.assertEqual([pick["match_id"] for pick in late], ["a"])

    def test_picks_without_kickoff_are_ignored(self):
        self.assertEqual(fifa1.coupon_picks_too_late([{"match_id": "a"}], BASE, 10), [])

    def test_a_pick_at_the_boundary_is_still_allowed(self):
        picks = [{"match_id": "a", "kickoff_ts": BASE + 10 * 60}]
        self.assertEqual(fifa1.coupon_picks_too_late(picks, BASE, 10), [])


if __name__ == "__main__":
    unittest.main()
