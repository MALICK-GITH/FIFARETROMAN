"""Tests du collecteur VERITAS : jamais de résultat inventé ni déduit du temps."""

import datetime as dt
import unittest

from veritas.collector import collect, extract, fetch_feed, finish_evidence, is_started, raw_fingerprint


SC_DEFAULTS = {"FS": {}, "PS": [], "CPS": "", "I": "", "SLS": "", "TS": 0}


def match(**overrides):
    sc = overrides.pop("SC", None)
    sc = dict(sc) if isinstance(sc, dict) else dict(SC_DEFAULTS)
    for key in ("CPS", "SLS", "TS", "PS", "FS"):
        if key in overrides:
            sc[key] = overrides.pop(key)
    merged = {
        "I": 766543294,
        "O1": "Manchester City",
        "O2": "Wolverhampton Wanderers",
        "O1I": 251219,
        "O2I": 180075,
        "LE": "FC 26. 5x5 Rush. Superleague",
        "LI": 2986291,
        "S": 1793396100,
        "HS": 1,
        "SC": sc,
    }
    merged.update(overrides)
    return merged


def with_score(home=None, away=None, periods=None, inner=None, **overrides):
    fs = {}
    if home is not None:
        fs["S1"] = home
    if away is not None:
        fs["S2"] = away
    sc = {"FS": fs, "PS": periods or [], "CPS": "", "I": inner or "", "SLS": "", "TS": 0}
    return match(SC=sc, **overrides)


class TestEtat(unittest.TestCase):
    def test_avant_match(self):
        observation = extract(match())
        self.assertFalse(observation.started)
        self.assertFalse(observation.finished)
        self.assertIsNone(observation.home_score)
        self.assertIsNone(observation.away_score)
        self.assertFalse(observation.scores_ready)

    def test_hs_et_ts_ne_prouvent_pas_le_demarrage(self):
        self.assertFalse(is_started(match(HS=1)))
        self.assertFalse(is_started(with_score(TS=867)))

    def test_score_du_tour_precedent_rejete(self):
        observation = extract(with_score(home=1, away=1, SLS="Début dans 2 minutes", inner="Paris avant le début du jeu"))
        self.assertFalse(observation.started)
        self.assertIsNone(observation.home_score)
        self.assertIsNone(observation.away_score)
        self.assertIn("score antérieur au coup d'envoi ignoré", observation.warnings)

    def test_direct_sans_cps_mais_avec_score_documente(self):
        # Ligues Rush/Penalty : CPS absent pendant tout le match, mais le jeu
        # est documenté (score ou périodes) sans signal de pré-coup d'envoi.
        observation = extract(with_score(home=4, away=3, SLS="5 minutes"))
        self.assertTrue(observation.started)
        self.assertEqual((observation.home_score, observation.away_score), (4, 3))
        self.assertTrue(observation.scores_ready)

    def test_periodes_jouees_prouvent_le_direct_sans_cps(self):
        observation = extract(with_score(periods=[{"Value": {"S1": 0, "S2": 1}}], SLS="90 minutes"))
        self.assertTrue(observation.started)

    def test_avant_match_explicite_meme_heure_passée(self):
        # Le flux garde « Début dans … » même quand l'heure théorique est passée.
        observation = extract(with_score(SLS="Début dans 2 minutes", inner="Paris d'avant-match", S=1793396100))
        self.assertFalse(observation.started)
        self.assertFalse(observation.finished)

    def test_en_cours(self):
        observation = extract(with_score(home=5, away=4, CPS="1ère mi-temps", SLS="3 minutes"))
        self.assertTrue(observation.started)
        self.assertFalse(observation.finished)
        self.assertEqual((observation.home_score, observation.away_score), (5, 4))
        self.assertTrue(observation.scores_ready)

    def test_cote_absente_vaut_zero_une_fois_commence(self):
        observation = extract(with_score(away=3, CPS="2ème mi-temps"))
        self.assertEqual((observation.home_score, observation.away_score), (0, 3))

    def test_score_vide_une_fois_commence_reste_inconnu(self):
        # Le flux omet les zéros : un FS vide ne prouve pas un 0-0.
        observation = extract(with_score(CPS="1ère mi-temps"))
        self.assertIsNone(observation.home_score)
        self.assertIsNone(observation.away_score)
        self.assertFalse(observation.scores_ready)
        self.assertIn("score absent du flux", observation.warnings)

    def test_score_vide_reconstruit_par_les_periodes(self):
        periods = [
            {"Key": 1, "Value": {"S1": 0, "S2": 0}},
            {"Key": 2, "Value": {"S1": 0, "S2": 0}},
        ]
        observation = extract(with_score(periods=periods, CPS="2ème mi-temps"))
        self.assertEqual((observation.home_score, observation.away_score), (0, 0))
        self.assertIn("score reconstruit à partir des périodes", observation.warnings)

    def test_zero_zero_reel_periode_sans_but(self):
        # Relevé réel : une mi-temps sans but s'écrit FS={} et
        # PS=[{NF: "1ère mi-temps"}], sans S1/S2. La période documentée prouve 0-0.
        periods = [{"Key": 1, "Value": {"NF": "1ère mi-temps"}}]
        observation = extract(with_score(periods=periods, CPS="1ère mi-temps"))
        self.assertEqual((observation.home_score, observation.away_score), (0, 0))
        self.assertIn("score reconstruit à partir des périodes", observation.warnings)

    def test_score_hors_limites(self):
        observation = extract(with_score(home=-1, away=2, CPS="1ère mi-temps"))
        self.assertFalse(observation.scores_ready)
        self.assertTrue(any("hors limites" in warning for warning in observation.warnings))

    def test_score_illisible(self):
        observation = extract(match(SC={"FS": {"S1": "x", "S2": 1}, "CPS": "1ère mi-temps", "PS": []}))
        self.assertFalse(observation.scores_ready)


class TestFinDeMatch(unittest.TestCase):
    def test_drapeau_f(self):
        observation = extract(with_score(home=8, away=6, F=True, CPS="Jeu terminé"))
        self.assertTrue(observation.finished)
        self.assertIn("F=True", observation.finish_evidence)
        self.assertEqual((observation.home_score, observation.away_score), (8, 6))

    def test_phase_de_jeu_seule(self):
        observation = extract(with_score(home=2, away=1, CPS="Jeu terminé"))
        self.assertTrue(observation.finished)
        self.assertTrue(any("SC.CPS" in item for item in observation.finish_evidence))

    def test_libelle_interne_seul(self):
        observation = extract(match(SC={"FS": {"S1": 1, "S2": 0}, "CPS": "", "I": "Match terminé", "PS": []}))
        self.assertTrue(observation.finished)
        self.assertTrue(any("SC.I" in item for item in observation.finish_evidence))

    def test_temps_de_jeu_ne_suffit_pas(self):
        observation = extract(with_score(home=3, away=3, TS=360, SLS="6 minutes"))
        self.assertFalse(observation.finished)
        self.assertEqual(finish_evidence(with_score(home=3, away=3, TS=360)), ())

    def test_termine_sans_score(self):
        observation = extract(match(SC={"FS": {"S1": "?", "S2": 2}, "CPS": "Jeu terminé", "PS": []}))
        self.assertTrue(observation.finished)
        self.assertFalse(observation.scores_ready)
        self.assertIn("match terminé sans score exploitable", observation.warnings)

    def test_termine_sans_fs(self):
        observation = extract(match(SC={"CPS": "Jeu terminé", "PS": []}))
        self.assertTrue(observation.finished)
        # Un match terminé sans score lisible n'est pas un 0-0.
        self.assertIsNone(observation.home_score)
        self.assertIsNone(observation.away_score)
        self.assertIn("match terminé sans score exploitable", observation.warnings)

    def test_termine_sans_fs_mais_avec_periodes(self):
        periods = [
            {"Key": 1, "Value": {"S1": 1, "S2": 0}},
            {"Key": 2, "Value": {"S1": 1, "S2": 1}},
        ]
        observation = extract(match(SC={"CPS": "Jeu terminé", "PS": periods}))
        self.assertTrue(observation.finished)
        self.assertEqual((observation.home_score, observation.away_score), (2, 1))

    def test_termine_zero_zero_deux_periodes_sans_but(self):
        periods = [
            {"Key": 1, "Value": {"NF": "1ère mi-temps"}},
            {"Key": 2, "Value": {"NF": "2ème mi-temps"}},
        ]
        observation = extract(match(SC={"CPS": "Jeu terminé", "PS": periods}))
        self.assertTrue(observation.finished)
        self.assertEqual((observation.home_score, observation.away_score), (0, 0))

    def test_termine_avec_une_seule_periode_reste_inconnu(self):
        periods = [{"Key": 1, "Value": {"NF": "1ère mi-temps"}}]
        observation = extract(match(SC={"CPS": "Jeu terminé", "PS": periods}))
        self.assertTrue(observation.finished)
        self.assertIsNone(observation.home_score)
        self.assertIsNone(observation.away_score)
        self.assertIn("match terminé sans score exploitable", observation.warnings)


class TestPeriodes(unittest.TestCase):
    def test_periodes_coherentes(self):
        periods = [
            {"Key": 1, "Value": {"S1": 3, "S2": 4, "NF": "1ère mi-temps"}},
            {"Key": 2, "Value": {"S1": 5, "S2": 2, "NF": "2ème mi-temps"}},
        ]
        observation = extract(with_score(home=8, away=6, periods=periods, F=True, CPS="Jeu terminé"))
        self.assertEqual((observation.period_home, observation.period_away), (8, 6))
        self.assertEqual(observation.period_count, 2)
        self.assertTrue(observation.periods_consistent)

    def test_periodes_incoherentes(self):
        periods = [{"Key": 1, "Value": {"S1": 1, "S2": 0}}]
        observation = extract(with_score(home=4, away=0, periods=periods, F=True, CPS="Jeu terminé"))
        self.assertFalse(observation.periods_consistent)

    def test_periodes_absentes(self):
        observation = extract(with_score(home=1, away=0, CPS="1ère mi-temps"))
        self.assertEqual(observation.period_count, 0)
        self.assertTrue(observation.periods_consistent)


class TestCollecte(unittest.TestCase):
    def test_doublon_rejete(self):
        payload = [with_score(home=1, away=0, CPS="1ère mi-temps"),
                   with_score(home=1, away=0, CPS="1ère mi-temps")]
        report = collect(payload)
        self.assertEqual(len(report.observations), 1)
        self.assertEqual(report.rejected, ["766543294"])
        self.assertTrue(any("deux fois" in warning for warning in report.warnings))

    def test_match_invalide_rejete(self):
        report = collect([{"I": None, "O1": "A", "O2": "B"}, with_score(CPS="1ère mi-temps")])
        self.assertEqual(len(report.observations), 1)
        self.assertEqual(report.rejected, [None])

    def test_liste_des_termines(self):
        report = collect([with_score(home=2, away=1, F=True, CPS="Jeu terminé"),
                          with_score(home=0, away=0, CPS="1ère mi-temps")])
        self.assertEqual(len(report.finished), 1)
        self.assertEqual(report.finished[0].match_id, "766543294")

    def test_repli_sur_la_ligue_par_defaut(self):
        observation = extract(match(LE="", L="", LI=None))
        self.assertEqual(observation.league, "Football virtuel")


class TestEmpreinte(unittest.TestCase):
    def test_stable_et_sensible(self):
        self.assertEqual(raw_fingerprint(with_score(home=1)), raw_fingerprint(with_score(home=1)))
        self.assertNotEqual(raw_fingerprint(with_score(home=1)), raw_fingerprint(with_score(home=2)))

    def test_empreinte_conservee_dans_observation(self):
        source = with_score(home=1, CPS="1ère mi-temps")
        self.assertEqual(extract(source).raw_hash, raw_fingerprint(source))

    def test_observation_horodatee(self):
        moment = dt.datetime(2026, 10, 30, 12, 0, 0)
        self.assertEqual(extract(match(), observed_at=moment).observed_at, moment)


class TestFluxReel(unittest.TestCase):
    """Le relais est la seule source ; un échec réseau ne doit pas lever."""

    def test_echec_reseau(self):
        with self.assertRaises(ValueError):
            fetch_feed("http://127.0.0.1:9/api/888/live", timeout=1, attempts=1)


if __name__ == "__main__":
    unittest.main()
