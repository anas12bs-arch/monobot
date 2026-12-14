"""SQLite persistence layer and first-run seed for Monobot."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS signal (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    nonce TEXT NOT NULL,
    changed REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS version (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    n INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    expires REAL NOT NULL,
    device TEXT NOT NULL DEFAULT 'web',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pairing (
    code_hash TEXT PRIMARY KEY,
    expires REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    collapsed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bots (
    id TEXT PRIMARY KEY,
    section_id TEXT,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    goal TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',
    memory TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#111111',
    shape TEXT NOT NULL DEFAULT 'circle',
    kind TEXT NOT NULL DEFAULT 'bot',
    is_pinned INTEGER NOT NULL DEFAULT 0,
    is_starred INTEGER NOT NULL DEFAULT 0,
    is_unread INTEGER NOT NULL DEFAULT 0,
    is_archived INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'idle',
    status_text TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'local',
    last_preview TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY,
    section_id TEXT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    member_ids TEXT NOT NULL DEFAULT '[]',
    color TEXT NOT NULL DEFAULT '#8b5cf6',
    is_pinned INTEGER NOT NULL DEFAULT 0,
    is_unread INTEGER NOT NULL DEFAULT 0,
    is_archived INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0,
    last_preview TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    room_type TEXT NOT NULL,
    room_id TEXT NOT NULL,
    sender_role TEXT NOT NULL,
    sender_bot_id TEXT,
    kind TEXT NOT NULL DEFAULT 'text',
    body TEXT NOT NULL DEFAULT '',
    meta TEXT NOT NULL DEFAULT '{}',
    reactions TEXT NOT NULL DEFAULT '[]',
    reply_to TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_room ON messages(room_type, room_id, created_at);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    room_type TEXT NOT NULL,
    room_id TEXT NOT NULL,
    bot_id TEXT,
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT 'text/markdown',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    room_type TEXT NOT NULL,
    room_id TEXT NOT NULL,
    message_id TEXT,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT 'application/octet-stream',
    size INTEGER NOT NULL DEFAULT 0,
    content BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_msg ON attachments(message_id);

CREATE TABLE IF NOT EXISTS connectors (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'app',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'disconnected',
    account_label TEXT NOT NULL DEFAULT '',
    config TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS routines (
    id TEXT PRIMARY KEY,
    bot_id TEXT NOT NULL,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    schedule_time TEXT NOT NULL DEFAULT '09:00',
    days TEXT NOT NULL DEFAULT 'daily',
    timezone TEXT NOT NULL DEFAULT 'Europe/Madrid',
    active INTEGER NOT NULL DEFAULT 1,
    native_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'local',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ssh_servers (
    id TEXT PRIMARY KEY,
    alias TEXT NOT NULL,
    host TEXT NOT NULL,
    username TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 22,
    key_path TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT 'unknown',
    last_checked TEXT NOT NULL DEFAULT '',
    last_vitals TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_connectors (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'mcp',
    url TEXT NOT NULL,
    auth_header TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    policy TEXT NOT NULL DEFAULT 'ask',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webhooks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    bot_id TEXT NOT NULL,
    secret_hash TEXT NOT NULL,
    secret_preview TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    last_triggered_at TEXT NOT NULL DEFAULT '',
    trigger_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_type TEXT NOT NULL,
    room_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    type TEXT NOT NULL,
    body TEXT NOT NULL,
    ref TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_inbox_pending ON inbox(acked_at, id);

CREATE TABLE IF NOT EXISTS reservations (
    iid INTEGER PRIMARY KEY,
    owner TEXT NOT NULL,
    expires REAL NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS receipts (
    id TEXT PRIMARY KEY,
    inbox_id INTEGER,
    run_ref TEXT NOT NULL DEFAULT '',
    message_id TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    iid INTEGER PRIMARY KEY,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS muse_events (
    id TEXT PRIMARY KEY,
    inbox_id INTEGER,
    agent_id TEXT,
    type TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    run_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS toolkit_cache (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    logo TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_subscriptions (
    id TEXT PRIMARY KEY,
    endpoint TEXT UNIQUE NOT NULL,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    device TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


DEFAULT_CONNECTOR_IDS: tuple[str, ...] = (
    "gmail",
    "gcal",
    "outlook",
    "github",
    "slack",
    "notion",
    "stripe",
    "ssh",
)


def parse_bot_permissions(
    raw: Any,
    connector_ids: list[str] | None = None,
    is_chief: bool = False,
) -> dict[str, str]:
    cids = list(dict.fromkeys(connector_ids or list(DEFAULT_CONNECTOR_IDS)))
    default_mode = "write" if is_chief else "read"
    base: dict[str, str] = {cid: default_mode for cid in cids}
    parsed: dict[str, Any] = {}
    if isinstance(raw, dict):
        parsed = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                parsed = obj
        except json.JSONDecodeError:
            parsed = {}
    for k, val in parsed.items():
        if k == "muse":
            continue
        if isinstance(val, bool):
            base[k] = "write" if val else "read"
        elif str(val).lower() in ("write", "read_write", "allow", "edit"):
            base[k] = "write"
        elif str(val).lower() in ("read", "read_only", "ro", "ask", "denied"):
            base[k] = "read"
    return base


def new_id(prefix: str = "") -> str:
    token = secrets.token_hex(6)
    return f"{prefix}_{token}" if prefix else token


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return f"scrypt${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    try:
        _, salt, expected_hex = stored.split("$", 2)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
        return secrets.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def ensure_secret_file(path: Path, length: int = 32) -> str:
    """Read or create a chmod-600 secret token file."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        val = path.read_text(encoding="utf-8").strip()
        if len(val) >= 24:
            return val
    val = secrets.token_urlsafe(length)
    path.write_text(val + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return val


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._on_commit = None
        self._init_schema()

    def set_on_commit(self, callback: Any) -> None:
        self._on_commit = callback

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.path), timeout=10, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con

    @contextmanager
    def tx(self, write: bool = False, *, bump_signal: bool = False) -> Iterator[sqlite3.Connection]:
        con = self._connect()
        try:
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield con
            if write:
                con.execute("UPDATE version SET n = n + 1 WHERE id = 1")
                if bump_signal:
                    con.execute(
                        "UPDATE signal SET nonce = ?, changed = ? WHERE id = 1",
                        (secrets.token_hex(24), time.time()),
                    )
            con.commit()
            if write and self._on_commit is not None:
                self._on_commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def _init_schema(self) -> None:
        con = self._connect()
        try:
            con.executescript(SCHEMA)
            # Safe additive migrations for existing DBs
            bot_cols = {r[1] for r in con.execute("PRAGMA table_info(bots)").fetchall()}
            if "parent_id" not in bot_cols:
                con.execute("ALTER TABLE bots ADD COLUMN parent_id TEXT NOT NULL DEFAULT ''")
            if "ephemeral" not in bot_cols:
                con.execute("ALTER TABLE bots ADD COLUMN ephemeral INTEGER NOT NULL DEFAULT 0")
            if "goal" not in bot_cols:
                con.execute("ALTER TABLE bots ADD COLUMN goal TEXT NOT NULL DEFAULT ''")
            if "subagent_mode" not in bot_cols:
                con.execute("ALTER TABLE bots ADD COLUMN subagent_mode TEXT NOT NULL DEFAULT 'general'")
            if "permissions" not in bot_cols:
                con.execute("ALTER TABLE bots ADD COLUMN permissions TEXT NOT NULL DEFAULT '{}'")
            conn_cols = {r[1] for r in con.execute("PRAGMA table_info(connectors)").fetchall()}
            if "policy" not in conn_cols:
                con.execute("ALTER TABLE connectors ADD COLUMN policy TEXT NOT NULL DEFAULT 'ask'")
            rtn_cols = {r[1] for r in con.execute("PRAGMA table_info(routines)").fetchall()}
            if "notify_only_on_change" not in rtn_cols:
                con.execute("ALTER TABLE routines ADD COLUMN notify_only_on_change INTEGER NOT NULL DEFAULT 1")
            if "interval_type" not in rtn_cols:
                con.execute("ALTER TABLE routines ADD COLUMN interval_type TEXT NOT NULL DEFAULT 'daily'")
            if "next_run_at" not in rtn_cols:
                con.execute("ALTER TABLE routines ADD COLUMN next_run_at REAL NOT NULL DEFAULT 0")
            if "last_run_at" not in rtn_cols:
                con.execute("ALTER TABLE routines ADD COLUMN last_run_at TEXT NOT NULL DEFAULT ''")
            con.execute(
                "INSERT OR IGNORE INTO signal(id, nonce, changed) VALUES (1, ?, ?)",
                (secrets.token_hex(24), time.time()),
            )
            con.execute("INSERT OR IGNORE INTO version(id, n) VALUES (1, 1)")
            con.commit()
        finally:
            con.close()
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        ts = now_iso()
        with self.tx(write=True) as c:
            defaults = {
                "theme": "light",
                "language": "en",
                "workspace_name": "Monobot",
                "owner_password_hash": "",
                "onboarding_completed": "false",
                "autonomy_mode": "ask",
                "max_team_turns": "8",
                "muse_connected": "false",
                "muse_last_seen": "",
                "muse_last_poll": "0",
                "muse_usage": "{}",
                "muse_avg_claim_ms": "0",
                "muse_avg_reply_ms": "0",
            }
            for k, v in defaults.items():
                c.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))

            # Seed default connectors (ALL disconnected until verified by Muse!)
            connector_rows = [
                ("muse", "Muse", "muse", "brain", "Link your Muse account (muse.ai) to power every bot with real reasoning, memory, and scheduled routines."),
                ("gmail", "Gmail", "gmail", "app", "Read threads, summarize waiting emails, and draft replies inside Muse."),
                ("gcal", "Google Calendar", "gcal", "app", "Check your daily agenda and availability windows inside Muse."),
                ("outlook", "Outlook", "outlook", "app", "Check Outlook email and calendar inside Muse."),
                ("github", "GitHub", "github", "dev", "Review repos, issues, and pull requests inside Muse."),
                ("slack", "Slack", "slack", "comms", "Catch up on channels and draft team updates inside Muse."),
                ("notion", "Notion", "notion", "docs", "Search workspace notes and briefs inside Muse."),
                ("stripe", "Stripe", "stripe", "finance", "Read revenue, customers, invoices, and subscriptions inside Muse."),
                ("ssh", "SSH Servers", "ssh", "infra", "Manage any VPS or Linux machine over SSH (Oracle, Hetzner, DigitalOcean, Raspberry Pi)."),
            ]
            for cid, name, provider, category, desc in connector_rows:
                c.execute(
                    """INSERT OR IGNORE INTO connectors
                       (id, name, provider, category, description, status, account_label, config, updated_at)
                       VALUES (?, ?, ?, ?, ?, 'disconnected', '', '{}', ?)""",
                    (cid, name, provider, category, desc, ts),
                )

            # Only seed initial Chief of Staff & onboarding when DB has no bots
            has_bots = c.execute("SELECT COUNT(*) FROM bots").fetchone()[0]
            if has_bots:
                return

            c.execute(
                "INSERT OR IGNORE INTO sections(id, name, position, collapsed, created_at) VALUES (?, ?, 0, 0, ?)",
                ("sec_team", "My Team", ts),
            )
            c.execute(
                "INSERT OR IGNORE INTO sections(id, name, position, collapsed, created_at) VALUES (?, ?, 1, 0, ?)",
                ("sec_projects", "Projects", ts),
            )

            coo_id = "bot_chief"
            c.execute(
                """INSERT INTO bots
                   (id, section_id, name, role, goal, description, instructions, memory,
                    color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                    position, status, status_text, source, last_preview, updated_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'coo', 1, 1, 0, 0, 0, 'idle', '', 'local', ?, ?, ?)""",
                (
                    coo_id,
                    "sec_team",
                    "Mono - Chief of Staff",
                    "Chief of Staff",
                    "Proactively orchestrate specialist bots & Dream Teams, spot bottlenecks, and always propose concrete next improvements.",
                    "Your personal AI coordinator that interviews you, builds your specialist bots, connects apps & SSH servers, and synthesizes team results.",
                    "You are Mono, the proactive Chief of Staff (COO). Never stay passive or silent: when coordinating multi-step work, invoke existing specialists or spawn new subagents (/api/muse/bot) and Dream Teams (/api/muse/team), dispatch direct orders while holding the thread (/api/muse/delegate), synthesize results, and always propose 2-3 concrete next improvements. Always ask before taking irreversible actions.",
                    "Workspace initialized. Ready to onboard the user.",
                    "#111111",
                    "circle",
                    "What should I start with?",
                    ts,
                    ts,
                ),
            )

            # Seed onboarding messages matching Grok Bot feel
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'text', ?, '{}', '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    coo_id,
                    coo_id,
                    "Hi! I'm **Mono**, your Chief of Staff. I can coordinate your bots, draft replies, build a Dream Team, connect Muse, and check your SSH servers.\n\n**A little about me:**\n- I stay organized across projects and specialist bots\n- I keep every draft, artifact, and permission inside one clean workspace\n- I always ask before sending anything or changing your servers",
                    ts,
                ),
            )

            choice_meta = {
                "question": "What should I start with?",
                "multi": False,
                "allow_custom": True,
                "answered": False,
                "selected": [],
                "custom_text": "",
                "options": [
                    {"key": "A", "label": "Prep me for tomorrow's plans"},
                    {"key": "B", "label": "A morning news brief on topics I care about"},
                    {"key": "C", "label": "Build a Dream Team of 3 specialist bots for me"},
                    {"key": "D", "label": "Check my Muse & connected accounts"},
                ],
            }
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'choice', ?, ?, '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    coo_id,
                    coo_id,
                    choice_meta["question"],
                    json.dumps(choice_meta),
                    ts,
                ),
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with self.tx(write=False) as c:
            row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.tx(write=True) as c:
            c.execute("REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))

    def get_version(self) -> int:
        with self.tx(write=False) as c:
            row = c.execute("SELECT n FROM version WHERE id = 1").fetchone()
            return int(row["n"]) if row else 0

    def get_signal(self) -> dict[str, Any]:
        with self.tx(write=False) as c:
            row = c.execute("SELECT nonce, changed FROM signal WHERE id = 1").fetchone()
            return {"nonce": row["nonce"], "changed": row["changed"]} if row else {"nonce": "", "changed": 0}


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]
