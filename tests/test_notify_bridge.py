import importlib.util
from pathlib import Path
import sys


MODULE_PATH = Path(__file__).parents[1] / "tools" / "x8-notify-bridge.py"
sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("x8_notify_bridge", MODULE_PATH)
bridge_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bridge_module
SPEC.loader.exec_module(bridge_module)


def test_normal_notification_mapping():
    mapped = bridge_module.map_notification("Telegram", "Sam", "New message")
    assert mapped == bridge_module.WatchNotification(
        source="Telegram", title="Telegram", body="Sam\nNew message"
    )


def test_missing_application_uses_summary_as_title():
    mapped = bridge_module.map_notification("", "Download complete", "report.pdf")
    assert mapped == bridge_module.WatchNotification(
        source="Desktop", title="Download complete", body="report.pdf"
    )


def test_summary_only_is_retained():
    mapped = bridge_module.map_notification("", "Battery fully charged", "")
    assert mapped == bridge_module.WatchNotification(
        source="Desktop", title="Battery fully charged", body=""
    )


def test_markup_is_sanitized_and_irrelevant_fields_are_not_mapped():
    mapped = bridge_module.map_notification(
        "Firefox", "<b>Page &amp; alert</b>", "Line 1<br>Line 2",
        {"image-path": "/private/icon.png"},
    )
    assert mapped.title == "Firefox"
    assert mapped.body == "Page & alert\nLine 1\nLine 2"
    assert "icon" not in mapped.body


def test_allowlist_denylist_and_loop_prevention():
    config = bridge_module.BridgeConfig(
        allowlist=("Tele*", "Firefox"), denylist=("*Beta",)
    )
    assert bridge_module.filter_reason("Telegram", config) is None
    assert bridge_module.filter_reason("Telegram Beta", config) == "denylist"
    assert bridge_module.filter_reason("Signal", config) == "not-allowlisted"
    assert bridge_module.filter_reason("X8 Notification Bridge", config) == "loop-prevention"
    assert bridge_module.filter_reason("x8ctl", config) == "loop-prevention"


def test_forwarding_failure_is_contained():
    def unavailable(_request, _socket, _timeout):
        raise ConnectionRefusedError("x8d unavailable")

    bridge = bridge_module.NotificationBridge(
        bridge_module.BridgeConfig(), forwarder=unavailable
    )
    assert bridge.process("Signal", "Alice", "Hello") == "failed"


def test_long_message_is_forwarded_once_without_local_splitting():
    requests = []

    def capture(request, _socket, _timeout):
        requests.append(request)
        return {"ok": True, "parts": 3}

    long_body = "Unicode ☃ " * 200
    bridge = bridge_module.NotificationBridge(
        bridge_module.BridgeConfig(), forwarder=capture
    )
    assert bridge.process("Firefox", "Long alert", long_body) == "forwarded"
    assert requests == [{
        "cmd": "notify", "title": "Firefox",
        "body": "Long alert\n" + long_body.strip(), "type": 11,
    }]
    source = MODULE_PATH.read_text()
    assert "split_notification_payloads" not in source
    assert "245" not in source
    assert "FE EA" not in source


def test_busy_bridge_drops_instead_of_queueing():
    bridge = bridge_module.NotificationBridge(bridge_module.BridgeConfig())
    bridge._busy = True
    assert bridge.submit("Firefox", "Title", "Body") is False


def test_become_monitor_uses_private_connection_and_narrow_rule():
    class FakeBus:
        def __init__(self):
            self.filter = None
            self.call = None

        def add_message_filter(self, callback):
            self.filter = callback

        def call_blocking(self, *args):
            self.call = args

    fake_bus = FakeBus()

    class FakeDBus:
        @staticmethod
        def SessionBus(*, private):
            assert private is True
            return fake_bus

    message_filter = lambda _bus, _message: None
    result = bridge_module.open_monitor_connection(FakeDBus, message_filter)

    assert result is fake_bus
    assert fake_bus.filter is message_filter
    assert fake_bus.call == (
        "org.freedesktop.DBus",
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus.Monitoring",
        "BecomeMonitor",
        "asu",
        ([
            "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
        ], 0),
    )


def test_become_monitor_rejection_is_identified_and_connection_closed():
    class RejectedBus:
        closed = False

        def add_message_filter(self, _callback):
            pass

        def call_blocking(self, *_args):
            raise PermissionError("monitor denied")

        def close(self):
            self.closed = True

    rejected = RejectedBus()

    class FakeDBus:
        @staticmethod
        def SessionBus(*, private):
            assert private is True
            return rejected

    try:
        bridge_module.open_monitor_connection(FakeDBus, lambda *_args: None)
    except RuntimeError as exc:
        assert "rejected" in str(exc)
        assert "BecomeMonitor" in str(exc)
    else:
        raise AssertionError("monitor rejection was not reported")
    assert rejected.closed is True


def test_bridge_config_uses_existing_config_file(tmp_path):
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        """[watch]
address = "ignored here"

[notification_bridge]
allowlist = ["Telegram", "Fire*"]
denylist = ["*Beta"]
forward_timeout = 2.5
"""
    )
    config = bridge_module.load_bridge_config(config_path)
    assert config.allowlist == ("Telegram", "Fire*")
    assert config.denylist == ("*Beta",)
    assert config.forward_timeout == 2.5
