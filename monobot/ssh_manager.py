"""Universal SSH server manager using system OpenSSH (zero extra dependencies)."""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from .db import Database, new_id, now_iso

HOST_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,252}$")
USER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9._-]{0,63}$")
ALIAS_RE = re.compile(r"^.{1,60}$")

# Safe, read-only vitals snippet
VITALS_CMD = (
    "echo HOST=$(hostname); "
    "echo UP=$(uptime -p 2>/dev/null || uptime); "
    "echo LOAD=$(cat /proc/loadavg 2>/dev/null | awk '{print $1\" \"$2\" \"$3}'); "
    "echo MEM=$(free -m 2>/dev/null | awk '/Mem:/ {print $3\"/\"$2\" MB\"}'); "
    "echo DISK=$(df -h / 2>/dev/null | awk 'NR==2 {print $3\"/\"$2\" (\"$5\")\"}'); "
    "echo OS=$(grep PRETTY_NAME /etc/os-release 2>/dev/null | cut -d= -f2 | tr -d '\"')"
)


def validate_ssh_target(host: str, username: str, port: int, key_path: str = "") -> None:
    if not HOST_RE.match(host):
        raise HTTPException(422, "Invalid SSH hostname or IP address")
    if not USER_RE.match(username):
        raise HTTPException(422, "Invalid SSH username")
    if not (1 <= int(port) <= 65535):
        raise HTTPException(422, "SSH port must be between 1 and 65535")
    if key_path:
        kp = key_path.strip()
        if any(ch in kp for ch in ("\n", "\r", "\x00")):
            raise HTTPException(422, "Invalid SSH key path")
        if kp.startswith("-"):
            raise HTTPException(422, "SSH key path cannot start with '-'")


def _build_ssh_args(server: dict[str, Any]) -> list[str]:
    args = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-p",
        str(int(server["port"])),
    ]
    key_path = (server.get("key_path") or "").strip()
    if key_path:
        expanded = str(Path(key_path).expanduser())
        args.extend(["-i", expanded])
    args.append(f"{server['username']}@{server['host']}")
    return args


def run_ssh_command(server: dict[str, Any], command: str, timeout: int = 20) -> dict[str, Any]:
    """Execute an explicit command on a configured SSH server."""
    validate_ssh_target(server["host"], server["username"], int(server["port"]), server.get("key_path", ""))
    cmd_text = command.strip()
    if not cmd_text:
        raise HTTPException(422, "Command cannot be empty")
    if len(cmd_text) > 2000:
        raise HTTPException(422, "Command too long (max 2000 chars)")

    args = _build_ssh_args(server) + [cmd_text]
    started = time.time()
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
        elapsed_ms = int((time.time() - started) * 1000)
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": (proc.stdout or "")[:12000],
            "stderr": (proc.stderr or "")[:4000],
            "elapsed_ms": elapsed_ms,
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": f"SSH command timed out after {timeout}s",
            "elapsed_ms": int((time.time() - started) * 1000),
        }
    except FileNotFoundError:
        return {
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": "OpenSSH client ('ssh') is not installed on this machine.",
            "elapsed_ms": 0,
        }


def parse_vitals(stdout: str) -> dict[str, str]:
    vitals: dict[str, str] = {}
    for line in stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            key = k.strip().lower()
            if key in ("host", "up", "load", "mem", "disk", "os"):
                vitals[key] = v.strip()
    return vitals


def test_and_fetch_vitals(db: Database, server_id: str) -> dict[str, Any]:
    with db.tx(write=False) as c:
        row = c.execute("SELECT * FROM ssh_servers WHERE id = ?", (server_id,)).fetchone()
        if not row:
            raise HTTPException(404, "SSH server not found")
        server = dict(row)

    res = run_ssh_command(server, VITALS_CMD, timeout=12)
    vitals = parse_vitals(res["stdout"]) if res["ok"] else {}
    status = "online" if res["ok"] else "offline"
    ts = now_iso()

    with db.tx(write=True) as c:
        c.execute(
            "UPDATE ssh_servers SET last_status = ?, last_checked = ?, last_vitals = ? WHERE id = ?",
            (status, ts, json.dumps(vitals), server_id),
        )
        # Update global ssh connector badge
        online_count = c.execute(
            "SELECT COUNT(*) FROM ssh_servers WHERE last_status = 'online'"
        ).fetchone()[0]
        total_count = c.execute("SELECT COUNT(*) FROM ssh_servers").fetchone()[0]
        if total_count > 0:
            c.execute(
                "UPDATE connectors SET status = ?, account_label = ?, updated_at = ? WHERE id = 'ssh'",
                (
                    "connected" if online_count > 0 else "disconnected",
                    f"{online_count}/{total_count} online",
                    ts,
                ),
            )

    return {
        "id": server_id,
        "status": status,
        "vitals": vitals,
        "checked_at": ts,
        "elapsed_ms": res["elapsed_ms"],
        "stderr": res["stderr"],
    }


def list_servers(db: Database) -> list[dict[str, Any]]:
    with db.tx(write=False) as c:
        rows = c.execute("SELECT * FROM ssh_servers ORDER BY created_at DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["last_vitals"] = json.loads(d["last_vitals"] or "{}")
        except json.JSONDecodeError:
            d["last_vitals"] = {}
        out.append(d)
    return out


def create_server(
    db: Database,
    alias: str,
    host: str,
    username: str,
    port: int = 22,
    key_path: str = "",
    notes: str = "",
) -> dict[str, Any]:
    alias = alias.strip()
    host = host.strip()
    username = username.strip()
    if not ALIAS_RE.match(alias):
        raise HTTPException(422, "Alias must be 1-60 characters")
    validate_ssh_target(host, username, int(port), key_path)
    sid = new_id("ssh")
    ts = now_iso()
    with db.tx(write=True) as c:
        c.execute(
            """INSERT INTO ssh_servers
               (id, alias, host, username, port, key_path, notes, last_status, last_checked, last_vitals, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'unknown', '', '{}', ?)""",
            (sid, alias, host, username, int(port), key_path.strip(), notes.strip(), ts),
        )
        total = c.execute("SELECT COUNT(*) FROM ssh_servers").fetchone()[0]
        c.execute(
            "UPDATE connectors SET account_label = ?, updated_at = ? WHERE id = 'ssh'",
            (f"{total} saved", ts),
        )
    return {
        "id": sid,
        "alias": alias,
        "host": host,
        "username": username,
        "port": int(port),
        "key_path": key_path.strip(),
        "notes": notes.strip(),
        "last_status": "unknown",
        "last_checked": "",
        "last_vitals": {},
        "created_at": ts,
    }


def delete_server(db: Database, server_id: str) -> None:
    ts = now_iso()
    with db.tx(write=True) as c:
        cur = c.execute("DELETE FROM ssh_servers WHERE id = ?", (server_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "SSH server not found")
        total = c.execute("SELECT COUNT(*) FROM ssh_servers").fetchone()[0]
        if total == 0:
            c.execute(
                "UPDATE connectors SET status = 'disconnected', account_label = '', updated_at = ? WHERE id = 'ssh'",
                (ts,),
            )


def generate_deploy_script(server: dict[str, Any], repo_url: str = "https://github.com/your-org/monobot.git") -> str:
    """Return a 1-command 24/7 VPS deploy script using systemd + Caddy auto-HTTPS via sslip.io (no domain/Cloudflare needed)."""
    port = int(server.get("port", 22))
    key_flag = f"-i {server['key_path']} " if server.get("key_path") else ""
    port_flag = f"-p {port} " if port != 22 else ""
    target = f"{server['username']}@{server['host']}"
    host_slug = server["host"].replace(".", "-")
    sslip_domain = f"{server['host']}.sslip.io" if re.match(r"^\d+\.\d+\.\d+\.\d+$", server["host"]) else server["host"]
    return (
        f"# 24/7 Always-On Monobot deploy to {server['alias']} ({target})\n"
        f"# Auto-HTTPS URL (no domain, no Cloudflare account): https://{sslip_domain}\n"
        f"ssh {port_flag}{key_flag}{target} 'bash -s' <<'REMOTE'\n"
        f"set -e\n"
        f"sudo apt-get update -y && sudo apt-get install -y python3 python3-venv git openssh-client debian-keyring debian-archive-keyring apt-transport-https curl\n"
        f"if ! command -v caddy >/dev/null 2>&1; then\n"
        f"  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg\n"
        f"  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null\n"
        f"  sudo apt-get update -y && sudo apt-get install -y caddy\n"
        f"fi\n"
        f"[ -d ~/monobot ] && (cd ~/monobot && git pull) || git clone {repo_url} ~/monobot\n"
        f"cd ~/monobot && bash install.sh\n"
        f"sudo tee /etc/systemd/system/monobot.service >/dev/null <<EOF\n"
        f"[Unit]\nDescription=Monobot 24/7 Web HQ\nAfter=network.target\n\n"
        f"[Service]\nUser=$(whoami)\nWorkingDirectory=$HOME/monobot\n"
        f"Environment=MONOBOT_PUBLIC_URL=https://{sslip_domain}\n"
        f"ExecStart=$HOME/monobot/.venv/bin/python -m monobot start --host 127.0.0.1 --port 8787 --no-browser\n"
        f"Restart=always\nRestartSec=3\n\n[Install]\nWantedBy=multi-user.target\nEOF\n"
        f"sudo systemctl daemon-reload && sudo systemctl enable --now monobot\n"
        f"sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF\n{sslip_domain} {{\n  reverse_proxy 127.0.0.1:8787\n}}\nEOF\n"
        f"sudo systemctl reload caddy || sudo systemctl restart caddy\n"
        f"echo \"READY 24/7: https://{sslip_domain}\"\n"
        f"echo \"Owner Key: $(cat ~/monobot/data/owner.key 2>/dev/null || echo 'check journalctl -u monobot')\"\n"
        f"REMOTE\n"
    )
