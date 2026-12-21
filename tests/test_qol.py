import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import x8
import x8d
import x8ctl


def test_default_config_roundtrip(tmp_path):
    path = tmp_path / "config.toml"
    x8d.ensure_default_config(path)
    cfg = x8d.load_config(path)
    assert cfg["watch"]["address"] == x8d.DEFAULT_ADDRESS
    assert cfg["watch"]["adapter"] == "auto"
    assert cfg["weather"]["condition"] == "cloudy"


def test_config_merge(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[watch]\naddress="AA:BB:CC:DD:EE:FF"\n[weather]\ncity="TEST"\n')
    cfg = x8d.load_config(path)
    assert cfg["watch"]["address"] == "AA:BB:CC:DD:EE:FF"
    assert cfg["watch"]["adapter"] == "auto"
    assert cfg["weather"]["city"] == "TEST"


def test_adapter_sort():
    assert sorted(["hci10", "hci2", "hci0"], key=x8._adapter_sort_key) == ["hci0", "hci2", "hci10"]


def test_measurement_sentinels():
    class Frame:
        def __init__(self, payload): self.payload = payload
    assert not x8d.X8Daemon._valid_measurement("heart-rate", Frame(b"\xff"))
    assert x8d.X8Daemon._valid_measurement("heart-rate", Frame(b"\x4b"))
    assert not x8d.X8Daemon._valid_measurement("spo2", Frame(b"\xff"))
    assert not x8d.X8Daemon._valid_measurement("blood-pressure", Frame(b"\x00\xff\xff"))
    assert x8d.X8Daemon._valid_measurement("blood-pressure", Frame(b"\x00\x7a\x4d"))


def test_human_measurement_format():
    assert x8ctl.format_decoded({"heart_rate_bpm": 75}) == "Heart rate: 75 bpm"
    assert x8ctl.format_decoded({"spo2_percent": 98}) == "SpO₂: 98%"
    assert x8ctl.format_decoded({"systolic": 122, "diastolic": 77}) == "Blood pressure: 122/77 mmHg"


def test_response_wait_fails_immediately_after_ble_disconnect():
    async def run():
        daemon = object.__new__(x8d.X8Daemon)
        daemon.waiters = []
        daemon.disconnect_event = asyncio.Event()

        async def send(_command, _payload):
            daemon.disconnect_event.set()
            return "tx"

        daemon.send = send
        try:
            await daemon.send_wait(0x26, timeout=30)
        except RuntimeError as exc:
            assert str(exc) == "watch disconnected while waiting for response 0x26"
        else:
            raise AssertionError("disconnected response wait unexpectedly succeeded")
        assert daemon.waiters == []

    asyncio.run(run())


def test_response_wait_returns_reply_when_connection_stays_up():
    async def run():
        daemon = object.__new__(x8d.X8Daemon)
        daemon.waiters = []
        daemon.disconnect_event = asyncio.Event()
        frame = {"command": 0x26, "payload": "10270000"}

        async def send(_command, _payload):
            daemon.waiters[0].future.set_result(frame)
            return "tx"

        daemon.send = send
        result = await daemon.send_wait(0x26, timeout=1)
        assert result == {"ok": True, "tx_hex": "tx", "frame": frame}
        assert daemon.waiters == []

    asyncio.run(run())


def test_daemon_emits_long_notification_as_independent_short_frames():
    async def run():
        writes = []

        class Client:
            async def write_gatt_char(self, _char, value, response=False):
                writes.append((bytes(value), response))

        daemon = object.__new__(x8d.X8Daemon)
        daemon.client = Client()
        daemon.write_char = object()
        daemon.write_response = False
        daemon.write_lock = asyncio.Lock()
        daemon.state = SimpleNamespace(adapter="hci-test")
        daemon.log = SimpleNamespace(emit=lambda *_args, **_kwargs: None)

        async def ensure_connected():
            return None

        daemon.ensure_connected = ensure_connected
        body = "one two three four five " * 30
        result = await daemon.execute({"cmd": "notify", "title": "Test", "body": body})

        frames = [frame for frame, _response in writes]
        assert result["parts"] == len(frames) > 1
        assert all(len(frame) <= 245 for frame in frames)
        assert all(frame[:3] == b"\xfe\xea\x10" and frame[4] == 0x41 for frame in frames)
        texts = [frame[6:].decode("utf-8") for frame in frames]
        assert all(text.startswith("Test:") for text in texts)
        assert "".join(text.removeprefix("Test:") for text in texts) == body

    asyncio.run(run())


def test_daemon_weather_handler_uses_one_historical_complete_write():
    async def run():
        writes = []

        class Client:
            async def write_gatt_char(self, char, value, response=False):
                writes.append((char, bytes(value), response))

        daemon = object.__new__(x8d.X8Daemon)
        daemon.client = Client()
        daemon.write_char = object()
        daemon.write_response = False
        daemon.write_lock = asyncio.Lock()
        daemon.state = SimpleNamespace(adapter="hci-test")
        daemon.log = SimpleNamespace(emit=lambda *_args, **_kwargs: None)
        daemon.cfg = {"weather": {"city": "LOC", "condition": "cloudy"}}

        async def ensure_connected():
            return None

        daemon.ensure_connected = ensure_connected
        reply = await daemon.execute({
            "cmd": "weather", "temp": 7, "condition": "overcast",
            "city": "TEST", "lunar": "",
        })

        expected = "feea10184300020700200020002000200054004500530054"
        assert reply == {"ok": True, "tx_hex": expected}
        assert len(writes) == 1
        assert writes[0][1].hex() == expected
        assert writes[0][1][2] == 0x10

    asyncio.run(run())
