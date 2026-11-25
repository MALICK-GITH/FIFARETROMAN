"""Crédite tous les comptes d'un bonus de prédictions et annonce le push.

Le script parle directement à PostgreSQL avec psycopg (pas de SQLAlchemy, pas
d'import de ``fifa1``) : il ne démarre aucun planificateur et ne touche qu'aux
tables de crédits, de notifications et de push.

Il est idempotent par la clé ``--reason`` : si des transactions portent déjà
cette raison, il refuse de rejouer le bonus.

Exemples :
  python scripts/grant_promo_credits.py --amount 3 --reason promo_3credits_20261124
  python scripts/grant_promo_credits.py --amount 3 --reason promo_3credits_20261124 --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

DEFAULT_TITLE = "3 crédits offerts"
DEFAULT_MESSAGE = ("3 crédits de prédiction viennent d'être ajoutés à votre compte. "
                   "Analysez un match FIFA, PES ou réel dès maintenant.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--amount", type=int, default=3,
                        help="Crédits ajoutés à chaque compte (défaut : 3).")
    parser.add_argument("--reason", required=True,
                        help="Clé d'idempotence et motif de la transaction.")
    parser.add_argument("--apply", action="store_true",
                        help="Écrit réellement en base et envoie le push.")
    parser.add_argument("--force", action="store_true",
                        help="Rejoue même si la raison existe déjà.")
    parser.add_argument("--admin-id", type=int, default=None,
                        help="Compte auteur de l'annonce (défaut : premier admin).")
    parser.add_argument("--title", default=DEFAULT_TITLE,
                        help="Titre de la notification et du push.")
    parser.add_argument("--message", default=DEFAULT_MESSAGE,
                        help="Message de la notification et du push.")
    parser.add_argument("--skip-push", action="store_true",
                        help="Crée l'annonce interne sans envoyer de push.")
    return parser.parse_args()


def connect_with_retry(database_url: str, attempts: int = 3):
    import psycopg

    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return psycopg.connect(
                database_url, connect_timeout=15,
                keepalives=1, keepalives_idle=30, keepalives_interval=10,
                keepalives_count=3)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            print(f"Connexion {attempt}/{attempts} échouée : {type(exc).__name__}",
                  file=sys.stderr)
            time.sleep(3 * attempt)
    raise SystemExit(f"Connexion à la base impossible : {last_error}")


def main() -> int:
    args = parse_args()
    if args.amount <= 0 or args.amount > 1000:
        print("Montant invalide : attendu entre 1 et 1000.")
        return 2
    database_url = (os.getenv("DATABASE_URL") or "").strip()
    if not database_url:
        print("DATABASE_URL manquant dans .env.")
        return 2

    with connect_with_retry(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select count(*) from prediction_credit_transactions where reason = %s",
                (args.reason,))
            existing = cur.fetchone()[0]
            if existing and not args.force:
                print(json.dumps({"status": "already_granted", "transactions": existing,
                                  "reason": args.reason}, ensure_ascii=False))
                return 1

            cur.execute("select id, username from users order by id asc")
            users = cur.fetchall()
            if not users:
                print("Aucun compte à créditer.")
                return 1

            if args.admin_id:
                cur.execute("select id, username from users where id = %s", (args.admin_id,))
            else:
                cur.execute("select id, username from users where coalesce(is_admin, false) "
                            "order by id asc limit 1")
            admin = cur.fetchone()
            if not admin:
                print("Aucun compte administrateur pour signer l'annonce.")
                return 1
            admin_id, admin_name = admin

            cur.execute("select user_id, credits from prediction_credit_balances")
            balances = {row[0]: int(row[1] or 0) for row in cur.fetchall()}
            before_total = sum(balances.values())

            summary = {
                "status": "dry_run" if not args.apply else "applied",
                "amount": args.amount,
                "reason": args.reason,
                "accounts": len(users),
                "balances_existing": len(balances),
                "total_before": before_total,
                "total_after": before_total + args.amount * len(users),
                "admin": f"{admin_id}:{admin_name}",
            }

            if not args.apply:
                summary["sample"] = [
                    {"user_id": user_id, "username": name,
                     "before": balances.get(user_id, 0),
                     "after": balances.get(user_id, 0) + args.amount}
                    for user_id, name in users[:5]
                ]
                conn.rollback()
                print(json.dumps(summary, ensure_ascii=False, indent=2))
                return 0

            for user_id, _name in users:
                cur.execute(
                    "insert into prediction_credit_balances (user_id, credits, updated_at) "
                    "values (%s, %s, now()) "
                    "on conflict (user_id) do update "
                    "set credits = prediction_credit_balances.credits + %s, updated_at = now()",
                    (user_id, args.amount, args.amount))
                cur.execute(
                    "insert into prediction_credit_transactions "
                    "(user_id, amount, reason, admin_id, created_at) "
                    "values (%s, %s, %s, %s, now())",
                    (user_id, args.amount, args.reason, admin_id))

            cur.execute(
                "insert into notifications "
                "(user_id, is_global, title, message, priority, notification_type, "
                " display_duration, is_read, created_by, created_at) "
                "values (null, true, %s, %s, 'normal', 'credits', 7000, false, %s, now()) "
                "returning id",
                (args.title, args.message, admin_id))
            notification_id = cur.fetchone()[0]
            conn.commit()

            summary["notification_id"] = notification_id
            summary["push"] = "skipped"
            if not args.skip_push:
                cur.execute(
                    "select distinct d.token from push_devices d "
                    "where length(d.token) > 80 "
                    "  and d.user_id not in (select user_id from push_preferences "
                    "                         where credits = false)")
                tokens = [row[0] for row in cur.fetchall()]
                conn.commit()

                from push_notifications import send_push

                result = send_push(
                    tokens, args.title, args.message,
                    kind="global", route="subscription", channel="credits",
                    dedupe_key=args.reason, notification_id=notification_id)
                summary["push"] = result
                summary["devices"] = len(tokens)

                try:
                    cur.execute(
                        "insert into push_delivery_logs "
                        "(created_at, kind, user_id, title, route, channel, dedupe_key, "
                        " attempted, sent, failed, removed_tokens, errors, reason) "
                        "values (now(), 'global', null, %s, 'subscription', 'credits', %s, "
                        "        %s, %s, %s, %s, %s, %s)",
                        (args.title[:200], args.reason[:160],
                         result.get("attempted", 0), result.get("sent", 0),
                         result.get("failed", 0), result.get("removed", 0),
                         (", ".join(result.get("errors") or []) or None),
                         (result.get("reason") or None)))
                    conn.commit()
                except Exception as exc:  # noqa: BLE001
                    conn.rollback()
                    print(f"Journal push non écrit : {type(exc).__name__}", file=sys.stderr)

            print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
