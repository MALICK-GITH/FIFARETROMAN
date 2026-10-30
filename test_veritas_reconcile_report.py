"""Tests du rapport de réconciliation historique (fonctions pures, sans base)."""

import datetime as dt
import importlib.util
import os
import sys
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "scripts", "veritas_reconcile_report.py")
spec = importlib.util.spec_from_file_location("veritas_reconcile_report", SCRIPT)
report_module = importlib.util.module_from_spec(spec)
sys.modules["veritas_reconcile_report"] = report_module
spec.loader.exec_module(report_module)


def pick(row_id, status, match_id="m1", market_key="1x2", side="HOME", line=None,
         selection="A", settled_by=None, days_old=0):
    return {
        "id": row_id, "match_id": match_id, "league": "L", "market_key": market_key,
        "selection": selection, "side": side, "line": line, "probability": 0.5,
        "status": status, "kickoff": None,
        "created_at": dt.datetime.now() - dt.timedelta(days=days_old),
        "settled_by": settled_by,
    }


class ReconcileReportCase(unittest.TestCase):
    def test_analyse_counts_backlog(self):
        data = {
            "has_marker": True, "has_provenance": True,
            "picks": [
                pick(1, "won", settled_by="veritas-v1"),
                pick(2, "lost", side="AWAY", selection="B"),  # legacy, sans provenance
                pick(3, "pending", match_id="m2"),     # réglable : marqueur présent
                pick(4, "pending", match_id="m3", days_old=10),
                pick(5, "pending", match_id="m4", market_key="corners"),
                pick(6, "won", market_key="total", side="OVER", settled_by="veritas-v1"),
                pick(7, "won", market_key="total", side="OVER", settled_by="veritas-v1"),  # doublon de 6
            ],
            "results": {
                "m1": {"match_id": "m1", "finished": True, "home_score": 2,
                       "away_score": 1, "last_seen_at": None, "finish_marker": "[\"F=True\"]"},
                "m2": {"match_id": "m2", "finished": True, "home_score": 0,
                       "away_score": 0, "last_seen_at": None, "finish_marker": "[\"F=True\"]"},
                "m3": {"match_id": "m3", "finished": False, "home_score": None,
                       "away_score": None, "last_seen_at": None, "finish_marker": None},
            },
        }
        report = report_module.analyse(data)
        self.assertEqual(report["totals"]["predictions"], 7)
        self.assertEqual(report["totals"]["decided"], 4)
        self.assertEqual(report["provenance"]["decided_without_veritas"], 1)
        self.assertEqual(report["provenance"]["decided_without_finish_marker"], 0)
        self.assertEqual(report["provenance"]["pending_settleable_now"], 1)
        self.assertEqual(report["provenance"]["pending_older_than_7d"], 1)
        self.assertEqual(report["markets_not_covered"], {"corners": 1})
        self.assertEqual(report["duplicate_groups"], 1)
        self.assertEqual(report["duplicate_picks"], 2)
        self.assertEqual(report["results_with_score_without_marker"], 0)

    def test_missing_marker_column_is_reported(self):
        data = {
            "has_marker": False, "has_provenance": False,
            "picks": [{"id": 1, "match_id": "m1", "league": "L", "market_key": "1x2",
                       "selection": "A", "side": "HOME", "line": None, "probability": 0.5,
                       "status": "won", "kickoff": None, "created_at": dt.datetime(2026, 10, 1)}],
            "results": {"m1": {"match_id": "m1", "finished": True, "home_score": 1,
                               "away_score": 0, "last_seen_at": None}},
        }
        report = report_module.analyse(data)
        self.assertFalse(report["schema"]["finish_marker"])
        self.assertEqual(report["provenance"]["decided_without_finish_marker"], 1)
        markdown = report_module.render_markdown(report)
        self.assertIn("ABSENTE (migration requise)", markdown)


if __name__ == "__main__":
    unittest.main()
