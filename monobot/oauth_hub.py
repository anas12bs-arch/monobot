"""1-Click OAuth Hub & 1,500+ App Store Catalog via Composio v3 (https://backend.composio.dev/api/v3).

One free Composio key (100,000 tool calls/mo) unlocks 1-click OAuth login for
1,500+ apps (Gmail, Calendar, GitHub, Slack, Notion, Stripe, Linear, HubSpot,
Drive, Discord, Shopify, Jira, etc.) — zero per-app API keys. Stored chmod 0600.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

COMPOSIO_BASE = "https://backend.composio.dev/api/v3"

TOOLKIT_MAP: dict[str, str] = {
    "gmail": "gmail",
    "gcal": "googlecalendar",
    "outlook": "outlook",
    "github": "github",
    "slack": "slack",
    "notion": "notion",
    "stripe": "stripe",
}

TOOL_SLUGS: dict[tuple[str, str], str] = {
    ("gmail", "send_email"): "GMAIL_SEND_EMAIL",
    ("gmail", "list_emails"): "GMAIL_FETCH_EMAILS",
    ("gcal", "create_event"): "GOOGLECALENDAR_CREATE_EVENT",
    ("gcal", "list_events"): "GOOGLECALENDAR_FIND_EVENT",
    ("outlook", "send_email"): "OUTLOOK_OUTLOOK_SEND_EMAIL",
    ("github", "list_repos"): "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER",
    ("github", "create_issue"): "GITHUB_CREATE_AN_ISSUE",
    ("github", "comment_issue"): "GITHUB_CREATE_AN_ISSUE_COMMENT",
    ("slack", "post_message"): "SLACK_SENDS_A_MESSAGE_TO_A_SLACK_CHANNEL",
    ("notion", "search"): "NOTION_SEARCH_NOTION_PAGE",
    ("notion", "append_block"): "NOTION_APPEND_BLOCK_CHILDREN",
    ("stripe", "get_balance"): "STRIPE_RETRIEVE_BALANCE",
    ("stripe", "list_customers"): "STRIPE_LIST_CUSTOMERS",
    ("stripe", "create_payment_link"): "STRIPE_CREATE_A_PAYMENT_LINK",
}

POPULAR_TOOLKITS: list[dict[str, str]] = [
    {"slug": "gmail", "name": "Gmail", "category": "Email & Comms", "description": "Read, search, and send Gmail messages."},
    {"slug": "googlecalendar", "name": "Google Calendar", "category": "Productivity", "description": "Check agenda and create calendar events."},
    {"slug": "outlook", "name": "Outlook", "category": "Email & Comms", "description": "Manage Microsoft Outlook mail and calendar."},
    {"slug": "github", "name": "GitHub", "category": "Dev", "description": "Repos, issues, pull requests, and releases."},
    {"slug": "slack", "name": "Slack", "category": "Email & Comms", "description": "Send messages and monitor Slack channels."},
    {"slug": "notion", "name": "Notion", "category": "Docs & Storage", "description": "Search pages, databases, and append notes."},
    {"slug": "stripe", "name": "Stripe", "category": "Finance", "description": "Balances, customers, invoices, and payment links."},
    {"slug": "linear", "name": "Linear", "category": "Dev", "description": "Manage engineering issues, cycles, and roadmaps."},
    {"slug": "jira", "name": "Jira", "category": "Dev", "description": "Track sprints, tickets, and Agile boards."},
    {"slug": "hubspot", "name": "HubSpot", "category": "CRM & Sales", "description": "CRM contacts, deals, and outreach pipelines."},
    {"slug": "googledrive", "name": "Google Drive", "category": "Docs & Storage", "description": "Search, organize, and share Drive files."},
    {"slug": "discord", "name": "Discord", "category": "Email & Comms", "description": "Post community updates and read channels."},
    {"slug": "shopify", "name": "Shopify", "category": "CRM & Sales", "description": "Orders, products, inventory, and store analytics."},
    {"slug": "figma", "name": "Figma", "category": "Dev", "description": "Inspect design files, frames, and comments."},
    {"slug": "airtable", "name": "Airtable", "category": "Productivity", "description": "Query and update Airtable bases and tables."},
    {"slug": "trello", "name": "Trello", "category": "Productivity", "description": "Create cards and manage Kanban boards."},
    {"slug": "asana", "name": "Asana", "category": "Productivity", "description": "Assign tasks and track team projects."},
    {"slug": "salesforce", "name": "Salesforce", "category": "CRM & Sales", "description": "Enterprise leads, accounts, and opportunities."},
    {"slug": "zendesk", "name": "Zendesk", "category": "CRM & Sales", "description": "Triage support tickets and customer replies."},
    {"slug": "intercom", "name": "Intercom", "category": "CRM & Sales", "description": "Manage live customer chats and contacts."},
    {"slug": "dropbox", "name": "Dropbox", "category": "Docs & Storage", "description": "Browse and sync cloud folders."},
    {"slug": "googledocs", "name": "Google Docs", "category": "Docs & Storage", "description": "Read and draft Google Docs documents."},
    {"slug": "googlesheets", "name": "Google Sheets", "category": "Docs & Storage", "description": "Read and append rows in spreadsheets."},
    {"slug": "whatsapp", "name": "WhatsApp", "category": "Email & Comms", "description": "Send and track WhatsApp Business messages."},
    {"slug": "telegram", "name": "Telegram", "category": "Email & Comms", "description": "Bot alerts and Telegram channel updates."},
    {"slug": "twitter", "name": "X (Twitter)", "category": "CRM & Sales", "description": "Monitor mentions and publish posts."},
    {"slug": "linkedin", "name": "LinkedIn", "category": "CRM & Sales", "description": "Publish posts and track company updates."},
    {"slug": "youtube", "name": "YouTube", "category": "CRM & Sales", "description": "Analytics, comments, and video metadata."},
    {"slug": "vercel", "name": "Vercel", "category": "Dev", "description": "Deployments, domains, and project logs."},
    {"slug": "supabase", "name": "Supabase", "category": "Dev", "description": "Postgres tables, auth users, and storage."},
    {"slug": "cloudflare", "name": "Cloudflare", "category": "Dev", "description": "DNS records, Workers, and traffic analytics."},
    {"slug": "postgres", "name": "PostgreSQL", "category": "Dev", "description": "Read-only queries and schema inspection."},
]


def _hub_path(data_dir: Path) -> Path:
    return data_dir / "oauth_hub.json"


def _load_hub(data_dir: Path) -> dict[str, str]:
    p = _hub_path(data_dir)
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def get_hub_status(data_dir: Path) -> dict[str, Any]:
    cfg = _load_hub(data_dir)
    key = cfg.get("api_key", "")
    return {
        "configured": bool(key),
        "provider": "composio",
        "user_id": cfg.get("user_id") or "monobot_owner",
        "hint": f"{key[:4]}...{key[-4:]}" if len(key) >= 10 else ("Saved" if key else ""),
    }


def validate_hub_key(api_key: str) -> None:
    key = api_key.strip()
    if len(key) < 8:
        raise ValueError("Composio API key must be at least 8 characters")
    with httpx.Client(timeout=12.0) as client:
        r = client.get(f"{COMPOSIO_BASE}/toolkits", params={"limit": 1}, headers=_headers(key))
    if r.status_code in (401, 403):
        raise ValueError("Invalid Composio API key — copy your Project API Key from https://platform.composio.dev/")
    if r.status_code >= 400:
        raise ValueError(f"Composio validation error ({r.status_code})")


def save_hub_key(data_dir: Path, api_key: str, user_id: str = "monobot_owner") -> dict[str, Any]:
    key = api_key.strip()
    if len(key) < 8:
        raise ValueError("Composio API key must be at least 8 characters")
    p = _hub_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    p.write_text(json.dumps({"api_key": key, "user_id": user_id or "monobot_owner"}, indent=2), encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass
    return get_hub_status(data_dir)


def clear_hub_key(data_dir: Path) -> None:
    p = _hub_path(data_dir)
    if p.exists():
        p.unlink()


def _headers(api_key: str) -> dict[str, str]:
    return {"x-api-key": api_key, "Content-Type": "application/json", "User-Agent": "Monobot/1.0"}


def _normalize_category(raw_cat: str) -> str:
    low = (raw_cat or "").lower()
    if any(k in low for k in ("dev", "code", "git", "eng", "infra", "cloud", "data")):
        return "Dev"
    if any(k in low for k in ("mail", "comm", "chat", "messag", "social")):
        return "Email & Comms"
    if any(k in low for k in ("crm", "sale", "market", "support", "ecom")):
        return "CRM & Sales"
    if any(k in low for k in ("doc", "file", "stor", "drive", "wiki", "note")):
        return "Docs & Storage"
    if any(k in low for k in ("fin", "pay", "account", "bill")):
        return "Finance"
    return "Productivity"


def fetch_toolkits(
    data_dir: Path,
    db: Any,
    query: str = "",
    category: str = "",
    limit: int = 80,
    force_refresh: bool = False,
) -> dict[str, Any]:
    cfg = _load_hub(data_dir)
    api_key = cfg.get("api_key", "")
    ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    source = "curated"

    with db.tx(write=False) as c:
        cached_count = c.execute("SELECT COUNT(*) FROM toolkit_cache").fetchone()[0]

    if api_key and (force_refresh or cached_count < 40):
        try:
            with httpx.Client(timeout=15.0) as client:
                r = client.get(f"{COMPOSIO_BASE}/toolkits", params={"limit": 250}, headers=_headers(api_key))
            if r.status_code < 400:
                items = (r.json() or {}).get("items") or []
                if items:
                    with db.tx(write=True) as c:
                        for tk in items:
                            slug = str(tk.get("slug") or "").strip().lower()
                            if not slug:
                                continue
                            name = str(tk.get("name") or slug.title())
                            meta = tk.get("meta") or {}
                            cats = meta.get("categories") or tk.get("categories") or []
                            cat_raw = str(cats[0].get("name") if cats and isinstance(cats[0], dict) else (cats[0] if cats else ""))
                            cat = _normalize_category(cat_raw)
                            desc = str(meta.get("description") or tk.get("description") or f"Connect {name} via 1-Click OAuth.")[:180]
                            logo = str(meta.get("logo") or f"https://logos.composio.dev/api/{slug}")
                            c.execute(
                                """INSERT INTO toolkit_cache (slug, name, category, description, logo, updated_at)
                                   VALUES (?, ?, ?, ?, ?, ?)
                                   ON CONFLICT(slug) DO UPDATE SET name=excluded.name, category=excluded.category, description=excluded.description, logo=excluded.logo, updated_at=excluded.updated_at""",
                                (slug, name, cat, desc, logo, ts),
                            )
                    source = "composio_live"
        except Exception:
            pass

    merged: dict[str, dict[str, str]] = {}
    for pt in POPULAR_TOOLKITS:
        s = pt["slug"]
        merged[s] = {**pt, "logo": f"https://logos.composio.dev/api/{s}"}

    with db.tx(write=False) as c:
        for row in c.execute("SELECT slug, name, category, description, logo FROM toolkit_cache ORDER BY name").fetchall():
            source = "composio_live" if api_key else source
            merged[row["slug"]] = dict(row)

    all_items = list(merged.values())
    q = query.strip().lower()
    cat_f = category.strip()
    filtered = [
        it
        for it in all_items
        if (not cat_f or cat_f == "All" or it["category"] == cat_f)
        and (not q or q in it["slug"].lower() or q in it["name"].lower() or q in it["description"].lower())
    ]
    return {"items": filtered[:limit], "total": len(all_items), "matched": len(filtered), "source": source}


def create_oauth_link(data_dir: Path, connector_id: str, callback_url: str = "") -> dict[str, Any]:
    cid = connector_id.strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]{2,64}", cid):
        raise ValueError(f"Invalid connector slug: {connector_id}")
    cfg = _load_hub(data_dir)
    api_key = cfg.get("api_key", "")
    if not api_key:
        raise ValueError("1-Click OAuth Hub is not configured")
    user_id = cfg.get("user_id") or "monobot_owner"
    slug = TOOLKIT_MAP.get(cid, cid)
    headers = _headers(api_key)

    with httpx.Client(timeout=15.0) as client:
        r_cfg = client.get(f"{COMPOSIO_BASE}/auth_configs", params={"toolkit_slug": slug}, headers=headers)
        if r_cfg.status_code >= 400:
            raise RuntimeError(f"Composio auth_configs error {r_cfg.status_code}: {r_cfg.text[:200]}")
        items = (r_cfg.json() or {}).get("items") or []
        if items:
            auth_config_id = items[0].get("id")
        else:
            r_new = client.post(
                f"{COMPOSIO_BASE}/auth_configs",
                headers=headers,
                json={"toolkit": {"slug": slug}, "type": "use_composio_managed_auth"},
            )
            if r_new.status_code >= 400:
                raise RuntimeError(f"Composio create auth_config error {r_new.status_code}: {r_new.text[:200]}")
            auth_config_id = (r_new.json() or {}).get("auth_config", {}).get("id") or (r_new.json() or {}).get("id")
        if not auth_config_id:
            raise RuntimeError(f"Could not resolve auth_config_id for {slug}")

        link_body: dict[str, Any] = {"auth_config_id": auth_config_id, "user_id": user_id}
        if callback_url:
            link_body["callback_url"] = callback_url
        r_link = client.post(f"{COMPOSIO_BASE}/connected_accounts/link", headers=headers, json=link_body)
        if r_link.status_code >= 400:
            raise RuntimeError(f"Composio link error {r_link.status_code}: {r_link.text[:200]}")
        d = r_link.json() or {}
        return {
            "redirect_url": str(d.get("redirect_url") or d.get("redirectUrl") or ""),
            "connected_account_id": str(d.get("connected_account_id") or d.get("id") or ""),
        }


def sync_connected_accounts(data_dir: Path) -> list[dict[str, str]]:
    cfg = _load_hub(data_dir)
    api_key = cfg.get("api_key", "")
    if not api_key:
        return []
    user_id = cfg.get("user_id") or "monobot_owner"
    headers = _headers(api_key)
    rev = {v: k for k, v in TOOLKIT_MAP.items()}
    active: list[dict[str, str]] = []

    with httpx.Client(timeout=15.0) as client:
        r = client.get(f"{COMPOSIO_BASE}/connected_accounts", params={"user_ids": user_id}, headers=headers)
        if r.status_code >= 400:
            raise RuntimeError(f"Composio sync error {r.status_code}: {r.text[:200]}")
        for item in (r.json() or {}).get("items") or []:
            tk = str((item.get("toolkit") or {}).get("slug") or item.get("toolkit_slug") or "").lower()
            status = str(item.get("status") or "").upper()
            if tk and status in ("ACTIVE", "CONNECTED", "INITIALIZED"):
                cid = rev.get(tk, tk)
                name = str((item.get("toolkit") or {}).get("name") or cid.replace("_", " ").title())
                active.append({"id": cid, "slug": tk, "name": name, "status": "connected"})
    return active


def _map_arguments(connector_id: str, action: str, params: dict[str, Any]) -> dict[str, Any]:
    if connector_id in ("gmail", "outlook") and action == "send_email":
        return {
            "recipient_email": params.get("to") or params.get("recipient_email") or "",
            "subject": params.get("subject") or "",
            "body": params.get("body") or "",
        }
    if connector_id == "github" and action == "create_issue":
        repo = str(params.get("repo") or "")
        owner, name = repo.split("/", 1) if "/" in repo else ("", repo)
        return {"owner": owner, "repo": name, "title": params.get("title") or "", "body": params.get("body") or ""}
    return dict(params)


def execute_oauth_action(
    data_dir: Path,
    connector_id: str,
    action: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    cfg = _load_hub(data_dir)
    api_key = cfg.get("api_key", "")
    if not api_key:
        raise ValueError("1-Click OAuth Hub is not configured")
    tool_slug = TOOL_SLUGS.get((connector_id, action)) or action.upper()
    user_id = cfg.get("user_id") or "monobot_owner"
    args = _map_arguments(connector_id, action, params)
    with httpx.Client(timeout=20.0) as client:
        r = client.post(
            f"{COMPOSIO_BASE}/tools/execute/{tool_slug}",
            headers=_headers(api_key),
            json={"user_id": user_id, "arguments": args},
        )
    if r.status_code >= 400:
        raise RuntimeError(f"Composio execute error {r.status_code}: {r.text[:240]}")
    d = r.json() if r.text else {}
    return {
        "provider": "composio_oauth",
        "tool": tool_slug,
        "receipt_id": str(d.get("log_id") or d.get("execution_id") or f"oauth_{tool_slug.lower()}"),
        "data": d.get("data", d),
    }
