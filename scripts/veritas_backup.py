"""Sauvegarde des tables de suivi avant le chantier VERITAS.

Deux protections complémentaires :
  - un instantané en base (CREATE TABLE ... AS SELECT), lecture seule sur l'existant ;
  - un export JSONL local, relisible sans accès réseau.

Le script est idempotent : un instantané déjà présent n'est jamais recréé.
Aucune écriture ne touche les tables d'origine.
"""

import hashlib
import json
import os
import sys
import time

from sqlalchemy import create_engine, text

STAMP = "20261030"
TABLES = (
    "tracked_predictions",
    "tracking_match_results",
    "tracking_match_observations",
    "tracking_coupons",
)


def database_url():
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        for line in open(".env", encoding="utf-8", errors="ignore"):
            if line.strip().startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
    if not url:
        raise SystemExit("DATABASE_URL introuvable (.env).")
    return "postgresql://" + url[len("postgres://"):] if url.startswith("postgres://") else url


def connect(url, attempts=4):
    engine = create_engine(url, connect_args={"connect_timeout": 15})
    for attempt in range(attempts):
        try:
            return engine.connect()
        except Exception as exc:  # réseau Supabase capricieux
            print(f"  connexion {attempt + 1}/{attempts} échouée : {type(exc).__name__}")
            time.sleep(3)
    raise SystemExit("Connexion impossible à la base.")


def main():
    out_dir = os.path.join("backups", f"veritas-{STAMP}")
    os.makedirs(out_dir, exist_ok=True)
    conn = connect(database_url())
    manifest = {"stamp": STAMP, "tables": {}}

    with conn:
        for table in TABLES:
            bak = f"{table}_bak_{STAMP}"
            with conn.begin():
                exists = conn.execute(text("select to_regclass(:n)"), {"n": bak}).scalar()
                before = conn.execute(text(f"select count(*) from {table}")).scalar()
            if exists:
                print(f"[{table}] instantané {bak} déjà présent")
            else:
                with conn.begin():
                    conn.execute(text(f"create table {bak} as select * from {table}"))
                print(f"[{table}] instantané créé : {bak}")
            with conn.begin():
                after = conn.execute(text(f"select count(*) from {bak}")).scalar()

            digest = hashlib.sha256()
            path = os.path.join(out_dir, f"{table}.jsonl")
            with conn.begin(), open(path, "w", encoding="utf-8", newline="\n") as handle:
                result = conn.execute(text(f"select * from {table} order by 1"))
                for row in result.mappings():
                    line = json.dumps(dict(row), default=str, ensure_ascii=False)
                    handle.write(line + "\n")
                    digest.update(line.encode("utf-8"))

            status = "ok" if before == after else "ECART"
            print(f"[{table}] {before} lignes en base, {after} dans l'instantané — {status}")
            manifest["tables"][table] = {
                "rows": before, "snapshot_rows": after, "snapshot": bak,
                "export": path, "sha256": digest.hexdigest(), "status": status,
            }

    manifest_path = os.path.join(out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    print(f"\nManifeste : {manifest_path}")
    if any(item["status"] != "ok" for item in manifest["tables"].values()):
        print("ATTENTION : un écart de comptage a été détecté.")
        sys.exit(1)


if __name__ == "__main__":
    main()
