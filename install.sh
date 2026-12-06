#!/usr/bin/env bash
# Qwen4-35B-A3B on an RTX 5060 Ti 16 GB: one-step setup.
#
#   ./install.sh                      engine + model (34 GB download) + everything the server needs
#   ./install.sh --with-pi            ... and set up the pi coding agent for it
#   ./install.sh --with-dsh           ... and set up DeepSeek Harness for it
#   ./install.sh --no-model           skip the model download (get it later by running install.sh again)
#   ./install.sh --pack FILE          use a Qwen4-35B-A3B-NVFP4.basalt you already have (linked, not copied)
#   ./install.sh --yes                do not stop at warnings (hardware other than the one this was tuned on)
#
# Nothing needs sudo. Everything lands inside this folder, except the optional harness settings
# (~/.pi and ~/.dsh) and, if you ask for a harness and have no Node.js, a user-level Node in ~/.local.
set -euo pipefail

REPO="Nesbesss/qwen4-5060ti"                       # set when the kit is published; used by the one-line installer
BASALT_VERSION="0.7.0"
BASALT_SHA256="a07e227d5be05c4e0e59750330c953efa47d6c3b12efec49c21762f5fed00c80"
PACK_NAME="Qwen4-35B-A3B-NVFP4.basalt"
PACK_URL="https://huggingface.co/jesdga/Qwen4-35B-A3B-Basalt/resolve/main/$PACK_NAME"
PACK_SHA256="bf3508be2b110236fe6142182821ef774a7dce3fa18f0c5dc94cd7c49d2531fb"
PACK_BYTES=34384266479
CUDA_WHEELS="nvidia-cuda-runtime==13.0.96 nvidia-cublas==13.1.0.3"   # the CUDA 13.0 runtime the engine was built with

say()  { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; WARNED=1; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }
WARNED=0; YES=0; MODEL=1; PACK=""; WITH_PI=0; WITH_DSH=0

while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) YES=1 ;;
    --no-model) MODEL=0 ;;
    --pack) PACK="${2:-}"; [ -f "$PACK" ] || die "--pack needs an existing file"; shift ;;
    --with-pi) WITH_PI=1 ;;
    --with-dsh) WITH_DSH=1 ;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
  shift
done

# ---- when run through "curl ... | bash" there is no folder yet: fetch the kit, then continue from inside it
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -z "$HERE" ] || [ ! -f "$HERE/qwen4" ]; then
  [ "$REPO" != "OWNER/REPO" ] || die "run install.sh from inside the kit folder"
  DEST="${QWEN4_HOME:-$HOME/qwen4-5060ti}"
  say "Fetching the kit into $DEST"
  mkdir -p "$DEST"
  curl -fsSL "https://github.com/$REPO/archive/refs/heads/main.tar.gz" | tar xz -C "$DEST" --strip-components=1
  args=(); [ $YES = 1 ] && args+=(--yes); [ $MODEL = 0 ] && args+=(--no-model); [ -n "$PACK" ] && args+=(--pack "$PACK")
  [ $WITH_PI = 1 ] && args+=(--with-pi); [ $WITH_DSH = 1 ] && args+=(--with-dsh)
  exec bash "$DEST/install.sh" "${args[@]}"
fi
cd "$HERE"

# ---- 1. is this machine able to run it?
say "Checking this machine"
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || die "this kit is for Linux on x86-64"
for tool in curl tar sha256sum python3 awk; do command -v "$tool" >/dev/null || die "missing program: $tool"; done
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || die "Python 3.12 or newer is needed (found $(python3 --version 2>&1))"
command -v nvidia-smi >/dev/null || die "nvidia-smi not found: install the NVIDIA driver (580.95.05 or newer) first"
GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
GPU_MIB="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1)"
GPU_CAP="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -1 || true)"
DRIVER="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)"
case "$GPU_CAP" in 12.*) ;; *) die "the engine needs an RTX 50-series (Blackwell) GPU; this one is $GPU_NAME (compute capability ${GPU_CAP:-unknown})" ;; esac
ver_ge() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" = "$2" ]; }
ver_ge "$DRIVER" 580.95.05 || die "NVIDIA driver $DRIVER is too old: 580.95.05 or newer is needed"
case "$DRIVER" in 615.*) ver_ge "$DRIVER" 615.71.09 || die "NVIDIA driver $DRIVER makes replies loop endlessly: update to 615.71.09 or newer" ;; esac
[ "$GPU_MIB" -ge 15000 ] || warn "this GPU has $((GPU_MIB / 1024)) GiB: the settings are tuned for 16 GB and fewer experts will fit on the card"
case "$GPU_NAME" in *5060\ Ti*) ;; *) warn "tuned and measured on an RTX 5060 Ti 16 GB; yours is $GPU_NAME (it should work, speeds will differ)" ;; esac
RAM_GIB=$(awk '/MemTotal/{printf "%d", $2 / 1048576}' /proc/meminfo)
[ "$RAM_GIB" -ge 29 ] || warn "this machine has $RAM_GIB GiB of RAM; the model's file cache wants about 17 GiB free, so expect slower replies"
if grep -qi -E "microsoft|wsl" /proc/version 2>/dev/null; then
  warn "this is WSL2, which the kit was not measured on. Windows gives WSL half of your RAM by default: set memory=28GB under [wsl2] in %UserProfile%\\.wslconfig and run wsl --shutdown, or the engine will stop requests with \"RAM critical\""
fi
GLIBC="$(ldd --version | head -1 | awk '{print $NF}')"
ver_ge "$GLIBC" 2.38 || die "glibc $GLIBC is too old for the prebuilt engine (2.38 needed, e.g. Ubuntu 24.04 or newer)"
NEED_GB=$([ $MODEL = 1 ] && [ -z "$PACK" ] && [ ! -f "models/$PACK_NAME.verified" ] && echo 40 || echo 3)
FREE_GB=$(df -BG --output=avail . | tail -1 | tr -dc '0-9')
[ "$FREE_GB" -ge "$NEED_GB" ] || die "not enough disk space here: $FREE_GB GB free, about $NEED_GB GB needed"
echo "    $GPU_NAME, $(( (GPU_MIB + 512) / 1024 )) GB, driver $DRIVER · $RAM_GIB GiB RAM · $FREE_GB GB disk free"
if [ $WARNED = 1 ] && [ $YES = 0 ]; then
  if [ -t 0 ]; then read -r -p "Continue anyway? [y/N] " a; case "$a" in y|Y|yes) ;; *) exit 1 ;; esac
  else die "stopped at the warnings above; run again with --yes to continue anyway"; fi
fi

# ---- 2. the engine (Basalt, prebuilt release)
ENGINE="engine/basalt-v$BASALT_VERSION-linux-x64"
if [ ! -x "$ENGINE/bin/basalt" ]; then
  say "Downloading the Basalt $BASALT_VERSION engine (116 MB)"
  mkdir -p engine
  curl -fL -# --retry 5 -C - -o engine/basalt.tar.gz "https://github.com/jesdga95/basalt/releases/download/v$BASALT_VERSION/basalt-v$BASALT_VERSION-linux-x64.tar.gz"
  echo "$BASALT_SHA256  engine/basalt.tar.gz" | sha256sum -c - >/dev/null || die "the engine download does not match its checksum; delete engine/basalt.tar.gz and run again"
  tar xzf engine/basalt.tar.gz -C engine && rm -f engine/basalt.tar.gz
fi

# ---- 3. its Python environment, plus NVIDIA's CUDA 13 runtime libraries from their official wheels
if [ ! -f "$ENGINE/.venv/.kit-ready" ]; then
  say "Setting up the Python environment and the CUDA runtime (about 450 MB)"
  rm -rf "$ENGINE/.venv"
  if ! python3 -m venv "$ENGINE/.venv" >/dev/null 2>&1; then      # Debian/Ubuntu without python3-venv: bring pip ourselves
    rm -rf "$ENGINE/.venv"; python3 -m venv --without-pip "$ENGINE/.venv"
    PIP_URL="$(curl -fsSL https://pypi.org/pypi/pip/json | python3 -c 'import json,sys; print([u["url"] for u in json.load(sys.stdin)["urls"] if u["filename"].endswith("py3-none-any.whl")][0])')"
    curl -fsSL -o engine/pip.whl "$PIP_URL"
    # pip can run straight from its wheel; --ignore-installed makes it put a real copy into the environment
    "$ENGINE/.venv/bin/python" engine/pip.whl/pip install --disable-pip-version-check -q --ignore-installed pip
    rm -f engine/pip.whl
  fi
  # shellcheck disable=SC2086
  "$ENGINE/.venv/bin/python" -m pip install --disable-pip-version-check -q --only-binary=:all: -r "$ENGINE/requirements.txt" $CUDA_WHEELS
  touch "$ENGINE/.venv/.kit-ready"
fi
mkdir -p run profiles models
CUDA_DIRS="$(find "$ENGINE/.venv" \( -name 'libcudart.so.13*' -o -name 'libcublas.so.13*' \) -printf '%h\n' | sort -u | paste -sd: -)"
[ -n "$CUDA_DIRS" ] || die "the CUDA runtime libraries were not installed; delete $ENGINE/.venv and run again"
( cd "$HERE" && for d in ${CUDA_DIRS//:/ }; do (cd "$d" && pwd); done | paste -sd: - ) > run/cuda-lib-path
LD_LIBRARY_PATH="$(cat run/cuda-lib-path)" "$ENGINE/bin/basalt" --version >/dev/null 2>&1 || die "the engine does not start on this machine: run  LD_LIBRARY_PATH=\$(cat run/cuda-lib-path) $ENGINE/bin/basalt --version  to see why"
echo "    engine ready: Basalt $(LD_LIBRARY_PATH="$(cat run/cuda-lib-path)" "$ENGINE/bin/basalt" --version 2>/dev/null | tail -1)"

# ---- 4. the model pack
if [ -n "$PACK" ]; then
  ln -sf "$(readlink -f "$PACK")" "models/$PACK_NAME"; touch "models/$PACK_NAME.verified"
  echo "    using your pack: $PACK"
elif [ $MODEL = 1 ] && [ ! -f "models/$PACK_NAME.verified" ]; then
  say "Downloading the model (34 GB). This can be interrupted and resumed by running install.sh again."
  curl -fL --retry 8 --retry-delay 5 -C - -o "models/$PACK_NAME" "$PACK_URL"
  [ "$(stat -c %s "models/$PACK_NAME")" = "$PACK_BYTES" ] || die "the model download is incomplete; run install.sh again to resume"
  say "Verifying the model file (a minute or two)"
  echo "$PACK_SHA256  models/$PACK_NAME" | sha256sum -c - >/dev/null || die "the model file does not match its checksum; delete models/$PACK_NAME and run again"
  touch "models/$PACK_NAME.verified"
fi

# ---- 5. settings and a starting expert ranking learned on this card
[ -f config.env ] || cp config.env.example config.env
[ -f profiles/learned.prof ] || cp profiles/seed.prof profiles/learned.prof
chmod +x qwen4 harness/pi/setup.sh harness/dsh/setup.sh tools/install-node.sh

[ $WITH_PI = 1 ] && ./harness/pi/setup.sh
[ $WITH_DSH = 1 ] && ./harness/dsh/setup.sh

say "Done."
if [ -f "models/$PACK_NAME.verified" ]; then
  cat <<EOF

  Start the server:      $HERE/qwen4 start
  Your endpoint:         http://127.0.0.1:8080/v1      (OpenAI-compatible; any API key works)
  Live monitor:          http://127.0.0.1:8090          (starts with the server)
  Stop it:               $HERE/qwen4 stop
  Coding agents:         ./harness/pi/setup.sh   or   ./harness/dsh/setup.sh
EOF
else
  echo; echo "  The model is not downloaded yet: run ./install.sh again without --no-model."
fi
