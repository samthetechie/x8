import importlib.util
from pathlib import Path
import subprocess
import sys


MODULE_PATH = Path(__file__).parents[1] / "tools" / "x8-room-power.py"
SPEC = importlib.util.spec_from_file_location("x8_room_power", MODULE_PATH)
room_power = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = room_power
SPEC.loader.exec_module(room_power)


def test_on_off_invoke_both_scripts_in_order_with_same_state():
    config = room_power.RoomPowerConfig(
        rgb_bulbs_script="/automation/rgb_bulbs.py",
        shelly_script="/automation/shelly.py",
        python="/usr/bin/python3",
    )
    for state in ("on", "off"):
        calls = []

        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            return subprocess.CompletedProcess(argv, 0)

        assert room_power.run_room_power(state, config, runner=runner) == 0
        assert calls == [
            (("/usr/bin/python3", "/automation/rgb_bulbs.py", state), {"check": False}),
            (("/usr/bin/python3", "/automation/shelly.py", state), {"check": False}),
        ]
        assert all("shell" not in kwargs for _argv, kwargs in calls)


def test_first_script_failure_is_propagated_and_stops_sequence(capsys):
    config = room_power.RoomPowerConfig("/rgb.py", "/shelly.py")
    calls = []

    def runner(argv, **_kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 23)

    assert room_power.run_room_power("on", config, runner=runner) == 23
    assert calls == [("/usr/bin/python3", "/rgb.py", "on")]
    assert "rgb_bulbs failed with exit status 23" in capsys.readouterr().err


def test_second_script_failure_is_propagated(capsys):
    config = room_power.RoomPowerConfig("/rgb.py", "/shelly.py")
    returncodes = iter((0, 7))

    def runner(argv, **_kwargs):
        return subprocess.CompletedProcess(argv, next(returncodes))

    assert room_power.run_room_power("off", config, runner=runner) == 7
    assert "shelly failed with exit status 7" in capsys.readouterr().err


def test_room_power_config_uses_configured_script_paths(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[room_power]\n'
        'rgb_bulbs_script = "/actual/rgb_bulbs.py"\n'
        'shelly_script = "/actual/shelly.py"\n'
        'python = "/custom/python3"\n'
    )
    config = room_power.load_room_power_config(path)
    assert config == room_power.RoomPowerConfig(
        "/actual/rgb_bulbs.py", "/actual/shelly.py", "/custom/python3"
    )


def test_wrapper_contains_no_shell_execution():
    source = MODULE_PATH.read_text()
    assert "shell=True" not in source
