import unittest

from coupon_engine_router import (
    PredictionEngineError, analyze_auto, analyze_for_coupon, auto_engine_note,
    auto_engine_order, is_redundant_total, pitch_market_for_filter, pitch_supports,
    prefer_pitch_label, quorum_ok, rank_for_coupon,
)


class CouponEngineRouterTests(unittest.TestCase):
    def setUp(self):
        self.match = {"I": 123, "O1": "A", "O2": "B", "L": "League", "S": 123456}
        self.calls = []

    def old(self, match):
        self.calls.append("old")
        return {"recommendations": [{"family": "1X2", "selection": "home",
                                     "probability": 0.6}], "providers": []}

    def oracx(self, *args):
        self.calls.append("oracxpred")
        return {"consensus": [{
            "status": "CONSENSUS_REACHED", "family": "PARITY",
            "top_selection": "odd", "consensus_probability": 0.62,
            "contributing_providers": ["p1", "p2"],
        }], "providers": [], "providers_with_data": 2}

    def master(self, **kwargs):
        self.calls.append("master")
        return {"markets": [{
            "status": "CONSENSUS", "family": "EXACT_SCORE", "pick": "2-1",
            "probability": 0.28, "providers": ["p1", "p2"],
        }], "providers": [], "correlation": {"activeProviders": 2}}

    def route(self, engine):
        return analyze_for_coupon(
            self.match, engine, old_analyzer=self.old,
            oracxpred_analyzer=self.oracx, master_predictor=self.master,
        )

    def test_each_mode_calls_only_its_requested_engine(self):
        for engine in ("old", "oracxpred", "master"):
            with self.subTest(engine=engine):
                self.calls.clear()
                result = self.route(engine)
                self.assertEqual(self.calls, [engine])
                self.assertEqual(result["requested_engine"], engine)
                self.assertEqual(result["actual_engine"], engine)
                self.assertFalse(result["fallback_used"])
                self.assertEqual(result["status"], "success")

    def test_oracxpred_preserves_parity_market(self):
        result = self.route("oracxpred")
        self.assertEqual(result["recommendations"][0]["family"], "pair / impair")

    def test_master_maps_probability_percent_and_exact_score(self):
        result = self.route("master")
        self.assertEqual(result["recommendations"][0]["family"], "score exact")
        self.assertAlmostEqual(result["recommendations"][0]["probability"], 0.28)

    def test_unknown_engine_is_rejected_without_calling_any_engine(self):
        with self.assertRaises(ValueError):
            self.route("made-up")
        self.assertEqual(self.calls, [])

    def test_engine_exception_is_controlled_and_identified(self):
        def failing(*args, **kwargs):
            self.calls.append("master")
            raise TimeoutError("private provider details")

        with self.assertRaises(PredictionEngineError) as caught:
            analyze_for_coupon(self.match, "master", old_analyzer=self.old,
                               oracxpred_analyzer=self.oracx, master_predictor=failing)
        self.assertEqual(self.calls, ["master"])
        self.assertNotIn("private provider details", str(caught.exception))

    def test_each_engine_failure_is_reported_without_fallback(self):
        for engine in ("old", "oracxpred", "master"):
            with self.subTest(engine=engine):
                self.calls.clear()
                def fail_old(_match):
                    self.calls.append("old")
                    raise TimeoutError("provider down")
                def fail_oracx(*args):
                    self.calls.append("oracxpred")
                    raise TimeoutError("provider down")
                def fail_master(**kwargs):
                    self.calls.append("master")
                    raise TimeoutError("provider down")
                with self.assertRaises(PredictionEngineError):
                    analyze_for_coupon(self.match, engine, old_analyzer=fail_old,
                                       oracxpred_analyzer=fail_oracx,
                                       master_predictor=fail_master)
                self.assertEqual(self.calls, [engine])

    def test_invalid_probabilities_are_not_returned(self):
        def malformed(**kwargs):
            return {"markets": [{"status": "CONSENSUS", "family": "1X2",
                                  "pick": "1", "probability": float("nan")} ]}

        result = analyze_for_coupon(self.match, "master", old_analyzer=self.old,
                                    oracxpred_analyzer=self.oracx,
                                    master_predictor=malformed)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["recommendations"], [])


class QuorumTests(unittest.TestCase):
    """A leg is playable on two concordant engines, or on one measured proof."""

    def test_two_providers_are_enough_without_any_proof(self):
        self.assertTrue(quorum_ok({"provider_count": 2}))

    def test_single_provider_without_proof_is_refused(self):
        self.assertFalse(quorum_ok({"provider_count": 1}))

    def test_single_provider_with_a_declared_proof_is_accepted(self):
        self.assertTrue(quorum_ok({"provider_count": 1, "single_source_ok": True}))

    def test_no_provider_and_nothing_to_accept(self):
        for item in ({}, {"provider_count": 0, "single_source_ok": True}, None, "pitch"):
            with self.subTest(item=item):
                self.assertFalse(quorum_ok(item))


class CouponSelectionTests(unittest.TestCase):
    """The two rules that decide which admissible leg actually enters the coupon."""

    def test_a_total_line_taken_for_a_league_is_not_offered_again(self):
        taken = {("FC 24. 4x4. Championnat d'Angleterre", 13.5, "over")}
        self.assertTrue(is_redundant_total(
            {"family": "Total de buts", "line": 13.5, "selection": "Over"},
            "FC 24. 4x4. Championnat d'Angleterre", taken))
        self.assertFalse(is_redundant_total(
            {"family": "Total de buts", "line": 15.5, "selection": "over"},
            "FC 24. 4x4. Championnat d'Angleterre", taken))
        # Une autre ligue garde sa propre table : rien n'est filtré ici.
        self.assertFalse(is_redundant_total(
            {"family": "Total de buts", "line": 13.5, "selection": "over"},
            "FC 26. Germany Championship", taken))

    def test_markets_that_depend_on_the_teams_are_never_blocked(self):
        taken = {("Ligue", 13.5, "over")}
        for item in ({"family": "1X2", "selection": "home"},
                    {"family": "Pair / impair", "selection": "pair"},
                    {"family": "Score exact", "selection": "2-1"}):
            self.assertFalse(is_redundant_total(item, "Ligue", taken))

    def test_a_proven_leg_is_chosen_on_its_real_edge(self):
        # 75 % payé 1,20 rapporte moins que 69 % payé 1,65.
        rows = [{"family": "Total de buts", "selection": "under", "line": 16.5,
                 "probability": 0.75, "book_odds": 1.2, "evidence": {"kind": "erreur moyenne"}},
                {"family": "Total de buts", "selection": "over", "line": 13.5,
                 "probability": 0.69, "book_odds": 1.65, "evidence": {"kind": "erreur moyenne"}}]
        self.assertEqual(rank_for_coupon(rows, prefer_edge=True)["line"], 13.5)
        # Sans preuve, l'ordre historique reste la probabilité la plus haute.
        self.assertEqual(rank_for_coupon(rows)["line"], 16.5)

    def test_an_unpriced_proven_leg_never_beats_a_priced_one(self):
        rows = [{"family": "1X2", "selection": "home", "probability": 0.6,
                 "evidence": {"kind": "précision"}},
                {"family": "1X2", "selection": "away", "probability": 0.5,
                 "book_odds": 2.4, "evidence": {"kind": "précision"}}]
        chosen = rank_for_coupon(rows, prefer_edge=True)
        self.assertEqual(chosen["selection"], "away")

    def test_the_score_exact_preference_survives_without_a_proof(self):
        rows = [{"family": "Score exact", "selection": "2-1", "probability": 0.2,
                 "book_odds": 9.0},
                {"family": "1X2", "selection": "home", "probability": 0.8}]
        self.assertEqual(rank_for_coupon(rows, score_exact_market=True)["family"], "Score exact")

    def test_nothing_and_garbage_are_handled(self):
        self.assertIsNone(rank_for_coupon([]))
        self.assertIsNone(rank_for_coupon(None))
        self.assertIsNone(rank_for_coupon(["", None]))



def _proven_accuracy():
    return {"available": True, "reliable": True,
            "backtest": {"model_acc": 0.532, "baseline_acc": 0.428, "p_value": 0.00087}}


def _proven_error():
    return {"available": True, "reliable": True,
            "backtest": {"model_mae": 2.627, "baseline_mae": 2.706, "diff_ci_low": 0.0289}}


def _unproven():
    return {"available": True, "reliable": True,
            "backtest": {"model_acc": 0.50, "baseline_acc": 0.49, "p_value": 0.42}}


def _reliability(**markets):
    return {"known": True, "markets": markets}


class AutoEngineOrderTests(unittest.TestCase):
    """Auto picks the best tool per fixture, and says why it skipped one."""

    def test_the_coupon_filter_says_which_pitch_market_matters(self):
        self.assertEqual(pitch_market_for_filter("1X2"), "1x2")
        self.assertEqual(pitch_market_for_filter("Over / Under"), "total")
        self.assertEqual(pitch_market_for_filter("Pair / Impair"), "odd_even")
        self.assertEqual(pitch_market_for_filter("Score exact"), "exact_score")
        self.assertEqual(pitch_market_for_filter("Auto", "Vainqueur 1X2"), "1x2")
        self.assertEqual(pitch_market_for_filter("Auto", "Total de buts"), "total")
        self.assertEqual(pitch_market_for_filter("Auto", "Automatique (meilleure valeur)"), "*")
        self.assertEqual(pitch_market_for_filter("Jouables ≥1.50"), "*")

    def test_a_filter_the_service_cannot_serve_never_reaches_pitch(self):
        for market, auto_type in (("Auto", "Double chance"),
                                  ("Auto", "Les deux marquent"),
                                  ("Auto", "Handicap"),
                                  ("Auto", "Total individuel domicile")):
            with self.subTest(market=market, auto_type=auto_type):
                self.assertIsNone(pitch_market_for_filter(market, auto_type))
                everything = _reliability(**{name: _proven_accuracy() for name in
                                             ("1x2", "total", "odd_even", "exact_score")})
                self.assertFalse(pitch_supports(market, auto_type, everything))
                self.assertEqual(auto_engine_order(market, auto_type, everything),
                                 ["oracxpred", "old"])

    def test_an_unknown_league_never_invokes_pitch(self):
        for reliability in (None, {}, {"known": False, "markets": {}}, "garbage"):
            with self.subTest(reliability=reliability):
                self.assertEqual(auto_engine_order("1X2", None, reliability),
                                 ["oracxpred", "old"])

    def test_a_proven_market_puts_pitch_first(self):
        self.assertEqual(
            auto_engine_order("1X2", None, _reliability(**{"1x2": _proven_accuracy()})),
            ["pitch", "oracxpred", "old"])

    def test_a_reliable_flag_without_a_battle_is_not_a_proof(self):
        self.assertEqual(
            auto_engine_order("1X2", None, _reliability(**{"1x2": _unproven()})),
            ["oracxpred", "old"])

    def test_the_total_proof_uses_the_improvement_interval(self):
        self.assertEqual(
            auto_engine_order("Over / Under", None,
                              _reliability(**{"total": _proven_error()})),
            ["pitch", "oracxpred", "old"])
        weak = {"available": True, "reliable": True,
                "backtest": {"model_mae": 1.1, "baseline_mae": 1.25, "diff_ci_low": 0.0}}
        self.assertEqual(auto_engine_order("Over / Under", None,
                                           _reliability(**{"total": weak})),
                         ["oracxpred", "old"])

    def test_auto_mode_accepts_any_market_proven_on_the_league(self):
        proven_total = _reliability(**{"total": _proven_error(),
                                       "1x2": _unproven()})
        self.assertEqual(auto_engine_order("Auto", "Automatique (meilleure valeur)",
                                           proven_total),
                         ["pitch", "oracxpred", "old"])
        self.assertEqual(auto_engine_order("1X2", None, proven_total),
                         ["oracxpred", "old"])

    def test_master_is_never_automatic(self):
        everything = _reliability(**{name: _proven_accuracy() for name in
                                     ("1x2", "total", "odd_even", "exact_score")})
        for market, auto_type in (("1X2", None), ("Over / Under", None),
                                  ("Auto", "Automatique (meilleure valeur)"),
                                  ("Score exact", None)):
            with self.subTest(market=market):
                self.assertNotIn("master", auto_engine_order(market, auto_type, everything))

    def test_the_note_names_the_engine_that_was_kept(self):
        self.assertIn("Pitch Oracle retenu",
                      auto_engine_note(["pitch", "oracxpred", "old"], "pitch"))
        self.assertIn("Pitch Oracle sans sélection admissible",
                      auto_engine_note(["pitch", "oracxpred", "old"], "oracxpred"))
        self.assertIn("Précis retenu",
                      auto_engine_note(["pitch", "oracxpred", "old"], "oracxpred"))
        self.assertIn("Pitch Oracle écarté",
                      auto_engine_note(["oracxpred", "old"], "oracxpred", "1X2"))
        note = auto_engine_note(["oracxpred", "old"], "old", "1X2")
        self.assertIn("Précis sans sélection admissible", note)
        self.assertIn("Rapide retenu", note)
        # Un filtre que le service ne publie pas n'est pas un manque de preuve.
        self.assertIn("ne couvre pas ce marché",
                      auto_engine_note(["oracxpred", "old"], "oracxpred",
                                       "Auto", "Double chance"))
        self.assertIn("Aucune sélection",
                      auto_engine_note(["pitch", "oracxpred", "old"], None))


class AutoAnalysisTests(unittest.TestCase):
    """The Auto loop keeps the first usable answer and records every attempt."""

    match = {"I": 42, "O1": "A", "O2": "B", "L": "League", "S": 123456}

    def run_auto(self, answers, usable, reliability=None):
        self.calls = []

        def analyze(engine):
            self.calls.append(engine)
            return dict(answers[engine], actual_engine=engine)

        return analyze_auto(
            self.match, market="1X2", auto_type=None, reliability=reliability,
            analyze=analyze, is_usable=usable)

    def test_the_first_usable_engine_wins_and_the_later_ones_are_not_called(self):
        answers = {
            "pitch": {"engine": "Pitch Oracle", "status": "unavailable",
                      "recommendations": [], "unavailable_reason": "aucun marché"},
            "oracxpred": {"engine": "ORACXPRED", "status": "success",
                          "recommendations": [{"family": "1X2", "selection": "home"}]},
            "old": {"engine": "Rapide · APIs", "status": "success",
                    "recommendations": [{"family": "1X2", "selection": "away"}]},
        }
        proven = _reliability(**{"1x2": _proven_accuracy()})
        result = self.run_auto(answers, lambda answer: bool(answer["recommendations"]),
                               proven)
        self.assertEqual(self.calls, ["pitch", "oracxpred"])
        self.assertEqual(result["auto_engine"], "oracxpred")
        self.assertEqual(result["actual_engine"], "oracxpred")
        self.assertEqual([row["usable"] for row in result["auto_attempts"]], [False, True])
        self.assertEqual(result["auto_attempts"][0]["reason"], "aucun marché")
        self.assertIn("Précis retenu", result["auto_reason"])

    def test_no_usable_leg_keeps_the_broadest_analysis_for_diagnostics(self):
        answers = {
            "oracxpred": {"engine": "ORACXPRED", "status": "unavailable",
                          "recommendations": [], "error": "panne"},
            "old": {"engine": "Rapide · APIs", "status": "unavailable",
                    "recommendations": [], "unavailable_reason": "aucun consensus"},
        }
        result = self.run_auto(answers, lambda answer: False)
        self.assertEqual(self.calls, ["oracxpred", "old"])
        self.assertIsNone(result["auto_engine"])
        self.assertEqual(result["engine"], "Rapide · APIs")
        self.assertEqual(len(result["auto_attempts"]), 2)
        self.assertIn("Aucune sélection", result["auto_reason"])

    def test_master_is_never_called_even_when_everything_else_is_empty(self):
        answers = {
            "pitch": {"engine": "Pitch Oracle", "recommendations": []},
            "oracxpred": {"engine": "ORACXPRED", "recommendations": []},
            "old": {"engine": "Rapide · APIs", "recommendations": []},
        }
        self.run_auto(answers, lambda answer: False,
                      _reliability(**{"1x2": _proven_accuracy()}))
        self.assertEqual(self.calls, ["pitch", "oracxpred", "old"])
        self.assertNotIn("master", self.calls)


PITCH_ANSWER = {
    "status": "ok", "league": "FC 24. 4x4. Championnat d'Angleterre",
    "family": "cycle10", "model_version": "20261103221414",
    "history": {"home_matches": 10, "away_matches": 10},
    "markets": {
        "1x2": {"available": True, "reliable": True, "source": "model", "pick": "2",
                "probs": {"1": 0.4115, "2": 0.523, "X": 0.0655},
                "backtest": {"reliable": True, "model_acc": 0.532, "baseline_acc": 0.428,
                             "p_value": 0.00087}},
        # Marché « fiable » mais mesuré en erreur moyenne : aucune p_value.
        "total": {"available": True, "reliable": True, "source": "model", "expected": 14.5,
                  "lines": [{"line": line, "over": over, "under": round(1 - over, 4)} for line, over in (
                      (0.5, 0.9978), (12.5, 0.7889), (13.5, 0.6903), (14.5, 0.5464),
                      (15.5, 0.3991), (24.5, 0.0014), (25.5, 0.0002))],
                  "backtest": {"reliable": True, "model_mae": 2.627, "baseline_mae": 2.706,
                               "diff_ci_low": 0.0289}},
        "odd_even": {"available": True, "reliable": False, "source": "model", "pick": "impair",
                     "probs": {"pair": 0.4508, "impair": 0.5492},
                     "backtest": {"reliable": False, "model_acc": 0.526, "baseline_acc": 0.51,
                                  "p_value": 0.18}},
        "exact_score": {"available": True, "reliable": False, "source": "model",
                        "method": "poisson_regression",
                        "top5": [{"score": "2:1", "prob": 0.0745}, {"score": "3:1", "prob": 0.0744}],
                        "backtest": {"reliable": False, "model_top1_acc": 0.084,
                                     "baseline_top1_acc": 0.098, "p_value": 0.85}},
    },
}


class PitchOracleEngineTests(unittest.TestCase):
    """Pitch Oracle is one league model: its proof replaces the missing accord."""

    def setUp(self):
        self.match = {"I": 7, "O1": "Aston Villa", "O2": "Newcastle",
                      "L": "FC 24. 4x4. Championnat d'Angleterre", "S": 123456}
        self.calls = []

    def answer(self, _match):
        self.calls.append("pitch")
        return PITCH_ANSWER

    def route(self, predictor=None):
        return analyze_for_coupon(
            self.match, "pitch", old_analyzer=lambda m: {},
            oracxpred_analyzer=lambda *a: {}, master_predictor=lambda **k: {},
            pitch_predictor=predictor if predictor is not None else self.answer,
        )

    def test_only_the_requested_engine_is_called(self):
        result = self.route()
        self.assertEqual(self.calls, ["pitch"])
        self.assertEqual(result["engine"], "Pitch Oracle")
        self.assertEqual(result["actual_engine"], "pitch")
        self.assertFalse(result["fallback_used"])
        self.assertEqual(result["status"], "success")

    def test_markets_without_a_battle_are_not_proposed(self):
        families = [row["family"] for row in self.route()["recommendations"]]
        # pair / impair et score exact sont déclarés non fiables par le service.
        self.assertIn("1X2", families)
        self.assertIn("Total de buts", families)
        self.assertNotIn("Pair / impair", families)
        self.assertNotIn("Score exact", families)

    def test_the_service_pick_wins_over_the_local_maximum(self):
        row = next(r for r in self.route()["recommendations"] if r["family"] == "1X2")
        self.assertEqual(row["selection"], "away")
        self.assertAlmostEqual(row["probability"], 0.523)

    def test_unplayable_total_lines_are_never_proposed(self):
        totals = [r for r in self.route()["recommendations"] if r["family"] == "Total de buts"]
        self.assertTrue(totals)
        for row in totals:
            self.assertTrue(0.2 <= row["probability"] <= 0.8, row)
            self.assertIn(row["line"], (12.5, 13.5, 14.5, 15.5))

    def test_each_leg_carries_the_proof_that_replaces_the_agreement(self):
        for row in self.route()["recommendations"]:
            self.assertTrue(quorum_ok(row))
            self.assertEqual(row["provider_count"], 1)
            self.assertEqual(row["providers"], ["Pitch Oracle"])
            self.assertEqual(row["evidence"]["source"], "Pitch Oracle · backtest")
        winner = next(r for r in self.route()["recommendations"] if r["family"] == "1X2")
        self.assertAlmostEqual(winner["evidence"]["p_value"], 0.00087)
        self.assertAlmostEqual(winner["evidence"]["model_accuracy"], 0.532)
        total = next(r for r in self.route()["recommendations"] if r["family"] == "Total de buts")
        self.assertEqual(total["evidence"]["kind"], "erreur moyenne")
        self.assertEqual(total["evidence"]["model_error"], 2.627)
        self.assertEqual(total["evidence"]["baseline_error"], 2.706)
        self.assertAlmostEqual(total["evidence"]["improvement"], 2.706 - 2.627, places=4)
        self.assertIsNone(total["evidence"]["model_accuracy"])

    def test_a_reliable_flag_without_a_battle_is_still_refused(self):
        weak = {
            "status": "ok", "markets": {"1x2": {
                "available": True, "reliable": True, "pick": "1", "probs": {"1": 0.6},
                "backtest": {"reliable": True, "model_acc": 0.5, "baseline_acc": 0.49,
                             "p_value": 0.42}}}}
        result = self.route(lambda _match: weak)
        self.assertEqual(result["recommendations"], [])
        self.assertEqual(result["status"], "unavailable")
        # La cause affichée doit être la vraie : pas de preuve, pas un souci de quorum.
        self.assertIn("aucun marché de cette ligue", result["unavailable_reason"])
        self.assertFalse(quorum_ok({"provider_count": 1, "single_source_ok": False}))

    def test_an_answer_without_any_market_says_so(self):
        result = self.route(lambda _match: {"status": "ok"})
        self.assertEqual(result["recommendations"], [])
        self.assertIn("aucun marché", result["unavailable_reason"])

    def test_a_positive_improvement_interval_is_a_valid_proof(self):
        answer = {"status": "ok", "markets": {"total": {
            "available": True, "reliable": True, "expected": 2.6,
            "lines": [{"line": 2.5, "over": 0.55, "under": 0.45}],
            "backtest": {"reliable": True, "model_mae": 1.1, "baseline_mae": 1.25,
                         "diff_ci_low": 0.04}}}}
        row = self.route(lambda _match: answer)["recommendations"][0]
        self.assertEqual(row["family"], "Total de buts")
        self.assertEqual(row["selection"], "over")
        self.assertEqual(row["evidence"]["kind"], "erreur moyenne")

    def test_an_interval_anchored_on_zero_proves_nothing(self):
        answer = {"status": "ok", "markets": {"total": {
            "available": True, "reliable": True, "expected": 2.6,
            "lines": [{"line": 2.5, "over": 0.55, "under": 0.45}],
            "backtest": {"reliable": True, "model_mae": 1.1, "baseline_mae": 1.25,
                         "diff_ci_low": -0.04}}}}
        self.assertEqual(self.route(lambda _match: answer)["recommendations"], [])

    def test_missing_service_is_a_controlled_engine_error(self):
        with self.assertRaises(PredictionEngineError):
            analyze_for_coupon(self.match, "pitch", old_analyzer=lambda m: {},
                               oracxpred_analyzer=lambda *a: {},
                               master_predictor=lambda **k: {})

    def test_other_modes_stay_callable_without_the_pitch_engine(self):
        # Les appels historiques du routeur ne connaissent pas Pitch Oracle.
        result = analyze_for_coupon(self.match, "old", old_analyzer=self.old_style,
                                    oracxpred_analyzer=lambda *a: {},
                                    master_predictor=lambda **k: {})
        self.assertEqual(result["requested_engine"], "old")

    def old_style(self, _match):
        return {"recommendations": [{"family": "1X2", "selection": "home",
                                     "probability": 0.6}], "providers": []}


class PitchLabelChoiceTests(unittest.TestCase):
    """Le même championnat peut être publié sous deux libellés, deux modèles."""

    FRENCH = "FC 26. Championnat d'Espagne"
    ENGLISH = "FC 26. Spain Championship"

    def reliability(self, n_matches, *proven):
        markets = {name: {"reliable": True, "available": True} for name in proven}
        markets.update({name: {"reliable": False, "available": True}
                        for name in ("1x2", "total", "odd_even", "exact_score")
                        if name not in proven})
        return {"n_matches": n_matches, "markets": markets}

    def choose(self, market, table):
        return prefer_pitch_label([self.FRENCH, self.ENGLISH], market, table.get)

    def test_1x2_goes_to_the_twin_that_proves_it(self):
        table = {self.FRENCH: self.reliability(81),
                 self.ENGLISH: self.reliability(4980, "1x2")}
        self.assertEqual(self.choose("1x2", table), self.ENGLISH)

    def test_exact_score_goes_to_the_only_twin_that_proves_it(self):
        table = {self.FRENCH: self.reliability(81, "exact_score"),
                 self.ENGLISH: self.reliability(4980, "1x2")}
        self.assertEqual(self.choose("exact_score", table), self.FRENCH)

    def test_any_market_prefers_the_broader_proof(self):
        table = {self.FRENCH: self.reliability(81, "exact_score"),
                 self.ENGLISH: self.reliability(4980, "1x2")}
        self.assertEqual(self.choose("*", table), self.ENGLISH)

    def test_without_any_proof_the_larger_training_wins(self):
        table = {self.FRENCH: self.reliability(81),
                 self.ENGLISH: self.reliability(4980)}
        self.assertEqual(self.choose("1x2", table), self.ENGLISH)

    def test_a_single_label_needs_no_service_call(self):
        calls = []
        chosen = prefer_pitch_label([self.FRENCH], "1x2", calls.append)
        self.assertEqual(chosen, self.FRENCH)
        self.assertEqual(calls, [])

    def test_missing_reliability_keeps_the_catalog_order(self):
        self.assertEqual(self.choose("1x2", {}), self.FRENCH)


if __name__ == "__main__":
    unittest.main()
