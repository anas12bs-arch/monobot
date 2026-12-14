# Muse Connector Protocol (`https://muse.ai`)

Monobot connects to your **Muse Web account (`https://muse.ai`)** over HTTPS using your private `X-API-Key`.

## Secret-Free Auto-Sync Setup

1. Start Monobot with a public HTTPS URL (e.g. `./monobot-cli start --public` using Pinggy `*.free.pinggy.net`, or 24/7 via Render/Fly/SSH Caddy `sslip.io` — **zero Cloudflare account required**).
2. In **Settings → Muse Setup**, copy the **secret-free prompt** (`Copy Muse Prompt`) and paste it **once** into `https://muse.ai/`.
3. When Muse opens its **secure credential form** restricted to your hostname, paste your `X-API-Key` (`Copy X-API-Key`) there — never in chat.
4. Muse creates one permanent background trigger (`monobot-signal-sync`) that polls public `GET /api/signal/wait` and wakes `POST /api/muse/next` automatically on every new message or `08:00` scheduled routine.

## Endpoints

All `/api/muse/*` endpoints require header:

```
X-API-Key: <your-data/muse.key>
```

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/signal` | Opaque nonce indicating whether new work arrived (no auth, no content). |
| `GET` | `/api/signal/wait?since=<nonce>` | Long-poll up to 24s for signal change (no auth, no content). |
| `POST` | `/api/muse/next` | Atomic 1-round-trip long-poll + claim + bot persona (`goal`, `instructions`, `memory`) & recent messages. |
| `GET` | `/api/muse/inbox` | List unclaimed, unacknowledged work items. |
| `POST` | `/api/muse/claim` | Reserve an inbox item (`{ inbox_id, owner }`, 15 min TTL). |
| `POST` | `/api/muse/event` | Stream live progress status (`{ inbox_id, agent_id, type, title, body }`). |
| `POST` | `/api/muse/reply` | Deliver a bot reply (`{ inbox_id, owner, bot_id, body, run_ref, kind, meta }`). |
| `POST` | `/api/muse/team-reply` | Deliver a Dream Team member turn (`{ inbox_id, owner, team_id, bot_id, body, run_ref, turn_index }`). |
| `POST` | `/api/muse/bot` | Create or update a specialist bot or subagent (`{ name, role, goal, instructions, ephemeral, parent_id }`). |
| `POST` | `/api/muse/team` | Create or update a Dream Team (`{ name, description, member_ids }`). |
| `POST` | `/api/muse/delegate` | Dispatch & update live COO delegation cards while holding the COO thread (`{ coo_bot_id, title, status, items }`). |
| `POST` | `/api/muse/subagent` | Spawn or update a typed temporary subagent (`general`, `explore`, `plan`). |
| `POST` | `/api/muse/routine` | Create per-bot `08:00` or hourly routines (`notify_only_on_change`). |
| `POST` | `/api/muse/artifact` | Publish `.md` documents directly to the right-side Split Canvas. |
| `POST` | `/api/muse/permission` | Escalate subagent permissions to `coo`, `coo_for_ceo`, or `ceo`. |
| `POST` | `/api/muse/email-draft` | Propose visual email draft (`Send email` / `Edit draft` / `Discard`). |
| `POST` | `/api/muse/calendar-event` | Log personal calendar events directly (`✓ Added`). |
| `POST` | `/api/muse/connectors` | Report **real verified** connector statuses (`gmail`, `gcal`, `outlook`, `github`, `slack`, `notion`). |
| `POST` | `/api/muse/usage` | Report real Muse quota/usage telemetry (`{ weekly_percent, token_reserve, model, note }`). |
| `POST` | `/api/muse/schedules` | Sync native Muse routines (`{ inbox_id, owner, status, detail, items }`). |
| `POST` | `/api/muse/ack` | Acknowledge completion (`silent: true` for zero-spam no-change routine ticks). |

## Developer Extensibility & Muse Vault / Sentinel
- **Custom MCP & External APIs**: Register remote `https://` MCP servers, REST APIs, or webhooks in **Settings → Connectors** (SSRF-protected; auth headers never exposed to chat or `/api/state`).
- **Per-Connector Policies**: Set `Allow`, `Ask`, or `Block` per connector; hydrated into `POST /api/muse/next`.
- **Muse Vault & Sentinel**: Surrogate credentials and payments (Stripe Link) stay isolated inside Muse's Sentinel layer. Sensitive actions pause for explicit out-of-band approval.
