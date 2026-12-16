#!/usr/bin/env bash
set -euo pipefail

HUB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HUB_DIR"

if ! command -v node >/dev/null 2>&1; then
  echo "Node.js 20+ is required on this hub machine." >&2
  exit 1
fi

if ! command -v qvac >/dev/null 2>&1; then
  echo "Installing @qvac/cli globally (first-time setup)..."
  npm install -g @qvac/cli
fi

export QVAC_CONFIG_PATH="$HUB_DIR/qvac.config.json"

echo "Starting QVAC Hub OpenAI server on http://127.0.0.1:11435/v1 (0 MB on guest phones)..."
echo "Tip: Run Caddy with Caddyfile.example to expose https://lodge-ai.local/v1 over reception Wi-Fi."
exec qvac serve openai
