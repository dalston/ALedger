#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m pip install --user pyyaml
echo "[OK] Core dependencies installed."
echo "Optional: pip install openai playwright matplotlib"
