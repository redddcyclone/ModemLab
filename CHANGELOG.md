# Changelog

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
