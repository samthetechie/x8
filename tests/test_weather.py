import importlib.util
from pathlib import Path
import queue
import sys

import pytest


MODULE_PATH = Path(__file__).parents[1] / "tools" / "x8-weather.py"
sys.path.insert(0, str(MODULE_PATH.parent))
SPEC = importlib.util.spec_from_file_location("x8_weather", MODULE_PATH)
weather = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = weather
SPEC.loader.exec_module(weather)


def config(**changes):
    values = dict(enabled=True, latitude=12.34, longitude=56.78,
                  request_min_interval=300.0, update_interval=1800.0)
    values.update(changes)
    return weather.WeatherConfig(**values)


def test_config_loading_and_coordinate_validation(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("""[weather]
enabled=true
latitude=12.34
longitude=56.78
provider="open-meteo"
update_interval=1800
request_min_interval=300
timezone="auto"
label="TEST"
""")
    result = weather.load_weather_config(path)
    assert (result.latitude, result.longitude, result.label) == (12.34, 56.78, "TEST")
    path.write_text("[weather]\nenabled=true\nlatitude=91\nlongitude=19\n")
    with pytest.raises(ValueError, match="latitude"):
        weather.load_weather_config(path)


@pytest.mark.parametrize(("code", "expected"), [
    (0, "sunny"), (1, "sunny"), (2, "cloudy"), (3, "overcast"),
    (45, "foggy"), (48, "foggy"), (61, "rainy"), (82, "rainy"),
    (71, "snowy"), (86, "snowy"), (95, "rainy"), (99, "rainy"),
])
def test_wmo_mapping_uses_existing_moyoung_vocabulary(code, expected):
    assert weather.wmo_to_moyoung(code) == expected
    assert expected in weather.CONDITIONS


def test_parse_current_weather_and_temperature_rounding():
    reading = weather.parse_open_meteo(
        {"current": {"temperature_2m": -2.5, "weather_code": 45}}, "TEST"
    )
    assert reading == weather.WeatherReading(-3, "foggy", 45, "TEST")
    assert reading.daemon_request() == {
        "cmd": "weather", "temp": -3, "condition": "foggy", "city": "TEST"
    }
    assert weather.round_temperature(2.5) == 3


@pytest.mark.parametrize("payload", [{}, {"current": {}},
                                      {"current": {"temperature_2m": 4}}])
def test_malformed_response_is_rejected(payload):
    with pytest.raises(ValueError):
        weather.parse_open_meteo(payload, "LOC")


class Clock:
    now = 0.0
    def __call__(self):
        return self.now


def test_cache_reuse_and_minimum_fetch_interval():
    clock = Clock()
    fetches, pushes = [], []
    service = weather.WeatherService(
        config(), Path("/socket"), clock=clock,
        fetcher=lambda _cfg: fetches.append(clock.now) or weather.WeatherReading(8, "cloudy", 2, "LOC"),
        sender=lambda reading, _socket: pushes.append(reading),
    )
    service.refresh("startup")
    clock.now = 20
    service.refresh("watch-request")
    clock.now = 301
    service.refresh("periodic")
    assert fetches == [0.0, 301]
    assert len(pushes) == 3


def test_fetch_failure_keeps_service_alive_without_fabricating_data():
    pushes, fetches = [], []
    clock = Clock()
    def fail(_cfg):
        fetches.append(1)
        raise OSError("offline")
    service = weather.WeatherService(
        config(), Path("/socket"), clock=clock, fetcher=fail,
        sender=lambda reading, _socket: pushes.append(reading),
    )
    assert service.refresh("startup") is None
    clock.now = 10
    assert service.refresh("watch-request") is None
    assert len(fetches) == 1
    assert pushes == []


def test_refresh_event_recognition_and_repeated_requests_do_not_refetch():
    assert weather.is_weather_refresh({"name": "weather_refresh_request", "solicited": False})
    assert not weather.is_weather_refresh({"command": 0x64, "solicited": True})
    clock = Clock()
    fetches = []
    service = weather.WeatherService(
        config(), Path("/socket"), clock=clock,
        fetcher=lambda _cfg: fetches.append(1) or weather.WeatherReading(9, "sunny", 0, "LOC"),
        sender=lambda *_args: None,
    )
    for _ in range(4):
        service.refresh("watch-request")
        clock.now += 5
    assert len(fetches) == 1


def test_dry_run_never_sends(capsys):
    sends = []
    service = weather.WeatherService(
        config(), Path("/socket"),
        fetcher=lambda _cfg: weather.WeatherReading(12, "rainy", 63, "LOC"),
        sender=lambda *_args: sends.append(1),
    )
    service.refresh("manual", dry_run=True)
    assert sends == []
    assert '"condition": "rainy"' in capsys.readouterr().out


def test_weather_process_has_no_ble_access():
    source = MODULE_PATH.read_text()
    assert "bleak" not in source.lower()
    assert "FEE2" not in source and "FEE3" not in source


def test_event_stream_reconnects_and_queues_refresh_boundedly():
    attempts, sleeps = [], []
    def source(_socket):
        attempts.append(1)
        if len(attempts) == 1:
            raise OSError("x8d down")
        yield {"name": "weather_refresh_request", "solicited": False}
    output = queue.Queue(maxsize=1)
    weather.event_worker(Path("/socket"), output, 3.0, event_source=source,
                         sleeper=sleeps.append, max_connections=2)
    assert len(attempts) == 2
    assert sleeps == [3.0]
    assert output.get_nowait() == "watch-request"
