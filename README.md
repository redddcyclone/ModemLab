# ModemLab

An automated dial-up modem interoperability and benchmarking
laboratory for physical serial modems and software modems
over SIP/G.711.

## Goals

- Keep upstream modem implementations unmodified.
- Provide reproducible interoperability tests.
- Support local and remote serial interfaces.
- Automate call setup, diagnostics and teardown.
- Verify bidirectional data transfers.
- Produce compressed diagnostic bundles.
- Support configurable hardware and SIP environments.

## Software modem implementations

- cryan209/v90modem
- georgica/libv90modem
- D-Modem/D-Modem
- CasualArclamp/BinModem

Each implementation is included as a Git submodule and
remains subject to its own upstream license.

## Getting started

    git clone --recurse-submodules REPOSITORY_URL
    cd modemlab
    cp config/lab.example.toml config/lab.local.toml
    ./lab status
    ./lab inventory
    ./lab build all

Local configuration, recordings, logs and diagnostic
bundles are excluded from version control.

## Development status

Initial infrastructure. Serial integration, automated calls,
roundtrip testing and PPP are not yet implemented.

## Headless BinModem

ModemLab builds the upstream `modem-sip` executable:

    cargo build --release -p modem --bin modem-sip

No graphical session or physical audio device is required
for SIP operation. The upstream build still requires the
development libraries used by its audio-related dependencies.

## Diagnostic archives

All diagnostic bundles must use the shared archive utility:

    runners/common/archive-bundle DIRECTORY

The utility validates the compressed archive against its
source files before removing the original directory.
If archiving or validation fails, the source files are retained.
Existing archives are never overwritten.

## Live modem logs

Normal server runs display native modem diagnostics in real
time while retaining the complete original logs in diagnostic
bundles.

To suppress live native logs:

    MODEMLAB_LIVE_LOG=0 ./lab server v90modem v90

To enable native logs explicitly during a smoke test:

    MODEMLAB_LIVE_LOG=1 ./lab server dmodem v90 --smoke

Software-to-software call self-tests suppress the answerer's
native live logs by default to keep the test output readable.

## Packet captures

Normal calls include a classic PCAP file captured by tcpdump,
when packet capture is enabled and the required privileges
are available.

The capture starts before the modem process and stops before
the diagnostic bundle is archived.

By default, the filter includes UDP traffic involving the
configured SIP peer. The capture interface is selected
automatically, or can be overridden in the local configuration.

Direct SIP self-tests use one shared loopback capture.

To disable network capture for a single run:

    MODEMLAB_PCAP=0 ./lab server v90modem v90

Native modem logs remain independent of packet capture.

Capture failures are reported separately from modem and
roundtrip results. Captures may contain unrelated UDP traffic
involving the configured peer, so review them before sharing.

### Packet capture self-test

    ./lab selftest pcap

This test verifies that generated UDP packets reach the
capture file before tcpdump is stopped.

Packet capture uses both immediate delivery from libpcap
and packet-buffered output to the capture file.

The self-test produces a diagnostic archive even if
packet capture fails.

## Physical serial transports

Hardware modems may use native serial devices or RFC 2217
serial bridges.

The RFC 2217 bridge supports Windows and Linux and uses
the PySerial protocol implementation.

See [Windows serial access](windows/README.md).

Run the virtual serial integration tests with:

    ./lab selftest serial

These tests do not require physical modems.

## Physical modem client

Start a compatible echo server, then run the physical
modem client in another terminal.

    ./lab client MODEM SERVER --size 64K

The modem and server names refer to the local configuration.
The server extension supplies the default dial number.

The client supports native serial devices and RFC 2217 URLs.

Optional initialization commands belong to each modem's
init_commands array. Modulation-specific AT commands belong
to that modem's mode_commands table.

The default mode is auto, preserving the modem's existing
modulation configuration unless initialization changes it.

The client verifies binary roundtrip data, drops DTR to
request hangup, and checks DCD for carrier loss.

Run client integration tests without physical hardware:

    ./lab selftest client

## Hardware profiles

Reusable modem profiles live in config/profiles.

Select a profile using the profile field of each modem
in the local configuration.

Available profiles:

- usr-courier
- usr-sportster
- agere
- generic

Profiles do not contain machine-specific serial devices,
addresses, baud rates or telephone numbers.

Local init_commands replace the default initialization
sequence. Local mode_commands override individual modes.

Inspect the resolved commands without opening a serial port:

    ./lab profile courier
    ./lab profile agere --mode v90

The requested server modulation and the physical client's
modulation configuration are independent.

Use the client's auto mode when no explicit hardware mode
profile is available. An answering modem may still negotiate
a fallback modulation.

Built-in profiles do not write settings to NVRAM.

Hardware profiles are provisional until validated on the
actual modem firmware.

Run the profile validation tests:

    ./lab selftest profiles
