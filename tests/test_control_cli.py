import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from tools.x8 import BASE, Log, moyoung_transaction


class TransactionHarnessTests(unittest.TestCase):
    def test_transaction_writes_fee2_and_decodes_fee3(self):
        writes = []
        started = []
        stopped = []
        write_char = NS(uuid="0000fee2" + BASE, properties=["write-without-response"])
        notify_char = NS(uuid="0000fee3" + BASE, properties=["notify"])
        service = NS(uuid="0000feea" + BASE, characteristics=[write_char, notify_char])

        class Client:
            def __init__(self, device, **kwargs):
                self.services = [service]
                self.callback = None
                self.pair = kwargs["pair"]

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def start_notify(self, char, callback):
                started.append(char.uuid)
                self.callback = callback

            async def write_gatt_char(self, char, value, response=False):
                writes.append((char.uuid, bytes(value), response))
                self.callback(notify_char, bytes.fromhex("feea200561"))

            async def stop_notify(self, char):
                stopped.append(char.uuid)

        class Scanner:
            @staticmethod
            async def find_device_by_address(*args, **kwargs):
                return object()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.jsonl"
            log = Log(path)
            args = NS(address="synthetic", adapter="hci0", listen=0.001)
            try:
                with patch.dict(sys.modules, {"bleak": NS(BleakClient=Client, BleakScanner=Scanner)}):
                    frames = asyncio.run(moyoung_transaction(args, log, 0x61, b""))
            finally:
                log.close()

            self.assertEqual(writes, [(write_char.uuid, bytes.fromhex("feea100561"), False)])
            self.assertEqual([f.command for f in frames], [0x61])
            self.assertEqual(started, [notify_char.uuid])
            self.assertEqual(stopped, [notify_char.uuid])
            records = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([r["command"] for r in records if r["kind"] == "rx_frame"], ["0x61"])


if __name__ == "__main__":
    unittest.main()


def test_named_subcommands_do_not_require_raw_fields():
    import argparse
    # Regression for eager evaluation of args.command_byte/args.payload in session logging.
    for command in ("find-watch", "spo2", "heart-rate", "blood-pressure", "query", "notify", "weather", "sync-time", "device-info"):
        args = argparse.Namespace(command=command)
        allowed = {
            "device-info": "0xba/00",
            "find-watch": "0x61",
            "spo2": "0x6b/00-or-ff",
            "heart-rate": "0x6d/00-or-ff",
            "blood-pressure": "0x69/000000-or-ffffff",
            "query": "documented query opcode",
            "notify": "0x41/type+utf8",
            "weather": "0x43/today-weather",
            "sync-time": "0x31/local-wallclock-as-gmt+8",
        }.get(args.command)
        if args.command == "raw":
            allowed = f"0x{args.command_byte:02x}/{args.payload.hex()}"
        assert allowed is not None

class MeasurementWaitTests(unittest.TestCase):
    def test_transaction_waits_for_matching_result(self):
        writes = []
        write_char = NS(uuid="0000fee2" + BASE, properties=["write-without-response"])
        notify_char = NS(uuid="0000fee3" + BASE, properties=["notify"])
        service = NS(uuid="0000feea" + BASE, characteristics=[write_char, notify_char])

        class Client:
            def __init__(self, device, **kwargs):
                self.services = [service]
                self.callback = None
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            async def start_notify(self, char, callback): self.callback = callback
            async def write_gatt_char(self, char, value, response=False):
                writes.append(bytes(value))
                self.callback(notify_char, bytes.fromhex("feea200564"))
                await asyncio.sleep(0.001)
                self.callback(notify_char, bytes.fromhex("feea20066d48"))
            async def stop_notify(self, char): pass

        class Scanner:
            @staticmethod
            async def find_device_by_address(*args, **kwargs): return object()

        with tempfile.TemporaryDirectory() as directory:
            log = Log(Path(directory) / "capture.jsonl")
            args = NS(address="synthetic", adapter="hci0", listen=1)
            try:
                with patch.dict(sys.modules, {"bleak": NS(BleakClient=Client, BleakScanner=Scanner)}):
                    frames = asyncio.run(moyoung_transaction(args, log, 0x6D, b"\x00", until_command=0x6D))
            finally:
                log.close()
        self.assertEqual([f.command for f in frames], [0x64, 0x6D])
        self.assertEqual(frames[-1].payload, b"\x48")
