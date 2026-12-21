
# X8 — Linux Smartwatch Controller

![Linux](https://img.shields.io/badge/platform-Linux-blue)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Bluetooth](https://img.shields.io/badge/Bluetooth-LE-blue)
![Release](https://img.shields.io/badge/release-v0.1.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)

A native Linux companion for the X8 smartwatch, built by reverse-engineering the Moyoung / Da Fit Bluetooth Low Energy protocol.

Receive desktop notifications and weather updates on your wrist, control music and system volume, read watch measurements and connect watch events to your own local automation.

No proprietary companion app required for normal operation.

<p align="center">
  <img src="assets/x8-deploy-pass.jpg"
       alt="X8 displaying DEPLOY PASS for revision a681e73"
       width="30%">
  &nbsp;&nbsp;
  <img src="assets/x8-ci-notify.png"
       alt="Matching Linux desktop notification: DEPLOY PASS for revision a681e73, services healthy"
       width="58%">
</p>

<p align="center">
  The X8 reports a successful deployment of the software that connects it to Linux. Both displays show revision <code>a681e73</code>.
</p>

<p align="center">
  <img src="assets/x8-gui.png"
       alt="Zenity interface for controlling the connected X8 smartwatch"
       width="40%">
</p>

<p align="center">
  The Zenity desktop controller.
</p>

[Engineering article](https://samthetechie.org/engineering/x8-smartwatch/) ·
[Protocol documentation](notes/moyoung-command-map.md) ·
[Research findings](FINDINGS.md)

## Features

| Capability | Description |
| --- | --- |
| Persistent BLE connection | Background daemon with automatic reconnection |
| Device control | Battery, settings, time synchronisation and Find Watch |
| Notifications | Forward ordinary Linux desktop notifications |
| Weather | Current temperature and conditions from Open-Meteo |
| Measurements | Retrieve watch-reported heart rate, SpO₂ and blood pressure |
| Media control | Play, pause, skip tracks and adjust system volume |
| Custom actions | Map watch events and deliberate gestures to local commands |
| Desktop interface | Command-line tools and a lightweight Zenity GUI |

## Compatibility

Developed and tested with a generic X8 Da Fit calling smartwatch on Debian 13 with Linux/BlueZ.

| Device information | Tested unit |
| --- | --- |
| Model | X8 |
| Firmware | `MOY-JIC4-2.0.8` |
| Hardware | `JLQFNIVC1.1` |
| Manufacturer | `MOYOUNG-V2` |
| Protocol | Moyoung / Da Fit BLE |

Other X8-branded watches may use different hardware or firmware. Compatibility with other Moyoung devices has not been established.

## Installation

Requirements: Linux, BlueZ, Python 3.11+ and Bleak 3.0.2.

On Debian:

```bash
sudo apt install git python3-venv bluez

git clone https://github.com/samthetechie/x8.git
cd x8

python3 -m venv --system-site-packages \
  "$HOME/.local/share/x8/venv"

"$HOME/.local/share/x8/venv/bin/python" \
  -m pip install -r requirements.txt

X8_PYTHON="$HOME/.local/share/x8/venv/bin/python" \
  ./tools/install-local.sh --enable-service
```

The installer creates local command links, a desktop launcher, configuration and a systemd user service. Existing configuration is preserved.

### Quick start

Edit `~/.config/x8/config.toml` and set `watch.address` to your watch's BLE address.

```bash
x8ctl doctor
x8ctl daemon start
x8ctl status
```

![Connected watch status](assets/x8-status.png)

The daemon maintains the Bluetooth connection independently of CLI and GUI sessions.

## Usage

### Device control

```bash
x8ctl status
x8ctl find-watch
x8ctl sync-time
x8ctl query goal
x8ctl set goal 10000
```

### Notifications

```bash
x8ctl notify "Build finished" \
  --body "The local job completed"
```

### Watch measurements

```bash
x8ctl heart-rate start
x8ctl spo2 start
x8ctl blood-pressure start --timeout 90
```

### Live events

```bash
x8ctl events
```

![Watch measurements and decoded events](assets/x8ctl-events.png)

Watch events can be mapped to Linux commands without modifying the BLE protocol implementation.

Run `x8ctl --help` for the complete command reference.

## Optional integrations

### Desktop notifications

Forward notifications from the freedesktop D-Bus interface to the watch.

```bash
sudo apt install python3-dbus python3-gi

X8_PYTHON="$HOME/.local/share/x8/venv/bin/python" \
  ./tools/install-local.sh --enable-notify-bridge
```

Application filtering is configurable. X8-generated notifications are excluded to prevent forwarding loops.

<p align="center">
  <img src="assets/x8-test-pass.jpg"
       alt="X8 displaying the CI test-pass notification for revision a681e73"
       width="25%">
  &nbsp;&nbsp;
  <img src="assets/x8-blueman.jpg"
       alt="X8 displaying a Blueman Bluetooth mouse connection notification"
       width="25%">
</p>

<p align="center">
  A genuine test-pass deployment notification, followed by an ordinary Blueman device notification forwarded from the Linux desktop.
</p>

### Media and custom actions

Control MPRIS-compatible media players and PipeWire system volume using the watch.

```bash
sudo apt install playerctl wireplumber

X8_PYTHON="$HOME/.local/share/x8/venv/bin/python" \
  ./tools/install-local.sh --enable-actions
```

Additional actions can be configured for camera-shutter events and deliberate Find Phone gestures.

For example, the camera control can lock a Linux desktop, while an alternating Find Phone gesture can invoke existing lighting and smart-plug controllers.

These bindings are optional and require explicit configuration.

### Weather

```bash
X8_PYTHON="$HOME/.local/share/x8/venv/bin/python" \
  ./tools/install-local.sh --enable-weather
```

Set your coordinates in the configuration file. Current conditions are retrieved from Open-Meteo without an API key.

### Graphical controller

```bash
sudo apt install zenity
x8-gui
```

The graphical controller uses the same CLI and daemon as the other clients.

## Architecture

One persistent daemon owns the BLE connection. Local clients communicate through a Unix socket rather than establishing independent Bluetooth sessions.

![X8 Linux control architecture](assets/diagrams/x8-linux-control-stack.svg)

The protocol uses the Moyoung FEEA service, with commands written to FEE2 and responses and events received through FEE3.

The direct-BLE research utility `tools/x8.py` should not be used concurrently with the daemon.

## Configuration

Configuration is stored in:

`~/.config/x8/config.toml`

See the [example configuration](tools/config.toml.example) for available settings, including:

- Bluetooth address and reconnection behaviour
- Notification filtering
- Weather location and refresh interval
- Media and volume actions
- Custom command bindings
- Gesture recognition

Custom commands are configured as argument arrays and executed without a shell.

## Engineering documentation

The project includes original reverse-engineering research, protocol observations and experimental records.

| Document | Contents |
| --- | --- |
| [Engineering article](https://samthetechie.org/engineering/x8-smartwatch/) | Reverse-engineering investigation and implementation |
| [Research findings](FINDINGS.md) | Investigation summary |
| [Device specifications](notes/device-specifications.md) | Hardware identity and specifications |
| [Moyoung command map](notes/moyoung-command-map.md) | Commands, frames and observed behaviour |
| [Runtime evidence](notes/runtime-evidence-map.md) | Vendor application analysis |
| [Connection analysis](notes/connection-analysis.md) | BLE connection behaviour |
| [Gadgetbridge comparison](notes/gadgetbridge-comparison.md) | C20 interoperability research |
| [Firmware analysis](notes/firmware-analysis.md) | Firmware and update mechanisms |
| [AI Voice analysis](notes/ai-voice.md) | Vendor voice-assistant investigation |

## Development

Install the test dependencies, then run the deterministic suite:

```bash
python3 -m pip install -r requirements-ci.txt
python3 -m pytest -q tests
```

Tests do not require a physical watch.

## Limitations

- Compatibility is established for the tested X8 unit, not every watch sold under that name.
- Health measurements are watch-reported values, not medically validated readings.
- Some settings and unsolicited events remain unverified or unmapped.
- Watch sleep and advertising behaviour can delay reconnection.
- Commands are not automatically replayed following a disconnect.
- Weather supports current conditions only.
- Firmware flashing and general watchface uploading are unsupported.

## License

[MIT](LICENSE) — Samuel Carlisle.

Third-party software and referenced research retain their respective licences.
