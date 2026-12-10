# Changelog

## 1.1.0 - 2026-12-10

Expanded software modem interoperability and native protocol
qualification across all four pinned backends.

### Added

- Direct software-to-software SIP calls across all sixteen
  ordered backend pairs, including native software originators.
- Extended conventional and proprietary modulation profiles,
  including asymmetric and symmetric PCM modes.
- Selected V.91, CLEARMODE, V.110, X.75 and V.120 profiles.
- Explicit RAW, LAPM and MNP policies where supported.
- V.42bis, V.44, Zstandard, Hayes ADC and MNP5 compression profiles.
- Native MNP10, MNP10-to-V.42 upgrade and cellular ETC profiles.
- V.92 full, short and quick connect training, fast parameter
  exchange and experimental modem-on-hold profiles.
- V.150.1 modem relay, V.152 redundancy and packetization,
  and SRTP reference-peer qualification.
- Explicit SRTP, RFC 2198 redundancy and jitter buffer options
  for selected direct D-Modem calls.
- Native leased-line, wideband, V.52, voice, ASVD, DSVD,
  fax, V.18 and supplementary service qualification.
- Native BinModem PPP and proxy qualification.
- Synchronous PPP simulation through D-Modem.

### Improved

- Native CONNECT and data-readiness verification.
- Bilateral error-control and protocol evidence.
- Call supervision, hangup confirmation and failure diagnostics.
- Packet capture buffering and completeness validation.
- Consolidated qualification artifacts.
- Targeted native test revalidation.
- Complete line simulation suite with distinct result keys
  for shared native test executables.
- Strict expected-count validation of network test suites.
- Expanded checkpoint, usage and compatibility documentation.

### Validation

- Historical conventional software interoperability matrix:
  182 of 219 routes qualified.
- Selected operational digital bearer, compression,
  V.92 training and SIP media profiles qualified separately.
- 211 native line simulation tests passed.
- 174 of 175 native PPP and network tests passed.
- All 15 BinModem proxy integration tests passed.
- Final infrastructure checkpoint: 29 of 29 commands passed.
- 395 individual selftests, 44 dependency checks and
  seven backend smoke tests passed in the final checkpoint.
- All four upstream revisions and production binaries
  remained unchanged during the final checkpoint.

### Known limitations

- Accepted software routes do not guarantee successful
  modem negotiation or binary data transfer.
- V.92 modem-on-hold negotiation is supported by selected
  profiles, but recovery remains unreliable.
- One BinModem proxy unit test concerning a waiting browser
  connection failed in two qualification runs.
  The failure remains enabled and affects the suite result.
- Native simulation does not imply physical hardware
  interoperability or operational SIP service support.
- Live PPP networking, RAS/MLPPP and interactive voice/fax
  services remain outside the operational integration.
- SRTP uses SDES; unencrypted SIP signaling and packet
  captures can expose media encryption keys.

See docs/usage.md and docs/compatibility.md for detailed
qualification results, commands and limitations.

All upstream modem implementations remain unmodified.

## 1.0.0 - 2026-12-06

Initial public release of ModemLab.

### Features

- Automated physical-to-software modem interoperability testing.
- Integration with v90modem, libv90modem, D-Modem and BinModem.
- Reproducible binary echo benchmarks with SHA-256 verification.
- Configurable modulation, error control, payload size and rate.
- Automatic repetition and carrier-aware teardown.
- Manual server operation for external modem clients.
- Native serial and RFC 2217 transport support.
- Managed Windows serial bridges for WSL.
- Manufacturer-specific modem profiles and AT diagnostics.
- Native DSP logs, filtered D-Modem console output and optional PCAP.
- Verified compressed diagnostic archives.
- Portable dependency management.
- Optional native and containerized Asterisk provisioning.

### Validation

- Physical validation with Courier 3453C, Sportster 5686E
  and TRENDnet TFM-560X modems.
- Representative explicit RAW and LAPM tests.
- Successful 4 MiB endurance benchmarks with D-Modem,
  libv90modem and v90modem.
- Software regression tests on Linux and native Windows Python.

### Known limitations

- Interoperability depends on upstream revisions, modem firmware
  and telephone path characteristics.
- Explicit RAW is unavailable in the current libv90modem integration.
- Some RAW combinations exhibit payload corruption or unexpected bytes.
- BinModem may report a protocol mismatch during LAPM teardown.
- PPP networking is planned for a subsequent release.

See docs/compatibility.md for detailed validation results.

All upstream modem implementations remain unmodified.
