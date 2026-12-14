"""Web Push (VAPID) notifications for iOS Home-Screen PWA & Android Chrome (zero Apple license)."""

from __future__ import annotations

import base64
import json
import threading
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from .db import Database, new_id, now_iso


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _ensure_vapid_keys(data_dir: Path) -> dict[str, str]:
    path = data_dir / "vapid_keys.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("public_key") and data.get("private_key"):
                return data
        except Exception:
            pass
    vapid = Vapid()
    vapid.generate_keys()
    raw_pub = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    priv_pem = vapid.private_pem().decode("utf-8")
    data = {
        "public_key": _b64url(raw_pub),
        "private_key": priv_pem,
        "subject": "mailto:notifications@monobot.local",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return data


def get_vapid_public_key(data_dir: Path) -> str:
    return _ensure_vapid_keys(data_dir)["public_key"]


def save_subscription(
    db: Database,
    endpoint: str,
    p256dh: str,
    auth: str,
    device: str = "",
) -> dict[str, Any]:
    ts = now_iso()
    sid = new_id("push")
    with db.tx(write=True) as c:
        c.execute(
            """INSERT INTO push_subscriptions (id, endpoint, p256dh, auth, device, created_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(endpoint) DO UPDATE SET
                 p256dh = excluded.p256dh,
                 auth = excluded.auth,
                 device = excluded.device""",
            (sid, endpoint, p256dh, auth, device[:120], ts),
        )
        row = c.execute(
            "SELECT id, endpoint, device, created_at FROM push_subscriptions WHERE endpoint = ?",
            (endpoint,),
        ).fetchone()
    return dict(row) if row else {"id": sid, "endpoint": endpoint, "device": device, "created_at": ts}


def delete_subscription(db: Database, endpoint: str) -> None:
    with db.tx(write=True) as c:
        c.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))


def subscription_count(db: Database) -> int:
    with db.tx(write=False) as c:
        return int(c.execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0])


def send_push_sync(
    data_dir: Path,
    db: Database,
    title: str,
    body: str,
    url: str = "/",
    tag: str = "monobot",
) -> int:
    with db.tx(write=False) as c:
        rows = [
            dict(r)
            for r in c.execute(
                "SELECT id, endpoint, p256dh, auth FROM push_subscriptions"
            ).fetchall()
        ]
    if not rows:
        return 0
    keys = _ensure_vapid_keys(data_dir)
    payload = json.dumps({"title": title[:80], "body": body[:200], "url": url, "tag": tag})
    sent = 0
    expired: list[str] = []
    for sub in rows:
        try:
            webpush(
                subscription_info={
                    "endpoint": sub["endpoint"],
                    "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
                },
                data=payload,
                vapid_private_key=keys["private_key"],
                vapid_claims={"sub": keys["subject"]},
                ttl=3600,
            )
            sent += 1
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):
                expired.append(sub["endpoint"])
        except Exception:
            pass
    if expired:
        with db.tx(write=True) as c:
            for ep in expired:
                c.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (ep,))
    return sent


def send_push_async(
    data_dir: Path,
    db: Database,
    title: str,
    body: str,
    url: str = "/",
    tag: str = "monobot",
) -> None:
    def _run() -> None:
        try:
            send_push_sync(data_dir, db, title, body, url=url, tag=tag)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()
