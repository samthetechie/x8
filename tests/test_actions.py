import importlib.util
from pathlib import Path
import subprocess
import sys


MODULE_PATH = Path(__file__).parents[1] / "tools" / "x8-actions.py"
sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("x8_actions", MODULE_PATH)
actions = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = actions
SPEC.loader.exec_module(actions)


def capture_runner(calls):
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0)
    return run


def test_media_actions_dispatch_fixed_argv():
    expected = {
        "media_play_pause": ("/usr/bin/playerctl", "play-pause"),
        "media_previous": ("/usr/bin/playerctl", "previous"),
        "media_next": ("/usr/bin/playerctl", "next"),
    }
    for name, argv in expected.items():
        calls = []
        result = actions.dispatch_event(
            {"name": name, "solicited": False},
            actions.ActionsConfig(enabled=True),
            runner=capture_runner(calls),
            which=lambda _name: "/usr/bin/playerctl",
        )
        assert result == "executed"
        assert calls[0][0] == argv
        assert calls[0][1]["check"] is False


def test_volume_actions_dispatch_relative_steps():
    expected = {
        "volume_up": ("/usr/bin/wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"),
        "volume_down": ("/usr/bin/wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"),
    }
    for name, argv in expected.items():
        calls = []
        assert actions.dispatch_event(
            {"name": name, "solicited": False},
            actions.ActionsConfig(enabled=True),
            runner=capture_runner(calls),
            which=lambda _name: "/usr/bin/wpctl",
        ) == "executed"
        assert calls[0][0] == argv


def test_missing_desktop_tool_is_cleanly_ignored():
    assert actions.dispatch_event(
        {"name": "media_next", "solicited": False},
        actions.ActionsConfig(enabled=True),
        which=lambda _name: None,
    ) == "missing-executable"


def test_camera_action_is_disabled_by_default():
    assert actions.dispatch_event(
        {"name": "camera_shutter", "solicited": False},
        actions.ActionsConfig(enabled=True),
        which=lambda _name: "/should/not/run",
    ) == "camera-disabled"


def test_actions_and_camera_default_to_disabled(tmp_path):
    config = actions.load_actions_config(tmp_path / "missing.toml")
    assert config.enabled is False
    assert config.camera_shutter_command == ()
    assert config.find_phone_gesture_enabled is False
    assert config.find_phone_gesture_timeout == 15.0
    assert config.room_initial_state == "off"
    assert config.room_toggle_on_command == ()
    assert config.room_toggle_off_command == ()
    assert config.command_timeout == 15.0


def test_camera_argv_loads_from_existing_config(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[watch]\naddress = "ignored"\n\n'
        '[actions]\nenabled = true\n'
        'camera_shutter_command = ["/opt/camera-hook", "--capture"]\n'
        'find_phone_gesture_enabled = true\n'
        'find_phone_gesture_timeout = 1.5\n'
        'room_initial_state = "on"\n'
        'room_toggle_on_command = ["/opt/room-power", "on"]\n'
        'room_toggle_off_command = ["/opt/room-power", "off"]\n'
    )
    config = actions.load_actions_config(path)
    assert config.enabled is True
    assert config.camera_shutter_command == ("/opt/camera-hook", "--capture")
    assert config.find_phone_gesture_enabled is True
    assert config.find_phone_gesture_timeout == 1.5
    assert config.room_initial_state == "on"
    assert config.room_toggle_on_command == ("/opt/room-power", "on")
    assert config.room_toggle_off_command == ("/opt/room-power", "off")


def test_camera_action_uses_configured_argv_without_shell():
    calls = []
    config = actions.ActionsConfig(
        enabled=True, camera_shutter_command=("camera-hook", "--capture")
    )
    assert actions.dispatch_event(
        {"name": "camera_shutter", "solicited": False}, config,
        runner=capture_runner(calls), which=lambda _name: "/opt/bin/camera-hook",
    ) == "executed"
    assert calls[0][0] == ("/opt/bin/camera-hook", "--capture")
    assert "shell" not in calls[0][1]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def find_event(state):
    return {
        "name": "find_phone_toggle",
        "decoded": {"event": "find_phone_toggle", "state": state},
        "solicited": False,
    }


def gesture_dispatcher(*, initial="off", timeout=15.0):
    calls = []
    clock = Clock()
    config = actions.ActionsConfig(
        enabled=True,
        find_phone_gesture_enabled=True,
        find_phone_gesture_timeout=timeout,
        room_initial_state=initial,
        room_toggle_on_command=("room-power", "on"),
        room_toggle_off_command=("room-power", "off"),
    )
    dispatcher = actions.ActionDispatcher(
        config,
        runner=capture_runner(calls),
        which=lambda _name: "/opt/bin/room-power",
        clock=clock,
    )
    return dispatcher, clock, calls


def send_states(dispatcher, clock, states, step=0.1):
    results = []
    for state in states:
        results.append(dispatcher.dispatch(find_event(state)))
        clock.now += step
    return results


def test_010_triggers_exactly_one_toggle():
    dispatcher, clock, calls = gesture_dispatcher()
    assert send_states(dispatcher, clock, ("00", "ff", "00"), step=3.0)[-1] == "executed"
    assert [call[0] for call in calls] == [("/opt/bin/room-power", "on")]


def test_101_triggers_exactly_one_toggle():
    dispatcher, clock, calls = gesture_dispatcher()
    assert send_states(dispatcher, clock, ("ff", "00", "ff"), step=3.0)[-1] == "executed"
    assert [call[0] for call in calls] == [("/opt/bin/room-power", "on")]


def test_single_and_two_state_partial_sequences_do_nothing():
    dispatcher, clock, calls = gesture_dispatcher()
    assert send_states(dispatcher, clock, ("00", "ff")) == [
        "gesture-pending", "gesture-pending"
    ]
    assert calls == []


def test_expired_partial_sequence_does_nothing():
    dispatcher, clock, calls = gesture_dispatcher(timeout=15.0)
    dispatcher.dispatch(find_event("00"))
    clock.now = 3.0
    dispatcher.dispatch(find_event("ff"))
    clock.now = 18.01
    assert dispatcher.dispatch(find_event("00")) == "gesture-pending"
    assert calls == []


def test_duplicate_states_do_not_trigger():
    dispatcher, clock, calls = gesture_dispatcher()
    assert send_states(dispatcher, clock, ("00", "00", "00")) == [
        "gesture-pending", "gesture-pending", "gesture-pending"
    ]
    assert calls == []


def test_0101_fires_once_and_resets():
    dispatcher, clock, calls = gesture_dispatcher()
    send_states(dispatcher, clock, ("00", "ff", "00", "ff"))
    assert [call[0] for call in calls] == [("/opt/bin/room-power", "on")]


def test_stray_exit_state_cannot_complete_later():
    dispatcher, clock, calls = gesture_dispatcher()
    dispatcher.dispatch(find_event("00"))
    clock.now = 3.0
    assert dispatcher.dispatch({"name": "unknown", "solicited": False}) == "unmapped"
    dispatcher.dispatch(find_event("ff"))
    assert calls == []


def test_successive_gestures_toggle_laptop_owned_room_state():
    dispatcher, clock, calls = gesture_dispatcher(initial="off")
    send_states(dispatcher, clock, ("00", "ff", "00"))
    send_states(dispatcher, clock, ("ff", "00", "ff"))
    assert [call[0] for call in calls] == [
        ("/opt/bin/room-power", "on"),
        ("/opt/bin/room-power", "off"),
    ]
    assert all("shell" not in kwargs for _argv, kwargs in calls)


def test_failed_room_action_does_not_advance_logical_state():
    calls = []
    outcomes = iter((9, 0))
    clock = Clock()
    config = actions.ActionsConfig(
        enabled=True,
        find_phone_gesture_enabled=True,
        room_initial_state="off",
        room_toggle_on_command=("room-power", "on"),
        room_toggle_off_command=("room-power", "off"),
    )

    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, next(outcomes))

    dispatcher = actions.ActionDispatcher(
        config, runner=runner, which=lambda _name: "/opt/bin/room-power", clock=clock
    )
    send_states(dispatcher, clock, ("00", "ff", "00"))
    send_states(dispatcher, clock, ("ff", "00", "ff"))
    assert [call[0] for call in calls] == [
        ("/opt/bin/room-power", "on"),
        ("/opt/bin/room-power", "on"),
    ]


def test_unknown_find_phone_state_resets_recognizer():
    dispatcher, clock, calls = gesture_dispatcher()
    send_states(dispatcher, clock, ("00", "ff"))
    dispatcher.dispatch({
        "name": "unknown", "command_hex": "0x62", "payload": "01",
        "solicited": False,
    })
    dispatcher.dispatch(find_event("00"))
    assert calls == []


def test_action_layer_has_no_ble_dependency():
    source = MODULE_PATH.read_text()
    assert "bleak" not in source.lower()
    assert "FEE2" not in source
    assert "FEE3" not in source


def test_action_loop_retries_after_stream_failure():
    attempts = []
    sleeps = []
    dispatched = []

    def source(_socket):
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            raise ConnectionRefusedError("x8d restarting")
        yield {"name": "media_next", "solicited": False}

    actions.run_action_loop(
        actions.ActionsConfig(enabled=True, reconnect_delay=0.25),
        Path("/tmp/test-x8d.sock"),
        event_source=source,
        dispatcher=lambda event, _config: dispatched.append(event) or "executed",
        sleeper=sleeps.append,
        max_connections=2,
    )
    assert attempts == [1, 2]
    assert sleeps == [0.25]
    assert dispatched == [{"name": "media_next", "solicited": False}]
