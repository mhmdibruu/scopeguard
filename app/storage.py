"""Storage adapter: the ONLY file that knows we use SQLite.

Everything else calls these functions. To move to Supabase/Postgres later,
rewrite this file with the same function names and nothing else changes.

Multi-tenant rule: every table has agency_id, and every function that reads
agency data takes agency_id and filters by it. The one exception is
get_project_by_token(): the client's secret link IS their identity, so it looks
the project up by token and then tells us which agency it belongs to.
"""
import json
import secrets
import sqlite3
from datetime import datetime, timezone

from app.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS agencies (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    slug         TEXT NOT NULL UNIQUE,
    hourly_rate  REAL NOT NULL,
    brand_color  TEXT
);

CREATE TABLE IF NOT EXISTS projects (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id    INTEGER NOT NULL REFERENCES agencies(id),
    name         TEXT NOT NULL,
    client_name  TEXT NOT NULL,
    phase        TEXT NOT NULL,
    sow_text     TEXT NOT NULL DEFAULT '',
    included     TEXT NOT NULL DEFAULT '[]',   -- JSON list of features in the SOW
    excluded     TEXT NOT NULL DEFAULT '[]',   -- JSON list of features explicitly out
    client_token TEXT NOT NULL UNIQUE,         -- the secret in the client's /c/<token> link
    signed_on    TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id    INTEGER NOT NULL REFERENCES agencies(id),
    project_id   INTEGER NOT NULL REFERENCES projects(id),
    name         TEXT NOT NULL,
    status       TEXT NOT NULL,                -- Completed / In Progress / Pending
    progress     INTEGER NOT NULL DEFAULT 0,   -- 0..100
    note         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS conversations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id    INTEGER NOT NULL REFERENCES agencies(id),
    project_id   INTEGER NOT NULL REFERENCES projects(id),
    call_secret  TEXT NOT NULL,                -- baked into this call's tool URLs/headers
    room_name    TEXT,                         -- voice platform's call id (Hey Koala room)
    started_at   TEXT NOT NULL,
    ended_at     TEXT,                         -- set once; makes "end call" idempotent
    transcript   TEXT NOT NULL DEFAULT '[]',   -- JSON [{role, text}]
    flagged      TEXT NOT NULL DEFAULT '[]',   -- JSON [{feature, client_words, at}]
    cancelled    TEXT NOT NULL DEFAULT '[]'    -- JSON [{feature, at}]
);

CREATE TABLE IF NOT EXISTS change_orders (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    agency_id          INTEGER NOT NULL REFERENCES agencies(id),
    project_id         INTEGER NOT NULL REFERENCES projects(id),
    conversation_id    INTEGER REFERENCES conversations(id),
    feature_name       TEXT NOT NULL,
    reason             TEXT NOT NULL,          -- internal: never shown to the client
    estimated_hours    REAL NOT NULL,          -- internal: never shown to the client
    estimated_cost     REAL NOT NULL,          -- shown to client ONLY once approved
    transcript_snippet TEXT NOT NULL DEFAULT '',
    status             TEXT NOT NULL DEFAULT 'pending',   -- pending / approved
    created_at         TEXT NOT NULL,
    approved_at        TEXT
);
"""

JSON_COLUMNS = {"included", "excluded", "transcript", "flagged", "cancelled"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    # A fresh connection per call keeps things simple and thread-safe.
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _row(row: sqlite3.Row | None) -> dict | None:
    """Turn a DB row into a plain dict and decode the JSON columns."""
    if row is None:
        return None
    d = dict(row)
    for key in JSON_COLUMNS & d.keys():
        d[key] = json.loads(d[key] or "[]")
    return d


def _rows(rows) -> list[dict]:
    return [_row(r) for r in rows]


def init_schema() -> None:
    with _connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Tiny migration for databases created before room_name existed.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(conversations)")}
        if "room_name" not in cols:
            conn.execute("ALTER TABLE conversations ADD COLUMN room_name TEXT")


# ---------- agencies ----------

def list_agencies() -> list[dict]:
    with _connect() as conn:
        return _rows(conn.execute("SELECT * FROM agencies ORDER BY id"))


def get_agency(agency_id: int) -> dict | None:
    with _connect() as conn:
        return _row(conn.execute("SELECT * FROM agencies WHERE id = ?", (agency_id,)).fetchone())


def get_agency_by_slug(slug: str) -> dict | None:
    with _connect() as conn:
        return _row(conn.execute("SELECT * FROM agencies WHERE slug = ?", (slug,)).fetchone())


def create_agency(name: str, slug: str, hourly_rate: float, brand_color: str | None = None) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO agencies (name, slug, hourly_rate, brand_color) VALUES (?, ?, ?, ?)",
            (name, slug, hourly_rate, brand_color),
        )
        return cur.lastrowid


# ---------- projects ----------

def create_project(agency_id: int, name: str, client_name: str, phase: str, sow_text: str,
                   included: list[str], excluded: list[str], signed_on: str | None = None) -> dict:
    token = secrets.token_urlsafe(16)  # ~128 bits: unguessable
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO projects (agency_id, name, client_name, phase, sow_text,
                                     included, excluded, client_token, signed_on)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (agency_id, name, client_name, phase, sow_text,
             json.dumps(included), json.dumps(excluded), token, signed_on),
        )
        new_id = cur.lastrowid
    # Read back AFTER the `with` block, which is when SQLite commits.
    return get_project(agency_id, new_id)


def list_projects(agency_id: int) -> list[dict]:
    with _connect() as conn:
        return _rows(conn.execute(
            "SELECT * FROM projects WHERE agency_id = ? ORDER BY id", (agency_id,)))


def get_project(agency_id: int, project_id: int) -> dict | None:
    with _connect() as conn:
        return _row(conn.execute(
            "SELECT * FROM projects WHERE id = ? AND agency_id = ?",
            (project_id, agency_id)).fetchone())


def get_project_by_token(token: str) -> dict | None:
    with _connect() as conn:
        return _row(conn.execute(
            "SELECT * FROM projects WHERE client_token = ?", (token,)).fetchone())


# ---------- tasks ----------

def add_task(agency_id: int, project_id: int, name: str, status: str,
             progress: int, note: str = "") -> int:
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO tasks (agency_id, project_id, name, status, progress, note)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (agency_id, project_id, name, status, progress, note),
        )
        return cur.lastrowid


def list_tasks(agency_id: int, project_id: int) -> list[dict]:
    with _connect() as conn:
        return _rows(conn.execute(
            "SELECT * FROM tasks WHERE agency_id = ? AND project_id = ? ORDER BY id",
            (agency_id, project_id)))


def update_task(agency_id: int, task_id: int, **fields) -> dict | None:
    allowed = {k: v for k, v in fields.items() if k in {"name", "status", "progress", "note"}}
    if allowed:
        sets = ", ".join(f"{k} = ?" for k in allowed)
        with _connect() as conn:
            conn.execute(f"UPDATE tasks SET {sets} WHERE id = ? AND agency_id = ?",
                         (*allowed.values(), task_id, agency_id))
    with _connect() as conn:
        return _row(conn.execute("SELECT * FROM tasks WHERE id = ? AND agency_id = ?",
                                 (task_id, agency_id)).fetchone())


# ---------- conversations ----------

def create_conversation(agency_id: int, project_id: int) -> dict:
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO conversations (agency_id, project_id, call_secret, started_at)
               VALUES (?, ?, ?, ?)""",
            (agency_id, project_id, secrets.token_urlsafe(24), now_iso()),
        )
        new_id = cur.lastrowid
    return get_conversation(new_id)


def get_conversation(conversation_id: int) -> dict | None:
    """Looked up by id from the call's own (secret-protected) URLs; the row
    itself carries agency_id, which callers then use for every other query."""
    with _connect() as conn:
        return _row(conn.execute("SELECT * FROM conversations WHERE id = ?",
                                 (conversation_id,)).fetchone())


def save_conversation_lists(conversation_id: int, *, transcript=None, flagged=None,
                            cancelled=None) -> None:
    updates = {k: v for k, v in
               {"transcript": transcript, "flagged": flagged, "cancelled": cancelled}.items()
               if v is not None}
    if not updates:
        return
    sets = ", ".join(f"{k} = ?" for k in updates)
    with _connect() as conn:
        conn.execute(f"UPDATE conversations SET {sets} WHERE id = ?",
                     (*(json.dumps(v) for v in updates.values()), conversation_id))


def set_room_name(conversation_id: int, room_name: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE conversations SET room_name = ? WHERE id = ?",
                     (room_name, conversation_id))


def mark_conversation_ended(conversation_id: int) -> bool:
    """Atomically set ended_at. Returns True only for the FIRST caller, so the
    hang-up webhook and the End button can't both draft Change Orders."""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE conversations SET ended_at = ? WHERE id = ? AND ended_at IS NULL",
            (now_iso(), conversation_id))
        return cur.rowcount == 1


def list_conversations(agency_id: int, project_id: int) -> list[dict]:
    with _connect() as conn:
        return _rows(conn.execute(
            "SELECT * FROM conversations WHERE agency_id = ? AND project_id = ? ORDER BY id",
            (agency_id, project_id)))


# ---------- change orders ----------

def create_change_order(agency_id: int, project_id: int, conversation_id: int | None,
                        feature_name: str, reason: str, estimated_hours: float,
                        estimated_cost: float, transcript_snippet: str) -> int:
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO change_orders (agency_id, project_id, conversation_id, feature_name,
                   reason, estimated_hours, estimated_cost, transcript_snippet, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (agency_id, project_id, conversation_id, feature_name, reason,
             estimated_hours, estimated_cost, transcript_snippet, now_iso()),
        )
        return cur.lastrowid


def list_change_orders(agency_id: int, project_id: int | None = None) -> list[dict]:
    sql = "SELECT * FROM change_orders WHERE agency_id = ?"
    args: list = [agency_id]
    if project_id is not None:
        sql += " AND project_id = ?"
        args.append(project_id)
    with _connect() as conn:
        return _rows(conn.execute(sql + " ORDER BY id DESC", args))


def approve_change_order(agency_id: int, change_order_id: int) -> dict | None:
    with _connect() as conn:
        conn.execute(
            """UPDATE change_orders SET status = 'approved', approved_at = ?
               WHERE id = ? AND agency_id = ? AND status = 'pending'""",
            (now_iso(), change_order_id, agency_id))
        return _row(conn.execute("SELECT * FROM change_orders WHERE id = ? AND agency_id = ?",
                                 (change_order_id, agency_id)).fetchone())
