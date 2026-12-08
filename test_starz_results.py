"""Offline contract tests: no application, database, key, or real network imports."""

import datetime as dt
import hashlib
import http.client
import json
import unittest
import urllib.error
import urllib.parse
from unittest.mock import patch

from veritas.starz_results import Client, LABEL, SOURCE_NAME, observation

START = 1795100400
NOW = 1795131600
WINDOW = (1795045200, 1795131600)
CHAMPS_URL = (
    "https://888starz.bet/service-api/result/web/api/v2/champs"
    "?dateFrom=1795045200&dateTo=1795131600&lng=en&ref=233&sportIds=1"
)
GAMES_URL = (
    "https://888starz.bet/service-api/result/web/api/v3/games"
    "?champId=148731&dateFrom=1795045200&dateTo=1795131600&lng=en&ref=233"
)


def game(**changes):
    row = {
        "id": 772297185, "sportId": 1, "champId": 148731,
        "champName": "Coupe d'Égypte", "opp1": "Al-Masry",
        "opp2": "Assiout Petroleum", "opp1Ids": [41379], "opp2Ids": [119335],
        "score": "3:0 (2:0,1:0)", "dateStart": START, "dopInfo": "",
        "subGame": [], "gameTypeName": "", "gameVidName": "",
    }
    row.update(changes)
    return row


def reference(row=None, **changes):
    row = game() if row is None else row
    ref = {
        "match_id": str(row["id"]), "home": row["opp1"], "away": row["opp2"],
        "league": row["champName"], "kickoff_ts": row["dateStart"],
    }
    ref.update(changes)
    return ref


def champs(*items):
    if not items:
        items = ({"id": 148731, "name": "Coupe d'Égypte", "sportId": 1},)
    return {"count": len(items), "items": list(items)}


def games(*items):
    return {"count": len(items), "items": list(items)}


class Clock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class Response:
    def __init__(self, payload, on_read=None):
        self.payload = payload
        self.on_read = on_read

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size=-1):
        if self.on_read:
            self.on_read()
        raw = self.payload if isinstance(self.payload, bytes) else json.dumps(self.payload).encode()
        return raw if size < 0 else raw[:size]


class TestObservation(unittest.TestCase):
    def test_regular_90_minutes_and_provenance(self):
        row = game()
        result = observation(row, reference(), NOW)
        self.assertEqual((result.home_score, result.away_score), (3, 0))
        self.assertEqual((result.period_home, result.period_away, result.period_count), (3, 0, 2))
        self.assertTrue(result.started)
        self.assertTrue(result.finished)
        self.assertTrue(result.periods_consistent)
        self.assertEqual(result.source, SOURCE_NAME)
        self.assertEqual(result.status_text, LABEL)
        self.assertEqual(result.finish_evidence,
                         ("endpoint=v3/games", "champId=148731", "basis=90min"))
        self.assertFalse(any("api_finished" in text for text in result.finish_evidence))
        self.assertEqual(result.match_id, "772297185")
        self.assertEqual(result.observed_at, dt.datetime.fromtimestamp(NOW, dt.timezone.utc).replace(tzinfo=None))
        canonical = json.dumps(row, sort_keys=True, ensure_ascii=False,
                               separators=(",", ":"), allow_nan=False)
        self.assertEqual(result.raw_hash, hashlib.sha256(canonical.encode()).hexdigest())
        reordered = dict(reversed(list(row.items())))
        self.assertEqual(observation(reordered, reference(), NOW).raw_hash, result.raw_hash)

    def test_observed_zed_extra_time_is_not_90_minute_goal(self):
        row = game(id=772336575, opp1="ZED", opp2="Smouha", dateStart=1795111200,
                   score="1:0 (0:0,0:0,1:0)", hasSubGame=True, countSubGame=3,
                   subGame=[{"title": "Temps supplémentaire", "score": "1:0 (0:0,1:0)"},
                            {"title": "Corners", "score": "5:6 (4:3,1:3)"},
                            {"title": "Résultats du Combiné", "score": "Buts : 1 Corners : 11 Cartons : 0"}])
        result = observation(row, reference(row), NOW)
        self.assertEqual((result.home_score, result.away_score, result.period_count), (0, 0, 2))

    def test_observed_moqaouloun_shootout_is_not_90_minute_goal(self):
        row = game(id=772297187, opp1="Al-Moqaouloun", opp2="El Qanah",
                   score="2:1 (1:0,0:1,0:0,1:0)",
                   subGame=[{"title": "Temps supplémentaire", "score": "0:0 (0:0,0:0)"},
                            {"title": "Tirs au But", "score": "5:3 (5:3)"}])
        result = observation(row, reference(row), NOW)
        self.assertEqual((result.home_score, result.away_score), (1, 1))
        self.assertTrue(result.periods_consistent)

    def test_shootout_label_alone_can_explain_extra_periods(self):
        row = game(score="2:0 (1:0,0:0,1:0)",
                   subGame=[{"title": "Tirs au But", "score": "5:3"}])
        result = observation(row, reference(row), NOW)
        self.assertEqual((result.home_score, result.away_score), (1, 0))

    def test_observed_english_extra_time_and_shootout_keep_90_minute_score(self):
        # Libellés observés via v3/games?champId=148731&lng=en.
        cases = [
            game(id=772336575, champName="Egypt Cup", opp1="ZED", opp2="Smouha",
                 dateStart=1795111200, score="1:0 (0:0,0:0,1:0)",
                 subGame=[{"title": "Extra-Time", "score": "1:0 (0:0,1:0)"},
                          {"title": "Corners. Extra-Time", "score": "0:2 (0:2,0:0)"}]),
            game(id=772297187, champName="Egypt Cup", opp1="El Mokawloon", opp2="El Qanah",
                 score="2:1 (1:0,0:1,0:0,1:0)",
                 subGame=[{"title": "Extra-Time", "score": "0:0 (0:0,0:0)"},
                          {"title": "Penalty Shootout", "score": "5:3 (5:3)"}]),
        ]
        for row, expected in zip(cases, ((0, 0), (1, 1))):
            with self.subTest(match_id=row["id"]):
                result = observation(row, reference(row), NOW)
                self.assertIsNotNone(result)
                self.assertEqual((result.home_score, result.away_score), expected)
                self.assertEqual(result.period_count, 2)
                self.assertEqual(result.league, "Egypt Cup")
                self.assertEqual(row["subGame"][0]["title"], "Extra-Time")

    def test_english_shootout_label_alone_explains_extra_period(self):
        row = game(champName="Egypt Cup", score="2:0 (1:0,0:0,1:0)",
                   subGame=[{"title": "Penalty Shootout", "score": "5:3"}])
        result = observation(row, reference(row), NOW)
        self.assertIsNotNone(result)
        self.assertEqual((result.home_score, result.away_score), (1, 0))

    def test_translated_duplicate_goal_labels_are_still_rejected(self):
        for titles in (("Extra-Time", "Temps supplémentaire"),
                       ("Penalty Shootout", "Tirs au But"),
                       ("Extra-Time", "Extra time")):
            row = game(subGame=[{"title": title, "score": "1:0"} for title in titles])
            self.assertIsNone(observation(row, reference(row), NOW))

    def test_english_extra_periods_keep_strict_score_validation(self):
        for title in ("Extra-Time", "Penalty Shootout"):
            for score in ("bad", "100:0", "1:0 (0:0,0:0)"):
                with self.subTest(title=title, score=score):
                    row = game(subGame=[{"title": title, "score": score}])
                    self.assertIsNone(observation(row, reference(row), NOW))

    def test_logged_mls_kickoffs_and_nonstandard_formats_remain_rejected(self):
        cases = ((771899566, 1794974400, 2400, "Crew +", "Minnesota +", "5х5"),
                 (771915352, 1794981600, 1800, "Chivas +", "Detroit +", "3x3"))
        for match_id, kickoff, drift, home, away, info in cases:
            row = game(id=match_id, champId=2590430, champName="MLS+", opp1=home,
                       opp2=away, dateStart=kickoff, dopInfo=info, matchInfos={"3": "2x10"})
            reasons = []
            self.assertIsNone(observation(row, reference(row, kickoff_ts=kickoff + drift),
                                          NOW, rejection_reasons=reasons))
            self.assertEqual(reasons, ["kickoff_mismatch"])
            reasons = []
            self.assertIsNone(observation(row, reference(row), NOW, rejection_reasons=reasons))
            self.assertEqual(reasons, ["administrative_info"])

    def test_names_normalized_but_orientation_mandatory(self):
        ref = reference(home="al masry", away="ASSIOUT PETROLEUM", league="coupe d egypte")
        self.assertIsNotNone(observation(game(), ref, NOW))
        for changes in ({"home": ref["away"], "away": ref["home"]},
                        {"home": "Al-Masry II"}, {"away": "Other"},
                        {"league": "Coupe d'Égypte U21"}, {"league": ""},
                        {"home": "!!!"}, {"away": None}):
            with self.subTest(changes=changes):
                self.assertIsNone(observation(game(), {**ref, **changes}, NOW))

    def test_exact_numeric_identity_not_float_truncation(self):
        for value in (772297186, "772297185.9", 772297185.0, True, 0, None, "nan", ""):
            with self.subTest(value=value):
                self.assertIsNone(observation(game(id=value), reference(), NOW))
                self.assertIsNone(observation(game(), reference(match_id=value), NOW))
        self.assertIsNotNone(observation(game(id="0772297185"), reference(match_id=772297185), NOW))

    def test_kickoff_tolerance_is_inclusive(self):
        for drift in (-900, 900):
            self.assertIsNotNone(observation(game(dateStart=START + drift), reference(), NOW))
        for drift in (-901, 901):
            self.assertIsNone(observation(game(dateStart=START + drift), reference(), NOW))

    def test_invalid_and_future_timestamps(self):
        for value in (None, "", "yesterday", True, -1, 0, float("inf"),
                      float("nan"), 10**100, NOW + 1):
            with self.subTest(value=value):
                self.assertIsNone(observation(game(dateStart=value), reference(), NOW))
                self.assertIsNone(observation(game(), reference(kickoff_ts=value), NOW))
        self.assertIsNone(observation(game(), reference(), START - 1))
        self.assertIsNone(observation(game(), reference(), "bad"))
        aware = dt.datetime.fromtimestamp(NOW, dt.timezone(dt.timedelta(hours=2)))
        naive = aware.astimezone(dt.timezone.utc).replace(tzinfo=None)
        self.assertEqual(observation(game(), reference(), aware).observed_at, naive)
        self.assertEqual(observation(game(), reference(), naive).observed_at, naive)
        with patch("veritas.starz_results.time.time", return_value=NOW):
            self.assertEqual(observation(game(), reference()).observed_at, naive)

    def test_cyber_and_non_football_rejected(self):
        self.assertIsNotNone(observation(game(isCyber=False), reference(), NOW))
        for value in (True, 1, 0, "false", "true", None, [], {}):
            with self.subTest(value=value):
                self.assertIsNone(observation(game(isCyber=value), reference(), NOW))
        for value in (85, "1", True, None, 1.0):
            with self.subTest(sport=value):
                self.assertIsNone(observation(game(sportId=value), reference(), NOW))

    def test_virtual_leagues_rejected_not_real_fc_clubs(self):
        for league in ("FIFA 23", "FIFA24", "FC 26. 5x5 Rush", "FC26",
                       "eSports", "e-Sport League", "PES League", "Cyber Football",
                       "Football virtuel", "Virtual Football", "Penalty Cup"):
            with self.subTest(league=league):
                row = game(champName=league)
                self.assertIsNone(observation(row, reference(row), NOW))
        row = game(opp1="Liverpool FC", champName="FIFA World Cup")
        self.assertIsNotNone(observation(row, reference(row), NOW))

    def test_combined_parent_and_malformed_ids_rejected(self):
        for key in ("opp1Ids", "opp2Ids"):
            for value in ([1, 2], "1", None, {}, [True], ["bad"]):
                with self.subTest(key=key, value=value):
                    self.assertIsNone(observation(game(**{key: value}), reference(), NOW))
        row = game()
        del row["opp1Ids"]
        del row["opp2Ids"]
        self.assertIsNotNone(observation(row, reference(), NOW))

    def test_administrative_dopinfo_never_accepted(self):
        for value in ("Annulé", "Reporté", "Forfait", "technical result", " ", [], {}, 0):
            self.assertIsNone(observation(game(dopInfo=value), reference(), NOW))

    def test_submatch_phases_rejected(self):
        for key in ("gameTypeName", "gameVidName"):
            for text in ("1ère mi-temps", "2nd half", "Extra time", "Temps supplémentaire",
                         "Prolongations", "Tirs au But", "Penalties", "First period", None, 12):
                with self.subTest(key=key, text=text):
                    self.assertIsNone(observation(game(**{key: text}), reference(), NOW))

    def test_incomplete_malformed_and_inconsistent_scores(self):
        scores = (None, 3, "", "3:0", "3:0 (3:0)", "3:0 (2:0,1:)",
                  "3:0 (2:,1:0)", "3:0 (2:0,,1:0)", "-1:0 (0:0,0:0)",
                  "3:0 (2:0,1:0) postponed", "x 3:0 (2:0,1:0)",
                  "3:0 (2:0,1:0);", "3:0 (2:0,0:0)", "2:0 (2:0,1:0)",
                  "100:0 (50:0,50:0)", "99:0 (99:0,1:0)", "3:0 (100:0,0:0)",
                  "1:0 (0:0,0:0,1:0)")
        for score in scores:
            with self.subTest(score=score):
                self.assertIsNone(observation(game(score=score), reference(), NOW))
        self.assertIsNotNone(observation(game(score="0:0 (0:0,0:0)"), reference(), NOW))
        self.assertIsNotNone(observation(game(score="99:0 (50:0,49:0)"), reference(), NOW))

    def test_extra_periods_need_exact_goal_labels_and_monotone_principal(self):
        for title in ("Corners. Temps supplémentaire", "Corners. Extra-Time",
                      "Yellow Cards. Extra-Time", "Accumulator Outcomes",
                      "Penalty Shootout. Corners", "Résultats du Combiné"):
            row = game(score="1:0 (0:0,0:0,1:0)", subGame=[{"title": title, "score": "1:0"}])
            self.assertIsNone(observation(row, reference(), NOW))
        for score in ("0:1 (1:0,0:1,0:0)", "2:0 (1:0,0:1,1:0)"):
            row = game(score=score, subGame=[{"title": "Temps supplémentaire", "score": "1:0"}])
            self.assertIsNone(observation(row, reference(), NOW))

    def test_malformed_subgames_and_flags(self):
        for value in (None, {}, "bad", [None], [1], [{}],
                      [{"title": "", "score": "0:0"}],
                      [{"title": "Corners", "score": None}],
                      [{"title": "Temps supplémentaire", "score": "bad"}],
                      [{"title": "Temps supplémentaire", "score": "1:0 (0:0,0:0)"}],
                      [{"title": "Tirs au But", "score": "100:0"}]):
            with self.subTest(value=value):
                self.assertIsNone(observation(game(subGame=value), reference(), NOW))
        for changes in ({"hasSubGame": True}, {"hasSubGame": "false"},
                        {"countSubGame": 1}, {"countSubGame": False}):
            self.assertIsNone(observation(game(**changes), reference(), NOW))

    def test_non_json_raw_and_bad_objects(self):
        self.assertIsNone(observation(game(unexpected=object()), reference(), NOW))
        self.assertIsNone(observation(game(unexpected=float("nan")), reference(), NOW))
        self.assertIsNone(observation([], reference(), NOW))
        self.assertIsNone(observation(game(), None, NOW))


class TestClient(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.monotonic = patch("veritas.starz_results.time.monotonic", self.clock)
        self.monotonic.start()
        self.addCleanup(self.monotonic.stop)
        self.network = patch("veritas.starz_results.urllib.request.urlopen")
        self.urlopen = self.network.start()
        self.addCleanup(self.network.stop)
        self.client = Client()

    def reply(self, *payloads):
        self.urlopen.side_effect = [Response(payload) for payload in payloads]

    def collect(self, refs=None, **kwargs):
        result = self.client.collect_refs([reference()] if refs is None else refs, now=NOW, **kwargs)
        self.assertEqual(len(result.diagnostics), result.rejected)
        return result

    def test_observed_url_order_and_anonymous_request(self):
        self.reply(champs(), games(game()))
        result = self.collect()
        self.assertEqual((result.attempted, result.rejected), (2, 0))
        self.assertEqual(result.rows, [game()])
        self.assertIsNone(result.error)
        self.assertFalse(result.budget_exceeded)
        self.assertEqual([call.args[0].full_url for call in self.urlopen.call_args_list],
                         [CHAMPS_URL, GAMES_URL])
        for call in self.urlopen.call_args_list:
            self.assertEqual(dict(call.args[0].header_items()), {"Accept": "application/json"})
            self.assertEqual(call.kwargs["timeout"], 6.0)
            self.assertIsNone(call.args[0].data)

    def test_english_references_use_english_championships_and_games(self):
        # Réponses sensibles à lng : reproduit le blocage réel anglais/français.
        row = game(champName="Egypt Cup", opp2="Asyut Petroleum")

        def answer(req, **kwargs):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
            english = query["lng"] == ["en"]
            if "champId" not in query:
                name = "Egypt Cup" if english else "Coupe d'Égypte"
                return Response(champs({"id": 148731, "name": name, "sportId": 1}))
            return Response(games(row if english else game()))

        self.urlopen.side_effect = answer
        result = self.collect([reference(row)])
        self.assertEqual((result.rows, result.rejected, result.attempted), ([row], 0, 2))
        self.assertEqual([call.args[0].full_url for call in self.urlopen.call_args_list],
                         [CHAMPS_URL, GAMES_URL])
        self.assertEqual(result.diagnostics, [])

    def test_english_language_does_not_translate_or_relax_identity(self):
        row = game(champName="Egypt Cup", opp2="Asyut Petroleum")
        champ = {"id": 148731, "name": "Egypt Cup", "sportId": 1}
        cases = [({"id": 123}, "match_id_not_found"),
                 ({"champName": "Coupe d'Égypte"}, "league_mismatch"),
                 ({"opp2": "Assiout Petroleum"}, "teams_mismatch"),
                 ({"opp1": row["opp2"], "opp2": row["opp1"]}, "teams_mismatch"),
                 ({"dateStart": START + 901}, "kickoff_mismatch"),
                 ({"score": "3:0"}, "periods_incomplete")]
        for changes, reason in cases:
            with self.subTest(reason=reason):
                self.client = Client()
                self.reply(champs(champ), games({**row, **changes}))
                result = self.collect([reference(row)])
                self.assertEqual(result.rows, [])
                self.assertEqual(result.diagnostics[0]["reason"], reason)

    def test_empty_envelopes_and_no_champ_fallback(self):
        for payload in ({"count": 0}, {"count": 0, "items": []},
                        champs({"id": 7, "name": "Unrelated Cup", "sportId": 1})):
            with self.subTest(payload=payload):
                self.client = Client()
                self.urlopen.reset_mock()
                self.reply(payload)
                result = self.collect()
                self.assertEqual((result.attempted, result.rejected, result.rows), (1, 1, []))
                self.assertIsNone(result.error)
                self.assertEqual(self.urlopen.call_count, 1)
        self.client = Client()
        self.reply(champs(), {"count": 0})
        result = self.collect()
        self.assertEqual((result.attempted, result.rejected, result.rows), (2, 1, []))
        self.assertIsNone(result.error)

    def test_diagnostics_distinguish_missing_league_and_missing_id(self):
        self.reply(champs({"id": 7, "name": "Other Cup", "sportId": 1}))
        missing_league = self.collect().diagnostics[0]
        self.assertEqual(missing_league["reason"], "championship_not_found")
        self.assertEqual(missing_league["checked_championship_ids"], [])
        self.assertEqual(missing_league["league"], reference()["league"])
        self.assertEqual(missing_league["match_id"], game()["id"])
        self.assertEqual(missing_league["kickoff_utc"], "2026-11-19T15:00:00Z")
        self.client = Client()
        self.reply(champs(), games(game(id=123)))
        missing_id = self.collect().diagnostics[0]
        self.assertEqual(missing_id["reason"], "match_id_not_found")
        self.assertEqual(missing_id["checked_championship_ids"], [148731])

    def test_diagnostics_explain_invalid_references_without_network(self):
        cases = [(None, "reference_invalid"),
                 (reference(match_id="bad"), "reference_id_invalid"),
                 (reference(kickoff_ts=None), "reference_kickoff_invalid"),
                 (reference(kickoff_ts=NOW + 1), "reference_not_started"),
                 (reference(home=""), "reference_teams_missing"),
                 (reference(league="FC 26"), "reference_league_invalid")]
        result = self.collect([ref for ref, _ in cases])
        self.assertEqual([item["reason"] for item in result.diagnostics],
                         [reason for _, reason in cases])
        self.urlopen.assert_not_called()

    def test_diagnostics_identify_why_a_matching_id_is_rejected(self):
        cases = [({"champId": 22}, "endpoint_championship_mismatch"),
                 ({"isCyber": True}, "sport_not_real"),
                 ({"dateStart": None}, "kickoff_invalid"),
                 ({"dateStart": START + 901}, "kickoff_mismatch"),
                 ({"opp1": "Other"}, "teams_mismatch"),
                 ({"champName": "Other Cup"}, "league_mismatch"),
                 ({"dopInfo": "Annulé"}, "administrative_info"),
                 ({"opp1Ids": [1, 2]}, "combined_match"),
                 ({"gameTypeName": "1st half"}, "partial_match"),
                 ({"subGame": None}, "subgames_invalid"),
                 ({"score": "bad"}, "score_invalid"),
                 ({"score": "3:0"}, "periods_incomplete"),
                 ({"score": "3:0 (1:0,1:0)"}, "periods_inconsistent")]
        for changes, reason in cases:
            with self.subTest(reason=reason):
                self.client = Client()
                self.reply(champs(), games(game(**changes)))
                result = self.collect()
                self.assertEqual(result.rows, [])
                self.assertEqual(result.diagnostics[0]["reason"], reason)
                self.assertEqual(result.diagnostics[0]["checked_championship_ids"], [148731])

    def test_interrupted_reads_do_not_claim_result_absence(self):
        self.urlopen.side_effect = urllib.error.URLError("offline")
        report = self.collect()
        self.assertEqual(report.diagnostics[0]["reason"], "source_error")
        self.assertIn("absence non confirmée", report.diagnostics[0]["message"])
        report = self.collect(budget=0)
        self.assertEqual(report.diagnostics[0]["reason"], "budget_exceeded")
        report = self.collect(budget=-1)
        self.assertEqual(report.diagnostics[0]["reason"], "invalid_collection_config")

    def test_incomplete_search_is_distinct_from_missing_id_for_other_reference(self):
        second = game(id=11, champId=22, champName="Other Cup")
        self.urlopen.side_effect = [
            Response(champs({"id": 148731, "name": "Coupe d'Égypte", "sportId": 1},
                            {"id": 22, "name": "Other Cup", "sportId": 1})),
            Response(games()), urllib.error.URLError("offline")]
        report = self.collect([reference(), reference(second)])
        self.assertEqual([item["reason"] for item in report.diagnostics],
                         ["match_id_not_found", "source_error"])
        self.assertEqual(report.diagnostics[1]["checked_championship_ids"], [])

    def test_duplicate_and_conflicting_rows_have_explicit_diagnostics(self):
        self.reply(champs(), games(game(), game()))
        self.assertEqual(self.collect().diagnostics[0]["reason"], "duplicate_id")
        self.client = Client()
        self.reply(champs({"id": 7, "name": "Coupe d'Égypte", "sportId": 1},
                          {"id": 148731, "name": "Coupe d'Égypte", "sportId": 1}),
                   games(game(champId=7)), games(game()))
        self.assertEqual(self.collect().diagnostics[0]["reason"], "conflicting_rows")

    def test_diagnostics_whitelist_fields_and_bound_text(self):
        marker = "DO_NOT_LOG_THIS_TEST_SECRET"
        ref = reference(match_id=marker, league="L" * 300,
                        headers={"X-Cron-Secret": marker}, secret=marker)
        report = self.collect([ref])
        diagnostic = report.diagnostics[0]
        self.assertIsNone(diagnostic["match_id"])
        self.assertEqual(len(diagnostic["league"]), 160)
        self.assertNotIn(marker, json.dumps(diagnostic))
        self.assertEqual(set(diagnostic), {"ref_index", "match_id", "league", "kickoff_utc",
                                          "reason", "message", "checked_championship_ids"})

    def test_cache_revalidates_diagnostics_without_extra_http_request(self):
        self.reply(champs(), games(game(score="3:0")))
        first = self.collect()
        second = self.collect()
        self.assertEqual(second.attempted, 0)
        self.assertEqual(first.diagnostics, second.diagnostics)
        self.assertEqual(second.diagnostics[0]["reason"], "periods_incomplete")

    def test_bad_envelopes_stop_without_retry_or_cache(self):
        for payload in ([], {}, {"count": True, "items": []}, {"count": -1},
                        {"count": "0"}, {"count": 1}, {"count": 0, "items": None},
                        {"count": 0, "items": [{}]}, {"count": 1, "items": {}},
                        {"count": 1, "items": [None]}, b"not json", b"\xff"):
            with self.subTest(payload=payload):
                self.client = Client()
                self.urlopen.reset_mock()
                self.reply(payload)
                result = self.collect()
                self.assertEqual((result.attempted, result.rejected), (1, 1))
                self.assertIsNotNone(result.error)
                self.assertEqual(self.urlopen.call_count, 1)
                self.assertEqual(len(self.client._cache), 0)

    def test_invalid_champ_item_schema_is_not_cached(self):
        for item in ({}, {"id": True, "name": "Cup", "sportId": 1},
                     {"id": 1, "name": None, "sportId": 1},
                     {"id": 1, "name": "Cup", "sportId": "1"}):
            with self.subTest(item=item):
                self.client = Client()
                self.reply(champs(item))
                result = self.collect()
                self.assertEqual((result.attempted, result.rejected), (1, 1))
                self.assertIsNotNone(result.error)
                self.assertFalse(self.client._cache)

    def test_games_schema_failure_does_not_erase_accepted_rows(self):
        second = game(id=11, champId=22, champName="Other Cup")
        self.reply(champs({"id": 148731, "name": "Coupe d'Égypte", "sportId": 1},
                          {"id": 22, "name": "Other Cup", "sportId": 1}),
                   games(game()), {"count": 1})
        result = self.collect([reference(), reference(second)])
        self.assertEqual(result.rows, [game()])
        self.assertEqual((result.attempted, result.rejected), (3, 1))
        self.assertIsNotNone(result.error)

    def test_network_failures_preserve_rows_and_stop_pass(self):
        second = game(id=11, champId=22, champName="Other Cup")
        for exc in (urllib.error.URLError("offline"), TimeoutError("timeout"),
                    http.client.IncompleteRead(b"partial"),
                    urllib.error.HTTPError(GAMES_URL, 503, "unavailable", {}, None)):
            with self.subTest(exc=exc):
                self.client = Client()
                self.urlopen.reset_mock()
                self.urlopen.side_effect = [
                    Response(champs({"id": 148731, "name": "Coupe d'Égypte", "sportId": 1},
                                    {"id": 22, "name": "Other Cup", "sportId": 1})),
                    Response(games(game())), exc,
                ]
                result = self.collect([reference(), reference(second)])
                self.assertEqual(result.rows, [game()])
                self.assertEqual((result.attempted, result.rejected), (3, 1))
                self.assertIsNotNone(result.error)
                self.assertEqual(self.urlopen.call_count, 3)

    def test_failed_first_request_and_read_error(self):
        self.urlopen.side_effect = urllib.error.URLError("offline")
        result = self.collect()
        self.assertEqual((result.attempted, result.rejected), (1, 1))
        self.assertIsNotNone(result.error)
        self.assertFalse(self.client._cache)
        self.urlopen.side_effect = None
        self.urlopen.return_value = Response({}, on_read=lambda: self.fail_read())
        result = self.collect()
        self.assertIsNotNone(result.error)
        self.assertEqual(result.rows, [])

    @staticmethod
    def fail_read():
        raise OSError("broken body")

    def test_homonyms_wrong_ids_and_invalid_rows_never_fallback(self):
        self.reply(champs(), games(game(id=123), game(id=772297185, score="3:0")))
        result = self.collect()
        self.assertEqual((result.rows, result.rejected), ([], 1))

    def test_matching_id_requires_endpoint_champ_and_full_identity(self):
        for changes in ({"champId": 22}, {"opp1": "Other"}, {"dateStart": START + 901},
                        {"isCyber": True}, {"opp2Ids": [1, 2]}, {"dopInfo": "Annulé"}):
            with self.subTest(changes=changes):
                self.client = Client()
                self.reply(champs(), games(game(**changes)))
                result = self.collect()
                self.assertEqual((result.rows, result.rejected), ([], 1))

    def test_duplicate_endpoint_ids_rejected_and_duplicate_refs_deduped(self):
        self.reply(champs(), games(game(), game(score="2:0 (1:0,1:0)")))
        result = self.collect()
        self.assertEqual((result.rows, result.rejected), ([], 1))
        self.client = Client()
        self.reply(champs(), games(game()))
        result = self.collect([reference(), reference()])
        self.assertEqual((result.rows, result.rejected, result.attempted), ([game()], 0, 2))

    def test_exact_normalized_champ_filter_and_one_read_for_many_refs(self):
        second = game(id=772297187, opp1="Al-Moqaouloun", opp2="El Qanah")
        self.reply(champs({"id": 7, "name": "Coupe d'Égypte U21", "sportId": 1},
                          {"id": 148731, "name": "COUPE D EGYPTE", "sportId": 1},
                          {"id": 8, "name": "Coupe d'Égypte", "sportId": 85},
                          {"id": 9, "name": "Coupe d'Égypte", "sportId": 1, "isCyber": True}),
                   games(game(), second))
        result = self.collect([reference(), reference(second)])
        self.assertEqual((result.rows, result.rejected, result.attempted), ([game(), second], 0, 2))
        self.assertEqual(self.urlopen.call_args_list[1].args[0].full_url, GAMES_URL)

    def test_same_name_different_champ_ids_are_both_examined(self):
        self.reply(champs({"id": 7, "name": "Coupe d'Égypte", "sportId": 1},
                          {"id": 148731, "name": "Coupe d'Égypte", "sportId": 1}),
                   games(), games(game()))
        result = self.collect()
        self.assertEqual((result.rows, result.attempted, result.rejected), ([game()], 3, 0))

    def test_same_id_in_two_championships_is_rejected_in_either_order(self):
        first = {"id": 148731, "name": "Coupe d'Égypte", "sportId": 1}
        second = {**first, "id": 7}
        for score in ("2:0 (1:0,1:0)", "3:0 (2:0,1:0)"):
            for reverse in (False, True):
                with self.subTest(score=score, reverse=reverse):
                    self.client = Client()
                    entries = [(first, game()), (second, game(champId=7, score=score))]
                    if reverse:
                        entries.reverse()
                    self.reply(champs(*(entry[0] for entry in entries)),
                               *(games(entry[1]) for entry in entries))
                    result = self.collect()
                    self.assertEqual((result.rows, result.rejected, result.attempted), ([], 1, 3))
                    self.assertIsNone(result.error)

    def test_unread_homonymous_championship_prevents_premature_acceptance(self):
        self.urlopen.side_effect = [
            Response(champs({"id": 148731, "name": "Coupe d'Égypte", "sportId": 1},
                            {"id": 7, "name": "Coupe d'Égypte", "sportId": 1})),
            Response(games(game())), urllib.error.URLError("offline")]
        result = self.collect()
        self.assertEqual((result.rows, result.rejected), ([], 1))
        self.assertIsNotNone(result.error)

    def test_kickoff_tolerance_covers_both_sides_of_daily_boundary(self):
        for kickoff, actual in ((WINDOW[0] + 300, WINDOW[0] - 300),
                                (WINDOW[0] - 300, WINDOW[0] + 300),
                                (WINDOW[0] - 900, WINDOW[0])):
            with self.subTest(kickoff=kickoff, actual=actual):
                self.client = Client()
                row = game(dateStart=actual)

                def answer(req, **kwargs):
                    query = urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query)
                    start, end = int(query["dateFrom"][0]), int(query["dateTo"][0])
                    self.assertEqual(end - start, 86400)
                    if "champId" not in query:
                        return Response(champs())
                    return Response(games(row) if start <= actual < end else games())

                self.urlopen.side_effect = answer
                result = self.collect([reference(kickoff_ts=kickoff)])
                self.assertEqual((result.rows, result.rejected, result.attempted), ([row], 0, 4))
                self.assertIsNone(result.error)

    def test_identical_row_at_inclusive_window_boundary_is_deduped(self):
        row = game(dateStart=WINDOW[0])
        self.reply(champs(), games(row), champs(), games(row))
        result = self.collect([reference(row)])
        self.assertEqual((result.rows, result.rejected, result.attempted), ([row], 0, 4))

    def test_conflicting_rows_across_windows_are_rejected(self):
        row = game(dateStart=WINDOW[0])
        other = {**row, "score": "0:1 (0:0,0:1)"}
        self.reply(champs(), games(row), champs(), games(other))
        result = self.collect([reference(row)])
        self.assertEqual((result.rows, result.rejected, result.attempted), ([], 1, 4))

    def test_unread_adjacent_window_prevents_premature_acceptance(self):
        row = game(dateStart=WINDOW[0])
        self.urlopen.side_effect = [Response(champs()), Response(games(row)),
                                   urllib.error.URLError("offline")]
        result = self.collect([reference(row)])
        self.assertEqual((result.rows, result.rejected), ([], 1))
        self.assertIsNotNone(result.error)

    def test_different_windows_are_separate_reads(self):
        earlier = game(id=123, dateStart=START - 86400)
        self.reply(champs(), games(earlier), champs(), games(game()))
        result = self.collect([reference(earlier), reference()])
        self.assertEqual((result.rows, result.attempted, result.rejected), ([earlier, game()], 4, 0))
        urls = [call.args[0].full_url for call in self.urlopen.call_args_list]
        self.assertIn("dateFrom=1794958800&dateTo=1795045200", urls[0])
        self.assertEqual(urls[2:], [CHAMPS_URL, GAMES_URL])

    def test_shifted_midnight_window_includes_each_kickoff(self):
        self.assertEqual(self.client.window_for(START), WINDOW)
        self.assertEqual(self.client.window_for(WINDOW[0]), WINDOW)
        self.assertEqual(self.client.window_for(WINDOW[1] - 1), WINDOW)
        self.assertEqual(self.client.window_for(WINDOW[1]), (WINDOW[1], WINDOW[1] + 86400))
        self.assertEqual(self.client.window_for(WINDOW[0] - 1), (WINDOW[0] - 86400, WINDOW[0]))
        for offset in (-1200, 0, 3600):
            client = Client(window_offset_seconds=offset)
            for timestamp in (START, WINDOW[0], WINDOW[1], WINDOW[1] + 1200):
                start, end = client.window_for(timestamp)
                self.assertLessEqual(start, timestamp)
                self.assertLess(timestamp, end)
                self.assertEqual(end - start, 86400)
                self.assertEqual((start - offset) % 86400, 0)
        with self.assertRaises(ValueError):
            Client(window_offset_seconds=True)
        with self.assertRaises(ValueError):
            self.client.window_for(float("nan"))

    def test_invalid_refs_never_request_network(self):
        refs = [None, {}, reference(match_id="123.1"), reference(league=""),
                reference(league="FC 26"), reference(kickoff_ts=NOW + 1),
                reference(kickoff_ts=float("inf")), reference(home=None)]
        result = self.collect(refs)
        self.assertEqual((result.rows, result.attempted, result.rejected), ([], 0, len(refs)))
        self.urlopen.assert_not_called()
        result = self.collect([])
        self.assertEqual((result.rows, result.attempted, result.rejected), ([], 0, 0))

    def test_successful_cache_30_seconds_and_mutation_isolation(self):
        self.reply(champs(), games(game()), champs(), games(game()))
        first = self.collect()
        first.rows[0]["score"] = "bad"
        self.clock.advance(29.999)
        second = self.collect()
        self.assertEqual((second.rows, second.attempted, second.rejected), ([game()], 0, 0))
        self.clock.advance(0.001)
        third = self.collect()
        self.assertEqual((third.rows, third.attempted, third.rejected), ([game()], 2, 0))
        self.assertEqual(self.urlopen.call_count, 4)

    def test_cached_rows_revalidated_against_new_refs_and_now(self):
        self.reply(champs(), games(game()))
        self.collect()
        result = self.collect([reference(home="Different")])
        self.assertEqual((result.rows, result.attempted, result.rejected), ([], 0, 1))
        result = self.client.collect_refs([reference()], now=START - 1)
        self.assertEqual((result.rows, result.attempted, result.rejected), ([], 0, 1))

    def test_empty_success_cached_but_failed_games_not_cached(self):
        self.reply({"count": 0})
        self.collect()
        self.assertEqual(self.collect().attempted, 0)
        self.client = Client()
        self.urlopen.side_effect = [Response(champs()), urllib.error.URLError("offline"), Response(games(game()))]
        first = self.collect()
        second = self.collect()
        self.assertEqual((first.attempted, second.attempted, second.rejected), (2, 1, 0))
        self.assertEqual(second.rows, [game()])

    def test_response_size_is_bounded(self):
        with patch("veritas.starz_results.MAX_RESPONSE_BYTES", 100):
            self.reply(b"x" * 101)
            result = self.collect()
        self.assertIsNotNone(result.error)
        self.assertFalse(self.client._cache)

    def test_cache_bytes_are_bounded_and_keep_raw_bytes(self):
        self.urlopen.side_effect = None
        self.urlopen.return_value = Response({"count": 0, "padding": "x" * 600})
        with patch("veritas.starz_results.MAX_CACHE_BYTES", 1000):
            self.collect()
            earlier = game(id=123, dateStart=START - 86400)
            self.collect([reference(earlier)])
        self.assertEqual(len(self.client._cache), 1)
        self.assertLessEqual(sum(len(entry[1]) for entry in self.client._cache.values()), 1000)
        self.assertTrue(all(isinstance(entry[1], bytes) for entry in self.client._cache.values()))

    def test_cache_size_bounded(self):
        self.urlopen.side_effect = None
        self.urlopen.return_value = Response({"count": 0})
        for index in range(260):
            row = game(dateStart=START - index * 86400)
            result = self.collect([reference(row)])
            self.assertEqual(result.attempted, 1)
        self.assertLessEqual(len(self.client._cache), 256)
        self.assertEqual(self.collect().attempted, 1)

    def test_zero_budget_never_requests_even_with_cache(self):
        self.reply(champs(), games(game()))
        self.collect()
        self.urlopen.reset_mock()
        result = self.collect(budget=0)
        self.assertEqual((result.attempted, result.rejected), (0, 1))
        self.assertTrue(result.budget_exceeded)
        self.assertIsNone(result.error)
        self.urlopen.assert_not_called()

    def test_remaining_timeout_and_budget_deadline(self):
        self.urlopen.side_effect = [Response(champs(), lambda: self.clock.advance(0.75)),
                                   Response(games(game()))]
        result = self.collect(budget=1.0)
        self.assertEqual((result.attempted, result.rejected), (2, 0))
        self.assertEqual([call.kwargs["timeout"] for call in self.urlopen.call_args_list], [1.0, 0.25])
        self.client = Client()
        self.urlopen.reset_mock()
        self.urlopen.side_effect = [Response(champs(), lambda: self.clock.advance(1.0))]
        result = self.collect(budget=1.0)
        self.assertEqual((result.rows, result.attempted, result.rejected), ([], 1, 1))
        self.assertTrue(result.budget_exceeded)
        self.assertIsNone(result.error)
        self.assertFalse(self.client._cache)

    def test_budget_overrun_preserves_previously_accepted_rows(self):
        second = game(id=11, champId=22, champName="Other Cup")
        self.urlopen.side_effect = [
            Response(champs({"id": 148731, "name": "Coupe d'Égypte", "sportId": 1},
                            {"id": 22, "name": "Other Cup", "sportId": 1})),
            Response(games(game())),
            Response(games(second), lambda: self.clock.advance(2)),
        ]
        result = self.collect([reference(), reference(second)], budget=1)
        self.assertEqual((result.rows, result.attempted, result.rejected), ([game()], 3, 1))
        self.assertTrue(result.budget_exceeded)
        self.assertIsNone(result.error)

    def test_invalid_budget_or_now_is_reported(self):
        for budget in (-1, True, "20", float("inf"), float("nan")):
            with self.subTest(budget=budget):
                result = self.collect(budget=budget)
                self.assertIsNotNone(result.error)
                self.assertEqual((result.attempted, result.rejected), (0, 1))
        result = self.client.collect_refs([reference()], now="bad")
        self.assertIsNotNone(result.error)
        self.urlopen.assert_not_called()


class SharedClientCase(unittest.TestCase):
    """Le cron et le worker partagent un client, donc un cache de 30 s."""

    def setUp(self):
        import veritas.starz_results as module

        self.module = module
        factory = patch.object(module, "Client")
        self.client_factory = factory.start()
        self.addCleanup(factory.stop)
        self.addCleanup(setattr, module, "_SHARED_CLIENT", None)
        module._SHARED_CLIENT = None
        self.client_factory.return_value.collect_refs.return_value = "report"

    def test_successive_calls_reuse_the_same_client(self):
        first = self.module.collect_refs([], budget=5)
        second = self.module.collect_refs([], budget=5)

        self.client_factory.assert_called_once_with()
        self.assertEqual((first, second), ("report", "report"))
        self.assertEqual(self.client_factory.return_value.collect_refs.call_count, 2)

    def test_an_explicit_client_is_used_as_given(self):
        own = Client()

        report = self.module.collect_refs([], client=own)

        self.assertEqual((report.rows, report.attempted), ([], 0))
        self.client_factory.assert_not_called()
        self.assertIsNone(self.module._SHARED_CLIENT)


if __name__ == "__main__":
    unittest.main()
