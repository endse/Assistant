#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"

echo "1. Installing research-agent CLI..."
python3 -m pip install -e "$REPO_ROOT"

echo "2. Installing Nous Research Hermes Agent (if not installed)..."
if ! command -v hermes >/dev/null 2>&1; then
  # Never pipe a remote script straight into a shell. Download, inspect, then run it yourself:
  echo "   Download https://hermes-agent.nousresearch.com/install.sh, review it, then run: bash install.sh"
fi

echo "3. Linking repo skills into $HERMES_HOME/skills..."
mkdir -p "$HERMES_HOME/skills"
cp -R "$REPO_ROOT/hermes/skills/"* "$HERMES_HOME/skills/"

if [ ! -f "$HERMES_HOME/config.yaml" ]; then
  cp "$REPO_ROOT/hermes/config.yaml.example" "$HERMES_HOME/config.yaml"
  echo "4. Created starter Hermes config at $HERMES_HOME/config.yaml"
fi

echo "Done! Next: run 'hermes model' and 'hermes gateway setup' for live Telegram."
