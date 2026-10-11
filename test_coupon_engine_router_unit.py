import unittest

from coupon_engine_router import analyze_for_coupon, PredictionEngineError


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


if __name__ == "__main__":
    unittest.main()
