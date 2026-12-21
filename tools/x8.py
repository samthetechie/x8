#!/usr/bin/env python3
"""Bounded BLE discovery and Moyoung/Da Fit protocol laboratory for the X8.

Radio activity is logged to private JSONL. Named application writes are limited
to protocol operations with independently sourced wire formats; ``raw`` exists
for explicit experiments where the caller supplies command and payload bytes.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import shlex
import subprocess
import sys
import time

if __package__:
    from .protocol import (DaFitDecoder, Decoder, decode_device_info, decode_known_response,
                           encode_dafit_frame, encode_dafit_short, encode_goal_set_payload, encode_notification_payload,
                           encode_schedule_payload, encode_time_sync_payload, encode_weather_today_payload)
else:
    from protocol import (DaFitDecoder, Decoder, decode_device_info, decode_known_response,
                          encode_dafit_frame, encode_dafit_short, encode_goal_set_payload, encode_notification_payload,
                          encode_schedule_payload, encode_time_sync_payload, encode_weather_today_payload)

BASE = "-0000-1000-8000-00805f9b34fb"
READABLE = {
    "00002a00" + BASE: "00001800" + BASE,  # Device Name
    "00002a19" + BASE: "0000180f" + BASE,  # Battery Level
    **{"0000" + c + BASE: "0000180a" + BASE
       for c in ("2a24", "2a25", "2a26", "2a27", "2a28", "2a29")},
}
FEEA_SERVICE = "0000feea" + BASE
FEE2_WRITE = "0000fee2" + BASE
FEE3_NOTIFY = "0000fee3" + BASE

QUERY_COMMANDS = {
    "goal": 0x26,
    "time-format": 0x27,
    "quick-view": 0x28,
    "watch-face": 0x29,
    "units": 0x2A,
    "language": 0x2B,
    "sedentary": 0x2D,
    "device-version": 0x2E,
    "dnd": 0x81,
    "quick-view-time": 0x82,
    "move-period": 0x83,
    "supported-watch-faces": 0x84,
}

SET_COMMANDS = {
    "goal": 0x16,
    "time-format": 0x17,
    "quick-view": 0x18,
    "watch-face": 0x19,
    "units": 0x1A,
    "language": 0x1B,
    "sedentary": 0x1D,
    "dnd": 0x71,
    "quick-view-time": 0x72,
}



def _adapter_sort_key(name):
    match = re.fullmatch(r"hci(\d+)", name)
    return (0, int(match.group(1))) if match else (1, name)


def _available_adapters():
    """Return currently present Linux Bluetooth HCI controller names."""
    root = Path("/sys/class/bluetooth")
    if not root.exists():
        return []
    return sorted(
        (entry.name for entry in root.iterdir() if re.fullmatch(r"hci\d+", entry.name)),
        key=_adapter_sort_key,
    )


def _adapter_powered(name):
    """Best-effort BlueZ Powered-state probe. None means unknown."""
    try:
        result = subprocess.run(
            [
                "busctl", "--system", "get-property",
                "org.bluez", f"/org/bluez/{name}",
                "org.bluez.Adapter1", "Powered",
            ],
            check=False, capture_output=True, text=True, timeout=3,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    words = result.stdout.strip().lower().split()
    if not words:
        return None
    if words[-1] == "true":
        return True
    if words[-1] == "false":
        return False
    return None


def _power_on_adapter(name):
    """Best-effort request to power an adapter through BlueZ.

    This deliberately does not sudo, restart bluetoothd, or reset hardware.
    If the desktop user's BlueZ policy permits the operation it succeeds;
    otherwise the caller continues and Bleak/BlueZ reports the real error.
    """
    try:
        result = subprocess.run(
            [
                "busctl", "--system", "set-property",
                "org.bluez", f"/org/bluez/{name}",
                "org.bluez.Adapter1", "Powered", "b", "true",
            ],
            check=False, capture_output=True, text=True, timeout=4,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def resolve_adapter(requested):
    """Resolve an HCI adapter robustly across hci renumbering/reset events."""
    adapters = _available_adapters()
    if not adapters:
        raise RuntimeError(
            "no Bluetooth HCI adapter found under /sys/class/bluetooth; "
            "check rfkill/USB/Bluetooth service"
        )

    requested = (requested or "auto").strip()

    if requested != "auto" and requested in adapters:
        chosen = requested
    else:
        powered = [name for name in adapters if _adapter_powered(name) is True]
        chosen = powered[0] if powered else adapters[0]

        if requested != "auto" and requested not in adapters:
            print(
                f"Adapter {requested!r} is not present; using {chosen!r} "
                f"from {', '.join(adapters)}",
                file=sys.stderr,
            )

    state = _adapter_powered(chosen)
    if state is False:
        if _power_on_adapter(chosen):
            print(f"Powered on Bluetooth adapter {chosen}", file=sys.stderr)
        else:
            print(
                f"Bluetooth adapter {chosen} is present but not powered; "
                "continuing and letting BlueZ report any failure",
                file=sys.stderr,
            )

    return chosen



def bounded(value):
    number = float(value)
    if not 1 <= number <= 180:
        raise argparse.ArgumentTypeError("duration must be 1..180 seconds")
    return number


class Log:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        requested = path
        suffix = 1
        while path.exists():
            path = requested.with_name(requested.name + f".{suffix}")
            suffix += 1
        self.path = path
        self.file = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w")
        print(f"Private records: {path}", file=sys.stderr)

    def emit(self, kind, **fields):
        self.file.write(json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                                    "kind": kind, **fields}) + "\n")
        self.file.flush()

    def close(self):
        self.file.close()


async def scan(args, log):
    from bleak import BleakScanner

    count = 0
    dropped = 0

    def callback(device, adv):
        nonlocal count, dropped
        if count >= 10000:
            dropped += 1
            return
        count += 1
        log.emit("advertisement", address=device.address, name=adv.local_name,
                 rssi=adv.rssi, tx_power=adv.tx_power,
                 service_uuids=adv.service_uuids,
                 manufacturer_data={str(k): bytes(v).hex() for k, v in adv.manufacturer_data.items()},
                 service_data={k: bytes(v).hex() for k, v in adv.service_data.items()})

    async with BleakScanner(callback, bluez={"adapter": args.adapter}):
        await asyncio.sleep(args.seconds)
    log.emit("scan_end", advertisements=count, dropped=dropped,
             limitation="OS-decoded observations; not raw advertising PDUs")


def scan_bluez(args, log):
    """Dependency fallback using Debian's dbus-python/PyGObject, scan only."""
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    root = dbus.Interface(bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
    adapter_path = "/org/bluez/" + args.adapter
    adapter = dbus.Interface(bus.get_object("org.bluez", adapter_path), "org.bluez.Adapter1")
    count = 0
    dropped = 0
    cache = {}

    def record(path, props):
        nonlocal count, dropped
        if not str(path).startswith(adapter_path + "/dev_"):
            return
        current = cache.setdefault(str(path), {})
        current.update(props)
        if count >= 10000:
            dropped += 1
            return
        count += 1
        log.emit("advertisement_properties", address=str(current.get("Address", "")),
                 address_type=str(current.get("AddressType", "unknown")),
                 name=str(current.get("Name", "")), rssi=int(current.get("RSSI", -127)),
                 service_uuids=[str(u) for u in current.get("UUIDs", [])],
                 manufacturer_data={str(k): bytes(v).hex() for k, v in current.get("ManufacturerData", {}).items()},
                 service_data={str(k): bytes(v).hex() for k, v in current.get("ServiceData", {}).items()})

    def added(path, interfaces):
        if "org.bluez.Device1" in interfaces:
            record(path, interfaces["org.bluez.Device1"])

    def changed(interface, props, invalidated, path=None):
        if interface == "org.bluez.Device1":
            for key in invalidated:
                cache.get(str(path), {}).pop(str(key), None)
            record(path, props)

    added_match = bus.add_signal_receiver(added, signal_name="InterfacesAdded",
                                         dbus_interface="org.freedesktop.DBus.ObjectManager", bus_name="org.bluez")
    changed_match = bus.add_signal_receiver(changed, signal_name="PropertiesChanged",
                                           dbus_interface="org.freedesktop.DBus.Properties",
                                           bus_name="org.bluez", path_keyword="path")
    # Seed cache for names/address types; do not present old cached rows as sightings.
    for path, interfaces in root.GetManagedObjects(timeout=5).items():
        if "org.bluez.Device1" in interfaces:
            cache[str(path)] = dict(interfaces["org.bluez.Device1"])
    loop = GLib.MainLoop()
    def stop():
        loop.quit()
        return False
    GLib.timeout_add(int(args.seconds * 1000), stop)
    started = False
    try:
        adapter.SetDiscoveryFilter({"Transport": "le", "DuplicateData": dbus.Boolean(True)}, timeout=5)
        adapter.StartDiscovery(timeout=5)
        started = True
        loop.run()
    finally:
        if started:
            adapter.StopDiscovery(timeout=5)
        added_match.remove()
        changed_match.remove()
    log.emit("scan_end", advertisements=count, dropped=dropped,
             limitation="BlueZ property updates may be merged, cached or coalesced; not raw PDUs")


async def gatt(args, log):
    from bleak import BleakClient, BleakScanner

    device = await BleakScanner.find_device_by_address(args.address, timeout=10,
                                                      bluez={"adapter": args.adapter})
    if device is None:
        raise RuntimeError("address not seen during bounded LE discovery")
    async with BleakClient(device, pair=False, timeout=15,
                           bluez={"adapter": args.adapter}) as client:
        for service in client.services:
            log.emit("service", uuid=service.uuid, handle=service.handle)
            for char in service.characteristics:
                log.emit("characteristic", service=service.uuid, uuid=char.uuid,
                         handle=char.handle, properties=char.properties,
                         descriptors=[{"uuid": d.uuid, "handle": d.handle} for d in char.descriptors])
                if (args.read_standard and "read" in char.properties
                        and READABLE.get(char.uuid.lower()) == service.uuid.lower()):
                    try:
                        value = bytes(await asyncio.wait_for(client.read_gatt_char(char), timeout=5))
                        log.emit("standard_read", uuid=char.uuid, rx_hex=value.hex())
                    except Exception as exc:
                        log.emit("read_error", uuid=char.uuid, error=str(exc))


def hex_byte(value):
    try:
        number = int(value, 16)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("command must be a hex byte, e.g. 61 or 0x61") from exc
    if not 0 <= number <= 0xff:
        raise argparse.ArgumentTypeError("command must fit in one byte")
    return number


def hex_payload(value):
    compact = value.replace(" ", "").replace(":", "")
    if len(compact) % 2:
        raise argparse.ArgumentTypeError("payload hex must contain whole bytes")
    try:
        return bytes.fromhex(compact)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("payload must be hexadecimal bytes") from exc


def _fee_characteristics(client):
    service = next((s for s in client.services if s.uuid.lower() == FEEA_SERVICE), None)
    if service is None:
        raise RuntimeError("Da Fit FEEA service not found")
    write_char = next((c for c in service.characteristics if c.uuid.lower() == FEE2_WRITE), None)
    notify_char = next((c for c in service.characteristics if c.uuid.lower() == FEE3_NOTIFY), None)
    if write_char is None or notify_char is None:
        raise RuntimeError("required Da Fit FEE2/FEE3 characteristics not found")
    if "notify" not in notify_char.properties:
        raise RuntimeError("FEE3 does not advertise notify")
    if "write" in write_char.properties:
        write_response = True
    elif "write-without-response" in write_char.properties:
        write_response = False
    else:
        raise RuntimeError("FEE2 does not advertise a write property")
    return service, write_char, notify_char, write_response


def _moyoung_chunk_size(client, write_char, write_response):
    """Return a conservative ATT payload size for FEE2 writes."""
    sizes = []

    mtu = getattr(client, "mtu_size", None)
    if isinstance(mtu, int) and mtu > 3:
        sizes.append(mtu - 3)

    if not write_response:
        value = getattr(write_char, "max_write_without_response_size", None)
        if callable(value):
            try:
                value = value()
            except Exception:
                value = None
        if isinstance(value, int) and value > 0:
            sizes.append(value)

    # 20 bytes is valid for the default ATT MTU and is the safest fallback.
    if not sizes:
        return 20
    return max(20, min(sizes))


async def write_moyoung_frame(client, write_char, frame, write_response, *, timeout=5):
    """Write one complete Moyoung frame as ordered ATT-sized FEE2 chunks."""
    frame = bytes(frame)
    chunk_size = _moyoung_chunk_size(client, write_char, write_response)
    chunks = [frame[i:i + chunk_size] for i in range(0, len(frame), chunk_size)]

    for chunk in chunks:
        await asyncio.wait_for(
            client.write_gatt_char(write_char, chunk, response=write_response),
            timeout=timeout,
        )
        # write-without-response can otherwise overrun inexpensive peripherals.
        if not write_response and len(chunks) > 1:
            await asyncio.sleep(0.005)

    return chunk_size, len(chunks)


async def moyoung_transaction(args, log, command, payload=b"", listen=None, until_command=None):
    """Write one short Moyoung command and collect decoded FEE3 frames.

    The collector does not assign semantics to response payloads. Unsolicited
    commands are retained alongside direct responses because the X8 has already
    demonstrated asynchronous traffic.
    """
    from bleak import BleakClient, BleakScanner

    device = await BleakScanner.find_device_by_address(args.address, timeout=10,
                                                       bluez={"adapter": args.adapter})
    if device is None:
        raise RuntimeError("address not seen during bounded LE discovery; no connection attempted")

    frames = []
    decode_errors = []
    matching_frame = asyncio.Event()
    async with BleakClient(device, pair=False, timeout=15,
                           bluez={"adapter": args.adapter}) as client:
        service, write_char, notify_char, write_response = _fee_characteristics(client)
        decoder = DaFitDecoder(max_frame=8191)

        def notification(sender, data):
            raw = bytes(data)
            log.emit("rx_notification", uuid=notify_char.uuid, rx_hex=raw.hex())
            try:
                decoded = decoder.feed(raw)
                for frame in decoded:
                    frames.append(frame)
                    log.emit("rx_frame", command=f"0x{frame.command:02x}",
                             payload_hex=frame.payload.hex(), rx_hex=frame.raw.hex())
                    if until_command is not None and frame.command == until_command:
                        matching_frame.set()
            except Exception as exc:
                decode_errors.append(str(exc))
                log.emit("decode_error", error=str(exc), rx_hex=raw.hex())

        await asyncio.wait_for(client.start_notify(notify_char, notification), timeout=5)
        log.emit("notify_enabled", service=service.uuid, uuid=notify_char.uuid)
        tx = encode_dafit_frame(command, payload)
        log.emit("tx", service=service.uuid, uuid=write_char.uuid,
                 command=f"0x{command:02x}", payload_hex=bytes(payload).hex(),
                 tx_hex=tx.hex(), write_response=write_response)
        chunk_size, chunk_count = await write_moyoung_frame(
            client, write_char, tx, write_response, timeout=5
        )
        log.emit("tx_chunks", chunk_size=chunk_size, chunk_count=chunk_count)
        listen_for = args.listen if listen is None else listen
        if until_command is None:
            await asyncio.sleep(listen_for)
        else:
            try:
                await asyncio.wait_for(matching_frame.wait(), timeout=listen_for)
            except asyncio.TimeoutError:
                log.emit("result_timeout", expected_command=f"0x{until_command:02x}", seconds=listen_for)
        await asyncio.wait_for(client.stop_notify(notify_char), timeout=5)

    result_frames = []
    for frame in frames:
        item = {"command": frame.command, "payload": frame.payload.hex(), "raw": frame.raw.hex()}
        decoded = decode_known_response(frame.command, frame.payload)
        if decoded is not None:
            item["decoded"] = decoded
        result_frames.append(item)
    result = {"tx_hex": tx.hex(), "frames": result_frames}
    if decode_errors:
        result["decode_errors"] = decode_errors
    print(json.dumps(result))
    return frames


async def raw_command(args, log):
    return await moyoung_transaction(args, log, args.command_byte, args.payload)


async def find_watch(args, log):
    # Historical Da Fit/Moyoung captures identify command 0x61, no payload.
    return await moyoung_transaction(args, log, 0x61, b"")


async def spo2(args, log):
    # CMD_TRIGGER_MEASURE_BLOOD_OXYGEN = 107 (0x6b).
    payload = b"\x00" if args.action == "start" else b"\xff"
    return await moyoung_transaction(args, log, 0x6b, payload, until_command=0x6b if args.action == "start" else None)


async def heart_rate(args, log):
    # CMD_TRIGGER_MEASURE_HEARTRATE = 109 (0x6d): {0} start / {ff} stop.
    payload = b"\x00" if args.action == "start" else b"\xff"
    return await moyoung_transaction(args, log, 0x6d, payload, until_command=0x6d if args.action == "start" else None)


async def blood_pressure(args, log):
    # CMD_TRIGGER_MEASURE_BLOOD_PRESSURE = 105 (0x69).
    payload = b"\x00\x00\x00" if args.action == "start" else b"\xff\xff\xff"
    return await moyoung_transaction(args, log, 0x69, payload, until_command=0x69 if args.action == "start" else None)


async def query_setting(args, log):
    return await moyoung_transaction(args, log, QUERY_COMMANDS[args.setting], b"")


def parse_on_off(value):
    lowered = str(value).lower()
    if lowered in ("1", "on", "true", "yes", "enable", "enabled"):
        return 1
    if lowered in ("0", "off", "false", "no", "disable", "disabled"):
        return 0
    raise ValueError("expected on/off (or 1/0)")


def build_setting_payload(setting, values):
    if setting == "goal":
        return encode_goal_set_payload(int(values[0]))
    if setting in ("time-format", "units"):
        value = int(values[0], 0)
        if value not in (0, 1):
            raise ValueError(f"{setting} must be 0 or 1")
        return bytes((value,))
    if setting in ("watch-face", "language"):
        value = int(values[0], 0)
        if not 0 <= value <= 255:
            raise ValueError(f"{setting} must fit one byte")
        return bytes((value,))
    if setting in ("quick-view", "sedentary"):
        return bytes((parse_on_off(values[0]),))
    if setting in ("dnd", "quick-view-time"):
        if len(values) != 2:
            raise ValueError(f"{setting} requires START_HH:MM END_HH:MM")
        return encode_schedule_payload(values[0], values[1])
    raise ValueError(f"unsupported setting: {setting}")


async def set_setting(args, log):
    payload = build_setting_payload(args.setting, args.values)
    return await moyoung_transaction(args, log, SET_COMMANDS[args.setting], payload)


async def notify_watch(args, log):
    payload = encode_notification_payload(args.title, args.body, args.type)
    return await moyoung_transaction(args, log, 0x41, payload)


async def weather(args, log):
    conditions = {
        "cloudy": 0, "foggy": 1, "overcast": 2, "rainy": 3,
        "snowy": 4, "sunny": 5, "wind": 6, "haze": 7,
    }
    payload = encode_weather_today_payload(args.temp, conditions[args.condition], args.city, args.lunar)
    return await moyoung_transaction(args, log, 0x43, payload)


async def sync_time(args, log):
    payload = encode_time_sync_payload()
    return await moyoung_transaction(args, log, 0x31, payload)


async def session(args, log):
    """Keep one BLE connection open and issue multiple Moyoung commands interactively."""
    from bleak import BleakClient, BleakScanner

    device = None
    for attempt in range(1, args.discovery_retries + 1):
        print(f"Discovery {attempt}/{args.discovery_retries}: looking for {args.address} ...", file=sys.stderr, flush=True)
        log.emit("discovery_attempt", attempt=attempt, retries=args.discovery_retries,
                 address=args.address, timeout=args.discovery_timeout)
        device = await BleakScanner.find_device_by_address(
            args.address, timeout=args.discovery_timeout, bluez={"adapter": args.adapter}
        )
        if device is not None:
            break
        if attempt < args.discovery_retries:
            print("Not seen. Wake the watch; retrying ...", file=sys.stderr, flush=True)
    if device is None:
        raise RuntimeError(
            f"address not seen after {args.discovery_retries} discovery attempts; "
            "wake watch and retry"
        )

    print(f"Found {device.address}; connecting ...", file=sys.stderr, flush=True)
    log.emit("connect_attempt", address=device.address)
    async with BleakClient(device, pair=False, timeout=15,
                           bluez={"adapter": args.adapter}) as client:
        print("BLE connected; enabling FEE3 notifications ...", file=sys.stderr, flush=True)
        log.emit("connected", address=device.address)
        service, write_char, notify_char, write_response = _fee_characteristics(client)
        decoder = DaFitDecoder(max_frame=8191)
        frame_queue = asyncio.Queue()

        def notification(sender, data):
            raw = bytes(data)
            log.emit("rx_notification", uuid=notify_char.uuid, rx_hex=raw.hex())
            try:
                for frame in decoder.feed(raw):
                    log.emit("rx_frame", command=f"0x{frame.command:02x}",
                             payload_hex=frame.payload.hex(), rx_hex=frame.raw.hex())
                    frame_queue.put_nowait(frame)
                    decoded = decode_known_response(frame.command, frame.payload)
                    item = {"command": frame.command, "payload": frame.payload.hex(),
                            "raw": frame.raw.hex()}
                    if decoded is not None:
                        item["decoded"] = decoded
                    print("RX", json.dumps(item), flush=True)
            except Exception as exc:
                log.emit("decode_error", error=str(exc), rx_hex=raw.hex())
                print(f"decode error: {exc}", file=sys.stderr)

        await asyncio.wait_for(client.start_notify(notify_char, notification), timeout=5)
        log.emit("notify_enabled", service=service.uuid, uuid=notify_char.uuid)
        print("Connected. Commands: find-watch | query <setting> | set <setting> <value...> | "
              "heart-rate/spo2/blood-pressure <start|stop> | notify <title> [body] | "
              "weather <temp> [condition] [city] | sync-time | raw <cmdhex> [payloadhex] | quit")
        print("Query settings: " + " | ".join(QUERY_COMMANDS))
        print("Set settings:   " + " | ".join(SET_COMMANDS))

        async def send(command, payload=b""):
            tx = encode_dafit_frame(command, payload)
            log.emit("tx", service=service.uuid, uuid=write_char.uuid,
                     command=f"0x{command:02x}", payload_hex=bytes(payload).hex(),
                     tx_hex=tx.hex(), write_response=write_response)
            chunk_size, chunk_count = await write_moyoung_frame(
                client, write_char, tx, write_response, timeout=5
            )
            log.emit("tx_chunks", chunk_size=chunk_size, chunk_count=chunk_count)
            print(f"TX {tx.hex()}", flush=True)

        while True:
            line = await asyncio.to_thread(input, "x8> ")
            parts = shlex.split(line.strip())
            if not parts:
                continue
            cmd = parts[0].lower()
            try:
                if cmd in ("quit", "exit", "q"):
                    break
                if cmd == "find-watch" and len(parts) == 1:
                    await send(0x61)
                elif cmd == "query" and len(parts) == 2:
                    setting = parts[1].lower()
                    if setting not in QUERY_COMMANDS:
                        raise ValueError("unknown query setting")
                    await send(QUERY_COMMANDS[setting])
                elif cmd in QUERY_COMMANDS and len(parts) == 1:
                    # Interactive convenience aliases for read-only setting queries.
                    await send(QUERY_COMMANDS[cmd])
                elif cmd == "set" and len(parts) >= 3:
                    setting = parts[1].lower()
                    if setting not in SET_COMMANDS:
                        raise ValueError("unknown set setting")
                    payload = build_setting_payload(setting, parts[2:])
                    await send(SET_COMMANDS[setting], payload)
                elif cmd in ("heart-rate", "spo2") and len(parts) == 2:
                    if parts[1] not in ("start", "stop"):
                        raise ValueError("action must be start or stop")
                    opcode = 0x6d if cmd == "heart-rate" else 0x6b
                    await send(opcode, b"\x00" if parts[1] == "start" else b"\xff")
                elif cmd == "blood-pressure" and len(parts) == 2:
                    if parts[1] not in ("start", "stop"):
                        raise ValueError("action must be start or stop")
                    await send(0x69, b"\x00\x00\x00" if parts[1] == "start" else b"\xff\xff\xff")
                elif cmd == "notify" and len(parts) in (2, 3):
                    title = parts[1]
                    body = "" if len(parts) == 2 else parts[2]
                    await send(0x41, encode_notification_payload(title, body, 11))
                elif cmd == "weather" and 2 <= len(parts) <= 4:
                    conditions = {"cloudy": 0, "foggy": 1, "overcast": 2, "rainy": 3,
                                  "snowy": 4, "sunny": 5, "wind": 6, "haze": 7}
                    temp = int(parts[1])
                    condition = parts[2].lower() if len(parts) >= 3 else "sunny"
                    city = parts[3] if len(parts) >= 4 else ""
                    if condition not in conditions:
                        raise ValueError("unknown weather condition")
                    await send(0x43, encode_weather_today_payload(temp, conditions[condition], city, ""))
                elif cmd == "sync-time" and len(parts) == 1:
                    await send(0x31, encode_time_sync_payload())
                elif cmd == "raw" and len(parts) in (2, 3):
                    opcode = hex_byte(parts[1])
                    payload = b"" if len(parts) == 2 else hex_payload(parts[2])
                    await send(opcode, payload)
                else:
                    print("Unknown command or arguments", file=sys.stderr)
            except Exception as exc:
                print(f"Command error: {exc}", file=sys.stderr)

        await asyncio.wait_for(client.stop_notify(notify_char), timeout=5)


async def device_info(args, log):
    """Issue only Da Fit queryDeviceInfo: command BA, payload 00."""
    from bleak import BleakClient, BleakScanner

    device = await BleakScanner.find_device_by_address(args.address, timeout=10,
                                                       bluez={"adapter": args.adapter})
    if device is None:
        raise RuntimeError("address not seen during bounded LE discovery; no connection attempted")
    async with BleakClient(device, pair=False, timeout=15,
                           bluez={"adapter": args.adapter}) as client:
        service = next((s for s in client.services if s.uuid.lower() == FEEA_SERVICE), None)
        if service is None:
            raise RuntimeError("Da Fit FEEA service not found")
        write_char = next((c for c in service.characteristics if c.uuid.lower() == FEE2_WRITE), None)
        notify_char = next((c for c in service.characteristics if c.uuid.lower() == FEE3_NOTIFY), None)
        if write_char is None or notify_char is None:
            raise RuntimeError("required Da Fit FEE2/FEE3 characteristics not found")
        if "notify" not in notify_char.properties:
            raise RuntimeError("FEE3 does not advertise notify")
        if "write" in write_char.properties:
            write_response = True
        elif "write-without-response" in write_char.properties:
            write_response = False
        else:
            raise RuntimeError("FEE2 does not advertise a write property")

        loop = asyncio.get_running_loop()
        result = loop.create_future()
        decoder = DaFitDecoder(max_frame=255)

        def notification(sender, data):
            raw = bytes(data)
            log.emit("rx_notification", uuid=notify_char.uuid, rx_hex=raw.hex())
            try:
                for frame in decoder.feed(raw):
                    if frame.command == 0xba and not result.done():
                        result.set_result(frame)
            except Exception as exc:
                if not result.done():
                    result.set_exception(exc)

        await asyncio.wait_for(client.start_notify(notify_char, notification), timeout=5)
        log.emit("notify_enabled", service=service.uuid, uuid=notify_char.uuid)
        tx = encode_dafit_frame(0xba, b"\x00")
        log.emit("tx", service=service.uuid, uuid=write_char.uuid,
                 tx_hex=tx.hex(), write_response=write_response)
        chunk_size, chunk_count = await write_moyoung_frame(
            client, write_char, tx, write_response, timeout=5
        )
        log.emit("tx_chunks", chunk_size=chunk_size, chunk_count=chunk_count)
        frame = await asyncio.wait_for(result, timeout=args.response_timeout)
        decoded = decode_device_info(frame)
        log.emit("device_info", rx_hex=frame.raw.hex(), **decoded)
        print(json.dumps({"tx_hex": tx.hex(), "rx_hex": frame.raw.hex(), **decoded}))
        await asyncio.wait_for(client.stop_notify(notify_char), timeout=5)


def _add_radio_args(parser, *, listen=3):
    parser.add_argument("address", help="observed BLE peer address")
    parser.add_argument("--adapter", default="auto")
    parser.add_argument("--output", default="private/captures/" + str(time.time_ns()) + ".jsonl")
    parser.add_argument("--listen", type=bounded, default=listen,
                        help=f"seconds to collect FEE3 notifications after TX (default {listen})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    parse = sub.add_parser("parse", help="offline documented V2 stream decoder")
    parse.add_argument("hex", help="hex bytes, shell-quoted if spaced")

    scan_p = sub.add_parser("scan")
    scan_p.add_argument("--adapter", default="auto")
    scan_p.add_argument("--output", default="private/captures/" + str(time.time_ns()) + ".jsonl")
    scan_p.add_argument("--seconds", type=bounded, default=10)
    scan_p.add_argument("--backend", choices=("bleak", "bluez"), default="bleak")

    gatt_p = sub.add_parser("gatt")
    gatt_p.add_argument("--adapter", default="auto")
    gatt_p.add_argument("--output", default="private/captures/" + str(time.time_ns()) + ".jsonl")
    gatt_p.add_argument("address", help="observed BLE address, not an assumed displayed address")
    gatt_p.add_argument("--read-standard", action="store_true",
                        help="read only whitelisted Device Information, Name and Battery characteristics")

    info_p = sub.add_parser("device-info")
    info_p.add_argument("--adapter", default="auto")
    info_p.add_argument("--output", default="private/captures/" + str(time.time_ns()) + ".jsonl")
    info_p.add_argument("address", help="observed BLE peer address")
    info_p.add_argument("--response-timeout", type=bounded, default=8,
                        help="seconds to await the 0xBA response (1..60; default 8)")

    raw_p = sub.add_parser("raw", help="send one explicit Moyoung command and capture FEE3 traffic")
    _add_radio_args(raw_p, listen=3)
    raw_p.add_argument("command_byte", type=hex_byte, help="command byte in hex, e.g. 61")
    raw_p.add_argument("payload", nargs="?", type=hex_payload, default=b"",
                       help="payload bytes as hex, e.g. 00 or '00 ff'")

    find_p = sub.add_parser("find-watch", help="send established Moyoung find-device command 0x61")
    _add_radio_args(find_p, listen=3)

    session_p = sub.add_parser("session", help="keep one BLE connection open for interactive X8 protocol work")
    session_p.add_argument("address", help="observed BLE peer address")
    session_p.add_argument("--adapter", default="auto")
    session_p.add_argument("--output", default="private/captures/" + str(time.time_ns()) + ".jsonl")
    session_p.add_argument("--discovery-timeout", type=bounded, default=10,
                           help="seconds per discovery attempt (default 10)")
    session_p.add_argument("--discovery-retries", type=int, default=3,
                           help="number of discovery attempts before giving up (default 3)")

    spo2_p = sub.add_parser("spo2", help="start/stop the established Moyoung blood-oxygen measurement command")
    _add_radio_args(spo2_p, listen=90)
    spo2_p.add_argument("action", choices=("start", "stop"))

    hr_p = sub.add_parser("heart-rate", help="start/stop manual heart-rate measurement (0x6d)")
    _add_radio_args(hr_p, listen=90)
    hr_p.add_argument("action", choices=("start", "stop"))

    bp_p = sub.add_parser("blood-pressure", help="start/stop manual blood-pressure measurement (0x69)")
    _add_radio_args(bp_p, listen=90)
    bp_p.add_argument("action", choices=("start", "stop"))

    query_p = sub.add_parser("query", help="query a documented low-risk watch setting")
    _add_radio_args(query_p, listen=3)
    query_p.add_argument("setting", choices=tuple(QUERY_COMMANDS))

    set_p = sub.add_parser("set", help="set a documented low-risk watch setting")
    _add_radio_args(set_p, listen=3)
    set_p.add_argument("setting", choices=tuple(SET_COMMANDS))
    set_p.add_argument("values", nargs="+", help="value(s); schedules use START_HH:MM END_HH:MM")

    notify_p = sub.add_parser("notify", help="send a screen notification (0x41)")
    _add_radio_args(notify_p, listen=3)
    notify_p.add_argument("title")
    notify_p.add_argument("--body", default="")
    notify_p.add_argument("--type", type=int, default=11, help="Moyoung notification type byte (default 11=other)")

    weather_p = sub.add_parser("weather", help="push today's weather (0x43)")
    _add_radio_args(weather_p, listen=3)
    weather_p.add_argument("--temp", type=int, required=True, help="signed Celsius integer")
    weather_p.add_argument("--condition", choices=("cloudy", "foggy", "overcast", "rainy", "snowy", "sunny", "wind", "haze"), default="sunny")
    weather_p.add_argument("--city", default="", help="first four characters are used")
    weather_p.add_argument("--lunar", default="", help="optional four-character festival/lunar field")

    time_p = sub.add_parser("sync-time", help="set watch local wall clock using Moyoung command 0x31")
    _add_radio_args(time_p, listen=3)

    args = parser.parse_args()
    log = None
    try:
        if args.command != "parse":
            args.adapter = resolve_adapter(args.adapter)
            print(f"Bluetooth adapter: {args.adapter}", file=sys.stderr)

        if args.command == "parse":
            decoder = Decoder()
            frames = decoder.feed(bytes.fromhex(args.hex))
            decoder.finish()
            for frame in frames:
                print(json.dumps({"command": frame.command, "payload": frame.payload.hex(), "raw": frame.raw.hex()}))
        else:
            log = Log(args.output)
            write_commands = {"device-info", "raw", "find-watch", "session", "spo2", "heart-rate", "blood-pressure", "query", "set", "notify", "weather", "sync-time"}
            allowed = {
                "device-info": "0xba/00",
                "find-watch": "0x61",
                "session": "interactive persistent FEE2/FEE3 session",
                "spo2": "0x6b/00-or-ff",
                "heart-rate": "0x6d/00-or-ff",
                "blood-pressure": "0x69/000000-or-ffffff",
                "query": "documented query opcode",
                "set": "documented setter opcode",
                "notify": "0x41/type+utf8",
                "weather": "0x43/today-weather",
                "sync-time": "0x31/local-wallclock-as-gmt+8",
            }.get(args.command)
            if args.command == "raw":
                allowed = f"0x{args.command_byte:02x}/{args.payload.hex()}"
            log.emit("session", command=args.command, adapter=args.adapter,
                     backend=getattr(args, "backend", "bleak"),
                     application_writes=args.command in write_commands,
                     allowed_command=allowed)
            if args.command == "scan" and args.backend == "bluez":
                scan_bluez(args, log)
            else:
                operations = {
                    "scan": lambda: scan(args, log),
                    "gatt": lambda: gatt(args, log),
                    "device-info": lambda: device_info(args, log),
                    "raw": lambda: raw_command(args, log),
                    "find-watch": lambda: find_watch(args, log),
                    "session": lambda: session(args, log),
                    "spo2": lambda: spo2(args, log),
                    "heart-rate": lambda: heart_rate(args, log),
                    "blood-pressure": lambda: blood_pressure(args, log),
                    "query": lambda: query_setting(args, log),
                    "set": lambda: set_setting(args, log),
                    "notify": lambda: notify_watch(args, log),
                    "weather": lambda: weather(args, log),
                    "sync-time": lambda: sync_time(args, log),
                }
                if args.command == "session":
                    asyncio.run(operations[args.command]())
                else:
                    operation_timeout = max(75, float(getattr(args, "listen", 0)) + 30)
                    asyncio.run(asyncio.wait_for(operations[args.command](), timeout=operation_timeout))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        if log:
            log.emit("error", error=str(exc))
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        if log:
            log.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
