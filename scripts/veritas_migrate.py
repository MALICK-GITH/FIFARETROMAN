"""Migration VERITAS (additive) : tables de vérification + colonnes de preuve.

Idempotent. Ne supprime rien, ne réécrit aucune donnée métier.
Usage : python scripts/veritas_migrate.py [--dry-run]
"""

import os
import sys

from dotenv import load_dotenv
from flask import Flask
from sqlalchemy import inspect, text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import db  # noqa: E402

NEW_TABLES = ("veritas_result_sources", "veritas_settlements", "veritas_review_queue",
              "veritas_audit_log", "veritas_job_locks")

NEW_COLUMNS = {
    "tracked_predictions": {
        "snapshot_version": "INTEGER NOT NULL DEFAULT 1",
        "snapshot_hash": "VARCHAR(64)",
        "rule_version": "VARCHAR(32)",
        "settled_by": "VARCHAR(32)",
    },
    "tracking_match_results": {
        "finish_marker": "VARCHAR(160)",
        "finish_observed_at": "TIMESTAMP",
        "source_payload_hash": "VARCHAR(64)",
    },
}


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


def migrate(dry_run=False):
    app, uri = build_app()
    dialect = "sqlite" if uri.startswith("sqlite") else "postgresql"
    print(f"Base cible : {dialect} ({uri.split('@')[-1] if '@' in uri else uri})")

    with app.app_context():
        inspector = inspect(db.engine)
        existing = set(inspector.get_table_names())

        missing_tables = [name for name in NEW_TABLES if name not in existing]
        print(f"Tables VERITAS manquantes : {missing_tables or 'aucune'}")
        if dry_run:
            print("Mode --dry-run : aucune écriture.")
            return 0
        if missing_tables:
            db.create_all()
            existing_after = set(inspect(db.engine).get_table_names())
            created = [name for name in missing_tables if name in existing_after]
            print(f"Tables créées : {created}")
            if len(created) != len(missing_tables):
                print("ERREUR : toutes les tables VERITAS n'ont pas été créées.")
                return 1

        with db.engine.begin() as conn:
            for table, columns in NEW_COLUMNS.items():
                if table not in existing:
                    print(f"Table {table} absente : colonnes ignorées.")
                    continue
                present = {column["name"] for column in inspect(db.engine).get_columns(table)}
                for name, definition in columns.items():
                    if name in present:
                        print(f"  {table}.{name} : déjà présent")
                        continue
                    if dialect == "postgresql":
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {definition}"))
                    else:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))
                    print(f"  {table}.{name} : ajouté")

        final = inspect(db.engine)
        print("\nVérification :")
        for name in NEW_TABLES:
            print(f"  {name}: {'ok' if name in final.get_table_names() else 'ABSENTE'}")
        for table, columns in NEW_COLUMNS.items():
            present = {column["name"] for column in final.get_columns(table)}
            status = "ok" if set(columns) <= present else "INCOMPLET"
            print(f"  {table}: {status}")
    return 0


if __name__ == "__main__":
    sys.exit(migrate(dry_run="--dry-run" in sys.argv))
