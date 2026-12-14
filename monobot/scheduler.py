"""Per-bot hourly & daily routine scheduler."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .db import Database, new_id, now_iso
from .muse import enqueue_outbox

INTERVAL_SECONDS = {
    "hourly": 3600,
    "every_2h": 7200,
    "every_4h": 14400,
    "every_6h": 21600,
    "daily": 86400,
    "weekdays": 86400,
    "weekly": 7 * 86400,
}


def compute_next_run(
    interval_type: str,
    from_ts: float | None = None,
    schedule_time: str = "08:00",
    days: str = "daily",
    tz_name: str = "Europe/Madrid",
) -> float:
    base = from_ts if from_ts is not None else time.time()
    if interval_type in ("hourly", "every_2h", "every_4h", "every_6h"):
        return base + INTERVAL_SECONDS[interval_type]

    try:
        tz = ZoneInfo(tz_name or "Europe/Madrid")
    except Exception:
        tz = timezone.utc

    try:
        hh, mm = [int(x) for x in (schedule_time or "08:00").split(":", 1)]
        hh = max(0, min(23, hh))
        mm = max(0, min(59, mm))
    except Exception:
        hh, mm = 8, 0

    now_local = datetime.fromtimestamp(base, tz=tz)
    candidate = now_local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if candidate.timestamp() <= base:
        step_days = 7 if interval_type == "weekly" else 1
        candidate = candidate + timedelta(days=step_days)

    if interval_type == "weekdays" or days == "weekdays":
        while candidate.weekday() >= 5:  # Sat=5, Sun=6
            candidate = candidate + timedelta(days=1)

    return candidate.timestamp()


def execute_routine(db: Database, routine_row: dict[str, Any]) -> dict[str, Any]:
    """Run a single routine now: queue to Muse if linked, else log local run + update bot."""
    ts = now_iso()
    rid = routine_row["id"]
    bot_id = routine_row["bot_id"]
    title = routine_row["title"]
    prompt = routine_row.get("prompt") or title
    schedule_time = routine_row.get("schedule_time") or "08:00"
    days = routine_row.get("days") or "daily"
    tz_name = routine_row.get("timezone") or "Europe/Madrid"
    interval_type = routine_row.get("interval_type") or days or "daily"
    next_ts = compute_next_run(interval_type, schedule_time=schedule_time, days=days, tz_name=tz_name)

    muse_connected = db.get_setting("muse_connected", "false") == "true"
    queued_id = None
    if muse_connected:
        with db.tx(write=False) as c:
            dup = c.execute(
                "SELECT id FROM inbox WHERE acked_at IS NULL AND type = 'routine_run' AND body LIKE ? LIMIT 1",
                (f'%"routine_id": "{rid}"%',),
            ).fetchone()
        if dup:
            with db.tx(write=True) as c:
                c.execute(
                    "UPDATE routines SET next_run_at = ?, updated_at = ? WHERE id = ?",
                    (next_ts, ts, rid),
                )
            return {"ok": True, "routine_id": rid, "next_run_at": next_ts, "queued_inbox_id": int(dup["id"]), "deduplicated": True}
        queued_id = enqueue_outbox(
            db,
            "bot",
            bot_id,
            bot_id,
            "routine_run",
            {
                "routine_id": rid,
                "title": title,
                "prompt": prompt,
                "interval_type": interval_type,
                "schedule_time": schedule_time,
                "days": days,
                "notify_only_on_change": bool(routine_row.get("notify_only_on_change", 1)),
            },
        )

    with db.tx(write=True) as c:
        c.execute(
            "UPDATE routines SET last_run_at = ?, next_run_at = ?, updated_at = ? WHERE id = ?",
            (ts, next_ts, ts, rid),
        )
        c.execute(
            """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
               VALUES (?, 'bot', ?, 'system', NULL, 'activity', ?, ?, '[]', NULL, ?)""",
            (
                new_id("msg"),
                bot_id,
                f"Routine ran · {title} ({interval_type})",
                json.dumps({"icon": "routine", "routine_id": rid, "queued_inbox_id": queued_id}),
                ts,
            ),
        )
        if not muse_connected:
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'text', ?, ?, '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    bot_id,
                    bot_id,
                    f"Scheduled check **{title}** completed at {datetime.now(timezone.utc).strftime('%H:%M UTC')}. Link Muse to run full autonomous tool actions on every tick.",
                    json.dumps({"source": "scheduler", "routine_id": rid}),
                    ts,
                ),
            )
        c.execute(
            "UPDATE bots SET last_preview = ?, updated_at = ? WHERE id = ?",
            (f"Routine: {title[:70]}", ts, bot_id),
        )
    return {"ok": True, "routine_id": rid, "next_run_at": next_ts, "queued_inbox_id": queued_id}


def tick_due_routines(db: Database) -> int:
    now_ts = time.time()
    with db.tx(write=False) as c:
        due = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM routines WHERE active = 1 AND COALESCE(next_run_at, 0) > 0 AND next_run_at <= ?",
                (now_ts,),
            ).fetchall()
        ]
    for r in due:
        execute_routine(db, r)
    return len(due)
