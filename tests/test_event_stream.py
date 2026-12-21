import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace


TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import protocol
import x8ctl
import x8d


def make_daemon():
    daemon = object.__new__(x8d.X8Daemon)
    daemon.decoder = protocol.DaFitDecoder(max_frame=8191)
    daemon.log = SimpleNamespace(emit=lambda *_args, **_kwargs: None)
    daemon.state = SimpleNamespace(
        last_frames={}, cached_settings={}, measurements={}
    )
    daemon.waiters = []
    daemon.event_subscribers = set()
    daemon.stop_event = asyncio.Event()
    return daemon


def test_unknown_fee3_frame_reaches_subscriber_unchanged():
    daemon = make_daemon()
    queue = asyncio.Queue(maxsize=4)
    daemon.event_subscribers.add(queue)

    daemon._on_notification(None, bytes.fromhex("feea100699aa"))
    event = queue.get_nowait()

    assert event["direction"] == "RX"
    assert event["command"] == 0x99
    assert event["command_hex"] == "0x99"
    assert event["name"] == "unknown"
    assert event["payload"] == "aa"
    assert event["raw"] == "feea100699aa"
    assert event["solicited"] is False
    assert event["timestamp"]


def test_known_weather_refresh_metadata_is_retained():
    daemon = make_daemon()
    queue = asyncio.Queue(maxsize=4)
    daemon.event_subscribers.add(queue)

    daemon._on_notification(None, bytes.fromhex("feea100564"))
    event = queue.get_nowait()

    assert event["command_hex"] == "0x64"
    assert event["name"] == "weather_refresh_request"
    assert event["payload"] == ""


def emitted_event(raw):
    daemon = make_daemon()
    queue = asyncio.Queue(maxsize=1)
    daemon.event_subscribers.add(queue)
    daemon._on_notification(None, bytes.fromhex(raw))
    return queue.get_nowait()


def test_physically_mapped_watch_control_events():
    cases = {
        "feea200566": ("camera_shutter", {"event": "camera_shutter"}),
        "feea2007530eff": ("camera_closed", {"event": "camera_closed"}),
        "feea20066706": ("media_play_pause", {"event": "media_play_pause"}),
        "feea20066701": ("media_previous", {"event": "media_previous"}),
        "feea20066702": ("media_next", {"event": "media_next"}),
        "feea20066704": ("volume_up", {"event": "volume_up"}),
        "feea20066705": ("volume_down", {"event": "volume_down"}),
    }
    for raw, (name, decoded) in cases.items():
        event = emitted_event(raw)
        assert event["name"] == name
        assert event["decoded"] == decoded
        assert event["raw"] == raw


def test_find_phone_toggle_preserves_both_raw_states():
    for state in ("00", "ff"):
        event = emitted_event("feea200662" + state)
        assert event["name"] == "find_phone_toggle"
        assert event["decoded"] == {"event": "find_phone_toggle", "state": state}
        assert event["payload"] == state
        human = x8ctl.format_event(event)
        assert "name=find_phone_toggle" in human
        assert f'"state":"{state}"' in human


def test_mapped_opcode_with_unknown_payload_remains_observable_unknown():
    event = emitted_event("feea20066703")
    assert event["name"] == "unknown"
    assert "decoded" not in event
    assert event["command_hex"] == "0x67"
    assert event["payload"] == "03"
    assert event["raw"] == "feea20066703"


def test_existing_decoder_metadata_is_included():
    daemon = make_daemon()
    queue = asyncio.Queue(maxsize=4)
    daemon.event_subscribers.add(queue)

    daemon._on_notification(None, bytes.fromhex("feea10066d48"))
    event = queue.get_nowait()

    assert event["name"] == "heart_rate"
    assert event["decoded"] == {"heart_rate_bpm": 72}


def test_slow_subscriber_does_not_block_or_grow():
    daemon = make_daemon()
    slow = asyncio.Queue(maxsize=1)
    first = {"raw": "first"}
    slow.put_nowait(first)
    daemon.event_subscribers.add(slow)

    daemon._publish_event({"raw": "dropped"})

    assert slow.qsize() == 1
    assert slow.get_nowait() is first


def test_multiple_subscribers_receive_same_event():
    daemon = make_daemon()
    one = asyncio.Queue(maxsize=1)
    two = asyncio.Queue(maxsize=1)
    daemon.event_subscribers.update((one, two))
    event = {"raw": "feea100564"}

    daemon._publish_event(event)

    assert one.get_nowait() is event
    assert two.get_nowait() is event


def test_ipc_subscription_and_normal_ping_coexist():
    async def run():
        daemon = make_daemon()

        class Reader:
            def __init__(self, request):
                self.request = request
                self.eof = asyncio.Event()

            async def readline(self):
                request, self.request = self.request, b""
                return request

            async def read(self, _size):
                await self.eof.wait()
                return b""

        class Writer:
            def __init__(self):
                self.writes = []

            def write(self, data):
                self.writes.append(bytes(data))

            async def drain(self):
                await asyncio.sleep(0)

            def close(self):
                pass

            async def wait_closed(self):
                pass

        event_reader = Reader(b'{"cmd":"events"}\n')
        event_writer = Writer()
        event_task = asyncio.create_task(daemon.handle_client(event_reader, event_writer))
        while not daemon.event_subscribers:
            await asyncio.sleep(0)
        assert json.loads(event_writer.writes[0]) == {"ok": True, "subscribed": True}

        ping_writer = Writer()
        await daemon.handle_client(Reader(b'{"cmd":"ping"}\n'), ping_writer)
        assert json.loads(ping_writer.writes[0]) == {"ok": True, "pong": True}

        daemon._on_notification(None, bytes.fromhex("feea100699aa"))
        while len(event_writer.writes) < 2:
            await asyncio.sleep(0)
        record = json.loads(event_writer.writes[1])
        assert record["event"]["raw"] == "feea100699aa"

        event_reader.eof.set()
        await event_task
        assert not daemon.event_subscribers

    asyncio.run(run())


def test_human_event_format_contains_evidence_fields():
    text = x8ctl.format_event({
        "timestamp": "2026-11-01T07:50:12.123+00:00",
        "command_hex": "0x99",
        "name": "unknown",
        "payload": "aa",
        "raw": "feea100699aa",
        "solicited": False,
    })
    assert "RX" in text
    assert "cmd=0x99" in text
    assert "name=unknown" in text
    assert "source=unsolicited" in text
    assert "payload=aa" in text
    assert "raw=feea100699aa" in text
