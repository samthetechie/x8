# Da Fit connection handling from the supplied APK

Static analysis, 2026-10-31. Base APK SHA-256:
`4aa538efa0bf2c46e0ba70b5ab4c2099f9a0a9235c09f660046f0ff285ae7a7b`.
These are APK-derived code observations, not observed execution on the X8. The
Gadgetbridge source side remains blocked; see [comparison limits](gadgetbridge-comparison.md).
The exact APK-derived initialization sequence and runtime hardware tuple are summarized
in [runtime-evidence-map.md](runtime-evidence-map.md).

## Evidence and coverage

REA Android/JADX attempts failed as recorded by the main investigation. The existing
JADX core fallback exports selected classes from projections of `classes9.dex`,
preserving original method/string indices and code offsets while omitting unrelated
class definitions. Projection provenance and exporter logs are under
`analysis/dafit-22220/`. Unknown hierarchy warnings and decompiled types/names are
provisional. `o6b.k()` in particular has duplicated/inconsistent Java output; do not
treat its reconstructed dispatch branches as authoritative without raw DEX checking.

Source roots used below:

- **P1:** `analysis/dafit-22220/decompiled-projected/`
- **P2:** `analysis/dafit-22220/decompiled-projected-2/`
- **P3:** `analysis/dafit-22220/decompiled-projected-3/`
- **P6:** `analysis/dafit-22220/decompiled-projected-6/`
- **P7:** `analysis/dafit-22220/decompiled-projected-7/`
- **M:** `com/android/mltcode/paycertificationapi/` within each root.

Raw class definitions and direct calls are retained in
`string-analysis/connection-classdefs.json` and `connection-methodrefs.json` under
the analysis directory. These identify `com.crrepa.i.a` as implementing the
`CRPBleConnection` interface and `kcb` as a `BluetoothGattCallback`, both in original
`classes9.dex`. Examples of original code-item byte offsets: `i.a.connect` 3376404,
`i.a.close` 3379404, `kcb.onConnectionStateChange` 2224736,
`kcb.onServicesDiscovered` 2225672, `kcb.onMtuChanged` 2225404.

## Recovered primary SDK sequence

`CRPBleClient.getBleDevice` returns `b7b` (P1 `com/crrepa/ble/CRPBleClient.java:78`).
`b7b.connect` records the Android BluetoothDevice address in `CRPBleHelper` and
delegates to its connection factory with the primary `kcb` callback (P3 `M/b7b.java:29`).
This links the SDK's address to the selected Android peripheral; it does not classify
the address printed on this physical watch.

After controller state 2, `kcb` schedules service discovery via `p6b`, resets handlers
and operation state (P1 `M/kcb.java:153`; P2 `M/p6b.java:54`: 500 ms delay).
`w1b` recognizes a service by `feea` substring and requires `fee1`, `fee2` and `fee3`
characteristics (P2 `M/w1b.java:28`, `:159`). The implementation uses substring
matching, so these are observed matching rules, not independently measured full UUIDs.

Notification setup walks a list in order: `fee3`, `2a37`, `fee7`, `fee8`, `fee1`,
`4a02`, `fee9`, omitting missing characteristics. `fnb` calls
`setCharacteristicNotification(true)` and writes `ENABLE_NOTIFICATION_VALUE` to the
descriptor selected by `yta.u`; `kcb.onDescriptorWrite` advances to the next item.
Sources: P2 `M/w1b.java:121`; P1 `M/fnb.java:17`, `:51`; P1 `M/kcb.java:183`.
The exact descriptor UUID constant and error behavior outside these classes have not
been recovered here. Do not infer X8 exposure of every optional characteristic.

After that setup, `kcb` marks a pending initialization flag and schedules
`zgb.f()` after 300 ms (`kcb.java:260`). `zgb.f()` queues a manufacturer read
(`2a29`) and a protocol query (`v6b.e()` → command `0x5a`, payload `00`):
P3 `M/zgb.java:53`; P2 `M/v6b.java:35`. Firmware can be read from `2a28`; the
proprietary firmware query also exists (`i.a.queryFrimwareVersion`, P1
`com/crrepa/i/a.java:1246`; P3 `M/zgb.java:104`).
The normal pending-initialization path reports app state 2 from `onMtuChanged`,
after the pending flag is cleared (`kcb.java:204`), rather than at link establishment.
Thus a usable app session is a later milestone than a controller connection.

## MTU, framing and recovery

`i.a.setMtu` queues **internal operation type 5** with a big-endian two-byte integer;
`o6b.a(byte[])` ultimately calls Android `BluetoothGatt.requestMtu`. Those bytes are
internal queue data, not a proprietary packet to transmit (P1 `i/a.java:3517`,
`M/o6b.java:559`). `q1b` defaults to MTU 23 and payload capacity 20, then computes
`floor_to_multiple_of_4(min(MTU, cap)-3)` with cap 250 or 400
(P1 `M/q1b.java:78`). Selection of the cap/protocol variant for this X8 is unobserved.

The actual builder `hdb.a` emits `fe ea`, total payload length plus five, and command;
header byte 2 is **`10` when capacity is 20**, otherwise `20` plus the high length
byte (P2 `M/hdb.java:8`). Existing offline `tools/protocol.py` supports only the
`20`-biased subset. No CLI change was made; a rejected `10` frame must not be
misdiagnosed as a malformed watch packet.

There is a **5-second operation watchdog**, not established evidence of a keepalive:
`o6b` schedules a cancellable operation token, marks a timed-out GATT for recovery,
and has queue-clear/reset paths (P1 `M/o6b.java:15`, `:164`, `:194`, `:452`, `:589`).
`kcb` ignores stale callback objects and callbacks from timed-out primary GATTs;
disconnect paths reset handlers and MTU state (`kcb.java:122`). `i.a.connect` reuses
an existing GATT unless it is marked timed-out; otherwise it obtains a new one
(`i/a.java:610`). Close delegates to `tza`, which attempts reflective cache refresh
and `BluetoothGatt.close`; disconnect is a separate operation
(P1 `i/a.java:590`; P2 `M/tza.java:20`, `:37`, `:58`).

No periodic keepalive has been established in these inspected paths. The SDK has a
`connectivityCheck` API and a bond API (`i/a.java:629`), but their existence does not
show automatic maintenance or required authentication for this watch. `vza`'s 30-second
timer is a custom-message-icon transfer timeout, not a session heartbeat. Connection
interval negotiation remains unresolved; the recovered app-level retry policy follows.

## Da Fit app-level connection manager

The later app-layer trace narrows the previous reconnect uncertainty. `f51.connect`
sets reconnect enabled, starts a **30-second connection timeout**, obtains/reuses the
BLE device for the saved address and attaches a connection listener (P6
`M/f51.java:319-347`; constants `:40-43`). A timeout closes GATT and schedules another
attempt when reconnect is enabled (`:419-433`). A reported disconnect clears app state,
watchface state and SDK timers, closes GATT, then schedules reconnect after **six
seconds** (`:437-446`, `:561-569`). This is retry policy, not a keepalive.

Da Fit's usable-session initialization is also broader than a bare link. On app-level
connection, it may perform application bond creation based on feature bits. Otherwise,
if no saved firmware type exists, it starts a three-second device-info wait and queries
firmware type, MCU platform, chip ID and feature bits (P6 `M/f51.java:397-417`,
`:512-520`). Its normal post-bind sequence queries messaging capability, sends current
time, optionally requests binding vibration, then queries battery, DFU state and firmware
version (`:579-588`). The firmware query has a separate 60-second timeout that deliberately
disconnects with reconnect enabled (P7 `M/xe0.java:18-42,94-118`).

These paths provide concrete hypotheses for why Da Fit may recover where a profile-based
client does not: fresh-GATT replacement and delayed retry, application bonding when
advertised feature bits require it, and a post-connect initialization sequence. They do
**not** establish that Gadgetbridge omits any of them, that this X8 requires bonding, or
that a firmware-query timeout caused the reported failure. Current Gadgetbridge source
bytes remain unavailable, so no implementation difference is asserted as fact.

## What this changes in the failure investigation

The APK explicitly separates physical connection, discovery/subscriptions, protocol/MTU
initialization and operation recovery. These are concrete capture checkpoints. They do
not establish which layer fails on the watch, nor a missing equivalent in Gadgetbridge.
No C20-specific Da Fit command or keepalive mismatch has been established. The most
useful additional capture discriminants are now: whether the watch advertises firmware
type/platform/chip fields, whether application bonding occurs, whether the failed run
reaches CCCD setup and device-info/firmware queries, and whether Android reports a link
disconnect at all before Gadgetbridge's unsuccessful reconnect.

For the existing working → failure → reconnect → restart → recovery experiment,
retain CCCD setup/results, manufacturer/protocol reads, MTU exchange, controller status,
disconnect reason and the last successful ATT/application operation in each phase.
Compare fresh-link initialization with recovery, not just the app's status label.
Watch-restart recovery remains compatible with several controller/GATT/session-state
failures; radio shutdown for power saving and Android background restrictions remain
unproven. The existing CLI scan miss still means **no connection attempted**.
