# Firmware service lineage and current APK behavior

Baseline: Da Fit `2.9.24-1-g4ae1f0a37a` / versionCode 22220. Historical
material is precedent, not evidence that this X8 accepts an nRF52 image or
DaFlasher bootloader.

## Historical CRREPA service

[DaFlasherFiles issue #7](https://github.com/atc1441/DaFlasherFiles/issues/7)
records the 2020-era request
`http://api2.crrepa.com/upgrade/factory?mac=...&version=MOY-...` and successful
responses containing `mcu`, `type`, `version`, identical `path`/`url`, `md5`,
localized logs, size, and a direct `/uploads/files/*.bin` URL. The discussion
reports that MAC was ignored on tested devices and describes Nordic packaging;
neither claim is transferred to the current backend or X8.

The comment claiming the filename stem was the file MD5 conflicts with later
response examples in the same issue: their URL stems and returned `md5` values
differ. Preserve the response MD5 as authoritative unless bytes are independently
hashed.

## Da Fit 22220

The current constants are HTTPS
`https://api.moyoung.com/v2/upgrade/factory` and `/beta`
(`APIVariable.java:5-9`). No `api2.crrepa.com`, `/uploads/files`,
`qcdn.moyoung.com`, `.ufw`, error code `300012`, or its English message occurs in
the retained DEX string inventory. One old `http://api.crrepa.com/` base remains,
but its sole recovered reference is `wn7.getApiStores(): qn7`, not the firmware
presenter (`string-analysis/method-refs.json:1941-1956`). It is not a legacy OTA
fallback.

The response bean retains both `path` and `url` plus the older metadata family
(`FirmwareVersionInfo.java:5-22`). In the current firmware path, only `getUrl()`
is consumed. The app passes that complete URL directly to its downloader, derives
the local suffix from the URL, and verifies the downloaded bytes against response
`md5`; it neither reads `path` nor constructs a firmware URL
(`FirmwareUpgradePresenter.java:94-105,151-156,171-193`). Thus `path` and `url`
were aliases historically, but are not client-side aliases now: `path` is an
unused compatibility field.

No separate firmware CDN base is hard-coded in the inspected path. The only
`api-cdn.moyoung.com` string is a watch-face pointer-list endpoint, and
`cdn.moyoung.com` strings are HTML/legal pages. They are not evidence of an OTA
CDN. A successful metadata response may still supply any host in its complete
`url`.

## Containers and controller routing

There is no global current firmware extension. The common downloader preserves
the server URL's suffix and hands the resulting file to the selected controller.
The generic/Nordic controller explicitly invokes Nordic `setZip` and defaults a
manually supplied name to `firmware.zip` (`zza.java:380-395,459-475`). The
JieLi controller hands an opaque `File` to its vendor engine without an extension
check (`JieliDfuController.java:28-34`). Equivalent router branches exist for Hs,
Realtek, Sifli and Hisilicon (`eu9.java:12-30`). The string inventory contains no
`.ufw`; its sole literal `.bin` suffix is `_jieli_rgb_707.bin`, unrelated to a
general firmware-download rule. Static evidence therefore supports branch-specific
containers, not “all current images are bin/ufw/zip.”

`FirmwareUpgradePresenter` maps every network failure, parse failure, nonzero
`code`, or returned family mismatch to the same `onLatestVersion` callback
(`FirmwareUpgradePresenter.java:43-69`). It contains no special mapping for
`300012`, and does not use `message`. The observed response establishes the
backend's meaning for that request; the client exposes only generic non-success.

The client sends the complete runtime version and, on success, checks only that
the middle hyphen-separated family component matches. It does not compare numeric
suffixes itself (`FirmwareUpgradePresenter.java:58-65,159-168`). Repeated server
answers after changing only the numeric suffix are suggestive, but cannot establish
the backend's indexing or eligibility algorithm.

## `JLQFNIVC1.1`

The physical watch returned this value from standard Device Information UUID
`0x2A26` (Firmware Revision String). The exact value, `JLQ`, and `JIC4` are absent
from the retained APK DEX inventory and targeted native-library string scan. `QFN`
and `IVC` have only unrelated generic native-symbol substring hits (`HFQFN` and a
Baidu `IVCommonMemCacheFactory` symbol), not model-table or OTA references. Da Fit's
characteristic map uses `0x2A24`, `0x2A28`, and `0x2A29`,
but does not map `0x2A26` (`w1b.java:56-65`). The app therefore treats this as an
unconsumed standard characteristic, not a recognized board/project or OTA selector.

This is separate from the explicit JieLi predicates: configured model token `JLI`
or runtime MCU platform byte `6` (`CustomizeBandModel.java:493-499`; `b78.java:13-20`).
The visual `JL` resemblance is not sufficient to infer JieLi or JL7012. The
`0xBA/00` runtime tuple remains the discriminating evidence.
