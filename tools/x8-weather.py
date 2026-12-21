#!/usr/bin/env python3
"""Fetch Open-Meteo current weather and push it through the existing x8d IPC."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import logging
import math
from pathlib import Path
import queue
import threading
import time
import tomllib
from typing import Any, Callable, Iterable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import x8ctl


DEFAULT_CONFIG = x8ctl.DEFAULT_CONFIG
DEFAULT_SOCKET = x8ctl.DEFAULT_SOCKET
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
CONDITIONS = ("cloudy", "foggy", "overcast", "rainy", "snowy", "sunny", "wind", "haze")


@dataclass(frozen=True)
class WeatherConfig:
    enabled: bool
    latitude: float
    longitude: float
    provider: str = "open-meteo"
    update_interval: float = 1800.0
    request_min_interval: float = 300.0
    timezone: str = "auto"
    label: str = "LOC"
    reconnect_delay: float = 3.0


@dataclass(frozen=True)
class WeatherReading:
    temperature_c: int
    condition: str
    weather_code: int
    label: str

    def daemon_request(self) -> dict[str, Any]:
        return {
            "cmd": "weather",
            "temp": self.temperature_c,
            "condition": self.condition,
            "city": self.label,
        }


def load_weather_config(path: Path) -> WeatherConfig:
    if not path.exists():
        raise ValueError(f"config file not found: {path}")
    with path.open("rb") as fh:
        section = tomllib.load(fh).get("weather", {})
    if not isinstance(section, dict):
        raise ValueError("weather must be a TOML table")
    enabled = section.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValueError("weather.enabled must be true or false")
    if "latitude" not in section or "longitude" not in section:
        raise ValueError("weather.latitude and weather.longitude are required")
    latitude = float(section["latitude"])
    longitude = float(section["longitude"])
    if not -90 <= latitude <= 90:
        raise ValueError("weather.latitude must be between -90 and 90")
    if not -180 <= longitude <= 180:
        raise ValueError("weather.longitude must be between -180 and 180")
    provider = str(section.get("provider", "open-meteo"))
    if provider != "open-meteo":
        raise ValueError("weather.provider must be open-meteo")
    update_interval = float(section.get("update_interval", 1800))
    request_min_interval = float(section.get("request_min_interval", 300))
    reconnect_delay = float(section.get("reconnect_delay", 3))
    if min(update_interval, request_min_interval, reconnect_delay) <= 0:
        raise ValueError("weather intervals must be positive")
    label = str(section.get("label", "LOC"))
    if not label:
        label = "LOC"
    return WeatherConfig(
        enabled=enabled,
        latitude=latitude,
        longitude=longitude,
        provider=provider,
        update_interval=update_interval,
        request_min_interval=request_min_interval,
        timezone=str(section.get("timezone", "auto")),
        label=label,
        reconnect_delay=reconnect_delay,
    )


def wmo_to_moyoung(code: int) -> str:
    code = int(code)
    if code in (0, 1):
        return "sunny"
    if code == 2:
        return "cloudy"
    if code == 3:
        return "overcast"
    if code in (45, 48):
        return "foggy"
    if code in (71, 73, 75, 77, 85, 86):
        return "snowy"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67,
                80, 81, 82, 95, 96, 97, 99):
        return "rainy"
    raise ValueError(f"unsupported WMO weather code: {code}")


def round_temperature(value: Any) -> int:
    temperature = float(value)
    if not math.isfinite(temperature):
        raise ValueError("temperature is not finite")
    rounded = math.floor(temperature + 0.5) if temperature >= 0 else math.ceil(temperature - 0.5)
    if not -128 <= rounded <= 127:
        raise ValueError("temperature does not fit the Moyoung signed-byte field")
    return rounded


def parse_open_meteo(data: Any, label: str) -> WeatherReading:
    if not isinstance(data, dict) or not isinstance(data.get("current"), dict):
        raise ValueError("Open-Meteo response has no current object")
    current = data["current"]
    if "temperature_2m" not in current or "weather_code" not in current:
        raise ValueError("Open-Meteo current weather is incomplete")
    code = int(current["weather_code"])
    return WeatherReading(round_temperature(current["temperature_2m"]),
                          wmo_to_moyoung(code), code, label[:4])


def fetch_open_meteo(config: WeatherConfig, *, timeout: float = 15.0) -> WeatherReading:
    params = urlencode({
        "latitude": config.latitude,
        "longitude": config.longitude,
        "current": "temperature_2m,weather_code",
        "timezone": config.timezone,
    })
    request = Request(f"{OPEN_METEO_URL}?{params}", headers={"User-Agent": "x8-weather/1"})
    with urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    return parse_open_meteo(data, config.label)


def push_weather(reading: WeatherReading, socket_path: Path) -> None:
    reply = x8ctl.send_request(reading.daemon_request(), socket_path, timeout=45.0)
    if not reply.get("ok"):
        raise RuntimeError(str(reply.get("error", "x8d rejected weather update")))


class WeatherService:
    def __init__(self, config: WeatherConfig, socket_path: Path, *,
                 fetcher: Callable[[WeatherConfig], WeatherReading] = fetch_open_meteo,
                 sender: Callable[[WeatherReading, Path], None] = push_weather,
                 clock: Callable[[], float] = time.monotonic,
                 logger: logging.Logger | None = None):
        self.config = config
        self.socket_path = socket_path
        self.fetcher = fetcher
        self.sender = sender
        self.clock = clock
        self.log = logger or logging.getLogger("x8-weather")
        self.cached: WeatherReading | None = None
        self.last_fetch: float | None = None
        self.last_attempt: float | None = None

    def refresh(self, reason: str, *, dry_run: bool = False) -> WeatherReading | None:
        now = self.clock()
        throttled = (self.last_attempt is not None and
                     now - self.last_attempt < self.config.request_min_interval)
        if throttled and self.cached is not None:
            reading = self.cached
            self.log.info("using cached weather reason=%s", reason)
        elif throttled:
            self.log.info("weather fetch throttled without cache reason=%s", reason)
            return None
        else:
            self.last_attempt = now
            try:
                reading = self.fetcher(self.config)
            except Exception as exc:
                self.log.warning("weather fetch failed reason=%s error=%s", reason, exc)
                reading = self.cached
                if reading is None:
                    return None
                self.log.info("using last successful weather after fetch failure")
            else:
                self.cached = reading
                self.last_fetch = now
                self.log.info("weather fetch succeeded condition=%s temp_c=%d",
                              reading.condition, reading.temperature_c)
        if dry_run:
            print(json.dumps({"normalized": asdict(reading),
                              "x8d_request": reading.daemon_request()}, sort_keys=True))
            return reading
        try:
            self.sender(reading, self.socket_path)
            self.log.info("weather update pushed reason=%s", reason)
        except Exception as exc:
            self.log.warning("weather push failed reason=%s error=%s", reason, exc)
        return reading


def is_weather_refresh(event: dict[str, Any]) -> bool:
    return (not event.get("solicited") and
            (event.get("name") == "weather_refresh_request" or
             event.get("command") == 0x64 or event.get("command_hex") == "0x64"))


def event_worker(socket_path: Path, output: queue.Queue[str], reconnect_delay: float,
                 *, event_source: Callable[[Path], Iterable[dict[str, Any]]] = x8ctl.iter_events,
                 sleeper: Callable[[float], None] = time.sleep,
                 logger: logging.Logger | None = None,
                 max_connections: int | None = None) -> None:
    log = logger or logging.getLogger("x8-weather")
    connections = 0
    while max_connections is None or connections < max_connections:
        connections += 1
        try:
            for event in event_source(socket_path):
                if is_weather_refresh(event):
                    log.info("watch weather refresh request received")
                    try:
                        output.put_nowait("watch-request")
                    except queue.Full:
                        pass
            log.warning("x8d event stream closed")
        except (OSError, RuntimeError, ValueError) as exc:
            log.warning("x8d event stream unavailable error=%s", exc)
        if max_connections is None or connections < max_connections:
            sleeper(reconnect_delay)


def run_service(service: WeatherService) -> None:
    requests: queue.Queue[str] = queue.Queue(maxsize=1)
    threading.Thread(target=event_worker,
                     args=(service.socket_path, requests, service.config.reconnect_delay),
                     daemon=True, name="x8-weather-events").start()
    service.refresh("startup")
    next_periodic = service.clock() + service.config.update_interval
    while True:
        timeout = max(0.0, next_periodic - service.clock())
        try:
            reason = requests.get(timeout=timeout)
        except queue.Empty:
            reason = "periodic"
            next_periodic = service.clock() + service.config.update_interval
        service.refresh(reason)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--socket", type=Path, default=DEFAULT_SOCKET)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    args = parser.parse_args()
    logging.basicConfig(level=getattr(logging, args.log_level),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        config = load_weather_config(args.config.expanduser())
        if not config.enabled:
            raise ValueError("weather.enabled is false")
        service = WeatherService(config, args.socket.expanduser())
        if args.once or args.dry_run:
            return 0 if service.refresh("manual", dry_run=args.dry_run) else 1
        run_service(service)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        logging.getLogger("x8-weather").error("weather service stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
