"""Official direct provider executors for Monobot (Gmail SMTP/Resend, GitHub, Slack, Notion, Stripe).

Tokens are stored locally on the user's private Monobot host with chmod 0600 and NEVER
exposed to chat or GET /api/state. Credit cards are NEVER stored here (Muse Vault only).
"""

from __future__ import annotations

import json
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import httpx

from . import web_price

SUPPORTED_DIRECT_CONNECTORS: tuple[str, ...] = ("gmail", "github", "slack", "notion", "stripe")

READ_ACTIONS: dict[str, set[str]] = {
    "gmail": set(),
    "github": {"list_repos"},
    "slack": set(),
    "notion": {"search"},
    "stripe": {"get_balance", "list_customers"},
}

WRITE_ACTIONS: dict[str, set[str]] = {
    "gmail": {"send_email"},
    "github": {"create_issue", "comment_issue"},
    "slack": {"post_message"},
    "notion": {"append_block"},
    "stripe": {"create_payment_link"},
}


def _tokens_path(data_dir: Path) -> Path:
    return data_dir / "connector_tokens.json"


def _load_all(data_dir: Path) -> dict[str, dict[str, str]]:
    p = _tokens_path(data_dir)
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _save_all(data_dir: Path, store: dict[str, dict[str, str]]) -> None:
    p = _tokens_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    p.write_text(json.dumps(store, indent=2), encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass


def get_direct_status(data_dir: Path) -> dict[str, dict[str, Any]]:
    store = _load_all(data_dir)
    out: dict[str, dict[str, Any]] = {}
    for cid in SUPPORTED_DIRECT_CONNECTORS:
        entry = store.get(cid) or {}
        tok = entry.get("token", "")
        out[cid] = {
            "configured": bool(tok),
            "account": entry.get("account", ""),
            "hint": f"{tok[:4]}...{tok[-3:]}" if len(tok) >= 10 else ("Saved" if tok else ""),
        }
    return out


def save_connector_token(data_dir: Path, connector_id: str, token: str, account: str = "") -> dict[str, Any]:
    if connector_id not in SUPPORTED_DIRECT_CONNECTORS:
        raise ValueError(f"Unsupported direct connector: {connector_id}")
    tok = token.strip()
    if len(tok) < 6:
        raise ValueError("Token must be at least 6 characters")
    acct = account.strip()
    if connector_id == "gmail":
        if not acct or "@" not in acct:
            raise ValueError("Gmail/Resend requires a valid sender email")
    if connector_id == "slack" and tok.startswith(("http://", "https://")):
        web_price.validate_public_url(tok)
    store = _load_all(data_dir)
    store[connector_id] = {"token": tok, "account": acct}
    _save_all(data_dir, store)
    return get_direct_status(data_dir)[connector_id]


def clear_connector_token(data_dir: Path, connector_id: str) -> None:
    store = _load_all(data_dir)
    if connector_id in store:
        del store[connector_id]
        _save_all(data_dir, store)


def is_write_action(connector_id: str, action: str) -> bool:
    if connector_id in READ_ACTIONS and action in READ_ACTIONS[connector_id]:
        return False
    if connector_id in WRITE_ACTIONS and action in WRITE_ACTIONS[connector_id]:
        return True
    return True


def execute_provider_action(
    data_dir: Path,
    connector_id: str,
    action: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    entry = _load_all(data_dir).get(connector_id) or {}
    token = entry.get("token", "")
    account = entry.get("account", "")
    if not token:
        raise ValueError(f"No Direct API token configured for {connector_id}")

    if connector_id == "gmail":
        if action != "send_email":
            raise ValueError(f"Unsupported gmail action: {action}")
        to_addr = str(params.get("to") or "").strip()
        subject = str(params.get("subject") or "").strip()
        body = str(params.get("body") or "").strip()
        if not to_addr or "@" not in to_addr:
            raise ValueError("Valid 'to' email address required")
        if not subject or not body:
            raise ValueError("'subject' and 'body' required")
        if token.startswith("re_"):
            with httpx.Client(timeout=15.0) as client:
                r = client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "Monobot/1.0"},
                    json={"from": account, "to": [to_addr], "subject": subject, "text": body},
                )
            if r.status_code >= 400:
                raise RuntimeError(f"Resend API error {r.status_code}: {r.text[:240]}")
            data = r.json() if r.text else {}
            return {"provider": "resend", "receipt_id": str(data.get("id") or "resend_ok"), "to": to_addr}
        msg = EmailMessage()
        msg["From"] = account
        msg["To"] = to_addr
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as smtp:
            smtp.login(account, token.replace(" ", ""))
            smtp.send_message(msg)
        return {"provider": "gmail_smtp", "receipt_id": f"smtp_{to_addr}", "to": to_addr}

    if connector_id == "github":
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "Monobot/1.0",
        }
        with httpx.Client(timeout=15.0) as client:
            if action == "list_repos":
                r = client.get("https://api.github.com/user/repos?per_page=10&sort=updated", headers=headers)
                if r.status_code >= 400:
                    raise RuntimeError(f"GitHub API error {r.status_code}: {r.text[:200]}")
                repos = [{"full_name": x.get("full_name"), "private": x.get("private"), "url": x.get("html_url")} for x in r.json()]
                return {"provider": "github", "repos": repos}
            if action == "create_issue":
                repo = str(params.get("repo") or "").strip()
                title = str(params.get("title") or "").strip()
                body = str(params.get("body") or "")
                if "/" not in repo or not title:
                    raise ValueError("'repo' (owner/name) and 'title' required")
                r = client.post(f"https://api.github.com/repos/{repo}/issues", headers=headers, json={"title": title, "body": body})
                if r.status_code >= 400:
                    raise RuntimeError(f"GitHub API error {r.status_code}: {r.text[:200]}")
                d = r.json()
                return {"provider": "github", "receipt_id": f"gh_issue_{d.get('number')}", "url": d.get("html_url", "")}
            if action == "comment_issue":
                repo = str(params.get("repo") or "").strip()
                num = int(params.get("issue_number") or 0)
                body = str(params.get("body") or "").strip()
                if "/" not in repo or num <= 0 or not body:
                    raise ValueError("'repo', 'issue_number', and 'body' required")
                r = client.post(f"https://api.github.com/repos/{repo}/issues/{num}/comments", headers=headers, json={"body": body})
                if r.status_code >= 400:
                    raise RuntimeError(f"GitHub API error {r.status_code}: {r.text[:200]}")
                d = r.json()
                return {"provider": "github", "receipt_id": f"gh_comment_{d.get('id')}", "url": d.get("html_url", "")}
        raise ValueError(f"Unsupported github action: {action}")

    if connector_id == "slack":
        if action != "post_message":
            raise ValueError(f"Unsupported slack action: {action}")
        text = str(params.get("text") or "").strip()
        if not text:
            raise ValueError("'text' required")
        with httpx.Client(timeout=15.0) as client:
            if token.startswith("https://"):
                safe_url = web_price.validate_public_url(token)
                r = client.post(safe_url, json={"text": text})
                if r.status_code >= 400:
                    raise RuntimeError(f"Slack webhook error {r.status_code}: {r.text[:200]}")
                return {"provider": "slack_webhook", "receipt_id": "slack_webhook_ok"}
            channel = str(params.get("channel") or account or "").strip()
            if not channel:
                raise ValueError("'channel' required for Slack Bot Token")
            r = client.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"channel": channel, "text": text},
            )
            d = r.json()
            if r.status_code >= 400 or not d.get("ok"):
                raise RuntimeError(f"Slack API error: {d.get('error', r.text[:200])}")
            return {"provider": "slack_api", "receipt_id": str(d.get("ts") or "slack_ok"), "channel": channel}

    if connector_id == "notion":
        headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": "2022-06-28",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=15.0) as client:
            if action == "search":
                q = str(params.get("query") or "")
                r = client.post("https://api.notion.com/v1/search", headers=headers, json={"query": q, "page_size": 10})
                if r.status_code >= 400:
                    raise RuntimeError(f"Notion API error {r.status_code}: {r.text[:200]}")
                return {"provider": "notion", "results": len(r.json().get("results", []))}
            if action == "append_block":
                block_id = str(params.get("block_id") or "").strip()
                text = str(params.get("text") or "").strip()
                if not block_id or not text:
                    raise ValueError("'block_id' and 'text' required")
                r = client.patch(
                    f"https://api.notion.com/v1/blocks/{block_id}/children",
                    headers=headers,
                    json={"children": [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]}}]},
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"Notion API error {r.status_code}: {r.text[:200]}")
                return {"provider": "notion", "receipt_id": f"notion_{block_id[:8]}"}
        raise ValueError(f"Unsupported notion action: {action}")

    if connector_id == "stripe":
        headers = {"Authorization": f"Bearer {token}"}
        with httpx.Client(timeout=15.0) as client:
            if action == "get_balance":
                r = client.get("https://api.stripe.com/v1/balance", headers=headers)
                if r.status_code >= 400:
                    raise RuntimeError(f"Stripe API error {r.status_code}: {r.text[:200]}")
                return {"provider": "stripe", "balance": r.json()}
            if action == "list_customers":
                r = client.get("https://api.stripe.com/v1/customers?limit=10", headers=headers)
                if r.status_code >= 400:
                    raise RuntimeError(f"Stripe API error {r.status_code}: {r.text[:200]}")
                return {"provider": "stripe", "customers": r.json().get("data", [])}
            if action == "create_payment_link":
                price_id = str(params.get("price_id") or "").strip()
                if not price_id:
                    raise ValueError("'price_id' required")
                r = client.post(
                    "https://api.stripe.com/v1/payment_links",
                    headers=headers,
                    data={"line_items[0][price]": price_id, "line_items[0][quantity]": "1"},
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"Stripe API error {r.status_code}: {r.text[:200]}")
                d = r.json()
                return {"provider": "stripe", "receipt_id": d.get("id", "plink_ok"), "url": d.get("url", "")}
        raise ValueError(f"Unsupported stripe action: {action}")

    raise ValueError(f"Unsupported direct connector: {connector_id}")
