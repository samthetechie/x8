# Da Fit runtime evidence map

Static-analysis baseline: Da Fit `2.9.24-1-g4ae1f0a37a` (versionCode 22220),
2026-11-01. The BLE address and unique device identifiers remain in ignored
private device records (not distributed); device-reported compatibility strings are recorded in the
shareable device notes.
Decompiled names are provisional; byte offsets below are confirmed by the targeted
DEX projections retained under ignored `analysis/dafit-22220/`.

## Hardware-selection fields

Da Fit accepts the same tuple by two routes. In an advertisement it scans AD type
`0x16` (Service Data) for this payload:

```text
EA FE | firmware_type[3] | mcu_platform[1] | chip_id[1] | feature_le[1..]
```

`EA FE` is the little-endian `0xFEEA` service UUID. With two feature bytes, the mask is
`feature_lo | feature_hi << 8`. The parser's attempted zero removal does not assign the
returned string, so three firmware-type characters are retained exactly
(`c78.java:23-64,71-73`). The scan controller copies all four values into the band model
(`wl0.java:93-152`).

After connection, `queryDeviceInfo` sends command `0xBA`, payload `00`
(`com/crrepa/i/a.java:1147-1150`). Its `0xBA` response payload is:

```text
00 | firmware_type[3] | mcu_platform[1] | chip_id[1] | feature_le[1..]
```

The dispatcher routes command `0xBA` to `B0`; subcommand `00` is parsed into
`CRPDeviceInfo` (`cta.java:443-454,2814-2816`; `z4c.java:9-21`). Da Fit persists it as
`band_firmware_type`, `band_mcu_platform`, `band_mcu_chipid`, and `band_function`
(`BandInfoManager.java:17-38,59-87`). One-byte platform/chip values are widened from Java
`byte`; known platform constants are 1–8, so signedness is immaterial for those values.
At the default 20-byte capacity, the APK frame builder makes the exact query
`FE EA 10 06 BA 00` (`hdb.java:8-27`). `FEE2` is the command-write characteristic and
`FEE3` is the first notification characteristic (`w1b.java:33-41,115-128,151-153`).

| Da Fit property/decision | Static code evidence | Required runtime value | Known for this X8? | Evidence | Smallest observation needed |
| --- | --- | --- | --- | --- | --- |
| Firmware type | Advertisement bytes 2–4 after `EA FE`, or connected `0xBA/00` response bytes 1–3; stored as `band_firmware_type`. It gates whether connected device-info is queried and supplies a fallback family/type for feature configuration (`c78.java:45-60`; `z4c.java:13-21`; `f51.java:397-416`; `BaseBandModel.java:83-86`). | Exact three decoded bytes. | No. | Neither a raw advertisement nor `CRPDeviceInfo` result from this watch is retained. The displayed firmware contains a longer family token and is not this three-byte field by implication. | One complete `0xFEEA` service-data value, or one `0xBA` response. |
| MCU platform / OTA vendor | Advertisement byte 5 or connected response byte 4; stored as `band_mcu_platform`. Numeric predicates: Hs 2, Realtek 3, Goodix 4, Sifli 5, JieLi 6, Bluetrum 7, Hisilicon 8; configured string tokens can override/fix the predicate (`CustomizeBandModel.java:429-498,507-517,580-589`). OTA router order is Hs → Realtek → Sifli → JieLi/Bluetrum → Hisilicon → generic/Goodix (`eu9.java:12-30`). | One platform byte, plus configured-model context if a static token exists. | No. | Supplier JL7012/JL7012A is not runtime evidence. | Same advertisement/device-info tuple; this byte resolves the principal vendor branch when no model token overrides it. |
| Chip ID / sub-branch | Advertisement byte 6 or connected response byte 5; stored as `band_mcu_chipid` (`c78.java:52-63`; `z4c.java:16-21`; `BandInfoManager.java:33-35,62-63,82-84`). A confirmed consumer is Realtek 8773 selection when Realtek and chip ID ≥100 (`CustomizeBandModel.java:520-522`). | One chip byte, interpreted in the selected platform's context. | No. | No watch advertisement/device-info tuple retained. | Same advertisement/device-info tuple. |
| Feature bits / bonding and capabilities | Advertisement bytes 7 onward or connected response bytes 6 onward, little-endian; stored as `band_function`. Observed predicates include scan/code bond `0x0080`, application bond `0x0800`, lyric `0x1000`, music `0x2000`, GPS `0x4000`, calling `0x8000` (`b78.java:4-20`; `CustomizeBandModel.java:439-440,501-503,570-576,592-595`). | One- or two-byte feature mask; two bytes are expected for high bits. | No. | Gadgetbridge health interoperability and the watch's physical openings do not establish any Da Fit feature bit. | Same advertisement/device-info tuple. |
| Firmware metadata `version` | SDK launches a standard `0x2A28` read and proprietary `0x5A/01`. Each parser converts its version bytes using `new String`; one-shot `ymb` forwards the first result unchanged to the update GET (`zgb.java:71-107,110-119`; `cta.java:2432-2448`; `ymb.java:27-41`; `xe0.java:94-104`; `FirmwareUpgradePresenter.java:159-168`). | Exact first runtime callback string, including any padding. | Yes for the observed standard path. | The physical X8's `0x2A28` value was directly read and exactly matches the private build record. The authentic factory request using it and the observed BLE peer returned backend code `300012` / latest. A proprietary `0x5A/01` value has not separately been retained, but is no longer needed to interpret the completed standard-path lookup. | None for the completed lookup; retain both paths in a future protocol capture to test whether they differ. |

The four hardware fields are therefore runtime unknowns for this physical X8. In
particular, no evidence currently selects the JieLi OTA presenter.

The observed standard `0x2A26` value is retained privately. Da Fit does not map that
characteristic, and its literal/substrings are absent from the APK inventory; it does
not resolve any OTA branch. See [firmware service lineage](firmware-infrastructure.md).

## Reference initialization sequence

This is the official APK's control flow, with conditional paths made explicit:

1. Android reports GATT connected. The SDK waits 500 ms, then calls service discovery
   (`kcb.java:150-159`; `p6b.java:21-38,54-56`).
2. On successful discovery it builds the characteristic map. A usable primary service
   requires `FEE1`, `FEE2`, and `FEE3` under service `FEEA`
   (`w1b.java:28-86,155-161`; `kcb.java:243-253`).
3. It subscribes sequentially to the non-null notification candidates in this order:
   `FEE3`, `2A37`, `FEE7`, `FEE8`, `FEE1`, `4A02`, `FEE9`. Each successful descriptor
   write advances the list (`w1b.java:119-129`; `kcb.java:182-200`).
4. After subscriptions, the SDK registers a protocol-version callback and, after 300 ms,
   reads manufacturer name `0x2A29` while sending proprietary command `0x5A/00`
   (`kcb.java:260-265`; `zgb.java:48-50,94-101,125-130`; `v6b.java:32-34`).
5. The returned protocol string is parsed. Protocol V1 keeps defaults (ATT MTU 23,
   payload capacity 20) and immediately reports the initialized connection. Any other
   protocol requests MTU 512; `onMtuChanged` records the negotiated value and then reports
   the initialized connection (`cqb.java:18-43`; `q1b.java:69-72,94-97`;
   `kcb.java:203-230`). Thus MTU negotiation is conditional and follows protocol read.
6. At the app layer, if scan/model state already contains a firmware type, Da Fit skips
   `queryDeviceInfo`. Otherwise it starts a three-second fallback timer and sends
   `0xBA/00` to obtain firmware type, platform, chip ID, and feature mask. A valid result
   is persisted (`f51.java:397-416,512-520,618-629`). The timer falls through to the
   normal post-connect message sequence if no result arrives (`f51.java:145-155`).
7. Application bonding is conditional: feature bit `0x0080` selects scan/code bonding;
   otherwise `0x0800` selects ordinary application bonding. Completion continues the
   sequence (`f51.java:397-417,483-509`; `CustomizeBandModel.java:439-440,570-576`).
   In the projected source, a successful fresh device-info callback has no explicit
   non-bonding `else` path to `sendConnectMessage`; it also stops the three-second timer.
   This is either an assumption that one bonding predicate is true on that path or a
   decompilation/control-flow concern, not evidence that this X8 requires bonding
   (`f51.java:512-520,618-629`).
8. Normal post-connect messages are issued in source order: messaging configuration,
   messaging capability, current time, first-connect-only binding vibration, battery,
   conditional DFU-state query, and firmware-version query; background synchronization
   then starts (`f51.java:535-588`).
9. Firmware-version query reads standard `0x2A28` and also queues `0x5A/01`. Both paths
   decode version bytes directly as a Java string and feed a one-shot callback; whichever
   arrives first supplies the exact update-check value (`com/crrepa/i/a.java:1246-1250`;
   `zgb.java:82-84,104-119`; `v6b.java:28-30`; `cta.java:2432-2448`;
   `ymb.java:27-41`).

This model describes Da Fit's implementation, not a claim that every optional step is
required by the physical X8. Gadgetbridge's successful battery, SpO₂, and initiated
measurement establish real bidirectional Moyoung compatibility but do not resolve these
four Da Fit hardware fields or prove the C20 identity.
