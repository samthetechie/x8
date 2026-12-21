from pathlib import Path
import os
import subprocess


INSTALLER = Path(__file__).parents[1] / "tools" / "install-local.sh"


def run_installer(tmp_path, mode, *, deployed=False, python_bin=None):
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    systemctl = fakebin / "systemctl"
    systemctl.write_text("#!/bin/sh\nexit 0\n")
    systemctl.chmod(0o755)
    home = tmp_path / "home"
    config = home / ".config" / "x8" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("# preserve-me\n[actions]\nenabled=true\n")
    env = os.environ.copy()
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               XDG_DATA_HOME=str(home / ".local/share"),
               XDG_RUNTIME_DIR=str(tmp_path / "runtime"),
               X8_BIN_DIR=str(home / ".local/bin"),
               PATH=f"{fakebin}:{env['PATH']}")
    if deployed:
        release = tmp_path / "release"
        (release / "tools").mkdir(parents=True)
        active = home / ".local/share/x8/current"
        active.parent.mkdir(parents=True)
        active.symlink_to(release)
    if python_bin is not None:
        env["X8_PYTHON"] = str(python_bin)
    subprocess.run(["/usr/bin/bash", str(INSTALLER), mode], env=env,
                   check=True, capture_output=True, text=True)
    return home, config


def test_actions_service_points_to_actions_and_preserves_config(tmp_path):
    home, config = run_installer(tmp_path, "--install-actions")
    unit = (home / ".config/systemd/user/x8-actions.service").read_text()
    assert "ExecStart=/usr/bin/python3" in unit
    assert "/tools/x8-actions.py" in unit
    assert "Wants=x8d.service" in unit and "After=x8d.service" in unit
    assert config.read_text() == "# preserve-me\n[actions]\nenabled=true\n"


def test_weather_service_points_to_weather(tmp_path):
    home, _config = run_installer(tmp_path, "--install-weather")
    unit = (home / ".config/systemd/user/x8-weather.service").read_text()
    assert "ExecStart=/usr/bin/python3" in unit
    assert "/tools/x8-weather.py" in unit


def test_service_uses_selected_python_interpreter(tmp_path):
    python = tmp_path / "isolated-python" / "bin" / "python3"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\nexit 0\n")
    python.chmod(0o755)
    home, _config = run_installer(
        tmp_path, "--install-actions", python_bin=python
    )
    unit = (home / ".config/systemd/user/x8-actions.service").read_text()
    assert f"ExecStart={python} " in unit


def test_service_preserves_virtualenv_python_symlink(tmp_path):
    base_python = tmp_path / "python3"
    base_python.write_text("#!/bin/sh\nexit 0\n")
    base_python.chmod(0o755)
    python = tmp_path / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.symlink_to(base_python)
    home, _config = run_installer(
        tmp_path, "--install-actions", python_bin=python
    )
    unit = (home / ".config/systemd/user/x8-actions.service").read_text()
    assert f"ExecStart={python} " in unit


def test_reinstall_uses_active_release_paths_when_deployment_exists(tmp_path):
    home, _config = run_installer(tmp_path, "--install-actions", deployed=True)
    unit = (home / ".config/systemd/user/x8-actions.service").read_text()
    assert f"{home}/.local/share/x8/current/tools/x8-actions.py" in unit
    assert (home / ".local/bin/x8ctl").is_symlink()
    assert (home / ".local/bin/x8ctl").readlink() == (
        home / ".local/share/x8/current/tools/x8ctl.py"
    )
