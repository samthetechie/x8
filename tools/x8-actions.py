#!/usr/bin/env python3
"""Optional Linux desktop actions driven by the existing x8d event stream."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import logging
from pathlib import Path
import shutil
import subprocess
import time
import tomllib
from typing import Any, Callable, Iterable

import x8ctl


DEFAULT_CONFIG = x8ctl.DEFAULT_CONFIG
DEFAULT_SOCKET = x8ctl.DEFAULT_SOCKET

BUILTIN_ACTIONS = {
    "media_play_pause": ("playerctl", "play-pause"),
    "media_previous": ("playerctl", "previous"),
    "media_next": ("playerctl", "next"),
    "volume_up": ("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"),
    "volume_down": ("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"),
}


@dataclass(frozen=True)
class ActionsConfig:
    enabled: bool = False
    camera_shutter_command: tuple[str, ...] = ()
    find_phone_gesture_enabled: bool = False
    find_phone_gesture_timeout: float = 15.0
    room_initial_state: str = "off"
    room_toggle_on_command: tuple[str, ...] = ()
    room_toggle_off_command: tuple[str, ...] = ()
    reconnect_delay: float = 3.0
    command_timeout: float = 15.0


def _argv_setting(section: dict[str, Any], name: str) -> tuple[str, ...]:
    value = section.get(name, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"actions.{name} must be an array of strings")
    argv = tuple(item for item in value if item)
    if len(argv) != len(value):
        raise ValueError(f"actions.{name} entries must not be empty")
    return argv


def load_actions_config(path: Path) -> ActionsConfig:
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    section = data.get("actions", {})
    if not isinstance(section, dict):
        raise ValueError("actions must be a TOML table")
    enabled = section.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("actions.enabled must be true or false")
    gesture_enabled = section.get("find_phone_gesture_enabled", False)
    if not isinstance(gesture_enabled, bool):
        raise ValueError("actions.find_phone_gesture_enabled must be true or false")
    gesture_timeout = float(section.get("find_phone_gesture_timeout", 15.0))
    room_initial_state = str(section.get("room_initial_state", "off")).lower()
    if gesture_timeout <= 0:
        raise ValueError("actions.find_phone_gesture_timeout must be positive")
    if room_initial_state not in ("on", "off"):
        raise ValueError("actions.room_initial_state must be on or off")
    reconnect_delay = float(section.get("reconnect_delay", 3.0))
    command_timeout = float(section.get("command_timeout", 15.0))
    if reconnect_delay <= 0 or command_timeout <= 0:
        raise ValueError("actions delays and timeouts must be positive")
    return ActionsConfig(
        enabled=enabled,
        camera_shutter_command=_argv_setting(section, "camera_shutter_command"),
        find_phone_gesture_enabled=gesture_enabled,
        find_phone_gesture_timeout=gesture_timeout,
        room_initial_state=room_initial_state,
        room_toggle_on_command=_argv_setting(section, "room_toggle_on_command"),
        room_toggle_off_command=_argv_setting(section, "room_toggle_off_command"),
        reconnect_delay=reconnect_delay,
        command_timeout=command_timeout,
    )


Runner = Callable[..., subprocess.CompletedProcess]
Which = Callable[[str], str | None]


def _execute_argv(
    name: str,
    argv: tuple[str, ...],
    config: ActionsConfig,
    *,
    runner: Runner,
    which: Which,
    logger: logging.Logger,
) -> str:
    executable = which(argv[0])
    if executable is None:
        logger.warning("action unavailable event=%s executable=%s", name, argv[0])
        return "missing-executable"
    command = (executable, *argv[1:])
    try:
        result = runner(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=config.command_timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("action failed event=%s error=%s", name, exc)
        return "failed"
    if result.returncode != 0:
        logger.warning("action failed event=%s exit=%d", name, result.returncode)
        return "failed"
    logger.info("action completed event=%s", name)
    return "executed"


def dispatch_event(
    event: dict[str, Any],
    config: ActionsConfig,
    *,
    runner: Runner = subprocess.run,
    which: Which = shutil.which,
    logger: logging.Logger | None = None,
) -> str:
    log = logger or logging.getLogger("x8-actions")
    name = str(event.get("name", "unknown"))
    if not config.enabled:
        return "disabled"
    if event.get("solicited"):
        return "ignored-solicited"

    argv = BUILTIN_ACTIONS.get(name)
    if name == "camera_shutter":
        argv = config.camera_shutter_command or None
        if argv is None:
            return "camera-disabled"
    if argv is None:
        return "unmapped"
    return _execute_argv(name, argv, config, runner=runner, which=which, logger=log)


class FindPhoneGestureRecognizer:
    def __init__(self, timeout: float, *, clock: Callable[[], float] = time.monotonic):
        self.timeout = timeout
        self.clock = clock
        self.history: list[tuple[str, float]] = []

    def reset(self) -> None:
        self.history.clear()

    def observe(self, state: Any) -> bool:
        now = self.clock()
        if state not in ("00", "ff"):
            self.reset()
            return False
        # Timeout is inactivity between relevant states, not a rapid-click window.
        if self.history and now - self.history[-1][1] > self.timeout:
            self.reset()
        if self.history and state == self.history[-1][0]:
            self.history = [(state, now)]
            return False
        self.history.append((state, now))
        if len(self.history) < 3:
            return False
        states = [value for value, _timestamp in self.history]
        valid = states[0] == states[2] and states[0] != states[1]
        self.reset()
        return valid


class ActionDispatcher:
    def __init__(
        self,
        config: ActionsConfig,
        *,
        runner: Runner = subprocess.run,
        which: Which = shutil.which,
        clock: Callable[[], float] = time.monotonic,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.runner = runner
        self.which = which
        self.log = logger or logging.getLogger("x8-actions")
        self.find_phone = FindPhoneGestureRecognizer(
            config.find_phone_gesture_timeout, clock=clock
        )
        self.room_on = config.room_initial_state == "on"

    def dispatch(self, event: dict[str, Any]) -> str:
        is_find_phone = (
            event.get("name") == "find_phone_toggle"
            or event.get("command") == 0x62
            or event.get("command_hex") == "0x62"
        )
        if not is_find_phone:
            return dispatch_event(
                event, self.config, runner=self.runner, which=self.which, logger=self.log
            )
        if not self.config.enabled:
            self.find_phone.reset()
            return "disabled"
        if event.get("solicited") or not self.config.find_phone_gesture_enabled:
            self.find_phone.reset()
            return "gesture-disabled"
        decoded = event.get("decoded")
        state = decoded.get("state") if isinstance(decoded, dict) else None
        if not self.find_phone.observe(state):
            return "gesture-pending"

        target_on = not self.room_on
        argv = (
            self.config.room_toggle_on_command
            if target_on else self.config.room_toggle_off_command
        )
        if not argv:
            return "room-toggle-disabled"
        name = "room_toggle_on" if target_on else "room_toggle_off"
        result = _execute_argv(
            name, argv, self.config,
            runner=self.runner, which=self.which, logger=self.log,
        )
        if result == "executed":
            self.room_on = target_on
        return result


def run_action_loop(
    config: ActionsConfig,
    socket_path: Path,
    *,
    event_source: Callable[[Path], Iterable[dict[str, Any]]] = x8ctl.iter_events,
    dispatcher: Callable[[dict[str, Any], ActionsConfig], str] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
    max_connections: int | None = None,
    logger: logging.Logger | None = None,
) -> None:
    log = logger or logging.getLogger("x8-actions")
    if dispatcher is None:
        action_dispatcher = ActionDispatcher(config, logger=log)
        dispatcher = lambda event, _config: action_dispatcher.dispatch(event)
    connections = 0
    while max_connections is None or connections < max_connections:
        connections += 1
        try:
            log.info("connecting to x8d event stream socket=%s", socket_path)
            for event in event_source(socket_path):
                dispatcher(event, config)
            log.warning("x8d event stream closed")
        except (OSError, RuntimeError, ValueError) as exc:
            log.warning("x8d event stream unavailable error=%s", exc)
        if max_connections is None or connections < max_connections:
            sleeper(config.reconnect_delay)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--socket", type=Path, default=DEFAULT_SOCKET)
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    args = parser.parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        config = load_actions_config(args.config.expanduser())
        run_action_loop(config, args.socket.expanduser())
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        logging.getLogger("x8-actions").error("action service stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
