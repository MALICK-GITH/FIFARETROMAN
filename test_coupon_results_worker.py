"""Worker isolé : aucun serveur, aucune base et aucun secret réel."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

from coupon_results_worker import Backend, Config, Worker, _NoRedirect, main


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.config = Config("https://example.invalid", "x" * 40)
        self.backend = Mock()
        self.client = Mock()
        self.worker = Worker(self.config, self.backend, self.client)
        self.client.collect_refs.return_value = SimpleNamespace(
            rows=[{"id": 772297185}], rejected=0, budget_exceeded=False, error="",
            attempted=2, diagnostics=[])
        self.refs = {"items": [{"match_id": "772297185"}], "next_cursor": 42}
        self.reply = {"settled": 1, "busy": False, "review": 0}

    def test_cycle_reads_before_write(self):
        self.backend.request.side_effect = [self.refs, self.reply]
        result = self.worker.tick()
        self.assertEqual(result["settled"], 1)
        self.assertEqual(self.worker.cursor, 42)
        self.assertEqual(self.backend.request.call_args_list[0].args,
                         ("/cron/coupon-results/refs?after=0",))
        self.assertEqual(self.backend.request.call_args_list[1].args,
                         ("/cron/coupon-results/ingest", {"rows": [{"id": 772297185}]}))

    def test_no_refs_means_no_source_request_or_post(self):
        self.backend.request.return_value = {"items": [], "next_cursor": 0}
        self.worker.tick()
        self.client.collect_refs.assert_not_called()
        self.backend.request.assert_called_once()

    def test_empty_api_does_not_post_or_mark_lost(self):
        self.backend.request.return_value = self.refs
        self.client.collect_refs.return_value.rows = []
        result = self.worker.tick()
        self.backend.request.assert_called_once()
        self.assertEqual(result["settled"], 0)

    def test_busy_is_not_retried_within_pass(self):
        self.backend.request.side_effect = [self.refs, {"settled": 0, "busy": True}]
        self.assertTrue(self.worker.tick()["busy"])
        self.assertEqual(self.backend.request.call_count, 2)

    def test_uncertain_post_is_followed_by_state_read_not_blind_retry(self):
        self.backend.request.side_effect = [self.refs, TimeoutError(),
            {"items": [], "next_cursor": 0}]
        with self.assertRaises(TimeoutError):
            self.worker.tick()
        self.assertEqual(self.worker.cursor, 0)
        self.worker.tick()
        self.assertEqual(self.backend.request.call_args_list[-1].args,
                         ("/cron/coupon-results/refs?after=0",))
        self.assertEqual(self.backend.request.call_count, 3)

    def test_bad_refs_and_bad_ack_are_rejected(self):
        for data in ({}, {"items": [], "next_cursor": True},
                     {"items": [None], "next_cursor": 0}):
            self.backend.request.return_value = data
            with self.assertRaises(ValueError):
                self.worker.tick()
        self.backend.request.side_effect = [self.refs, {"settled": -1, "busy": False}]
        with self.assertRaises(ValueError):
            self.worker.tick()

    def test_source_failure_can_keep_partial_results(self):
        self.client.collect_refs.return_value.error = "HTTP 500"
        self.backend.request.side_effect = [self.refs, self.reply]
        self.assertTrue(self.worker.tick()["source_error"])

    def test_notification_dispatch_failure_is_reported_without_retry(self):
        self.backend.request.side_effect = [self.refs, {
            **self.reply, "notification_dispatch_failed": True}]
        result = self.worker.tick()
        self.assertEqual(result["settled"], 1)
        self.assertTrue(result["notification_dispatch_failed"])
        self.assertEqual(self.backend.request.call_count, 2)
        self.assertEqual(self.worker.cursor, 42)

    def test_diagnostic_counts_are_logged_but_never_sent_to_ingestion(self):
        diagnostics = [{"match_id": 99, "reason": "match_id_not_found"},
                       {"match_id": 100, "reason": "match_id_not_found"},
                       {"match_id": 101, "reason": "periods_incomplete"}]
        self.client.collect_refs.return_value.diagnostics = diagnostics
        self.client.collect_refs.return_value.rejected = 3
        self.backend.request.side_effect = [self.refs, self.reply]
        result = self.worker.tick()
        self.assertEqual(result["diagnostics"], diagnostics)
        self.assertEqual(result["rejected_reasons"], {
            "match_id_not_found": 2, "periods_incomplete": 1})
        self.assertEqual(result["attempted"], 2)
        self.assertEqual(self.backend.request.call_args.args[1], {"rows": [{"id": 772297185}]})
        self.assertNotIn(self.config.cron_secret, json.dumps(result))

    def test_main_prints_one_line_per_rejection_without_heartbeat_file_write(self):
        diagnostic = {"match_id": 99, "reason": "match_id_not_found",
                      "message": "Identifiant absent du championnat consulté."}
        summary = {"event": "coupon_results", "refs": 1, "rows": 0, "settled": 0,
                   "diagnostics": [diagnostic], "rejected_reasons": {"match_id_not_found": 1}}
        output = io.StringIO()
        with patch("sys.argv", ["coupon_results_worker.py", "--once"]), \
                patch("coupon_results_worker.Config.from_env", return_value=self.config), \
                patch("coupon_results_worker.Worker") as worker, \
                patch("coupon_results_worker.HEARTBEAT") as heartbeat, \
                patch("coupon_results_worker.signal.signal"), redirect_stdout(output):
            worker.return_value.tick.return_value = summary
            self.assertEqual(main(), 0)
            worker.return_value.tick.assert_called_once()
            heartbeat.write_text.assert_called_once()
        lines = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["event"], "coupon_results")
        self.assertNotIn("diagnostics", lines[0])
        self.assertEqual(lines[1], {"event": "coupon_result_rejected", **diagnostic})
        self.assertNotIn(self.config.cron_secret, output.getvalue())

    def test_zero_results_still_reports_each_rejection_without_post(self):
        report = self.client.collect_refs.return_value
        report.rows = []
        report.rejected = 45
        report.diagnostics = [{"match_id": i, "reason": "championship_not_found"}
                              for i in range(45)]
        self.backend.request.return_value = self.refs
        result = self.worker.tick()
        self.assertEqual(len(result["diagnostics"]), 45)
        self.assertEqual(result["rejected_reasons"], {"championship_not_found": 45})
        self.backend.request.assert_called_once()

    def test_configuration_never_loads_dotenv(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                Config.from_env()
        env = {"COUPON_RESULTS_SERVER_URL": "https://example.invalid/",
               "TRACKING_CRON_SECRET": "x" * 40}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(Config.from_env(), self.config)

    def test_plain_http_credentials_and_short_secret_rejected(self):
        for url in ("http://example.invalid", "https://me:pass@example.invalid",
                    "https://example.invalid/path", "https://example.invalid?key=x"):
            with patch.dict(os.environ, {"COUPON_RESULTS_SERVER_URL": url,
                    "TRACKING_CRON_SECRET": "x" * 40}, clear=True):
                with self.assertRaises(ValueError):
                    Config.from_env()
        with patch.dict(os.environ, {"COUPON_RESULTS_SERVER_URL": self.config.server_url,
                "TRACKING_CRON_SECRET": "short"}, clear=True):
            with self.assertRaises(ValueError):
                Config.from_env()

    def test_backend_secret_in_header_only(self):
        backend = Backend(self.config)
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = json.dumps(self.reply).encode()
        backend.opener = Mock()
        backend.opener.open.return_value = response
        self.assertEqual(backend.request("/cron/coupon-results/ingest", {"rows": []}), self.reply)
        req = backend.opener.open.call_args.args[0]
        self.assertEqual(req.get_header("X-cron-secret"), "x" * 40)
        self.assertNotIn("x" * 40, req.full_url)
        self.assertNotIn("x" * 40, req.data.decode())

    def test_redirect_does_not_leak_secret(self):
        with self.assertRaises(RuntimeError):
            _NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid")


if __name__ == "__main__":
    unittest.main()
