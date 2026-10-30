"""Tests de l'identité de match VERITAS (stdlib unittest, aucune dépendance)."""

import datetime as dt
import unittest

from veritas.resolver import (MatchIdentity, ResolutionError, conflicts,
                              normalise_name, parse_kickoff, resolve, same_fixture)

MATCH = {
    "I": 766545775,
    "O1": "Barcelone",
    "O2": "Roma",
    "O1I": 180439,
    "O2I": 180451,
    "L": "FC 26. 5x5 Rush. Superligue",
    "LE": "FC 26. 5x5 Rush. Superleague",
    "LI": 2986291,
    "S": 1793395800,
}


class TestResolve(unittest.TestCase):
    def test_identite_canonique(self):
        identity = resolve(MATCH)
        self.assertEqual(identity.match_id, "766545775")
        self.assertEqual(identity.home, "Barcelone")
        self.assertEqual(identity.away, "Roma")
        self.assertEqual(identity.league, "FC 26. 5x5 Rush. Superleague")
        self.assertEqual(identity.home_id, "180439")
        self.assertEqual(identity.league_id, "2986291")
        self.assertEqual(identity.kickoff,
                         dt.datetime.fromtimestamp(1793395800, dt.timezone.utc).replace(tzinfo=None))

    def test_identifiant_normalise(self):
        self.assertEqual(resolve({**MATCH, "I": "766545775.0"}).match_id, "766545775")
        self.assertEqual(resolve({**MATCH, "I": " 42 "}).match_id, "42")

    def test_identifiant_absent(self):
        for value in (None, "", "abc sur mesure", "0"):
            with self.assertRaises(ResolutionError):
                resolve({**MATCH, "I": value})

    def test_equipes_manquantes(self):
        with self.assertRaises(ResolutionError):
            resolve({**MATCH, "O1": ""})
        with self.assertRaises(ResolutionError):
            resolve({**MATCH, "O2": None})

    def test_match_non_dict(self):
        with self.assertRaises(ResolutionError):
            resolve(["Barcelone", "Roma"])

    def test_ligue_de_repli(self):
        self.assertEqual(resolve({**MATCH, "LE": None}).league, "FC 26. 5x5 Rush. Superligue")
        self.assertEqual(resolve({**MATCH, "LE": "", "L": ""}).league, "Football virtuel")

    def test_coup_envoi_absent_ou_illisible(self):
        self.assertIsNone(resolve({**MATCH, "S": None}).kickoff)
        self.assertIsNone(parse_kickoff("dimanche"))
        self.assertIsNone(parse_kickoff(None))


class TestNoms(unittest.TestCase):
    def test_accents_et_casse(self):
        self.assertEqual(normalise_name("Paris Saint-Germain"), "paris saint germain")
        self.assertEqual(normalise_name("Séville"), normalise_name("SEVILLE"))
        self.assertEqual(normalise_name("FC 26. 5x5 Rush. Суперлига"), "fc 26 5x5 rush")

    def test_noms_vides(self):
        self.assertEqual(normalise_name(None), "")
        self.assertEqual(normalise_name("  "), "")


class TestConflits(unittest.TestCase):
    def setUp(self):
        self.known = resolve(MATCH)

    def test_identique_sans_conflit(self):
        self.assertEqual(conflicts(resolve(MATCH), self.known), ())

    def test_equipes_differentes(self):
        other = resolve({**MATCH, "O1": "Chelsea", "O1I": 999})
        self.assertIn("identifiants d'équipes différents", conflicts(other, self.known))

    def test_noms_differents_sans_identifiants(self):
        base = {key: value for key, value in MATCH.items() if key not in ("O1I", "O2I")}
        other = resolve({**base, "O1": "Chelsea"})
        known = resolve(base)
        self.assertIn("noms d'équipes différents", conflicts(other, known))

    def test_coup_envoi_decale(self):
        other = resolve({**MATCH, "S": MATCH["S"] + 13 * 3600})
        reasons = conflicts(other, self.known)
        self.assertTrue(any("coup d'envoi décalé" in reason for reason in reasons))

    def test_same_fixture(self):
        self.assertTrue(same_fixture(resolve(MATCH), self.known))
        self.assertFalse(same_fixture(resolve({**MATCH, "O1": "Chelsea", "O1I": 999}), self.known))
        self.assertEqual(self.known.fingerprint, resolve(MATCH).fingerprint)

    def test_meme_empreinte_autre_id(self):
        left = resolve({**MATCH, "I": 1})
        right = resolve({**MATCH, "I": 2})
        self.assertTrue(same_fixture(left, right))

    def test_empreinte_incomplete(self):
        self.assertNotEqual(resolve({**MATCH, "S": None}).fingerprint, "?||")


if __name__ == "__main__":
    unittest.main()
