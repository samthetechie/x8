# Da Fit APK signature evidence

Checked 2026-10-31 against the 34 extracted APK components in
`analysis/dafit-22220/`. Originals were not altered. Component filenames map back
to original bundle members in `analysis/dafit-22220/fingerprint.json`.

## Measured signer identity

All 34 APKs contain a v1/JAR `META-INF/BNDLTOOL.RSA` signature container, alongside
`BNDLTOOL.SF` and `MANIFEST.MF`. OpenSSL PKCS#7 certificate extraction from every
container yields the same certificate, with subject/issuer
`CN=moyoung, L=shenzhen, ST=shenzhen, C=cn`.

Certificate DER fingerprints, measured locally:

```text
SHA-256 37ae1ab5530819420ac6149d66ecb0167a81e1fd5bd9cd06c7fa175c9e11613c
SHA-1   96c8782c245f54f566d4688d13687b45d8673b0f
```

These locally extracted certificate fingerprints match the earlier catalogue claims.
It is a **certificate** hash, not an APK or APKM hash, and does not independently
authenticate the publisher's organizational identity.

APK Signing Block parsing found v2 (`0x7109871a`) and v3 (`0xf05368c0`) records in
**every component**. The certificate DER extracted from those records has the same
SHA-256 in every case. This establishes structural presence and certificate-field
consistency, **not cryptographic verification of the v2/v3 signatures**. Retained
structural inventory: `analysis/dafit-22220/signature-evidence/structural-blocks.json`.

## Verification and limits

Tools: OpenJDK `jarsigner` **21.0.13** (Debian), OpenSSL **3.5.7**. No `apksigner`
executable or usable installed `apksig` library was found in the searched system,
Android SDK, REA Android/JADX, Maven or Gradle locations. Nothing was installed.

The base APK uses SHA-256 v1 digests. `jarsigner -verify -strict` reports
`jar verified, with signer errors` and exit **4**, including an untrusted/self-signed
certificate chain. It also warns about absent timestamping and inconsistent
JarFile/JarInputStream interpretation. Preserve those warnings rather than reducing
the result to a pass/fail label.

All 33 splits use SHA1 v1 digests and SHA1withRSA signatures. JDK 21's default
policy treats those signatures as unsigned (strict exit **16**). An additional,
explicitly labelled legacy **analysis-only** invocation passes a local properties
file overriding `jdk.jar.disabledAlgorithms` to allow inspection. Its `jar verified`
result is conditional on that relaxed policy and still includes signer trust errors.
No installed JDK configuration was changed; this does not recommend accepting weak
signatures for installation or software distribution.

Per-component results, hashes and raw-output paths are in
`analysis/dafit-22220/signatures.json`; full outputs are retained under
`analysis/dafit-22220/signature-evidence/`. The reproducible analysis helper is
`analysis/dafit-22220/check-signatures.py`. The legacy policy file is retained there.
All **34 APKs** completed the supported V1 sequence serially: one default-policy base
check and default plus legacy-policy checks for all 33 splits, for **67 retained
per-policy outputs**. No signer mismatch was observed. This coverage statement applies
only to the JAR/V1 mechanism and the exact policies described above.

JDK JAR verification covers the v1/JAR path only, under its reported policy. It cannot
establish Android v2/v3 validity, rollback-protection behavior, split installation
eligibility, or app safety. Certificate extraction alone is not verification, and
matching the catalogue does not remove the need for an Android `apksigner` check
when that tool becomes available.
