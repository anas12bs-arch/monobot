"""CLI entrypoint for Monobot."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser

import uvicorn

from .config import load_settings
from .db import Database, ensure_secret_file, sha256
from .muse import build_muse_prompt
from .server import create_app
from .ssh_manager import generate_deploy_script
from .tunnel import QuickTunnel, detect_tunnel_tools, get_lan_ip


def cmd_start(args: argparse.Namespace) -> None:
    cfg = load_settings()
    if args.host:
        cfg.host = args.host
    if args.port:
        cfg.port = args.port

    tunnel = QuickTunnel(cfg.port)
    public_url = cfg.public_url

    if args.public:
        print("Starting zero-account public HTTPS tunnel...")
        res = tunnel.start(timeout=20.0)
        if res.get("ok"):
            cfg.tunnel_url = res["url"]
            public_url = res["url"]
            print(f"  Public HTTPS ({res['provider']}): {public_url}")
        else:
            print(f"  Tunnel unavailable: {res.get('error')}")
            print("  Continuing locally (you can start the tunnel later inside Monobot).")

    app = create_app(cfg, tunnel=tunnel)
    owner_key = app.state.owner_key
    lan_url = f"http://{get_lan_ip()}:{cfg.port}"
    local_url = f"http://localhost:{cfg.port}"

    print("\n" + "=" * 60)
    print("  MONOBOT is running")
    print("=" * 60)
    print(f"  Local URL   : {local_url}")
    print(f"  Mobile LAN  : {lan_url}")
    if public_url:
        print(f"  Public URL  : {public_url}")
    print(f"  Owner Key   : {owner_key}")
    print(f"  Data Dir    : {cfg.data_dir}")
    print("  Tip: Open the URL above, paste your Owner Key, and scan/pair your phone!")
    print("=" * 60 + "\n")

    if not args.no_browser:
        def _open() -> None:
            time.sleep(1.2)
            webbrowser.open(local_url)
        threading.Thread(target=_open, daemon=True).start()

    try:
        uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning")
    finally:
        tunnel.stop()


def cmd_pair(args: argparse.Namespace) -> None:
    import secrets
    cfg = load_settings()
    db = Database(cfg.db_path)
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(6))
    with db.tx(write=True) as c:
        c.execute("DELETE FROM pairing")
        c.execute(
            "INSERT INTO pairing (code_hash, expires, created_at) VALUES (?, ?, datetime('now'))",
            (sha256(code), time.time() + cfg.pairing_ttl_seconds),
        )
    print(f"One-time mobile pairing code (valid 5 min): {code}")
    print(f"Open on your phone: http://{get_lan_ip()}:{cfg.port}/?pair={code}")


def cmd_muse_prompt(args: argparse.Namespace) -> None:
    cfg = load_settings()
    muse_key = ensure_secret_file(cfg.muse_key_path, 28)
    base = args.url or cfg.effective_public_url()
    print(build_muse_prompt(base, muse_key))


def cmd_deploy_ssh(args: argparse.Namespace) -> None:
    target = args.target
    if "@" not in target:
        print("Usage: monobot deploy-ssh user@host [-p PORT] [-i KEY_PATH]", file=sys.stderr)
        sys.exit(1)
    user, host = target.split("@", 1)
    server = {
        "alias": host,
        "username": user,
        "host": host,
        "port": args.port,
        "key_path": args.key or "",
    }
    print(generate_deploy_script(server, repo_url=args.repo))


def cmd_doctor(_args: argparse.Namespace) -> None:
    cfg = load_settings()
    tools = detect_tunnel_tools()
    print("Monobot Doctor")
    print(f"  Python      : {sys.version.split()[0]}")
    print(f"  Data dir    : {cfg.data_dir}")
    print(f"  LAN IP      : {get_lan_ip()}")
    print(f"  pinggy/ssh  : {'installed (zero-account, zero-WAF HTTPS tunnel ready)' if tools['ssh'] else 'MISSING'}")
    print(f"  cloudflared : {'installed (fallback Quick Tunnel)' if tools['cloudflared'] else 'not found (optional)'}")
    print(f"  ssh         : {'installed' if tools['ssh'] else 'MISSING'}")
    print(f"  tailscale   : {'installed' if tools['tailscale'] else 'not found (optional)'}")
    print(f"  LLM API     : {cfg.llm_base_url or 'not set (using built-in interactive mode / Muse)'}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="monobot", description="Monobot — Open-source AI agent headquarters")
    sub = parser.add_subparsers(dest="command")

    p_start = sub.add_parser("start", help="Start the Monobot server")
    p_start.add_argument("--host", default="", help="Bind host (default 0.0.0.0)")
    p_start.add_argument("--port", type=int, default=0, help="Bind port (default 8787)")
    p_start.add_argument("--public", action="store_true", help="Start zero-account HTTPS tunnel")
    p_start.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    p_start.set_defaults(func=cmd_start)

    p_pair = sub.add_parser("pair", help="Generate a 6-char mobile pairing code")
    p_pair.set_defaults(func=cmd_pair)

    p_muse = sub.add_parser("muse-prompt", help="Print copy-paste prompt to connect Muse")
    p_muse.add_argument("--url", default="", help="Override public URL")
    p_muse.set_defaults(func=cmd_muse_prompt)

    p_dep = sub.add_parser("deploy-ssh", help="Print 1-command VPS deployment script")
    p_dep.add_argument("target", help="user@host")
    p_dep.add_argument("-p", "--port", type=int, default=22)
    p_dep.add_argument("-i", "--key", default="")
    p_dep.add_argument("--repo", default="https://github.com/your-org/monobot.git")
    p_dep.set_defaults(func=cmd_deploy_ssh)

    p_doc = sub.add_parser("doctor", help="Check local environment and tunnel tools")
    p_doc.set_defaults(func=cmd_doctor)

    args = parser.parse_args()
    if not hasattr(args, "func"):
        parser.print_help()
        return
    args.func(args)


if __name__ == "__main__":
    main()
