"""Rapport de réconciliation historique VERITAS — lecture seule.

Inventorie l'arriéré existant avant migration : provenance manquante, résultats
sans marqueur de fin, marchés non couverts, doublons, sélections bloquées.
N'écrit rien en base ; produit un rapport Markdown + JSON dans backups/.

Usage : python scripts/veritas_reconcile_report.py [--output-dir backups/veritas-report]
"""

import datetime as dt
import json
import os
import sys
from collections import Counter, defaultdict

from dotenv import load_dotenv
from flask import Flask
from sqlalchemy import inspect

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import db, TrackedPrediction, TrackingMatchResult  # noqa: E402
from veritas.markets import MARKET_KEYS  # noqa: E402
from veritas.store import ACTOR, DECIDED  # noqa: E402


def build_app():
    load_dotenv()
    uri = os.getenv("DATABASE_URL", "sqlite:///oracxpred.db")
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    if not uri.startswith("sqlite"):
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
            "pool_size": 2, "max_overflow": 3, "pool_timeout": 10,
            "pool_recycle": 280, "pool_pre_ping": True,
        }
    db.init_app(app)
    return app, uri


def _columns(table):
    return {column["name"] for column in inspect(db.engine).get_columns(table)}


def collect():
    pick_columns = [TrackedPrediction.id, TrackedPrediction.match_id,
                    TrackedPrediction.league, TrackedPrediction.market_key,
                    TrackedPrediction.selection, TrackedPrediction.side,
                    TrackedPrediction.line, TrackedPrediction.probability,
                    TrackedPrediction.status, TrackedPrediction.kickoff,
                    TrackedPrediction.created_at]
    result_columns = [TrackingMatchResult.match_id, TrackingMatchResult.finished,
                      TrackingMatchResult.home_score, TrackingMatchResult.away_score,
                      TrackingMatchResult.last_seen_at]
    pick_fields = _columns(TrackedPrediction.__tablename__)
    result_fields = _columns(TrackingMatchResult.__tablename__)
    has_marker = "finish_marker" in result_fields
    has_provenance = "settled_by" in pick_fields
    if has_provenance:
        pick_columns.append(TrackedPrediction.settled_by)
    if has_marker:
        result_columns.append(TrackingMatchResult.finish_marker)

    pick_rows = db.session.query(*pick_columns).all()
    pick_names = [column.name for column in pick_columns]
    result_rows = db.session.query(*result_columns).all()
    result_names = [column.name for column in result_columns]
    return {
        "picks": [dict(zip(pick_names, row)) for row in pick_rows],
        "results": {row.match_id: dict(zip(result_names, row)) for row in result_rows},
        "has_marker": has_marker, "has_provenance": has_provenance,
    }


def analyse(data):
    picks, results = data["picks"], data["results"]
    decided = [row for row in picks if row["status"] in DECIDED]
    pending = [row for row in picks if row["status"] not in DECIDED]

    def marker(match_id):
        result = results.get(match_id)
        return result.get("finish_marker") if result else None

    legacy_decided = [row for row in decided
                      if not (data["has_provenance"] and row.get("settled_by") == ACTOR)]
    without_marker = [row for row in decided if not marker(row["match_id"])]
    without_scores = [row for row in decided
                      if row["match_id"] not in results
                      or results[row["match_id"]]["home_score"] is None]
    settleable = [row for row in pending if marker(row["match_id"])]
    unsupported = [row for row in picks if row["market_key"] not in MARKET_KEYS]
    duplicates = defaultdict(list)
    for row in picks:
        duplicates[(row["match_id"], row["market_key"], row["side"],
                    row["line"], row["selection"])].append(row["id"])
    duplicate_groups = {key: ids for key, ids in duplicates.items() if len(ids) > 1}
    cutoff = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=7)
    stuck = [row for row in pending if row["created_at"] and row["created_at"] < cutoff]
    score_without_marker = [row for row in results.values()
                            if row["home_score"] is not None and not row.get("finish_marker")]
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat(),
        "schema": {"finish_marker": data["has_marker"], "settled_by": data["has_provenance"]},
        "totals": {
            "predictions": len(picks), "decided": len(decided), "pending": len(pending),
            "results": len(results),
        },
        "statuses": dict(Counter(row["status"] for row in picks)),
        "markets": dict(Counter(row["market_key"] for row in picks)),
        "provenance": {
            "decided_without_veritas": len(legacy_decided),
            "decided_without_finish_marker": len(without_marker),
            "decided_without_scores": len(without_scores),
            "pending_settleable_now": len(settleable),
            "pending_older_than_7d": len(stuck),
        },
        "markets_not_covered": dict(Counter(row["market_key"] for row in unsupported)),
        "duplicate_groups": len(duplicate_groups),
        "duplicate_picks": sum(len(ids) for ids in duplicate_groups.values()),
        "results_with_score_without_marker": len(score_without_marker),
    }


def render_markdown(report):
    lines = [
        "# Rapport de réconciliation VERITAS",
        "",
        f"Généré le : {report['generated_at']} (UTC)",
        "",
        "## Schéma",
        f"- Colonne `finish_marker` : {'présente' if report['schema']['finish_marker'] else 'ABSENTE (migration requise)'}",
        f"- Colonne `settled_by` : {'présente' if report['schema']['settled_by'] else 'ABSENTE (migration requise)'}",
        "",
        "## Volumétrie",
    ]
    for key, value in report["totals"].items():
        lines.append(f"- {key} : {value}")
    lines += ["", "## Statuts", "| Statut | Nombre |", "| --- | --- |"]
    for status, count in sorted(report["statuses"].items(), key=lambda item: -item[1]):
        lines.append(f"| {status} | {count} |")
    lines += ["", "## Arriéré de vérification", "| Indicateur | Nombre |", "| --- | --- |"]
    for key, value in report["provenance"].items():
        lines.append(f"| {key} | {value} |")
    lines += ["", "## Marchés non couverts par les règles VERITAS", ""]
    if report["markets_not_covered"]:
        for market, count in report["markets_not_covered"].items():
            lines.append(f"- `{market}` : {count}")
    else:
        lines.append("- Aucun")
    lines += ["", "## Doublons", ""]
    lines.append(f"- Groupes de sélections dupliquées : {report['duplicate_groups']}")
    lines.append(f"- Sélections concernées : {report['duplicate_picks']}")
    lines += ["", "## Lecture", ""]
    lines.append("- Les sélections déjà réglées sans marqueur de fin ne sont pas rejugées : "
                 "elles restent affichées telles qu'elles ont été publiées.")
    lines.append("- Les sélections en attente dont le résultat porte un marqueur seront "
                 "réglées au prochain passage, sans réécriture de l'historique.")
    return "\n".join(lines) + "\n"


def main():
    app, uri = build_app()
    print(f"Base cible : {'sqlite' if uri.startswith('sqlite') else 'postgresql'}")
    with app.app_context():
        report = analyse(collect())
    out_dir = "backups/veritas-report"
    if "--output-dir" in sys.argv:
        out_dir = sys.argv[sys.argv.index("--output-dir") + 1]
    os.makedirs(out_dir, exist_ok=True)
    stem = f"reconciliation-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    json_path = os.path.join(out_dir, f"{stem}.json")
    md_path = os.path.join(out_dir, f"{stem}.md")
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    with open(md_path, "w", encoding="utf-8") as handle:
        handle.write(render_markdown(report))
    print(render_markdown(report))
    print(f"Rapport écrit : {md_path}")
    print(f"Données brutes : {json_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
