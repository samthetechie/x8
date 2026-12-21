# Gadgetbridge / Da Fit connection comparison

Research checked 2026-10-31. This note records the Gadgetbridge side and its evidence
boundary; see the APK analysis notes for Da Fit. No proprietary radio commands were sent.

## Target and source coverage

Sam reports Gadgetbridge **0.95.1**, build label **`97d03b7809 (dirty)`**, installed
from F-Droid, with X8 added as unsupported under Mo Young / Da Fit → C20. This is
reported installed-build identity, not a verified source checkout. The shortened base
commit plus dirty label does not establish exact source-to-APK correspondence.

Canonical source: https://codeberg.org/Freeyourgadget/Gadgetbridge. License is AGPLv3
according to the [official documentation](https://gadgetbridge.org/gadgets/wearables/moyoung/).
No source bytes were acquired in this pass. One bounded shell request to the raw
candidate `MoyoungSupport.java` at `97d03b7809` failed with curl exit 6 (Codeberg DNS
resolution); web access to the commit source page was also unavailable. No repeated
equivalent requests followed. Neither a full commit hash nor current upstream HEAD
was resolved. There is no retained local source file to cite as inspected code.

Candidate source URL (not an inspected implementation):
https://codeberg.org/Freeyourgadget/Gadgetbridge/src/commit/97d03b7809/app/src/main/java/nodomain/freeyourgadget/gadgetbridge/service/devices/moyoung/MoyoungSupport.java

## What is established

The [official Moyoung page](https://gadgetbridge.org/gadgets/wearables/moyoung/#c20-brandless)
describes C20 as highly supported and pairable without the vendor app. Its unsupported
device guidance allows choosing a supported profile and warns that profile feature
exposure varies. These are C20/documentation claims; selecting C20 does not turn an X8
into a verified C20 hardware revision.

Sam's watch exhibits inbound battery/SpO₂ results and an outbound measurement trigger.
This supports partial bidirectional compatibility. Restart recovery is an observed
intervention, not proof of a specific failing layer, missing keepalive, power-saving
shutdown, Android background restriction or particular SoC.

## Comparison limits and capture discriminants

The following Gadgetbridge behavior remains **uninspected**: initial binding and
initialization sequence; subscription/CCCD sequencing; session maintenance or timers;
MTU and connection-parameter negotiation; disconnect cleanup and reconnect; and
C20-specific commands/capability assumptions. No concrete implementation difference
from Da Fit can be asserted until these paths are obtained. An absent string or
unavailable file cannot establish that a keepalive is absent.

The [upstream protocol description](https://gadgetbridge.org/internals/specifics/moyoung-protocol/)
distinguishes manufacturer strings `MOYOUNG` and `MOYOUNG-V2`, fixed-size versus MTU
transport, and writing chunks with responses delivered via notifications. This makes
the actual manufacturer read, negotiated MTU, chunk sizes and notification setup useful
capture fields. It does not establish the X8 variant, a keepalive, or C20 behavior.

Retain the existing [failure experiment](hci-capture.md#focused-gadgetbridge-failure-experiment):
working → failure → one reconnect attempt → ordinary watch restart → recovery. Compare
initialization and subscriptions before failure and after recovery, then localize:

- Fresh advertising but unsuccessful link establishment: inspect controller status,
  peer address/type, outstanding links and disconnect reasons before blaming protocol frames.
- Link plus service discovery succeeds, but subscriptions or data fail: inspect ATT
  errors, CCCD acknowledgements and the first diverging application transaction.
- Service discovery fails despite link establishment: distinguish discovery timeouts
  from an application-session stall; preserve exact timestamps and statuses.

These are proposed discriminants, not observed outcomes. Absence of advertising in a
short scan is not proof of radio shutdown; advertising can stop during a connection.
The existing CLI scan sends scan requests, so it is not strictly passive observation.
Its GATT probe first searches for the address (`tools/x8.py:151`); a pre-scan miss exits
without connecting (`tools/x8.py:153`). Connection and service enumeration begin only
after that (`tools/x8.py:155`, `tools/x8.py:157`). A generic exception after the scan
does not by itself identify whether connection or discovery failed. Use HCI evidence
to distinguish those layers; keep independent Linux connection probes in a separate
run so they do not perturb the primary phone-reconnect sequence.
