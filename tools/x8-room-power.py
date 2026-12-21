#!/usr/bin/env python3
"""Run the configured room-light and plug scripts sequentially."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import tomllib
from typing import Any, Callable


DEFAULT_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "x8" / "config.toml"


@dataclass(frozen=True)
class RoomPowerConfig:
    rgb_bulbs_script: str
    shelly_script: str
    python: str = "/usr/bin/python3"


def load_room_power_config(path: Path) -> RoomPowerConfig:
    if not path.exists():
        raise ValueError(f"X8 config does not exist: {path}")
    with path.open("rb") as fh:
        data: dict[str, Any] = tomllib.load(fh)
    section = data.get("room_power")
    if not isinstance(section, dict):
        raise ValueError("missing [room_power] configuration")
    values = {
        "rgb_bulbs_script": section.get("rgb_bulbs_script"),
        "shelly_script": section.get("shelly_script"),
        "python": section.get("python", "/usr/bin/python3"),
    }
    for name, value in values.items():
        if not isinstance(value, str) or not value:
            raise ValueError(f"room_power.{name} must be a non-empty string")
    return RoomPowerConfig(**values)


Runner = Callable[..., subprocess.CompletedProcess]


def run_room_power(
    state: str,
    config: RoomPowerConfig,
    *,
    runner: Runner = subprocess.run,
) -> int:
    if state not in ("on", "off"):
        raise ValueError("state must be on or off")
    scripts = (
        ("rgb_bulbs", config.rgb_bulbs_script),
        ("shelly", config.shelly_script),
    )
    for name, script in scripts:
        argv = (config.python, script, state)
        try:
            result = runner(argv, check=False)
        except OSError as exc:
            print(f"x8-room-power: {name} failed to start: {exc}", file=sys.stderr)
            return 127
        if result.returncode != 0:
            print(
                f"x8-room-power: {name} failed with exit status {result.returncode}",
                file=sys.stderr,
            )
            return result.returncode
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", choices=("on", "off"))
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    try:
        config = load_room_power_config(args.config.expanduser())
        return run_room_power(args.state, config)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"x8-room-power: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
