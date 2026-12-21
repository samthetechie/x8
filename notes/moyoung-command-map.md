# Moyoung / X8 command map

Evidence levels in this table are deliberately conservative.

| Feature | Cmd | Payload / response | Status for X8 |
|---|---:|---|---|
| Find watch | `0x61` | TX empty | **X8 proven**: audible alert observed 2026-11-01 |
| Sync time | `0x31` | TX local wall clock reinterpreted as GMT+8, BE u32 + `08` | Cross-implementation agreement; not yet X8 tested |
| Manual blood pressure | `0x69` | TX `000000` start / `ffffff` stop; RX `{?,sys,dia}` | **Working on physical X8**: `x8ctl` has returned readings in ordinary use |
| Manual SpO2 | `0x6b` | TX `00` start / `ff` stop; RX `{percent}` | **Working on physical X8**: Gadgetbridge and `x8ctl` retrieval observed |
| Manual heart rate | `0x6d` | TX `00` start / `ff` stop; RX `{bpm}` | **Working on physical X8**: `x8ctl` has returned readings in ordinary use |
| Notification | `0x41` | TX `{type}+UTF-8 text`; type 11=other | Cross-implementation agreement; not yet X8 tested |
| Today's weather | `0x43` | `{pm25?,condition,temp,lunar[8],city[8]}` | Cross-implementation agreement; not yet X8 tested |
| Query goal steps | `0x26` | TX empty; RX u32 little-endian | Cross-implementation agreement |
| Query time format | `0x27` | TX empty; RX byte (`0`=12h, `1`=24h) | Cross-implementation agreement |
| Query active watch face | `0x29` | TX empty; RX face index byte | Cross-implementation agreement |
| Query units | `0x2a` | TX empty; RX byte (`0`=metric, `1`=imperial) | Cross-implementation agreement |
| Query language | `0x2b` | TX empty; RX language byte + supported-language mask | Cross-implementation agreement |
| Weather refresh request | `0x64` | RX empty, watch -> phone | **X8 observed** unsolicited, including after Find Watch |
| Device info | `0xba` | TX `00`; subtype-specific response | **X8 proven** |

## Sources used for interoperability facts

- Gadgetbridge / Da Fit reverse engineering (`DaFitConstants.java`, krzys-h/Gadgetbridge-MT863).
- `jphein/moyoung-watch`, especially `client/moyoung_client/commands.py` and `health.py`, a standalone Python implementation ported from Gadgetbridge's Moyoung coordinator.
- Live X8 observations in this project.

The physical watch reports firmware `MOY-JIC4-2.0.8`, hardware `JLQFNIVC1.1`, and manufacturer `MOYOUNG-V2`. These strings identify observed compatibility evidence, not an OEM or silicon identity. Command support must still be validated feature-by-feature on the device.

## Confirmed on the physical X8 (2026-11-01)

Observed live against the physical watch's BLE peer; its address is omitted from this public research note.

- `0x61` — Find Watch: audible watch alert confirmed.
- `0x29` query — reply payload `02`; current watch-face index 2.
- `0x27` query — reply payload `01`; current time-system value 1.
- `0x2A` query — reply payload `00`; current unit-system value 0.
- `0x2B` query — reply payload `0000001fff00000000`; language 0 plus support mask.
- `0x26` query — reply payload `10270000`; 10,000-step goal.
- `0x64` — unsolicited watch->phone event observed after every fresh connection; treated as weather retransmit/request, not an acknowledgement.
- `0x6D 00` — one manual HR start transmitted successfully, but no result appeared in that 30-second capture. This incomplete individual experiment was superseded by ordinary `x8ctl` heart-rate retrieval, shown in the existing capture and confirmed by the author. It is not evidence that the capability is unsupported.
- `0x69` and `0x6b` — `x8ctl` returns blood-pressure and SpO₂ readings during ordinary use; the existing capture shows both.

These are watch-reported values, not medically validated measurements.

Operational observation: the watch appears to stop advertising when its screen/power-save state goes idle. A persistent BLE session is preferable to reconnect-per-command testing.
