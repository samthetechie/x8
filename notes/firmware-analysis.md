# Da Fit 22220 firmware-update analysis

Static analysis date: 2026-10-31. The BLE address and unique device identifiers remain
in private device records (not distributed); public compatibility strings are documented in the
device notes without inferring an OEM or silicon identity.

## Artifact and tool evidence

The supplied APKM is a ZIP bundle containing `base.apk` plus 33 splits. Locally
measured APKM size is **180,591,144 bytes**, SHA-256
`85befe8dd64d0c7d67ba3ffd504ec8d50c19016433d64b6d62c1fbd3460adf6a`.
The base APK is **157,504,139 bytes**, SHA-256
`4aa538efa0bf2c46e0ba70b5ab4c2099f9a0a9235c09f660046f0ff285ae7a7b`.
All component sizes and hashes are retained in
`analysis/dafit-22220/fingerprint.json`.

Decoded manifests establish package `com.crrepa.band.dafit`, versionName
`2.9.24-1-g4ae1f0a37a`, versionCode **22220**, minSdk **23**, target/compile SDK
**36**, and supplied `arm64-v8a` and `armeabi-v7a` ABI splits. The original APKM
and all members are preserved unchanged.

REA 6.7.0 was connected, but both Android bridge attempts failed: first a Java
module-probe timeout and then bridge-start timeout/SIGKILL. Errors are retained in
`analysis/dafit-22220/rea-android-error.json` and `rea-package-error.json`. Focused
fallback exports used the installed REA JADX core JAR through a research-only DEX
class-definition projection; original string/method indices and code offsets were
retained, but projection bytes are not original or installable. Each projection has
`provenance.json`; exporter reports JADX version `dev`. Decompiled names and inferred
types remain provisional.

Signature evidence is detailed in [apk-signatures.md](apk-signatures.md). All 34
components expose the same certificate SHA-256
`37ae1ab5530819420ac6149d66ecb0167a81e1fd5bd9cd06c7fa175c9e11613c`.
The locally measured certificate SHA-1 is
`96c8782c245f54f566d4688d13687b45d8673b0f`.
V2/V3 signing-block records and certificate fields are structurally consistent,
but Android V2/V3 cryptographic verification was unavailable without `apksigner`.

## Update lookup

The normal and beta endpoints are hard-coded as:

- `https://api.moyoung.com/v2/upgrade/factory`
- `https://api.moyoung.com/v2/upgrade/beta`

Evidence: `analysis/dafit-22220/decompiled-projected/com/crrepa/ble/util/APIVariable.java:5-8`.
`FirmwareUpgradePresenter.checkFirmwareVersion` performs a GET with query fields
`version`, `mac`, and `app_version=1.0.2`; `mac` comes from the SDK's connected BLE
address (`analysis/dafit-22220/decompiled/com/crrepa/ble/trans/upgrade/presenter/FirmwareUpgradePresenter.java:159-169`).
The request supplies no application header map. The HTTP helper uses 10-second connect
and 15-second read timeouts
(`analysis/dafit-22220/decompiled-projected-3/com/android/mltcode/paycertificationapi/yza.java:129-134`),
while the GET builder appends map values directly
(`analysis/dafit-22220/decompiled-projected-2/com/android/mltcode/paycertificationapi/ocb.java:146-159`).

The physical X8's standard Device Information Software Revision (`0x2A28`) value was
subsequently observed directly and matches the private build record exactly. The authentic
normal lookup was sent with that value, the observed BLE peer address (colon-stripped),
and `app_version=1.0.2`. It returned `code=300012`, “Currently the latest version.”
Changing only the numeric suffix also returned that response; omitting version returned
`code=-2`, “version name error.” No more requests were made in the current reconciliation
pass. These observations establish responses, not the server's internal lookup key.

Da Fit also launches proprietary command `0x5A/01`; both paths feed a one-shot callback,
so the first decoded string wins in-app. Its result has not separately been captured.

`queryFrimwareVersion` requests selector 17 (mapped to `0x2A28`) and also queues command
`0x5A` payload `01` (`com/crrepa/i/a.java:1246-1250`; `zgb.java:44-45,82-84,104-119`;
`v6b.java:28-30`). The callback that reaches the update presenter is built directly as
`new String(characteristicBytes)`, with no trim, token extraction or numeric conversion.
The `0x5A/01` response parser likewise removes only its leading selector byte and calls
`new String(remainingBytes)` (`cta.java:2432-2448`). `ymb` accepts only the first result
and forwards it unchanged (`ymb.java:27-41`); that same string reaches
`checkFirmwareVersion` (`xe0.java:94-104`; `FirmwareUpgradePresenter.java:159-168`).

## Response, eligibility, and download validation

The response model contains `code`, `message`, `version`, `url`, `md5`, `size`,
`type`, `mcu`, localized logs, path/UI fields, and optional touch-panel binary fields
(`analysis/dafit-22220/decompiled/com/crrepa/ble/trans/upgrade/bean/FirmwareVersionInfo.java:5-90`). A
response is accepted only when `code == 0` and the middle hyphen-separated component
of returned and installed versions matches
(`analysis/dafit-22220/decompiled/com/crrepa/ble/trans/upgrade/presenter/FirmwareUpgradePresenter.java:50-69`;
`analysis/dafit-22220/decompiled/com/crrepa/ble/util/FirmwareVersionUtils.java:20-26`).
Server-side version comparison is therefore material; this client callback does not
independently compare numeric versions.

Network failure, malformed JSON, nonzero `code`, or family mismatch all invoke
`onLatestVersion`. Thus an app “latest” result cannot by itself prove that no update
exists (`analysis/dafit-22220/decompiled/com/crrepa/ble/trans/upgrade/presenter/FirmwareUpgradePresenter.java:43-69`). The download URL and MD5 come from the
response. Da Fit preserves the URL suffix, downloads the file, then requires matching
MD5 before reporting completion (`analysis/dafit-22220/decompiled/com/crrepa/ble/trans/upgrade/presenter/FirmwareUpgradePresenter.java:93-105,151-157`). No
firmware signature or public-key verification appears in this traced common path.
Vendor controller/native validation remains uninspected, so cryptographic validation
cannot be declared absent everywhere.

## Runtime hardware selection and OTA transport

The app does **not** select an OTA vendor from the product name. During scanning it
parses advertisement fields for firmware type, feature bits, MCU platform and chip ID,
then places them on the model
(`analysis/dafit-22220/decompiled-projected-6/com/android/mltcode/paycertificationapi/wl0.java:93-152`). If saved
firmware type is absent after connection, it queries `CRPDeviceInfo`, whose fields are
firmware type, MCU platform, chip ID and feature bits, and persists them
(`analysis/dafit-22220/decompiled-projected-6/com/android/mltcode/paycertificationapi/f51.java:397-417,512-520`;
`analysis/dafit-22220/decompiled-projected-6/com/crrepa/ble/conn/bean/CRPDeviceInfo.java:7-34`).

For configured models, platform tokens or numeric platform values identify branches:
JieLi `JLI`/6, Realtek `RTL`/3, Sifli `SFL`/5, Hs/HAN/2, Bluetrum `ZLX`/7,
Hisilicon `HIS`/8, and Goodix `GDX`/4 with MCU fallbacks
(`analysis/dafit-22220/decompiled-projected-5/com/crrepa/band/my/model/band/CustomizeBandModel.java:429-590`). The active UI router
then selects Hs, Realtek, Sifli, shared JieLi/Bluetrum, Hisilicon, or generic/Goodix
presenters in that order
(`analysis/dafit-22220/decompiled-projected-3/com/android/mltcode/paycertificationapi/eu9.java:12-30`).

The shared JieLi/Bluetrum presenter uses `JieliDfuController`, which downloads the
metadata-selected file and passes it to the file-transfer controller
(`analysis/dafit-22220/decompiled-projected-4/com/android/mltcode/paycertificationapi/wd5.java:24-35`;
`analysis/dafit-22220/decompiled-projected-3/com/crrepa/ble/ota/jieli/JieliDfuController.java:23-35`).
Other embedded controllers cover Realtek, Sifli, Hs, Hisilicon and Goodix/generic.
Their presence does not identify this watch. The supplier's JL7012 claim and bundled
`libjl_*` libraries remain leads only until the X8 advertisement/device-info values
select that branch.

## Availability status

| Question | Status |
| --- | --- |
| Firmware image found | **No**; the authentic request returned no image metadata |
| Exact hardware match established | **No** |
| Newer version established | **No**; current factory backend reported latest for the authentic request |
| Release notes or connectivity fix established | **No** |
| Applicable OTA vendor branch | **Unknown pending runtime platform/chip evidence** |

Literal searches found no exact device build or private identifiers. A short family
substring occurred only inside a long encoded-looking string and is not evidence of
a compiled-in project entry. No firmware was downloaded or flashed.

Historical/current endpoint, URL-field, container and CDN reconciliation is recorded in
[firmware infrastructure](firmware-infrastructure.md).
