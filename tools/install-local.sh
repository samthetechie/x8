#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${X8_BIN_DIR:-$HOME/.local/bin}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/x8"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
SERVICE_TOOLS_DIR="$HERE"
PYTHON_BIN="${X8_PYTHON:-/usr/bin/python3}"
if [[ ! -x "$PYTHON_BIN" ]]; then
    echo "Error: X8_PYTHON is not executable: $PYTHON_BIN" >&2
    exit 1
fi
if [[ "$PYTHON_BIN" != /* ]]; then
    PYTHON_BIN="$(cd -- "$(dirname -- "$PYTHON_BIN")" && pwd -P)/$(basename -- "$PYTHON_BIN")"
fi
DEPLOYED_TOOLS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/x8/current/tools"
if [[ -d "$DEPLOYED_TOOLS_DIR" ]]; then
    SERVICE_TOOLS_DIR="$DEPLOYED_TOOLS_DIR"
fi
RUNTIME_DIR="${XDG_RUNTIME_DIR:-$HOME/.cache}/x8"
SOCKET_PATH="$RUNTIME_DIR/x8d.sock"
SERVICE_PATH="$SYSTEMD_DIR/x8d.service"
BRIDGE_SERVICE_PATH="$SYSTEMD_DIR/x8-notify-bridge.service"
ACTIONS_SERVICE_PATH="$SYSTEMD_DIR/x8-actions.service"
WEATHER_SERVICE_PATH="$SYSTEMD_DIR/x8-weather.service"

MODE="${1:-}"

mkdir -p "$BIN_DIR" "$CONFIG_DIR" "$APP_DIR" "$RUNTIME_DIR"

# Browser/chat downloads do not reliably preserve executable mode bits.
chmod +x \
    "$HERE/x8ctl.py" \
    "$HERE/x8d.py" \
    "$HERE/x8-notify-bridge.py" \
    "$HERE/x8-actions.py" \
    "$HERE/x8-weather.py" \
    "$HERE/x8.py" \
    "$HERE/x8-gui.sh" \
    "$HERE/install-local.sh"

ln -sfn "$SERVICE_TOOLS_DIR/x8ctl.py" "$BIN_DIR/x8ctl"
ln -sfn "$SERVICE_TOOLS_DIR/x8-notify-bridge.py" "$BIN_DIR/x8-notify-bridge"
ln -sfn "$SERVICE_TOOLS_DIR/x8-actions.py" "$BIN_DIR/x8-actions"
ln -sfn "$SERVICE_TOOLS_DIR/x8-weather.py" "$BIN_DIR/x8-weather"
ln -sfn "$SERVICE_TOOLS_DIR/x8-gui.sh" "$BIN_DIR/x8-gui"
if [[ -f "$SERVICE_TOOLS_DIR/x8-lifecycle.py" ]]; then
    chmod +x "$SERVICE_TOOLS_DIR/x8-lifecycle.py"
    ln -sfn "$SERVICE_TOOLS_DIR/x8-lifecycle.py" "$BIN_DIR/x8-lifecycle"
fi

if [[ ! -f "$CONFIG_DIR/config.toml" ]]; then
    cat > "$CONFIG_DIR/config.toml" <<'EOF'
# X8 / Moyoung local controller
[watch]
address = "AA:BB:CC:DD:EE:FF" # replace with the watch's BLE peer address
adapter = "auto"
discovery_timeout = 8.0
reconnect_delay = 3.0
command_connect_timeout = 25.0

[weather]
enabled = false
provider = "open-meteo"
timezone = "auto"
label = "LOC"
update_interval = 1800
request_min_interval = 300

[logging]
max_bytes = 5000000
backups = 3

[notification_bridge]
# Case-insensitive shell-style patterns. Empty allowlist forwards ordinary apps.
allowlist = []
denylist = []
forward_timeout = 5.0
EOF
fi

cat > "$APP_DIR/x8-watch.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=X8 Watch
Comment=Control the X8 Moyoung smartwatch
Exec=$BIN_DIR/x8-gui
Icon=preferences-system
Terminal=false
Categories=Utility;
EOF
chmod 644 "$APP_DIR/x8-watch.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

service_known() {
    command -v systemctl >/dev/null 2>&1 &&
    systemctl --user show x8d.service --property=LoadState --value 2>/dev/null |
        grep -qvx 'not-found'
}

require_systemctl() {
    if ! command -v systemctl >/dev/null 2>&1; then
        echo "Error: systemctl is not available for this service operation" >&2
        exit 1
    fi
}

service_enabled() {
    command -v systemctl >/dev/null 2>&1 &&
    systemctl --user is-enabled x8d.service >/dev/null 2>&1
}

service_active() {
    command -v systemctl >/dev/null 2>&1 &&
    systemctl --user is-active x8d.service >/dev/null 2>&1
}

stop_standalone_daemon() {
    # First ask a standalone daemon politely over its Unix socket.
    if [[ -S "$SOCKET_PATH" ]]; then
        /usr/bin/python3 - "$SOCKET_PATH" <<'PY' >/dev/null 2>&1 || true
import json
import socket
import sys

path = sys.argv[1]
try:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        s.connect(path)
        s.sendall(b'{"cmd":"stop-daemon"}\n')
        try:
            s.recv(4096)
        except socket.timeout:
            pass
except OSError:
    pass
PY
    fi

    # Give it a short bounded grace period.
    for _ in {1..20}; do
        if ! pgrep -u "$UID" -f -- "$HERE/x8d.py" >/dev/null 2>&1; then
            break
        fi
        sleep 0.1
    done

    # If a manually-started copy is still alive, terminate only this repo's x8d.
    mapfile -t pids < <(pgrep -u "$UID" -f -- "$HERE/x8d.py" || true)
    if ((${#pids[@]})); then
        kill "${pids[@]}" 2>/dev/null || true
        for _ in {1..20}; do
            mapfile -t pids < <(pgrep -u "$UID" -f -- "$HERE/x8d.py" || true)
            ((${#pids[@]} == 0)) && break
            sleep 0.1
        done
    fi

    rm -f "$SOCKET_PATH"
}

write_service() {
    mkdir -p "$SYSTEMD_DIR"
    cat > "$SERVICE_PATH" <<EOF
[Unit]
Description=X8 Moyoung smartwatch backend
After=bluetooth.target
Wants=bluetooth.target

[Service]
Type=simple
ExecStart=$PYTHON_BIN $SERVICE_TOOLS_DIR/x8d.py
Restart=on-failure
RestartSec=3
TimeoutStopSec=8
KillMode=mixed

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
}

write_bridge_service() {
    mkdir -p "$SYSTEMD_DIR"
    cat > "$BRIDGE_SERVICE_PATH" <<EOF
[Unit]
Description=X8 desktop notification bridge
After=graphical-session.target x8d.service

[Service]
Type=simple
ExecStart=$PYTHON_BIN $SERVICE_TOOLS_DIR/x8-notify-bridge.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
}

write_companion_service() {
    local path="$1" description="$2" script="$3"
    mkdir -p "$SYSTEMD_DIR"
    cat > "$path" <<EOF
[Unit]
Description=$description
Wants=x8d.service
After=x8d.service

[Service]
Type=simple
ExecStart=$PYTHON_BIN $SERVICE_TOOLS_DIR/$script
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
}

case "$MODE" in
    --enable-service)
        if ! command -v systemctl >/dev/null 2>&1; then
            echo "Error: systemctl is not available; cannot enable x8d.service" >&2
            exit 1
        fi

        echo "Migrating x8d ownership to systemd --user ..."

        # Stop systemd first if an older unit is already running.
        systemctl --user stop x8d.service >/dev/null 2>&1 || true

        # Then remove any old standalone daemon/socket before systemd takes ownership.
        stop_standalone_daemon

        write_service
        systemctl --user enable x8d.service >/dev/null
        systemctl --user start x8d.service

        echo "Enabled user service: x8d.service"
        ;;

    --disable-service)
        if command -v systemctl >/dev/null 2>&1; then
            systemctl --user disable --now x8d.service >/dev/null 2>&1 || true
        fi
        rm -f "$SERVICE_PATH"
        rm -f "$SOCKET_PATH"
        command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload || true
        echo "Disabled x8d.service. Standalone mode will be used on next x8ctl command."
        ;;

    --install-notify-bridge)
        if ! command -v systemctl >/dev/null 2>&1; then
            echo "Error: systemctl is not available; cannot install x8-notify-bridge.service" >&2
            exit 1
        fi
        write_bridge_service
        echo "Installed user service: x8-notify-bridge.service"
        ;;

    --enable-notify-bridge)
        if ! command -v systemctl >/dev/null 2>&1; then
            echo "Error: systemctl is not available; cannot enable x8-notify-bridge.service" >&2
            exit 1
        fi
        write_bridge_service
        systemctl --user enable --now x8-notify-bridge.service
        echo "Enabled user service: x8-notify-bridge.service"
        ;;

    --disable-notify-bridge)
        if command -v systemctl >/dev/null 2>&1; then
            systemctl --user disable --now x8-notify-bridge.service >/dev/null 2>&1 || true
        fi
        rm -f "$BRIDGE_SERVICE_PATH"
        command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload || true
        echo "Disabled x8-notify-bridge.service."
        ;;

    --install-actions)
        require_systemctl
        write_companion_service "$ACTIONS_SERVICE_PATH" "X8 watch desktop actions" "x8-actions.py"
        echo "Installed user service: x8-actions.service"
        ;;

    --enable-actions)
        require_systemctl
        write_companion_service "$ACTIONS_SERVICE_PATH" "X8 watch desktop actions" "x8-actions.py"
        systemctl --user enable --now x8-actions.service
        echo "Enabled user service: x8-actions.service"
        ;;

    --disable-actions)
        command -v systemctl >/dev/null 2>&1 && systemctl --user disable --now x8-actions.service >/dev/null 2>&1 || true
        rm -f "$ACTIONS_SERVICE_PATH"
        command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload || true
        echo "Disabled x8-actions.service."
        ;;

    --install-weather)
        require_systemctl
        write_companion_service "$WEATHER_SERVICE_PATH" "X8 automatic weather" "x8-weather.py"
        echo "Installed user service: x8-weather.service"
        ;;

    --enable-weather)
        require_systemctl
        write_companion_service "$WEATHER_SERVICE_PATH" "X8 automatic weather" "x8-weather.py"
        systemctl --user enable --now x8-weather.service
        echo "Enabled user service: x8-weather.service"
        ;;

    --disable-weather)
        command -v systemctl >/dev/null 2>&1 && systemctl --user disable --now x8-weather.service >/dev/null 2>&1 || true
        rm -f "$WEATHER_SERVICE_PATH"
        command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload || true
        echo "Disabled x8-weather.service."
        ;;

    "")
        # Reinstall/update behavior:
        # Once a service unit exists, systemd remains the sole lifecycle owner.
        # Never spawn a second standalone daemon.
        if service_known; then
            echo "x8d.service detected; restarting systemd-owned daemon ..."
            systemctl --user restart x8d.service
        else
            "$PYTHON_BIN" "$HERE/x8ctl.py" daemon start
        fi
        ;;

    *)
        echo "Usage: $0 [--enable-service|--disable-service|--install-notify-bridge|--enable-notify-bridge|--disable-notify-bridge|--install-actions|--enable-actions|--disable-actions|--install-weather|--enable-weather|--disable-weather]" >&2
        exit 2
        ;;
esac

cat <<EOF

Installed:
  $BIN_DIR/x8ctl
  $BIN_DIR/x8-notify-bridge
  $BIN_DIR/x8-actions
  $BIN_DIR/x8-weather
  $BIN_DIR/x8-gui
  $APP_DIR/x8-watch.desktop
  $CONFIG_DIR/config.toml

Daemon ownership:
EOF

if service_known; then
    echo "  systemd --user (x8d.service)"
else
    echo "  standalone x8d (auto-started by x8ctl)"
fi

cat <<EOF

Try:
  x8ctl doctor
  x8ctl status
  x8-gui

Service controls:
  $HERE/install-local.sh --enable-service
  $HERE/install-local.sh --disable-service
  $HERE/install-local.sh --install-notify-bridge
  systemctl --user start x8-notify-bridge.service
  systemctl --user stop x8-notify-bridge.service
  systemctl --user status x8-notify-bridge.service
  $HERE/install-local.sh --enable-actions
  $HERE/install-local.sh --enable-weather
EOF
