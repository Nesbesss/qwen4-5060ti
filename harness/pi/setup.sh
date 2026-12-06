#!/usr/bin/env bash
# Set up the pi coding agent (https://github.com/earendil-works/pi) for the local Qwen4 server.
#   ./harness/pi/setup.sh [--port N] [--make-default]
# Installs pi with npm if it is missing (and a user-level Node.js if there is none), then adds a "local-qwen4"
# provider to ~/.pi/agent/models.json. Existing providers and settings are kept. With --make-default, or when pi
# has no default model yet, the local model becomes pi's default.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PORT=8080; DEFAULT=0
while [ $# -gt 0 ]; do case "$1" in --port) PORT="$2"; shift ;; --make-default) DEFAULT=1 ;; *) echo "unknown option $1"; exit 2 ;; esac; shift; done
export PATH="$HOME/.local/bin:$PATH"
command -v npm >/dev/null || "$HERE/../../tools/install-node.sh"
if ! command -v pi >/dev/null; then
  echo "Installing the pi coding agent"
  npm install -g --ignore-scripts @earendil-works/pi-coding-agent >/dev/null
  [ -x "$(npm prefix -g)/bin/pi" ] && ln -sf "$(npm prefix -g)/bin/pi" "$HOME/.local/bin/pi"
fi
AGENT="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}"; mkdir -p "$AGENT"
python3 - "$HERE/models.json" "$AGENT" "$PORT" "$DEFAULT" <<'PY'
import json, os, sys
template, agent, port, make_default = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == "1"
def load(path):
    try:
        with open(path) as f: return json.load(f)
    except FileNotFoundError: return {}
provider = json.load(open(template))["providers"]["local-qwen4"]
provider["baseUrl"] = "http://127.0.0.1:%s/v1" % port
models_path = os.path.join(agent, "models.json")
models = load(models_path)
models.setdefault("$schema", "https://pi.dev/schemas/models.schema.json")
models.setdefault("providers", {})["local-qwen4"] = provider
json.dump(models, open(models_path, "w"), indent=2)
settings_path = os.path.join(agent, "settings.json")
settings = load(settings_path)
settings.setdefault("$schema", "https://pi.dev/schemas/settings.schema.json")
# start condensing history while a full 64K-token reply still fits in the 256K window
settings.setdefault("compaction", {}).setdefault("modelOverrides", {})["local-qwen4/qwen4-35b-a3b"] = {"reserveTokens": 70000}
if make_default or "defaultModel" not in settings:
    settings["defaultProvider"], settings["defaultModel"] = "local-qwen4", "qwen4-35b-a3b"
json.dump(settings, open(settings_path, "w"), indent=2)
print("pi: provider local-qwen4 written to %s%s" % (models_path, " (now pi's default model)" if settings.get("defaultProvider") == "local-qwen4" else ""))
PY
echo "Use it: start the server (./qwen4 start), then run  pi  in a project folder.  /thinking sets the reasoning level, Ctrl+T hides or shows thinking."
echo "Note: pi runs shell commands and edits files without asking first."
