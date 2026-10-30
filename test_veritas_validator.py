"""Tests du validateur VERITAS : le doute mène en revue, jamais à « perdu »."""

import datetime as dt
import unittest

from veritas.collector import extract
from veritas.resolver import MatchIdentity, resolve
from veritas.validator import (PENDING, READY, REVIEW_REQUIRED, UNVERIFIABLE, VERIFYING,
                              settle, summarise, validate_observation)

KICKOFF = 1793396100
BEFORE = dt.datetime.fromtimestamp(KICKOFF - 300, dt.timezone.utc).replace(tzinfo=None)
AFTER = dt.datetime.fromtimestamp(KICKOFF + 900, dt.timezone.utc).replace(tzinfo=None)

BASE = {
    "I": 766543294,
    "O1": "Manchester City",
    "O2": "Wolverhampton Wanderers",
    "O1I": 251219,
    "O2I": 180075,
    "LE": "FC 26. 5x5 Rush. Superleague",
    "S": KICKOFF,
}


def observation(home=None, away=None, periods=None, observed_at=AFTER,
                cps="", internal="", top=None, **sc):
    payload = {
        "FS": {key: value for key, value in (("S1", home), ("S2", away)) if value is not None},
        "PS": periods or [],
        "CPS": cps,
        "I": internal,
        "SLS": "",
        **sc,
    }
    match = {**BASE, "SC": payload}
    match.update(top or {})
    return extract(match, observed_at=observed_at)


def finished(home=2, away=1, top=None, **kwargs):
    kwargs.setdefault("cps", "Jeu terminé")
    return observation(home=home, away=away, top=top or {"F": True}, **kwargs)


class TestEtats(unittest.TestCase):
    def test_pas_encore_commence(self):
        verdict = validate_observation(observation(observed_at=BEFORE))
        self.assertEqual(verdict.status, PENDING)
        self.assertFalse(verdict.settleable)

    def test_en_cours(self):
        verdict = validate_observation(observation(home=1, away=0, CPS="1ère mi-temps"))
        self.assertEqual(verdict.status, VERIFYING)

    def test_score_du_tour_precedent_n_est_pas_verifie(self):
        verdict = validate_observation(observation(home=1, away=1, observed_at=BEFORE))
        self.assertEqual(verdict.status, PENDING)

    def test_observation_absente(self):
        self.assertEqual(validate_observation(None).status, UNVERIFIABLE)


class TestTermine(unittest.TestCase):
    def test_termine_exploitable(self):
        verdict = validate_observation(finished())
        self.assertEqual(verdict.status, READY)
        self.assertTrue(verdict.settleable)

    def test_termine_sans_score(self):
        payload = {"I": 766543294, "O1": "A", "O2": "B", "SC": {"CPS": "Jeu terminé", "FS": {"S1": "?"}}}
        verdict = validate_observation(extract(payload, observed_at=AFTER))
        self.assertEqual(verdict.status, UNVERIFIABLE)

    def test_fin_avant_coup_envoi(self):
        verdict = validate_observation(finished(observed_at=BEFORE))
        self.assertEqual(verdict.status, REVIEW_REQUIRED)
        self.assertIn("fin observée avant le coup d'envoi", verdict.reasons)

    def test_score_en_baisse(self):
        previous = type("Previous", (), {"home_score": 3, "away_score": 1, "finished": False})()
        verdict = validate_observation(finished(home=2, away=1), previous=previous)
        self.assertEqual(verdict.status, REVIEW_REQUIRED)
        self.assertTrue(any("en baisse" in reason for reason in verdict.reasons))

    def test_deux_scores_finaux_differents(self):
        previous = type("Previous", (), {"home_score": 2, "away_score": 0, "finished": True})()
        verdict = validate_observation(finished(home=2, away=1), previous=previous)
        self.assertEqual(verdict.status, REVIEW_REQUIRED)
        self.assertTrue(any("deux scores finaux" in reason for reason in verdict.reasons))

    def test_periodes_incoherentes(self):
        periods = [{"Key": 1, "Value": {"S1": 1, "S2": 0}}]
        verdict = validate_observation(finished(home=4, away=0, periods=periods))
        self.assertEqual(verdict.status, REVIEW_REQUIRED)
        self.assertTrue(any("périodes incohérentes" in reason for reason in verdict.reasons))

    def test_score_invraisemblable(self):
        verdict = validate_observation(finished(home=31, away=0))
        self.assertEqual(verdict.status, REVIEW_REQUIRED)

    def test_identite_incoherente(self):
        known = resolve(BASE)
        payload = {**BASE, "O1": "Chelsea", "O1I": 999,
                   "SC": {"CPS": "Jeu terminé", "FS": {"S1": 1, "S2": 0}}}
        verdict = validate_observation(extract(payload, observed_at=AFTER), known=known)
        self.assertEqual(verdict.status, REVIEW_REQUIRED)
        self.assertTrue(any("identité incohérente" in reason for reason in verdict.reasons))

    def test_identite_coherente(self):
        verdict = validate_observation(finished(), known=resolve(BASE))
        self.assertEqual(verdict.status, READY)

    def test_meme_score_rejoue(self):
        previous = type("Previous", (), {"home_score": 2, "away_score": 1, "finished": True})()
        self.assertEqual(validate_observation(finished(), previous=previous).status, READY)


class TestReglement(unittest.TestCase):
    def test_reglement_valide(self):
        observation_ = finished(home=2, away=1)
        verdict = validate_observation(observation_)
        result = settle(observation_, verdict, "1x2", "HOME")
        self.assertEqual(result.outcome.status, "won")

    def test_verdict_non_reglable(self):
        observation_ = finished(home=2, away=1)
        pending = validate_observation(observation(observed_at=BEFORE))
        result = settle(observation_, pending, "1x2", "HOME")
        self.assertIsNone(result.outcome)
        self.assertFalse(result.verdict.settleable)

    def test_marche_inconnu_n_est_pas_perdu(self):
        observation_ = finished()
        result = settle(observation_, validate_observation(observation_), "cartons", "OVER", 2.5)
        self.assertIsNone(result.outcome)
        self.assertEqual(result.verdict.status, UNVERIFIABLE)
        self.assertTrue(any("marché inconnu" in reason for reason in result.verdict.reasons))

    def test_ligne_absente_n_est_pas_perdu(self):
        observation_ = finished()
        result = settle(observation_, validate_observation(observation_), "total", "OVER", None)
        self.assertIsNone(result.outcome)
        self.assertEqual(result.verdict.status, UNVERIFIABLE)

    def test_handicap_quart(self):
        observation_ = finished(home=1, away=1)
        result = settle(observation_, validate_observation(observation_), "handicap", "HOME", -0.25)
        self.assertEqual(result.outcome.status, "half_lost")


class TestResume(unittest.TestCase):
    def test_comptage(self):
        verdicts = [validate_observation(finished()), validate_observation(observation()),
                    validate_observation(observation(home=1, CPS="1ère mi-temps"))]
        self.assertEqual(summarise(verdicts), {READY: 1, PENDING: 1, VERIFYING: 1})


if __name__ == "__main__":
    unittest.main()
