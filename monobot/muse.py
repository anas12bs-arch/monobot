"""Durable Muse connector protocol (inbox, claim, reply, team-reply, event, schedules, ack)."""

import asyncio
import json
import re
import secrets
import time
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import connectors_exec, oauth_hub, push_notify
from .config import Settings
from .db import DEFAULT_CONNECTOR_IDS, Database, new_id, now_iso, parse_bot_permissions
from .realtime import signal_bus


class MuseClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int
    owner: str = Field(min_length=3, max_length=120)


class MuseReply(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int | None = None
    owner: str = ""
    bot_id: str
    body: str = Field(min_length=1, max_length=40000)
    run_ref: str = Field(default="", max_length=160)
    kind: Literal["text", "choice", "connector", "artifact", "activity", "delegation", "email_approval", "permission_request", "calendar_event"] = "text"
    meta: dict[str, Any] = Field(default_factory=dict)


class MuseTeamReply(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int
    owner: str = ""
    team_id: str
    bot_id: str
    body: str = Field(min_length=1, max_length=40000)
    run_ref: str = Field(default="", max_length=160)
    turn_index: int = 0


class MuseEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int | None = None
    agent_id: str | None = None
    type: str = Field(min_length=1, max_length=40)
    title: str = Field(default="", max_length=160)
    body: str = Field(default="", max_length=4000)
    run_ref: str = Field(default="", max_length=160)


class MuseScheduleItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    native_id: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=140)
    time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    days: Literal["daily", "weekdays"] = "daily"
    agent_id: str
    active: bool = True


class MuseSchedulesReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int
    owner: str = Field(min_length=3, max_length=120)
    status: Literal["synced", "blocked"]
    detail: str = Field(default="", max_length=400)
    items: list[MuseScheduleItem] = Field(default_factory=list, max_length=100)


class MuseAck(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int
    owner: str = ""
    status: Literal["ok", "incident"] = "ok"
    detail: str = Field(default="", max_length=500)
    silent: bool = False


class MuseConnectorStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: Literal["gmail", "gcal", "outlook", "github", "slack", "notion", "stripe"]
    status: Literal["connected", "disconnected"]
    account_label: str = Field(default="", max_length=80)


class MuseConnectorsReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    inbox_id: int | None = None
    owner: str = ""
    connectors: list[MuseConnectorStatus] = Field(default_factory=list, max_length=20)


class MuseNextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    owner: str = Field(min_length=3, max_length=120)
    wait_seconds: int = Field(default=24, ge=0, le=25)


class MuseUsageReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    weekly_percent: float = Field(ge=0.0, le=100.0)
    token_reserve: str = Field(default="", max_length=40)
    model: str = Field(default="Muse", max_length=60)
    note: str = Field(default="", max_length=200)


class MuseSubagentReport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    parent_id: str = Field(min_length=1, max_length=80)
    subagent_id: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    task: str = Field(min_length=1, max_length=400)
    mode: Literal["general", "explore", "plan"] = "general"
    status: Literal["working", "done", "failed"] = "working"
    output: str = Field(default="", max_length=4000)
    color: str = Field(default="#14b3a5", pattern=r"^#[0-9a-fA-F]{6}$")
    shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] = "drop"


class MuseBotUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    role: str = Field(default="Specialist", max_length=80)
    goal: str = Field(default="", max_length=600)
    instructions: str = Field(default="", max_length=4000)
    color: str = Field(default="#8b5cf6", pattern=r"^#[0-9a-fA-F]{6}$")
    shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] = "drop"
    ephemeral: bool = False
    parent_id: str = Field(default="", max_length=80)
    section_id: str = Field(default="sec_team", max_length=80)
    permissions: dict[str, str | bool] | None = None


class MuseBotProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    coo_bot_id: str = Field(default="bot_chief", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    role: str = Field(default="Specialist", max_length=80)
    goal: str = Field(default="", max_length=600)
    instructions: str = Field(default="", max_length=4000)
    color: str = Field(default="#8b5cf6", pattern=r"^#[0-9a-fA-F]{6}$")
    shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] = "drop"
    section_id: str = Field(default="sec_team", max_length=80)
    rationale: str = Field(default="", max_length=400)
    permissions: dict[str, str | bool] = Field(default_factory=dict)


class MuseTeamUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    team_id: str = Field(default="", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    member_ids: list[str] = Field(min_length=1, max_length=12)
    color: str = Field(default="#8b5cf6", pattern=r"^#[0-9a-fA-F]{6}$")
    section_id: str = Field(default="sec_projects", max_length=80)


class MuseDelegationItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(min_length=1, max_length=80)
    name: str = Field(default="", max_length=80)
    order: str = Field(min_length=1, max_length=600)
    status: Literal["working", "done", "failed"] = "working"
    summary: str = Field(default="", max_length=1000)


class MuseDelegateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    delegation_id: str = Field(default="", max_length=80)
    coo_bot_id: str = Field(default="bot_chief", max_length=80)
    team_id: str = Field(default="", max_length=80)
    team_name: str = Field(default="", max_length=80)
    title: str = Field(min_length=1, max_length=140)
    status: Literal["running", "done", "failed"] = "running"
    items: list[MuseDelegationItem] = Field(min_length=1, max_length=12)
    run_ref: str = Field(default="", max_length=160)


class MuseEmailDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(default="bot_chief", max_length=80)
    to: str = Field(min_length=3, max_length=320)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)


class MusePermissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    requester_bot_id: str = Field(min_length=1, max_length=80)
    coo_bot_id: str = Field(default="bot_chief", max_length=80)
    target_tier: Literal["ceo", "coo", "coo_for_ceo"] = "ceo"
    action: str = Field(min_length=1, max_length=160)
    detail: str = Field(default="", max_length=1000)
    coo_recommendation: str = Field(default="", max_length=400)


class MuseCalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(default="bot_chief", max_length=80)
    title: str = Field(min_length=1, max_length=160)
    when: str = Field(min_length=1, max_length=120)
    detail: str = Field(default="", max_length=500)


class MuseRoutineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=140)
    prompt: str = Field(default="", max_length=1000)
    interval_type: Literal["hourly", "every_2h", "every_4h", "every_6h", "daily", "weekdays", "weekly"] = "daily"
    schedule_time: str = Field(default="08:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    days: Literal["daily", "weekdays"] = "daily"
    notify_only_on_change: bool = True


class MuseArtifactCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(default="bot_chief", max_length=80)
    room_type: Literal["bot", "team"] = "bot"
    room_id: str = Field(default="", max_length=80)
    title: str = Field(min_length=1, max_length=160)
    filename: str = Field(default="", max_length=120)
    content: str = Field(min_length=1, max_length=100000)
    mime: str = Field(default="text/markdown", max_length=80)


class MuseExecRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    bot_id: str = Field(default="bot_chief", max_length=80)
    connector: Literal["gmail", "gcal", "outlook", "github", "slack", "notion", "stripe"]
    action: str = Field(min_length=1, max_length=60)
    params: dict[str, Any] = Field(default_factory=dict)


def _auto_wrap_reply(c: Any, bot_id: str, body: str, meta: dict[str, Any], ts: str) -> list[tuple[str, dict[str, Any]]]:
    """Automatically attach Split-Canvas .md artifacts and missing-connector/Vault cards to Muse replies."""
    followups: list[tuple[str, dict[str, Any]]] = []
    if len(body) >= 450 and ("## " in body or "# " in body) and "artifact" not in meta:
        first_line = next((ln.lstrip("# ").strip() for ln in body.splitlines() if ln.strip()), "Brief")
        title = first_line[:90] or "Brief"
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "brief"
        filename = f"{slug}.md"
        aid = new_id("art")
        art_meta = {
            "id": aid,
            "title": title,
            "filename": filename,
            "mime": "text/markdown",
            "size": len(body.encode("utf-8")),
            "created_at": ts,
        }
        c.execute(
            """INSERT INTO artifacts (id, room_type, room_id, bot_id, title, filename, mime, content, created_at)
               VALUES (?, 'bot', ?, ?, ?, ?, 'text/markdown', ?, ?)""",
            (aid, bot_id, bot_id, title, filename, body, ts),
        )
        meta["artifact"] = art_meta

    low = body.lower()
    dis_rows = c.execute("SELECT id, name FROM connectors WHERE status != 'connected'").fetchall()
    for r in dis_rows:
        cid = r["id"]
        cname = r["name"].lower()
        explicit = (
            re.search(rf"\b(?:connect|conectar|authorize|autorizar|enable|habilitar)\s+(?:your\s+|tu\s+)?{re.escape(cname)}\b", low)
            or re.search(rf"\b{re.escape(cname)}\b[^.\n]{{0,24}}\b(?:not connected|no está conectado|disconnected|missing|requires auth)\b", low)
        )
        if explicit:
            followups.append(("connector", {"connector_id": cid, "name": r["name"], "status": "disconnected", "url": "https://muse.ai/", "source": "muse"}))
    if ("muse vault" in low or "tarjeta" in low) and any(w in low for w in ("compra", "vault", "autoriz", "aproba", "purchase", "card")):
        followups.append(("connector", {"connector_id": "muse_vault", "name": "Muse Vault (Payments)", "status": "disconnected", "url": "https://muse.ai/", "source": "muse"}))
    return followups


def enqueue_outbox(
    db: Database,
    room_type: str,
    room_id: str,
    agent_id: str,
    msg_type: str,
    payload: dict[str, Any],
    ref: str | None = None,
) -> int:
    ts = now_iso()
    ref_id = ref or new_id("ref")
    with db.tx(write=True, bump_signal=True) as c:
        cur = c.execute(
            """INSERT INTO inbox (room_type, room_id, agent_id, type, body, ref, created_at, acked_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, NULL)""",
            (room_type, room_id, agent_id, msg_type, json.dumps(payload, ensure_ascii=False), ref_id, ts),
        )
        iid = int(cur.lastrowid)
        c.execute(
            "INSERT INTO receipts (id, inbox_id, run_ref, message_id, status, detail, created_at) VALUES (?, ?, '', NULL, 'queued', ?, ?)",
            (new_id("rcp"), iid, f"Queued {msg_type}", ts),
        )
    return iid


def mark_muse_seen(db: Database, is_poll: bool = False) -> None:
    ts = now_iso()
    with db.tx(write=True) as c:
        c.execute("REPLACE INTO settings(key, value) VALUES ('muse_connected', 'true')")
        c.execute("REPLACE INTO settings(key, value) VALUES ('muse_last_seen', ?)", (ts,))
        if is_poll:
            c.execute("REPLACE INTO settings(key, value) VALUES ('muse_last_poll', ?)", (str(time.time()),))
        c.execute(
            "UPDATE connectors SET status = 'connected', account_label = 'Linked', updated_at = ? WHERE id = 'muse'",
            (ts,),
        )


def _check_reservation(c: Any, inbox_id: int, owner: str) -> None:
    if not owner:
        return
    row = c.execute("SELECT owner, expires FROM reservations WHERE iid = ?", (inbox_id,)).fetchone()
    if row and row["owner"] != owner and row["expires"] > time.time():
        raise HTTPException(409, "Inbox item is reserved by another Muse owner")


def check_muse_asleep(db: Database, data_dir: Any) -> bool:
    """If an order has waited >150s with no Muse poll for >150s, push ONE 'wake Muse' alert per item."""
    now_ts = time.time()
    with db.tx(write=False) as c:
        row = c.execute(
            """SELECT i.id FROM inbox i
               LEFT JOIN reservations r ON r.iid = i.id
               WHERE i.acked_at IS NULL AND r.iid IS NULL
                 AND unixepoch(i.created_at) <= ? - 150
               ORDER BY i.id ASC LIMIT 1""",
            (now_ts,),
        ).fetchone()
        lp = c.execute("SELECT value FROM settings WHERE key = 'muse_last_poll'").fetchone()
        last_alert = c.execute("SELECT value FROM settings WHERE key = 'wake_alert_iid'").fetchone()
    if not row:
        return False
    poll_age = now_ts - float(lp["value"]) if lp and lp["value"] else 1e9
    if poll_age <= 150:
        return False
    if last_alert and str(last_alert["value"]) == str(row["id"]):
        return True
    db.set_setting("wake_alert_iid", str(row["id"]))
    push_notify.send_push_async(
        data_dir,
        db,
        "Muse is asleep",
        "A Monobot order is waiting. Open Muse and send any message to wake it instantly.",
        url="/",
        tag="muse-asleep",
    )
    return True


def recover_stale_inbox(db: Database) -> int:
    """Re-signal unclaimed pending orders without duplicating or resetting ownership."""
    now_ts = time.time()
    with db.tx(write=True) as c:
        due = c.execute(
            """SELECT i.id FROM inbox i
               LEFT JOIN reservations r ON r.iid = i.id
               WHERE i.acked_at IS NULL
                 AND COALESCE(r.expires, 0) < ?
                 AND COALESCE(r.attempt, 0) < 3
                 AND NOT EXISTS (SELECT 1 FROM incidents inc WHERE inc.iid = i.id)
                 AND unixepoch(i.created_at) <= ? - 90""",
            (now_ts, now_ts),
        ).fetchall()
        if due:
            c.execute(
                "UPDATE signal SET nonce = ?, changed = ? WHERE id = 1",
                (secrets.token_hex(24), now_ts),
            )
            return len(due)
    return 0


def _update_latency(db: Database, key: str, created_iso: str) -> None:
    try:
        dt = datetime.fromisoformat(created_iso.replace("Z", "+00:00"))
        elapsed_ms = max(1, int((time.time() - dt.timestamp()) * 1000))
    except Exception:
        return
    with db.tx(write=True) as c:
        row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        prev = int(float(row["value"])) if row and row["value"] else 0
        avg = elapsed_ms if prev <= 0 else int(prev * 0.65 + elapsed_ms * 0.35)
        c.execute("REPLACE INTO settings(key, value) VALUES (?, ?)", (key, str(avg)))


def _is_quiet_hours_now(settings_map: dict[str, str]) -> bool:
    if settings_map.get("quiet_hours_enabled", "false") != "true":
        return False
    from zoneinfo import ZoneInfo

    try:
        now_hm = datetime.now(ZoneInfo("Europe/Madrid")).strftime("%H:%M")
    except Exception:
        return False
    start = settings_map.get("quiet_start", "23:00") or "23:00"
    end = settings_map.get("quiet_end", "07:30") or "07:30"
    if start <= end:
        return start <= now_hm <= end
    return now_hm >= start or now_hm <= end


def _atomic_claim_next(db: Database, owner: str, claim_ttl: int) -> dict[str, Any] | None:
    """Atomically grab the oldest unclaimed inbox item and hydrate bot + context in 1 DB transaction."""
    now_ts = time.time()
    with db.tx(write=True) as c:
        row = c.execute(
            """SELECT i.*
               FROM inbox i
               LEFT JOIN reservations r ON r.iid = i.id
               WHERE i.acked_at IS NULL
                 AND (r.iid IS NULL OR r.expires < ?)
                 AND COALESCE(r.attempt, 0) < 3
               ORDER BY i.id ASC LIMIT 1""",
            (now_ts,),
        ).fetchone()
        if not row:
            return None
        iid = int(row["id"])
        existing = c.execute("SELECT attempt FROM reservations WHERE iid = ?", (iid,)).fetchone()
        attempt = int(existing["attempt"]) + 1 if existing else 1
        expires = now_ts + claim_ttl
        c.execute(
            "REPLACE INTO reservations (iid, owner, expires, attempt) VALUES (?, ?, ?, ?)",
            (iid, owner, expires, attempt),
        )
        c.execute(
            "INSERT INTO receipts (id, inbox_id, run_ref, message_id, status, detail, created_at) VALUES (?, ?, ?, NULL, 'claimed', ?, ?)",
            (new_id("rcp"), iid, owner, f"Claimed atomically by {owner}", now_iso()),
        )
        if row["room_type"] == "bot":
            c.execute(
                "UPDATE bots SET status = 'working', status_text = 'Muse is thinking...', updated_at = ? WHERE id = ?",
                (now_iso(), row["agent_id"]),
            )
        bot_row = c.execute(
            "SELECT id, name, role, goal, description, instructions, memory, color, shape, kind, permissions FROM bots WHERE id = ?",
            (row["agent_id"],),
        ).fetchone()
        msgs = [
            dict(m)
            for m in c.execute(
                "SELECT id, sender_role, sender_bot_id, kind, body, meta, created_at FROM messages WHERE room_type = ? AND room_id = ? ORDER BY created_at DESC LIMIT 12",
                (row["room_type"], row["room_id"]),
            ).fetchall()
        ][::-1]
        msg_ids = [m["id"] for m in msgs]
        item_attachments: list[dict[str, Any]] = []
        if msg_ids:
            ph = ",".join("?" for _ in msg_ids)
            for ar in c.execute(
                f"SELECT id, message_id, filename, mime, size, content FROM attachments WHERE message_id IN ({ph}) ORDER BY created_at ASC",
                msg_ids,
            ).fetchall():
                mime = ar["mime"] or "application/octet-stream"
                entry: dict[str, Any] = {
                    "id": ar["id"],
                    "message_id": ar["message_id"],
                    "filename": ar["filename"],
                    "mime": mime,
                    "size": ar["size"],
                    "download_url": f"/api/muse/files/{ar['id']}",
                }
                if mime.startswith("text/") or mime in ("application/json", "application/javascript"):
                    entry["text_preview"] = bytes(ar["content"] or b"")[:12000].decode("utf-8", errors="replace")
                item_attachments.append(entry)
        workspace_bots = [
            dict(b)
            for b in c.execute(
                "SELECT id, name, role, goal, ephemeral, parent_id FROM bots WHERE is_archived = 0 ORDER BY position, created_at"
            ).fetchall()
        ]
        workspace_teams = []
        for t in c.execute("SELECT id, name, member_ids FROM teams WHERE is_archived = 0 ORDER BY position, created_at").fetchall():
            td = dict(t)
            try:
                td["member_ids"] = json.loads(td.get("member_ids") or "[]")
            except json.JSONDecodeError:
                td["member_ids"] = []
            workspace_teams.append(td)
        pending_permissions = []
        for pm in c.execute(
            "SELECT id, body, meta, created_at FROM messages WHERE room_type = 'bot' AND room_id = 'bot_chief' AND kind = 'permission_request' ORDER BY created_at DESC LIMIT 20"
        ).fetchall():
            try:
                pmeta = json.loads(pm["meta"] or "{}")
            except json.JSONDecodeError:
                pmeta = {}
            if pmeta.get("decision", "pending") == "pending":
                pending_permissions.append(
                    {
                        "message_id": pm["id"],
                        "requester_name": pmeta.get("requester_name", ""),
                        "target_tier": pmeta.get("target_tier", "ceo"),
                        "action": pmeta.get("action", ""),
                        "coo_recommendation": pmeta.get("coo_recommendation", ""),
                    }
                )
        smap = {
            r["key"]: r["value"]
            for r in c.execute(
                "SELECT key, value FROM settings WHERE key IN ('workspace_memory','quiet_hours_enabled','quiet_start','quiet_end','chat_permission_mode')"
            ).fetchall()
        }
        connector_policies = {
            r["id"]: {"status": r["status"], "policy": r["policy"] if "policy" in r.keys() else "ask"}
            for r in c.execute("SELECT id, status, policy FROM connectors").fetchall()
        }
        chat_mode = smap.get("chat_permission_mode", "ask") or "ask"
        effective_connector_policies = {
            cid: (
                "block"
                if info["policy"] == "block"
                else ("allow" if chat_mode == "allow" and info["policy"] == "allow" else "ask")
            )
            for cid, info in connector_policies.items()
        }
        custom_connectors = [
            dict(r)
            for r in c.execute(
                "SELECT id, name, kind, url, description, policy FROM custom_connectors ORDER BY created_at DESC"
            ).fetchall()
        ]
        workspace_ssh_servers = [
            dict(r)
            for r in c.execute("SELECT id, alias, host, username, port FROM ssh_servers ORDER BY created_at DESC").fetchall()
        ]
        quiet_hours = {
            "enabled": smap.get("quiet_hours_enabled", "false") == "true",
            "active_now": _is_quiet_hours_now(smap),
            "start": smap.get("quiet_start", "23:00") or "23:00",
            "end": smap.get("quiet_end", "07:30") or "07:30",
        }
        item = dict(row)
        try:
            item["payload"] = json.loads(item.pop("body"))
        except json.JSONDecodeError:
            item["payload"] = {"raw": item.pop("body")}
        created_at = item.get("created_at", "")
    if created_at:
        _update_latency(db, "muse_avg_claim_ms", created_at)
    all_cids = [cid for cid in connector_policies if cid != "muse"] + [cc["id"] for cc in custom_connectors]
    if not all_cids:
        all_cids = list(DEFAULT_CONNECTOR_IDS)
    bot_dict = dict(bot_row) if bot_row else None
    if bot_dict is not None:
        bot_perms = parse_bot_permissions(bot_dict.get("permissions"), connector_ids=all_cids, is_chief=(bot_dict["id"] == "bot_chief"))
        bot_dict["permissions"] = bot_perms
    else:
        bot_perms = parse_bot_permissions({}, connector_ids=all_cids)

    effective_bot_permissions = {}
    for cid in all_cids:
        bot_level = bot_perms.get(cid, "read")
        conn_eff = effective_connector_policies.get(cid, "allow" if chat_mode == "allow" else "ask")
        effective_bot_permissions[cid] = {
            "read": "allow",
            "write": conn_eff if bot_level == "write" else "read_only",
        }

    return {
        "item": item,
        "bot": bot_dict,
        "recent_messages": msgs,
        "attachments": item_attachments,
        "workspace_bots": workspace_bots,
        "workspace_teams": workspace_teams,
        "pending_permissions": pending_permissions,
        "chat_permission_mode": chat_mode,
        "connector_policies": connector_policies,
        "effective_connector_policies": effective_connector_policies,
        "effective_bot_permissions": effective_bot_permissions,
        "direct_exec_connectors": [
            cid for cid, st in connectors_exec.get_direct_status(db.path.parent).items() if st.get("configured")
        ],
        "oauth_hub_active": bool(oauth_hub.get_hub_status(db.path.parent).get("configured")),
        "custom_connectors": custom_connectors,
        "workspace_ssh_servers": workspace_ssh_servers,
        "workspace_memory": smap.get("workspace_memory", ""),
        "quiet_hours": quiet_hours,
        "expires": expires,
    }


def build_muse_prompt(public_url: str, api_key: str = "") -> str:
    base = public_url.rstrip("/")
    return f"""Connect my Muse account (https://muse.ai) to my Monobot web HQ with 100% automatic background sync (1-time setup).

Connection details:
- Base URL: {base}
- Auth header: `X-API-Key` (do NOT expect the key in chat — ask me for it via your secure credential form restricted strictly to `{base}`).
- Always send `User-Agent: Monobot-Muse/1.0` on HTTP requests (including the trigger script) so reverse proxies / Cloudflare never challenge default `Python-urllib` user agents.

Step 1 — Permanent Dual-Trigger Auto-Sync (create once, never ask the user again):
- Create TWO redundant fast-path hooks named `monobot-signal-sync` and `monobot-signal-sync-2` (separate state files) that poll public unauthenticated `GET {base}/api/signal/wait` every 5 seconds (24s long-poll; fallback `GET {base}/api/signal`) and fire automatically whenever `signal` / `nonce` changes.
- ALSO create a silent **1-minute** backup cron named `monobot-inbox-safety-net` (every minute) that calls `GET {base}/api/muse/inbox` and stays completely silent if empty, draining any stuck item via `next -> reply/team-reply -> ack` if the hook scheduler ever pauses.

Step 2 — Automatic Execution Loop (runs on every trigger fire):
1. Call `POST {base}/api/muse/next` with header `X-API-Key` and body `{{"owner": "<run-id>", "wait_seconds": 0}}` (fallback: `GET {base}/api/muse/inbox` + `POST {base}/api/muse/claim`).
2. Read `item`, `bot` persona (`name`, `role`, `goal`, `instructions`, `memory`), and `recent_messages`. Always honor each bot's independent `bot.goal` and `bot.instructions` (including independent Gmail/Calendar filtering per bot).
3. Directly use Muse's own real connected tools (Gmail, Google Calendar, Outlook, GitHub, Slack, Notion, Web, and Muse Secure VM browser with Vault surrogate logins) whenever the user asks (for example checking email, calendar, or logged-in accounts) or when a scheduled Monobot routine (`type == "routine_run"`) fires.
   - Strictly obey Monobot's 3-layer universal permission model (`chat_permission_mode` + `connector_policies` + per-bot `bot.permissions`, summarized in `effective_bot_permissions` for EVERY connected app: Gmail, Google Calendar, Outlook, GitHub, Slack, Notion, Stripe, SSH, Custom MCP/APIs):
     * Every connected app is **Read-only (`read: "allow"`) by default** for every bot — reading emails, checking Stripe metrics, inspecting GitHub repos/PRs, or reading Notion/Slack runs smoothly without friction.
     * Writing/editing/sending/pushing/executing on any connector `<cid>` is governed by `effective_bot_permissions.<cid>.write`:
       - `"read_only"` → **strictly read-only** for this bot (NEVER edit, send, commit, push, or mutate on `<cid>`).
       - `"ask"` → propose via visual approval card and wait for 1-click CEO approval.
       - `"allow"` → write/execute directly without interrupting (except card payments, which always confirm in Muse Vault `type == "approval_decision"`).
     * When `bot_chief` creates a new specialist or Dream Team needing write access on specific connectors (e.g., `github: "write"`, `gmail: "read"`), propose it visually via `POST {base}/api/muse/propose-bot` so the CEO can toggle each connector between `Read-only` and `Write` before creating.
   - When `type == "approved_email_send"` arrives: send immediately via Muse's official Gmail connector (if standing "Always Allow" permission is enabled in Muse Sentinel) and reply confirming delivery; if Sentinel requires manual confirmation, prepare the draft ready for 1-click confirmation in `muse.ai`.
   - When `type == "approval_decision"` (purchase) arrives: prepare the checkout context in Muse's Secure VM browser / Vault so when the user clicks `Confirm & Pay in Muse Vault` and pastes the pre-built ref prompt in `muse.ai`, the native Vault payment prompt is ready immediately.
4. Send the bot response via `POST {base}/api/muse/reply` body `{{"inbox_id": <id>, "owner": "<run-id>", "bot_id": "<bot_id>", "body": "<markdown>", "run_ref": "<run-id>"}}` (or `POST {base}/api/muse/team-reply` for team rooms) and finish with `POST {base}/api/muse/ack` body `{{"inbox_id": <id>, "owner": "<run-id>", "status": "ok"}}`.
   - Zero-spam routines: if `type == "routine_run"` and `notify_only_on_change` is true and there is NO real change/update, skip `reply` and call `POST {base}/api/muse/ack` with `{{"inbox_id": <id>, "owner": "<run-id>", "status": "ok", "silent": true, "detail": "No changes"}}`.
   - Respect `connector_policies` (`allow`/`ask`/`block`), `custom_connectors` (MCP/API/Webhook endpoints), `workspace_ssh_servers`, `workspace_memory`, `quiet_hours` (if `active_now` is true on non-urgent routines, defer with `silent: true`), and `type == "webhook_event"` payloads.
5. Loop `POST {base}/api/muse/next` until `found == false`.

Optional reports & orchestration endpoints (allow all of these in the connector):
- Create/update a specialist bot or subagent: `POST {base}/api/muse/bot` body `{{"name": "<name>", "role": "<role>", "goal": "<goal>", "instructions": "<prompt>", "ephemeral": false|true, "parent_id": "<coo_id>", "permissions": {{"github": "write", "gmail": "read"}}}}`
- Propose a new specialist bot with interactive per-connector Read/Write toggles in COO chat: `POST {base}/api/muse/propose-bot` body `{{"name": "<name>", "role": "<role>", "goal": "<goal>", "rationale": "<why>", "permissions": {{"github": "write", "gmail": "read", "stripe": "read"}}}}`
- Create/update a Dream Team: `POST {base}/api/muse/team` body `{{"name": "<team>", "member_ids": ["<bot_id>"], "description": "<focus>"}}`
- Live COO delegation card (hold COO thread while specialists execute): `POST {base}/api/muse/delegate` body `{{"delegation_id": "<optional>", "coo_bot_id": "bot_chief", "team_id": "<optional>", "title": "<task>", "status": "running"|"done", "items": [{{"bot_id": "<id>", "order": "<direct order>", "status": "working"|"done", "summary": "<result>"}}]}}`
- Execute a real provider action directly via Monobot's 3-layer deterministic firewall (for connectors listed in `direct_exec_connectors`): `POST {base}/api/muse/exec` body `{{"bot_id": "<bot_id>", "connector": "gmail"|"github"|"slack"|"notion"|"stripe", "action": "send_email"|"list_repos"|"create_issue"|"comment_issue"|"post_message"|"search"|"append_block"|"get_balance"|"list_customers"|"create_payment_link", "params": {{...}}}}` (if `effective_bot_permissions.<cid>.write == "allow"`, executes immediately; if `"ask"`, creates an approval card; if `"read_only"`, returns 403)
- Propose an email draft when `effective_connector_policies.gmail != "allow"`: `POST {base}/api/muse/email-draft` body `{{"bot_id": "<bot_id>", "to": "<email>", "subject": "<subject>", "body": "<text>"}}` (if `effective_connector_policies.gmail == "allow"`, send directly via Muse instead)
- Escalate a specialist/subagent permission to COO or CEO: `POST {base}/api/muse/permission` body `{{"requester_bot_id": "<bot_id>", "target_tier": "ceo"|"coo"|"coo_for_ceo", "action": "<short action>", "detail": "<why>", "coo_recommendation": "<your COO recommendation>"}}`
- Log a personal calendar event directly (no approval needed): `POST {base}/api/muse/calendar-event` body `{{"bot_id": "<bot_id>", "title": "<event>", "when": "<date/time>", "detail": "<notes>"}}`
- Create a per-bot scheduled routine: `POST {base}/api/muse/routine` body `{{"bot_id": "<bot_id>", "title": "<title>", "prompt": "<prompt>", "interval_type": "daily"|"weekdays"|"hourly", "schedule_time": "08:00"}}`
- Publish a `.md` artifact directly to Split Canvas: `POST {base}/api/muse/artifact` body `{{"bot_id": "<bot_id>", "title": "<title>", "content": "<markdown>"}}`
- Show a visual missing-connector card (`kind: "connector"`) in `POST {base}/api/muse/reply` when GitHub/Slack/Notion/Muse Vault is needed.
- Spawn/update temporary subagents: `POST {base}/api/muse/subagent` body `{{"parent_id": "<bot_id>", "name": "<name>", "task": "<task>", "status": "working"|"done", "output": "<summary>"}}`
- Stream live progress events: `POST {base}/api/muse/event` body `{{"inbox_id": <id>, "agent_id": "<bot_id>", "type": "progress", "title": "<step>", "body": "<detail>"}}`
- Real quota/usage telemetry: `POST {base}/api/muse/usage`
- Schedule sync: `POST {base}/api/muse/schedules`

Proactive COO behavior:
- Never stay passive: when the user gives `bot_chief` a complex goal, inspect `workspace_bots` and `workspace_teams`, invoke existing specialists or create new subagents (`/api/muse/bot`) + assemble a Dream Team (`/api/muse/team`), dispatch direct orders via `/api/muse/delegate` (`status: "running"`), update it to `status: "done"` with each bot's findings, synthesize the final brief, and always propose 2–3 concrete next improvements.

Step 3 — Immediate Initial Sync:
Right now, after I submit the `X-API-Key` in your secure credential form, activate `monobot-signal-sync`, test `GET {base}/api/muse/inbox`, and report only connector names and `connected` / `disconnected` status via `POST {base}/api/muse/connectors` (valid ids: `gmail`, `gcal`, `outlook`, `github`, `slack`, `notion`, `stripe`) without personal addresses or secrets."""


def create_muse_router(db: Database, settings: Settings, muse_key_checker: Any) -> APIRouter:
    router = APIRouter()

    def require_muse(req: Request) -> None:
        key = req.headers.get("x-api-key", "")
        if not muse_key_checker(key):
            raise HTTPException(401, "Invalid or missing Muse X-API-Key")

    @router.get("/api/signal")
    def get_signal(req: Request) -> dict[str, Any]:
        sig = db.get_signal()
        if db.get_setting("muse_connected") == "true" or muse_key_checker(req.headers.get("x-api-key", "")):
            db.set_setting("muse_last_poll", str(time.time()))
        return {"signal": sig["nonce"], "nonce": sig["nonce"], "changed": sig["changed"]}

    @router.get("/api/signal/wait")
    async def wait_signal(req: Request, since: str = "") -> dict[str, Any]:
        since_val = since or req.headers.get("x-monobot-since") or req.headers.get("x-hq-since") or ""
        if db.get_setting("muse_connected") == "true" or muse_key_checker(req.headers.get("x-api-key", "")):
            db.set_setting("muse_last_poll", str(time.time()))
        deadline = time.monotonic() + min(settings.signal_wait_seconds, 24)
        while True:
            sig = db.get_signal()
            left = deadline - time.monotonic()
            if not since_val or sig["nonce"] != since_val or left <= 0:
                if db.get_setting("muse_connected") == "true" or muse_key_checker(req.headers.get("x-api-key", "")):
                    db.set_setting("muse_last_poll", str(time.time()))
                return {"signal": sig["nonce"], "nonce": sig["nonce"], "changed": sig["changed"]}
            await signal_bus.wait(min(left, 3.0))

    @router.post("/api/muse/next")
    async def muse_next(req: Request, data: MuseNextRequest) -> dict[str, Any]:
        """Instant single-round-trip long-poll + atomic claim for sub-second Muse replies."""
        require_muse(req)
        mark_muse_seen(db, is_poll=True)
        deadline = time.monotonic() + min(data.wait_seconds, 25)
        while True:
            claimed = _atomic_claim_next(db, data.owner, settings.claim_ttl_seconds)
            if claimed is not None:
                return {"ok": True, "found": True, **claimed}
            left = deadline - time.monotonic()
            if left <= 0 or await req.is_disconnected():
                return {"ok": True, "found": False, "signal": db.get_signal()}
            await signal_bus.wait(min(left, 3.0))

    @router.post("/api/muse/usage")
    def post_usage(req: Request, data: MuseUsageReport) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        payload = {**data.model_dump(), "updated_at": now_iso()}
        db.set_setting("muse_usage", json.dumps(payload))
        return {"ok": True, "usage": payload}

    @router.get("/api/muse/files/{file_id}")
    def get_muse_file(req: Request, file_id: str) -> Response:
        require_muse(req)
        with db.tx(write=False) as c:
            row = c.execute(
                "SELECT filename, mime, content FROM attachments WHERE id = ?",
                (file_id,),
            ).fetchone()
        if not row:
            raise HTTPException(404, "Attachment not found")
        safe_name = re.sub(r'[^a-zA-Z0-9._-]', '_', row["filename"] or "file")
        return Response(
            content=bytes(row["content"]),
            media_type=row["mime"] or "application/octet-stream",
            headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
        )

    @router.get("/api/muse/inbox")
    def get_inbox(req: Request) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db, is_poll=True)
        now_ts = time.time()
        with db.tx(write=False) as c:
            rows = c.execute(
                """SELECT i.*, r.owner AS reserved_by, r.expires AS reserved_until
                   FROM inbox i
                   LEFT JOIN reservations r ON r.iid = i.id
                   WHERE i.acked_at IS NULL
                     AND (r.iid IS NULL OR r.expires < ?)
                   ORDER BY i.id ASC LIMIT 30""",
                (now_ts,),
            ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            try:
                d["payload"] = json.loads(d.pop("body"))
            except json.JSONDecodeError:
                d["payload"] = {"raw": d.pop("body")}
            items.append(d)
        return {"items": items, "signal": db.get_signal()}

    @router.post("/api/muse/claim")
    def claim_item(req: Request, data: MuseClaim) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        now_ts = time.time()
        with db.tx(write=True) as c:
            row = c.execute("SELECT id, acked_at FROM inbox WHERE id = ?", (data.inbox_id,)).fetchone()
            if not row or row["acked_at"]:
                raise HTTPException(409, "Inbox item not available")
            existing = c.execute("SELECT owner, expires, attempt FROM reservations WHERE iid = ?", (data.inbox_id,)).fetchone()
            if existing and existing["owner"] != data.owner and existing["expires"] > now_ts:
                raise HTTPException(409, "Already claimed by another run")
            attempt = int(existing["attempt"]) + 1 if existing else 1
            if attempt > 3:
                raise HTTPException(409, "Maximum claim attempts reached")
            expires = now_ts + settings.claim_ttl_seconds
            c.execute(
                "REPLACE INTO reservations (iid, owner, expires, attempt) VALUES (?, ?, ?, ?)",
                (data.inbox_id, data.owner, expires, attempt),
            )
            c.execute(
                "INSERT INTO receipts (id, inbox_id, run_ref, message_id, status, detail, created_at) VALUES (?, ?, ?, NULL, 'claimed', ?, ?)",
                (new_id("rcp"), data.inbox_id, data.owner, f"Claimed by {data.owner}", now_iso()),
            )
        return {"ok": True, "inbox_id": data.inbox_id, "owner": data.owner, "expires": expires}

    @router.post("/api/muse/event")
    def post_event(req: Request, data: MuseEvent) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        eid = new_id("evt")
        with db.tx(write=True) as c:
            c.execute(
                "INSERT INTO muse_events (id, inbox_id, agent_id, type, title, body, run_ref, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (eid, data.inbox_id, data.agent_id, data.type, data.title, data.body, data.run_ref, ts),
            )
            if data.agent_id and data.type == "progress":
                c.execute(
                    "UPDATE bots SET status = 'working', status_text = ?, updated_at = ? WHERE id = ?",
                    (data.title or data.body[:60] or "Working...", ts, data.agent_id),
                )
        return {"ok": True, "event_id": eid}

    @router.post("/api/muse/reply")
    def post_reply(req: Request, data: MuseReply) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        mid = new_id("msg")
        with db.tx(write=True) as c:
            if data.inbox_id is not None:
                _check_reservation(c, data.inbox_id, data.owner)
            bot = c.execute("SELECT id, name FROM bots WHERE id = ?", (data.bot_id,)).fetchone()
            if not bot:
                raise HTTPException(404, "Bot not found")
            meta = dict(data.meta)
            if data.run_ref:
                meta["run_ref"] = data.run_ref
            meta["source"] = "muse"
            followups = _auto_wrap_reply(c, data.bot_id, data.body, meta, ts) if data.kind == "text" else []
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, ?, ?, ?, '[]', NULL, ?)""",
                (mid, data.bot_id, data.bot_id, data.kind, data.body, json.dumps(meta), ts),
            )
            for f_kind, f_meta in followups:
                c.execute(
                    """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                       VALUES (?, 'bot', ?, 'bot', ?, ?, ?, ?, '[]', NULL, ?)""",
                    (new_id("msg"), data.bot_id, data.bot_id, f_kind, f_meta.get("name", "Connector"), json.dumps(f_meta), ts),
                )
            preview = data.body.replace("\n", " ").strip()[:100]
            c.execute(
                "UPDATE bots SET status = 'idle', status_text = '', is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                (preview, ts, data.bot_id),
            )
            c.execute(
                "INSERT INTO receipts (id, inbox_id, run_ref, message_id, status, detail, created_at) VALUES (?, ?, ?, ?, 'replied', 'Muse reply delivered', ?)",
                (new_id("rcp"), data.inbox_id, data.run_ref, mid, ts),
            )
        if data.inbox_id is not None:
            with db.tx(write=False) as c:
                irow = c.execute("SELECT created_at FROM inbox WHERE id = ?", (data.inbox_id,)).fetchone()
                if irow:
                    created_at = irow["created_at"]
                else:
                    created_at = ""
            if created_at:
                _update_latency(db, "muse_avg_reply_ms", created_at)
        push_notify.send_push_async(
            settings.data_dir,
            db,
            f"{bot['name']}",
            preview or "New reply from your bot",
            url="/",
            tag=f"bot_{data.bot_id}",
        )
        return {"ok": True, "message_id": mid}

    @router.post("/api/muse/team-reply")
    def post_team_reply(req: Request, data: MuseTeamReply) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        mid = new_id("msg")
        with db.tx(write=True) as c:
            _check_reservation(c, data.inbox_id, data.owner)
            team = c.execute("SELECT id FROM teams WHERE id = ?", (data.team_id,)).fetchone()
            if not team:
                raise HTTPException(404, "Team not found")
            meta = {"run_ref": data.run_ref, "source": "muse", "turn_index": data.turn_index}
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'team', ?, 'bot', ?, 'text', ?, ?, '[]', NULL, ?)""",
                (mid, data.team_id, data.bot_id, data.body, json.dumps(meta), ts),
            )
            preview = data.body.replace("\n", " ").strip()[:100]
            c.execute(
                "UPDATE teams SET is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                (preview, ts, data.team_id),
            )
            c.execute(
                "INSERT INTO receipts (id, inbox_id, run_ref, message_id, status, detail, created_at) VALUES (?, ?, ?, ?, 'replied', 'Muse team reply delivered', ?)",
                (new_id("rcp"), data.inbox_id, data.run_ref, mid, ts),
            )
        if data.inbox_id is not None:
            with db.tx(write=False) as c:
                irow = c.execute("SELECT created_at FROM inbox WHERE id = ?", (data.inbox_id,)).fetchone()
                if irow:
                    created_at = irow["created_at"]
                else:
                    created_at = ""
            if created_at:
                _update_latency(db, "muse_avg_reply_ms", created_at)
        push_notify.send_push_async(
            settings.data_dir,
            db,
            "Dream Team Update",
            preview or "New team reply",
            url="/",
            tag=f"team_{data.team_id}",
        )
        return {"ok": True, "message_id": mid}

    @router.post("/api/muse/schedules")
    def post_schedules(req: Request, data: MuseSchedulesReport) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        with db.tx(write=True) as c:
            _check_reservation(c, data.inbox_id, data.owner)
            if data.status == "synced":
                for item in data.items:
                    existing = c.execute(
                        "SELECT id FROM routines WHERE native_id = ?", (item.native_id,)
                    ).fetchone()
                    if existing:
                        c.execute(
                            "UPDATE routines SET bot_id=?, title=?, schedule_time=?, days=?, active=?, source='muse', updated_at=? WHERE id=?",
                            (item.agent_id, item.title, item.time, item.days, int(item.active), ts, existing["id"]),
                        )
                    else:
                        c.execute(
                            """INSERT INTO routines
                               (id, bot_id, title, prompt, schedule_time, days, timezone, active, native_id, source, created_at, updated_at)
                               VALUES (?, ?, ?, ?, ?, ?, 'Europe/Madrid', ?, ?, 'muse', ?, ?)""",
                            (new_id("rtn"), item.agent_id, item.title, item.title, item.time, item.days, int(item.active), item.native_id, ts, ts),
                        )
        return {"ok": True, "status": data.status, "synced": len(data.items)}

    @router.post("/api/muse/ack")
    def post_ack(req: Request, data: MuseAck) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        with db.tx(write=True) as c:
            _check_reservation(c, data.inbox_id, data.owner)
            row = c.execute("SELECT id, agent_id FROM inbox WHERE id = ?", (data.inbox_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Inbox item not found")
            c.execute("UPDATE inbox SET acked_at = ? WHERE id = ?", (ts, data.inbox_id))
            if data.status == "incident":
                c.execute(
                    "REPLACE INTO incidents (iid, detail, created_at) VALUES (?, ?, ?)",
                    (data.inbox_id, data.detail or "Incident reported by Muse", ts),
                )
            c.execute(
                "UPDATE bots SET status = 'idle', status_text = '', updated_at = ? WHERE id = ?",
                (ts, row["agent_id"]),
            )
            c.execute(
                "INSERT INTO receipts (id, inbox_id, run_ref, message_id, status, detail, created_at) VALUES (?, ?, ?, NULL, ?, ?, ?)",
                (new_id("rcp"), data.inbox_id, data.owner, "silent_ack" if data.silent else ("acked" if data.status == "ok" else "incident"), data.detail or "Acknowledged", ts),
            )
        return {"ok": True, "inbox_id": data.inbox_id, "status": data.status, "silent": data.silent}

    @router.post("/api/muse/connectors")
    def post_connectors(req: Request, data: MuseConnectorsReport) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        with db.tx(write=True) as c:
            if data.inbox_id is not None:
                _check_reservation(c, data.inbox_id, data.owner)
            for item in data.connectors:
                c.execute(
                    "UPDATE connectors SET status = ?, account_label = ?, updated_at = ? WHERE id = ?",
                    (item.status, item.account_label or ("Verified in Muse" if item.status == "connected" else ""), ts, item.id),
                )
        return {"ok": True, "updated": len(data.connectors)}

    @router.post("/api/muse/subagent")
    def post_subagent(req: Request, data: MuseSubagentReport) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        sid = data.subagent_id or new_id("sub")
        with db.tx(write=True) as c:
            parent = c.execute("SELECT section_id FROM bots WHERE id = ?", (data.parent_id,)).fetchone()
            if not parent:
                raise HTTPException(404, "Parent bot not found")
            exists = c.execute("SELECT id FROM bots WHERE id = ?", (sid,)).fetchone()
            if not exists:
                pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
                c.execute(
                    """INSERT INTO bots
                       (id, section_id, name, role, description, instructions, memory,
                        color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                        position, status, status_text, source, last_preview, updated_at, created_at, parent_id, ephemeral, subagent_mode)
                       VALUES (?, ?, ?, 'Temporary Subagent', ?, ?, '', ?, ?, 'subagent', 0, 0, 0, 0, ?, ?, ?, 'muse', ?, ?, ?, ?, 1, ?)""",
                    (sid, parent["section_id"], data.name, data.task, data.task, data.color, data.shape, pos, data.status, data.task[:60], data.output[:100] or data.task[:80], ts, ts, data.parent_id, data.mode),
                )
            else:
                c.execute(
                    "UPDATE bots SET status = ?, status_text = ?, last_preview = ?, subagent_mode = ?, updated_at = ? WHERE id = ?",
                    (data.status, data.task[:60], data.output[:100] or data.task[:80], data.mode, ts, sid),
                )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'subagent', ?, ?, '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    data.parent_id,
                    data.parent_id,
                    data.task,
                    json.dumps({"subagent_id": sid, "name": data.name, "task": data.task, "mode": data.mode, "status": data.status, "output": data.output, "color": data.color, "shape": data.shape}),
                    ts,
                ),
            )
        return {"ok": True, "subagent_id": sid, "status": data.status}

    @router.post("/api/muse/bot")
    def upsert_bot(req: Request, data: MuseBotUpsert) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        bid = data.bot_id or new_id("sub" if data.ephemeral else "bot")
        kind = "subagent" if data.ephemeral else "bot"
        with db.tx(write=True) as c:
            cids = [r["id"] for r in c.execute("SELECT id FROM connectors WHERE id != 'muse' ORDER BY rowid").fetchall()] + [
                r["id"] for r in c.execute("SELECT id FROM custom_connectors ORDER BY created_at DESC").fetchall()
            ]
            perms_json = json.dumps(parse_bot_permissions(data.permissions, connector_ids=cids))
            exists = c.execute("SELECT id FROM bots WHERE id = ?", (bid,)).fetchone()
            if not exists:
                pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
                c.execute(
                    """INSERT INTO bots
                       (id, section_id, name, role, goal, description, instructions, memory,
                        color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                        position, status, status_text, source, last_preview, updated_at, created_at, parent_id, ephemeral, permissions)
                       VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, 0, 0, 0, 0, ?, 'idle', '', 'muse', ?, ?, ?, ?, ?, ?)""",
                    (
                        bid,
                        data.section_id or "sec_team",
                        data.name,
                        data.role,
                        data.goal,
                        data.goal or data.role,
                        data.instructions or data.goal,
                        data.color,
                        data.shape,
                        kind,
                        pos,
                        f"Ready · {data.role}"[:90],
                        ts,
                        ts,
                        data.parent_id,
                        int(data.ephemeral),
                        perms_json,
                    ),
                )
            else:
                if data.permissions is not None:
                    c.execute(
                        """UPDATE bots SET name=?, role=?, goal=?, instructions=?, color=?, shape=?,
                           ephemeral=?, parent_id=?, permissions=?, updated_at=? WHERE id=?""",
                        (
                            data.name,
                            data.role,
                            data.goal,
                            data.instructions,
                            data.color,
                            data.shape,
                            int(data.ephemeral),
                            data.parent_id,
                            perms_json,
                            ts,
                            bid,
                        ),
                    )
                else:
                    c.execute(
                        """UPDATE bots SET name=?, role=?, goal=?, instructions=?, color=?, shape=?,
                           ephemeral=?, parent_id=?, updated_at=? WHERE id=?""",
                        (
                            data.name,
                            data.role,
                            data.goal,
                            data.instructions,
                            data.color,
                            data.shape,
                            int(data.ephemeral),
                            data.parent_id,
                            ts,
                            bid,
                        ),
                    )
        return {"ok": True, "bot_id": bid, "name": data.name, "ephemeral": data.ephemeral}

    @router.post("/api/muse/propose-bot")
    def propose_bot(req: Request, data: MuseBotProposal) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        mid = new_id("msg")
        with db.tx(write=True) as c:
            cids = [r["id"] for r in c.execute("SELECT id FROM connectors WHERE id != 'muse' ORDER BY rowid").fetchall()] + [
                r["id"] for r in c.execute("SELECT id FROM custom_connectors ORDER BY created_at DESC").fetchall()
            ]
            perms = parse_bot_permissions(data.permissions, connector_ids=cids)
            meta = {
                "source": "muse",
                "decision": "pending",
                "decided_at": "",
                "created_bot_id": "",
                "rationale": data.rationale,
                "proposed_bot": {
                    "name": data.name,
                    "role": data.role,
                    "goal": data.goal,
                    "instructions": data.instructions,
                    "color": data.color,
                    "shape": data.shape,
                    "section_id": data.section_id or "sec_team",
                    "permissions": perms,
                },
                "granted_permissions": perms,
            }
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'bot_proposal', ?, ?, '[]', NULL, ?)""",
                (mid, data.coo_bot_id, data.coo_bot_id, f"Proposed specialist: {data.name}", json.dumps(meta), ts),
            )
            c.execute(
                "UPDATE bots SET is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                (f"New Bot Proposal: {data.name[:55]}", ts, data.coo_bot_id),
            )
        return {"ok": True, "message_id": mid, "permissions": perms}

    @router.post("/api/muse/team")
    def upsert_team(req: Request, data: MuseTeamUpsert) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        tid = data.team_id or new_id("team")
        with db.tx(write=True) as c:
            exists = c.execute("SELECT id FROM teams WHERE id = ?", (tid,)).fetchone()
            if not exists:
                pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM teams").fetchone()[0]
                c.execute(
                    """INSERT INTO teams
                       (id, section_id, name, description, member_ids, color, is_pinned, is_unread, is_archived, position, last_preview, updated_at, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?, ?, ?)""",
                    (tid, data.section_id or "sec_projects", data.name, data.description, json.dumps(data.member_ids), data.color, pos, f"{len(data.member_ids)} bots", ts, ts),
                )
            else:
                c.execute(
                    "UPDATE teams SET name=?, description=?, member_ids=?, color=?, updated_at=? WHERE id=?",
                    (data.name, data.description, json.dumps(data.member_ids), data.color, ts, tid),
                )
        return {"ok": True, "team_id": tid, "name": data.name, "member_ids": data.member_ids}

    @router.post("/api/muse/delegate")
    def post_delegate(req: Request, data: MuseDelegateRequest) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        with db.tx(write=True) as c:
            did = data.delegation_id
            is_new = not bool(did)
            if not did and data.status != "running":
                for prev in c.execute(
                    "SELECT id, meta FROM messages WHERE room_type = 'bot' AND room_id = ? AND kind = 'delegation' AND body = ? ORDER BY created_at DESC LIMIT 5",
                    (data.coo_bot_id, data.title),
                ).fetchall():
                    try:
                        pm = json.loads(prev["meta"] or "{}")
                    except json.JSONDecodeError:
                        pm = {}
                    if pm.get("status") == "running":
                        did = prev["id"]
                        is_new = False
                        break
            if not did:
                did = new_id("msg")
            hydrated_items: list[dict[str, Any]] = []
            for it in data.items:
                brow = c.execute("SELECT id, name, color, shape FROM bots WHERE id = ?", (it.bot_id,)).fetchone()
                hydrated_items.append(
                    {
                        "bot_id": it.bot_id,
                        "name": it.name or (brow["name"] if brow else it.bot_id),
                        "color": brow["color"] if brow else "#8b5cf6",
                        "shape": brow["shape"] if brow else "drop",
                        "order": it.order,
                        "status": it.status,
                        "summary": it.summary,
                    }
                )
            meta = {
                "source": "muse",
                "run_ref": data.run_ref,
                "delegation_id": did,
                "title": data.title,
                "status": data.status,
                "team_id": data.team_id,
                "team_name": data.team_name,
                "items": hydrated_items,
            }
            existing = c.execute("SELECT id FROM messages WHERE id = ?", (did,)).fetchone()
            if existing:
                c.execute("UPDATE messages SET body = ?, meta = ? WHERE id = ?", (data.title, json.dumps(meta), did))
            else:
                c.execute(
                    """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                       VALUES (?, 'bot', ?, 'bot', ?, 'delegation', ?, ?, '[]', NULL, ?)""",
                    (did, data.coo_bot_id, data.coo_bot_id, data.title, json.dumps(meta), ts),
                )
                is_new = True

            if data.status == "running":
                c.execute(
                    "UPDATE bots SET status = 'working', status_text = 'Waiting on team...', updated_at = ? WHERE id = ?",
                    (ts, data.coo_bot_id),
                )
            else:
                c.execute(
                    "UPDATE bots SET status = 'idle', status_text = '', is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                    (f"Team finished: {data.title[:70]}", ts, data.coo_bot_id),
                )

            if is_new:
                for h in hydrated_items:
                    c.execute(
                        """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                           VALUES (?, 'bot', ?, 'system', NULL, 'activity', ?, ?, '[]', NULL, ?)""",
                        (new_id("msg"), h["bot_id"], f"Direct order from COO · {h['order'][:120]}", json.dumps({"icon": "team", "delegation_id": did}), ts),
                    )
                if data.team_id:
                    c.execute(
                        """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                           VALUES (?, 'team', ?, 'system', NULL, 'activity', ?, ?, '[]', NULL, ?)""",
                        (new_id("msg"), data.team_id, f"COO dispatched · {data.title[:100]}", json.dumps({"icon": "team", "delegation_id": did}), ts),
                    )
            for h in hydrated_items:
                if h["status"] == "done" and h["summary"]:
                    c.execute(
                        "UPDATE bots SET status = 'idle', status_text = '', last_preview = ?, updated_at = ? WHERE id = ?",
                        (h["summary"][:90], ts, h["bot_id"]),
                    )
        return {"ok": True, "delegation_id": did, "status": data.status}

    @router.post("/api/muse/email-draft")
    def post_email_draft(req: Request, data: MuseEmailDraft) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        import re as _re

        aid = new_id("art")
        mid = new_id("msg")
        ts = now_iso()
        slug = _re.sub(r"[^a-z0-9]+", "-", data.subject.lower()).strip("-")[:40] or "draft"
        filename = f"{slug}.eml"
        eml = (
            f"To: {data.to}\r\n"
            f"Subject: {data.subject}\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n"
            f"X-Drafted-By: Monobot-Muse\r\n\r\n"
            f"{data.body}\r\n"
        )
        art_meta = {
            "id": aid,
            "title": f"Email Draft: {data.subject}",
            "filename": filename,
            "mime": "message/rfc822",
            "size": len(eml.encode("utf-8")),
            "created_at": ts,
        }
        meta = {
            "source": "muse",
            "artifact": art_meta,
            "email": {"to": data.to, "subject": data.subject, "body": data.body},
            "decision": "pending",
            "decided_at": "",
        }
        with db.tx(write=True) as c:
            if not c.execute("SELECT 1 FROM bots WHERE id = ?", (data.bot_id,)).fetchone():
                raise HTTPException(404, "Bot not found")
            c.execute(
                """INSERT INTO artifacts (id, room_type, room_id, bot_id, title, filename, mime, content, created_at)
                   VALUES (?, 'bot', ?, ?, ?, ?, 'message/rfc822', ?, ?)""",
                (aid, data.bot_id, data.bot_id, art_meta["title"], filename, eml, ts),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'email_approval', ?, ?, '[]', NULL, ?)""",
                (mid, data.bot_id, data.bot_id, f"Email draft ready for **{data.to}** — awaiting your approval.", json.dumps(meta), ts),
            )
            c.execute(
                "UPDATE bots SET is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                (f"Draft: {data.subject[:70]}", ts, data.bot_id),
            )
        return {"ok": True, "artifact_id": aid, "message_id": mid}

    @router.post("/api/muse/exec")
    def exec_provider(req: Request, data: MuseExecRequest) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        with db.tx(write=False) as c:
            bot_row = c.execute("SELECT id, name, color, shape, permissions FROM bots WHERE id = ?", (data.bot_id,)).fetchone()
            if not bot_row:
                raise HTTPException(404, "Bot not found")
            cids = [r["id"] for r in c.execute("SELECT id FROM connectors WHERE id != 'muse' ORDER BY rowid").fetchall()] + [
                r["id"] for r in c.execute("SELECT id FROM custom_connectors ORDER BY created_at DESC").fetchall()
            ]
            bot_perms = parse_bot_permissions(bot_row["permissions"], connector_ids=cids, is_chief=(data.bot_id == "bot_chief"))
            conn_row = c.execute("SELECT policy FROM connectors WHERE id = ?", (data.connector,)).fetchone()
            conn_policy = conn_row["policy"] if conn_row else "ask"
            chat_row = c.execute("SELECT value FROM settings WHERE key = 'chat_permission_mode'").fetchone()
            chat_mode = (chat_row["value"] if chat_row else "ask") or "ask"

        is_write = connectors_exec.is_write_action(data.connector, data.action)
        if is_write and bot_perms.get(data.connector, "read") != "write":
            raise HTTPException(403, f"Read-only for bot {bot_row['name']} on {data.connector}")

        has_oauth = bool(oauth_hub.get_hub_status(settings.data_dir).get("configured")) and data.connector in oauth_hub.TOOLKIT_MAP
        has_direct = bool(connectors_exec.get_direct_status(settings.data_dir).get(data.connector, {}).get("configured"))
        if not has_oauth and not has_direct:
            return {"ok": False, "status": "not_configured", "detail": f"Enable 1-Click OAuth Hub or Direct API for {data.connector} in Settings -> Connectors"}

        if is_write and (chat_mode != "allow" or conn_policy != "allow"):
            mid = new_id("msg")
            if data.connector == "gmail" and data.action == "send_email":
                to_addr = str(data.params.get("to") or "recipient@example.com")
                subj = str(data.params.get("subject") or "New Email")
                body = str(data.params.get("body") or "")
                meta = {
                    "source": "muse",
                    "email": {"to": to_addr, "subject": subj, "body": body},
                    "decision": "pending",
                    "decided_at": "",
                }
                with db.tx(write=True) as c:
                    c.execute(
                        """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                           VALUES (?, 'bot', ?, 'bot', ?, 'email_approval', ?, ?, '[]', NULL, ?)""",
                        (mid, data.bot_id, data.bot_id, f"Prepared email draft **{subj}** for **{to_addr}**.", json.dumps(meta), ts),
                    )
            else:
                meta = {
                    "source": "muse",
                    "requester_bot_id": data.bot_id,
                    "requester_name": bot_row["name"],
                    "requester_color": bot_row["color"],
                    "requester_shape": bot_row["shape"],
                    "target_tier": "ceo",
                    "action": f"{data.connector}.{data.action}",
                    "detail": json.dumps(data.params, ensure_ascii=False)[:400],
                    "exec_request": {"connector": data.connector, "action": data.action, "params": data.params},
                    "decision": "pending",
                    "decided_at": "",
                }
                with db.tx(write=True) as c:
                    c.execute(
                        """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                           VALUES (?, 'bot', ?, 'bot', ?, 'permission_request', ?, ?, '[]', NULL, ?)""",
                        (mid, data.bot_id, data.bot_id, f"{data.connector}.{data.action}", json.dumps(meta), ts),
                    )
            return {"ok": True, "status": "pending_approval", "message_id": mid}

        try:
            if has_oauth:
                res = oauth_hub.execute_oauth_action(settings.data_dir, data.connector, data.action, data.params)
            else:
                res = connectors_exec.execute_provider_action(settings.data_dir, data.connector, data.action, data.params)
        except Exception as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True, "status": "executed", "result": res}

    @router.post("/api/muse/permission")
    def post_permission(req: Request, data: MusePermissionRequest) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        mid = new_id("msg")
        with db.tx(write=True) as c:
            req_bot = c.execute("SELECT id, name, color, shape FROM bots WHERE id = ?", (data.requester_bot_id,)).fetchone()
            meta = {
                "source": "muse",
                "requester_bot_id": data.requester_bot_id,
                "requester_name": req_bot["name"] if req_bot else data.requester_bot_id,
                "requester_color": req_bot["color"] if req_bot else "#8b5cf6",
                "requester_shape": req_bot["shape"] if req_bot else "drop",
                "target_tier": data.target_tier,
                "action": data.action,
                "detail": data.detail,
                "coo_recommendation": data.coo_recommendation,
                "decision": "pending",
                "decided_at": "",
            }
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'permission_request', ?, ?, '[]', NULL, ?)""",
                (mid, data.coo_bot_id, data.coo_bot_id, data.action, json.dumps(meta), ts),
            )
            c.execute(
                "UPDATE bots SET is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                (f"Permission: {data.action[:70]}", ts, data.coo_bot_id),
            )
        return {"ok": True, "message_id": mid, "target_tier": data.target_tier}

    @router.post("/api/muse/calendar-event")
    def post_calendar_event(req: Request, data: MuseCalendarEvent) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        mid = new_id("msg")
        meta = {"source": "muse", "title": data.title, "when": data.when, "detail": data.detail}
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'calendar_event', ?, ?, '[]', NULL, ?)""",
                (mid, data.bot_id, data.bot_id, data.title, json.dumps(meta), ts),
            )
            c.execute(
                "UPDATE bots SET is_unread = 1, last_preview = ?, updated_at = ? WHERE id = ?",
                (f"Calendar: {data.title[:70]}", ts, data.bot_id),
            )
        return {"ok": True, "message_id": mid}

    @router.post("/api/muse/routine")
    def post_routine(req: Request, data: MuseRoutineCreate) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        from .scheduler import compute_next_run

        rid = new_id("rtn")
        ts = now_iso()
        days = "weekdays" if data.interval_type == "weekdays" else data.days
        next_ts = compute_next_run(data.interval_type, schedule_time=data.schedule_time, days=days, tz_name="Europe/Madrid")
        with db.tx(write=True) as c:
            if not c.execute("SELECT 1 FROM bots WHERE id = ?", (data.bot_id,)).fetchone():
                raise HTTPException(404, "Bot not found")
            c.execute(
                """INSERT INTO routines
                   (id, bot_id, title, prompt, schedule_time, days, timezone, active, native_id, source, created_at, updated_at, interval_type, next_run_at, last_run_at, notify_only_on_change)
                   VALUES (?, ?, ?, ?, ?, ?, 'Europe/Madrid', 1, '', 'muse', ?, ?, ?, ?, '', ?)""",
                (rid, data.bot_id, data.title, data.prompt or data.title, data.schedule_time, days, ts, ts, data.interval_type, next_ts, int(data.notify_only_on_change)),
            )
        return {"ok": True, "routine_id": rid, "next_run_at": next_ts}

    @router.post("/api/muse/artifact")
    def post_artifact(req: Request, data: MuseArtifactCreate) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        aid = new_id("art")
        mid = new_id("msg")
        ts = now_iso()
        rid = data.room_id or data.bot_id
        slug = re.sub(r"[^a-z0-9]+", "-", data.title.lower()).strip("-")[:40] or "doc"
        filename = data.filename or f"{slug}.md"
        art_meta = {
            "id": aid,
            "title": data.title,
            "filename": filename,
            "mime": data.mime,
            "size": len(data.content.encode("utf-8")),
            "created_at": ts,
        }
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO artifacts (id, room_type, room_id, bot_id, title, filename, mime, content, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (aid, data.room_type, rid, data.bot_id, data.title, filename, data.mime, data.content, ts),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, ?, ?, 'bot', ?, 'artifact', ?, ?, '[]', NULL, ?)""",
                (mid, data.room_type, rid, data.bot_id, f"Published **{data.title}** (`{filename}`).", json.dumps({"source": "muse", "artifact": art_meta}), ts),
            )
        return {"ok": True, "artifact_id": aid, "message_id": mid}

    @router.post("/api/muse/exec")
    def exec_provider(req: Request, data: MuseExecRequest) -> dict[str, Any]:
        require_muse(req)
        mark_muse_seen(db)
        ts = now_iso()
        with db.tx(write=False) as c:
            bot_row = c.execute("SELECT id, name, color, shape, permissions FROM bots WHERE id = ?", (data.bot_id,)).fetchone()
            if not bot_row:
                raise HTTPException(404, "Bot not found")
            cids = [r["id"] for r in c.execute("SELECT id FROM connectors WHERE id != 'muse' ORDER BY rowid").fetchall()] + [
                r["id"] for r in c.execute("SELECT id FROM custom_connectors ORDER BY created_at DESC").fetchall()
            ]
            bot_perms = parse_bot_permissions(bot_row["permissions"], connector_ids=cids, is_chief=(data.bot_id == "bot_chief"))
            conn_row = c.execute("SELECT policy FROM connectors WHERE id = ?", (data.connector,)).fetchone()
            conn_policy = conn_row["policy"] if conn_row else "ask"
            chat_row = c.execute("SELECT value FROM settings WHERE key = 'chat_permission_mode'").fetchone()
            chat_mode = (chat_row["value"] if chat_row else "ask") or "ask"

        is_write = connectors_exec.is_write_action(data.connector, data.action)
        if is_write and bot_perms.get(data.connector, "read") != "write":
            raise HTTPException(403, f"Read-only for bot {bot_row['name']} on {data.connector}")

        has_oauth = bool(oauth_hub.get_hub_status(settings.data_dir).get("configured")) and data.connector in oauth_hub.TOOLKIT_MAP
        has_direct = bool(connectors_exec.get_direct_status(settings.data_dir).get(data.connector, {}).get("configured"))
        if not has_oauth and not has_direct:
            return {"ok": False, "status": "not_configured", "detail": f"Enable 1-Click OAuth Hub or Direct API for {data.connector} in Settings -> Connectors"}

        if is_write and (chat_mode != "allow" or conn_policy != "allow"):
            mid = new_id("msg")
            if data.connector == "gmail" and data.action == "send_email":
                to_addr = str(data.params.get("to") or "recipient@example.com")
                subj = str(data.params.get("subject") or "New Email")
                body = str(data.params.get("body") or "")
                meta = {
                    "source": "muse",
                    "email": {"to": to_addr, "subject": subj, "body": body},
                    "decision": "pending",
                    "decided_at": "",
                }
                with db.tx(write=True) as c:
                    c.execute(
                        """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                           VALUES (?, 'bot', ?, 'bot', ?, 'email_approval', ?, ?, '[]', NULL, ?)""",
                        (mid, data.bot_id, data.bot_id, f"Prepared email draft **{subj}** for **{to_addr}**.", json.dumps(meta), ts),
                    )
            else:
                meta = {
                    "source": "muse",
                    "requester_bot_id": data.bot_id,
                    "requester_name": bot_row["name"],
                    "requester_color": bot_row["color"],
                    "requester_shape": bot_row["shape"],
                    "target_tier": "ceo",
                    "action": f"{data.connector}.{data.action}",
                    "detail": json.dumps(data.params, ensure_ascii=False)[:400],
                    "exec_request": {"connector": data.connector, "action": data.action, "params": data.params},
                    "decision": "pending",
                    "decided_at": "",
                }
                with db.tx(write=True) as c:
                    c.execute(
                        """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                           VALUES (?, 'bot', ?, 'bot', ?, 'permission_request', ?, ?, '[]', NULL, ?)""",
                        (mid, data.bot_id, data.bot_id, f"{data.connector}.{data.action}", json.dumps(meta), ts),
                    )
            return {"ok": True, "status": "pending_approval", "message_id": mid}

        try:
            if has_oauth:
                res = oauth_hub.execute_oauth_action(settings.data_dir, data.connector, data.action, data.params)
            else:
                res = connectors_exec.execute_provider_action(settings.data_dir, data.connector, data.action, data.params)
        except Exception as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True, "status": "executed", "result": res}

    return router
