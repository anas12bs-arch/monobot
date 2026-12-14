"""Live Headless Chrome webpage vision + product/price extraction (SSRF-safe, no CAPTCHA bypass)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .db import Database, new_id, now_iso
from .web_price import fetch_product_price, validate_public_url

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
    "chromium-browser",
]


def find_chrome_binary() -> str | None:
    for cand in CHROME_CANDIDATES:
        if cand.startswith("/"):
            if Path(cand).exists():
                return cand
        else:
            found = shutil.which(cand)
            if found:
                return found
    return None


def capture_webpage(db: Database, url: str, room_type: str = "bot", room_id: str = "bot_chief") -> dict[str, Any]:
    """Fetch public page metadata + capture a real headless Chrome screenshot into SQLite attachments."""
    safe_url = validate_public_url(url)
    info = fetch_product_price(safe_url)

    screenshot_file: dict[str, Any] | None = None
    chrome = find_chrome_binary()
    if chrome:
        with tempfile.TemporaryDirectory() as tmpdir:
            shot_path = Path(tmpdir) / "capture.png"
            cmd = [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--hide-scrollbars",
                "--window-size=1280,800",
                "--virtual-time-budget=3500",
                f"--screenshot={shot_path}",
                safe_url,
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=16, check=False)
                if proc.returncode == 0 and shot_path.exists() and shot_path.stat().st_size > 500:
                    data = shot_path.read_bytes()
                    fid = new_id("file")
                    ts = now_iso()
                    fname = f"web-capture-{fid[-6:]}.png"
                    with db.tx(write=True) as c:
                        c.execute(
                            """INSERT INTO attachments (id, room_type, room_id, message_id, filename, mime, size, content, created_at)
                               VALUES (?, ?, ?, NULL, ?, 'image/png', ?, ?, ?)""",
                            (fid, room_type, room_id, fname, len(data), data, ts),
                        )
                    screenshot_file = {
                        "id": fid,
                        "filename": fname,
                        "mime": "image/png",
                        "size": len(data),
                        "url": f"/api/files/{fid}",
                    }
            except Exception:
                screenshot_file = None

    return {
        "product": info,
        "screenshot": screenshot_file,
        "chrome_used": bool(screenshot_file),
    }
