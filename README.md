<div align="center">

# Monobot

### The Open-Source Multi-Agent Office on Muse
**Abundant tokens · Grok-Bot-grade visual UX · 3-layer per-bot Read/Write firewall · 1,500+ 1-click OAuth apps · Mobile PWA with Web Push**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Monobot CI](https://github.com/anas12bs-arch/monobot/actions/workflows/ci.yml/badge.svg)](https://github.com/anas12bs-arch/monobot/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI%20%2B%20SQLite-009688.svg)](monobot/server.py)
[![Deploy](https://img.shields.io/badge/Deploy-Fly.io%20%7C%20Docker-8b5cf6.svg)](fly.toml)

<br/>

![Monobot Multi-Agent Office & Split Canvas](docs/images/01_hero_workspace.png)

</div>

---

## The Problem We Solved

Grok Bot popularized the **multi-agent office UX**, but its top individual plan (**$200/mo Ultra**) shares a weekly usage pool across Grok and Cursor where power users report hitting limits within days. On the other hand, **Muse** offers massive weekly token allowances (**up to 100M/wk free** per Meta's launch statement, **500M/wk at $20/mo**, and **3B/wk at $100/mo** — half the price), but lacks a multi-bot visual workspace, per-bot permission boundaries, and an installable mobile office.

**Monobot fuses the best of both worlds — 100% free, self-hosted, and MIT open-source** *(pricing & limits verified `2026-12-14`; full sources in [`docs/pricing-sources.md`](docs/pricing-sources.md))*:

| Capability | Grok Bot Ultra ($200/mo) | Muse + Monobot |
| :--- | :---: | :---: |
| **Starting Price** | $200 / month | ✅ **Free tier** (`$100/mo` Maximum) |
| **Weekly Token Allowance** | Shared pool (unpublished cap) | ✅ **Up to 100M/wk free · 500M ($20) · 3B ($100)** |
| **Chief of Staff & Multi-Bot Dream Teams** | ✅ | ✅ Parallel delegation (`working → done`) |
| **Bot Marketplace & Grok URL Cloner** | ✅ | ✅ Import any `grok.com/marketplace/bots/...` URL |
| **Split Canvas (`.md`, Images, Video, Audio)** | ✅ | ✅ + In-chat **`Artifacts`** quick-access popover |
| **3-Layer Per-Bot Read/Write Firewall** | — | ✅ **`Chat × Connector × Bot`** (`403` at 0 tokens) |
| **1-Click OAuth App Directory** | Limited | ✅ **1,500+ apps** via Composio (`Ask / Allow` per app) |
| **Scheduled Routines & Quiet Hours** | ✅ | ✅ Daily / hourly routines + Do Not Disturb |
| **Dark & Light Modes** | ✅ | ✅ Instant 0ms switching |
| **Mobile App + Native Push Alerts** | Native app | ✅ **Installable PWA + VAPID Web Push** (0€ Apple fee) |
| **Self-Hosted 24/7 & Open-Source (MIT)** | ❌ Closed | ✅ **Fly.io (`fly launch`), Docker, or Local** |

---

## Visual Tour

### 1. Deterministic 3-Layer Permission Firewall (`Chat × Connector × Per-Bot Read/Write`)
Every new specialist bot starts **Read-only** on every connected app. Grant `Read & Write` per connector with a single switch in the Inspector — any unauthorized write is blocked deterministically (`403 Read-only`) at **0 tokens** before touching an external API.

![Per-Bot Permissions Firewall](docs/images/02_permissions_firewall.png)

### 2. Searchable 1-Click OAuth Directory & 30-Second Muse Setup
Paste **1 free Composio Project API key** once (built-in 10s video walkthrough included) to unlock 1-click OAuth popups for Gmail, Google Calendar, GitHub, Slack, Notion, Linear, Stripe, and 1,500+ apps — plus 1-command Muse connection with automatic SignalBus sync.

| 1-Click OAuth Directory (`Ask / Allow`) | 30-Second 1-Command Muse Onboarding |
| :---: | :---: |
| ![Connectors Directory](docs/images/03_connectors_directory.png) | ![Onboarding 30s](docs/images/04_onboarding_30s.png) |

### 3. Native Dark & Light Modes
Full visual parity in both Dark Mode and crisp Light Mode, plus responsive Mobile PWA layout with QR code pairing.

![Monobot Light Mode](docs/images/05_light_mode.png)

---

## Architecture

```mermaid
flowchart LR
  U["Web / Mobile PWA (iOS & Android)"] <-->|"SSE + REST + VAPID Push"| S["Monobot Server (FastAPI + SQLite)"]
  S <-->|"SignalBus long-poll (/api/signal/wait) + /api/muse/next"| M["Muse Engine (muse.ai)"]
  S -->|"3-Layer Firewall (Chat x Connector x Bot Read/Write)"| F{"Allowed?"}
  F -->|"Read-only violation"| B["403 Blocked (0 tokens)"]
  F -->|"Authorized Write"| O["Composio 1-Click OAuth (1,500+ Apps)"]
```

- **Zero external paid LLM APIs:** Monobot connects directly to your existing Muse account via `/api/signal/wait` + atomic `/api/muse/next` → `reply` → `ack` + `/api/muse/files/{id}` attachment hydration.
- **Zero-Cost Mobile Push:** Auto-generated VAPID ECDSA keys (`monobot/push_notify.py`) + Service Worker `push` listener (`public/sw.js`) deliver native iOS (Add to Home Screen) & Android lock-screen alerts with no Apple Developer fee and no Firebase.
- **100% Honest Security Model:** No Gmail/GitHub/card passwords are stored in Monobot's database. OAuth tokens are handled via Composio's official OAuth flow; card payments stay exclusively in Muse Vault; local keys use `chmod 600`. See [`SECURITY.md`](SECURITY.md).

---

## 4-Step Quickstart (Beginner to Pro)

### Option A — Deploy 24/7 on Fly.io (Recommended)
```bash
git clone https://github.com/anas12bs-arch/monobot.git && cd monobot
fly launch --copy-config --yes
```

### Option B — Docker Compose (Any VPS or Local Machine)
```bash
git clone https://github.com/anas12bs-arch/monobot.git && cd monobot
docker compose up -d
```

### Option C — Let Your AI Coding Agent Deploy It in 60 Seconds
Paste [`PROMPT-FOR-AI.md`](PROMPT-FOR-AI.md) into **Antigravity, Cursor, or Claude Code** — it handles deployment, health verification, and walks you through onboarding automatically.

### Inside Monobot (30-Second Onboarding)
1. **Create your workspace password** on first open.
2. **Connect Muse (Step 2):** Click **Copy 1-Command Prompt**, paste it into [`muse.ai`](https://muse.ai/), and enter your `Allowed Hostname` + `X-API-Key` in Muse's secure credential form.
3. **Unlock 1,500+ Apps (Step 3):** Watch the built-in 10s guide, paste 1 free Composio key, and connect Gmail, Calendar, GitHub, Slack, Notion, or Stripe in 1 click.
4. **Add to Phone (Settings → General):** Scan the QR code (**Pair Phone**) → Add to Home Screen → tap **Enable Push**.

---

## Verification & Tests

Monobot ships with **40 automated unit & stress-parity tests** covering auth boundaries, atomic claim races, 3-layer permission governance, Composio OAuth execution, VAPID Web Push, and attachment hydration:

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest -v
```

---

## License

Released under the [MIT License](LICENSE). Contributions and new Grok-Bot-compatible specialist templates are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md).
