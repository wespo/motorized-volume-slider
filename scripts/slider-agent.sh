#!/bin/bash
# Turn the background volume-sync LaunchAgent on or off.
#
#   scripts/slider-agent.sh enable [-v]   start now and at every login (-v: verbose log)
#   scripts/slider-agent.sh disable       stop now and don't start at login
#   scripts/slider-agent.sh restart       restart (e.g. after updating the code)
#   scripts/slider-agent.sh status        is it running? is the Pico connected?
#   scripts/slider-agent.sh logs          follow the log (Ctrl-C to stop)
#
# While enabled, the agent owns the Pico's serial port: disable it before
# using MicroPico or mpremote, then enable it again afterwards.

set -euo pipefail

LABEL="local.motorized-volume-slider"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/motorized-volume-slider.log"
PY="$REPO/host/.venv/bin/python"
DOMAIN="gui/$(id -u)"

loaded() { launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; }

write_plist() {
    local verbose_arg=""
    [[ "${1:-}" == "-v" ]] && verbose_arg="<string>-v</string>"
    mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG")"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$PY</string>
        <string>-u</string>
        <string>$REPO/host/host_sync.py</string>
        $verbose_arg
    </array>
    <key>WorkingDirectory</key>
    <string>$REPO/host</string>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>10</integer>
    <key>ProcessType</key>
    <string>Interactive</string>
    <key>StandardOutPath</key>
    <string>$LOG</string>
    <key>StandardErrorPath</key>
    <string>$LOG</string>
</dict>
</plist>
EOF
    plutil -lint -s "$PLIST"
}

cmd_enable() {
    if [[ ! -x "$PY" ]]; then
        echo "Host environment missing ($PY). Run scripts/setup.sh first." >&2
        exit 1
    fi
    # Keep the log from growing forever: start fresh if it's over 5 MB.
    if [[ -f "$LOG" && $(stat -f %z "$LOG") -gt 5000000 ]]; then
        mv "$LOG" "$LOG.old"
    fi
    loaded && launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    write_plist "${1:-}"
    launchctl bootstrap "$DOMAIN" "$PLIST"
    echo "Enabled: volume sync runs now and at every login."
    sleep 2
    cmd_status
}

cmd_disable() {
    if loaded; then
        launchctl bootout "$DOMAIN/$LABEL"
    fi
    rm -f "$PLIST"
    echo "Disabled: volume sync stopped and won't start at login."
}

cmd_restart() {
    if ! loaded; then
        echo "Not enabled. Use: $0 enable" >&2
        exit 1
    fi
    launchctl kickstart -k "$DOMAIN/$LABEL"
    echo "Restarted."
}

cmd_status() {
    if loaded; then
        local info pid
        info="$(launchctl print "$DOMAIN/$LABEL")"
        pid="$(awk '/^\tpid = / {print $3}' <<<"$info")"
        if [[ -n "$pid" ]]; then
            echo "Agent:  enabled, running (pid $pid)"
        else
            echo "Agent:  enabled, NOT running ($(awk -F' = ' '/last exit code/ {print "last exit " $2}' <<<"$info"))"
        fi
    else
        echo "Agent:  disabled"
    fi
    if ls /dev/cu.usbmodem* >/dev/null 2>&1; then
        echo "Pico:   connected ($(ls /dev/cu.usbmodem* | head -1))"
    else
        echo "Pico:   not connected"
    fi
    if [[ -f "$LOG" ]]; then
        echo "Log:    $LOG"
        tail -n 5 "$LOG" | sed 's/^/        /'
    fi
}

cmd_logs() {
    touch "$LOG"
    tail -n 30 -f "$LOG"
}

case "${1:-}" in
    enable)  cmd_enable "${2:-}" ;;
    disable) cmd_disable ;;
    restart) cmd_restart ;;
    status)  cmd_status ;;
    logs)    cmd_logs ;;
    *)
        sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
        exit 1
        ;;
esac
