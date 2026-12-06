#!/usr/bin/env bash
# Set up DeepSeek Harness (dsh) for the local Qwen4 server.
#   ./harness/dsh/setup.sh [--port N]
# Installs dsh with npm if it is missing (and a user-level Node.js if there is none), then adds a "local-qwen4"
# provider to the web and headless profiles in ~/.dsh and makes it their default model. A profile that already
# has the provider is left alone.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PORT=8080
while [ $# -gt 0 ]; do case "$1" in --port) PORT="$2"; shift ;; *) echo "unknown option $1"; exit 2 ;; esac; shift; done
export PATH="$HOME/.local/bin:$PATH"
command -v npm >/dev/null || "$HERE/../../tools/install-node.sh"
if ! command -v dsh >/dev/null; then
  echo "Installing DeepSeek Harness"
  npm install -g "@deepseek-ai/dsh@${DSH_VERSION:-0.2.2-rc.5}" >/dev/null
  [ -x "$(npm prefix -g)/bin/dsh" ] && ln -sf "$(npm prefix -g)/bin/dsh" "$HOME/.local/bin/dsh"
fi
mkdir -p "$HOME/.dsh"
grep -q '^LOCAL_QWEN4_KEY=' "$HOME/.dsh/.env" 2>/dev/null || { echo 'LOCAL_QWEN4_KEY=local' >> "$HOME/.dsh/.env"; chmod 600 "$HOME/.dsh/.env"; }
for profile in web headless; do
  dir="$HOME/.dsh/profiles/$profile"; file="$dir/cordis.patch.yml"; mkdir -p "$dir"
  if grep -q 'local-qwen4' "$file" 2>/dev/null; then echo "dsh: $profile profile already has the local model"; continue; fi
  if grep -q '^- id: agent-default-model' "$file" 2>/dev/null; then
    echo "dsh: the $profile profile already sets a default model. Not changed: merge $HERE/cordis.patch.yml into $file by hand."; continue
  fi
  [ -f "$file" ] || printf '# Patch layer for this dsh profile: a top-level YAML array of loader patch entries.\n' > "$file"
  { echo; sed "s#http://127.0.0.1:8080/v1#http://127.0.0.1:$PORT/v1#" "$HERE/cordis.patch.yml"; } >> "$file"
  echo "dsh: local model added to the $profile profile ($file)"
done
echo "Use it: start the server (./qwen4 start), then run  dsh web  in a project folder (browser UI, port 3080)"
echo "        or  dsh headless \"your task\"  for a one-shot run."
