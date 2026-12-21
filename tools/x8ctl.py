#!/usr/bin/env python3
"""Human-friendly client for the persistent X8 daemon."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any
from contextlib import suppress

DEFAULT_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "x8" / "config.toml"
DEFAULT_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", Path.home() / ".cache")) / "x8"
DEFAULT_SOCKET = DEFAULT_RUNTIME_DIR / "x8d.sock"
SCRIPT_DIR = Path(__file__).resolve().parent
DAEMON = SCRIPT_DIR / "x8d.py"
CONDITIONS = ("cloudy", "foggy", "overcast", "rainy", "snowy", "sunny", "wind", "haze")
HELP_FORMATTER = argparse.RawDescriptionHelpFormatter


def send_request(req: dict[str, Any], socket_path: Path, timeout: float = 120.0) -> dict[str, Any]:
    data = (json.dumps(req, separators=(",", ":")) + "\n").encode()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        sock.sendall(data)
        chunks = bytearray()
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.extend(chunk)
            if b"\n" in chunks:
                break
    if not chunks:
        raise RuntimeError("x8d closed the connection without a response")
    return json.loads(bytes(chunks).split(b"\n", 1)[0])


def format_event(event: dict[str, Any]) -> str:
    decoded = event.get("decoded")
    decoded_text = ""
    if isinstance(decoded, dict):
        decoded_text = " decoded=" + json.dumps(decoded, separators=(",", ":"), sort_keys=True)
    source = "response" if event.get("solicited") else "unsolicited"
    return (
        f"{event.get('timestamp', '?')}  RX  cmd={event.get('command_hex', '?')}  "
        f"name={event.get('name', 'unknown')}  source={source}  "
        f"payload={event.get('payload', '')}  raw={event.get('raw', '')}{decoded_text}"
    )


def iter_events(socket_path: Path):
    """Yield decoded event records from one x8d event-stream connection."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.connect(str(socket_path))
        sock.sendall(b'{"cmd":"events"}\n')
        with sock.makefile("rb") as stream:
            first = stream.readline()
            if not first:
                raise RuntimeError("x8d closed the event stream before subscribing")
            reply = json.loads(first)
            if not reply.get("ok") or not reply.get("subscribed"):
                raise RuntimeError(str(reply.get("error", "x8d rejected event subscription")))
            for line in stream:
                record = json.loads(line)
                event = record.get("event")
                if not isinstance(event, dict):
                    continue
                yield event


def stream_events(socket_path: Path, *, as_json: bool = False) -> int:
    """Print x8d's bounded live FEE3 event stream until interrupted."""
    for event in iter_events(socket_path):
        print(json.dumps(event, separators=(",", ":"), sort_keys=True)
              if as_json else format_event(event), flush=True)
    return 0


def daemon_alive(socket_path: Path) -> bool:
    if not socket_path.exists():
        return False
    try:
        reply = send_request({"cmd": "ping"}, socket_path, timeout=1.0)
        return bool(reply.get("ok") and reply.get("pong"))
    except Exception:
        return False


def _systemd_user_service_exists() -> bool:
    """Return True when the user x8d.service is installed/known to systemd."""
    try:
        cp = subprocess.run(
            ["systemctl", "--user", "show", "x8d.service", "--property=LoadState", "--value"],
            check=False, capture_output=True, text=True, timeout=2,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return False
    return cp.returncode == 0 and cp.stdout.strip() not in ("", "not-found")


def _systemd_user_action(action: str, timeout: float = 10.0) -> None:
    """Run a bounded systemd user-service action."""
    try:
        cp = subprocess.run(
            ["systemctl", "--user", action, "x8d.service"],
            check=False, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"systemctl --user {action} x8d.service timed out after {timeout:.0f}s") from exc
    except FileNotFoundError as exc:
        raise RuntimeError("systemctl not found") from exc

    if cp.returncode != 0:
        detail = (cp.stderr or cp.stdout).strip() or f"exit {cp.returncode}"
        raise RuntimeError(f"systemctl --user {action} x8d.service failed: {detail}")


def _wait_for_daemon_state(socket_path: Path, alive: bool, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if daemon_alive(socket_path) is alive:
            return
        time.sleep(0.1)
    state = "alive" if alive else "stopped"
    raise RuntimeError(f"x8d did not become {state} within {timeout:.0f}s")


def start_daemon(socket_path: Path, config_path: Path, wait: float = 4.0) -> None:
    if daemon_alive(socket_path):
        return
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists():
        socket_path.unlink()
    log_path = socket_path.parent / "x8d-startup.log"
    with log_path.open("ab") as log:
        subprocess.Popen(
            [sys.executable, str(DAEMON), "--socket", str(socket_path), "--config", str(config_path)],
            cwd=str(SCRIPT_DIR.parent),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if daemon_alive(socket_path):
            return
        time.sleep(0.1)
    raise RuntimeError(f"x8d did not start; see {log_path}")


def require_daemon(args) -> None:
    if daemon_alive(args.socket):
        return
    if _systemd_user_service_exists():
        _systemd_user_action("start")
        _wait_for_daemon_state(args.socket, True, timeout=8)
        return
    start_daemon(args.socket, args.config)


def frame_decoded(reply: dict[str, Any]) -> dict[str, Any] | None:
    frame = reply.get("frame") or reply.get("verification")
    if isinstance(frame, dict):
        decoded = frame.get("decoded")
        if isinstance(decoded, dict):
            return decoded
    return None


def format_decoded(decoded: dict[str, Any]) -> str:
    if "goal_steps" in decoded:
        return f"Step goal: {decoded['goal_steps']}"
    if "watch_face" in decoded:
        return f"Watch face: {decoded['watch_face']}"
    if "time_system" in decoded:
        return f"Time format value: {decoded['time_system']}"
    if "metric_system" in decoded:
        return f"Units value: {decoded['metric_system']}"
    if "language" in decoded:
        extra = f"; support mask: 0x{decoded['language_support_mask']:08x}" if "language_support_mask" in decoded else ""
        return f"Language index: {decoded['language']}{extra}"
    if "heart_rate_bpm" in decoded:
        return f"Heart rate: {decoded['heart_rate_bpm']} bpm"
    if "spo2_percent" in decoded:
        return f"SpO₂: {decoded['spo2_percent']}%"
    if "systolic" in decoded and "diastolic" in decoded:
        return f"Blood pressure: {decoded['systolic']}/{decoded['diastolic']} mmHg"
    if len(decoded) == 1:
        key, value = next(iter(decoded.items()))
        return f"{key.replace('_', ' ').title()}: {value}"
    return json.dumps(decoded, indent=2, sort_keys=True)


def print_reply(reply: dict[str, Any], *, as_json: bool = False) -> int:
    if as_json:
        print(json.dumps(reply, indent=2, sort_keys=True))
        return 0 if reply.get("ok") else 1
    if not reply.get("ok"):
        print(f"Error: {reply.get('error', 'unknown error')}", file=sys.stderr)
        return 1
    decoded = frame_decoded(reply)
    if decoded:
        print(format_decoded(decoded))
    elif "doctor" in reply:
        print(json.dumps(reply["doctor"], indent=2, sort_keys=True))
        s = reply.get("status", {})
        print(f"Daemon connection: {'connected' if s.get('connected') else 'not connected'}")
        if s.get("last_error"):
            print(f"Daemon last error: {s['last_error']}")
    elif "status" in reply:
        s = reply["status"]
        state = "connected" if s.get("connected") else ("connecting" if s.get("connecting") else "disconnected")
        print(f"X8: {state}")
        print(f"Adapter: {s.get('adapter') or 'none'}")
        print(f"Address: {s.get('address')}")
        if s.get("connected_for_seconds") is not None:
            print(f"Connected for: {s['connected_for_seconds']} s")
        if s.get("last_seen_seconds_ago") is not None:
            print(f"Last seen: {s['last_seen_seconds_ago']} s ago")
        info = s.get("device_info") or {}
        if info:
            if "battery_percent" in info:
                print(f"Battery: {info['battery_percent']}%")
            if info.get("firmware"):
                print(f"Firmware: {info['firmware']}")
            if info.get("hardware"):
                print(f"Hardware: {info['hardware']}")
            if info.get("manufacturer"):
                print(f"Manufacturer: {info['manufacturer']}")
        cached = s.get("cached_settings") or {}
        goal = cached.get("goal", {}).get("goal_steps") if isinstance(cached.get("goal"), dict) else None
        face = cached.get("watch-face", {}).get("watch_face") if isinstance(cached.get("watch-face"), dict) else None
        if goal is not None:
            print(f"Step goal: {goal}")
        if face is not None:
            print(f"Watch face: {face}")
        if s.get("last_error"):
            print(f"Last error: {s['last_error']}")
        if s.get("measurements"):
            print("Measurements:")
            for name, value in s["measurements"].items():
                print(f"  {name}: {format_decoded(value) if isinstance(value, dict) else value}")
    elif reply.get("stopping"):
        print("x8d stopping")
    elif "verification" in reply:
        print(f"Set {reply.get('setting', 'setting')}: sent and verified")
    elif "tx_hex" in reply:
        print(f"Sent: {reply['tx_hex']}")
    else:
        print("OK")
    return 0


def build_request(args) -> dict[str, Any]:
    cmd = args.command
    if cmd == "status":
        return {"cmd": "status"}
    if cmd == "doctor":
        return {"cmd": "doctor"}
    if cmd == "find-watch":
        return {"cmd": "find-watch"}
    if cmd == "sync-time":
        return {"cmd": "sync-time"}
    if cmd == "query":
        return {"cmd": "query", "setting": args.setting}
    if cmd == "set":
        return {"cmd": "set", "setting": args.setting, "values": args.values, "verify": not args.no_verify}
    if cmd in ("heart-rate", "spo2", "blood-pressure"):
        return {
            "cmd": "measure",
            "kind": cmd,
            "action": args.action,
            "wait": not args.no_wait,
            "timeout": args.timeout,
        }
    if cmd == "notify":
        return {"cmd": "notify", "title": args.title, "body": args.body, "type": args.type}
    if cmd == "weather":
        return {"cmd": "weather", "temp": args.temp, "condition": args.condition, "city": args.city, "lunar": args.lunar}
    if cmd == "raw":
        return {"cmd": "raw", "command": args.command_byte, "payload": args.payload}
    raise ValueError(f"no request mapping for {cmd}")


def interactive_shell(args) -> int:
    import shlex
    try:
        import readline
        hist = Path.home() / ".local/state/x8/shell_history"
        hist.parent.mkdir(parents=True, exist_ok=True)
        if hist.exists():
            with suppress(Exception):
                readline.read_history_file(hist)
    except Exception:
        readline = None
        hist = None

    print("X8 daemon shell. Commands: status, find-watch, query SETTING, set SETTING VALUE..., "
          "heart-rate, spo2, blood-pressure, sync-time, notify TITLE [BODY], weather TEMP CONDITION [CITY], quit")
    try:
        while True:
            try:
                line = input("x8> ").strip()
            except EOFError:
                break
            if not line:
                continue
            parts = shlex.split(line)
            if parts[0] in ("quit", "exit", "q"):
                break
            try:
                if parts[0] == "status":
                    req = {"cmd": "status"}
                elif parts[0] == "find-watch":
                    req = {"cmd": "find-watch"}
                elif parts[0] == "sync-time":
                    req = {"cmd": "sync-time"}
                elif parts[0] == "query" and len(parts) == 2:
                    req = {"cmd": "query", "setting": parts[1]}
                elif parts[0] == "set" and len(parts) >= 3:
                    req = {"cmd": "set", "setting": parts[1], "values": parts[2:], "verify": True}
                elif parts[0] in ("heart-rate", "spo2", "blood-pressure"):
                    req = {"cmd": "measure", "kind": parts[0], "action": "start", "wait": True, "timeout": 90}
                elif parts[0] == "notify" and len(parts) in (2, 3):
                    req = {"cmd": "notify", "title": parts[1], "body": parts[2] if len(parts) == 3 else ""}
                elif parts[0] == "weather" and len(parts) in (3, 4):
                    req = {"cmd": "weather", "temp": int(parts[1]), "condition": parts[2], "city": parts[3] if len(parts) == 4 else ""}
                else:
                    print("Unknown command or arguments", file=sys.stderr)
                    continue
                reply = send_request(req, args.socket, timeout=120)
                print_reply(reply, as_json=args.json)
            except Exception as exc:
                print(f"Error: {exc}", file=sys.stderr)
    finally:
        if readline is not None and hist is not None:
            with suppress(Exception):
                readline.write_history_file(hist)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="x8ctl",
        description=(
            "Human-friendly client for the persistent x8d smartwatch daemon.\n\n"
            "x8d owns the BLE connection to the watch.\n"
            "x8ctl sends requests to x8d through a local Unix socket."
        ),
        epilog="""Examples:
  x8ctl status
  x8ctl query watch-face
  x8ctl set goal 10000
  x8ctl spo2 start
  x8ctl notify "Build finished" --body "Tests passed"
  x8ctl events""",
        formatter_class=HELP_FORMATTER,
    )
    parser.add_argument(
        "--socket", type=Path, default=DEFAULT_SOCKET, metavar="PATH",
        help=f"x8d Unix socket path (default: {DEFAULT_SOCKET})",
    )
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG, metavar="PATH",
        help=f"shared X8 TOML config path (default: {DEFAULT_CONFIG})",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="print the raw JSON response returned by x8d",
    )
    sub = parser.add_subparsers(
        dest="command", required=True, metavar="COMMAND", title="commands"
    )

    sub.add_parser(
        "status", help="show daemon, BLE, device, and cached-state status",
        description="Show x8d connection state, selected adapter, device information, cached settings, and measurements.",
        formatter_class=HELP_FORMATTER,
    )
    sub.add_parser(
        "doctor", help="run local configuration and daemon diagnostics",
        description="Report the configured watch, Python/Bleak availability, Bluetooth adapters, rfkill state, and daemon connection.",
        formatter_class=HELP_FORMATTER,
    )
    sub.add_parser(
        "find-watch", help="make the watch identify itself",
        description="Send the known Find Watch command so the watch identifies itself.",
        formatter_class=HELP_FORMATTER,
    )
    sub.add_parser(
        "sync-time", help="set the watch clock from Linux system time",
        description="Set the watch clock using the current local wall-clock time.",
        formatter_class=HELP_FORMATTER,
    )

    query = sub.add_parser(
        "query", help="read a watch setting",
        description="""Read one supported watch setting through x8d.

Known queryable settings:
  goal, time-format, quick-view, watch-face, units, language,
  sedentary, device-version, dnd, quick-view-time, move-period,
  supported-watch-faces""",
        epilog="""Examples:
  x8ctl query goal
  x8ctl query watch-face
  x8ctl query quick-view""",
        formatter_class=HELP_FORMATTER,
    )
    query.add_argument("setting", metavar="SETTING", help="watch setting name to read")

    setter = sub.add_parser(
        "set", help="change a watch setting, with verification by default",
        description="""Change one supported watch setting.

SETTING identifies the watch setting. Supply one or more VALUE arguments as
required by that setting. x8d normally reads the setting back after writing it.

Writable settings and values:
  goal INTEGER
  watch-face 0..255
  quick-view on|off
  time-format 0|1
  units 0|1
  language 0..255
  sedentary on|off
  dnd START_HH:MM END_HH:MM
  quick-view-time START_HH:MM END_HH:MM""",
        epilog="""Examples:
  x8ctl set goal 10000
  x8ctl set watch-face 3
  x8ctl set quick-view on
  x8ctl set time-format 1
  x8ctl set units 0
  x8ctl set language 2
  x8ctl set sedentary off
  x8ctl set dnd 23:00 07:00""",
        formatter_class=HELP_FORMATTER,
    )
    setter.add_argument("setting", metavar="SETTING", help="watch setting name to change")
    setter.add_argument("values", metavar="VALUE", nargs="+", help="value or values required by SETTING")
    setter.add_argument(
        "--no-verify", action="store_true",
        help="do not perform the normal post-write readback/verification",
    )

    measurement_help = {
        "heart-rate": ("heart-rate", "heart-rate"),
        "spo2": ("SpO2", "SpO2"),
        "blood-pressure": ("blood-pressure", "blood-pressure"),
    }
    for name, (display, noun) in measurement_help.items():
        p = sub.add_parser(
            name, help=f"start or stop a {display} measurement",
            description=(
                f"Start or stop a watch {noun} measurement.\n"
                "Start normally waits for a result unless --no-wait is supplied.\n\n"
                "Measurements are values reported by the watch and are not medically validated."
            ),
            epilog=f"Examples:\n  x8ctl {name} start\n  x8ctl {name} stop",
            formatter_class=HELP_FORMATTER,
        )
        p.add_argument(
            "action", choices=("start", "stop"), default="start", nargs="?",
            metavar="{start,stop}", help="measurement action (default: start)",
        )
        p.add_argument(
            "--timeout", type=float, default=90.0, metavar="SECONDS",
            help="maximum time to wait for a start result (default: 90)",
        )
        p.add_argument(
            "--no-wait", action="store_true",
            help="send the start command without waiting for a measurement result",
        )

    notify = sub.add_parser(
        "notify", help="send a notification to the watch",
        description="Send a titled notification through x8d's established notification path.",
        epilog='Example:\n  x8ctl notify "Build finished" --body "Tests passed"',
        formatter_class=HELP_FORMATTER,
    )
    notify.add_argument("title", metavar="TITLE", help="notification title")
    notify.add_argument("--body", default="", metavar="TEXT", help="notification body text")
    notify.add_argument(
        "--type", type=int, default=11, metavar="N",
        help="Moyoung notification type byte (default: 11)",
    )

    weather = sub.add_parser(
        "weather", help="send current weather to the watch",
        description="Send current temperature, condition, and optional short labels through x8d.",
        epilog="Example:\n  x8ctl weather --temp 7 --condition overcast --city LOC",
        formatter_class=HELP_FORMATTER,
    )
    weather.add_argument(
        "--temp", required=True, type=int, metavar="CELSIUS",
        help="signed integer temperature in degrees Celsius",
    )
    weather.add_argument(
        "--condition", choices=CONDITIONS, default="cloudy", metavar="NAME",
        help=f"weather condition: {', '.join(CONDITIONS)} (default: cloudy)",
    )
    weather.add_argument(
        "--city", default="", metavar="TEXT",
        help="location label; the current encoder uses the first four characters",
    )
    weather.add_argument(
        "--lunar", default="", metavar="TEXT",
        help="optional lunar/festival label; the encoder uses the first four characters",
    )

    raw = sub.add_parser(
        "raw", help="send an explicitly specified Moyoung command",
        description="""Low-level research command: send a caller-supplied Moyoung opcode and payload.

COMMAND is parsed as hexadecimal (for example 61 or 0x61). PAYLOAD is an
optional hexadecimal byte string. Only use commands whose effects are known.""",
        epilog="Examples:\n  x8ctl raw 61\n  x8ctl raw 6b 00",
        formatter_class=HELP_FORMATTER,
    )
    raw.add_argument("command_byte", metavar="COMMAND", help="Moyoung command byte in hexadecimal")
    raw.add_argument("payload", metavar="PAYLOAD", nargs="?", default="", help="optional payload bytes in hexadecimal")

    daemon = sub.add_parser(
        "daemon", help="start, stop, or restart x8d",
        description=(
            "Control the persistent x8d daemon.\n"
            "If x8d.service is installed, x8ctl automatically uses the systemd "
            "user service; otherwise it "
            "uses the standalone daemon lifecycle."
        ),
        formatter_class=HELP_FORMATTER,
    )
    daemon.add_argument(
        "action", choices=("start", "stop", "restart"), metavar="{start,stop,restart}",
        help="daemon lifecycle action",
    )
    events = sub.add_parser(
        "events", help="stream live watch-to-Linux events",
        description=(
            "Stream decoded inbound FEE3 watch events until interrupted.\n"
            "Unknown events remain visible."
        ),
        epilog="Examples:\n  x8ctl events\n  x8ctl events --json",
        formatter_class=HELP_FORMATTER,
    )
    events.add_argument(
        "--json", dest="events_json", action="store_true",
        help="print one raw JSON object per event",
    )
    sub.add_parser(
        "shell", help="open the interactive daemon-backed shell",
        description=(
            "Open the interactive x8d command shell.\nCommand history is "
            "preserved when Python readline support is available."
        ),
        formatter_class=HELP_FORMATTER,
    )

    args = parser.parse_args()
    args.socket = args.socket.expanduser()
    args.config = args.config.expanduser()

    try:
        if args.command == "daemon":
            # Once the user service is installed, systemd is the single owner
            # of the daemon lifecycle. Never race it with a manually spawned
            # second x8d process.
            if _systemd_user_service_exists():
                _systemd_user_action(args.action)
                if args.action == "stop":
                    _wait_for_daemon_state(args.socket, False, timeout=8)
                    print("x8d stopped")
                else:
                    _wait_for_daemon_state(args.socket, True, timeout=8)
                    print("x8d running" if args.action == "start" else "x8d restarted")
                return 0

            # Fallback for installs without systemd user-service management.
            if args.action == "start":
                start_daemon(args.socket, args.config)
                print("x8d running")
                return 0

            if daemon_alive(args.socket):
                reply = send_request({"cmd": "stop-daemon"}, args.socket, timeout=3)
                if not reply.get("ok"):
                    print_reply(reply, as_json=args.json)
                    return 1
                _wait_for_daemon_state(args.socket, False, timeout=8)

            if args.action == "restart":
                start_daemon(args.socket, args.config)
                print("x8d restarted")
            else:
                print("x8d stopped")
            return 0

        require_daemon(args)
        if args.command == "events":
            return stream_events(args.socket, as_json=args.json or args.events_json)
        if args.command == "shell":
            return interactive_shell(args)
        timeout = 120.0 if args.command in ("heart-rate", "spo2", "blood-pressure") else 40.0
        reply = send_request(build_request(args), args.socket, timeout=timeout)
        return print_reply(reply, as_json=args.json)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
