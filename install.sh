#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "Installing Monobot..."

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required. Install Python 3.10+ and re-run."
  exit 1
fi

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q

cat > monobot-cli <<'EOF'
#!/usr/bin/env bash
DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$DIR/.venv/bin/python" -m monobot "$@"
EOF
chmod +x monobot-cli

echo ""
echo "Monobot installed successfully!"
echo ""
echo "Next steps:"
echo "  1. Start locally (recommended for Muse Desktop with native local files):"
echo "       ./monobot-cli start"
echo ""
echo "  2. Start with a zero-account public HTTPS link (for phone / Muse Web):"
echo "       ./monobot-cli start --public"
echo ""
echo "  3. Generate a 1-time mobile pairing code:"
echo "       ./monobot-cli pair"
echo ""
echo "  4. Print the copy-paste prompt to connect Muse:"
echo "       ./monobot-cli muse-prompt"
echo ""
echo "  5. Check your environment:"
echo "       ./monobot-cli doctor"
echo ""
