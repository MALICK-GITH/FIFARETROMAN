"""Tests hors réseau de l'adaptateur du moteur Solana PES."""

import unittest
from unittest import mock

import solana_pes_api


def _row(group, type_id, **extra):
    row = {"group": group, "type": type_id, "probability": 0.5, "fairOdds": 2.0}
    row.update(extra)
    return row


def _payload():
    return {
        "engine": {"name": "Solana PES", "version": "1.0.0"},
        "source": "coldbet",
        "fetchedAt": "2026-11-19T04:27:24.714Z",
        "games": [{
            "game": {"id": 772170087},
            "prediction": {
                "state": {"status": "prematch"},
                "markets": [
                    _row("temps_reglementaire", 1, probability=0.3014, fairOdds=3.318, odds=2.904),
                    _row("temps_reglementaire", 3, probability=0.4665, fairOdds=2.144, odds=2.12),
                    _row("tirs", 1, probability=0.3676, fairOdds=2.72, odds=3.07, value=True),
                    _row("temps_reglementaire", 9, param=2.5, probability=0.6152, fairOdds=1.626, odds=1.59),
                    _row("temps_reglementaire", 9, param=3.5, probability=0.31, fairOdds=3.2),
                    _row("temps_reglementaire", 7, param=-1.5, probability=0.1346, fairOdds=7.429),
                    _row("temps_reglementaire", 731, score="3-4", probability=0.004, fairOdds=250.0),
                    _row("temps_reglementaire", 731, score="1-0", probability=0.2, fairOdds=5.0),
                    _row("temps_reglementaire", 731, score="0-0", probability=0.08, fairOdds=12.5),
                    # Doublon : la première ligne rencontrée gagne.
                    _row("temps_reglementaire", 1, probability=0.9, fairOdds=1.11),
                    # Sans probabilité exploitable : ignorée.
                    _row("temps_reglementaire", 4, probability=0.0, fairOdds=0),
                    # Sélection qui n'a pas de cote dans le flux : conservée,
                    # la probabilité reste valable même sans prix.
                    _row("temps_reglementaire", 182, probability=0.5023, fairOdds=1.991),
                ],
            },
        }],
    }


class LiveTest(unittest.TestCase):
    def setUp(self):
        solana_pes_api._LIVE_CACHE.update(at=0.0, value=None)

    def test_indexe_par_identifiant_de_match(self):
        with mock.patch.object(solana_pes_api, "_get", return_value=_payload()) as get:
            feed = solana_pes_api.live()
        self.assertEqual(get.call_args.args[0], "live")
        self.assertEqual(get.call_args.args[1], {"source": "coldbet"})
        self.assertEqual(list(feed["index"]), ["772170087"])
        self.assertEqual(feed["engine"]["version"], "1.0.0")
        self.assertEqual(feed["index"]["772170087"]["state"], "prematch")

    def test_groupe_tirs_jamais_lu(self):
        with mock.patch.object(solana_pes_api, "_get", return_value=_payload()):
            feed = solana_pes_api.live()
        entry = feed["index"]["772170087"]
        # V1 (temps réglementaire) reste 30,1 %, pas les 36,8 % des tirs.
        self.assertAlmostEqual(solana_pes_api.lookup(entry, 1, None)["probability"], 0.3014)

    def test_lignes_et_handicap_par_parametre(self):
        with mock.patch.object(solana_pes_api, "_get", return_value=_payload()):
            entry = solana_pes_api.live()["index"]["772170087"]
        self.assertAlmostEqual(solana_pes_api.lookup(entry, 9, 3.5)["probability"], 0.31)
        self.assertAlmostEqual(solana_pes_api.lookup(entry, 7, -1.5)["probability"], 0.1346)
        self.assertIsNone(solana_pes_api.lookup(entry, 9, 1.5))

    def test_score_exact_decode_depuis_le_flux(self):
        with mock.patch.object(solana_pes_api, "_get", return_value=_payload()):
            entry = solana_pes_api.live()["index"]["772170087"]
        self.assertAlmostEqual(solana_pes_api.lookup(entry, 731, 3.004)["probability"], 0.004)
        self.assertAlmostEqual(solana_pes_api.lookup(entry, 731, 1.0)["probability"], 0.2)
        # Paramètre absent = 0-0 dans le flux.
        self.assertAlmostEqual(solana_pes_api.lookup(entry, 731, None)["probability"], 0.08)

    def test_probabilites_invalides_ecartees(self):
        with mock.patch.object(solana_pes_api, "_get", return_value=_payload()):
            entry = solana_pes_api.live()["index"]["772170087"]
        self.assertIsNone(solana_pes_api.lookup(entry, 4, None))

    def test_cache_une_minute(self):
        with mock.patch.object(solana_pes_api, "_get", return_value=_payload()) as get:
            solana_pes_api.live()
            solana_pes_api.live()
        self.assertEqual(get.call_count, 1)

    def test_service_injoignable_leve_un_motif_clair(self):
        with mock.patch.object(solana_pes_api.requests, "get",
                               side_effect=solana_pes_api.requests.ConnectionError("hors ligne")):
            with self.assertRaises(solana_pes_api.SolanaPesError) as context:
                solana_pes_api.live()
        self.assertIn("injoignable", str(context.exception))

    def test_reponse_sans_liste_de_matchs(self):
        with mock.patch.object(solana_pes_api, "_get", return_value={"engine": {}}):
            with self.assertRaises(solana_pes_api.SolanaPesError):
                solana_pes_api.live()


class SelectionKeyTest(unittest.TestCase):
    def test_score_exact(self):
        self.assertEqual(solana_pes_api.selection_key(731, 3.004), (731, "3-4"))
        self.assertEqual(solana_pes_api.selection_key(731, 1.0), (731, "1-0"))
        self.assertEqual(solana_pes_api.selection_key(731, None), (731, "0-0"))

    def test_parametres_numeriques(self):
        self.assertEqual(solana_pes_api.selection_key(9, 2.5), (9, 2.5))
        self.assertEqual(solana_pes_api.selection_key(7, -1.5), (7, -1.5))
        self.assertEqual(solana_pes_api.selection_key(11273, 2), (11273, 2.0))
        self.assertEqual(solana_pes_api.selection_key(1, None), (1, None))

    def test_type_invalide(self):
        self.assertIsNone(solana_pes_api.selection_key("x", 1))
        self.assertIsNone(solana_pes_api.selection_key(9, "abc"))


if __name__ == "__main__":
    unittest.main()
