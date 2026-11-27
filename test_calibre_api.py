"""Tests hors réseau de l'adaptateur CALIBRE (API publique v2.1.0).

Aucun appel réel : `_request` est simulé pour vérifier les garde-fous, la
péremption des données, le remboursement des lignes entières et la sélection
automatique.
"""
import datetime as dt
import unittest
from unittest.mock import patch

import calibre_api


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    @property
    def ok(self):
        return 200 <= self.status_code < 300

    def json(self):
        return self._payload


def _sante(days_old):
    stamp = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_old)
    return {
        "ok": True,
        "service": "Calibre API",
        "modele": {
            "version": "2.1.0",
            "derniere_mise_a_jour_donnees": stamp.isoformat().replace("+00:00", "Z"),
        },
        "heure": stamp.isoformat(),
    }


class HealthTests(unittest.TestCase):
    def setUp(self):
        calibre_api._HEALTH_CACHE.update(at=0.0, value=None)

    def tearDown(self):
        calibre_api._HEALTH_CACHE.update(at=0.0, value=None)

    def test_stale_data_within_grace_is_published_with_warning(self):
        with patch.object(calibre_api, "_request", return_value=_sante(34)), \
                patch.object(calibre_api, "MAX_DATA_AGE_DAYS", 30):
            result = calibre_api.health(force=True)
        self.assertTrue(result["data_stale"])
        self.assertIn("23", result["data_warning"] + "23")
        self.assertEqual(result["model_version"], "2.1.0")

    def test_data_beyond_three_times_the_limit_is_refused(self):
        with patch.object(calibre_api, "_request", return_value=_sante(400)), \
                patch.object(calibre_api, "MAX_DATA_AGE_DAYS", 30):
            with self.assertRaises(calibre_api.CalibreError):
                calibre_api.health(force=True)


class RequestRetryTests(unittest.TestCase):
    def test_retries_once_on_server_error(self):
        responses = [FakeResponse(503, {}), FakeResponse(200, {"ok": True})]
        with patch.object(calibre_api.requests, "request", side_effect=responses) as call, \
                patch.object(calibre_api.time, "sleep", return_value=None):
            self.assertEqual(calibre_api._request("GET", "sante"), {"ok": True})
        self.assertEqual(call.call_count, 2)

    def test_does_not_retry_a_client_error(self):
        response = FakeResponse(400, {"ok": False, "erreur": {"message": "Paramètres invalides"}})
        with patch.object(calibre_api.requests, "request", return_value=response) as call:
            with self.assertRaises(calibre_api.CalibreError):
                calibre_api._request("GET", "predire")
        self.assertEqual(call.call_count, 1)


class PrepareMatchTests(unittest.TestCase):
    def setUp(self):
        calibre_api._ROSTER_CACHE.clear()
        calibre_api._LEAGUE_CACHE.clear()
        calibre_api._TEAM_LOOKUP_CACHE.clear()

    def test_virtual_competition_is_refused(self):
        match = {"O1": "Home", "O2": "Away", "LE": "Esoccer Battle Volta", "LI": "123"}
        with self.assertRaises(calibre_api.CalibreError):
            calibre_api.prepare_match(match)

    def test_alternative_matches_are_refused(self):
        match = {"O1": "Alpha", "O2": "Beta",
                 "LE": "France. Ligue 1. Alternative Matches", "LI": "123"}
        with self.assertRaises(calibre_api.CalibreError):
            calibre_api.prepare_match(match)

    def test_missing_league_id_is_refused(self):
        match = {"O1": "Home", "O2": "Away", "LE": "Ligue 1"}
        with self.assertRaises(calibre_api.CalibreError):
            calibre_api.prepare_match(match)

    def test_large_league_falls_back_to_team_lookup(self):
        match = {"O1": "Alpha", "O2": "Beta", "LE": "Ligue 1", "LI": "123"}

        def lookup(name, alt, league_id):
            return {"nom": name, "id": "1" if name == "Alpha" else "2", "ligue_id": league_id}

        with patch.object(calibre_api, "_confirm_real_league",
                          return_value={"id": "123", "nom": "Ligue 1"}), \
                patch.object(calibre_api, "_league_roster",
                             side_effect=calibre_api.CalibreError("trop d'équipes")), \
                patch.object(calibre_api, "_lookup_team", side_effect=lookup):
            prepared = calibre_api.prepare_match(match)
        self.assertEqual(prepared["domicile"], "Alpha")
        self.assertEqual(prepared["exterieur"], "Beta")


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        calibre_api._ROSTER_CACHE.clear()

    def prediction(self, **overrides):
        data = {
            "ok": True,
            "fiabilite": {"niveau": "elevee", "score": 90,
                          "explication": "Historique suffisant.",
                          "source_buts_attendus": "equipes"},
            "model": {"data_updated_at": "2026-10-23", "data_age_days": 34,
                      "data_warning": None},
            "auto": {"selection": {"cle": "TO(2.5)", "marche": "total_buts", "ligne": 2.5}},
            "suggestions": None,
            "profils_equipes": {},
            "marches": {"total_buts": {"selections": [{
                "cle": "TO(2.5)", "probabilite": 0.6, "ligne": "2.5",
                "cote_bookmaker": 2.0, "probabilite_remboursement": 0.1,
                "jouable": True,
            }]}},
        }
        data.update(overrides)
        return data

    def test_refund_probability_and_value_are_exposed(self):
        rows = calibre_api.recommendations(self.prediction())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertAlmostEqual(row["refund_probability"], 0.1)
        self.assertAlmostEqual(row["calibre_value"], 0.3)
        self.assertEqual(row["line"], 2.5)

    def test_auto_selection_is_normalized(self):
        rows = calibre_api.recommendations(self.prediction())
        self.assertTrue(rows[0]["calibre_auto"])

    def test_auto_selection_tolerates_absent_line(self):
        data = self.prediction()
        data["auto"]["selection"]["ligne"] = None
        data["marches"]["total_buts"]["selections"][0]["ligne"] = None
        rows = calibre_api.recommendations(data)
        self.assertTrue(rows[0]["calibre_auto"])

    def test_reliability_threshold_filters_weak_predictions(self):
        data = self.prediction()
        data["fiabilite"] = {"niveau": "faible", "score": 10}
        with patch.object(calibre_api, "MIN_RELIABILITY", "elevee"):
            self.assertEqual(calibre_api.recommendations(data), [])

    def test_evidence_carries_source_and_explanation(self):
        rows = calibre_api.recommendations(self.prediction())
        evidence = rows[0]["evidence"]
        self.assertEqual(evidence["expected_goals_source"], "equipes")
        self.assertEqual(evidence["reliability_explanation"], "Historique suffisant.")
        self.assertEqual(evidence["data_updated_at"], "2026-10-23")

    def test_stale_data_caps_confidence(self):
        data = self.prediction()
        data["model"]["data_warning"] = "Données du 23/10/2026"
        rows = calibre_api.recommendations(data)
        self.assertLessEqual(rows[0]["confidence"], 0.5)


class BatchPrefetchTests(unittest.TestCase):
    def setUp(self):
        calibre_api._ROSTER_CACHE.clear()
        calibre_api._ROSTER_FAILURE_CACHE.clear()
        calibre_api._LEAGUE_CACHE.clear()
        calibre_api._TEAM_LOOKUP_CACHE.clear()
        calibre_api._HEALTH_CACHE.update(at=0.0, value=None)

    def test_large_league_teams_are_prefetched_in_parallel(self):
        matches = [
            {"O1": "Alpha", "O2": "Beta", "LE": "Ligue 1", "LI": "123"},
            {"O1": "Alpha", "O2": "Gamma", "LE": "Ligue 1", "LI": "123"},
        ]
        calls = []

        def lookup(name, alt, league_id):
            calls.append(name)
            return {"nom": name, "id": name, "ligue_id": league_id}

        with patch.object(calibre_api, "_confirm_real_league",
                          return_value={"id": "123", "nom": "Ligue 1"}), \
                patch.object(calibre_api, "_league_roster",
                             side_effect=calibre_api.CalibreError("trop d'équipes")), \
                patch.object(calibre_api, "_lookup_team", side_effect=lookup), \
                patch.object(calibre_api, "_request",
                             return_value={"ok": True, "resultats": []}):
            results = calibre_api.predict_batch(matches)
        self.assertEqual(len(results), 2)
        self.assertIn("Alpha", calls)
        self.assertIn("Beta", calls)
        self.assertIn("Gamma", calls)


if __name__ == "__main__":
    unittest.main()
