"""Journalise les requêtes du site dans une table Supabase séparée."""

import os
import queue
import threading
import time
import uuid

from flask import current_app, g, request, session
from sqlalchemy import BigInteger, Column, DateTime, Integer, MetaData, String, Table, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import make_url
from sqlalchemy import create_engine


_metadata = MetaData()
_table = Table(
    "site_action_audit",
    _metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("request_id", String(36), nullable=False, unique=True),
    Column("occurred_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("user_id", Integer, nullable=True),
    Column("method", String(10), nullable=False),
    Column("path", String(512), nullable=False),
    Column("endpoint", String(128), nullable=True),
    Column("status_code", Integer, nullable=False),
    Column("duration_ms", Integer, nullable=False),
    Column("ip_address", String(45), nullable=True),
    Column("user_agent", String(512), nullable=True),
)

_engine = None
_engine_lock = threading.Lock()
_schema_ready = False
_queue = queue.Queue(maxsize=1000)
_worker = None
_worker_lock = threading.Lock()


def _get_engine():
    global _engine
    if _engine is not None:
        return _engine
    connection_url = os.getenv("SUPABASE_AUDIT_DATABASE_URL")
    if not connection_url:
        return None
    with _engine_lock:
        if _engine is None:
            url = make_url(connection_url)
            password = os.getenv("SUPABASE_AUDIT_DATABASE_PASSWORD")
            if password:
                url = url.set(password=password)
            if url.drivername == "postgresql":
                url = url.set(drivername="postgresql+psycopg")
            if (url.host and url.host.endswith(".pooler.supabase.com")
                    and (url.port or 5432) == 5432):
                url = url.set(port=6543)
            if "sslmode" not in url.query:
                url = url.update_query_dict({"sslmode": "require"})
            options = {
                "pool_size": 1,
                "max_overflow": 1,
                "pool_pre_ping": False,
                "pool_recycle": 240,
            }
            if url.drivername.endswith("+psycopg"):
                options["connect_args"] = {"prepare_threshold": None}
            _engine = create_engine(url, **options)
    return _engine


def _ensure_worker():
    global _worker
    if _worker is not None and _worker.is_alive():
        return
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_worker_loop,
                                       name="site-audit-writer", daemon=True)
            _worker.start()


def _write_row(row, logger):
    global _schema_ready
    engine = _get_engine()
    if engine is None:
        return
    try:
        with engine.begin() as connection:
            if not _schema_ready:
                _metadata.create_all(connection)
                _schema_ready = True
            statement = pg_insert(_table).values(**row).on_conflict_do_nothing(
                index_elements=["request_id"]
            )
            connection.execute(statement)
    except Exception as exc:
        # Never fail a user's request because the separate audit database is down.
        logger.warning("Supabase audit write failed (%s)", type(exc).__name__)


def _worker_loop():
    while True:
        item = _queue.get()
        try:
            if item is None:
                return
            row, logger = item
            _write_row(row, logger)
        except Exception:
            pass
        finally:
            _queue.task_done()


def _record(response):
    engine = _get_engine()
    if engine is None:
        return response

    started = getattr(g, "_audit_started", time.perf_counter())
    actor_id = session.get("user_id") or session.get("admin_id")
    try:
        actor_id = int(actor_id) if actor_id is not None else None
    except (TypeError, ValueError):
        actor_id = None

    row = {
        "request_id": str(uuid.uuid4()),
        "user_id": actor_id,
        "method": request.method[:10],
        # Do not store query parameters: they can contain tokens or personal data.
        "path": request.path[:512],
        "endpoint": (request.endpoint or "")[:128] or None,
        "status_code": response.status_code,
        "duration_ms": max(0, int((time.perf_counter() - started) * 1000)),
        "ip_address": (request.remote_addr or "")[:45] or None,
        "user_agent": request.user_agent.string[:512] or None,
    }

    _ensure_worker()
    try:
        _queue.put_nowait((row, current_app._get_current_object().logger))
    except queue.Full:
        pass
    return response


def register_site_audit(app):
    """Attach request timing and post-response audit recording to Flask."""

    @app.before_request
    def _start_audit_timer():
        g._audit_started = time.perf_counter()

    app.after_request(_record)
