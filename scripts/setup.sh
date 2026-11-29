#!/bin/bash
# One-time setup of the motorized volume slider on a Mac.
#
#   git clone git@github.com:wespo/motorized-volume-slider.git
#   cd motorized-volume-slider
#   scripts/setup.sh [--upload-firmware] [--enable-agent]
#
#   --upload-firmware   copy firmware/*.py to the connected Pico (replaces
#                       files of the same name on the board)
#   --enable-agent      start background volume sync now and at every login
#
# Safe to re-run: every step skips work that's already done.

set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
UPLOAD=0
AGENT=0
for arg in "$@"; do
    case "$arg" in
        --upload-firmware) UPLOAD=1 ;;
        --enable-agent)    AGENT=1 ;;
        -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 1 ;;
    esac
done

step() { printf '\n==> %s\n' "$1"; }

[[ "$(uname)" == "Darwin" ]] || { echo "This script is for macOS." >&2; exit 1; }

step "Checking Homebrew"
if ! command -v brew >/dev/null 2>&1; then
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
        [[ -x "$b" ]] && eval "$("$b" shellenv)" && break
    done
fi
if ! command -v brew >/dev/null 2>&1; then
    echo "Homebrew is not installed. Install it from https://brew.sh, then re-run this script." >&2
    exit 1
fi
echo "ok: $(brew --version | head -1)"

step "Checking uv"
if ! command -v uv >/dev/null 2>&1; then
    brew install uv
fi
echo "ok: $(uv --version)"

step "Creating the host Python environment"
(cd "$REPO/host" && uv sync --quiet && uv run --quiet pytest -q)

step "Installing mpremote (MicroPython file transfer tool)"
uv tool install --quiet mpremote 2>/dev/null || uv tool upgrade --quiet mpremote
MPREMOTE="$(uv tool dir --bin)/mpremote"
echo "ok: $("$MPREMOTE" version)"

if [[ $UPLOAD -eq 1 ]]; then
    step "Uploading firmware to the Pico"
    PORT="$(ls /dev/cu.usbmodem* 2>/dev/null | head -1 || true)"
    if [[ -z "$PORT" ]]; then
        echo "No Pico found on USB. Plug it in (MicroPython must already be flashed) and re-run." >&2
        exit 1
    fi
    if [[ -f "$HOME/Library/LaunchAgents/local.motorized-volume-slider.plist" ]]; then
        "$REPO/scripts/slider-agent.sh" disable  # frees the port; re-enabled below if requested
        AGENT_WAS_ON=1
        sleep 1
    fi
    # Anything else on the port (host_sync.py, MicroPico, a serial monitor)
    # would collide with the upload and can interrupt the board mid-transfer.
    DEV="${PORT#/dev/cu.}"
    HOLDERS="$(lsof 2>/dev/null | awk -v d="$DEV" '$NF ~ d {print $1 " (pid " $2 ")"}' | sort -u || true)"
    if [[ -n "$HOLDERS" ]]; then
        echo "The Pico's serial port is in use by: $HOLDERS" >&2
        echo "Stop it (Ctrl-C host_sync.py, or disconnect MicroPico in VS Code) and re-run." >&2
        exit 1
    fi
    echo "Board files before upload:"
    "$MPREMOTE" connect "$PORT" fs ls
    (cd "$REPO/firmware" && "$MPREMOTE" connect "$PORT" cp ./*.py :)
    "$MPREMOTE" connect "$PORT" reset
    echo "Firmware uploaded and board reset."
    [[ "${AGENT_WAS_ON:-0}" -eq 1 ]] && AGENT=1
fi

if [[ $AGENT -eq 1 ]]; then
    step "Enabling background volume sync"
    "$REPO/scripts/slider-agent.sh" enable
else
    cat <<EOF

Setup complete. Next steps:
  Run once in a terminal:    cd host && uv run host_sync.py -v
  Or run in the background:  scripts/slider-agent.sh enable
EOF
fi
