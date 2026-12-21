# X8 “AI Voice” implementation

Updated 2026-11-06. This note describes static evidence from the preserved Da Fit
22220 base APK. The physical X8 exposes an **AI Voice** menu, but its traffic has not
yet been captured. Packet support on this exact firmware therefore remains to be
confirmed at runtime.

## Conclusion

AI Voice is a phone-assisted, online voice-chat pipeline rather than an AI model
running on the watch:

```text
watch microphone
  -> Moyoung BLE command 0xBB audio chunks
  -> Da Fit writes record.opus and decodes record.pcm
  -> online speech-to-text provider
  -> online chat/agent provider
  -> UTF-8 transcript and answer chunks over command 0xBB
  -> watch display
```

Da Fit installs a `CRPChatChangeListener` whenever it attaches a BLE connection
(`ps0.setBleConnection`, lines 4936–4940). A watch recording request starts
`AIForegroundService`, creates an audio decoder with AI type `1` (chat), and
acknowledges that recording may begin (`p1.java`, lines 38–53). This path does not
use Android's microphone: its audio bytes arrive in the watch callback. The separate
in-app voice-input UI does request `RECORD_AUDIO`.

## BLE state machine

The ordinary Moyoung parser dispatches command **`0xBB`** to `cta.X0`; outer subtype
`0x02` selects `cta.J`, and its next byte `0x02` selects chat. The following payloads
are APK-derived application payloads after the command byte:

| Direction | `0xBB` payload | Meaning in Da Fit |
| --- | --- | --- |
| watch -> phone | `02 02 00` | Cancel |
| watch -> phone | `02 02 01` | Activate recording |
| watch -> phone | `02 02 02 <bytes>` | Recorded-audio chunk |
| watch -> phone | `02 02 04 [recording_type]` | Stop recording |
| watch -> phone | `02 02 06` | Submit/ask the recognized question |
| watch -> phone | `02 02 08` | Play spoken response |
| watch -> phone | `02 02 09` | Pause spoken response |
| watch -> phone | `02 02 0e <model>` | Select advertised large-model ID |
| phone -> watch | `02 01 02` | Recording activation/ready response |
| phone -> watch | `02 01 05 <UTF-8>` | Recognized question text, max 240 bytes |
| phone -> watch | `02 01 07 <sequence> <UTF-8>` | Answer segment, max 230 text bytes |
| phone -> watch | `02 01 08` | End of answer segments |

Evidence: inbound dispatch is in `cta.java:771-833` and command dispatch maps
`0xBB` to `X0` at `cta.java:2818`. Outbound builders are in `fgb.java:31-177`;
`com.crrepa.i.a.java:2338-2354` connects those builders to the public SDK methods.
The enclosing `FE EA` header is built by `hdb`; it may use the SDK's `0x10` or `0x20`
length form according to negotiated transport capacity. No exact full X8 AI Voice
frame should be asserted until a physical capture confirms that runtime choice.

## Audio and cloud processing

`y40` stores incoming chunks in app-private `record.opus`, selects a decoder by the
runtime platform, and converts to `record.pcm`. The JieLi branch chooses decoder
`nd5`; the exact codec parameters were not recovered. Decoder completion posts
record status `1`, which makes `AIForegroundService` start speech recognition
(`y40.java:25-129`; `AIForegroundService.java:202-210`).

The app checks network availability and provider authorization before recognition.
Its provider selection is persisted as an integer:

- provider `0`: Huaqiao/CTC; overseas mode uploads the audio file with a language
  code, while the other branch Base64-encodes the recording into an
  `Audio2TextBody`;
- provider `1`: AFlash; PCM bytes are passed to its `speechToText` API;
- other values: Moyoung's bundled ASR SDK receives the local PCM path.

The recognized text is sent back to the watch as the question and then submitted to
the matching chat provider (`q1`: Huaqiao `zy4`, AFlash `l0`, or Moyoung `dj6`).
Streaming answers are normalized (Markdown `*`/`#` removed and repeated newlines
collapsed), buffered into short pieces, and returned through the `0xBB` response
builder (`u1.java:24-92,121-143`). Provider URLs and authorization are controlled by
the app/SDK; this is not an offline function.

Watch play/pause events drive Da Fit's `AITTSPlayer`. That player requests or reuses
TTS audio and plays it through Android's audio stack. Static code does not establish
whether Android routes that sound to the phone speaker or to the watch's Bluetooth
Classic audio profile on this unit.

## Capability negotiation and privacy boundary

During normal initialization Da Fit calls `queryAISupportFeature()` and
`queryAIFetchAgent()` (`ps0.java:3687-3734`). The common SDK's AI query sends several
`0xBB` capability requests, including payloads `02 00`, `02 01 0d`, and
`02 01 ff` (`com.crrepa.i.a.java:1712-1722`; `fgb.java:31-43`). Returned feature
bytes are stored by `AIProvider` and gate GPT/chat, AI watch-face, fetch-agent, and
health-analysis features. The X8 displaying the menu is runtime evidence that its
firmware exposes something, but the exact returned feature array is not yet known.

Using AI Voice can disclose the recorded utterance, transcript, device/provider
identifiers, and answer to external services. The APK also logs GPT events with a
device ID and `platform_type=watch`; static presence does not prove which telemetry
was transmitted in a particular session.

`CRPOfflineVoiceListener` is a separate two-callback authorization/certification API.
It is registered alongside many device listeners, but it is not used by the AI-chat
recording path above and must not be treated as evidence that AI Voice works offline.

## Evidence and limitations

- Original base APK SHA-256:
  `4aa538efa0bf2c46e0ba70b5ab4c2099f9a0a9235c09f660046f0ff285ae7a7b`.
- REA 6.7.0 with JADX MCP 0.7.1 timed out while indexing the complete APK after
  loading 120,615 classes. A research-only 58-class projection of the original DEX
  was then inspected successfully; it is not installable APK material.
- REA package evidence: `ev_a34ef0af3b1549980cea809f452de9eb6c65abef24317cb1e827f0cf9a408f22`.
- REA service inventory: `ev_11d02e83065a5b7697d50a8884b30cdc416461e1342d47bd77e709f407ce0b4e`.
- REA recording-state handler: `ev_c5e3a2291b238a5c6c3fe97e8e281e0a2d3b88e2cb6ebd5645b82c0ecdf743bb`.
- REA recognition result and routing:
  `ev_80444f7c6d45d85fcf30035a266418eae1fc7cefe61907c2a0c6c15bf2561e8d`,
  `ev_9bb4601f674afea98b294ab1f1cb15097357e12cb05ba578468691966d80b6a3`.
- Focused JADX output is retained under ignored
  `analysis/dafit-22220/decompiled-ai/`. Decompiled names are provisional; the
  packet constants and direct calls were checked against raw DEX references.

The most useful next observation is one Android Bluetooth HCI capture of a single
AI Voice interaction: open feature -> record a short harmless phrase -> stop -> wait
for one answer. It would confirm the X8's full frames, recording type, chunk cadence,
feature array, and whether response audio uses BLE control plus Classic audio.
