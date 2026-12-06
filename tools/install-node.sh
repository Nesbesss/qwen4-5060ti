#!/usr/bin/env bash
# Install Node.js 24 for the current user only (no sudo): ~/.local/opt/node, with links in ~/.local/bin.
# Used by the harness setup scripts when no Node.js is found.
set -euo pipefail
BASE="https://nodejs.org/dist/latest-v24.x"
SUMS="$(curl -fsSL "$BASE/SHASUMS256.txt")"
FILE="$(printf '%s\n' "$SUMS" | awk '/linux-x64\.tar\.gz$/{print $2}')"
SHA="$(printf '%s\n' "$SUMS" | awk '/linux-x64\.tar\.gz$/{print $1}')"
[ -n "$FILE" ] || { echo "could not find a Node.js build for linux-x64"; exit 1; }
mkdir -p "$HOME/.local/opt" "$HOME/.local/bin"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
echo "Downloading $FILE"
curl -fsSL -o "$TMP/$FILE" "$BASE/$FILE"
echo "$SHA  $TMP/$FILE" | sha256sum -c - >/dev/null || { echo "Node.js download does not match its checksum"; exit 1; }
tar xzf "$TMP/$FILE" -C "$HOME/.local/opt"
ln -sfn "$HOME/.local/opt/${FILE%.tar.gz}" "$HOME/.local/opt/node"
for b in node npm npx; do ln -sf "$HOME/.local/opt/node/bin/$b" "$HOME/.local/bin/$b"; done
echo "Node.js $("$HOME/.local/bin/node" --version) installed in ~/.local/opt/node"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Add ~/.local/bin to your PATH (log out and in again on Ubuntu, or: export PATH=\"\$HOME/.local/bin:\$PATH\")" ;; esac
