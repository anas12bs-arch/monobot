"""Built-in interactive Monobot engine + optional OpenAI-compatible/Ollama LLM passthrough."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from .config import Settings
from .db import Database, new_id, now_iso
from .muse import enqueue_outbox
from . import web_browser, web_price


def _insert_message(
    db: Database,
    room_type: str,
    room_id: str,
    sender_role: str,
    sender_bot_id: str | None,
    kind: str,
    body: str,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mid = new_id("msg")
    ts = now_iso()
    meta_json = json.dumps(meta or {}, ensure_ascii=False)
    with db.tx(write=True) as c:
        c.execute(
            """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', NULL, ?)""",
            (mid, room_type, room_id, sender_role, sender_bot_id, kind, body, meta_json, ts),
        )
        preview = body.replace("\n", " ").strip()[:100]
        if room_type == "bot":
            c.execute(
                "UPDATE bots SET last_preview = ?, updated_at = ?, status = 'idle', status_text = '' WHERE id = ?",
                (preview, ts, room_id),
            )
        elif room_type == "team":
            c.execute(
                "UPDATE teams SET last_preview = ?, updated_at = ? WHERE id = ?",
                (preview, ts, room_id),
            )
    return {
        "id": mid,
        "room_type": room_type,
        "room_id": room_id,
        "sender_role": sender_role,
        "sender_bot_id": sender_bot_id,
        "kind": kind,
        "body": body,
        "meta": meta or {},
        "reactions": [],
        "created_at": ts,
    }


def _create_artifact(
    db: Database,
    room_type: str,
    room_id: str,
    bot_id: str | None,
    title: str,
    filename: str,
    content: str,
) -> dict[str, Any]:
    aid = new_id("art")
    ts = now_iso()
    with db.tx(write=True) as c:
        c.execute(
            """INSERT INTO artifacts (id, room_type, room_id, bot_id, title, filename, mime, content, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 'text/markdown', ?, ?)""",
            (aid, room_type, room_id, bot_id, title, filename, content, ts),
        )
    return {
        "id": aid,
        "title": title,
        "filename": filename,
        "mime": "text/markdown",
        "size": len(content.encode("utf-8")),
        "created_at": ts,
    }


def _call_optional_llm(settings: Settings, bot: dict[str, Any], history: list[dict[str, Any]], user_text: str) -> str | None:
    if not settings.llm_base_url or not settings.llm_model:
        return None
    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if settings.llm_api_key:
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    msgs = [
        {
            "role": "system",
            "content": (
                f"You are {bot['name']} ({bot['role']}). "
                f"{bot.get('instructions', '')}\n"
                f"Memory: {bot.get('memory', '')}\n"
                "Keep replies clear, concise, and actionable using clean Markdown."
            ),
        }
    ]
    for h in history[-10:]:
        if h["kind"] == "text" and h["body"]:
            msgs.append({"role": "user" if h["sender_role"] == "user" else "assistant", "content": h["body"]})
    msgs.append({"role": "user", "content": user_text})
    try:
        with httpx.Client(timeout=25.0) as client:
            r = client.post(url, headers=headers, json={"model": settings.llm_model, "messages": msgs})
            if r.status_code == 200:
                data = r.json()
                content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                if content:
                    return str(content).strip()
    except Exception:
        return None
    return None


def _ensure_dream_team(db: Database, coo_id: str) -> list[dict[str, Any]]:
    """Create the classic 3-bot Dream Team from the Grok Bot tutorial if not yet created."""
    ts = now_iso()
    specs = [
        (
            "bot_inbox",
            "Inbox & Admin",
            "Operations & Email",
            "#8b5cf6",
            "cloud",
            "Triages waiting emails, summarizes threads, and prepares draft replies for approval. Never sends without okay.",
            "Draft tone: short and clear.",
        ),
        (
            "bot_finance",
            "Nancy - CFO",
            "Money & Subscriptions",
            "#1fbf68",
            "hex",
            "Tracks recurring subscriptions, renewals, receipts, and budget alerts. Always asks before cancelling anything.",
            "Focus on duplicate or unused tools.",
        ),
        (
            "bot_social",
            "Bob - Social Media",
            "Social & Marketing",
            "#f2384b",
            "triangle",
            "Plans weekly content calendars, drafts posts and hooks, and prepares campaign briefs for approval.",
            "Tone: warm, direct, and helpful.",
        ),
    ]
    created = []
    with db.tx(write=True) as c:
        for i, (bid, name, role, color, shape, instr, mem) in enumerate(specs, start=1):
            exists = c.execute("SELECT id, name, color, shape FROM bots WHERE id = ?", (bid,)).fetchone()
            if exists:
                created.append(dict(exists))
                continue
            c.execute(
                """INSERT INTO bots
                   (id, section_id, name, role, description, instructions, memory,
                    color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                    position, status, status_text, source, last_preview, updated_at, created_at)
                   VALUES (?, 'sec_team', ?, ?, ?, ?, ?, ?, ?, 'bot', 0, 0, 1, 0, ?, 'idle', '', 'local', 'Ready to help', ?, ?)""",
                (bid, name, role, role, instr, mem, color, shape, i, ts, ts),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'text', ?, '{}', '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    bid,
                    bid,
                    f"Hi! I'm **{name}** ({role}). I'm ready for my first task whenever you approve.",
                    ts,
                ),
            )
            created.append({"id": bid, "name": name, "color": color, "shape": shape})

        # Also ensure a Dream Team group room exists
        team_exists = c.execute("SELECT id FROM teams WHERE id = 'team_dream'").fetchone()
        if not team_exists:
            member_ids = [coo_id, "bot_inbox", "bot_finance", "bot_social"]
            c.execute(
                """INSERT INTO teams
                   (id, section_id, name, description, member_ids, color, is_pinned, is_unread, is_archived, position, last_preview, updated_at, created_at)
                   VALUES ('team_dream', 'sec_projects', 'Dream Team', 'Cross-functional team room', ?, '#8b5cf6', 0, 1, 0, 0, 'Team ready', ?, ?)""",
                (json.dumps(member_ids), ts, ts),
            )
    return created


def process_user_message(
    db: Database,
    settings: Settings,
    room_type: str,
    room_id: str,
    text: str,
    source_mode: str = "auto",
) -> dict[str, Any]:
    """Handle a user message: route to Muse if connected, else run built-in/LLM engine."""
    muse_connected = db.get_setting("muse_connected", "false") == "true"

    if room_type == "bot":
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM bots WHERE id = ?", (room_id,)).fetchone()
            bot = dict(row) if row else None
        if not bot:
            return {"queued": False, "error": "Bot not found"}

        # If Muse is connected, enqueue to durable outbox AND don't fabricate a fake Muse reply
        if muse_connected and source_mode != "local":
            iid = enqueue_outbox(
                db,
                "bot",
                room_id,
                room_id,
                "message",
                {"text": text, "bot_name": bot["name"], "role": bot["role"]},
            )
            with db.tx(write=True) as c:
                c.execute(
                    "UPDATE bots SET status = 'working', status_text = 'Waiting for Muse...', updated_at = ? WHERE id = ?",
                    (now_iso(), room_id),
                )
            return {"queued": True, "inbox_id": iid, "engine": "muse"}

        # Try optional OpenAI-compatible/Ollama LLM if configured
        with db.tx(write=False) as c:
            hist = [
                dict(r)
                for r in c.execute(
                    "SELECT sender_role, kind, body FROM messages WHERE room_type = 'bot' AND room_id = ? ORDER BY created_at DESC LIMIT 12",
                    (room_id,),
                ).fetchall()
            ][::-1]
        llm_reply = _call_optional_llm(settings, bot, hist, text)
        if llm_reply:
            msg = _insert_message(db, "bot", room_id, "bot", room_id, "text", llm_reply, {"source": "llm"})
            return {"queued": False, "engine": "llm", "messages": [msg]}

        # Built-in smart local engine (gives full Grok Bot tutorial experience immediately)
        low = text.lower()
        generated: list[dict[str, Any]] = []

        # Auto-detect web URL browse / price check request
        url_match = re.search(r"https?://[^\s<>]+", text)
        if url_match and any(k in low for k in ("price", "precio", "cost", "cuanto", "buy", "comprar", "shop", "visit", "open", "browse", "entra", "mira", "youtube", "amazon")):
            try:
                cap = web_browser.capture_webpage(db, url_match.group(0), "bot", room_id)
                product = cap["product"]
                shot = cap["screenshot"]
                price_str = f"{product['price']} {product['currency']}".strip() if product["price"] else ""
                has_price = bool(product.get("price"))
                kind = "approval" if has_price else "web_capture"
                body_txt = (
                    f"Found **{product['title']}** ({price_str}). Do you want to approve buying this via your Muse Vault?"
                    if has_price
                    else f"Visited **{product['title']}** ({product['site_name']})."
                )
                msg = _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    kind,
                    body_txt,
                    {
                        "product": product,
                        "screenshot": shot,
                        "decision": "pending" if has_price else "",
                        "decided_at": "",
                        "vault_note": "Monobot never stores credit cards. Real payments run exclusively inside Muse Vault after your approval.",
                    },
                )
                return {"queued": False, "engine": "local_tool", "messages": [msg]}
            except Exception as exc:
                msg = _insert_message(db, "bot", room_id, "bot", room_id, "text", f"Could not inspect that URL: {exc}")
                return {"queued": False, "engine": "local_tool", "messages": [msg]}

        # Auto-spawn temporary subagent when requested
        if any(k in low for k in ("spawn subagent", "spawn a subagent", "lanza un subagente", "subagente temporal", "temporary subagent")):
            sid = new_id("sub")
            ts = now_iso()
            sub_name = "Temp Worker"
            task_txt = text[:200]
            with db.tx(write=True) as c:
                pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
                c.execute(
                    """INSERT INTO bots
                       (id, section_id, name, role, description, instructions, memory,
                        color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                        position, status, status_text, source, last_preview, updated_at, created_at, parent_id, ephemeral)
                       VALUES (?, ?, ?, 'Temporary Subagent', ?, ?, '', '#14b3a5', 'drop', 'subagent', 0, 0, 0, 0, ?, 'done', 'Completed', 'local', ?, ?, ?, ?, 1)""",
                    (sid, bot.get("section_id") or "sec_team", sub_name, task_txt, task_txt, pos, f"Task: {task_txt[:60]}", ts, ts, room_id),
                )
            msg = _insert_message(
                db,
                "bot",
                room_id,
                "bot",
                room_id,
                "subagent",
                task_txt,
                {
                    "subagent_id": sid,
                    "name": sub_name,
                    "task": task_txt,
                    "status": "done",
                    "output": f"Completed scoped task under {bot['name']}. Click Promote to keep it permanently in your sidebar.",
                    "color": "#14b3a5",
                    "shape": "drop",
                },
            )
            return {"queued": False, "engine": "local_tool", "messages": [msg]}

        if any(k in low for k in ("morning news", "news brief", "topics")):
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "choice",
                    "Happy to. Which topics should I cover?",
                    {
                        "question": "Happy to. Which topics should I cover?",
                        "multi": True,
                        "allow_custom": True,
                        "answered": False,
                        "selected": [],
                        "custom_text": "",
                        "options": [
                            {"key": "A", "label": "Tech and AI"},
                            {"key": "B", "label": "Business and markets"},
                            {"key": "C", "label": "World news"},
                            {"key": "D", "label": "Local news"},
                            {"key": "E", "label": "Sports"},
                            {"key": "F", "label": "Science and health"},
                        ],
                    },
                )
            )
            return {"queued": False, "engine": "local", "messages": generated}

        if any(k in low for k in ("dream team", "3 specialist", "build a team", "create bots", "equipo")):
            team = _ensure_dream_team(db, room_id if bot["kind"] == "coo" else "bot_chief")
            handoff_links = [{"id": b["id"], "name": b["name"], "color": b["color"]} for b in team]
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "text",
                    "I've created your **Dream Team** — three specialist bots, each with its own chat, plus a shared **Dream Team** room.\n\nNone of them will send, post, or cancel anything without your okay. Click any bot below to open its chat:",
                    {"handoffs": handoff_links},
                )
            )
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "activity",
                    "Created Dream Team · Inbox & Admin, Nancy - CFO, Bob - Social Media",
                    {"icon": "team", "handoffs": handoff_links},
                )
            )
            return {"queued": False, "engine": "local", "messages": generated}

        if any(k in low for k in ("connect muse", "ssh server", "tomorrow's plans", "calendar", "gmail", "connect")):
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "text",
                    "Sure — let's check your connections first. Open any connector below to link Muse, apps, or your SSH servers:",
                )
            )
            for cid in ("muse", "gmail", "gcal", "ssh"):
                with db.tx(write=False) as c:
                    crow = c.execute("SELECT * FROM connectors WHERE id = ?", (cid,)).fetchone()
                    cdata = dict(crow) if crow else None
                if cdata:
                    generated.append(
                        _insert_message(
                            db,
                            "bot",
                            room_id,
                            "bot",
                            room_id,
                            "connector",
                            cdata["description"],
                            {
                                "connector_id": cdata["id"],
                                "name": cdata["name"],
                                "provider": cdata["provider"],
                                "status": cdata["status"],
                                "account_label": cdata["account_label"],
                                "disclaimer": "Monobot always asks before making changes. Disconnect at any time.",
                            },
                        )
                    )
            return {"queued": False, "engine": "local", "messages": generated}

        if any(k in low for k in ("brief", "draft", "report", "markdown", "file", "plan", "summary")):
            title = "Weekly Action Plan" if "plan" in low else "Monobot Brief"
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            filename = f"{slug}.md"
            md_content = (
                f"# {title}\n\n"
                f"**Prepared by:** {bot['name']} ({bot['role']})\n\n"
                f"## Request\n{text}\n\n"
                "## Recommended Next Steps\n"
                "1. Review and confirm priorities in this chat.\n"
                "2. Connect **Muse** (bottom-left Apps → Muse) for autonomous reasoning & scheduled runs.\n"
                "3. Add any VPS under **SSH Servers** to check uptime, CPU, RAM, and disk from your phone.\n\n"
                "> Saved locally in Monobot. Nothing was sent externally.\n"
            )
            art = _create_artifact(db, "bot", room_id, room_id, title, filename, md_content)
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "artifact",
                    f"I drafted **{title}** and saved it as `{filename}`. Click the file below to preview, copy, or download it.",
                    {"artifact": art},
                )
            )
            return {"queued": False, "engine": "local", "messages": generated}

        if any(k in low for k in ("routine", "every morning", "daily", "schedule", "remind")):
            rid = new_id("rtn")
            ts = now_iso()
            title = text[:60].strip().capitalize()
            with db.tx(write=True) as c:
                c.execute(
                    """INSERT INTO routines (id, bot_id, title, prompt, schedule_time, days, timezone, active, native_id, source, created_at, updated_at)
                       VALUES (?, ?, ?, ?, '09:00', 'daily', 'Europe/Madrid', 1, '', 'local', ?, ?)""",
                    (rid, room_id, title, text, ts, ts),
                )
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "activity",
                    f"Created routine · {title} (09:00 daily)",
                    {"icon": "routine", "routine_id": rid},
                )
            )
            generated.append(
                _insert_message(
                    db,
                    "bot",
                    room_id,
                    "bot",
                    room_id,
                    "text",
                    f"All set! I saved **{title}** as a daily routine at **09:00**. Connect **Muse** whenever you want Muse to run scheduled routines autonomously.",
                )
            )
            return {"queued": False, "engine": "local", "messages": generated}

        # Default helpful response
        reply_text = (
            f"Got it — I logged: *\"{text[:200]}\"*.\n\n"
            "Right now Monobot is running in **instant local mode** (no external account required). Try asking me to:\n"
            "- **\"Build a Dream Team\"** to spin up 3 specialist bots + a group room\n"
            "- **\"Draft a markdown plan\"** to create an interactive document card\n"
            "- **\"Connect Muse or an SSH server\"** to link your accounts & VPS\n"
            "- **\"Schedule a daily routine\"** to add a recurring check-in"
        )
        msg = _insert_message(db, "bot", room_id, "bot", room_id, "text", reply_text, {"source": "local"})
        return {"queued": False, "engine": "local", "messages": [msg]}

    # Team room
    with db.tx(write=False) as c:
        trow = c.execute("SELECT * FROM teams WHERE id = ?", (room_id,)).fetchone()
        team = dict(trow) if trow else None
    if not team:
        return {"queued": False, "error": "Team not found"}
    member_ids = json.loads(team.get("member_ids") or "[]")

    if muse_connected and source_mode != "local":
        iid = enqueue_outbox(
            db,
            "team",
            room_id,
            member_ids[0] if member_ids else "bot_chief",
            "team",
            {"text": text, "team_name": team["name"], "member_ids": member_ids},
        )
        return {"queued": True, "inbox_id": iid, "engine": "muse"}

    generated = []
    for bid in member_ids[:3]:
        with db.tx(write=False) as c:
            brow = c.execute("SELECT * FROM bots WHERE id = ?", (bid,)).fetchone()
            bot = dict(brow) if brow else None
        if not bot:
            continue
        generated.append(
            _insert_message(
                db,
                "team",
                room_id,
                "bot",
                bid,
                "text",
                f"**{bot['role']} perspective:** Noted *\"{text[:120]}\"*. Ready to draft my slice or hand off when you connect Muse for full team turns.",
                {"source": "local"},
            )
        )
    return {"queued": False, "engine": "local", "messages": generated}
