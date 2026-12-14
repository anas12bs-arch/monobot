"""FastAPI server for Monobot — Grok Bot visual parity, Muse connector, SSH manager, zero-account PWA."""

import asyncio
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any, Literal
from urllib.parse import quote, urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import __version__, connectors_exec, engine, marketplace, oauth_hub, push_notify, qr, scheduler, ssh_manager, web_browser, web_price
from .config import DOCS_DIR, PUBLIC_DIR, Settings, load_settings
from .db import Database, ensure_secret_file, hash_password, new_id, now_iso, parse_bot_permissions, sha256, verify_password
from .muse import build_muse_prompt, check_muse_asleep, create_muse_router, enqueue_outbox, recover_stale_inbox
from .realtime import signal_bus
from .tunnel import QuickTunnel, detect_tunnel_tools, get_lan_ip

COOKIE_NAME = "monobot_session"


def _is_https(req: Request) -> bool:
    proto = (req.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return req.url.scheme == "https" or proto == "https"


def _origin_allowed(origin: str | None, req: Request, settings: Settings) -> bool:
    if not origin:
        return True
    parsed = urlparse(origin)
    host = (parsed.hostname or "").lower()
    req_host = (req.headers.get("host") or "").split(":")[0].lower()
    if host and req_host and host == req_host:
        return True
    if host in ("localhost", "127.0.0.1", get_lan_ip().lower()):
        return True
    if host.endswith(".trycloudflare.com") or host.endswith(".lhr.life") or host.endswith(".ts.net") or host.endswith(".pinggy-free.link") or host.endswith(".pinggy.net"):
        return True
    norm = origin.rstrip("/")
    allowed = set(settings.extra_origins)
    if settings.public_url:
        allowed.add(settings.public_url.rstrip("/"))
    if settings.tunnel_url:
        allowed.add(settings.tunnel_url.rstrip("/"))
    return norm in allowed


def create_app(settings: Settings | None = None, tunnel: QuickTunnel | None = None) -> FastAPI:
    cfg = settings or load_settings()
    cfg.ensure_dirs()
    db = Database(cfg.db_path)
    db.set_on_commit(signal_bus.notify)
    owner_key = ensure_secret_file(cfg.owner_key_path, 24)
    muse_key = ensure_secret_file(cfg.muse_key_path, 28)
    quick_tunnel = tunnel or QuickTunnel(cfg.port)

    # Allow headless cloud deploys to pre-seed a simple password via MONOBOT_PASSWORD
    if cfg.password and not db.get_setting("owner_password_hash", ""):
        db.set_setting("owner_password_hash", hash_password(cfg.password))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        signal_bus.attach()
        async def recovery_loop() -> None:
            while True:
                await asyncio.sleep(20)
                try:
                    recover_stale_inbox(db)
                    check_muse_asleep(db, cfg.data_dir)
                except Exception:
                    pass

        async def scheduler_loop() -> None:
            while True:
                await asyncio.sleep(30)
                try:
                    scheduler.tick_due_routines(db)
                except Exception:
                    pass

        task = asyncio.create_task(recovery_loop())
        sched_task = asyncio.create_task(scheduler_loop())
        try:
            yield
        finally:
            task.cancel()
            sched_task.cancel()
            signal_bus.detach()
            try:
                await asyncio.gather(task, sched_task, return_exceptions=True)
            except asyncio.CancelledError:
                pass

    app = FastAPI(title="Monobot", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.settings = cfg
    app.state.db = db
    app.state.owner_key = owner_key
    app.state.muse_key = muse_key
    app.state.tunnel = quick_tunnel

    def check_owner_key(candidate: str) -> bool:
        return len(candidate) >= 16 and secrets.compare_digest(sha256(candidate), sha256(owner_key))

    def check_muse_key(candidate: str) -> bool:
        current = getattr(app.state, "muse_key", muse_key)
        return len(candidate) >= 16 and secrets.compare_digest(sha256(candidate), sha256(current))

    def valid_session(token: str) -> bool:
        if not token:
            return False
        with db.tx(write=False) as c:
            row = c.execute(
                "SELECT 1 FROM sessions WHERE token_hash = ? AND expires > ?",
                (sha256(token), time.time()),
            ).fetchone()
            return bool(row)

    def is_authenticated(req: Request) -> bool:
        if valid_session(req.cookies.get(COOKIE_NAME, "")):
            return True
        auth_header = req.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            return check_owner_key(auth_header[7:].strip())
        return False

    PUBLIC_API_PATHS = {
        "/api/health",
        "/api/auth/status",
        "/api/auth/setup",
        "/api/login",
        "/api/signal",
        "/api/signal/wait",
    }

    @app.middleware("http")
    async def security_middleware(req: Request, call_next: Any) -> Response:
        path = req.url.path
        if path.startswith("/api/"):
            if req.method in ("POST", "PUT", "PATCH", "DELETE"):
                if not _origin_allowed(req.headers.get("origin"), req, cfg):
                    return JSONResponse({"error": "Origin not allowed"}, status_code=403)
            if path.startswith("/api/muse/") or path.startswith("/api/hooks/"):
                # Checked inside muse router (X-API-Key) or hook receiver (X-Webhook-Secret)
                pass
            elif path not in PUBLIC_API_PATHS and not is_authenticated(req):
                return JSONResponse({"error": "Authentication required"}, status_code=401)
        res = await call_next(req)
        if path.startswith("/api/"):
            res.headers["Cache-Control"] = "no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Referrer-Policy"] = "no-referrer"
        return res

    # Register Muse connector router
    app.include_router(create_muse_router(db, cfg, check_muse_key))

    # --- Pydantic Schemas ---
    class LoginIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        key: str = Field(min_length=1, max_length=512)

    class BotCreate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(min_length=1, max_length=80)
        role: str = Field(default="Specialist", max_length=80)
        goal: str = Field(default="", max_length=600)
        section_id: str | None = "sec_team"
        description: str = Field(default="", max_length=400)
        instructions: str = Field(default="", max_length=4000)
        memory: str = Field(default="", max_length=4000)
        color: str = Field(default="#8b5cf6", pattern=r"^#[0-9a-fA-F]{6}$")
        shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] = "cloud"
        is_pinned: bool = False

    class BotUpdate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str | None = Field(default=None, min_length=1, max_length=80)
        role: str | None = Field(default=None, max_length=80)
        goal: str | None = Field(default=None, max_length=600)
        section_id: str | None = None
        description: str | None = Field(default=None, max_length=400)
        instructions: str | None = Field(default=None, max_length=4000)
        memory: str | None = Field(default=None, max_length=4000)
        color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
        shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] | None = None
        is_pinned: bool | None = None
        is_unread: bool | None = None
        is_archived: bool | None = None
        permissions: dict[str, str | bool] | None = None

    class SectionCreate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(min_length=1, max_length=60)

    class SectionUpdate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str | None = Field(default=None, min_length=1, max_length=60)
        collapsed: bool | None = None

    class TeamCreate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(min_length=1, max_length=80)
        description: str = Field(default="", max_length=300)
        member_ids: list[str] = Field(min_length=1, max_length=12)
        section_id: str | None = "sec_projects"
        color: str = Field(default="#8b5cf6", pattern=r"^#[0-9a-fA-F]{6}$")

    class MessageIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        text: str = Field(default="", max_length=20000)
        mode: Literal["auto", "local", "muse"] = "auto"
        reply_to: str | None = None
        attachment_ids: list[str] = Field(default_factory=list, max_length=6)

    class ChoiceSubmit(BaseModel):
        model_config = ConfigDict(extra="forbid")
        selected: list[str] = Field(default_factory=list, max_length=20)
        custom_text: str = Field(default="", max_length=1000)

    class ReactIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        emoji: str = Field(min_length=1, max_length=12)

    class RoutineCreate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        bot_id: str
        title: str = Field(min_length=1, max_length=140)
        prompt: str = Field(default="", max_length=2000)
        schedule_time: str = Field(default="09:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
        days: Literal["daily", "weekdays"] = "daily"
        interval_type: Literal["hourly", "every_2h", "every_4h", "every_6h", "daily", "weekdays", "weekly"] = "daily"
        notify_only_on_change: bool = True

    class SubagentCreateIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(default="Temp Worker", min_length=1, max_length=80)
        task: str = Field(min_length=1, max_length=400)
        mode: Literal["general", "explore", "plan"] = "general"
        color: str = Field(default="#14b3a5", pattern=r"^#[0-9a-fA-F]{6}$")
        shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] = "drop"

    class ConnectorPolicyIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        policy: Literal["allow", "ask", "block"]

    class ConnectorTokenIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        token: str = Field(min_length=6, max_length=500)
        account: str = Field(default="", max_length=200)

    class OAuthHubConfigIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        api_key: str = Field(min_length=8, max_length=300)

    class CustomConnectorIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(min_length=1, max_length=80)
        kind: Literal["mcp", "api", "webhook"] = "mcp"
        url: str = Field(min_length=10, max_length=600)
        auth_header: str = Field(default="", max_length=400)
        description: str = Field(default="", max_length=300)
        policy: Literal["allow", "ask", "block"] = "ask"

    class ChangePasswordIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        current_password: str = Field(default="", max_length=256)
        new_password: str = Field(min_length=6, max_length=256)

    class RoutineUpdate(BaseModel):
        model_config = ConfigDict(extra="forbid")
        active: bool

    class PushSubscribeIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        endpoint: str = Field(min_length=12, max_length=1000)
        keys: dict[str, str]
        device: str = Field(default="", max_length=120)

    class PushUnsubscribeIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        endpoint: str = Field(min_length=12, max_length=1000)

    class SSHCreate(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        alias: str = Field(min_length=1, max_length=60)
        host: str = Field(min_length=1, max_length=253)
        username: str = Field(min_length=1, max_length=64)
        port: int = Field(default=22, ge=1, le=65535)
        key_path: str = Field(default="", max_length=300)
        notes: str = Field(default="", max_length=300)

    class SSHCmd(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        command: str = Field(min_length=1, max_length=2000)

    class SettingsUpdate(BaseModel):
        model_config = ConfigDict(extra="forbid")
        theme: Literal["light", "dark", "system"] | None = None
        language: Literal["en", "es"] | None = None
        workspace_name: str | None = Field(default=None, min_length=1, max_length=60)
        onboarding_completed: bool | None = None
        autonomy_mode: Literal["ask", "auto", "delegate"] | None = None
        chat_permission_mode: Literal["ask", "allow"] | None = None
        max_team_turns: int | None = Field(default=None, ge=2, le=20)
        quiet_hours_enabled: bool | None = None
        quiet_start: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
        quiet_end: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
        workspace_memory: str | None = Field(default=None, max_length=8000)

    class WebhookCreateIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(min_length=1, max_length=80)
        bot_id: str = Field(default="bot_chief", max_length=80)

    class SetupPasswordIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        password: str = Field(min_length=6, max_length=256)

    class MarketplacePreviewIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        url: str = Field(default="", max_length=1024)
        text: str = Field(default="", max_length=8000)

    class MarketplaceImportIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        name: str = Field(min_length=1, max_length=80)
        role: str = Field(default="Specialist", max_length=80)
        goal: str = Field(default="", max_length=600)
        description: str = Field(default="", max_length=500)
        instructions: str = Field(default="", max_length=4000)
        color: str = Field(default="#8b5cf6", pattern=r"^#[0-9a-fA-F]{6}$")
        shape: Literal["circle", "drop", "cloud", "square", "triangle", "flower", "pill", "hex"] = "cloud"
        section_id: str | None = "sec_team"

    class EmailDraftIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        to: str = Field(default="", max_length=200)
        subject: str = Field(min_length=1, max_length=200)
        body: str = Field(min_length=1, max_length=10000)
        bot_id: str = Field(default="bot_chief")

    class WebPriceIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        url: str = Field(min_length=8, max_length=1024)
        bot_id: str = Field(default="bot_chief")

    class ApproveIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        decision: Literal["approved", "declined"]

    class ApproveBotProposalIn(BaseModel):
        model_config = ConfigDict(extra="forbid")
        decision: Literal["approved", "declined"]
        permissions: dict[str, str | bool] | None = None

    class EmailDraftEditIn(BaseModel):
        model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
        to: str = Field(min_length=3, max_length=320)
        subject: str = Field(min_length=1, max_length=200)
        body: str = Field(min_length=1, max_length=20000)

    def _friendly_device(req: Request, fallback: str) -> str:
        ua = req.headers.get("user-agent", "")
        if not ua or "python" in ua.lower() or "httpx" in ua.lower() or "curl" in ua.lower():
            return "API / CLI" if fallback == "owner" else fallback
        os_name = (
            "iPhone" if "iPhone" in ua else
            "iPad" if "iPad" in ua else
            "Android" if "Android" in ua else
            "Mac" if "Macintosh" in ua else
            "Windows" if "Windows" in ua else
            "Linux" if "Linux" in ua else "Browser"
        )
        br = (
            "Chrome" if ("Chrome" in ua and "Edg" not in ua) else
            "Edge" if "Edg" in ua else
            "Firefox" if "Firefox" in ua else
            "Safari" if "Safari" in ua else "Web"
        )
        return f"{os_name} · {br}"

    # --- Health & Auth ---
    def _issue_session(req: Request, res: Response, device: str) -> None:
        token = secrets.token_urlsafe(36)
        ts = now_iso()
        label = _friendly_device(req, device) if device == "owner" else device
        with db.tx(write=True) as c:
            c.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
            c.execute(
                "INSERT INTO sessions (token_hash, expires, device, created_at) VALUES (?, ?, ?, ?)",
                (sha256(token), time.time() + cfg.session_ttl_seconds, label, ts),
            )
            c.execute(
                """DELETE FROM sessions WHERE token_hash NOT IN (
                       SELECT token_hash FROM sessions ORDER BY created_at DESC LIMIT 8
                   )"""
            )
        res.set_cookie(
            COOKIE_NAME,
            token,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(req),
            max_age=cfg.session_ttl_seconds,
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "app": "monobot", "version": __version__, "time": now_iso()}

    @app.get("/api/auth/status")
    def auth_status(req: Request) -> dict[str, Any]:
        has_pw = bool(db.get_setting("owner_password_hash", ""))
        return {"authenticated": is_authenticated(req), "setup_required": not has_pw, "version": __version__}

    @app.post("/api/auth/setup")
    def auth_setup(req: Request, data: SetupPasswordIn, res: Response) -> dict[str, Any]:
        if db.get_setting("owner_password_hash", ""):
            raise HTTPException(409, "Password is already configured. Please sign in.")
        db.set_setting("owner_password_hash", hash_password(data.password))
        _issue_session(req, res, "owner")
        return {"ok": True, "device": "owner"}

    @app.post("/api/login")
    def login(req: Request, data: LoginIn, res: Response) -> dict[str, Any]:
        raw = data.key.strip()
        stored_pw = db.get_setting("owner_password_hash", "")
        ok = False
        device = "owner"
        if stored_pw and verify_password(raw, stored_pw):
            ok = True
        elif check_owner_key(raw):
            ok = True
        else:
            code = raw.upper().replace(" ", "").replace("-", "")
            if len(code) == 6:
                with db.tx(write=True) as c:
                    cur = c.execute(
                        "DELETE FROM pairing WHERE code_hash = ? AND expires > ?",
                        (sha256(code), time.time()),
                    )
                    if cur.rowcount:
                        ok = True
                        device = "mobile"
        if not ok:
            raise HTTPException(401, "Invalid password, owner key, or expired pairing code")

        _issue_session(req, res, device)
        return {"ok": True, "device": device}

    @app.post("/api/logout")
    def logout(req: Request, res: Response) -> dict[str, Any]:
        token = req.cookies.get(COOKIE_NAME, "")
        if token:
            with db.tx(write=True) as c:
                c.execute("DELETE FROM sessions WHERE token_hash = ?", (sha256(token),))
        res.delete_cookie(COOKIE_NAME, path="/")
        return {"ok": True}

    @app.post("/api/pair")
    def create_pairing_code(req: Request) -> dict[str, Any]:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        expires = time.time() + cfg.pairing_ttl_seconds
        with db.tx(write=True) as c:
            c.execute("DELETE FROM pairing")
            c.execute(
                "INSERT INTO pairing (code_hash, expires, created_at) VALUES (?, ?, ?)",
                (sha256(code), expires, now_iso()),
            )
        lan_url = f"http://{get_lan_ip()}:{cfg.port}"
        public_url = cfg.tunnel_url or cfg.public_url or str(req.base_url).rstrip("/")
        pair_url = f"{(cfg.tunnel_url or cfg.public_url or lan_url).rstrip('/')}/?pair={code}"
        return {
            "code": code,
            "expires_in": cfg.pairing_ttl_seconds,
            "lan_url": lan_url,
            "public_url": public_url,
            "pair_url": pair_url,
            "qr_svg": qr.render_qr_svg(pair_url, size_px=184),
        }

    @app.get("/api/auth/sessions")
    def list_sessions(req: Request) -> dict[str, Any]:
        cur_hash = sha256(req.cookies.get(COOKIE_NAME, "")) if req.cookies.get(COOKIE_NAME) else ""
        with db.tx(write=False) as c:
            rows = c.execute(
                "SELECT token_hash, device, created_at, expires FROM sessions WHERE expires > ? ORDER BY created_at DESC",
                (time.time(),),
            ).fetchall()
        return {
            "sessions": [
                {
                    "id": r["token_hash"][:16],
                    "device": r["device"],
                    "created_at": r["created_at"],
                    "expires": r["expires"],
                    "is_current": r["token_hash"] == cur_hash,
                }
                for r in rows
            ]
        }

    @app.post("/api/auth/sessions/revoke-others")
    def revoke_other_sessions(req: Request) -> dict[str, Any]:
        cur_hash = sha256(req.cookies.get(COOKIE_NAME, "")) if req.cookies.get(COOKIE_NAME) else ""
        with db.tx(write=True) as c:
            if cur_hash:
                cur = c.execute("DELETE FROM sessions WHERE token_hash != ?", (cur_hash,))
            else:
                cur = c.execute("DELETE FROM sessions")
        return {"ok": True, "revoked": cur.rowcount}

    @app.delete("/api/auth/sessions/{session_id}")
    def revoke_session(session_id: str) -> dict[str, Any]:
        if len(session_id) < 8:
            raise HTTPException(422, "Invalid session id")
        with db.tx(write=True) as c:
            c.execute("DELETE FROM sessions WHERE substr(token_hash, 1, 16) = ?", (session_id[:16],))
        return {"ok": True}

    @app.post("/api/auth/password")
    def change_password(data: ChangePasswordIn) -> dict[str, Any]:
        stored = db.get_setting("owner_password_hash", "")
        if stored and not verify_password(data.current_password, stored) and not check_owner_key(data.current_password):
            raise HTTPException(401, "Current password is incorrect")
        db.set_setting("owner_password_hash", hash_password(data.new_password))
        return {"ok": True}

    def _all_connector_ids(c: Any) -> list[str]:
        rows1 = [r["id"] for r in c.execute("SELECT id FROM connectors WHERE id != 'muse' ORDER BY rowid").fetchall()]
        rows2 = [r["id"] for r in c.execute("SELECT id FROM custom_connectors ORDER BY created_at DESC").fetchall()]
        return rows1 + rows2

    # --- Full Workspace Bootstrap ---
    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        with db.tx(write=False) as c:
            sections = [dict(r) for r in c.execute("SELECT * FROM sections ORDER BY position, created_at").fetchall()]
            all_cids = _all_connector_ids(c)
            bots = []
            for r in c.execute("SELECT * FROM bots WHERE is_archived = 0 ORDER BY is_pinned DESC, position, created_at").fetchall():
                bd = dict(r)
                bd["permissions"] = parse_bot_permissions(bd.get("permissions"), connector_ids=all_cids, is_chief=(bd["id"] == "bot_chief"))
                bots.append(bd)
            teams = []
            for r in c.execute("SELECT * FROM teams WHERE is_archived = 0 ORDER BY is_pinned DESC, position, created_at").fetchall():
                d = dict(r)
                d["member_ids"] = json.loads(d.get("member_ids") or "[]")
                teams.append(d)
            direct_status = connectors_exec.get_direct_status(cfg.data_dir)
            connectors = []
            for r in c.execute("SELECT * FROM connectors ORDER BY rowid").fetchall():
                cd = dict(r)
                dst = direct_status.get(cd["id"], {})
                cd["direct_configured"] = bool(dst.get("configured"))
                cd["direct_account"] = dst.get("account", "")
                cd["direct_hint"] = dst.get("hint", "")
                connectors.append(cd)
            custom_connectors = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "kind": r["kind"],
                    "url": r["url"],
                    "has_auth": bool(r["auth_header"]),
                    "description": r["description"],
                    "policy": r["policy"],
                    "created_at": r["created_at"],
                }
                for r in c.execute("SELECT * FROM custom_connectors ORDER BY created_at DESC").fetchall()
            ]
            routines = [dict(r) for r in c.execute("SELECT * FROM routines ORDER BY created_at DESC").fetchall()]
            artifacts = [
                {
                    "id": r["id"],
                    "room_type": r["room_type"],
                    "room_id": r["room_id"],
                    "bot_id": r["bot_id"],
                    "title": r["title"],
                    "filename": r["filename"],
                    "mime": r["mime"],
                    "size": len((r["content"] or "").encode("utf-8")),
                    "created_at": r["created_at"],
                }
                for r in c.execute("SELECT id, room_type, room_id, bot_id, title, filename, mime, content, created_at FROM artifacts ORDER BY created_at DESC LIMIT 50").fetchall()
            ]
            attachments_list = [
                dict(r)
                for r in c.execute(
                    "SELECT id, room_type, room_id, message_id, filename, mime, size, created_at FROM attachments ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
            ]
            webhooks = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "bot_id": r["bot_id"],
                    "secret_preview": r["secret_preview"],
                    "active": r["active"],
                    "last_triggered_at": r["last_triggered_at"],
                    "trigger_count": r["trigger_count"],
                    "created_at": r["created_at"],
                }
                for r in c.execute("SELECT * FROM webhooks ORDER BY created_at DESC").fetchall()
            ]
            settings_map = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings").fetchall()}
            pending_count = c.execute("SELECT COUNT(*) FROM inbox WHERE acked_at IS NULL").fetchone()[0]
            version = c.execute("SELECT n FROM version WHERE id = 1").fetchone()[0]

        last_poll = float(settings_map.get("muse_last_poll") or "0")
        poll_age = int(time.time() - last_poll) if last_poll > 0 else None
        try:
            muse_usage = json.loads(settings_map.get("muse_usage") or "{}")
        except json.JSONDecodeError:
            muse_usage = {}
        return {
            "version": version,
            "sections": sections,
            "bots": bots,
            "teams": teams,
            "connectors": connectors,
            "custom_connectors": custom_connectors,
            "oauth_hub": oauth_hub.get_hub_status(cfg.data_dir),
            "webhooks": webhooks,
            "routines": routines,
            "artifacts": artifacts,
            "attachments": attachments_list,
            "ssh_servers": ssh_manager.list_servers(db),
            "settings": {
                "theme": settings_map.get("theme", "light"),
                "language": settings_map.get("language", "en"),
                "workspace_name": settings_map.get("workspace_name", "Monobot"),
                "onboarding_completed": settings_map.get("onboarding_completed", "false") == "true",
                "autonomy_mode": settings_map.get("autonomy_mode", "ask"),
                "chat_permission_mode": settings_map.get("chat_permission_mode", "ask") or "ask",
                "max_team_turns": int(settings_map.get("max_team_turns", "8") or "8"),
                "quiet_hours_enabled": settings_map.get("quiet_hours_enabled", "false") == "true",
                "quiet_start": settings_map.get("quiet_start", "23:00") or "23:00",
                "quiet_end": settings_map.get("quiet_end", "07:30") or "07:30",
                "workspace_memory": settings_map.get("workspace_memory", ""),
            },
            "muse": {
                "connected": settings_map.get("muse_connected") == "true",
                "last_seen": settings_map.get("muse_last_seen", ""),
                "poll_age_seconds": poll_age,
                "pending_count": pending_count,
                "avg_claim_ms": int(float(settings_map.get("muse_avg_claim_ms") or "0")),
                "avg_reply_ms": int(float(settings_map.get("muse_avg_reply_ms") or "0")),
                "usage": muse_usage,
            },
            "network": {
                "lan_url": f"http://{get_lan_ip()}:{cfg.port}",
                "public_url": cfg.tunnel_url or cfg.public_url or "",
                "tunnel_provider": quick_tunnel.provider,
                "tools": detect_tunnel_tools(),
                "llm_configured": bool(cfg.llm_base_url and cfg.llm_model),
            },
        }

    # --- SSE Live Updates (instant SignalBus wakeup) ---
    @app.get("/api/stream")
    async def sse_stream(req: Request) -> StreamingResponse:
        async def event_gen():
            last_ver = -1
            last_beat = 0.0
            while True:
                if await req.is_disconnected():
                    break
                ver = db.get_version()
                now_t = time.monotonic()
                if ver != last_ver:
                    last_ver = ver
                    yield f"event: update\ndata: {json.dumps({'version': ver})}\n\n"
                    last_beat = now_t
                elif now_t - last_beat >= 5.0:
                    last_beat = now_t
                    yield f"event: ping\ndata: {json.dumps({'t': int(time.time())})}\n\n"
                await signal_bus.wait(5.0)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # --- Settings ---
    @app.patch("/api/settings")
    def update_settings(data: SettingsUpdate) -> dict[str, Any]:
        updates = data.model_dump(exclude_none=True)
        for k, v in updates.items():
            db.set_setting(k, str(v).lower() if isinstance(v, bool) else str(v))
        return {"ok": True, "updated": updates}

    # --- Grok Bot Marketplace Importer ---
    @app.get("/api/marketplace/templates")
    def marketplace_templates(live: bool = False) -> dict[str, Any]:
        live_items = marketplace.get_live_directory() if live else []
        return {"curated": marketplace.CURATED_TEMPLATES, "live": live_items}

    @app.post("/api/marketplace/preview")
    def marketplace_preview(data: MarketplacePreviewIn) -> dict[str, Any]:
        return marketplace.preview_template(url=data.url, text=data.text)

    @app.post("/api/marketplace/import")
    def marketplace_import(data: MarketplaceImportIn) -> dict[str, Any]:
        bid = new_id("bot")
        ts = now_iso()
        with db.tx(write=True) as c:
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
            c.execute(
                """INSERT INTO bots
                   (id, section_id, name, role, goal, description, instructions, memory,
                    color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                    position, status, status_text, source, last_preview, updated_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, 'bot', 0, 0, 0, 0, ?, 'idle', '', 'marketplace', ?, ?, ?)""",
                (
                    bid,
                    data.section_id or "sec_team",
                    data.name,
                    data.role,
                    data.goal,
                    data.description,
                    data.instructions,
                    data.color,
                    data.shape,
                    pos,
                    f"Imported · {data.role}",
                    ts,
                    ts,
                ),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'text', ?, '{}', '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    bid,
                    bid,
                    f"Hi! I'm **{data.name}** ({data.role}), imported from the Marketplace template. {data.description}\n\nWhat should I work on first?",
                    ts,
                ),
            )
        if db.get_setting("muse_connected", "false") == "true":
            enqueue_outbox(
                db,
                "bot",
                bid,
                bid,
                "sync_bot",
                {"name": data.name, "role": data.role, "instructions": data.instructions},
            )
        return {"ok": True, "id": bid, "name": data.name, "color": data.color, "shape": data.shape}

    # --- Email Draft (.eml) creator (never auto-sends) ---
    @app.post("/api/drafts/email")
    def create_email_draft(data: EmailDraftIn) -> dict[str, Any]:
        aid = new_id("art")
        mid = new_id("msg")
        ts = now_iso()
        slug = re.sub(r"[^a-z0-9]+", "-", data.subject.lower()).strip("-")[:40] or "draft"
        filename = f"{slug}.eml"
        eml = (
            f"To: {data.to or 'recipient@example.com'}\r\n"
            f"Subject: {data.subject}\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n"
            f"X-Drafted-By: Monobot\r\n\r\n"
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
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO artifacts (id, room_type, room_id, bot_id, title, filename, mime, content, created_at)
                   VALUES (?, 'bot', ?, ?, ?, ?, 'message/rfc822', ?, ?)""",
                (aid, data.bot_id, data.bot_id, art_meta["title"], filename, eml, ts),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'email_approval', ?, ?, '[]', NULL, ?)""",
                (
                    mid,
                    data.bot_id,
                    data.bot_id,
                    f"Prepared email draft **{data.subject}** for **{data.to or 'recipient@example.com'}**. Review, edit, or send below.",
                    json.dumps(
                        {
                            "artifact": art_meta,
                            "email": {"to": data.to or "recipient@example.com", "subject": data.subject, "body": data.body},
                            "decision": "pending",
                            "decided_at": "",
                        }
                    ),
                    ts,
                ),
            )
            c.execute(
                "UPDATE bots SET last_preview = ?, updated_at = ? WHERE id = ?",
                (f"Draft: {data.subject[:70]}", ts, data.bot_id),
            )
        return {"ok": True, "artifact": art_meta, "message_id": mid}

    # --- Web Browse + Price Lookup + Explicit Purchase / Action Approval ---
    @app.post("/api/tools/browse")
    def tool_browse(data: WebPriceIn) -> dict[str, Any]:
        cap = web_browser.capture_webpage(db, data.url, "bot", data.bot_id)
        product = cap["product"]
        shot = cap["screenshot"]
        mid = new_id("msg")
        ts = now_iso()
        has_price = bool(product.get("price"))
        kind = "approval" if has_price else "web_capture"
        price_str = f"{product['price']} {product['currency']}".strip() if has_price else ""
        summary = (
            f"Found **{product['title']}** ({price_str}). Do you want to approve buying this via your Muse Vault?"
            if has_price
            else f"Visited **{product['title']}** ({product['site_name']})."
        )
        meta = {
            "product": product,
            "screenshot": shot,
            "decision": "pending" if has_price else "",
            "decided_at": "",
            "vault_note": "Monobot never stores credit cards. Real payments run exclusively inside Muse Vault after your approval.",
        }
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, ?, ?, ?, '[]', NULL, ?)""",
                (mid, data.bot_id, data.bot_id, kind, summary, json.dumps(meta), ts),
            )
            c.execute(
                "UPDATE bots SET last_preview = ?, updated_at = ? WHERE id = ?",
                (f"Web: {product['title'][:60]}", ts, data.bot_id),
            )
        return {"ok": True, "message_id": mid, "product": product, "screenshot": shot}

    @app.post("/api/tools/web-price")
    def tool_web_price(data: WebPriceIn) -> dict[str, Any]:
        return tool_browse(data)

    @app.post("/api/messages/{message_id}/approve")
    def approve_action(message_id: str, data: ApproveIn) -> dict[str, Any]:
        ts = now_iso()
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row or row["kind"] not in ("approval", "email_approval", "permission_request"):
                raise HTTPException(404, "Approval card not found")
            msg_kind = row["kind"]
            meta = json.loads(row["meta"] or "{}")
            room_id = row["room_id"]
            product = meta.get("product") or {}
            email_obj = meta.get("email") or {}

        queued_inbox = None
        executed_direct = False
        receipt_id = ""
        handoff_prompt = ""
        muse_url = "https://muse.ai/"
        muse_connected = db.get_setting("muse_connected", "false") == "true"

        if msg_kind == "email_approval" and data.decision == "approved":
            handoff_prompt = (
                f"Confirm and send approved Monobot email to {email_obj.get('to', '')} "
                f"with subject \"{email_obj.get('subject', '')}\". [ref: {message_id}]"
            )
            if oauth_hub.get_hub_status(cfg.data_dir).get("configured"):
                try:
                    res = oauth_hub.execute_oauth_action(cfg.data_dir, "gmail", "send_email", email_obj)
                    executed_direct = True
                    receipt_id = str(res.get("receipt_id") or "")
                    meta["execution"] = {"status": "sent", "provider": res.get("provider", ""), "receipt_id": receipt_id}
                except Exception as exc:
                    raise HTTPException(422, f"OAuth email send failed: {exc}") from exc
            elif connectors_exec.get_direct_status(cfg.data_dir).get("gmail", {}).get("configured"):
                try:
                    res = connectors_exec.execute_provider_action(
                        cfg.data_dir,
                        "gmail",
                        "send_email",
                        email_obj,
                    )
                    executed_direct = True
                    receipt_id = str(res.get("receipt_id") or "")
                    meta["execution"] = {"status": "sent", "provider": res.get("provider", ""), "receipt_id": receipt_id}
                except Exception as exc:
                    raise HTTPException(422, f"Direct email send failed: {exc}") from exc
            elif muse_connected:
                queued_inbox = enqueue_outbox(
                    db,
                    "bot",
                    room_id,
                    room_id,
                    "approved_email_send",
                    {"message_id": message_id, "decision": "approved", "approved_by": "human", "email": email_obj},
                )
                meta["execution"] = {
                    "status": "queued_muse",
                    "inbox_id": queued_inbox,
                    "handoff_prompt": handoff_prompt,
                    "muse_url": muse_url,
                }
            else:
                meta["execution"] = {
                    "status": "approved_muse",
                    "handoff_prompt": handoff_prompt,
                    "muse_url": muse_url,
                }
            note = "Sent"
        elif msg_kind == "approval" and data.decision == "approved":
            price_txt = f"{product.get('price', '')} {product.get('currency', '')}".strip()
            handoff_prompt = (
                f"Confirm and execute my approved Monobot purchase via Muse Vault: "
                f"\"{product.get('title', 'Approved item')}\" ({price_txt}) at {product.get('url', '')}. [ref: {message_id}]"
            )
            if muse_connected:
                queued_inbox = enqueue_outbox(
                    db,
                    "bot",
                    room_id,
                    room_id,
                    "approval_decision",
                    {"message_id": message_id, "decision": "approved", "product": product},
                )
            meta["execution"] = {
                "status": "vault_handoff",
                "inbox_id": queued_inbox,
                "handoff_prompt": handoff_prompt,
                "muse_url": muse_url,
            }
            note = "Approved"
        elif msg_kind == "permission_request":
            exec_req = meta.get("exec_request")
            if data.decision == "approved" and isinstance(exec_req, dict) and exec_req.get("connector"):
                cid = str(exec_req["connector"])
                act = str(exec_req.get("action") or "")
                prms = exec_req.get("params") or {}
                if oauth_hub.get_hub_status(cfg.data_dir).get("configured"):
                    try:
                        res = oauth_hub.execute_oauth_action(cfg.data_dir, cid, act, prms)
                        executed_direct = True
                        receipt_id = str(res.get("receipt_id") or "")
                        meta["execution"] = {"status": "executed", "result": res, "receipt_id": receipt_id}
                    except Exception as exc:
                        raise HTTPException(422, f"OAuth action failed: {exc}") from exc
                elif connectors_exec.get_direct_status(cfg.data_dir).get(cid, {}).get("configured"):
                    try:
                        res = connectors_exec.execute_provider_action(
                            cfg.data_dir,
                            cid,
                            act,
                            prms,
                        )
                        executed_direct = True
                        receipt_id = str(res.get("receipt_id") or "")
                        meta["execution"] = {"status": "executed", "result": res, "receipt_id": receipt_id}
                    except Exception as exc:
                        raise HTTPException(422, f"Direct action failed: {exc}") from exc
            elif data.decision == "approved" and muse_connected:
                queued_inbox = enqueue_outbox(
                    db,
                    "bot",
                    room_id,
                    meta.get("requester_bot_id") or room_id,
                    "permission_decision",
                    {
                        "message_id": message_id,
                        "decision": "approved",
                        "requester_bot_id": meta.get("requester_bot_id", ""),
                        "action": meta.get("action", ""),
                        "target_tier": meta.get("target_tier", "ceo"),
                    },
                )
            note = "Executed" if executed_direct else ("Approved" if data.decision == "approved" else "Declined")
        else:
            note = "Discarded" if msg_kind == "email_approval" else "Declined"

        meta["decision"] = data.decision
        meta["decided_at"] = ts
        with db.tx(write=True) as c:
            c.execute("UPDATE messages SET meta = ? WHERE id = ?", (json.dumps(meta), message_id))

        return {
            "ok": True,
            "decision": data.decision,
            "executed_direct": executed_direct,
            "receipt_id": receipt_id,
            "queued_inbox_id": queued_inbox,
            "handoff_prompt": handoff_prompt,
            "muse_url": muse_url,
            "note": note,
        }

    @app.patch("/api/messages/{message_id}/email-draft")
    def edit_email_draft(message_id: str, data: EmailDraftEditIn) -> dict[str, Any]:
        ts = now_iso()
        with db.tx(write=True) as c:
            row = c.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row or row["kind"] != "email_approval":
                raise HTTPException(404, "Email draft card not found")
            meta = json.loads(row["meta"] or "{}")
            if meta.get("decision", "pending") != "pending":
                raise HTTPException(409, "Draft already decided")
            meta["email"] = {"to": data.to, "subject": data.subject, "body": data.body}
            meta["edited_at"] = ts
            art = meta.get("artifact") or {}
            if art.get("id"):
                eml = (
                    f"To: {data.to}\r\n"
                    f"Subject: {data.subject}\r\n"
                    f"Content-Type: text/plain; charset=utf-8\r\n"
                    f"X-Drafted-By: Monobot\r\n\r\n"
                    f"{data.body}\r\n"
                )
                art["title"] = f"Email Draft: {data.subject}"
                art["size"] = len(eml.encode("utf-8"))
                meta["artifact"] = art
                c.execute("UPDATE artifacts SET title = ?, content = ? WHERE id = ?", (art["title"], eml, art["id"]))
            c.execute("UPDATE messages SET meta = ? WHERE id = ?", (json.dumps(meta), message_id))
        return {"ok": True, "email": meta["email"]}

    @app.post("/api/messages/{message_id}/approve-bot")
    def approve_bot_proposal(message_id: str, data: ApproveBotProposalIn) -> dict[str, Any]:
        ts = now_iso()
        with db.tx(write=False) as c:
            all_cids = _all_connector_ids(c)
            row = c.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row or row["kind"] != "bot_proposal":
                raise HTTPException(404, "Bot proposal card not found")
            meta = json.loads(row["meta"] or "{}")
            if meta.get("decision", "pending") != "pending":
                raise HTTPException(409, "Proposal already decided")
            room_id = row["room_id"]
            proposed = meta.get("proposed_bot") or {}

        muse_connected = db.get_setting("muse_connected", "false") == "true"
        created_bot_id = ""
        granted = parse_bot_permissions(
            data.permissions if data.permissions is not None else proposed.get("permissions"),
            connector_ids=all_cids,
        )

        if data.decision == "approved":
            created_bot_id = new_id("bot")
            name = str(proposed.get("name") or "Specialist")
            role = str(proposed.get("role") or "Specialist")
            goal = str(proposed.get("goal") or "")
            instructions = str(proposed.get("instructions") or "")
            color = str(proposed.get("color") or "#8b5cf6")
            shape = str(proposed.get("shape") or "drop")
            section_id = str(proposed.get("section_id") or "sec_team")
            with db.tx(write=True) as c:
                pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
                c.execute(
                    """INSERT INTO bots
                       (id, section_id, name, role, goal, description, instructions, memory,
                        color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                        position, status, status_text, source, last_preview, permissions, updated_at, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, ?, 'bot', 0, 0, 0, 0, ?, 'idle', '', 'coo_proposal', ?, ?, ?, ?)""",
                    (
                        created_bot_id,
                        section_id,
                        name,
                        role,
                        goal,
                        goal or role,
                        instructions,
                        color,
                        shape,
                        pos,
                        f"Ready · {role}",
                        json.dumps(granted),
                        ts,
                        ts,
                    ),
                )
                c.execute(
                    """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                       VALUES (?, 'bot', ?, 'bot', ?, 'text', ?, '{}', '[]', NULL, ?)""",
                    (
                        new_id("msg"),
                        created_bot_id,
                        created_bot_id,
                        f"Hi! I'm **{name}** ({role})." + (f"\n\n**Goal:** {goal}" if goal else "") + "\n\nMy permissions are active and ready.",
                        ts,
                    ),
                )
            if muse_connected:
                enqueue_outbox(
                    db,
                    "bot",
                    room_id,
                    created_bot_id,
                    "bot_proposal_approved",
                    {"message_id": message_id, "bot_id": created_bot_id, "name": name, "goal": goal, "granted_permissions": granted},
                )
        elif muse_connected:
            enqueue_outbox(
                db,
                "bot",
                room_id,
                room_id,
                "bot_proposal_declined",
                {"message_id": message_id, "name": proposed.get("name", "")},
            )

        meta["decision"] = data.decision
        meta["decided_at"] = ts
        meta["created_bot_id"] = created_bot_id
        meta["granted_permissions"] = granted
        with db.tx(write=True) as c:
            c.execute("UPDATE messages SET meta = ? WHERE id = ?", (json.dumps(meta), message_id))

        return {
            "ok": True,
            "decision": data.decision,
            "bot_id": created_bot_id,
            "granted_permissions": granted,
        }

    # --- Sections ---
    @app.post("/api/sections")
    def create_section(data: SectionCreate) -> dict[str, Any]:
        sid = new_id("sec")
        ts = now_iso()
        with db.tx(write=True) as c:
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM sections").fetchone()[0]
            c.execute(
                "INSERT INTO sections (id, name, position, collapsed, created_at) VALUES (?, ?, ?, 0, ?)",
                (sid, data.name, pos, ts),
            )
        return {"id": sid, "name": data.name, "position": pos, "collapsed": 0}

    @app.patch("/api/sections/{section_id}")
    def update_section(section_id: str, data: SectionUpdate) -> dict[str, Any]:
        with db.tx(write=True) as c:
            if data.name is not None:
                c.execute("UPDATE sections SET name = ? WHERE id = ?", (data.name, section_id))
            if data.collapsed is not None:
                c.execute("UPDATE sections SET collapsed = ? WHERE id = ?", (int(data.collapsed), section_id))
        return {"ok": True}

    # --- Bots ---
    @app.post("/api/bots")
    def create_bot(data: BotCreate) -> dict[str, Any]:
        bid = new_id("bot")
        ts = now_iso()
        with db.tx(write=True) as c:
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
            c.execute(
                """INSERT INTO bots
                   (id, section_id, name, role, goal, description, instructions, memory,
                    color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                    position, status, status_text, source, last_preview, updated_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'bot', ?, 0, 0, 0, ?, 'idle', '', 'local', ?, ?, ?)""",
                (
                    bid,
                    data.section_id,
                    data.name,
                    data.role,
                    data.goal,
                    data.description,
                    data.instructions,
                    data.memory,
                    data.color,
                    data.shape,
                    int(data.is_pinned),
                    pos,
                    f"Ready · {data.role}",
                    ts,
                    ts,
                ),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'text', ?, '{}', '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    bid,
                    bid,
                    f"Hi! I'm **{data.name}** ({data.role}). {data.description or 'What should I help with first?'}",
                    ts,
                ),
            )
        return {"id": bid, "name": data.name, "role": data.role, "color": data.color, "shape": data.shape}

    @app.patch("/api/bots/{bot_id}")
    def update_bot(bot_id: str, data: BotUpdate) -> dict[str, Any]:
        updates = data.model_dump(exclude_none=True)
        if not updates:
            return {"ok": True}
        ts = now_iso()
        with db.tx(write=True) as c:
            if not c.execute("SELECT 1 FROM bots WHERE id = ?", (bot_id,)).fetchone():
                raise HTTPException(404, "Bot not found")
            all_cids = _all_connector_ids(c)
            cols = []
            vals = []
            for k, v in updates.items():
                cols.append(f"{k} = ?")
                if k == "permissions":
                    vals.append(json.dumps(parse_bot_permissions(v, connector_ids=all_cids, is_chief=(bot_id == "bot_chief"))))
                else:
                    vals.append(int(v) if isinstance(v, bool) else v)
            cols.append("updated_at = ?")
            vals.append(ts)
            vals.append(bot_id)
            c.execute(f"UPDATE bots SET {', '.join(cols)} WHERE id = ?", tuple(vals))
        return {"ok": True}

    @app.delete("/api/bots/{bot_id}")
    def archive_bot(bot_id: str) -> dict[str, Any]:
        with db.tx(write=True) as c:
            c.execute("UPDATE bots SET is_archived = 1, is_pinned = 0 WHERE id = ?", (bot_id,))
        return {"ok": True}

    @app.post("/api/bots/{bot_id}/subagents")
    def spawn_subagent(bot_id: str, data: SubagentCreateIn) -> dict[str, Any]:
        sid = new_id("sub")
        ts = now_iso()
        with db.tx(write=True) as c:
            parent = c.execute("SELECT id, name, section_id FROM bots WHERE id = ?", (bot_id,)).fetchone()
            if not parent:
                raise HTTPException(404, "Parent bot not found")
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM bots").fetchone()[0]
            c.execute(
                """INSERT INTO bots
                   (id, section_id, name, role, description, instructions, memory,
                    color, shape, kind, is_pinned, is_starred, is_unread, is_archived,
                    position, status, status_text, source, last_preview, updated_at, created_at, parent_id, ephemeral, subagent_mode)
                   VALUES (?, ?, ?, 'Temporary Subagent', ?, ?, '', ?, ?, 'subagent', 0, 0, 0, 0, ?, 'done', 'Completed', 'local', ?, ?, ?, ?, 1, ?)""",
                (sid, parent["section_id"], data.name, data.task, data.task, data.color, data.shape, pos, f"Task: {data.task[:60]}", ts, ts, bot_id, data.mode),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'bot', ?, 'subagent', ?, ?, '[]', NULL, ?)""",
                (
                    new_id("msg"),
                    bot_id,
                    bot_id,
                    data.task,
                    json.dumps({"subagent_id": sid, "name": data.name, "task": data.task, "mode": data.mode, "status": "done", "output": f"Completed {data.mode} task under {parent['name']}.", "color": data.color, "shape": data.shape}),
                    ts,
                ),
            )
        if db.get_setting("muse_connected", "false") == "true":
            enqueue_outbox(db, "bot", bot_id, sid, "subagent_task", {"parent_id": bot_id, "name": data.name, "task": data.task, "mode": data.mode})
        return {"ok": True, "subagent_id": sid, "parent_id": bot_id, "name": data.name}

    @app.post("/api/bots/{bot_id}/promote")
    def promote_subagent(bot_id: str) -> dict[str, Any]:
        ts = now_iso()
        with db.tx(write=True) as c:
            cur = c.execute(
                "UPDATE bots SET kind = 'bot', ephemeral = 0, parent_id = '', role = 'Specialist', updated_at = ? WHERE id = ?",
                (ts, bot_id),
            )
            if cur.rowcount == 0:
                raise HTTPException(404, "Subagent not found")
        return {"ok": True, "id": bot_id}

    # --- Dream Teams ---
    @app.post("/api/teams")
    def create_team(data: TeamCreate) -> dict[str, Any]:
        tid = new_id("team")
        ts = now_iso()
        with db.tx(write=True) as c:
            pos = c.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM teams").fetchone()[0]
            c.execute(
                """INSERT INTO teams
                   (id, section_id, name, description, member_ids, color, is_pinned, is_unread, is_archived, position, last_preview, updated_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, 0, 0, 0, ?, 'Room created', ?, ?)""",
                (tid, data.section_id, data.name, data.description, json.dumps(data.member_ids), data.color, pos, ts, ts),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'team', ?, 'system', NULL, 'activity', ?, '{}', '[]', NULL, ?)""",
                (new_id("msg"), tid, f"Created team room · {data.name} ({len(data.member_ids)} bots)", ts),
            )
        return {"id": tid, "name": data.name, "member_ids": data.member_ids}

    # --- Messages ---
    @app.get("/api/rooms/{room_type}/{room_id}/messages")
    def get_messages(room_type: Literal["bot", "team"], room_id: str) -> dict[str, Any]:
        table = "bots" if room_type == "bot" else "teams"
        with db.tx(write=False) as c:
            row = c.execute(f"SELECT is_unread FROM {table} WHERE id = ?", (room_id,)).fetchone()
            needs_clear = bool(row and row["is_unread"])
            rows = c.execute(
                "SELECT * FROM messages WHERE room_type = ? AND room_id = ? ORDER BY created_at ASC, rowid ASC",
                (room_type, room_id),
            ).fetchall()
        if needs_clear:
            with db.tx(write=True) as c:
                c.execute(f"UPDATE {table} SET is_unread = 0 WHERE id = ?", (room_id,))
        out = []
        for r in rows:
            d = dict(r)
            d["meta"] = json.loads(d.get("meta") or "{}")
            d["reactions"] = json.loads(d.get("reactions") or "[]")
            out.append(d)
        return {"messages": out}

    def _detect_mime(filename: str, data: bytes) -> str:
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return "image/gif"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        if data.startswith(b"%PDF-"):
            return "application/pdf"
        if filename.lower().endswith((".md", ".txt", ".markdown", ".csv", ".srt", ".vtt", ".json", ".log", ".tsv", ".yaml", ".yml", ".py", ".js", ".ts", ".html", ".css")):
            return "text/plain"
        return "application/octet-stream"

    @app.post("/api/files")
    async def upload_file(
        file: UploadFile = File(...),
        room_type: str = Form("bot"),
        room_id: str = Form("bot_chief"),
    ) -> dict[str, Any]:
        if room_type not in ("bot", "team"):
            raise HTTPException(422, "Invalid room_type")
        raw_name = (file.filename or "file").strip()
        if not raw_name or len(raw_name) > 200 or re.search(r'[\\/\x00-\x1f\x7f]', raw_name) or raw_name in (".", ".."):
            raise HTTPException(422, "Invalid filename")
        content = await file.read()
        if not content:
            raise HTTPException(422, "File is empty")
        if len(content) > 25 * 1024 * 1024:
            raise HTTPException(413, "File exceeds 25 MB limit")
        fid = new_id("file")
        mime = _detect_mime(raw_name, content)
        ts = now_iso()
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO attachments (id, room_type, room_id, message_id, filename, mime, size, content, created_at)
                   VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)""",
                (fid, room_type, room_id, raw_name, mime, len(content), content, ts),
            )
        return {"id": fid, "filename": raw_name, "mime": mime, "size": len(content), "created_at": ts}

    @app.get("/api/files/{file_id}")
    def get_file(file_id: str) -> Response:
        with db.tx(write=False) as c:
            row = c.execute("SELECT filename, mime, content FROM attachments WHERE id = ?", (file_id,)).fetchone()
            if not row:
                raise HTTPException(404, "File not found")
        mime = row["mime"]
        mode = "inline" if mime.startswith("image/") else "attachment"
        return Response(
            bytes(row["content"]),
            media_type=mime,
            headers={
                "Content-Disposition": f"{mode}; filename*=UTF-8''{quote(row['filename'], safe='')}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/rooms/{room_type}/{room_id}/messages")
    def send_message(room_type: Literal["bot", "team"], room_id: str, data: MessageIn) -> dict[str, Any]:
        if not data.text.strip() and not data.attachment_ids:
            raise HTTPException(422, "Message text or attachment required")
        mid = new_id("msg")
        ts = now_iso()
        text = data.text.strip() or (
            f"Attached {len(data.attachment_ids)} file{'s' if len(data.attachment_ids) != 1 else ''}."
        )
        attached: list[dict[str, Any]] = []
        with db.tx(write=True) as c:
            table = "bots" if room_type == "bot" else "teams"
            if not c.execute(f"SELECT 1 FROM {table} WHERE id = ?", (room_id,)).fetchone():
                raise HTTPException(404, "Room not found")
            for fid in data.attachment_ids:
                frow = c.execute(
                    "SELECT id, filename, mime, size FROM attachments WHERE id = ? AND message_id IS NULL",
                    (fid,),
                ).fetchone()
                if not frow:
                    raise HTTPException(409, "Attachment not found or already used")
                c.execute("UPDATE attachments SET message_id = ? WHERE id = ?", (mid, fid))
                attached.append(dict(frow))
            meta = {"attachments": attached} if attached else {}
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, ?, ?, 'user', NULL, 'text', ?, ?, '[]', ?, ?)""",
                (mid, room_type, room_id, text, json.dumps(meta), data.reply_to, ts),
            )
            c.execute(
                f"UPDATE {table} SET last_preview = ?, updated_at = ? WHERE id = ?",
                (text[:100], ts, room_id),
            )
        result = engine.process_user_message(db, cfg, room_type, room_id, text, source_mode=data.mode)
        return {"ok": True, "user_message_id": mid, "attachments": attached, **result}

    @app.post("/api/messages/{message_id}/choice")
    def submit_choice(message_id: str, data: ChoiceSubmit) -> dict[str, Any]:
        with db.tx(write=True) as c:
            row = c.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row or row["kind"] != "choice":
                raise HTTPException(404, "Choice card not found")
            meta = json.loads(row["meta"] or "{}")
            meta["answered"] = True
            meta["selected"] = data.selected
            meta["custom_text"] = data.custom_text.strip()
            c.execute("UPDATE messages SET meta = ? WHERE id = ?", (json.dumps(meta), message_id))
            room_type, room_id = row["room_type"], row["room_id"]

        label_map = {opt["key"]: opt["label"] for opt in meta.get("options", [])}
        chosen = [label_map.get(k, k) for k in data.selected]
        if data.custom_text.strip():
            chosen.append(data.custom_text.strip())
        summary = ", ".join(chosen) if chosen else "No selection"
        result = engine.process_user_message(db, cfg, room_type, room_id, summary, source_mode="auto")
        return {"ok": True, "summary": summary, **result}

    @app.post("/api/messages/{message_id}/react")
    def toggle_reaction(message_id: str, data: ReactIn) -> dict[str, Any]:
        with db.tx(write=True) as c:
            row = c.execute("SELECT reactions FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Message not found")
            reactions: list[str] = json.loads(row["reactions"] or "[]")
            if data.emoji in reactions:
                reactions.remove(data.emoji)
            else:
                reactions.append(data.emoji)
            c.execute("UPDATE messages SET reactions = ? WHERE id = ?", (json.dumps(reactions), message_id))
        return {"ok": True, "reactions": reactions}

    # --- Artifacts ---
    @app.get("/api/artifacts/{artifact_id}")
    def get_artifact(artifact_id: str) -> dict[str, Any]:
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Artifact not found")
            return dict(row)

    @app.get("/api/artifacts/{artifact_id}/download")
    def download_artifact(artifact_id: str) -> Response:
        with db.tx(write=False) as c:
            row = c.execute("SELECT filename, mime, content FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Artifact not found")
        return PlainTextResponse(
            row["content"],
            media_type=row["mime"],
            headers={"Content-Disposition": f'attachment; filename="{row["filename"]}"'},
        )

    def _apply_synced_oauth(synced: list[dict[str, str]]) -> dict[str, str]:
        ts = now_iso()
        summary: dict[str, str] = {}
        with db.tx(write=True) as c:
            for item in synced:
                cid = item["id"]
                name = item["name"]
                summary[cid] = "connected"
                c.execute(
                    """INSERT OR IGNORE INTO connectors
                       (id, name, provider, category, description, status, account_label, config, updated_at, policy)
                       VALUES (?, ?, ?, 'app', ?, 'connected', 'OAuth Active', '{}', ?, 'ask')""",
                    (cid, name, item["slug"], f"Connected via 1-Click OAuth ({name}).", ts),
                )
                c.execute(
                    "UPDATE connectors SET status = 'connected', account_label = 'OAuth Active', updated_at = ? WHERE id = ?",
                    (ts, cid),
                )
        return summary

    @app.get("/api/oauth/catalog")
    def oauth_catalog(q: str = "", category: str = "", refresh: int = 0) -> dict[str, Any]:
        return oauth_hub.fetch_toolkits(cfg.data_dir, db, query=q, category=category, force_refresh=bool(refresh))

    @app.post("/api/oauth/hub")
    def configure_oauth_hub(data: OAuthHubConfigIn) -> dict[str, Any]:
        try:
            oauth_hub.validate_hub_key(data.api_key)
            st = oauth_hub.save_hub_key(cfg.data_dir, data.api_key)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        summary = {}
        try:
            oauth_hub.fetch_toolkits(cfg.data_dir, db, force_refresh=True)
            synced = oauth_hub.sync_connected_accounts(cfg.data_dir)
            summary = _apply_synced_oauth(synced)
        except Exception:
            pass
        return {"ok": True, "oauth_hub": st, "synced": summary}

    @app.delete("/api/oauth/hub")
    def remove_oauth_hub() -> dict[str, Any]:
        oauth_hub.clear_hub_key(cfg.data_dir)
        return {"ok": True}

    @app.post("/api/oauth/sync")
    def sync_oauth_accounts() -> dict[str, Any]:
        if not oauth_hub.get_hub_status(cfg.data_dir).get("configured"):
            raise HTTPException(422, "1-Click OAuth Hub is not configured")
        try:
            synced = oauth_hub.sync_connected_accounts(cfg.data_dir)
        except Exception as exc:
            raise HTTPException(502, f"OAuth sync failed: {exc}") from exc
        summary = _apply_synced_oauth(synced)
        return {"ok": True, "synced": summary}

    @app.post("/api/oauth/{connector_id}/connect")
    def start_oauth_connect(connector_id: str, req: Request) -> dict[str, Any]:
        base = (cfg.tunnel_url or cfg.public_url or str(req.base_url).rstrip("/")).rstrip("/")
        try:
            res = oauth_hub.create_oauth_link(cfg.data_dir, connector_id, callback_url=base)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502, f"OAuth link failed: {exc}") from exc
        return {"ok": True, "connector_id": connector_id, **res}

    # --- Connectors (Honest: ONLY Muse can mark app connectors as connected!) ---
    @app.post("/api/connectors/verify")
    def verify_connectors_with_muse() -> dict[str, Any]:
        muse_connected = db.get_setting("muse_connected", "false") == "true"
        if not muse_connected:
            return {
                "ok": False,
                "queued": False,
                "message": "Muse is not linked yet. Connect Muse first in Settings -> Muse Setup so it can report your real authorized accounts.",
            }
        iid = enqueue_outbox(
            db,
            "bot",
            "bot_chief",
            "bot_chief",
            "verify_connectors",
            {"text": "Report real authorized connector states via POST /api/muse/connectors"},
        )
        return {
            "ok": True,
            "queued": True,
            "inbox_id": iid,
            "message": "Verification request sent to Muse. Connected accounts will update once Muse responds.",
        }

    @app.patch("/api/connectors/policy-all")
    def set_all_connector_policies(data: ConnectorPolicyIn) -> dict[str, Any]:
        if data.policy not in ("ask", "allow"):
            raise HTTPException(422, "Bulk policy must be 'ask' or 'allow'")
        with db.tx(write=True) as c:
            c.execute(
                "UPDATE connectors SET policy = ?, updated_at = ? WHERE id != 'muse'",
                (data.policy, now_iso()),
            )
        return {"ok": True, "policy": data.policy}

    @app.patch("/api/connectors/{connector_id}/policy")
    def set_connector_policy(connector_id: str, data: ConnectorPolicyIn) -> dict[str, Any]:
        with db.tx(write=True) as c:
            cur = c.execute(
                "UPDATE connectors SET policy = ?, updated_at = ? WHERE id = ?",
                (data.policy, now_iso(), connector_id),
            )
            if cur.rowcount == 0:
                raise HTTPException(404, "Connector not found")
        return {"ok": True, "id": connector_id, "policy": data.policy}

    @app.post("/api/connectors/{connector_id}/token")
    def save_direct_connector_token(connector_id: str, data: ConnectorTokenIn) -> dict[str, Any]:
        try:
            st = connectors_exec.save_connector_token(cfg.data_dir, connector_id, data.token, data.account)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        with db.tx(write=True) as c:
            c.execute(
                "UPDATE connectors SET status = 'connected', account_label = ?, updated_at = ? WHERE id = ?",
                (data.account or "Direct API", now_iso(), connector_id),
            )
        return {"ok": True, "connector_id": connector_id, "direct": st}

    @app.delete("/api/connectors/{connector_id}/token")
    def delete_direct_connector_token(connector_id: str) -> dict[str, Any]:
        connectors_exec.clear_connector_token(cfg.data_dir, connector_id)
        with db.tx(write=True) as c:
            c.execute(
                "UPDATE connectors SET status = 'disconnected', account_label = '', updated_at = ? WHERE id = ? AND account_label != 'Verified in Muse'",
                (now_iso(), connector_id),
            )
        return {"ok": True, "connector_id": connector_id}

    @app.get("/api/connectors/custom")
    def list_custom_connectors() -> dict[str, Any]:
        with db.tx(write=False) as c:
            items = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "kind": r["kind"],
                    "url": r["url"],
                    "has_auth": bool(r["auth_header"]),
                    "description": r["description"],
                    "policy": r["policy"],
                    "created_at": r["created_at"],
                }
                for r in c.execute("SELECT * FROM custom_connectors ORDER BY created_at DESC").fetchall()
            ]
        return {"items": items}

    @app.post("/api/connectors/custom")
    def create_custom_connector(data: CustomConnectorIn) -> dict[str, Any]:
        parsed = urlparse(data.url)
        if parsed.scheme != "https":
            raise HTTPException(422, "Custom connector URL must use public https://")
        try:
            safe_url = web_price.validate_public_url(data.url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        cid = new_id("mcp")
        ts = now_iso()
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO custom_connectors (id, name, kind, url, auth_header, description, policy, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (cid, data.name, data.kind, safe_url, data.auth_header, data.description, data.policy, ts),
            )
        return {
            "ok": True,
            "item": {
                "id": cid,
                "name": data.name,
                "kind": data.kind,
                "url": data.url,
                "has_auth": bool(data.auth_header),
                "description": data.description,
                "policy": data.policy,
                "created_at": ts,
            },
        }

    @app.delete("/api/connectors/custom/{cid}")
    def delete_custom_connector(cid: str) -> dict[str, Any]:
        with db.tx(write=True) as c:
            c.execute("DELETE FROM custom_connectors WHERE id = ?", (cid,))
        return {"ok": True}

    # --- Inbound Event Webhooks (GitHub / Stripe / n8n / Custom) ---
    @app.get("/api/webhooks")
    def list_webhooks() -> dict[str, Any]:
        with db.tx(write=False) as c:
            items = [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "bot_id": r["bot_id"],
                    "secret_preview": r["secret_preview"],
                    "active": r["active"],
                    "last_triggered_at": r["last_triggered_at"],
                    "trigger_count": r["trigger_count"],
                    "created_at": r["created_at"],
                }
                for r in c.execute("SELECT * FROM webhooks ORDER BY created_at DESC").fetchall()
            ]
        return {"items": items}

    @app.post("/api/webhooks")
    def create_webhook(req: Request, data: WebhookCreateIn) -> dict[str, Any]:
        hid = new_id("hook")
        raw_secret = secrets.token_urlsafe(24)
        preview = raw_secret[:6] + "..."
        ts = now_iso()
        with db.tx(write=True) as c:
            if not c.execute("SELECT 1 FROM bots WHERE id = ?", (data.bot_id,)).fetchone():
                raise HTTPException(404, "Target bot not found")
            c.execute(
                """INSERT INTO webhooks (id, name, bot_id, secret_hash, secret_preview, active, last_triggered_at, trigger_count, created_at)
                   VALUES (?, ?, ?, ?, ?, 1, '', 0, ?)""",
                (hid, data.name, data.bot_id, sha256(raw_secret), preview, ts),
            )
        base = (cfg.tunnel_url or cfg.public_url or str(req.base_url)).rstrip("/")
        return {
            "ok": True,
            "item": {
                "id": hid,
                "name": data.name,
                "bot_id": data.bot_id,
                "secret_preview": preview,
                "hook_url": f"{base}/api/hooks/{hid}",
                "secret": raw_secret,
                "created_at": ts,
            },
        }

    @app.delete("/api/webhooks/{hook_id}")
    def delete_webhook(hook_id: str) -> dict[str, Any]:
        with db.tx(write=True) as c:
            c.execute("DELETE FROM webhooks WHERE id = ?", (hook_id,))
        return {"ok": True}

    @app.post("/api/hooks/{hook_id}")
    async def receive_webhook(hook_id: str, req: Request) -> dict[str, Any]:
        secret = req.headers.get("x-webhook-secret", "")
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM webhooks WHERE id = ? AND active = 1", (hook_id,)).fetchone()
        if not row or not secret or not secrets.compare_digest(sha256(secret), row["secret_hash"]):
            raise HTTPException(401, "Invalid or missing X-Webhook-Secret")
        raw_body = await req.body()
        if len(raw_body) > 32768:
            raise HTTPException(413, "Webhook payload too large")
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            payload = {"raw": raw_body.decode("utf-8", errors="replace")[:2000]}
        ts = now_iso()
        bot_id = row["bot_id"]
        with db.tx(write=True) as c:
            c.execute(
                "UPDATE webhooks SET last_triggered_at = ?, trigger_count = trigger_count + 1 WHERE id = ?",
                (ts, hook_id),
            )
            c.execute(
                """INSERT INTO messages (id, room_type, room_id, sender_role, sender_bot_id, kind, body, meta, reactions, reply_to, created_at)
                   VALUES (?, 'bot', ?, 'system', NULL, 'activity', ?, ?, '[]', NULL, ?)""",
                (new_id("msg"), bot_id, f"Webhook · {row['name']}", json.dumps({"icon": "sparkles", "hook_id": hook_id}), ts),
            )
        iid = enqueue_outbox(
            db,
            "bot",
            bot_id,
            bot_id,
            "webhook_event",
            {"hook_id": hook_id, "name": row["name"], "event": payload},
        )
        return {"ok": True, "inbox_id": iid, "bot_id": bot_id}

    # --- Routines ---
    @app.post("/api/routines")
    def create_routine(data: RoutineCreate) -> dict[str, Any]:
        rid = new_id("rtn")
        ts = now_iso()
        days = "weekdays" if data.interval_type == "weekdays" else data.days
        next_ts = scheduler.compute_next_run(
            data.interval_type,
            schedule_time=data.schedule_time,
            days=days,
            tz_name="Europe/Madrid",
        )
        with db.tx(write=True) as c:
            c.execute(
                """INSERT INTO routines
                   (id, bot_id, title, prompt, schedule_time, days, timezone, active, native_id, source, created_at, updated_at, interval_type, next_run_at, last_run_at, notify_only_on_change)
                   VALUES (?, ?, ?, ?, ?, ?, 'Europe/Madrid', 1, '', 'local', ?, ?, ?, ?, '', ?)""",
                (rid, data.bot_id, data.title, data.prompt or data.title, data.schedule_time, days, ts, ts, data.interval_type, next_ts, int(data.notify_only_on_change)),
            )
        return {"id": rid, "title": data.title, "schedule_time": data.schedule_time, "days": days, "interval_type": data.interval_type, "next_run_at": next_ts, "notify_only_on_change": data.notify_only_on_change, "active": 1}

    @app.post("/api/routines/{routine_id}/run")
    def run_routine_now(routine_id: str) -> dict[str, Any]:
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Routine not found")
            r = dict(row)
        return scheduler.execute_routine(db, r)

    @app.patch("/api/routines/{routine_id}")
    def update_routine(routine_id: str, data: RoutineUpdate) -> dict[str, Any]:
        with db.tx(write=True) as c:
            cur = c.execute(
                "UPDATE routines SET active = ?, updated_at = ? WHERE id = ?",
                (int(data.active), now_iso(), routine_id),
            )
            if cur.rowcount == 0:
                raise HTTPException(404, "Routine not found")
        return {"ok": True}

    @app.delete("/api/routines/{routine_id}")
    def delete_routine(routine_id: str) -> dict[str, Any]:
        with db.tx(write=True) as c:
            c.execute("DELETE FROM routines WHERE id = ?", (routine_id,))
        return {"ok": True}

    # --- Universal SSH Server Management ---
    @app.get("/api/ssh")
    def list_ssh() -> dict[str, Any]:
        return {"servers": ssh_manager.list_servers(db)}

    @app.post("/api/ssh")
    def add_ssh(data: SSHCreate) -> dict[str, Any]:
        server = ssh_manager.create_server(
            db,
            alias=data.alias,
            host=data.host,
            username=data.username,
            port=data.port,
            key_path=data.key_path,
            notes=data.notes,
        )
        return {"ok": True, "server": server}

    @app.delete("/api/ssh/{server_id}")
    def remove_ssh(server_id: str) -> dict[str, Any]:
        ssh_manager.delete_server(db, server_id)
        return {"ok": True}

    @app.post("/api/ssh/{server_id}/test")
    def test_ssh(server_id: str) -> dict[str, Any]:
        return ssh_manager.test_and_fetch_vitals(db, server_id)

    @app.post("/api/ssh/{server_id}/exec")
    def exec_ssh(server_id: str, data: SSHCmd) -> dict[str, Any]:
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM ssh_servers WHERE id = ?", (server_id,)).fetchone()
            if not row:
                raise HTTPException(404, "SSH server not found")
            server = dict(row)
        return ssh_manager.run_ssh_command(server, data.command, timeout=25)

    @app.get("/api/ssh/{server_id}/deploy-script")
    def get_deploy_script(server_id: str) -> dict[str, Any]:
        with db.tx(write=False) as c:
            row = c.execute("SELECT * FROM ssh_servers WHERE id = ?", (server_id,)).fetchone()
            if not row:
                raise HTTPException(404, "SSH server not found")
            server = dict(row)
        return {"script": ssh_manager.generate_deploy_script(server)}

    # --- Muse Setup & Zero-Account Tunnel ---
    @app.get("/api/muse/setup")
    def muse_setup_info(req: Request) -> dict[str, Any]:
        public_url = (cfg.tunnel_url or cfg.public_url or "").rstrip("/")
        base_url = public_url or str(req.base_url).rstrip("/")
        current_key = getattr(app.state, "muse_key", muse_key)
        return {
            "base_url": base_url,
            "public_url": public_url,
            "is_https": base_url.startswith("https://"),
            "api_key": current_key,
            "prompt": build_muse_prompt(base_url),
            "connected": db.get_setting("muse_connected", "false") == "true",
            "last_seen": db.get_setting("muse_last_seen", ""),
        }

    @app.post("/api/muse/rotate-key")
    def muse_rotate_key() -> dict[str, Any]:
        new_key = secrets.token_urlsafe(28)
        cfg.muse_key_path.write_text(new_key + "\n", encoding="utf-8")
        try:
            cfg.muse_key_path.chmod(0o600)
        except OSError:
            pass
        app.state.muse_key = new_key
        return {"ok": True, "api_key": new_key}

    @app.post("/api/muse/test-ping")
    def muse_test_ping() -> dict[str, Any]:
        iid = enqueue_outbox(
            db,
            "bot",
            "bot_chief",
            "bot_chief",
            "ping",
            {"text": "Connectivity ping from Monobot UI"},
        )
        return {"ok": True, "inbox_id": iid}

    @app.post("/api/tunnel/start")
    def start_tunnel() -> dict[str, Any]:
        res = quick_tunnel.start(timeout=18.0)
        if res.get("ok") and res.get("url"):
            cfg.tunnel_url = res["url"]
        return res

    @app.post("/api/tunnel/stop")
    def stop_tunnel() -> dict[str, Any]:
        quick_tunnel.stop()
        cfg.tunnel_url = ""
        return {"ok": True}

    @app.get("/api/push/config")
    def get_push_config() -> dict[str, Any]:
        return {
            "enabled": True,
            "public_key": push_notify.get_vapid_public_key(cfg.data_dir),
            "subscription_count": push_notify.subscription_count(db),
        }

    @app.post("/api/push/subscribe")
    def subscribe_push(data: PushSubscribeIn) -> dict[str, Any]:
        p256dh = str(data.keys.get("p256dh") or "").strip()
        auth = str(data.keys.get("auth") or "").strip()
        if not p256dh or not auth:
            raise HTTPException(422, "Push subscription keys p256dh and auth are required")
        item = push_notify.save_subscription(db, data.endpoint, p256dh, auth, device=data.device)
        return {"ok": True, "subscription": item, "subscription_count": push_notify.subscription_count(db)}

    @app.delete("/api/push/subscribe")
    def unsubscribe_push(data: PushUnsubscribeIn) -> dict[str, Any]:
        push_notify.delete_subscription(db, data.endpoint)
        return {"ok": True, "subscription_count": push_notify.subscription_count(db)}

    @app.post("/api/push/test")
    def test_push() -> dict[str, Any]:
        sent = push_notify.send_push_sync(
            cfg.data_dir,
            db,
            "Monobot",
            "Mobile push notifications are live on this device.",
            url="/",
            tag="monobot_test",
        )
        return {"ok": True, "sent": sent, "subscription_count": push_notify.subscription_count(db)}

    @app.get("/api/docs/{name}")
    def read_doc(name: str) -> dict[str, Any]:
        allowed = {"MUSE-CONNECTOR.md": DOCS_DIR / "MUSE-CONNECTOR.md"}
        path = allowed.get(name)
        if not path or not path.exists():
            raise HTTPException(404, "Doc not found")
        return {"name": name, "content": path.read_text(encoding="utf-8")}

    # --- Static PWA ---
    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(PUBLIC_DIR / "index.html")

    if PUBLIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(PUBLIC_DIR)), name="public")

    return app
