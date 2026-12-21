# Short Android HCI capture procedure

Use the personally owned, authorized phone. A bugreport can contain contacts,
notification text, addresses, tokens and unrelated traffic. Retain originals under
ignored `private/captures/`; share only reviewed, redacted extracts.

1. Record phone/Android build, installed Da Fit version, watch's About screen and
   UTC start time privately. Avoid other Bluetooth devices and incoming notifications.
2. Enable Developer options → Bluetooth HCI snoop log. Some Android builds require
   Bluetooth off/on or a reboot before logging starts; record what was necessary.
3. Start a short baseline capture before opening Da Fit. Open it, connect the watch,
   wait for initialization, and note timestamps. Initialization may set time or query
   several capabilities automatically; do not label all packets as the later UI action.
4. Open only the device information/battery screen and record the displayed values.
   Wait ten seconds. If a reversible experiment is later authorized and its command
   is understood, record one isolated find-watch action, then wait again. Do not open
   upgrade/flash/reset workflows for this milestone.
5. Disconnect normally and generate an Android bugreport (Developer options → Take
   bug report, or `adb -s PHONE_SERIAL bugreport private/captures/bugreport.zip`).
   `PHONE_SERIAL` is a placeholder. Turn HCI snoop logging off afterward.
6. Locate Bluetooth snoop data within the report. Availability and paths vary by OEM;
   do not assume `/sdcard/btsnoop_hci.log` exists. If missing, report the phone build
   and inspect the report's Bluetooth diagnostics before attempting privileged access.
7. Hash and retain the original report/log privately. In Wireshark distinguish LE
   connection/address events, ATT service discovery, writes and notifications from
   BR/EDR HFP/A2DP/SCO events. Map handles to discovered UUIDs before assigning commands.
   Record exact TX/RX values, connection direction, handles, timestamps and disconnects.
8. Export only the selected transaction to a separate working copy. Replace addresses,
   local names, serials and notification payloads with consistent labels; inspect byte
   payloads as well as visible text. Never assume deleting a display column redacts a capture.

For an offline check, repeat identity/battery with Internet disabled but Bluetooth
enabled, keeping all other conditions comparable. This demonstrates that transaction's
offline behavior only; it cannot prove that the app never transmits data later.

REA currently advertises capture inspection tools, but its packet-field provider reports
missing `REA_TSHARK_COMMAND`. Inspect its live prerequisites and schemas before use;
do not invent TShark fields or infer a packet from an empty/unsupported result.

## Focused Gadgetbridge failure experiment

Use Gadgetbridge **0.95.1, `97d03b7809 (dirty)`, C20 profile** as the fixed baseline.
Retain the reported settings: Request low power disabled, Auto reconnect enabled.
Keep Da Fit inactive and avoid changing phone Bluetooth, pairing, preferences or
other variables during the primary run. Use the HCI-log setup/export steps above,
with Gadgetbridge as the app under test. An ordinary watch restart is the sole
planned recovery action; do not factory-reset, remove bonds or update firmware.

1. **Working:** record UTC time, battery display and one SpO₂ request/result. Record
   whether the connection was already established when logging started, plus the peer
   BLE address and address type shown by the HCI capture/Gadgetbridge diagnostics. The
   peer address itself is already established by supplied Gadgetbridge screenshots;
   retain it here only to correlate packets and determine address type. Keep the phone's
   screen/app state stable and note when it changes.
2. **Failure:** wait for the naturally recurring failure; do not force unknown writes.
   Record elapsed time, last successful action, watch responsiveness and Gadgetbridge
   state. Do not restart the watch yet.
3. **Reconnect:** record one timestamped normal Gadgetbridge reconnect attempt, then
   allow a fixed 30-second observation window. Preserve Gadgetbridge diagnostic logs
   and controller/HCI status, not just the UI's “disconnected” label.
4. **Watch restart:** record its exact time, restart the watch normally without changing
   phone state, then record successful connection, battery and one SpO₂ action again.
5. Export the short HCI capture/bugreport and Gadgetbridge logs privately using the
   existing procedure. Record missing capture intervals, especially around restart.

To answer **whether advertising continues while failed**, a second observer can
record a 15-second window immediately before the phone reconnect attempt and another
after watch restart. Run on Debian with normal D-Bus access, using new filenames:

```sh
.venv-bluez/bin/python tools/x8.py scan --backend bluez --seconds 15 \
  --output private/captures/failed-scan.jsonl
.venv-bluez/bin/python tools/x8.py scan --backend bluez --seconds 15 \
  --output private/captures/recovered-scan.jsonl
```

These commands are **active LE discovery**, with scan requests but no connection
attempts. They are not passive sniffing. Existing CLI code has no strictly passive
scan mode; for a strictly passive test use an independently configured passive BLE
sniffer. HCI logging itself observes the phone's actions; it does not prove the phone
was scanning or that the watch was advertising during an unobserved interval.
The BlueZ fallback merges property updates with cached fields: a cached name/address
or generic property event alone is insufficient evidence of a fresh advertisement.
Correlate new advertising reports/raw captures and watch identity, not just a cached row.
A negative 15-second window does not establish radio shutdown. Advertising may be
directed, intermittent, use another address, or be absent while a link persists.

In the **primary run**, leave all connection attempts to the phone. If it is necessary
to test Linux independently, reproduce the failure in a separate run, stop phone
auto-reconnection, record that intervention, and use the existing Bleak backend:

```sh
.venv/bin/python tools/x8.py gatt OBSERVED_BLE_ADDRESS \
  --output private/captures/failed-gatt.jsonl
```

The address is a placeholder for the independently observed LE address. This is an
**active connection/service-discovery probe** and can perturb or recover the state;
do not interleave it unnoticed with the primary phone experiment. It performs no
proprietary writes. Bleak installation and host D-Bus access are prerequisites still
unavailable in the investigation sandbox. A pre-scan miss causes the CLI to skip
connection; that is not evidence that a connection attempt failed.

For each phase record these separately:

| Layer | Required observation | Interpretation limit |
| --- | --- | --- |
| Advertising | Fresh LE report, address/type, name and complete manufacturer/service bytes, UTC | Preserve bytes needed to recover Da Fit's firmware-type/platform/chip fields; identical names or cached properties do not establish identity or fresh advertising. |
| Connection | LE connection-complete status, handle and subsequent disconnect reason | Advertising alone does not prove connection acceptance. |
| GATT | Service discovery result and ATT errors/timeouts | Link establishment does not prove a usable application session. |
| Notifications | CCCD writes/results and subsequent characteristic notifications | No notifications without verified subscription does not establish watch failure. |
| Application | Exact last successful TX/RX, initialization/measurement bytes, timing | UI values may be cached; do not assign command semantics from timing alone. |

Fresh ads plus repeated connection failures narrow the issue toward connection
acceptance/controller/link state. A working link and discovery with failing CCCD or
application transactions narrow it toward GATT/session/protocol state. A repeatable
command sequence before failure would support a protocol-triggered hypothesis.
None of these outcomes has been captured yet. Only claim a missing keepalive or
incorrect MTU/session sequence after comparison with the app's recovered code and
observed packets. Preserve the watch-restart intervention as evidence, not a diagnosis.
