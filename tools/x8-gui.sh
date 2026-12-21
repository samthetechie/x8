#!/usr/bin/env bash
set -u

GTK_THEME_NAME="${GTK_THEME_NAME:-Adwaita:dark}"
X8CTL="${X8CTL:-$(command -v x8ctl 2>/dev/null || true)}"

if [[ -z "$X8CTL" ]]; then
    HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
    if [[ -x "$HERE/x8ctl.py" ]]; then
        X8CTL="$HERE/x8ctl.py"
    else
        GTK_THEME="$GTK_THEME_NAME" zenity --error --title="X8" --text="x8ctl not found. Run install-local.sh first."
        exit 1
    fi
fi

z() { GTK_THEME="$GTK_THEME_NAME" zenity "$@"; }
escape_markup() { sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g'; }

show_result() {
    local title="$1" output="$2" rc="$3"
    local escaped
    escaped="$(printf '%s' "$output" | escape_markup)"
    if [[ $rc -eq 0 ]]; then
        z --info --title="$title" --width=520 --text="$escaped"
    else
        z --error --title="$title" --width=600 --text="$escaped"
    fi
}

run_ctl() {
    local title="$1"; shift
    local output rc
    output="$($X8CTL "$@" 2>&1)"; rc=$?
    show_result "$title" "$output" "$rc"
    return $rc
}

measure() {
    local kind="$1" title="$2"
    local tmp pid rc output
    tmp="$(mktemp)"
    "$X8CTL" "$kind" start >"$tmp" 2>&1 & pid=$!
    (
        while kill -0 "$pid" 2>/dev/null; do
            echo "# Measuring… keep the watch in position"
            echo "20"
            sleep 1
        done
    ) | z --progress --pulsate --auto-close --no-cancel --title="$title" --text="Starting measurement…" --width=420 >/dev/null 2>&1
    wait "$pid"; rc=$?
    output="$(cat "$tmp")"; rm -f "$tmp"
    show_result "$title" "$output" "$rc"
}

read_settings() {
    local tmp setting
    tmp="$(mktemp)"
    {
        echo "X8 settings"
        echo "==========="
        echo
        for setting in goal time-format watch-face units language quick-view sedentary device-version dnd quick-view-time move-period supported-watch-faces; do
            echo "[$setting]"
            "$X8CTL" query "$setting" 2>&1 || true
            echo
        done
    } >"$tmp"
    z --text-info --title="X8 Settings" --filename="$tmp" --width=760 --height=600
    rm -f "$tmp"
}

while true; do
    ACTION="$(z --list --title="X8 Watch" --text="Linux controller" --column="Action" \
        "Status" \
        "Find Watch" \
        "Heart Rate" \
        "SpO₂" \
        "Blood Pressure" \
        "Sync Time" \
        "Watch Face" \
        "Step Goal" \
        "Quick View" \
        "Time Format" \
        "Units" \
        "Language" \
        "Sedentary Reminder" \
        "Do Not Disturb" \
        "Send Notification" \
        "Weather" \
        "Read Settings" \
        "Doctor" \
        "Restart Backend" \
        "Quit" \
        --height=650 --width=390)" || exit 0

    case "$ACTION" in
        "Status") run_ctl "X8 Status" status ;;
        "Find Watch") run_ctl "Find Watch" find-watch ;;
        "Heart Rate") measure heart-rate "Heart Rate" ;;
        "SpO₂") measure spo2 "SpO₂" ;;
        "Blood Pressure") measure blood-pressure "Blood Pressure" ;;
        "Sync Time") run_ctl "Sync Time" sync-time ;;

        "Watch Face")
            MODE="$(z --list --title="Watch Face" --column="Action" "Read Current" "Set Index" --height=190 --width=300)" || continue
            if [[ "$MODE" == "Read Current" ]]; then
                run_ctl "Watch Face" query watch-face
            else
                VALUE="$(z --scale --title="Watch Face" --text="Watch-face index" --min-value=0 --max-value=255 --value=1)" || continue
                run_ctl "Watch Face" set watch-face "$VALUE"
            fi
            ;;

        "Step Goal")
            MODE="$(z --list --title="Step Goal" --column="Action" "Read Current" "Set Goal" --height=190 --width=300)" || continue
            if [[ "$MODE" == "Read Current" ]]; then
                run_ctl "Step Goal" query goal
            else
                VALUE="$(z --entry --title="Step Goal" --text="Daily step goal" --entry-text="10000")" || continue
                [[ "$VALUE" =~ ^[0-9]+$ ]] || { z --error --title="Step Goal" --text="Enter an integer."; continue; }
                run_ctl "Step Goal" set goal "$VALUE"
            fi
            ;;

        "Quick View")
            MODE="$(z --list --title="Quick View" --column="Action" "Read Current" Enable Disable --height=220 --width=300)" || continue
            case "$MODE" in
                "Read Current") run_ctl "Quick View" query quick-view ;;
                Enable) run_ctl "Quick View" set quick-view on ;;
                Disable) run_ctl "Quick View" set quick-view off ;;
            esac
            ;;

        "Time Format")
            MODE="$(z --list --title="Time Format" --column="Mode" "Read Current" "12 hour" "24 hour" --height=220 --width=300)" || continue
            case "$MODE" in
                "Read Current") run_ctl "Time Format" query time-format ;;
                "12 hour") run_ctl "Time Format" set time-format 0 ;;
                "24 hour") run_ctl "Time Format" set time-format 1 ;;
            esac
            ;;

        "Units")
            MODE="$(z --list --title="Units" --column="Mode" "Read Current" "System 0" "System 1" --height=220 --width=300)" || continue
            case "$MODE" in
                "Read Current") run_ctl "Units" query units ;;
                "System 0") run_ctl "Units" set units 0 ;;
                "System 1") run_ctl "Units" set units 1 ;;
            esac
            ;;

        "Language")
            MODE="$(z --list --title="Language" --column="Action" "Read Current" "Set Index" --height=190 --width=300)" || continue
            if [[ "$MODE" == "Read Current" ]]; then
                run_ctl "Language" query language
            else
                VALUE="$(z --scale --title="Language" --text="Language index" --min-value=0 --max-value=255 --value=0)" || continue
                run_ctl "Language" set language "$VALUE"
            fi
            ;;

        "Sedentary Reminder")
            MODE="$(z --list --title="Sedentary Reminder" --column="Action" "Read Current" Enable Disable --height=220 --width=320)" || continue
            case "$MODE" in
                "Read Current") run_ctl "Sedentary Reminder" query sedentary ;;
                Enable) run_ctl "Sedentary Reminder" set sedentary on ;;
                Disable) run_ctl "Sedentary Reminder" set sedentary off ;;
            esac
            ;;

        "Do Not Disturb")
            MODE="$(z --list --title="Do Not Disturb" --column="Action" "Read Current" "Set Schedule" --height=190 --width=320)" || continue
            if [[ "$MODE" == "Read Current" ]]; then
                run_ctl "Do Not Disturb" query dnd
            else
                START="$(z --entry --title="DND" --text="Start (HH:MM)" --entry-text="23:00")" || continue
                END="$(z --entry --title="DND" --text="End (HH:MM)" --entry-text="07:00")" || continue
                run_ctl "Do Not Disturb" set dnd "$START" "$END"
            fi
            ;;

        "Send Notification")
            TITLE="$(z --entry --title="Notification" --text="Title" --entry-text="Hello X8")" || continue
            BODY="$(z --entry --title="Notification" --text="Message" --entry-text="Message from Linux")" || continue
            run_ctl "Notification" notify "$TITLE" --body "$BODY"
            ;;

        "Weather")
            TEMP="$(z --scale --title="Weather" --text="Temperature °C" --min-value=-30 --max-value=50 --value=12)" || continue
            CONDITION="$(z --list --title="Weather" --column="Condition" sunny cloudy foggy overcast rainy snowy wind haze --height=330 --width=300)" || continue
            CITY="$(z --entry --title="Weather" --text="City label" --entry-text="LOC")" || continue
            run_ctl "Weather" weather --temp "$TEMP" --condition "$CONDITION" --city "$CITY"
            ;;

        "Read Settings") read_settings ;;
        "Doctor") run_ctl "X8 Doctor" doctor ;;
        "Restart Backend") run_ctl "X8 Backend" daemon restart ;;
        "Quit") exit 0 ;;
    esac
done
