#!/usr/bin/env python3
"""Persistent Moyoung/X8 BLE backend with auto-reconnect and a local Unix socket API."""
from __future__ import annotations

import argparse
import asyncio
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import sys
import time
import tomllib
from typing import Any, Callable

if __package__:
    from . import x8
    from .protocol import (
        DaFitDecoder,
        decode_known_response,
        decode_watch_event,
        encode_dafit_frame,
        encode_dafit_short,
        split_notification_payloads,
        encode_time_sync_payload,
        encode_weather_today_payload,
    )
else:
    import x8
    from protocol import (
        DaFitDecoder,
        decode_known_response,
        decode_watch_event,
        encode_dafit_frame,
        encode_dafit_short,
        split_notification_payloads,
        encode_time_sync_payload,
        encode_weather_today_payload,
    )

DEFAULT_ADDRESS = "AA:BB:CC:DD:EE:FF"
DEFAULT_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "x8" / "config.toml"
DEFAULT_STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "x8"
DEFAULT_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", Path.home() / ".cache")) / "x8"
DEFAULT_SOCKET = DEFAULT_RUNTIME_DIR / "x8d.sock"
EVENT_QUEUE_SIZE = 64

KNOWN_RX_NAMES = {
    0x26: "goal_steps",
    0x27: "time_system",
    0x28: "quick_view",
    0x29: "watch_face",
    0x2A: "metric_system",
    0x2B: "language",
    0x2D: "sedentary_reminder",
    0x2E: "device_version",
    0x64: "weather_refresh_request",
    0x69: "blood_pressure",
    0x6B: "spo2",
    0x6D: "heart_rate",
    0x81: "dnd",
    0x82: "quick_view_time",
    0x83: "move_period",
    0x84: "supported_watch_faces",
}

CONDITIONS = {
    "cloudy": 0,
    "foggy": 1,
    "overcast": 2,
    "rainy": 3,
    "snowy": 4,
    "sunny": 5,
    "wind": 6,
    "haze": 7,
}


def load_config(path: Path) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "watch": {
            "address": DEFAULT_ADDRESS,
            "adapter": "auto",
            "discovery_timeout": 8.0,
            "reconnect_delay": 3.0,
            "command_connect_timeout": 25.0,
        },
        "weather": {"city": "LOC", "condition": "cloudy"},
        "logging": {"max_bytes": 5_000_000, "backups": 3},
    }
    if path.exists():
        with path.open("rb") as fh:
            user = tomllib.load(fh)
        for section, values in user.items():
            if isinstance(values, dict) and isinstance(cfg.get(section), dict):
                cfg[section].update(values)
            else:
                cfg[section] = values
    return cfg


def ensure_default_config(path: Path) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""# X8 / Moyoung local controller
[watch]
address = \"{DEFAULT_ADDRESS}\"
adapter = \"auto\"
discovery_timeout = 8.0
reconnect_delay = 3.0
command_connect_timeout = 25.0

[weather]
enabled = false
provider = \"open-meteo\"
timezone = \"auto\"
label = \"LOC\"
update_interval = 1800
request_min_interval = 300

[logging]
max_bytes = 5000000
backups = 3
"""
    )


def rotate_log(path: Path, max_bytes: int, backups: int) -> None:
    if not path.exists() or path.stat().st_size < max_bytes:
        return
    for idx in range(backups, 0, -1):
        src = path.with_suffix(path.suffix + ("" if idx == 1 else f".{idx - 1}"))
        dst = path.with_suffix(path.suffix + f".{idx}")
        if src.exists():
            if idx == backups and dst.exists():
                dst.unlink()
            src.replace(dst)


class JsonlLog:
    def __init__(self, path: Path, max_bytes: int, backups: int):
        path.parent.mkdir(parents=True, exist_ok=True)
        rotate_log(path, max_bytes, backups)
        self.path = path
        self.fh = path.open("a", encoding="utf-8")

    def emit(self, event: str, **fields: Any) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **fields,
        }
        self.fh.write(json.dumps(record, separators=(",", ":")) + "\n")
        self.fh.flush()

    def close(self) -> None:
        self.fh.close()


@dataclass
class Waiter:
    command: int
    predicate: Callable[[Any], bool]
    future: asyncio.Future


@dataclass
class State:
    connected: bool = False
    connecting: bool = False
    adapter: str | None = None
    address: str = DEFAULT_ADDRESS
    last_seen: float | None = None
    connected_since: float | None = None
    last_disconnect: float | None = None
    last_error: str | None = None
    reconnects: int = 0
    last_frames: dict[int, dict[str, Any]] = field(default_factory=dict)
    cached_settings: dict[str, Any] = field(default_factory=dict)
    measurements: dict[str, Any] = field(default_factory=dict)
    device_info: dict[str, Any] = field(default_factory=dict)


class X8Daemon:
    def __init__(self, config_path: Path, socket_path: Path):
        self.config_path = config_path
        ensure_default_config(config_path)
        self.cfg = load_config(config_path)
        self.socket_path = socket_path
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        self.state = State(address=str(self.cfg["watch"]["address"]))
        DEFAULT_STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.log = JsonlLog(
            DEFAULT_STATE_DIR / "x8d.jsonl",
            int(self.cfg["logging"].get("max_bytes", 5_000_000)),
            int(self.cfg["logging"].get("backups", 3)),
        )
        self.client = None
        self.service = None
        self.write_char = None
        self.notify_char = None
        self.write_response = False
        self.decoder = DaFitDecoder(max_frame=8191)
        self.connected_event = asyncio.Event()
        self.disconnect_event = asyncio.Event()
        self.stop_event = asyncio.Event()
        self.write_lock = asyncio.Lock()
        self.waiters: list[Waiter] = []
        self.event_subscribers: set[asyncio.Queue] = set()
        self.server = None

    def state_dict(self) -> dict[str, Any]:
        now = time.time()
        def age(ts: float | None) -> float | None:
            return None if ts is None else round(now - ts, 1)
        return {
            "connected": self.state.connected,
            "connecting": self.state.connecting,
            "adapter": self.state.adapter,
            "address": self.state.address,
            "last_seen_seconds_ago": age(self.state.last_seen),
            "connected_for_seconds": age(self.state.connected_since) if self.state.connected else None,
            "last_disconnect_seconds_ago": age(self.state.last_disconnect),
            "last_error": self.state.last_error,
            "reconnects": self.state.reconnects,
            "cached_settings": self.state.cached_settings,
            "measurements": self.state.measurements,
            "device_info": self.state.device_info,
            "socket": str(self.socket_path),
            "log": str(self.log.path),
        }

    def _on_disconnect(self, _client) -> None:
        self.state.connected = False
        self.state.connected_since = None
        self.state.last_disconnect = time.time()
        self.connected_event.clear()
        self.disconnect_event.set()
        self.log.emit("disconnected", adapter=self.state.adapter)

    def _on_notification(self, _sender, data) -> None:
        raw = bytes(data)
        self.log.emit("rx_notification", rx_hex=raw.hex())
        try:
            frames = self.decoder.feed(raw)
        except Exception as exc:
            self.log.emit("decode_error", error=str(exc), rx_hex=raw.hex())
            self.decoder = DaFitDecoder(max_frame=8191)
            return
        for frame in frames:
            decoded = decode_known_response(frame.command, frame.payload)
            watch_event = decode_watch_event(frame.command, frame.payload)
            item = {
                "command": frame.command,
                "payload": frame.payload.hex(),
                "raw": frame.raw.hex(),
            }
            item_decoded = watch_event if watch_event is not None else decoded
            if item_decoded is not None:
                item["decoded"] = item_decoded
            self.state.last_frames[frame.command] = item
            self.log.emit("rx_frame", **item)
            self._update_cache(frame.command, decoded)
            solicited = False
            for waiter in list(self.waiters):
                if waiter.command == frame.command and not waiter.future.done():
                    try:
                        matched = waiter.predicate(frame)
                    except Exception as exc:
                        waiter.future.set_exception(exc)
                        matched = False
                    if matched and not waiter.future.done():
                        solicited = True
                        waiter.future.set_result(item)
                        with suppress(ValueError):
                            self.waiters.remove(waiter)
            event = {
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "direction": "RX",
                "command": frame.command,
                "command_hex": f"0x{frame.command:02x}",
                "name": (watch_event or {}).get(
                    "event", KNOWN_RX_NAMES.get(frame.command, "unknown")
                ),
                "payload": frame.payload.hex(),
                "raw": frame.raw.hex(),
                "solicited": solicited,
            }
            if item_decoded is not None:
                event["decoded"] = item_decoded
            self._publish_event(event)

    def _publish_event(self, event: dict[str, Any]) -> None:
        """Fan out without awaiting; a full subscriber queue drops this event."""
        for queue in tuple(self.event_subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                continue

    def _update_cache(self, command: int, decoded: Any) -> None:
        if not isinstance(decoded, dict):
            return
        reverse = {opcode: name for name, opcode in x8.QUERY_COMMANDS.items()}
        if command in reverse:
            self.state.cached_settings[reverse[command]] = decoded
        if command == 0x6D and "heart_rate_bpm" in decoded:
            self.state.measurements["heart_rate"] = decoded
        elif command == 0x6B and "spo2_percent" in decoded:
            self.state.measurements["spo2"] = decoded
        elif command == 0x69 and "systolic" in decoded and decoded.get("systolic") != 255:
            self.state.measurements["blood_pressure"] = decoded

    async def connection_loop(self) -> None:
        reconnect_delay = float(self.cfg["watch"].get("reconnect_delay", 3.0))
        discovery_timeout = float(self.cfg["watch"].get("discovery_timeout", 8.0))
        requested_adapter = str(self.cfg["watch"].get("adapter", "auto"))

        while not self.stop_event.is_set():
            self.disconnect_event.clear()
            self.state.connecting = True
            try:
                from bleak import BleakClient, BleakScanner
                adapter = x8.resolve_adapter(requested_adapter)
                self.state.adapter = adapter
                self.log.emit("adapter_selected", adapter=adapter)
                device = await BleakScanner.find_device_by_address(
                    self.state.address,
                    timeout=discovery_timeout,
                    bluez={"adapter": adapter},
                )
                if device is None:
                    self.state.last_error = "watch not advertising / not seen"
                    self.log.emit("watch_not_seen", address=self.state.address, adapter=adapter)
                    self.state.connecting = False
                    await asyncio.sleep(reconnect_delay)
                    continue
                self.state.last_seen = time.time()
                self.log.emit("device_found", address=device.address, adapter=adapter)
                client = BleakClient(
                    device,
                    pair=False,
                    timeout=15,
                    bluez={"adapter": adapter},
                    disconnected_callback=self._on_disconnect,
                )
                await client.connect()
                self.client = client
                self.service, self.write_char, self.notify_char, self.write_response = x8._fee_characteristics(client)
                self.decoder = DaFitDecoder(max_frame=8191)
                await client.start_notify(self.notify_char, self._on_notification)
                self.state.connected = True
                self.state.connecting = False
                self.state.connected_since = time.time()
                self.state.last_error = None
                self.state.reconnects += 1
                self.connected_event.set()
                self.log.emit("connected", address=device.address, adapter=adapter)
                prime_task = asyncio.create_task(self._prime_cache())
                await self.disconnect_event.wait()
                prime_task.cancel()
                with suppress(asyncio.CancelledError):
                    await prime_task
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.state.last_error = str(exc)
                self.log.emit("connection_error", error=str(exc), adapter=self.state.adapter)
            finally:
                self.state.connecting = False
                self.state.connected = False
                self.connected_event.clear()
                client = self.client
                self.client = None
                if client is not None:
                    if self.notify_char is not None:
                        with suppress(Exception, asyncio.TimeoutError):
                            await asyncio.wait_for(
                                client.stop_notify(self.notify_char),
                                timeout=2.0,
                            )
                    with suppress(Exception, asyncio.TimeoutError):
                        await asyncio.wait_for(client.disconnect(), timeout=3.0)
                self.write_char = self.notify_char = self.service = None
            if not self.stop_event.is_set():
                await asyncio.sleep(reconnect_delay)

    async def _read_identity(self) -> None:
        if self.client is None:
            return
        uuids = {
            "battery_percent": "00002a19" + x8.BASE,
            "serial": "00002a25" + x8.BASE,
            "hardware": "00002a26" + x8.BASE,
            "firmware": "00002a28" + x8.BASE,
            "manufacturer": "00002a29" + x8.BASE,
        }
        for key, uuid in uuids.items():
            try:
                raw = bytes(await self.client.read_gatt_char(uuid))
                value: Any
                if key == "battery_percent" and raw:
                    value = raw[0]
                else:
                    value = raw.decode("utf-8", errors="replace").rstrip("\x00")
                self.state.device_info[key] = value
            except Exception as exc:
                self.log.emit("identity_read_error", field=key, error=str(exc))

    async def _prime_cache(self) -> None:
        # Best effort only: status should become useful without making connection fragile.
        await self._read_identity()
        for setting in ("goal", "time-format", "watch-face", "units", "language", "quick-view"):
            if not self.state.connected:
                return
            try:
                await self.send_wait(x8.QUERY_COMMANDS[setting], timeout=3.0)
            except Exception as exc:
                self.log.emit("prime_query_error", setting=setting, error=str(exc))

    async def ensure_connected(self, timeout: float | None = None) -> None:
        if self.state.connected and self.client is not None:
            return
        timeout = float(timeout or self.cfg["watch"].get("command_connect_timeout", 25.0))
        try:
            await asyncio.wait_for(self.connected_event.wait(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            detail = self.state.last_error or "watch not connected"
            raise RuntimeError(f"watch unavailable after {timeout:.0f}s: {detail}; wake the watch") from exc

    async def send(self, command: int, payload: bytes = b"") -> str:
        await self.ensure_connected()
        if self.client is None or self.write_char is None:
            raise RuntimeError("BLE connection disappeared")
        tx = encode_dafit_frame(command, payload)
        async with self.write_lock:
            chunk_size, chunk_count = await x8.write_moyoung_frame(
                self.client, self.write_char, tx, self.write_response, timeout=5
            )
        self.log.emit(
            "tx",
            command=f"0x{command:02x}",
            payload_hex=payload.hex(),
            tx_hex=tx.hex(),
            adapter=self.state.adapter,
            chunk_size=chunk_size,
            chunk_count=chunk_count,
        )
        return tx.hex()

    async def send_weather(self, payload: bytes) -> str:
        """Send 0x43 exactly as the historically working single FEE2 write."""
        await self.ensure_connected()
        if self.client is None or self.write_char is None:
            raise RuntimeError("BLE connection disappeared")
        tx = encode_dafit_short(0x43, payload)
        async with self.write_lock:
            await asyncio.wait_for(
                self.client.write_gatt_char(
                    self.write_char, tx, response=self.write_response
                ),
                timeout=5,
            )
        self.log.emit(
            "tx",
            command="0x43",
            payload_hex=payload.hex(),
            tx_hex=tx.hex(),
            adapter=self.state.adapter,
            transport="historical-single-write",
            chunk_size=len(tx),
            chunk_count=1,
        )
        return tx.hex()

    async def send_wait(
        self,
        command: int,
        payload: bytes = b"",
        *,
        response_command: int | None = None,
        timeout: float = 5.0,
        predicate: Callable[[Any], bool] | None = None,
    ) -> dict[str, Any]:
        response_command = command if response_command is None else response_command
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        waiter = Waiter(response_command, predicate or (lambda _frame: True), future)
        self.waiters.append(waiter)
        response_task = None
        disconnect_task = None
        try:
            tx = await self.send(command, payload)
            response_task = asyncio.create_task(asyncio.wait_for(future, timeout=timeout))
            disconnect_task = asyncio.create_task(self.disconnect_event.wait())
            done, _pending = await asyncio.wait(
                (response_task, disconnect_task),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if response_task in done:
                frame = response_task.result()
            else:
                raise RuntimeError(
                    f"watch disconnected while waiting for response 0x{response_command:02x}"
                )
            return {"ok": True, "tx_hex": tx, "frame": frame}
        finally:
            for task in (response_task, disconnect_task):
                if task is not None and not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            with suppress(ValueError):
                self.waiters.remove(waiter)

    @staticmethod
    def _valid_measurement(kind: str, frame) -> bool:
        payload = bytes(frame.payload)
        if kind == "heart-rate":
            return bool(payload) and payload[0] != 0xFF
        if kind == "spo2":
            return bool(payload) and payload[0] != 0xFF
        if kind == "blood-pressure":
            return len(payload) >= 3 and payload[-2:] != b"\xff\xff"
        return True

    async def execute(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = str(req.get("cmd", "")).lower()
        if cmd == "ping":
            return {"ok": True, "pong": True}
        if cmd == "status":
            return {"ok": True, "status": self.state_dict()}
        if cmd == "doctor":
            return {"ok": True, "doctor": doctor_report(self.cfg), "status": self.state_dict()}
        if cmd == "stop-daemon":
            self.stop_event.set()
            self.disconnect_event.set()
            return {"ok": True, "stopping": True}
        if cmd == "find-watch":
            return {"ok": True, "tx_hex": await self.send(0x61)}
        if cmd == "sync-time":
            return {"ok": True, "tx_hex": await self.send(0x31, encode_time_sync_payload())}
        if cmd == "query":
            setting = str(req["setting"])
            if setting not in x8.QUERY_COMMANDS:
                raise ValueError(f"unknown setting: {setting}")
            return await self.send_wait(x8.QUERY_COMMANDS[setting], timeout=float(req.get("timeout", 5)))
        if cmd == "set":
            setting = str(req["setting"])
            if setting not in x8.SET_COMMANDS:
                raise ValueError(f"unknown setting: {setting}")
            values = [str(v) for v in req.get("values", [])]
            payload = x8.build_setting_payload(setting, values)
            tx = await self.send(x8.SET_COMMANDS[setting], payload)
            result: dict[str, Any] = {"ok": True, "tx_hex": tx, "setting": setting}
            if req.get("verify", True) and setting in x8.QUERY_COMMANDS:
                await asyncio.sleep(0.15)
                try:
                    verify = await self.send_wait(x8.QUERY_COMMANDS[setting], timeout=5)
                    result["verification"] = verify.get("frame")
                except Exception as exc:
                    result["verification_error"] = str(exc)
            return result
        if cmd == "measure":
            kind = str(req["kind"])
            action = str(req.get("action", "start"))
            opcodes = {"heart-rate": 0x6D, "spo2": 0x6B, "blood-pressure": 0x69}
            if kind not in opcodes:
                raise ValueError("measurement kind must be heart-rate, spo2 or blood-pressure")
            if action not in ("start", "stop"):
                raise ValueError("action must be start or stop")
            if kind == "blood-pressure":
                payload = b"\x00\x00\x00" if action == "start" else b"\xff\xff\xff"
            else:
                payload = b"\x00" if action == "start" else b"\xff"
            if action == "stop" or not req.get("wait", True):
                return {"ok": True, "tx_hex": await self.send(opcodes[kind], payload)}
            return await self.send_wait(
                opcodes[kind],
                payload,
                timeout=float(req.get("timeout", 90)),
                predicate=lambda frame, k=kind: self._valid_measurement(k, frame),
            )
        if cmd == "notify":
            # Each part is an independent, empirically display-safe short-form
            # 0x41 notification. BlueZ handles the BLE transport details.
            payloads = split_notification_payloads(
                str(req.get("title", "")), str(req.get("body", "")), int(req.get("type", 11))
            )
            await self.ensure_connected()
            if self.client is None or self.write_char is None:
                raise RuntimeError("BLE connection disappeared")
            frames = [encode_dafit_short(0x41, payload) for payload in payloads]
            async with self.write_lock:
                for index, (payload, tx) in enumerate(zip(payloads, frames), 1):
                    await self.client.write_gatt_char(
                        self.write_char, tx, response=self.write_response
                    )
                    self.log.emit(
                        "tx",
                        command="0x41",
                        payload_hex=payload.hex(),
                        tx_hex=tx.hex(),
                        adapter=self.state.adapter,
                        transport="legacy-direct-short",
                        part=index,
                        parts=len(frames),
                    )
            result = {"ok": True, "tx_hex": frames[0].hex(), "transport": "legacy-direct-short"}
            if len(frames) > 1:
                result.update(parts=len(frames), tx_hexes=[frame.hex() for frame in frames])
            return result
        if cmd == "weather":
            condition = str(req.get("condition") or self.cfg["weather"].get("condition", "cloudy"))
            if condition not in CONDITIONS:
                raise ValueError(f"unknown condition: {condition}")
            city = str(req.get("city") or self.cfg["weather"].get("city", ""))
            payload = encode_weather_today_payload(
                int(req["temp"]), CONDITIONS[condition], city, str(req.get("lunar", ""))
            )
            return {"ok": True, "tx_hex": await self.send_weather(payload)}
        if cmd == "raw":
            command = int(str(req["command"]), 16) if isinstance(req["command"], str) else int(req["command"])
            payload = bytes.fromhex(str(req.get("payload", "")))
            return {"ok": True, "tx_hex": await self.send(command, payload)}
        raise ValueError(f"unknown command: {cmd}")

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=15)
            if not line:
                return
            req = json.loads(line)
            if str(req.get("cmd", "")).lower() == "events":
                await self.handle_event_client(reader, writer)
                return
            try:
                result = await self.execute(req)
            except Exception as exc:
                result = {"ok": False, "error": str(exc)}
                self.log.emit("request_error", request=req, error=str(exc))
            writer.write((json.dumps(result, separators=(",", ":")) + "\n").encode())
            await writer.drain()
        except Exception as exc:
            with suppress(Exception):
                writer.write((json.dumps({"ok": False, "error": str(exc)}) + "\n").encode())
                await writer.drain()
        finally:
            writer.close()
            with suppress(Exception):
                await writer.wait_closed()

    async def handle_event_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        queue: asyncio.Queue = asyncio.Queue(maxsize=EVENT_QUEUE_SIZE)
        self.event_subscribers.add(queue)
        disconnected = asyncio.create_task(reader.read(1))
        stopping = asyncio.create_task(self.stop_event.wait())
        pending_event = None
        try:
            writer.write(b'{"ok":true,"subscribed":true}\n')
            await writer.drain()
            while not self.stop_event.is_set():
                pending_event = asyncio.create_task(queue.get())
                done, _pending = await asyncio.wait(
                    (pending_event, disconnected, stopping), return_when=asyncio.FIRST_COMPLETED
                )
                if disconnected in done or stopping in done:
                    pending_event.cancel()
                    with suppress(asyncio.CancelledError):
                        await pending_event
                    break
                event = pending_event.result()
                writer.write((json.dumps({"event": event}, separators=(",", ":")) + "\n").encode())
                await asyncio.wait_for(writer.drain(), timeout=2.0)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            for task in (pending_event, disconnected, stopping):
                if task is not None and not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            self.event_subscribers.discard(queue)

    async def run(self) -> None:
        if self.socket_path.exists():
            self.socket_path.unlink()
        self.server = await asyncio.start_unix_server(self.handle_client, path=str(self.socket_path))
        os.chmod(self.socket_path, 0o600)
        self.log.emit("daemon_started", socket=str(self.socket_path), config=str(self.config_path))
        conn_task = asyncio.create_task(self.connection_loop())
        try:
            async with self.server:
                await self.stop_event.wait()
        finally:
            conn_task.cancel()
            with suppress(asyncio.CancelledError):
                await conn_task
            self.server.close()
            await self.server.wait_closed()
            if self.socket_path.exists():
                self.socket_path.unlink()
            self.log.emit("daemon_stopped")
            self.log.close()


def doctor_report(cfg: dict[str, Any]) -> dict[str, Any]:
    report: dict[str, Any] = {
        "python": sys.version.split()[0],
        "config": str(DEFAULT_CONFIG),
        "address": cfg["watch"]["address"],
        "requested_adapter": cfg["watch"].get("adapter", "auto"),
        "adapters": [],
        "rfkill": None,
        "bleak": None,
    }
    try:
        import bleak  # noqa: F401
        report["bleak"] = "available"
    except Exception as exc:
        report["bleak"] = f"unavailable: {exc}"
    try:
        for name in x8._available_adapters():
            report["adapters"].append({"name": name, "powered": x8._adapter_powered(name)})
    except Exception as exc:
        report["adapter_error"] = str(exc)
    try:
        import subprocess
        cp = subprocess.run(["rfkill", "list", "bluetooth"], capture_output=True, text=True, timeout=3)
        report["rfkill"] = cp.stdout.strip() or cp.stderr.strip() or f"exit {cp.returncode}"
    except Exception as exc:
        report["rfkill"] = f"unavailable: {exc}"
    return report


async def async_main(args) -> int:
    daemon = X8Daemon(Path(args.config).expanduser(), Path(args.socket).expanduser())
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(sig, daemon.stop_event.set)
    await daemon.run()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--socket", default=str(DEFAULT_SOCKET))
    args = parser.parse_args()
    try:
        return asyncio.run(async_main(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
