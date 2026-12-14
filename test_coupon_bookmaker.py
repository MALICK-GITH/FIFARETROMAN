import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import requests

import coupon_bookmaker as cb


class FakeResponse:
    def __init__(self, payload=None, status_code=200, headers=None):
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, handler=None, get_payload=None):
        self.headers = {}
        self.proxies = {}
        self.calls = []
        self.handler = handler
        self.get_payload = get_payload

    def get(self, url, timeout=None):
        self.calls.append(("GET", url, None))
        if isinstance(self.get_payload, Exception):
            raise self.get_payload
        return FakeResponse(self.get_payload if self.get_payload is not None else {"Value": []})

    def post(self, url, json=None, timeout=None, allow_redirects=None):
        self.calls.append(("POST", url, json))
        if self.handler:
            return self.handler(url, json)
        return FakeResponse({"Success": True, "Value": "ABC123"})


def coupon_handler(url, payload):
    if url.endswith("/SaveCoupon"):
        return FakeResponse({"Success": True, "Value": "M8K9T"})
    if url.endswith("/GetCoupon"):
        return FakeResponse({"Success": True, "Value": {"Events": [{}, {}]}})
    return FakeResponse({"Success": False, "Error": "inconnu"}, 404)


class SelectionMappingTests(unittest.TestCase):
    def test_1x2_uses_types_one_two_three(self):
        self.assertEqual(cb.selection_to_leg({"market": "1X2", "side": "HOME"})[0],
                         {"type": 1.0, "param": 0.0})
        self.assertEqual(cb.selection_to_leg({"market": "1X2", "side": "DRAW"})[0],
                         {"type": 2.0, "param": 0.0})
        self.assertEqual(cb.selection_to_leg({"market": "1X2", "side": "AWAY"})[0],
                         {"type": 3.0, "param": 0.0})

    def test_double_chance_uses_types_four_five_six(self):
        for side, expected in (("1X", 4), ("12", 5), ("X2", 6)):
            leg, reason = cb.selection_to_leg({"market": "Double chance", "side": side})
            self.assertIsNone(reason)
            self.assertEqual(leg, {"type": float(expected), "param": 0.0})

    def test_total_requires_and_forwards_the_line(self):
        leg, reason = cb.selection_to_leg(
            {"market": "Total de buts", "side": "OVER", "line": 2.5})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 9.0, "param": 2.5})

        leg, reason = cb.selection_to_leg(
            {"market": "Total de buts", "side": "UNDER", "line": 3.5})
        self.assertEqual(leg, {"type": 10.0, "param": 3.5})

        leg, reason = cb.selection_to_leg({"market": "Total de buts", "side": "OVER"})
        self.assertIsNone(leg)
        self.assertIn("ligne", reason)

    def test_btts_uses_the_official_types(self):
        self.assertEqual(cb.selection_to_leg({"market": "Les deux marquent", "side": "YES"})[0],
                         {"type": 180.0, "param": 0.0})
        self.assertEqual(cb.selection_to_leg({"market": "BTTS", "side": "NO"})[0],
                         {"type": 181.0, "param": 0.0})

    def test_handicap_forwards_the_signed_line(self):
        leg, reason = cb.selection_to_leg(
            {"market": "Handicap", "side": "HOME", "line": -1.5})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 7.0, "param": -1.5})

    def test_draw_no_bet_keeps_its_own_types(self):
        leg, reason = cb.selection_to_leg(
            {"market": "Remboursé si nul", "market_key": "1x2", "side": "AWAY"})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 8.0, "param": 0.0})

    def test_parity_and_score_are_refused_instead_of_guessed(self):
        leg, reason = cb.selection_to_leg({"market": "Pair / impair", "side": "PAIR"})
        self.assertIsNone(leg)
        self.assertIn("non compatible", reason)

        leg, reason = cb.selection_to_leg({"market": "Score exact", "side": "2-1"})
        self.assertIsNone(leg)
        self.assertIn("non compatible", reason)

    def test_pes_parity_uses_types_182_and_183(self):
        for side, expected in (("PAIR", 182), ("IMPAIR", 183)):
            with self.subTest(side=side):
                leg, reason = cb.selection_to_leg({
                    "market": "Total pair", "market_key": "parity",
                    "side": side, "prediction_engine": "Solana PES"})
                self.assertIsNone(reason)
                self.assertEqual(leg, {"type": float(expected), "param": 0.0})

    def test_pes_score_exact_forwards_the_packed_param(self):
        leg, reason = cb.selection_to_leg({
            "market": "Score exact", "market_key": "correct_score",
            "side": "3-4", "line": 3.004, "is_pes": True})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 731.0, "param": 3.004})

    def test_pes_score_exact_without_packed_line_is_refused(self):
        leg, reason = cb.selection_to_leg({
            "market": "Score exact", "market_key": "correct_score",
            "side": "3-4", "engine": "PES · cotes bookmaker"})
        self.assertIsNone(leg)
        self.assertIn("score exact", reason)

    def test_parity_and_score_rows_from_tracking_convert(self):
        picks = [
            SimpleNamespace(match_id="123", home="A", away="B", market="Total pair",
                            market_key="parity", side="PAIR", line=None,
                            book_odds=1.9, engine="Solana PES"),
            SimpleNamespace(match_id="456", home="C", away="D", market="Score exact",
                            market_key="correct_score", side="3-4", line=3.004,
                            book_odds=5.0, engine="PES · cotes bookmaker"),
        ]
        selections, errors = cb.selections_from_picks(picks)
        self.assertEqual(errors, [])
        self.assertEqual([(row["type"], row["param"]) for row in selections],
                         [(182, 0.0), (731, 3.004)])

    def test_selections_from_picks_reports_invalid_rows(self):
        picks = [
            SimpleNamespace(match_id="123", home="A", away="B", market="1X2",
                            market_key="1x2", side="HOME", line=None, book_odds=1.8),
            SimpleNamespace(match_id=None, home="C", away="D", market="1X2",
                            market_key="1x2", side="AWAY", line=None, book_odds=2.1),
            SimpleNamespace(match_id="789", home="E", away="F", market="Pair / impair",
                            market_key="parity", side="PAIR", line=None, book_odds=1.9),
        ]
        selections, errors = cb.selections_from_picks(picks)
        self.assertEqual(selections, [{"game_id": 123, "type": 1, "param": 0.0,
                                       "coef": 1.8, "home": "A", "away": "B"}])
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("identifiant" in error for error in errors))
        self.assertTrue(any("non compatible" in error for error in errors))


class TeamTotalConversionTests(unittest.TestCase):
    def test_home_and_away_totals_use_types_11_to_14(self):
        cases = (
            ("Total équipe domicile", "OVER", 11),
            ("Total équipe domicile", "UNDER", 12),
            ("Total équipe extérieur", "OVER", 13),
            ("Total équipe extérieur", "UNDER", 14),
        )
        for market, side, expected in cases:
            with self.subTest(market=market, side=side):
                leg, reason = cb.selection_to_leg(
                    {"market": market, "side": side, "line": 1.5})
                self.assertIsNone(reason)
                self.assertEqual(leg, {"type": float(expected), "param": 1.5})

    def test_unaccented_and_english_labels_are_accepted(self):
        leg, reason = cb.selection_to_leg(
            {"market": "Total equipe exterieur", "side": "plus", "line": 1.5})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 13.0, "param": 1.5})

        leg, reason = cb.selection_to_leg(
            {"market": "Team total home", "side": "moins", "line": 2.5})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 12.0, "param": 2.5})

    def test_a_team_total_without_line_is_refused(self):
        for side in ("OVER", "UNDER"):
            with self.subTest(side=side):
                leg, reason = cb.selection_to_leg(
                    {"market": "Total équipe domicile", "side": side})
                self.assertIsNone(leg)
                self.assertIn("ligne", reason)

    def test_pes_team_total_labels_use_the_stored_key(self):
        # Libellé du flux PES : « Total <équipe> ». Sans la clé, il était pris
        # pour le total du match et le bookmaker créait un autre pari.
        leg, reason = cb.selection_to_leg(
            {"market": "Total Burnley", "market_key": "team1_total",
             "side": "OVER", "line": 2.5, "is_pes": True})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 11.0, "param": 2.5})

        leg, reason = cb.selection_to_leg(
            {"market": "Total Newcastle United", "market_key": "team2_total",
             "side": "UNDER", "line": 1.5, "is_pes": True})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 14.0, "param": 1.5})

        # Le libellé générique reste un total du match.
        leg, reason = cb.selection_to_leg(
            {"market": "Total de buts", "market_key": "total",
             "side": "OVER", "line": 2.5})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 9.0, "param": 2.5})

    def test_a_generic_team_total_is_refused_rather_than_guessed(self):
        leg, reason = cb.selection_to_leg(
            {"market": "Total individuel", "side": "OVER", "line": 1.5})
        self.assertIsNone(leg)
        self.assertIn("non compatible", reason)
        # La clé stockée lève l'ambiguïté.
        leg, reason = cb.selection_to_leg(
            {"market": "Total individuel", "market_key": "tt_home",
             "side": "OVER", "line": 1.5})
        self.assertIsNone(reason)
        self.assertEqual(leg, {"type": 11.0, "param": 1.5})

    def test_an_auto_coupon_with_a_team_total_reaches_save_coupon(self):
        picks = [{
            "match_id": "777", "home": "A", "away": "B",
            "market": "Total équipe domicile", "selection": "Plus 1,5",
            "side": "OVER", "line": 1.5, "book_odds": 1.62,
        }]
        with patch.object(cb.CouponManager, "generate_coupon",
                          return_value={"success": True, "code": "TT1"}) as mocked:
            result = cb.generate_coupon_from_picks(picks, bookmaker="888starz")
        self.assertTrue(result["success"])
        self.assertEqual(mocked.call_args.args[0], [{
            "game_id": 777, "type": 11, "param": 1.5, "coef": 1.62,
            "home": "A", "away": "B",
        }])


class CouponManagerTests(unittest.TestCase):
    def test_888starz_payload_uses_partner_233_kind_1_and_refreshed_odds(self):
        session = FakeSession(handler=coupon_handler)
        manager = cb.CouponManager("888starz", session=session)
        manager.hosts = ["https://fake"]
        selections = [
            {"game_id": 111, "type": 1, "param": 0, "coef": 1.50},
            {"game_id": 222, "type": 9, "param": 2.5, "coef": 1.50},
        ]
        with patch.object(manager, "fetch_live_odds", return_value={
            111: {(1, 0.0): 1.91},
            222: {(9, 2.5): 1.72},
        }):
            result = manager.generate_coupon(selections)

        self.assertTrue(result["success"])
        self.assertEqual(result["code"], "M8K9T")
        self.assertEqual(result["partner"], 233)
        self.assertEqual(result["host_used"], "https://fake")
        self.assertEqual(result["matches_count"], 2)
        self.assertTrue(result["verification"]["verified"])

        save_calls = [call for call in session.calls if call[1].endswith("/SaveCoupon")]
        self.assertEqual(len(save_calls), 1)
        payload = save_calls[0][2]
        self.assertEqual(payload["partner"], 233)
        self.assertEqual(payload["Type"], 2)
        self.assertEqual(payload["Summ"], "0")
        self.assertEqual(payload["Events"][0]["Kind"], 1)
        self.assertEqual(payload["Events"][0]["Coef"], 1.91)
        self.assertEqual(payload["Events"][0]["Price"], 1.91)
        self.assertEqual(payload["Events"][1]["Param"], 2.5)
        self.assertEqual(payload["Events"][1]["Coef"], 1.72)

        verify_calls = [call for call in session.calls if call[1].endswith("/GetCoupon")]
        self.assertEqual(verify_calls[0][2]["partner"], 233)
        self.assertEqual(verify_calls[0][2]["Guid"], "M8K9T")

    def test_single_selection_uses_type_one(self):
        session = FakeSession(handler=lambda url, payload: FakeResponse(
            {"Success": True, "Value": "SINGLE"} if url.endswith("/SaveCoupon")
            else {"Success": True, "Value": {"Events": [{}]}}))
        manager = cb.CouponManager("888starz", session=session)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 1, "param": 0, "coef": 1.8}])
        self.assertTrue(result["success"])
        payload = next(call[2] for call in session.calls if call[1].endswith("/SaveCoupon"))
        self.assertEqual(payload["Type"], 1)

    def test_1xbet_uses_partner_one(self):
        manager = cb.CouponManager("1xbet", session=FakeSession())
        self.assertEqual(manager.partner, 1)
        self.assertEqual(manager.hosts[0], "https://1xbet.mobi")
        self.assertIn("partner=1", manager.feed_url(manager.hosts[0]))

    def test_settings_stay_in_the_module_even_if_the_server_sets_them(self):
        with patch.dict(os.environ, {
            "BOOKMAKER_COUPON_PARTNER_888STARZ": "244",
            "BOOKMAKER_COUPON_HOSTS_888STARZ": "https://example.invalid",
            "BOOKMAKER_COUPON_PROXY": "http://user:pass@10.0.0.1:8080",
            "BOOKMAKER_COUPON_ODDS_URL": "https://example.invalid/odds",
            "MATCH_API_URL": "https://example.invalid/live",
        }):
            manager = cb.CouponManager("888starz", session=FakeSession())
        self.assertEqual(manager.partner, 233)
        self.assertEqual(manager.hosts, [
            "https://888starz.bet", "https://888starz.com", "https://888starz.cc"])
        self.assertEqual(manager.session.proxies, {})
        self.assertEqual(manager.odds_fallback_url, cb.STARZ_RELAY_ODDS_URL)
        self.assertIn("partner=233", manager.feed_url("https://888starz.bet"))

    def test_incomplete_verification_rejects_the_code(self):
        def handler(url, payload):
            if url.endswith("/SaveCoupon"):
                return FakeResponse({"Success": True, "Value": "M8K9T"})
            return FakeResponse({"Success": True, "Value": {"Events": [{}]}})

        session = FakeSession(handler=handler)
        manager = cb.CouponManager("888starz", session=session)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon([
                {"game_id": 111, "type": 1, "param": 0, "coef": 1.8},
                {"game_id": 222, "type": 9, "param": 2.5, "coef": 1.7},
            ])
        self.assertFalse(result["success"])
        self.assertIsNone(result["code"])
        self.assertIn("rejeté", result["error"])
        self.assertIn("1/2", result["error"])

    def test_unreachable_verification_is_never_reported_as_valid(self):
        def handler(url, payload):
            if url.endswith("/SaveCoupon"):
                return FakeResponse({"Success": True, "Value": "M8K9T"})
            raise requests.ConnectionError("verification endpoint down")

        session = FakeSession(handler=handler)
        manager = cb.CouponManager("888starz", session=session)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon([
                {"game_id": 111, "type": 1, "param": 0, "coef": 1.8}])

        self.assertFalse(result["success"])
        self.assertIsNone(result["code"])
        self.assertIn("non vérifié", result["error"])

    def test_verify_code_exposes_an_explicit_unverified_state(self):
        def handler(url, payload):
            raise requests.ConnectionError("verification endpoint down")

        manager = cb.CouponManager("888starz", session=FakeSession(handler=handler))
        result = manager.verify_code("https://fake", "M8K9T", [{}])

        self.assertFalse(result["valid"])
        self.assertFalse(result["verified"])
        self.assertIn("indisponible", result["reason"])

    def test_http_error_during_verification_is_unverified(self):
        def handler(url, payload):
            return FakeResponse({"Success": True, "Value": {"Events": [{}]}},
                                status_code=502)

        manager = cb.CouponManager("888starz", session=FakeSession(handler=handler))
        result = manager.verify_code("https://fake", "M8K9T", [{}])

        self.assertFalse(result["valid"])
        self.assertFalse(result["verified"])
        self.assertIn("502", result["reason"])

    def test_missing_price_is_never_replaced_by_a_guess(self):
        manager = cb.CouponManager("888starz", session=FakeSession())
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 1, "param": 0, "coef": None}])
        self.assertFalse(result["success"])
        self.assertIn("Cote indisponible", result["error"])

    def test_quarter_total_finds_its_feed_type_in_real_coupons(self):
        def handler(url, payload):
            if url.endswith("/SaveCoupon"):
                return FakeResponse({"Success": True, "Value": "QUART"})
            return FakeResponse({"Success": True, "Value": {"Events": [{}]}})

        session = FakeSession(handler=handler)
        manager = cb.CouponManager("888starz", session=session, is_real=True)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={
            771488996: {(3827, 2.75): 1.81},
        }):
            result = manager.generate_coupon([
                {"game_id": 771488996, "type": 9, "param": 2.75, "coef": 1.853}])

        self.assertTrue(result["success"])
        payload = next(call[2] for call in session.calls
                       if call[1].endswith("/SaveCoupon"))
        self.assertEqual(payload["Events"][0]["Type"], 3827)
        self.assertEqual(payload["Events"][0]["Param"], 2.75)
        self.assertEqual(payload["Events"][0]["Coef"], 1.81)
        self.assertEqual(payload["Events"][0]["Kind"], 3)

    def test_quarter_line_stays_standard_in_the_virtual_world(self):
        manager = cb.CouponManager("888starz", session=FakeSession())
        prepared, missing = manager._apply_live_odds(
            [{"game_id": 111, "type": 9, "param": 2.75, "coef": 1.90}],
            {111: {(3827, 2.75): 1.81}}, require_live_price=False)
        self.assertEqual(missing, [])
        self.assertEqual(prepared[0]["type"], 9)
        self.assertEqual(prepared[0]["coef"], 1.90)

    def test_price_changed_triggers_one_fresh_odds_retry(self):
        state = {"save": 0}

        def handler(url, payload):
            if url.endswith("/SaveCoupon"):
                state["save"] += 1
                if state["save"] == 1:
                    return FakeResponse({"Success": False, "Error": "Price changed"})
                return FakeResponse({"Success": True, "Value": "RETRY"})
            return FakeResponse({"Success": True, "Value": {"Events": [{}]}})

        session = FakeSession(handler=handler)
        manager = cb.CouponManager("888starz", session=session)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds",
                          side_effect=[{}, {111: {(1, 0.0): 1.93}}]):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 1, "param": 0, "coef": 1.80}])

        self.assertTrue(result["success"])
        self.assertEqual(result["code"], "RETRY")
        self.assertEqual(state["save"], 2)
        last_payload = [call[2] for call in session.calls
                        if call[1].endswith("/SaveCoupon")][-1]
        self.assertEqual(last_payload["Events"][0]["Coef"], 1.93)

    def test_host_fallback_uses_the_next_mirror(self):
        def handler(url, payload):
            if "host1" in url:
                return FakeResponse({"Success": False, "Error": "Forbidden"}, 403)
            if url.endswith("/SaveCoupon"):
                return FakeResponse({"Success": True, "Value": "MIRROR"})
            return FakeResponse({"Success": True, "Value": {"Events": [{}]}})

        manager = cb.CouponManager("888starz", session=FakeSession(handler=handler))
        manager.hosts = ["https://host1", "https://host2"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 1, "param": 0, "coef": 1.80}])
        self.assertTrue(result["success"])
        self.assertEqual(result["host_used"], "https://host2")

    def test_feed_parser_accepts_nested_event_rows(self):
        payload = {"Value": [{
            "I": 987,
            "E": [{"T": 9, "P": 2.5, "C": 1.72}],
            "AE": [{"G": 17, "ME": [{"T": 10, "P": 2.5, "C": 2.05}]}],
        }]}
        odds = cb._odds_map_from_payload(payload)
        self.assertEqual(odds[987][(9, 2.5)], 1.72)
        self.assertEqual(odds[987][(10, 2.5)], 2.05)


class RealLadderPricingTests(unittest.TestCase):
    """Le flux ne publie qu'une ligne par marché : la fiche du match complète."""

    def _manager(self, session, **kwargs):
        manager = cb.CouponManager("888starz", session=session, **kwargs)
        manager.hosts = ["https://fake"]
        return manager

    def test_absent_line_is_priced_from_the_full_match_ladder(self):
        import sport_reel

        session = FakeSession(handler=coupon_handler)
        manager = self._manager(session, is_real=True)
        selection = {"game_id": 111, "type": 9, "param": 3.5, "coef": 1.70,
                     "home": "A", "away": "B"}
        with patch.object(manager, "fetch_live_odds", return_value={}), \
                patch.object(sport_reel, "find_live_match", return_value=None), \
                patch.object(sport_reel, "fetch_real_ladder",
                             return_value={(9, 3.5): 1.76}):
            result = manager.generate_coupon([selection])

        self.assertTrue(result["success"])
        payload = next(call[2] for call in session.calls
                       if call[1].endswith("/SaveCoupon"))
        self.assertEqual(payload["Events"][0]["GameId"], 111)
        self.assertEqual(payload["Events"][0]["Kind"], 3)
        self.assertEqual(payload["Events"][0]["Type"], 9)
        self.assertEqual(payload["Events"][0]["Coef"], 1.76)

    def test_started_match_is_repriced_on_its_live_game(self):
        import sport_reel

        session = FakeSession(handler=coupon_handler)
        manager = self._manager(session, is_real=True)
        selection = {"game_id": 771488996, "type": 9, "param": 2.75,
                     "coef": 1.853, "home": "El Salvador", "away": "Saint Martin"}
        with patch.object(manager, "fetch_live_odds", return_value={}), \
                patch.object(sport_reel, "find_live_match", return_value=771866144), \
                patch.object(sport_reel, "fetch_real_ladder",
                             side_effect=[{}, {(3827, 2.75): 1.98}]) as ladder:
            result = manager.generate_coupon([selection])

        self.assertTrue(result["success"])
        self.assertEqual(ladder.call_args_list[0].args[0], 771488996)
        self.assertEqual(ladder.call_args_list[1].args, (771866144,))
        self.assertTrue(ladder.call_args_list[1].kwargs["live"])
        payload = next(call[2] for call in session.calls
                       if call[1].endswith("/SaveCoupon"))
        event = payload["Events"][0]
        self.assertEqual(event["GameId"], 771866144)
        self.assertEqual(event["Kind"], 1)
        self.assertEqual(event["Type"], 3827)
        self.assertEqual(event["Param"], 2.75)
        self.assertEqual(event["Coef"], 1.98)

    def test_virtual_coupon_never_reads_the_real_ladder(self):
        import sport_reel

        manager = cb.CouponManager("888starz", session=FakeSession())
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}), \
                patch.object(sport_reel, "find_live_match",
                             side_effect=AssertionError("monde réel appelé")), \
                patch.object(sport_reel, "fetch_real_ladder",
                             side_effect=AssertionError("monde réel appelé")):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 9, "param": 2.75, "coef": 1.90}])
        self.assertFalse(result["success"])
        # Les deux fonctions réelles lèvent si elles sont appelées : aucune
        # ne doit l'être pour un coupon FIFA.
        self.assertIsNone(result["code"])

    def test_real_leg_without_live_price_keeps_the_selected_price(self):
        import sport_reel

        session = FakeSession(handler=coupon_handler)
        manager = self._manager(session, is_real=True)
        with patch.object(manager, "fetch_live_odds", return_value={}), \
                patch.object(sport_reel, "find_live_match", return_value=None), \
                patch.object(sport_reel, "fetch_real_ladder", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 771488996, "type": 11, "param": 1.5, "coef": 1.52,
                  "home": "El Salvador", "away": "Saint Martin"}])

        self.assertTrue(result["success"])
        self.assertEqual(result["price_source"], "stored")
        self.assertIn("1 cote", result["price_warning"])
        payload = next(call[2] for call in session.calls
                       if call[1].endswith("/SaveCoupon"))
        self.assertEqual(payload["Events"][0]["Coef"], 1.52)
        self.assertEqual(payload["Events"][0]["Kind"], 3)

    def test_real_leg_without_any_price_is_refused(self):
        import sport_reel

        manager = cb.CouponManager("888starz", session=FakeSession(), is_real=True)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}), \
                patch.object(sport_reel, "find_live_match", return_value=None), \
                patch.object(sport_reel, "fetch_real_ladder", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 771488996, "type": 11, "param": 1.5, "coef": None,
                  "home": "El Salvador", "away": "Saint Martin"}])
        self.assertFalse(result["success"])
        self.assertIn("El Salvador – Saint Martin [771488996]", result["error"])
        self.assertIn("remplacez-le", result["error"])


    def test_stale_feed_still_remembers_live_or_prematch_kind(self):
        import sport_reel

        manager = cb.CouponManager("888starz", session=FakeSession(), is_real=True)
        matches = [{"I": 111, "kind": 1}, {"I": 222, "kind": 3}]
        with patch.object(sport_reel, "fetch_real_matches",
                          return_value=(matches, True, None, "1xPlatform")):
            odds = manager.fetch_live_odds()
        self.assertEqual(odds, {})
        self.assertEqual(manager.real_match_kinds, {111: 1, 222: 3})


class CanBuildCodeTests(unittest.TestCase):
    def test_convertible_market_with_a_price_is_accepted(self):
        self.assertTrue(cb.can_build_code({
            "market": "Total de buts", "market_key": "total",
            "side": "OVER", "line": 2.5, "book_odds": 1.72}))

    def test_missing_price_is_refused(self):
        self.assertFalse(cb.can_build_code({
            "market": "Total de buts", "market_key": "total",
            "side": "OVER", "line": 2.5, "book_odds": None}))

    def test_unconvertible_market_is_refused(self):
        self.assertFalse(cb.can_build_code({
            "market": "Score exact", "market_key": "cs",
            "side": "HOME", "line": 2.004, "book_odds": 7.0}))

    def test_ambiguous_team_total_is_refused(self):
        self.assertFalse(cb.can_build_code({
            "market": "Total individuel", "market_key": "tt_ambiguous",
            "side": "OVER", "line": 1.5, "book_odds": 1.8}))

    def test_pes_parity_stays_convertible(self):
        self.assertTrue(cb.can_build_code({
            "market": "Pair / impair", "market_key": "parity",
            "side": "PAIR", "line": None, "book_odds": 1.9, "is_pes": True}))


class ColdbetParipesaTests(unittest.TestCase):
    """Les deux marques ajoutées le 14 novembre 2026 suivent le même contrat."""

    def test_coldbet_creates_a_code_with_its_own_partner(self):
        session = FakeSession(handler=coupon_handler)
        manager = cb.CouponManager("coldbet", session=session)
        self.assertEqual(manager.partner, 421)
        self.assertEqual(manager.hosts, ["https://coldbet1f.com"])
        with patch.object(manager, "fetch_live_odds", return_value={
            111: {(1, 0.0): 1.91},
        }):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 1, "param": 0, "coef": 1.80}])

        self.assertTrue(result["success"])
        self.assertEqual(result["code"], "M8K9T")
        self.assertEqual(result["host_used"], "https://coldbet1f.com")
        save_calls = [call for call in session.calls
                      if call[1].endswith("/SaveCoupon")]
        self.assertEqual(save_calls[0][1],
                         "https://coldbet1f.com/service-api/LiveBet/Open/SaveCoupon")
        self.assertEqual(save_calls[0][2]["partner"], 421)
        self.assertEqual(save_calls[0][2]["Events"][0]["Coef"], 1.91)
        verify_calls = [call for call in session.calls
                        if call[1].endswith("/GetCoupon")]
        self.assertEqual(verify_calls[0][2]["partner"], 421)

    def test_paripesa_prefers_its_final_mirror(self):
        manager = cb.CouponManager("paripesa", session=FakeSession())
        self.assertEqual(manager.partner, 188)
        self.assertEqual(manager.hosts[0], "https://paripesa.ci")
        self.assertIn("https://paripesa.com", manager.hosts)

    def test_a_paripesa_301_is_replayed_as_a_post(self):
        def handler(url, payload):
            if "paripesa.com" in url:
                path = url.split("paripesa.com", 1)[1]
                return FakeResponse(None, 301, {"Location": "https://paripesa.ci" + path})
            if url.endswith("/SaveCoupon"):
                return FakeResponse({"Success": True, "Value": "PP77"})
            return FakeResponse({"Success": True, "Value": {"Events": [{}]}})

        session = FakeSession(handler=handler)
        manager = cb.CouponManager("paripesa", session=session)
        manager.hosts = ["https://paripesa.com"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 111, "type": 1, "param": 0, "coef": 1.80}])

        self.assertTrue(result["success"])
        self.assertEqual(result["code"], "PP77")
        posts = [call for call in session.calls if call[0] == "POST"]
        self.assertTrue(posts[0][1].startswith("https://paripesa.com/"))
        self.assertTrue(posts[1][1].startswith("https://paripesa.ci/"))
        self.assertEqual(posts[0][2], posts[1][2])

    def test_no_group_is_invented_for_the_new_feeds(self):
        for brand, partner in (("coldbet", 421), ("paripesa", 188)):
            with self.subTest(brand=brand):
                manager = cb.CouponManager(brand, session=FakeSession())
                url = manager.feed_url(manager.hosts[0])
                self.assertNotIn("gr=", url)
                self.assertIn(f"partner={partner}", url)

    def test_each_brand_uses_its_own_partner(self):
        # Un coupon n'est lisible que par le partenaire qui l'a créé : ces
        # quatre valeurs sont celles que les sites envoient eux-mêmes (ref).
        expected = {"888starz": 233, "1xbet": 1, "coldbet": 421, "paripesa": 188}
        for brand, partner in expected.items():
            with self.subTest(brand=brand):
                self.assertEqual(
                    cb.CouponManager(brand, session=FakeSession()).partner, partner)

    def test_names_and_domains_are_accepted(self):
        for value, expected in (
            ("Coldbet", "coldbet"),
            ("coldbet1f.com", "coldbet"),
            ("Paripesa", "paripesa"),
            ("paripesa.ci", "paripesa"),
            ("paripesa.com", "paripesa"),
        ):
            with self.subTest(value=value):
                self.assertEqual(cb.normalize_bookmaker(value), expected)

    def test_the_unsupported_message_lists_the_four_brands(self):
        with self.assertRaises(cb.CouponBuildError) as raised:
            cb.normalize_bookmaker("betano")
        message = str(raised.exception)
        for brand in ("888starz", "1xBet", "Coldbet", "Paripesa"):
            self.assertIn(brand, message)


class HighLevelEntryPointTests(unittest.TestCase):
    def test_one_match_pronostic_becomes_a_single_selection(self):
        picks = [{
            "match_id": "321", "home": "Real Madrid", "away": "Bayern",
            "market": "1X2", "selection": "Real Madrid", "side": "HOME",
            "line": None, "book_odds": 1.85,
        }]
        with patch.object(cb.CouponManager, "generate_coupon",
                          return_value={"success": True, "code": "M1"}) as mocked:
            result = cb.generate_coupon_from_picks(picks, bookmaker="1xbet")
        self.assertTrue(result["success"])
        self.assertEqual(mocked.call_args.args[0], [{
            "game_id": 321, "type": 1, "param": 0.0, "coef": 1.85,
            "home": "Real Madrid", "away": "Bayern",
        }])

    def test_picks_are_converted_before_calling_the_manager(self):
        picks = [{
            "match_id": "555", "home": "A", "away": "B", "market": "1X2",
            "market_key": "1x2", "side": "HOME", "line": None, "book_odds": 1.77,
        }]
        with patch.object(cb.CouponManager, "generate_coupon",
                          return_value={"success": True, "code": "OK"}) as mocked:
            result = cb.generate_coupon_from_picks(picks, bookmaker="888starz")
        self.assertTrue(result["success"])
        selections = mocked.call_args.args[0]
        self.assertEqual(selections, [{
            "game_id": 555, "type": 1, "param": 0.0, "coef": 1.77,
            "home": "A", "away": "B",
        }])

    def test_unsupported_pick_blocks_the_whole_coupon(self):
        picks = [{
            "match_id": "555", "home": "A", "away": "B", "market": "Pair / impair",
            "market_key": "parity", "side": "PAIR", "line": None, "book_odds": 1.9,
        }]
        result = cb.generate_coupon_from_picks(picks, bookmaker="888starz")
        self.assertFalse(result["success"])
        self.assertIsNone(result["code"])
        self.assertTrue(result["unsupported"])

    def test_unknown_bookmaker_is_rejected(self):
        result = cb.generate_coupon_from_picks([], bookmaker="betano")
        self.assertFalse(result["success"])
        self.assertIn("non pris en charge", result["error"])


class BetwinnerRoutingTests(unittest.TestCase):
    """Betwinner : même pile 1xPlatform, partner 152, hôte .ci uniquement."""

    def test_partner_and_host_are_explicit(self):
        manager = cb.CouponManager("betwinner", session=FakeSession())

        self.assertEqual(manager.partner, 152)
        self.assertEqual(manager.hosts, ["https://betwinner.ci"])

    def test_feed_url_carries_the_partner_and_no_group(self):
        manager = cb.CouponManager("betwinner", session=FakeSession())
        url = manager.feed_url(manager.hosts[0])

        self.assertIn("partner=152", url)
        # Betwinner répond 406 dès qu'un ``gr`` est envoyé.
        self.assertNotIn("gr=", url)

    def test_the_domain_is_accepted_as_an_alias(self):
        self.assertEqual(cb.normalize_bookmaker("betwinner.ci"), "betwinner")
        self.assertEqual(cb.normalize_bookmaker("Betwinner"), "betwinner")

    def test_payload_stays_lean_and_uses_the_shared_game_id(self):
        session = FakeSession(handler=coupon_handler)
        manager = cb.CouponManager("betwinner", session=session)
        manager.hosts = ["https://fake"]
        with patch.object(manager, "fetch_live_odds", return_value={}):
            result = manager.generate_coupon(
                [{"game_id": 775267965, "type": 1, "param": 0, "coef": 1.62}])

        self.assertTrue(result["success"])
        self.assertEqual(result["partner"], 152)
        payload = next(call[2] for call in session.calls
                       if call[1].endswith("/SaveCoupon"))
        self.assertEqual(payload["partner"], 152)
        self.assertEqual(payload["Events"][0]["GameId"], 775267965)
        # Vérifié en direct : ni Group, ni Country, ni Currency ne sont requis.
        for absent in ("Group", "Country", "Currency"):
            self.assertNotIn(absent, payload)


class ApiErrorMessageTests(unittest.TestCase):
    def manager(self, payload):
        return cb.CouponManager("betwinner", session=FakeSession(
            handler=lambda url, body: FakeResponse(payload)))

    def test_finished_events_are_explained_in_french(self):
        manager = self.manager({"Success": False, "ErrorCode": 159271,
                                "Error": "События в загружаемом купоне завершены"})

        result = manager.verify_code("https://fake", "M2GT6", [{}])

        self.assertFalse(result["valid"])
        self.assertIn("terminés", result["reason"])
        self.assertNotIn("События", result["reason"])

    def test_unknown_code_is_explained_in_french(self):
        result = self.manager({"Success": False, "ErrorCode": 100849,
                               "Error": "Неверный код"}).verify_code(
            "https://fake", "ZZZZZ", [{}])

        self.assertIn("inconnu", result["reason"])

    def test_an_unmapped_code_keeps_the_raw_message(self):
        # « Price changed » n'a pas de code connu : le texte doit rester lisible
        # par la détection de cote périmée.
        result = self.manager({"Success": False, "ErrorCode": 424242,
                               "Error": "Price changed"}).verify_code(
            "https://fake", "ABCDE", [{}])

        self.assertEqual(result["reason"], "Price changed")
        self.assertTrue(cb.CouponManager._is_price_error(result["reason"]))


if __name__ == "__main__":
    unittest.main()
