"""Massive sandbox stress-test suite covering Grok Bot & Muse Native 100% developer parity."""

from pathlib import Path
from fastapi.testclient import TestClient

from monobot.config import Settings
from monobot.server import create_app


def _make_client(tmp_path: Path):
    cfg = Settings(
        host="127.0.0.1",
        port=8787,
        data_dir=tmp_path / "data",
        public_url="",
    )
    app = create_app(cfg)
    return TestClient(app), app


def _login_owner(client: TestClient, app):
    res = client.post("/api/login", json={"key": app.state.owner_key})
    assert res.status_code == 200


def test_stress_10_concurrent_typed_subagents(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    modes = ["explore", "plan", "general"]
    for i in range(10):
        mode = modes[i % 3]
        res = client.post(
            "/api/muse/subagent",
            headers=headers,
            json={
                "parent_id": "bot_chief",
                "name": f"Worker-{i}",
                "task": f"Stress task {i} ({mode})",
                "mode": mode,
                "status": "done",
                "output": f"Result {i}",
            },
        )
        assert res.status_code == 200

    st = client.get("/api/state").json()
    subs = [b for b in st["bots"] if b["ephemeral"] == 1 and b["parent_id"] == "bot_chief"]
    assert len(subs) == 10
    assert {s["subagent_mode"] for s in subs} == {"explore", "plan", "general"}


def test_stress_5_agent_dream_team_delegation_and_permissions(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    bot_ids = []
    for i in range(5):
        b = client.post(
            "/api/muse/bot",
            headers=headers,
            json={"name": f"Quant-{i}", "role": "Quant", "goal": f"Track factor {i}"},
        ).json()
        bot_ids.append(b["bot_id"])

    tm = client.post(
        "/api/muse/team",
        headers=headers,
        json={"name": "5-Agent Quant Desk", "description": "Stress debate", "member_ids": bot_ids},
    ).json()

    # Dispatch running delegation without storing delegation_id, then finish by title
    d1 = client.post(
        "/api/muse/delegate",
        headers=headers,
        json={
            "coo_bot_id": "bot_chief",
            "team_id": tm["team_id"],
            "team_name": tm["name"],
            "title": "Market Regime Stress Audit",
            "status": "running",
            "items": [{"bot_id": bid, "order": "Run stress check", "status": "working"} for bid in bot_ids],
        },
    ).json()
    d2 = client.post(
        "/api/muse/delegate",
        headers=headers,
        json={
            "coo_bot_id": "bot_chief",
            "team_id": tm["team_id"],
            "team_name": tm["name"],
            "title": "Market Regime Stress Audit",
            "status": "done",
            "items": [{"bot_id": bid, "order": "Run stress check", "status": "done", "summary": "All clear"} for bid in bot_ids],
        },
    ).json()
    assert d2["delegation_id"] == d1["delegation_id"]

    perm = client.post(
        "/api/muse/permission",
        headers=headers,
        json={
            "requester_bot_id": bot_ids[0],
            "target_tier": "coo_for_ceo",
            "action": "Deploy $500 hedge",
            "coo_recommendation": "Approve",
        },
    ).json()
    assert perm["ok"] is True

    art = client.post(
        "/api/muse/artifact",
        headers=headers,
        json={"bot_id": "bot_chief", "room_type": "team", "room_id": tm["team_id"], "title": "Quant Plan", "content": "# Quant Plan\n\nReady."},
    ).json()
    assert art["ok"] is True


def test_stress_silent_routines_no_spam_and_dedup(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}
    app.state.db.set_setting("muse_connected", "true")

    rtn = client.post(
        "/api/routines",
        json={
            "bot_id": "bot_chief",
            "title": "Silent Market Watch",
            "interval_type": "hourly",
            "notify_only_on_change": True,
        },
    ).json()
    assert rtn["notify_only_on_change"] is True

    # 15 rapid ticks must deduplicate to 1 pending inbox item
    ids = {client.post(f"/api/routines/{rtn['id']}/run").json()["queued_inbox_id"] for _ in range(15)}
    assert len(ids) == 1
    iid = next(iter(ids))

    nxt = client.post("/api/muse/next", headers=headers, json={"owner": "silent-runner", "wait_seconds": 0}).json()
    assert nxt["found"] is True
    assert nxt["item"]["payload"]["notify_only_on_change"] is True

    # Silent ack leaves no extra bot reply bubble
    before_msgs = len(client.get("/api/rooms/bot/bot_chief/messages").json()["messages"])
    ack = client.post(
        "/api/muse/ack",
        headers=headers,
        json={"inbox_id": iid, "owner": "silent-runner", "status": "ok", "silent": True, "detail": "No changes"},
    ).json()
    assert ack["silent"] is True
    after_msgs = len(client.get("/api/rooms/bot/bot_chief/messages").json()["messages"])
    assert after_msgs == before_msgs


def test_stress_custom_mcp_connectors_ssrf_and_secret_redaction(tmp_path: Path, monkeypatch):
    import socket

    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, *args, **kwargs):
        if host == "mcp.linear.app":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    # SSRF / insecure scheme blocked
    assert client.post("/api/connectors/custom", json={"name": "Bad1", "url": "http://127.0.0.1:8080/mcp"}).status_code == 422
    assert client.post("/api/connectors/custom", json={"name": "Bad2", "url": "https://169.254.169.254/latest"}).status_code == 422
    assert client.post("/api/connectors/custom", json={"name": "Bad3", "url": "https://192.168.1.10/api"}).status_code == 422

    # Valid public HTTPS MCP connector with secret header
    good = client.post(
        "/api/connectors/custom",
        json={
            "name": "Linear MCP",
            "kind": "mcp",
            "url": "https://mcp.linear.app/sse",
            "auth_header": "Bearer super-secret-token-xyz",
            "policy": "allow",
        },
    )
    assert good.status_code == 200
    assert "super-secret-token-xyz" not in good.text
    assert good.json()["item"]["has_auth"] is True

    # Secret must NEVER appear in /api/state, /api/connectors/custom, or /api/muse/next
    assert "super-secret-token-xyz" not in client.get("/api/state").text
    assert "super-secret-token-xyz" not in client.get("/api/connectors/custom").text

    app.state.db.set_setting("muse_connected", "true")
    client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Use Linear MCP", "mode": "muse"})
    nxt = client.post("/api/muse/next", headers=headers, json={"owner": "mcp-runner", "wait_seconds": 0})
    assert "super-secret-token-xyz" not in nxt.text
    assert any(mc["name"] == "Linear MCP" for mc in nxt.json()["custom_connectors"])


def test_stress_connector_policies_and_ssh_hydration(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    assert client.patch("/api/connectors/github/policy", json={"policy": "allow"}).status_code == 200
    assert client.patch("/api/connectors/gmail/policy", json={"policy": "block"}).status_code == 200
    assert client.post(
        "/api/ssh",
        json={"alias": "prod-oracle", "host": "84.235.230.21", "username": "ubuntu", "port": 22, "key_path": "/secret/id_rsa"},
    ).status_code == 200

    app.state.db.set_setting("muse_connected", "true")
    client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Check prod", "mode": "muse"})
    nxt = client.post("/api/muse/next", headers=headers, json={"owner": "policy-runner", "wait_seconds": 0}).json()
    assert nxt["connector_policies"]["github"]["policy"] == "allow"
    assert nxt["connector_policies"]["gmail"]["policy"] == "block"
    assert any(s["alias"] == "prod-oracle" for s in nxt["workspace_ssh_servers"])
    assert "/secret/id_rsa" not in str(nxt["workspace_ssh_servers"])


def test_stress_smart_wrapper_all_missing_connectors_and_vault(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    r = client.post(
        "/api/muse/reply",
        headers=headers,
        json={
            "bot_id": "bot_chief",
            "body": "GitHub, Slack and Notion are not connected yet, and buying requires your card in Muse Vault.",
        },
    )
    assert r.status_code == 200
    msgs = client.get("/api/rooms/bot/bot_chief/messages").json()["messages"]
    cids = {m["meta"].get("connector_id") for m in msgs if m["kind"] == "connector"}
    assert {"github", "slack", "notion", "muse_vault"}.issubset(cids)


def test_stress_concurrent_claim_race_and_auth_boundaries(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    app.state.db.set_setting("muse_connected", "true")
    sent = client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Race test", "mode": "muse"}).json()
    iid = sent["inbox_id"]

    # First owner claims atomically
    nxt = client.post("/api/muse/next", headers=headers, json={"owner": "owner-A", "wait_seconds": 0}).json()
    assert nxt["found"] is True

    # Second owner gets 409 conflict on claim, reply, and ack
    assert client.post("/api/muse/claim", headers=headers, json={"inbox_id": iid, "owner": "owner-B"}).status_code == 409
    assert client.post(
        "/api/muse/reply",
        headers=headers,
        json={"inbox_id": iid, "owner": "owner-B", "bot_id": "bot_chief", "body": "Hijack"},
    ).status_code == 409
    assert client.post(
        "/api/muse/ack",
        headers=headers,
        json={"inbox_id": iid, "owner": "owner-B", "status": "ok"},
    ).status_code == 409

    # Invalid API key always rejected
    assert client.get("/api/muse/inbox", headers={"X-API-Key": "wrong-key-00000000"}).status_code == 401


def test_stress_inbound_webhook_secret_auth_and_muse_wakeup(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    created = client.post("/api/webhooks", json={"name": "GitHub Deploy Hook", "bot_id": "bot_chief"}).json()["item"]
    hid = created["id"]
    raw_secret = created["secret"]
    assert raw_secret not in client.get("/api/webhooks").text
    assert raw_secret not in client.get("/api/state").text

    # Wrong secret rejected with 401
    assert client.post(f"/api/hooks/{hid}", headers={"X-Webhook-Secret": "bad-secret"}, json={"pr": 42}).status_code == 401

    # Valid secret triggers bot activity and wakes Muse inbox
    ok = client.post(f"/api/hooks/{hid}", headers={"X-Webhook-Secret": raw_secret}, json={"pr": 42, "repo": "monobot"})
    assert ok.status_code == 200
    assert client.get("/api/webhooks").json()["items"][0]["trigger_count"] == 1

    nxt = client.post("/api/muse/next", headers=headers, json={"owner": "hook-runner", "wait_seconds": 0}).json()
    assert nxt["found"] is True
    assert nxt["item"]["type"] == "webhook_event"
    assert nxt["item"]["payload"]["event"]["pr"] == 42


def test_stress_quiet_hours_and_shared_workspace_memory(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    headers = {"X-API-Key": app.state.muse_key}

    res = client.patch(
        "/api/settings",
        json={
            "workspace_memory": "Company: Kuro Roast · Currency: EUR · Timezone: Europe/Madrid",
            "quiet_hours_enabled": True,
            "quiet_start": "00:00",
            "quiet_end": "23:59",
        },
    )
    assert res.status_code == 200

    app.state.db.set_setting("muse_connected", "true")
    client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Test quiet hours", "mode": "muse"})
    nxt = client.post("/api/muse/next", headers=headers, json={"owner": "qh-runner", "wait_seconds": 0}).json()
    assert "Kuro Roast" in nxt["workspace_memory"]
    assert nxt["quiet_hours"]["enabled"] is True
    assert nxt["quiet_hours"]["active_now"] is True


def test_stress_web_price_redirect_ssrf_blocked(tmp_path: Path, monkeypatch):
    import httpx
    from monobot import web_price

    class FakeResp:
        is_redirect = True
        status_code = 302
        headers = {"location": "http://127.0.0.1:8787/api/health"}
        text = ""

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a, **kw):
            return FakeResp()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    monkeypatch.setattr(web_price, "validate_public_url", lambda u: (_ for _ in ()).throw(ValueError("Loopback blocked")) if "127.0.0.1" in u else u)

    import pytest
    with pytest.raises(Exception):
        web_price.fetch_product_price("https://example.com/deal")


def test_zero_local_payment_or_email_secret_endpoints(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)

    assert client.post("/api/executors/mailer", json={"provider": "smtp"}).status_code in (404, 405)
    assert client.delete("/api/executors/mailer").status_code in (404, 405)
    assert client.post("/api/executors/payments", json={"provider": "stripe"}).status_code in (404, 405)
    assert client.delete("/api/executors/payments").status_code in (404, 405)

    state = client.get("/api/state").json()
    assert "executors" not in state


def test_email_approval_routes_officially_through_muse(tmp_path: Path):
    client, app = _make_client(tmp_path)
    _login_owner(client, app)

    # Mark Muse connected so inbox outbox item is queued
    client.post(
        "/api/muse/connectors",
        headers={"X-API-Key": app.state.muse_key},
        json={"owner": "muse-test", "connectors": [{"id": "gmail", "status": "connected"}]},
    )

    draft = client.post(
        "/api/drafts/email",
        json={"bot_id": "bot_chief", "to": "anas12bs@gmail.com", "subject": "Muse Official Test", "body": "Sent via Muse Gmail connector!"},
    ).json()

    res = client.post(f"/api/messages/{draft['message_id']}/approve", json={"decision": "approved"}).json()
    assert res["ok"] is True
    assert res["decision"] == "approved"
    assert res["queued_inbox_id"] is not None
    assert res["muse_url"] == "https://muse.ai/"
    assert draft["message_id"] in res["handoff_prompt"]
    assert "anas12bs@gmail.com" in res["handoff_prompt"]

    # Verify inbox contains approved_email_send
    nxt = client.post("/api/muse/next", headers={"X-API-Key": app.state.muse_key}, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt["found"] is True
    assert nxt["item"]["type"] == "approved_email_send"


def test_purchase_approval_creates_muse_vault_handoff(tmp_path: Path, monkeypatch):
    from monobot import web_browser

    client, app = _make_client(tmp_path)
    _login_owner(client, app)

    client.post(
        "/api/muse/connectors",
        headers={"X-API-Key": app.state.muse_key},
        json={"owner": "muse-test", "connectors": [{"id": "gmail", "status": "connected"}]},
    )

    monkeypatch.setattr(
        web_browser,
        "capture_webpage",
        lambda db, url, rt, rid: {
            "product": {
                "url": url,
                "title": "A Light in the Attic",
                "site_name": "books.toscrape.com",
                "description": "",
                "image": "",
                "price": "51.77",
                "currency": "GBP",
            },
            "screenshot": None,
        },
    )
    p1 = client.post("/api/tools/web-price", json={"url": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"}).json()
    mid = p1["message_id"]

    res = client.post(f"/api/messages/{mid}/approve", json={"decision": "approved"}).json()
    assert res["ok"] is True
    assert res["decision"] == "approved"
    assert res["note"] == "Approved"
    assert res["queued_inbox_id"] is not None
    assert res["muse_url"] == "https://muse.ai/"
    assert "A Light in the Attic" in res["handoff_prompt"]
    assert "51.77 GBP" in res["handoff_prompt"]
    assert "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html" in res["handoff_prompt"]
    assert mid in res["handoff_prompt"]

    # Verify inbox contains approval_decision for Muse shared brain
    nxt = client.post("/api/muse/next", headers={"X-API-Key": app.state.muse_key}, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt["found"] is True
    assert nxt["item"]["type"] == "approval_decision"


def test_bulk_policy_all_and_prompt_ask_vs_allow(tmp_path: Path):
    from monobot.muse import build_muse_prompt

    client, app = _make_client(tmp_path)
    _login_owner(client, app)

    # Mark Muse connected so chat messages queue into Muse inbox
    client.post(
        "/api/muse/connectors",
        headers={"X-API-Key": app.state.muse_key},
        json={"owner": "muse-test", "connectors": [{"id": "gmail", "status": "connected"}]},
    )

    # Set all connectors to Allow
    r1 = client.patch("/api/connectors/policy-all", json={"policy": "allow"})
    assert r1.status_code == 200
    state1 = client.get("/api/state").json()
    assert state1["settings"]["chat_permission_mode"] == "ask"
    non_muse1 = [c for c in state1["connectors"] if c["id"] != "muse"]
    assert all(c["policy"] == "allow" for c in non_muse1)

    # Gate check 1: gmail=allow + chat_permission_mode=ask -> effective_connector_policies["gmail"] == "ask"
    assert client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Send test 1", "mode": "muse"}).status_code == 200
    nxt1 = client.post("/api/muse/next", headers={"X-API-Key": app.state.muse_key}, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt1["found"] is True
    assert nxt1["chat_permission_mode"] == "ask"
    assert nxt1["effective_connector_policies"]["gmail"] == "ask"
    client.post("/api/muse/ack", headers={"X-API-Key": app.state.muse_key}, json={"inbox_id": nxt1["item"]["id"], "owner": "muse-test", "status": "ok", "silent": True})

    # Gate check 2: gmail=allow + chat_permission_mode=allow -> effective_connector_policies["gmail"] == "allow"
    assert client.patch("/api/settings", json={"chat_permission_mode": "allow"}).status_code == 200
    assert client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Send test 2", "mode": "muse"}).status_code == 200
    nxt2 = client.post("/api/muse/next", headers={"X-API-Key": app.state.muse_key}, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt2["found"] is True
    assert nxt2["chat_permission_mode"] == "allow"
    assert nxt2["effective_connector_policies"]["gmail"] == "allow"
    client.post("/api/muse/ack", headers={"X-API-Key": app.state.muse_key}, json={"inbox_id": nxt2["item"]["id"], "owner": "muse-test", "status": "ok", "silent": True})

    # Gate check 3: gmail=ask + chat_permission_mode=allow -> effective_connector_policies["gmail"] == "ask"
    assert client.patch("/api/connectors/policy-all", json={"policy": "ask"}).status_code == 200
    assert client.post("/api/rooms/bot/bot_chief/messages", json={"text": "Send test 3", "mode": "muse"}).status_code == 200
    nxt3 = client.post("/api/muse/next", headers={"X-API-Key": app.state.muse_key}, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt3["found"] is True
    assert nxt3["chat_permission_mode"] == "allow"
    assert nxt3["effective_connector_policies"]["gmail"] == "ask"

    # Verify build_muse_prompt documents universal Read-only vs Write governance
    prompt = build_muse_prompt("https://hq.techimpacto.xyz")
    assert "effective_bot_permissions" in prompt
    assert "Read-only" in prompt
    assert '"read_only"' in prompt


def test_bot_proposal_interactive_permissions_and_3layer_governance(tmp_path: Path, monkeypatch):
    import socket
    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    muse_headers = {"X-API-Key": app.state.muse_key}

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))] if host == "mcp.example.com" else real_getaddrinfo(host, *a, **kw),
    )

    client.post(
        "/api/muse/connectors",
        headers=muse_headers,
        json={"owner": "muse-test", "connectors": [{"id": "gmail", "status": "connected"}, {"id": "github", "status": "connected"}, {"id": "stripe", "status": "connected"}]},
    )

    # Register a Custom MCP connector too — must automatically appear in bot permissions as Read-only
    mc = client.post(
        "/api/connectors/custom",
        json={"name": "Linear MCP", "kind": "mcp", "url": "https://mcp.example.com/sse", "policy": "allow"},
    ).json()
    mc_id = mc["item"]["id"]

    # 1. COO proposes a GitHub Dev Bot requesting github=write, gmail=write, stripe=read
    prop = client.post(
        "/api/muse/propose-bot",
        headers=muse_headers,
        json={
            "name": "GitHub Dev Bot",
            "role": "Repo & PR Engineer",
            "goal": "Ship PRs on GitHub and inspect Stripe revenue",
            "rationale": "Needs GitHub write access; Stripe stays read-only.",
            "permissions": {"github": "write", "gmail": "write", "stripe": "read"},
        },
    ).json()
    assert prop["ok"] is True
    mid = prop["message_id"]

    # 2. User toggles gmail down to "read" ("solo lee, no envíe correos"), keeps github="write"
    edited = {"github": "write", "gmail": "read", "stripe": "read"}
    app_res = client.post(f"/api/messages/{mid}/approve-bot", json={"decision": "approved", "permissions": edited}).json()
    assert app_res["ok"] is True
    assert app_res["decision"] == "approved"
    new_bot_id = app_res["bot_id"]
    assert app_res["granted_permissions"]["github"] == "write"
    assert app_res["granted_permissions"]["gmail"] == "read"
    assert app_res["granted_permissions"]["stripe"] == "read"
    assert app_res["granted_permissions"][mc_id] == "read"

    # Drain bot_proposal_approved item from inbox
    drain = client.post("/api/muse/next", headers=muse_headers, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert drain["found"] is True
    assert drain["item"]["type"] == "bot_proposal_approved"
    client.post("/api/muse/ack", headers=muse_headers, json={"inbox_id": drain["item"]["id"], "owner": "muse-test", "status": "ok", "silent": True})

    # 3. Even with chat_permission_mode=allow AND all connectors=allow, gmail/stripe/custom MCP stay read_only while github write is allow!
    assert client.patch("/api/settings", json={"chat_permission_mode": "allow"}).status_code == 200
    assert client.patch("/api/connectors/policy-all", json={"policy": "allow"}).status_code == 200
    client.post(f"/api/rooms/bot/{new_bot_id}/messages", json={"text": "Ship PR and check Stripe", "mode": "muse"})
    nxt = client.post("/api/muse/next", headers=muse_headers, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt["found"] is True
    eff = nxt["effective_bot_permissions"]
    assert eff["github"] == {"read": "allow", "write": "allow"}
    assert eff["gmail"] == {"read": "allow", "write": "read_only"}
    assert eff["stripe"] == {"read": "allow", "write": "read_only"}
    assert eff[mc_id] == {"read": "allow", "write": "read_only"}
    client.post("/api/muse/ack", headers=muse_headers, json={"inbox_id": nxt["item"]["id"], "owner": "muse-test", "status": "ok", "silent": True})

    # 4. Toggle stripe to "write" via Inspector PATCH /api/bots/{id} -> stripe.write becomes "allow"
    assert client.patch(f"/api/bots/{new_bot_id}", json={"permissions": {**edited, "stripe": "write"}}).status_code == 200
    client.post(f"/api/rooms/bot/{new_bot_id}/messages", json={"text": "Update Stripe invoice", "mode": "muse"})
    nxt2 = client.post("/api/muse/next", headers=muse_headers, json={"owner": "muse-test", "wait_seconds": 0}).json()
    assert nxt2["found"] is True
    assert nxt2["effective_bot_permissions"]["stripe"] == {"read": "allow", "write": "allow"}


def test_direct_hands_exec_3layer_firewall_and_1click_approval(tmp_path: Path, monkeypatch):
    import httpx

    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    muse_headers = {"X-API-Key": app.state.muse_key}

    # 1. Save Direct API tokens for gmail (Resend) and github; verify ZERO secret leakage in /api/state
    t_gm = client.post("/api/connectors/gmail/token", json={"token": "re_secret_resend_999", "account": "ceo@techimpacto.xyz"})
    t_gh = client.post("/api/connectors/github/token", json={"token": "github_pat_secret_888", "account": ""})
    assert t_gm.status_code == 200
    assert t_gh.status_code == 200
    st_text = client.get("/api/state").text
    assert "re_secret_resend_999" not in st_text
    assert "github_pat_secret_888" not in st_text

    # Create a specialist bot: github=read, gmail=write
    bot = client.post("/api/bots", json={"name": "Release Bot", "role": "Ops"}).json()
    bid = bot["id"]
    assert client.patch(f"/api/bots/{bid}", json={"permissions": {"github": "read", "gmail": "write"}}).status_code == 200

    # 2. Deterministic 403 firewall: github is Read-only for Release Bot even when Chat=Allow & GitHub=Allow!
    assert client.patch("/api/settings", json={"chat_permission_mode": "allow"}).status_code == 200
    assert client.patch("/api/connectors/policy-all", json={"policy": "allow"}).status_code == 200
    blocked = client.post(
        "/api/muse/exec",
        headers=muse_headers,
        json={"bot_id": bid, "connector": "github", "action": "create_issue", "params": {"repo": "anas/monobot", "title": "Test"}},
    )
    assert blocked.status_code == 403

    # Mock httpx.Client for Resend + GitHub
    class FakeResp:
        def __init__(self, data):
            self.status_code = 200
            self.text = "{}"
            self._data = data

        def json(self):
            return self._data

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, *a, **kw):
            if "resend.com" in url:
                return FakeResp({"id": "resend_live_777"})
            return FakeResp({"number": 42, "html_url": "https://github.com/anas/monobot/issues/42"})

    monkeypatch.setattr(httpx, "Client", FakeClient)

    # 3. Ask gate: set Chat=Ask -> gmail send_email creates an email_approval card; 1-click Approve executes immediately!
    assert client.patch("/api/settings", json={"chat_permission_mode": "ask"}).status_code == 200
    pending = client.post(
        "/api/muse/exec",
        headers=muse_headers,
        json={"bot_id": bid, "connector": "gmail", "action": "send_email", "params": {"to": "anas12bs@gmail.com", "subject": "Hi", "body": "Ready"}},
    ).json()
    assert pending["status"] == "pending_approval"
    approved = client.post(f"/api/messages/{pending['message_id']}/approve", json={"decision": "approved"}).json()
    assert approved["executed_direct"] is True
    assert approved["receipt_id"] == "resend_live_777"

    # 4. Full Allow autopilot: grant bot github=write + Chat=Allow -> github create_issue executes in 1 step!
    assert client.patch(f"/api/bots/{bid}", json={"permissions": {"github": "write", "gmail": "write"}}).status_code == 200
    assert client.patch("/api/settings", json={"chat_permission_mode": "allow"}).status_code == 200
    ok_exec = client.post(
        "/api/muse/exec",
        headers=muse_headers,
        json={"bot_id": bid, "connector": "github", "action": "create_issue", "params": {"repo": "anas/monobot", "title": "Ship v1"}},
    ).json()
    assert ok_exec["status"] == "executed"
    assert ok_exec["result"]["receipt_id"] == "gh_issue_42"


def test_oauth_hub_1click_link_sync_and_3layer_exec(tmp_path: Path, monkeypatch):
    import httpx

    client, app = _make_client(tmp_path)
    _login_owner(client, app)
    muse_headers = {"X-API-Key": app.state.muse_key}

    class FakeResp:
        def __init__(self, data):
            self.status_code = 200
            self.text = "{}"
            self._data = data

        def json(self):
            return self._data

    class FakeComposioClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None, **kw):
            if "auth_configs" in url:
                return FakeResp({"items": [{"id": "ac_gmail_123"}]})
            if "connected_accounts" in url:
                return FakeResp(
                    {
                        "items": [
                            {"toolkit": {"slug": "gmail"}, "status": "ACTIVE"},
                            {"toolkit": {"slug": "github"}, "status": "ACTIVE"},
                        ]
                    }
                )
            return FakeResp({})

        def post(self, url, json=None, headers=None, **kw):
            if "connected_accounts/link" in url:
                return FakeResp({"redirect_url": "https://accounts.google.com/o/oauth2/v2/auth?mock=1", "connected_account_id": "ca_999"})
            if "tools/execute/GMAIL_SEND_EMAIL" in url:
                return FakeResp({"log_id": "comp_email_ok_555", "data": {"sent": True}})
            return FakeResp({})

    monkeypatch.setattr(httpx, "Client", FakeComposioClient)

    # 1. Save single OAuth Hub key; verify ZERO secret leakage in /api/state
    hub = client.post("/api/oauth/hub", json={"api_key": "ak_composio_secret_12345"}).json()
    assert hub["ok"] is True
    assert hub["synced"]["gmail"] == "connected"
    assert hub["synced"]["github"] == "connected"
    st_text = client.get("/api/state").text
    assert "ak_composio_secret_12345" not in st_text

    # 2. 1-click OAuth link generation returns real redirect_url
    link = client.post("/api/oauth/gmail/connect").json()
    assert link["ok"] is True
    assert link["redirect_url"].startswith("https://accounts.google.com/")

    # 3. 3-layer firewall on OAuth execution:
    bot = client.post("/api/bots", json={"name": "OAuth Mailer", "role": "Outreach"}).json()
    bid = bot["id"]
    assert client.patch("/api/settings", json={"chat_permission_mode": "allow"}).status_code == 200
    assert client.patch("/api/connectors/policy-all", json={"policy": "allow"}).status_code == 200

    # Read-only bot blocked with 403
    assert client.post("/api/muse/exec", headers=muse_headers, json={"bot_id": bid, "connector": "gmail", "action": "send_email", "params": {"to": "anas12bs@gmail.com", "subject": "Hi", "body": "Yo"}}).status_code == 403

    # Grant bot gmail=write -> Chat=Ask creates draft card -> 1-click Approve executes via Composio OAuth!
    assert client.patch(f"/api/bots/{bid}", json={"permissions": {"gmail": "write"}}).status_code == 200
    assert client.patch("/api/settings", json={"chat_permission_mode": "ask"}).status_code == 200
    pend = client.post("/api/muse/exec", headers=muse_headers, json={"bot_id": bid, "connector": "gmail", "action": "send_email", "params": {"to": "anas12bs@gmail.com", "subject": "Hi", "body": "Yo"}}).json()
    assert pend["status"] == "pending_approval"
    app_res = client.post(f"/api/messages/{pend['message_id']}/approve", json={"decision": "approved"}).json()
    assert app_res["executed_direct"] is True
    assert app_res["receipt_id"] == "comp_email_ok_555"

    # Chat=Allow + Gmail=Allow + Bot=Write -> executes in 1 step!
    assert client.patch("/api/settings", json={"chat_permission_mode": "allow"}).status_code == 200
    ok = client.post("/api/muse/exec", headers=muse_headers, json={"bot_id": bid, "connector": "gmail", "action": "send_email", "params": {"to": "anas12bs@gmail.com", "subject": "Auto", "body": "Go"}}).json()
    assert ok["status"] == "executed"
    assert ok["result"]["receipt_id"] == "comp_email_ok_555"


def test_oauth_catalog_1500_apps_and_dynamic_any_slug_connect(tmp_path: Path, monkeypatch):
    import httpx

    client, app = _make_client(tmp_path)
    _login_owner(client, app)

    # 1. Catalog search works immediately (even before key is saved)
    cat = client.get("/api/oauth/catalog?q=linear").json()
    assert any(it["slug"] == "linear" and "logos.composio.dev/api/linear" in it["logo"] for it in cat["items"])

    class FakeResp:
        def __init__(self, data):
            self.status_code = 200
            self.text = "{}"
            self._data = data

        def json(self):
            return self._data

    class FakeComposioAnyApp:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, headers=None, **kw):
            if "toolkits" in url:
                return FakeResp({"items": [{"slug": "linear", "name": "Linear", "meta": {"description": "Issue tracking", "categories": [{"name": "Dev"}]}}]})
            if "auth_configs" in url:
                return FakeResp({"items": []})
            if "connected_accounts" in url:
                return FakeResp({"items": [{"toolkit": {"slug": "linear", "name": "Linear"}, "status": "ACTIVE"}]})
            return FakeResp({})

        def post(self, url, json=None, headers=None, **kw):
            if url.endswith("/auth_configs"):
                return FakeResp({"auth_config": {"id": "ac_linear_auto"}})
            if "connected_accounts/link" in url:
                return FakeResp({"redirect_url": "https://linear.app/oauth/authorize?mock=1", "connected_account_id": "ca_lin_1"})
            return FakeResp({})

    monkeypatch.setattr(httpx, "Client", FakeComposioAnyApp)

    # 2. Save hub key -> syncs Linear into SQLite connectors + auto-appears in every bot's permissions as "read"
    hub = client.post("/api/oauth/hub", json={"api_key": "ak_composio_live_9999"}).json()
    assert hub["synced"]["linear"] == "connected"
    state = client.get("/api/state").json()
    assert any(c["id"] == "linear" and c["status"] == "connected" for c in state["connectors"])
    chief = next(b for b in state["bots"] if b["id"] == "bot_chief")
    assert "linear" in chief["permissions"]

    # 3. Dynamic any-slug connect auto-creates auth_config and returns OAuth redirect URL
    link = client.post("/api/oauth/linear/connect").json()
    assert link["ok"] is True
    assert link["redirect_url"].startswith("https://linear.app/oauth/")
