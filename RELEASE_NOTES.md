# v0.1.0

Initial public release of a native Linux companion for the X8 Da Fit smartwatch.

The implementation reconstructs the Moyoung BLE protocol and maintains a persistent connection through a local daemon, exposing watch operations and events through Unix-socket IPC.

Capabilities include desktop notifications, weather delivery, device settings, watch-reported measurements, media controls and configurable local actions.

Verified on an X8 watch with firmware MOY-JIC4-2.0.8, hardware JLQFNIVC1.1 and manufacturer string MOYOUNG-V2. The public candidate passed 108 tests and 27 subtests, including independent installation and service-generation checks.

Other watch models are not comprehensively verified. Watch-reported physiological measurements are not medically validated. Firmware flashing and general watchface uploading are unsupported.
