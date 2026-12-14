# Deploy Monobot in 60 Seconds (AI Agent Prompt)

Copy and paste this prompt into your AI coding agent (Antigravity, Cursor, Claude Code, etc.):

```text
Clone this Monobot repository and deploy it 24/7 for me:
1. Inspect `fly.toml`, `Dockerfile`, and `docker-compose.yml`.
2. Ask me whether I want Fly.io 24/7 (`fly launch --copy-config --yes`), Docker (`docker compose up -d`), or local Python (`./install.sh`).
3. Deploy it, verify `GET /api/health` returns `{"ok": true}`, and give me the exact HTTPS URL.
4. Walk me through the 4-step UI onboarding:
   - Step 1: Set my workspace password.
   - Step 2: Click "Copy 1-Command Prompt" and paste it into https://muse.ai/ (entering Allowed Hostname and X-API-Key in Muse's secure form).
   - Step 3: Paste 1 free Composio API key to unlock 1-click OAuth for Gmail, Google Calendar, GitHub, and 1,500+ apps.
   - Step 4: Scan the QR code on mobile and tap "Enable Push" in Settings -> General.
```
