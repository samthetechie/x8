# X8 device identification and candidate specifications

Continuation: read this document and private device records (not distributed) before selecting
firmware or correlating captures. The BLE address and other unique personal identifiers
stay private. Device-reported compatibility strings may be shared when clearly
distinguished from an OEM or silicon identity. Supplied research below was provided on
**2026-10-31**; independent checks are explicitly marked. A changed status must retain
its previous basis and the stronger evidence that superseded it.

## Observed unit: user-reported facts

Source: Sam's physical-watch observations, supplied 2026-10-31; no raw photograph,
measurement or HCI capture has been independently inspected for these claims.

- The watch displays model **X8**. Exact build and three other displayed/bottom
  identifiers are retained in private device records (not distributed). Supplied Gadgetbridge discovery/
  connection screenshots establish the recorded address as this watch's Android BLE
  peer. Whether Classic calling uses the same address remains unresolved. Build
  transcription still needs photographic confirmation.
- Two circular charging contacts; circular optical assembly with three windows;
  silver ring labelled **HEART RATE SENSOR** and **HEALTH COMPANION**.
- Knurled crown/button, three speaker slots opposite it, and a small rear opening
  near the crown side. The opening's function is unidentified.
- Conventional strap lugs and quick-release spring bars.
- Gadgetbridge 0.95.1, reported build `97d03b7809 (dirty)`, connects when added as
  unsupported under **Mo Young / Da Fit**, profile **C20**. Battery state of charge
  and SpO₂ reception work; initiating a measurement makes the watch perform it.
- Connectivity later failed; restarting the **watch** immediately restored it.
  Request low power was already disabled. Enabling Auto reconnect did not restore
  the failed connection before restart.

These observations establish **some bidirectional Moyoung/C20 protocol compatibility**.
They do not establish full compatibility, measurement accuracy or hardware identity.
Reliable reconnection remains unresolved. Radio shutdown for power saving is only a
hypothesis; UI settings do not establish which commands were sent or accepted.

Additional direct runtime observations supplied 2026-11-01 establish standard Device
Information values for software revision (`0x2A28`), manufacturer/protocol (`0x2A29`),
and firmware revision (`0x2A26`). The watch reports firmware `MOY-JIC4-2.0.8`, hardware
`JLQFNIVC1.1`, and manufacturer `MOYOUNG-V2`. These strings aid protocol and firmware
compatibility research; they do not establish an OEM or silicon identity. The hardware
value is not recognized by the current app and does not select an OTA vendor; see
[firmware infrastructure](firmware-infrastructure.md).

## Photographic comparison and working product identity

Working identification: **generic X8 Da Fit calling watch**, also marketed as
**LAXASFIT X8**. This is a product-family lead, not a confirmed manufacturer or board.

Sam's supplied comparison to the [reseller listing](https://www.ebay.com/itm/147640013408)
and [rear photograph](https://i.ebayimg.com/images/g/uqgAAeSwxvlq06pF/s-l1600.webp)
finds a close match in the sensor ring/windows, contacts, slots, crown and case.
That strongly suggests shared exterior design; it does not establish identical
electronics or interchangeable firmware. The comparison remains **supplied**, because
the unit photograph was not available here. Independently checked 2026-10-31: listing
title/model says Da Fit X8 and its brand field says Da Fit. That seller field does
not identify the manufacturer. Full-resolution image retrieval was unsuccessful.

## Supplier claims: unverified on this unit

Source: [Shenzhen Risinno Gift product page](https://szrisinno.en.made-in-china.com/product/hfnUXBzchPVK/China-X8-Smartwatch-Dafit-IP68-Waterproof-Sports-Fitness-Heart-Rate-Monitor-Bluetooth-Call-Smart-Watch.html).
Supplied and page text independently checked 2026-10-31. Verification establishes
what the supplier advertises, **not** the components fitted to Sam's watch.

| Component | Advertised specification |
| --- | --- |
| Processor | JL7012 in detailed table; JL7012A in CPU attribute |
| Display / touch | 2.01-inch TFT, 240 × 296; full touchscreen |
| Accelerometer | DA267 |
| Optical sensor | VC-LC09A |
| Battery | 230 mAh, 3.8 V |
| Charging | Two-pin magnetic |
| Bluetooth | 5.3; table says BLE + Basic3.0; calling advertised |
| Strap | 22 mm |
| Case | Engineering plastic |
| Dimensions / weight | 45.7 × 39.0 × 11.5 mm; 21 g, excluding strap |
| Companion | Da Fit; package association supplied as `com.crrepa.band.dafit` |
| Water resistance | IP68 advertised; another attribute mentions IP67; untested |
| RAM / flash | Unresolved: ROM 64MB attribute vs SRAM 640KB / FLASH 128MB table |

Do not resolve ambiguous memory units or JL7012/JL7012A by assumption. These are
search leads for APK branches, not processor or architecture evidence.

Additional **supplied, not independently checked** leads:
[Shenzhen KY Technology / LAXASFIT](https://m.globalsources.com/Smart-watch/smart-watch-1222431430p.htm)
and [Shenzhen Kronus Technology](https://kronus.en.made-in-china.com/product/TQdpHZnlgOhm/China-New-Product-Dafit-APP-One-Time-Connection-Bluetooth-Call-Smart-Watch.html).
Repeated specifications may share marketing material; do not count them as independent
corroboration or conflate these company names with the FCC applicant.

## Candidate FCC filing: identity match unestablished

[FCC ID 2BDM8-X8](https://fccid.io/2BDM8-X8), applicant **Shenzhen KY Intelligent
Digital Co., Ltd.**, is a candidate. Mirror metadata independently checked
2026-10-31 records application/grant date **2024-04-07**. Sam reports no such FCC ID
visible in the unit photograph. The generic X8 model name alone cannot match the unit.

- [Internal photos, exhibit 7226535](https://fccid.io/2BDM8X8/Internal-Photos/Internal-Photos-7226535):
  mirror lists four pages; [alternate PDF](https://fcc.report/FCC-ID/2BDM8-X8/7226535.pdf).
- [External photos, exhibit 7226530](https://fccid.io/2BDM8-X8/External-Photos/External-Photos-7226530):
  mirror lists two pages.
- [Model-difference declaration, exhibit 7226529](https://fccid.io/2BDM8-X8/Letter/Declaration-Letter-of-Model-Difference-7226529.pdf):
  PDF text independently checked 2026-10-31. Dated 2024-03-30, it declares the listed
  aliases have the submitted PCB/circuit/internal structure in common, with colour
  and model-name differences. This applies to the filing's declared models, not all
  marketplace devices bearing those names; firmware interchangeability is not established.

The photo PDFs were **not visually inspected**: fcc.report returned HTTP 403 through
the web tool, a shell retrieval failed DNS, and the fccid.io internal-PDF route was
inaccessible. External-photo metadata is not visual evidence. No legible IC markings,
PCB identifiers or architecture findings were recovered, and no photo artifact was
successfully downloaded. This retrieval gap must not block APK analysis.

## Unresolved hardware questions

Actual SoC/vendor/architecture, board/project revision, memory sizes, sensors, display
geometry, battery rating, water resistance and FCC applicability remain unconfirmed.
The BLE peer address is observed; BLE control and Classic calling may still share or
differ in addresses. An OTA branch needs
runtime selection evidence plus device identity/capability responses; exterior
similarity, a supplier chip claim or a familiar model name cannot establish a match.
