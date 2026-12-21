# X8 / Da Fit investigation

Updated 2026-11-06. The first milestone is now materially complete for static work:
the Da Fit APKM is fingerprinted, the firmware lookup and runtime OTA router are traced,
partial Moyoung/C20 interoperability is observed, and the discovery CLI remains
runnable. Firmware availability for this exact unit is still unresolved.

## Continuation and evidence boundaries

This public record summarizes the investigation and its evidence boundaries. Private
device identifiers, raw captures, APK files, and extracted analysis outputs are not
distributed. Device-reported compatibility strings are retained in the device and
command notes without inferring OEM or silicon identity.

Evidence classes used here: **W-R** user-reported physical-watch observation;
**A** supplied APK-derived static evidence; **G** upstream documentation. Decompiled
names/types are provisional. No application execution, firmware flashing, factory reset,
bootloader change, or undocumented radio write occurred.

## Device and observed compatibility

The unit is reported as an X8 Da Fit calling watch. Physical details, photographic
comparison, supplier claims, and the candidate FCC filing are separated with source and
status in [device specifications](notes/device-specifications.md). Supplier JL7012/JL7012A,
display, sensor and battery claims remain unverified for this unit; exterior similarity
does not establish identical electronics or interchangeable firmware.

**W-R:** Gadgetbridge 0.95.1, build label `97d03b7809 (dirty)`, was configured with the
unsupported Mo Young / Da Fit C20 profile. Battery and SpO₂ reception work, and an
outbound measurement request makes the watch measure. This establishes some
bidirectional Moyoung/C20 protocol compatibility, not full compatibility. A later
connection failure recovered immediately after restarting the watch. Auto reconnect did
not restore it before restart; Request low power was already disabled. Radio power-down,
Android battery management and a missing keepalive remain hypotheses, not findings.

**W-R:** The existing `x8ctl` capture shows heart-rate, blood-pressure and SpO₂ results
from ordinary use, and the author confirms all three have worked throughout use. A
separate 30-second heart-rate capture without a result records one incomplete attempt;
it does not contradict the established capability. These are watch-reported values,
not medically validated measurements.

**W-R:** Supplied Gadgetbridge discovery/connection screenshots establish the address
recorded privately as the physical X8's Android BLE peer address. Its
relationship to the Bluetooth Classic calling interface remains unknown; no further
experiment is needed merely to establish the BLE peer address.

## Supplied Da Fit artifact

The original Da Fit APKM and its base plus 33 splits were preserved privately; the
third-party vendor package is not included in this repository. Local measurements establish:

- APKM: 180,591,144 bytes; SHA-256
  `85befe8dd64d0c7d67ba3ffd504ec8d50c19016433d64b6d62c1fbd3460adf6a`.
- Base APK: 157,504,139 bytes; SHA-256
  `4aa538efa0bf2c46e0ba70b5ab4c2099f9a0a9235c09f660046f0ff285ae7a7b`.
- Actual manifest: `com.crrepa.band.dafit`, versionName
  `2.9.24-1-g4ae1f0a37a`, versionCode 22220, minSdk 23, target/compile SDK 36.
- ABI splits: `arm64-v8a` and `armeabi-v7a`. Host architecture is irrelevant to
  preserving Android static-analysis inputs.

Every component contains the same signer certificate fingerprint, SHA-256
`37ae1ab5530819420ac6149d66ecb0167a81e1fd5bd9cd06c7fa175c9e11613c`.
All 34 components completed policy-dependent V1 checks; V2/V3 certificate fields are structurally
consistent but cryptographic V2/V3 verification was unavailable. See
[acquisition](notes/acquisition.json) and [signature evidence](notes/apk-signatures.md).

REA 6.7.0 was connected and aligned. Full-artifact Android/JADX inspections timed out
while indexing the unusually large base APK. Focused fallback exports therefore used
the installed REA JADX core JAR and research-only DEX class-definition projections; a
58-class AI Voice projection was subsequently inspected successfully through REA. Exact
errors, evidence IDs, and projection provenance are retained under ignored
`analysis/dafit-22220/`; no app code was run.

## Firmware-update findings

**A:** Da Fit's normal and beta metadata endpoints are
`https://api.moyoung.com/v2/upgrade/factory` and `/v2/upgrade/beta`. The normal check is
a GET with `version`, Android-connected BLE `mac`, and fixed `app_version=1.0.2`; this
call supplies no application header map. The response contains version, URL, MD5, size,
MCU/type, release-log and optional touch-panel fields.

The client accepts `code == 0` only when the middle hyphen-separated firmware-family
component matches. It does not independently compare numeric versions in that callback.
Network/parse/server/family failures all become `onLatestVersion`, so the UI's “latest”
state cannot alone prove no update exists. Downloads are validated with response-provided
MD5. No public-key/signature check appears in the common traced path; vendor-native
validation remains uninspected.

The physical X8's standard `0x2A28` value was subsequently observed exactly and the
authentic normal metadata lookup was performed with that value, the observed BLE peer
address (colon-stripped), and `app_version=1.0.2`. It returned backend code `300012`,
message “Currently the latest version.” Changing only the numeric suffix produced the
same result; omitting version produced `-2`, “version name error.” No further requests
were made. This establishes the current response for the authentic request, not the
server's internal keying algorithm or a permanent absence of future releases. Therefore:

| Firmware question | Status |
| --- | --- |
| Image found | No |
| Exact hardware match | Not established |
| Newer version | Not established |
| Release notes/connectivity fix | Not established |
| Official newer update returned by the current factory lookup | No; backend reported latest for the authentic request |

Da Fit chooses the OTA vendor from runtime evidence, not the X8 name. It parses firmware
type, feature bits, MCU platform and chip ID from advertising and can query the same
device-info fields after connection. The active router supports Hs, Realtek, Sifli,
JieLi/Bluetrum, Hisilicon and generic/Goodix branches. The supplier's JL7012 claim and
bundled `libjl_*` libraries do not select the JieLi path. Exact code references and
branch values are in [firmware analysis](notes/firmware-analysis.md) and the new
[runtime evidence map](notes/runtime-evidence-map.md).

## Connection reliability findings

**A:** Da Fit's SDK subscribes sequentially to its required/optional characteristics,
then queries manufacturer/protocol identity. It defaults to ATT MTU 23, has a five-second
GATT-operation watchdog, and distinguishes physical connection from a usable initialized
session. No periodic keepalive was found in the inspected paths.

The app layer adds a 30-second connect timeout, closes stale GATT, and schedules reconnect
after six seconds. Depending on feature bits it may perform application bonding; its
normal post-connect sequence sends time and queries messaging capability, battery, DFU
state and firmware version. These are concrete Da Fit behaviours, not proven differences
from Gadgetbridge. They suggest capture checkpoints rather than a root cause.

Current Gadgetbridge source at reported commit `97d03b7809` remained inaccessible; the
dirty build label also prevents exact source-to-binary correspondence. Consequently no
claim is made that Gadgetbridge omits Da Fit's subscription, bond, MTU or retry sequence.
See [connection analysis](notes/connection-analysis.md) and
[comparison limits](notes/gadgetbridge-comparison.md).

## Protocol and prototype status

The APK frame builder emits `fe ea`, total length, command and payload. At default
20-byte capacity its third byte is `0x10`; at larger capacities it uses the `0x20`-biased
length form. The original upstream-oriented decoder remains restricted to the documented
`0x20` subset; the new narrow Da Fit decoder accepts both APK-established forms for the
device-info transaction. APK-derived firmware and DFU-type queries use command `0x5a` with payloads
`01` and `02 00 00`; these synthetic frames were not transmitted.

The CLI performs bounded active LE discovery and optional GATT enumeration/standard reads.
Its sole proprietary operation is an explicit read-only `device-info` command: subscribe
to `FEE3`, write exact frame `FE EA 10 06 BA 00` to `FEE2`, await a bounded response,
and log/decode only APK-established tuple fields. An address miss means no connection was
attempted. Offline tests pass, but radio access was unavailable inside this sandbox.
Raw capture files, Bluetooth addresses, and unique identifiers remain in private
research records and are excluded from this candidate.

## AI Voice finding

**A:** The watch's AI Voice feature is implemented as a phone-assisted online
pipeline, not an on-watch language model. Command `0xBB` carries watch-recorded audio
chunks to Da Fit. The app writes and decodes an Opus/PCM recording, submits it to one
of its configured speech-recognition providers, submits the recognized question to a
configured chat provider, and returns UTF-8 transcript/answer chunks to the watch.
Watch play/pause events control Da Fit's Android-side TTS player. Exact physical-X8
frames and audio routing have not yet been captured. See the packet/state-machine and
privacy details in [AI Voice implementation](notes/ai-voice.md).

## AI Voice next observation

Capture one harmless AI Voice exchange in Android's Bluetooth HCI log: open the feature,
record a short phrase, stop, and wait for one response. This would confirm the physical
X8's complete `0xBB` frames, audio chunk cadence, recording-type value, and response-audio
routing without experimenting with unknown commands.
