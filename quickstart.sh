#!/usr/bin/env bash
# One-command judges' quick-start: sets up a virtualenv, installs 4 small dependencies,
# runs the tests + evaluation (with --check) and starts the console on http://127.0.0.1:8000
# No API keys needed. Optional: export SERVICEPILOT_LLM=groq GROQ_API_KEY=...  (see README)
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
if [ ! -d .venv ]; then
  echo "→ creating .venv"; "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
. .venv/bin/activate
echo "→ installing dependencies"
pip install -q --upgrade pip >/dev/null
pip install -q -r requirements.txt pytest
if [ "${1:-}" = "--check" ]; then
  echo "→ running tests"; python -m pytest -q
  echo "→ running evaluation (writes docs/EVAL.md)"; python -m servicepilot.evals
  exit 0
fi
echo "→ ServicePilot on http://127.0.0.1:${PORT:-8000}  (engine: ${SERVICEPILOT_LLM:-rules})"
exec python -m servicepilot
