import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from tools.x8 import BASE, Log, gatt


class ReadBoundaryTests(unittest.TestCase):
    def test_only_readable_standard_characteristics_in_matching_service(self):
        reads = []
        chars = [NS(uuid="00002a19" + BASE, handle=1, properties=["read"], descriptors=[]),
                 NS(uuid="0000ffff" + BASE, handle=2, properties=["read", "write"], descriptors=[])]
        service = NS(uuid="0000180f" + BASE, handle=0, characteristics=chars)

        class Client:
            def __init__(self, device, **kwargs):
                assert kwargs["pair"] is False
                self.services = [service]

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def read_gatt_char(self, char):
                reads.append(char.uuid)
                return b"\x50"

        class Scanner:
            @staticmethod
            async def find_device_by_address(*args, **kwargs):
                return object()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "capture.jsonl"
            log = Log(path)
            args = NS(address="synthetic", adapter="hci0", read_standard=False)
            try:
                with patch.dict(sys.modules, {"bleak": NS(BleakClient=Client, BleakScanner=Scanner)}):
                    asyncio.run(gatt(args, log))
                    self.assertEqual(reads, [])
                    args.read_standard = True
                    asyncio.run(gatt(args, log))
                    self.assertEqual(reads, [chars[0].uuid])
                    service.uuid = "0000ffff" + BASE
                    asyncio.run(gatt(args, log))
                    self.assertEqual(len(reads), 1)
            finally:
                log.close()
            records = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([r["rx_hex"] for r in records if r["kind"] == "standard_read"], ["50"])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            original = path.read_text()
            rotated = Log(path)
            try:
                self.assertEqual(rotated.path, path.with_name("capture.jsonl.1"))
                self.assertEqual(rotated.path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.read_text(), original)
            finally:
                rotated.close()
