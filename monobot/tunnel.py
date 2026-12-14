"""Zero-account public HTTPS tunnel helpers, LAN IP detector, and pure-Python SVG QR note."""

from __future__ import annotations

import atexit
import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Any

TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.I)
LOCALHOST_RUN_RE = re.compile(r"https://[a-z0-9-]+\.lhr\.life", re.I)
PINGGY_RE = re.compile(r"https://[a-z0-9-]+\.(?:run\.pinggy-free\.link|free\.pinggy\.net)", re.I)


def get_lan_ip() -> str:
    """Best-effort detection of local LAN IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def detect_tunnel_tools() -> dict[str, bool]:
    return {
        "cloudflared": shutil.which("cloudflared") is not None,
        "ssh": shutil.which("ssh") is not None,
        "tailscale": shutil.which("tailscale") is not None,
    }


class QuickTunnel:
    """Starts a zero-account public HTTPS tunnel via Pinggy (zero WAF) or cloudflared Quick Tunnel."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.proc: subprocess.Popen[str] | None = None
        self.url: str = ""
        self.provider: str = ""
        self.error: str = ""
        self._thread: threading.Thread | None = None
        atexit.register(self.stop)

    def start(self, timeout: float = 18.0) -> dict[str, Any]:
        if self.url and self.proc and self.proc.poll() is None:
            return {"ok": True, "url": self.url, "provider": self.provider}

        self.stop()
        self.error = ""
        tools = detect_tunnel_tools()

        if tools["ssh"]:
            cmd = [
                "ssh",
                "-o",
                "StrictHostKeyChecking=accept-new",
                "-o",
                "ServerAliveInterval=30",
                "-p",
                "443",
                "-R",
                f"0:127.0.0.1:{self.port}",
                "a.pinggy.io",
            ]
            pattern = PINGGY_RE
            provider = "pinggy"
        elif tools["cloudflared"]:
            cmd = [
                "cloudflared",
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{self.port}",
            ]
            pattern = TRYCLOUDFLARE_RE
            provider = "cloudflared-quick"
        else:
            self.error = "Neither ssh nor cloudflared is installed for zero-account tunneling."
            return {"ok": False, "url": "", "provider": "", "error": self.error}

        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            self.provider = provider
        except OSError as exc:
            self.error = str(exc)
            return {"ok": False, "url": "", "provider": "", "error": self.error}

        found = threading.Event()

        def reader() -> None:
            assert self.proc is not None and self.proc.stdout is not None
            for line in self.proc.stdout:
                m = pattern.search(line)
                if m and not self.url:
                    self.url = m.group(0).rstrip("/")
                    found.set()

        self._thread = threading.Thread(target=reader, daemon=True)
        self._thread.start()
        found.wait(timeout=timeout)

        if not self.url:
            if self.proc.poll() is not None:
                self.error = f"{provider} exited early (code {self.proc.returncode})"
            else:
                self.error = f"Timed out waiting for {provider} HTTPS URL"
            return {"ok": False, "url": "", "provider": provider, "error": self.error}

        return {"ok": True, "url": self.url, "provider": provider}

    def stop(self) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self.url = ""
        self.provider = ""
        time.sleep(0.02)
