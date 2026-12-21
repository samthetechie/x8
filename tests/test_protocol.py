import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import unittest

from tools.protocol import (DaFitDecoder, Decoder, decode_device_info, decode_known_response,
                            encode_dafit_short, encode_notification_payload,
                            split_notification_payloads,
                            encode_time_sync_payload, encode_weather_today_payload)


class DecoderTests(unittest.TestCase):
    def test_fixtures_at_every_fragment_boundary(self):
        fixtures = json.loads(Path("fixtures/moyoung-v2.json").read_text())
        for row in fixtures["frames"]:
            raw = bytes.fromhex(row["hex"])
            for split in range(len(raw) + 1):
                with self.subTest(row=row, split=split):
                    decoder = Decoder()
                    frames = decoder.feed(raw[:split]) + decoder.feed(raw[split:])
                    decoder.finish()
                    self.assertEqual(len(frames), 1)
                    self.assertEqual(frames[0].command, row["command"])
                    self.assertEqual(frames[0].payload.hex(), row["payload"])
                    self.assertEqual(frames[0].raw, raw)

    def test_coalesced_and_unknown_command(self):
        decoder = Decoder()
        frames = decoder.feed(bytes.fromhex("feea2005fffeea200521"))
        self.assertEqual([f.command for f in frames], [255, 33])
        decoder.finish()

    def test_length_crosses_byte_boundary(self):
        raw = bytes.fromhex("feea2101aa") + bytes(252)
        decoder = Decoder()
        self.assertEqual(decoder.feed(raw)[0].payload, bytes(252))
        decoder.finish()

    def test_rejects_bad_headers_lengths_and_oversize(self):
        for raw in ("00", "fe00", "feea1f05", "feea2004", "feea4005", "feea2100"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                Decoder(max_frame=255).feed(bytes.fromhex(raw))

    def test_truncation(self):
        for raw in ("fe", "feea", "feea20", "feea200a31"):
            with self.subTest(raw=raw):
                decoder = Decoder()
                self.assertEqual(decoder.feed(bytes.fromhex(raw)), [])
                with self.assertRaises(ValueError):
                    decoder.finish()


class DaFitDeviceInfoTests(unittest.TestCase):
    def test_exact_query_frame(self):
        self.assertEqual(encode_dafit_short(0xba, b"\x00").hex(), "feea1006ba00")

    def test_device_info_response_and_fragmentation(self):
        raw = bytes.fromhex("feea100dba004a4c49062a3412")
        for split in range(len(raw) + 1):
            decoder = DaFitDecoder(max_frame=255)
            frames = decoder.feed(raw[:split]) + decoder.feed(raw[split:])
            decoder.finish()
            self.assertEqual(decode_device_info(frames[0]), {
                "firmware_type_raw": "4a4c49",
                "firmware_type": "JLI",
                "platform": 6,
                "chip_id": 42,
                "feature_raw_le": "3412",
                "feature": 0x1234,
            })

    def test_rejects_wrong_selector(self):
        decoder = DaFitDecoder()
        frame = decoder.feed(bytes.fromhex("feea100dba014a4c49062a3412"))[0]
        with self.assertRaises(ValueError):
            decode_device_info(frame)


class MoyoungControlEncodingTests(unittest.TestCase):
    def test_find_watch_frame(self):
        self.assertEqual(encode_dafit_short(0x61).hex(), "feea100561")

    def test_spo2_frames(self):
        self.assertEqual(encode_dafit_short(0x6b, b"\x00").hex(), "feea10066b00")
        self.assertEqual(encode_dafit_short(0x6b, b"\xff").hex(), "feea10066bff")

    def test_time_sync_known_capture(self):
        dt = datetime.fromtimestamp(0x5D989A94, tz=timezone(timedelta(hours=8)))
        payload = encode_time_sync_payload(dt)
        self.assertEqual(payload.hex(), "5d989a9408")
        self.assertEqual(encode_dafit_short(0x31, payload).hex(), "feea100a315d989a9408")

    def test_time_sync_reinterprets_local_wallclock_as_gmt_plus_8(self):
        dt = datetime(2026, 1, 1, 12, 34, 56, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        expected = int(datetime(2026, 1, 1, 12, 34, 56, tzinfo=timezone(timedelta(hours=8))).timestamp())
        self.assertEqual(encode_time_sync_payload(dt), expected.to_bytes(4, "big") + b"\x08")

    def test_measurement_frames_and_decoders(self):
        self.assertEqual(encode_dafit_short(0x6d, b"\x00").hex(), "feea10066d00")
        self.assertEqual(encode_dafit_short(0x69, b"\x00\x00\x00").hex(), "feea100869000000")
        self.assertEqual(decode_known_response(0x6d, b"\x48"), {"heart_rate_bpm": 72})
        self.assertEqual(decode_known_response(0x6b, b"\x62"), {"spo2_percent": 98})
        self.assertEqual(decode_known_response(0x69, bytes((0, 120, 80))),
                         {"unknown": 0, "systolic": 120, "diastolic": 80})

    def test_notification_and_weather_payloads(self):
        self.assertEqual(encode_notification_payload("Hello", "World").hex(),
                         (bytes([11]) + b"Hello:World").hex())
        payload = encode_weather_today_payload(23, 5, "TEST", "")
        self.assertEqual(payload[:3], bytes((0, 5, 23)))
        self.assertEqual(payload[-8:], "TEST".encode("utf-16-be"))

    def test_historical_known_good_weather_frame_exact_bytes(self):
        payload = encode_weather_today_payload(7, 2, "TEST", "")
        frame = encode_dafit_short(0x43, payload)
        self.assertEqual(
            frame.hex(),
            "feea10184300020700200020002000200054004500530054",
        )
        self.assertEqual(frame[2], 0x10)
        self.assertNotIn(frame[2], (0x21, 0x22, 0x23))

    def test_known_good_short_notification_is_unchanged(self):
        payloads = split_notification_payloads("Test", "hello")
        frames = [encode_dafit_short(0x41, payload) for payload in payloads]
        self.assertEqual([frame.hex() for frame in frames], [
            "feea1010410b546573743a68656c6c6f",
        ])

    def test_known_good_245_byte_notification_is_unchanged(self):
        body = (
            "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor "
            "incididunt ut labore lorem ipsum dolor sit ametsed do eiusmod tempor incididunt "
            "ut labore lorem ipsum dolor sit amet sed do eiusmod tempor incididunt ut la"
        )
        expected = bytes.fromhex(
            "feea10f5410b546573743a4c6f72656d20697073756d20646f6c6f722073697420"
            "616d65742c20636f6e73656374657475722061646970697363696e6720656c69742c"
            "2073656420646f20656975736d6f642074656d706f7220696e6369646964756e7420"
            "7574206c61626f7265206c6f72656d20697073756d20646f6c6f722073697420616d"
            "657473656420646f20656975736d6f642074656d706f7220696e6369646964756e7420"
            "7574206c61626f7265206c6f72656d20697073756d20646f6c6f722073697420616d"
            "65742073656420646f20656975736d6f642074656d706f7220696e6369646964756e"
            "74207574206c61"
        )
        frames = [encode_dafit_short(0x41, payload)
                  for payload in split_notification_payloads("Test", body)]
        self.assertEqual(frames, [expected])

    def test_long_notifications_use_safe_independent_short_frames(self):
        title = "Build"
        # 5-byte frame header + type + "Build:" + 234-byte body = 246 bytes.
        body = ("word " * 46) + "xxxx"
        payloads = split_notification_payloads(title, body)
        frames = [encode_dafit_short(0x41, payload) for payload in payloads]

        self.assertGreater(len(frames), 1)
        self.assertTrue(all(len(frame) <= 245 for frame in frames))
        self.assertTrue(all(frame[:3] == b"\xfe\xea\x10" for frame in frames))
        self.assertTrue(all(frame[2] not in (0x21, 0x22, 0x23) for frame in frames))

        prefix = f"{title}:"
        texts = [payload[1:].decode("utf-8") for payload in payloads]
        self.assertTrue(all(text.startswith(prefix) for text in texts))
        reconstructed = "".join(text[len(prefix):] for text in texts)
        self.assertEqual(reconstructed, body)
        self.assertTrue(all(text.endswith(" ") for text in texts[:-1]))
        with self.assertRaises(ValueError):
            split_notification_payloads(title, body, max_frame_size=246)

    def test_long_unicode_notification_preserves_utf8(self):
        title = "Unicode"
        body = ("Grüße 👋 世界 café " * 40).rstrip()
        payloads = split_notification_payloads(title, body)
        frames = [encode_dafit_short(0x41, payload) for payload in payloads]

        prefix = f"{title}:"
        texts = [payload[1:].decode("utf-8") for payload in payloads]
        self.assertEqual("".join(text[len(prefix):] for text in texts), body)
        self.assertTrue(all(len(frame) <= 245 and frame[2] == 0x10 for frame in frames))


if __name__ == "__main__":
    unittest.main()

class MoyoungSettingEncodingTests(unittest.TestCase):
    def test_goal_set_is_big_endian_while_query_is_little_endian(self):
        from tools.protocol import encode_goal_set_payload
        self.assertEqual(encode_goal_set_payload(10000), bytes.fromhex('00002710'))
        self.assertEqual(encode_dafit_short(0x16, encode_goal_set_payload(10000)).hex(),
                         'feea10091600002710')
        self.assertEqual(decode_known_response(0x26, bytes.fromhex('10270000')),
                         {'goal_steps': 10000})

    def test_schedule_payload(self):
        from tools.protocol import encode_schedule_payload
        self.assertEqual(encode_schedule_payload('22:30', '07:15'), bytes((22, 30, 7, 15)))
        with self.assertRaises(ValueError):
            encode_schedule_payload('25:00', '07:00')

    def test_extended_query_decoders(self):
        self.assertEqual(decode_known_response(0x28, b'\x01'), {'quick_view': 1})
        self.assertEqual(decode_known_response(0x2D, b'\x00'), {'sedentary_reminder': 0})
        self.assertEqual(decode_known_response(0x2E, b'\x02'), {'device_version': 2})
        self.assertEqual(
            decode_known_response(0x81, bytes.fromhex('052805a0')),
            {'dnd': {'start_raw': 1320, 'end_raw': 1440, 'payload_hex': '052805a0'}},
        )
        self.assertEqual(
            decode_known_response(0x83, bytes((30, 10, 9, 18))),
            {'move_period': {'period': 30, 'steps': 10, 'start_hour': 9, 'end_hour': 18}},
        )
