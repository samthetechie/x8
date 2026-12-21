"""Offline parser for the documented Moyoung V2 envelope; no X8 validation.

Reference: https://gadgetbridge.org/internals/specifics/moyoung-protocol/
No checksum, command semantics or transport acknowledgement is inferred here.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import struct


@dataclass(frozen=True)
class Frame:
    command: int
    payload: bytes
    raw: bytes




def encode_time_sync_payload(now_dt=None):
    """Encode Moyoung command 0x31 time-sync payload.

    The watch clock is internally treated as GMT+8.  The protocol therefore
    takes the *local wall-clock fields*, reinterprets them as GMT+8, encodes
    that synthetic epoch as big-endian u32, and appends literal 0x08.  This
    matches Gadgetbridge's Moyoung implementation and independent standalone
    clients; it is deliberately not a normal Unix epoch + host UTC offset.
    """
    if now_dt is None:
        now_dt = datetime.now().astimezone()
    if now_dt.tzinfo is None or now_dt.utcoffset() is None:
        raise ValueError("time sync requires a timezone-aware datetime")
    wall = now_dt.replace(tzinfo=None)
    watch_tz = timezone(timedelta(hours=8))
    timestamp = int(wall.replace(tzinfo=watch_tz).timestamp())
    if not 0 <= timestamp <= 0xffffffff:
        raise ValueError("watch timestamp does not fit unsigned 32-bit field")
    return timestamp.to_bytes(4, "big") + b"\x08"


def encode_goal_set_payload(steps):
    """Encode CMD_SET_GOAL_STEP (0x16).

    Da Fit/Moyoung uses big-endian for the setter even though the matching
    0x26 query reply is little-endian.
    """
    steps = int(steps)
    if not 0 <= steps <= 0xffffffff:
        raise ValueError("step goal must fit unsigned 32-bit field")
    return steps.to_bytes(4, "big")


def encode_schedule_payload(start, end):
    """Encode start/end HH:MM pairs used by DND and quick-view schedules."""
    def hm(value):
        if isinstance(value, str):
            parts = value.split(":")
            if len(parts) != 2:
                raise ValueError("time must use HH:MM")
            hour, minute = map(int, parts)
        else:
            hour, minute = value
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("time must be within 00:00..23:59")
        return hour, minute
    sh, sm = hm(start)
    eh, em = hm(end)
    return bytes((sh, sm, eh, em))


def encode_weather_today_payload(temp, condition=5, city="", lunar=""):
    """Build command 0x43 today's-weather payload.

    Layout: pm25-present=0, condition id, signed Celsius byte, four UTF-16BE
    chars of lunar/festival text, four UTF-16BE chars of city.
    """
    if not -128 <= int(temp) <= 127:
        raise ValueError("temperature must fit a signed byte")
    if not 0 <= int(condition) <= 7:
        raise ValueError("condition must be 0..7")
    field4 = lambda text: (text or "")[:4].ljust(4).encode("utf-16-be")
    return bytes((0, int(condition), int(temp) & 0xff)) + field4(lunar) + field4(city)


def encode_notification_payload(title, body="", notification_type=11):
    """Build command 0x41 notification payload used by Moyoung watches."""
    if not 0 <= int(notification_type) <= 255:
        raise ValueError("notification type must fit one byte")
    text = str(title) if not body else f"{title}:{body}"
    return bytes((int(notification_type),)) + text.encode("utf-8")


def split_notification_payloads(title, body="", notification_type=11, *, max_frame_size=245):
    """Split an X8 notification into display-safe short-form 0x41 payloads.

    The physical X8/JIC4 displays complete frames up to 245 bytes.  Longer
    messages become independent notifications; each repeats ``title:`` because
    Moyoung watches parse the first colon as the title/body separator.
    """
    if not 0 <= int(notification_type) <= 255:
        raise ValueError("notification type must fit one byte")
    if not 6 <= int(max_frame_size) <= 245:
        raise ValueError("max_frame_size must be between 6 and the X8-safe 245-byte ceiling")

    title = str(title)
    body = str(body) if body else ""
    payload = encode_notification_payload(title, body, notification_type)

    # FE EA flags len cmd = 5 bytes; notification type consumes 1 payload byte.
    max_text_bytes = int(max_frame_size) - 6

    if len(payload) <= max_text_bytes + 1:
        return [payload]

    prefix = f"{title}:" if body else ""
    prefix_bytes = prefix.encode("utf-8")
    chunk_bytes = max_text_bytes - len(prefix_bytes)
    if chunk_bytes <= 0:
        raise ValueError("notification title leaves no room for split body text")

    text = body if body else title
    chunks = []
    start = 0
    while start < len(text):
        used = 0
        end = start
        while end < len(text):
            size = len(text[end].encode("utf-8"))
            if used + size > chunk_bytes:
                break
            used += size
            end += 1
        if end == start:
            raise ValueError("single UTF-8 character exceeds notification capacity")

        # Prefer a complete word, while retaining the whitespace byte-for-byte.
        if end < len(text):
            whitespace_end = next(
                (index + 1 for index in range(end - 1, start - 1, -1)
                 if text[index].isspace()),
                None,
            )
            if whitespace_end is not None:
                end = whitespace_end

        part = prefix + text[start:end]
        chunks.append(bytes((int(notification_type),)) + part.encode("utf-8"))
        start = end

    return chunks


def decode_known_response(command, payload):
    """Best-effort decoder for small, independently documented replies.

    Measurement byte value 0xff is treated as a protocol sentinel rather than
    a physiological value.  The exact semantic meaning can depend on context
    (for example stop acknowledgement vs. no completed reading), so callers
    get ``valid: False`` without an invented state label.
    """
    payload = bytes(payload)
    if command == 0x6D and payload:
        value = payload[0]
        if value == 0xff:
            return {"measurement": "heart_rate", "valid": False, "sentinel": "ff"}
        return {"heart_rate_bpm": value}
    if command == 0x6B and payload:
        value = payload[0]
        if value == 0xff:
            return {"measurement": "spo2", "valid": False, "sentinel": "ff"}
        return {"spo2_percent": value}
    if command == 0x69 and len(payload) >= 3:
        unknown, systolic, diastolic = payload[:3]
        if systolic == 0xff and diastolic == 0xff:
            return {"measurement": "blood_pressure", "valid": False,
                    "unknown": unknown, "sentinel": "ffff"}
        return {"unknown": unknown, "systolic": systolic, "diastolic": diastolic}
    if command == 0x26 and len(payload) >= 4:
        return {"goal_steps": int.from_bytes(payload[:4], "little")}
    if command in (0x27, 0x28, 0x29, 0x2A, 0x2B, 0x2D, 0x2E) and payload:
        names = {
            0x27: "time_system", 0x28: "quick_view", 0x29: "watch_face",
            0x2A: "metric_system", 0x2B: "language",
            0x2D: "sedentary_reminder", 0x2E: "device_version",
        }
        out = {names[command]: payload[0]}
        if command == 0x2B and len(payload) >= 5:
            out["language_support_mask"] = int.from_bytes(payload[1:5], "little")
        return out
    if command in (0x81, 0x82) and len(payload) >= 4:
        # Historical Moyoung code establishes two big-endian uint16 fields here,
        # but does not establish whether those values are minutes, HHMM, or
        # another packed representation. Preserve the values without inventing
        # semantics until the X8 answers a live query.
        key = "dnd" if command == 0x81 else "quick_view_time"
        return {key: {"start_raw": int.from_bytes(payload[:2], "big"),
                      "end_raw": int.from_bytes(payload[2:4], "big"),
                      "payload_hex": payload[:4].hex()}}
    if command == 0x83 and len(payload) >= 4:
        return {"move_period": {"period": payload[0], "steps": payload[1],
                                "start_hour": payload[2], "end_hour": payload[3]}}
    if command == 0x84 and len(payload) >= 2:
        count = int.from_bytes(payload[:2], "big")
        return {"supported_watch_faces_count": count,
                "data_hex": payload[2:].hex()}
    return None


def decode_watch_event(command, payload):
    """Decode only control events physically observed on the X8/JIC4 watch."""
    payload = bytes(payload)
    if command == 0x66 and payload == b"":
        return {"event": "camera_shutter"}
    if command == 0x53 and payload == b"\x0e\xff":
        return {"event": "camera_closed"}
    if command == 0x67 and len(payload) == 1:
        names = {
            0x06: "media_play_pause",
            0x01: "media_previous",
            0x02: "media_next",
            0x04: "volume_up",
            0x05: "volume_down",
        }
        name = names.get(payload[0])
        if name is not None:
            return {"event": name}
    if command == 0x62 and payload in (b"\x00", b"\xff"):
        return {"event": "find_phone_toggle", "state": payload.hex()}
    return None


def encode_dafit_frame(command, payload=b""):
    """Build a Moyoung/Da Fit V2 frame using short or extended length form.

    Short form:
        FE EA 10 LL CMD PAYLOAD...

    Extended form:
        FE EA (20 + length_hi) length_lo CMD PAYLOAD...

    The decoder already accepts the extended 13-bit length form up to 8191
    bytes, so encoding mirrors that representation.
    """
    payload = bytes(payload)
    size = len(payload) + 5
    if not 0 <= command <= 0xff:
        raise ValueError("command must fit in one byte")
    if size > 0x1fff:
        raise ValueError("Da Fit frame exceeds 8191 bytes")
    if size <= 0xff:
        return b"\xfe\xea\x10" + bytes((size, command)) + payload
    return b"\xfe\xea" + bytes((0x20 + ((size >> 8) & 0x1f),
                                  size & 0xff,
                                  command)) + payload


def encode_dafit_short(command, payload=b""):
    """Build only the short V2 frame form.

    Kept for compatibility with tests/forensics that explicitly want to
    assert the short representation. New transport code should use
    ``encode_dafit_frame``.
    """
    payload = bytes(payload)
    size = len(payload) + 5
    if size > 0xff:
        raise ValueError("short frame exceeds 255 bytes")
    return encode_dafit_frame(command, payload)


class DaFitDecoder:
    """Strict decoder for the two length forms emitted by Da Fit 22220."""

    def __init__(self, max_frame=8191):
        self.max_frame = max_frame
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        frames = []
        while self.buffer:
            prefix = self.buffer[:min(2, len(self.buffer))]
            if prefix != b"\xfe\xea"[:len(prefix)]:
                raise ValueError("expected fe ea header")
            if len(self.buffer) < 4:
                break
            high = self.buffer[2]
            if high == 0x10:
                size = self.buffer[3]
            elif 0x20 <= high <= 0x3f:
                size = ((high - 0x20) << 8) | self.buffer[3]
            else:
                raise ValueError("unsupported Da Fit length high byte")
            if not 5 <= size <= self.max_frame:
                raise ValueError("invalid or oversized frame length")
            if len(self.buffer) < size:
                break
            raw = bytes(self.buffer[:size])
            del self.buffer[:size]
            frames.append(Frame(raw[4], raw[5:], raw))
        return frames

    def finish(self):
        if self.buffer:
            raise ValueError(f"truncated stream: {len(self.buffer)} pending bytes")


def decode_device_info(frame):
    """Decode only the APK-established 0xBA/00 response fields."""
    if frame.command != 0xba:
        raise ValueError("not a 0xBA response")
    payload = frame.payload
    if len(payload) < 7 or payload[0] != 0:
        raise ValueError("not a complete 0xBA/00 device-info response")
    feature_bytes = payload[6:]
    feature = (feature_bytes[0] if len(feature_bytes) == 1 else
               int.from_bytes(feature_bytes[:2], "little"))
    return {
        "firmware_type_raw": payload[1:4].hex(),
        "firmware_type": payload[1:4].decode("ascii", errors="replace"),
        "platform": payload[4],
        "chip_id": payload[5],
        "feature_raw_le": feature_bytes.hex(),
        "feature": feature,
    }


class Decoder:
    """Strict stream decoder: handles split/coalesced frames, never resyncs silently.

    Supports the documented 0x20-biased high length byte subset, up to 8191
    bytes. Rejects other headers rather than guessing a protocol variant.
    Discard the decoder after malformed input. Call finish at end of stream.
    """

    def __init__(self, max_frame=8191):
        if not 5 <= max_frame <= 8191:
            raise ValueError("max_frame must be between 5 and 8191")
        self.max_frame = max_frame
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        frames = []
        while self.buffer:
            if self.buffer[:min(2, len(self.buffer))] != b"\xfe\xea"[:len(self.buffer[:2])]:
                raise ValueError("expected fe ea header")
            if len(self.buffer) < 4:
                break
            high = self.buffer[2]
            if not 0x20 <= high <= 0x3f:
                raise ValueError("unsupported length high byte")
            size = ((high - 0x20) << 8) | self.buffer[3]
            if not 5 <= size <= self.max_frame:
                raise ValueError("invalid or oversized frame length")
            if len(self.buffer) < size:
                break
            raw = bytes(self.buffer[:size])
            del self.buffer[:size]
            frames.append(Frame(raw[4], raw[5:], raw))
        return frames

    def finish(self):
        if self.buffer:
            raise ValueError(f"truncated stream: {len(self.buffer)} pending bytes")
