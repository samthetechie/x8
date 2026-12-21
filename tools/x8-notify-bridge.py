#!/usr/bin/env python3
"""Forward freedesktop desktop notifications to x8d without touching BLE."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from fnmatch import fnmatchcase
from html.parser import HTMLParser
import logging
import os
from pathlib import Path
import re
import threading
import tomllib
from typing import Any, Callable

import x8ctl


DEFAULT_CONFIG = x8ctl.DEFAULT_CONFIG
DEFAULT_SOCKET = x8ctl.DEFAULT_SOCKET
NOTIFICATIONS_INTERFACE = "org.freedesktop.Notifications"
NOTIFICATIONS_PATH = "/org/freedesktop/Notifications"
MONITORING_INTERFACE = "org.freedesktop.DBus.Monitoring"
MONITOR_MATCH_RULE = (
    "type='method_call',"
    f"interface='{NOTIFICATIONS_INTERFACE}',member='Notify'"
)
LOOP_APPLICATIONS = {
    "x8",
    "x8 watch",
    "x8ctl",
    "x8d",
    "x8-notify-bridge",
    "x8 notification bridge",
}


class _PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, _attrs) -> None:
        if tag.lower() in ("br", "p", "div", "li") and self.parts:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("p", "div", "li"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def sanitize_text(value: Any) -> str:
    """Convert freedesktop notification markup to compact, safe plain text."""
    parser = _PlainTextParser()
    parser.feed(str(value or ""))
    parser.close()
    text = "".join(parser.parts).replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 0x20)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@dataclass(frozen=True)
class BridgeConfig:
    socket: Path = DEFAULT_SOCKET
    allowlist: tuple[str, ...] = ()
    denylist: tuple[str, ...] = ()
    forward_timeout: float = 5.0


@dataclass(frozen=True)
class WatchNotification:
    source: str
    title: str
    body: str


def _string_list(value: Any, name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"notification_bridge.{name} must be an array of strings")
    return tuple(item.strip() for item in value if item.strip())


def load_bridge_config(path: Path, socket_override: Path | None = None) -> BridgeConfig:
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    section = data.get("notification_bridge", {})
    if not isinstance(section, dict):
        raise ValueError("notification_bridge must be a TOML table")
    socket_value = socket_override or Path(
        os.path.expandvars(os.path.expanduser(str(section.get("socket", DEFAULT_SOCKET))))
    )
    timeout = float(section.get("forward_timeout", 5.0))
    if timeout <= 0:
        raise ValueError("notification_bridge.forward_timeout must be positive")
    return BridgeConfig(
        socket=socket_value,
        allowlist=_string_list(section.get("allowlist"), "allowlist"),
        denylist=_string_list(section.get("denylist"), "denylist"),
        forward_timeout=timeout,
    )


def _matches(source: str, patterns: tuple[str, ...]) -> bool:
    folded = source.casefold()
    return any(fnmatchcase(folded, pattern.casefold()) for pattern in patterns)


def filter_reason(source: str, config: BridgeConfig) -> str | None:
    folded = source.casefold().strip()
    if folded in LOOP_APPLICATIONS or folded.startswith("x8-notify-bridge"):
        return "loop-prevention"
    if _matches(source, config.denylist):
        return "denylist"
    if config.allowlist and not _matches(source, config.allowlist):
        return "not-allowlisted"
    return None


def map_notification(app_name: Any, summary: Any, body: Any,
                     hints: dict[str, Any] | None = None) -> WatchNotification | None:
    hints = hints or {}
    app = sanitize_text(app_name)
    desktop_entry = sanitize_text(hints.get("desktop-entry", ""))
    source = app or desktop_entry or "Desktop"
    clean_summary = sanitize_text(summary)
    clean_body = sanitize_text(body)
    if not clean_summary and not clean_body:
        return None

    if source == "Desktop" and clean_summary:
        title = clean_summary
        message = clean_body
    else:
        title = source
        pieces = [clean_summary] if clean_summary else []
        if clean_body and clean_body != clean_summary:
            pieces.append(clean_body)
        message = "\n".join(pieces)

    if not title:
        return None
    return WatchNotification(source=source, title=title, body=message)


Forwarder = Callable[[dict[str, Any], Path, float], dict[str, Any]]


class NotificationBridge:
    def __init__(self, config: BridgeConfig, *, forwarder: Forwarder = x8ctl.send_request,
                 logger: logging.Logger | None = None) -> None:
        self.config = config
        self.forwarder = forwarder
        self.log = logger or logging.getLogger("x8-notify-bridge")
        self._lock = threading.Lock()
        self._busy = False

    def process(self, app_name: Any, summary: Any, body: Any,
                hints: dict[str, Any] | None = None) -> str:
        mapped = map_notification(app_name, summary, body, hints)
        source = mapped.source if mapped else sanitize_text(app_name) or "Desktop"
        self.log.info(
            "notification received source=%r summary_chars=%d body_chars=%d",
            source, len(str(summary or "")), len(str(body or "")),
        )
        reason = filter_reason(source, self.config)
        if reason:
            self.log.info("notification filtered source=%r reason=%s", source, reason)
            return "filtered"
        if mapped is None:
            self.log.info("notification filtered source=%r reason=no-useful-text", source)
            return "filtered"

        request = {"cmd": "notify", "title": mapped.title, "body": mapped.body, "type": 11}
        try:
            reply = self.forwarder(request, self.config.socket, self.config.forward_timeout)
            if not reply.get("ok"):
                raise RuntimeError(str(reply.get("error", "x8d rejected notification")))
        except Exception as exc:
            self.log.warning("notification forwarding failed source=%r error=%s", source, exc)
            return "failed"
        self.log.info("notification forwarded source=%r parts=%d", source, int(reply.get("parts", 1)))
        return "forwarded"

    def submit(self, app_name: Any, summary: Any, body: Any,
               hints: dict[str, Any] | None = None) -> bool:
        """Start one bounded forward operation; drop rather than queue while busy."""
        with self._lock:
            if self._busy:
                source = sanitize_text(app_name) or "Desktop"
                self.log.warning("notification dropped source=%r reason=forwarder-busy", source)
                return False
            self._busy = True

        def worker() -> None:
            try:
                self.process(app_name, summary, body, hints)
            finally:
                with self._lock:
                    self._busy = False

        threading.Thread(target=worker, name="x8-notification-forward", daemon=True).start()
        return True


def configure_monitor_connection(bus: Any) -> None:
    """Convert a dedicated bus connection into a notification-only monitor."""
    bus.call_blocking(
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        MONITORING_INTERFACE,
        "BecomeMonitor",
        "asu",
        ([MONITOR_MATCH_RULE], 0),
    )


def open_monitor_connection(dbus_module: Any, message_filter: Callable[..., None]) -> Any:
    """Open and configure a private connection used only for monitoring."""
    try:
        bus = dbus_module.SessionBus(private=True)
    except Exception as exc:
        raise RuntimeError(
            "cannot open the session D-Bus connection before BecomeMonitor"
        ) from exc

    bus.add_message_filter(message_filter)
    try:
        configure_monitor_connection(bus)
    except Exception as exc:
        close = getattr(bus, "close", None)
        if close is not None:
            close()
        raise RuntimeError(
            "the session bus rejected org.freedesktop.DBus.Monitoring.BecomeMonitor"
        ) from exc
    return bus


def run_dbus(bridge: NotificationBridge) -> None:
    import dbus
    from dbus.lowlevel import MESSAGE_TYPE_METHOD_CALL
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)

    def message_filter(_bus, message) -> None:
        if (message.get_type() != MESSAGE_TYPE_METHOD_CALL or
                message.get_interface() != NOTIFICATIONS_INTERFACE or
                message.get_member() != "Notify" or
                message.get_path() != NOTIFICATIONS_PATH):
            return
        try:
            args = message.get_args_list()
            if len(args) < 8:
                bridge.log.warning("notification ignored reason=invalid-notify-arguments count=%d", len(args))
                return
            app_name, _replaces_id, _icon, summary, body, _actions, hints, _timeout = args[:8]
            bridge.submit(app_name, summary, body, dict(hints))
        except Exception as exc:
            bridge.log.warning("notification decode failed error=%s", exc)

    # BecomeMonitor permanently converts this private connection to monitor-only.
    # x8d forwarding uses its Unix socket and never reuses this D-Bus connection.
    bus = open_monitor_connection(dbus, message_filter)
    bridge.log.info(
        "monitoring session D-Bus interface=%s member=Notify", NOTIFICATIONS_INTERFACE
    )
    GLib.MainLoop().run()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    args = parser.parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        config = load_bridge_config(args.config.expanduser(),
                                    args.socket.expanduser() if args.socket else None)
        run_dbus(NotificationBridge(config))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        logging.getLogger("x8-notify-bridge").error("bridge stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
