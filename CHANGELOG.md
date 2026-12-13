# Changelog

## Rolling development

- Retired formal releases and publication gates. Main tracks the laboratory; upstream revisions may be updated freely. Automatic CI checks infrastructure, while native campaigns are optional experiments.

- Reconciled the operational manual and complete 327-route capability table with the released code and census.
- Archived historical parity planning; documented concrete remaining upstream interfaces separately from qualification failures.
- Added a repository consistency check to infrastructure CI.
- Removed inactive example-configuration placeholders; existing local configurations and active modem profiles are unchanged.

## 2.0.0 - 2026-12-11

Frozen upstream integration across four independently maintained modem engines.

### Added

- 327 accepted direct software routes (previous inventory: 233), including V.ARC variants, V.32terbo, V.FC, native HST origination, switched V.23, V.91, symmetric x2 and native digital x2/K56flex peers.
- Extended CLEARMODE, asynchronous and synchronous V.110, V.120 UI/acknowledged/Annex C/XID profiles; dedicated framed V.110 and PPP fixtures.
- Native library rate and role-scoped option profiles, A-law, recovery, compression and cleardown controls.
- Explicit BinModem LAPM/MNP class and compression selection.
- Native V.80, PPP authentication/IPCP/ICMP, BBS/ZMODEM, document fax (PBM, PGM, PPM and TIFF in scoped campaigns), SMS, Contact ID, textphone and simultaneous voice/data campaigns.
- Native frontend invocation, x2 host staging, circuit, external interface, analyzer and replay qualification.
- Revision-specific release census with strict payload, carrier, capture and process evidence; dedicated native fixtures are counted separately.

### Fixed

- Numeric direct D-Modem dial targets avoid accidental AT dial modifiers.
- V.32terbo carrier identity and K56 version-1 role selection.
- Bilateral library x2/K56flex banner parsing, including the receiver's optional CONNECT prefix.
- Stale link-policy and native frontend regression checks; V.80 post-resume data verification.
- Synchronous V.110 idle handling in the dedicated framed fixture, not generic user payload filtering.
- Exact native negative-call classification, preserving failed qualification results and rejecting missing evidence.
- Bounded BinModem natural finalization after peer release before DATA readiness.

### Validation and limits

All 22 selected qualification workflows completed successfully at their recorded revisions. Final census at 5708213: 327/327 attempted, 61 strict passes, 225 payload passes without bilateral carrier confirmation, 41 qualification failures and zero integration/evidence failures. BinModem explicit link 35/35, V.80 13/13, native digital PPP 4/4 and two x2 staging fixtures passed in their bounded campaigns. No new DSP or upstream source modification is included. Outstanding operational controls and physical limits are explicitly deferred, not certified. See [release status](docs/release-status.md), [release notes](docs/history/v2.0.0-release.md) and [upstream parity](docs/upstream-parity.md).

## 1.1.1 - 2026-12-10

Maintenance and infrastructure consolidation.

### Added

- Linux and Windows infrastructure CI.
- Machine-readable accepted-route inventory.
- Local build receipts and binary provenance inspection.
- Native qualification timeouts and cancellation handling.
- Maintenance regression tests.
- Concise operational quick-start guide.

### Fixed

- Inherited DSP and SIP environment isolation for direct D-Modem calls.
- Preservation of explicit V.92 training configuration after environment cleanup.
- MOH recovery verification using the original negotiated rates.
- Archive ownership and dedicated-bundle safeguards.
- Native process-group cleanup on timeout and cancellation.
- Nested network qualification batch handling.
- Operational validation under optimized Python.
- Explicit opt-in retrieval of missing CMake test dependencies.

### Security

- Explicit SRTP/SDES packet capture warnings.
- Improved documentation of native socket exposure and archive handling.

### Validation

- Consolidation checkpoint: 30/30 commands passed.
- Six native BinModem PPP and HTTP call tests passed.
- V.92 Quick Connect passed despite conflicting inherited DSP variables.
- Direct V.34 SRTP call passed with verified payload and complete capture.
- Both direct calls verified 16384 bytes in each direction.
- All four upstream revisions and production binaries remained unchanged.

Existing binary builds without receipts are reported as unrecorded.
Receipts describe local build invocations, not clean-build attestations.
The capability inventory describes accepted routes, not guaranteed
interoperability. Existing MOH and BinModem proxy limitations remain.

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
