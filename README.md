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
    cd ModemLab
    ./lab setup
    ./lab status
    ./lab inventory
    ./lab build all

Local configuration, recordings, logs and diagnostic
bundles are excluded from version control.

## Development status

ModemLab is under active development. The common
infrastructure, four server runners, binary roundtrip
engine, physical serial client and reusable AT profiles
are implemented. Physical hardware validation is pending.

The single-call physical-to-software orchestrator was
introduced in version 0.13.0-dev. PPP remains a later
development stage.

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

## Physical dial terminator

The USRobotics Sportster profile uses blind dialing (X3)
and S6=2 to reduce the delay before DTMF transmission.
This setting is applied after the factory reset and is
not written to modem NVRAM.

For ATAs that use # to complete digit collection, add
the following option to the existing [testing] section
of the local configuration:

    dial_suffix = "#"

The default is an empty suffix. SIP extensions remain
unchanged. Explicit --dial values are used verbatim.

When either peer of an automated call fails, the
supervisor allows a bounded cleanup interval for the
other peer to finish diagnostics and archive its results
before sending an interrupt.

A failed call remains a failed call.

## Packet captures

Normal calls include a classic PCAP file captured by tcpdump,
when packet capture is enabled and the required privileges
are available.

The capture starts before the modem process and stops before
the diagnostic bundle is archived.

By default, the filter includes UDP traffic involving the
configured SIP peer. The capture interface is selected
automatically, or can be overridden in the local configuration.

The default capture interface is any, including when
the SIP peer is a loopback address.

This accommodates virtualized networking environments
where loopback UDP traffic traverses an interface other
than lo, such as WSL mirrored networking.

Normal calls can still override the capture interface
through pcap_interface in the local configuration.

Captures spanning multiple interfaces may contain both
incoming and outgoing observations of the same datagram.
Account for these when calculating RTP loss or jitter.

Direct SIP self-tests use one shared loopback-peer capture.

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


## Unified call orchestration

Run a complete physical-to-software modem call:

    ./lab run courier v90modem --mode v90 --size 64K
    ./lab run sportster dmodem --mode v90 --size 4M
    ./lab run agere libv90modem --mode v92 --size 64K --rate 16K

The modem and server names refer to the local configuration.

The --mode option selects the server modulation.
The --client-mode option selects the physical modem AT
profile mode and defaults to auto.

For example:

    ./lab run agere v90modem --mode v90 --client-mode v90

The orchestrator starts the server, waits for readiness,
launches the physical client, supervises the transfer
and collects both results.

The server and client retain their existing independent
runners and artifact formats.

A consolidated call bundle contains both child bundles,
the execution plan, console logs and combined result.

Native server logs remain visible during normal calls.
Packet capture status is independent of roundtrip success.

D-Modem may require a controlled stop after the client
has verified data and confirmed carrier loss. This is
reported explicitly and does not rewrite its native
runner result.

Byte counts must match the requested transfer size.
Forced teardown is always a failure and preserves the
source directory for investigation.

BinModem is supported by the unified binary roundtrip
command through an external native echo adapter.
The original upstream modem-sip remains available.

The existing software-to-software call self-test remains
available independently.

Explicit error-control selection is available from
version 0.18.0-dev. RAW support in libv90modem remains
pending. Physical validation is required.

Run the orchestration process self-test:

    ./lab selftest orchestrator

No physical modem or SIP call is required for this test.

## Development roadmap

Implemented infrastructure:

- Foundation, compilation and configuration
- Four software modem server runners
- Universal binary roundtrip engine
- Initial software-to-software interoperability
- Native live logs
- PCAP capture
- Verified diagnostic archives and automatic cleanup
- RFC 2217 serial bridge
- Universal physical modem client
- Reusable AT hardware profiles

Validation checkpoint:

- Physical client and profile software self-tests
- Manufacturer-specific AT profiles remain provisional
  until tested on actual hardware and firmware

Implemented orchestration:

- Unified call orchestration
- Single physical-to-software call supervision
- Consolidated diagnostic call bundle
- Manual server mode
- Automatic repetition with independent call bundles
- Safe repetition policy and consolidated series summary

Implemented physical client diagnostics:

- Profile-specific post-call AT queries
- Native diagnostic responses in client artifacts
- Automatic ATI11 pagination
- Independent diagnostic collection status
- Carrier-aware command-mode confirmation

Implemented Windows integration:

- Unified RFC 2217 access for PCIe and USB serial ports
- Windows serial port discovery
- Private modem-to-COM-to-TCP mapping
- Independent bridge processes with coordinated supervision
- Portable Windows kit
- Read-only Linux configuration comparison

Implemented BinModem integration:

- External Rust binary echo adapter
- Original upstream modem-sip preserved
- Unified automated and manual call support
- Native echo counters and connection diagnostics
- Binary transparency tests using real modem instances
- Separate SIP startup validation

Remaining roadmap, in order:

1. Physical hardware interoperability validation
2. Final documentation and publication
3. PPP

Known upstream limitation: explicit RAW selection in
libv90modem remains unavailable pending public API
support for coherent protocol negotiation.

Explicit RAW and LAPM selection is implemented for
supported backends. libv90modem RAW remains pending.

Post-call diagnostics should preserve native modem
responses, including ATI6 and ATI11 when supported,
using appropriate manufacturer-specific commands.

Do not force compression, Quick Connect or x2 using
unverified manufacturer-specific AT commands or
S-registers.

USR hardware profiles do not yet provide explicit
modulation selection. AT&M4 and AT\\N3 permit error
control negotiation but do not enforce LAPM exclusively.

## Project constraints

- Preserve upstream implementations.
- Keep project-specific adapters outside upstream trees.
- Support v90modem, libv90modem, D-Modem and BinModem.
- Keep courier-emu and modem-dsp-emu outside this scope.
- Keep source code, documentation and CLI output in English.
- Do not require WSL, PAP2T or fixed machine-specific paths.
- Keep hardware, SIP addresses, extensions and serial
  mappings configurable.
- Support local serial devices and RFC 2217.
- Preserve hardware flow control.
- Do not require interactive serial terminals.
- Keep native server diagnostics visible during normal runs.
- Make roundtrip size and transfer rate configurable.
- Verify compressed artifacts before deleting source files.
- Do not modify local configuration during project updates.
- Defer PPP until the laboratory infrastructure is complete.


## Manual calls and automatic repetition

Introduced in version 0.14.0-dev.

Run independent automated calls in sequence:

    ./lab run courier v90modem --mode v90 --size 4M --repeat 5 --delay 5

Each attempt creates its own verified call archive.
A separate call-series archive contains the execution
plan, results and references to the individual archives.

The transfer seed, size, rate and selected modem modes
remain constant across attempts.

Failed handshakes or corrupted data do not necessarily
stop the series. Repetition requires safe physical
teardown, an inactive DCD signal, successful process
cleanup and available diagnostic bundles.

If the client reached CONNECT, confirmed carrier loss
is required in addition to the inactive final DCD state.

Forced teardown, uncertain carrier state, missing
child bundles, archive failures and supervisor errors
stop the series.

Ctrl+C cancels the current series. Previously completed
call archives remain available.

The series returns a successful exit status only when
all requested attempts pass and the series archive is
successfully created.

Manual mode starts a digital server without opening
or configuring any physical serial port:

    ./lab run manual v90modem --mode v90
    ./lab run manual dmodem --mode v90 --wait 300 --timeout 60
    ./lab run manual libv90modem --mode v92
    ./lab run manual binmodem --mode x2

Dial the configured extension using an external modem.

Manual --wait is passed to the native runner as its
--seconds argument. BinModem interprets this as its
overall runtime budget; the other runners use it as
their connection-wait budget.

Manual --timeout sets the native hold duration.

D-Modem currently does not detect carrier loss during
manual echo. Use a finite hold duration or Ctrl+C.
An interrupted manual call is not reported as passed.

Manual success describes native server completion.
It does not imply an independently verified binary
roundtrip. BinModem manual calls use the native
ModemLab binary echo adapter.

Automatic repetition is restricted to automated
physical-client calls. Manual sessions are independent.

Run the software-only orchestration tests:

    ./lab selftest orchestrator
    ./lab selftest repetition

No physical modem, SIP call or Asterisk session is
required for these process-level self-tests.


## Physical modem post-call diagnostics

Introduced in version 0.15.0-dev.

The physical client collects native modem diagnostic
responses after DTR hangup and before closing the
serial connection.

Default queries:

- USR Courier: ATI6, ATI11
- USR Sportster: ATI6, ATI11
- Agere: ATI11
- Generic: disabled

The exact supported queries depend on modem firmware.
All manufacturer-specific profiles remain provisional
until physical hardware validation.

The client requires inactive carrier and confirms
command mode using AT before issuing diagnostic queries.

DTR is temporarily asserted during queries and lowered
again before closing the serial connection.

Known ATI11 pagination prompts are handled automatically.
The collector supports one continuation page.

Explicit ERROR responses are preserved and do not prevent
subsequent queries. Timeouts and ambiguous responses stop
the sequence to avoid misattributing subsequent results.

No initialization, reset or dialing commands are issued
by the diagnostic collector.

Native responses are preserved in serial.log and in
the diagnostics section of the physical client result.json.
The unified call bundle already incorporates both.

Diagnostic completion is not proof that every reported
statistic belongs to the current attempt. Some firmware
retains statistics from previous calls, particularly
after unsuccessful connection attempts.

Diagnostic collection is independent of verified data
transfer success. Unsafe teardown or user interruption
still invalidates the call.

Local modem settings may override the diagnostic list:

    diagnostic_commands = ["ATI6", "ATI11"]

An empty list disables diagnostics:

    diagnostic_commands = []

The profile inspection command displays the resolved
diagnostic list without opening a serial connection:

    ./lab profile courier
    ./lab profile sportster
    ./lab profile agere

Run the simulated diagnostics self-test:

    ./lab selftest diagnostics

References:

- USRobotics I-modem Command Reference, Querying chapter
- Agere Systems Controller-Based Modem AT Command Reference,
  August 2002, I11 command

Explicit RAW/LAPM selection requires physical
validation of the manufacturer-specific profiles.


## Agere online diagnostics

Introduced in version 0.15.1-dev.

The Agere Controller-Based Modem AT Command Reference,
August 2002, Table 9, distinguishes measurements that
are valid during an active connection from statistics
that are valid after disconnection.

Estimated Noise Level and Receive Signal Power Level
are valid only during a call.

Estimated Noise Level is a dimensionless constellation
error measurement, not an SNR value in dB.

Call Termination Cause is valid after disconnection.

The optional online diagnostic collector captures ATI11
after the verified binary roundtrip and before DTR hangup.
The ordinary post-call ATI11 remains enabled independently.

Enable for one automated Agere call:

    ./lab run agere v90modem --mode v90 --size 64K --online-diagnostics

The same option is available through the physical client:

    ./lab client agere v90modem --online-diagnostics

Alternatively, set this in the local Agere modem section:

    online_diagnostics = true

Online diagnostics default to disabled until physical
hardware validation.

Before dialing, the collector reads S2 and S12 without
changing their values. It supports the standard plus
escape character and a positive escape guard time.

After the binary transfer completes, it verifies active
carrier, checks for pending receive data, observes the
guard time and sends the escape sequence.

ATI11 is issued only after command-mode confirmation.
The existing diagnostic parser handles pagination while
requiring active carrier throughout the online query.

The online snapshot is stored separately under
online_diagnostics in the physical client result.

The collector does not resume DATA using ATO, because
the roundtrip has already ended. The standard DTR
hangup and post-call diagnostic procedures follow.

An unsupported register configuration disables the
online snapshot for that call. An ambiguous register
response before dialing aborts the attempt.

If escape confirmation fails after the escape bytes
were transmitted, the call is marked unsuccessful
because those bytes may have entered the DATA stream.
The independently verified roundtrip result is retained.

An ordinary diagnostic query rejection does not
invalidate an otherwise successful data transfer.

No periodic mid-transfer sampling is performed.
Additional sampling may be evaluated after physical
validation without altering the measured DATA interval.

References:

- TRENDnet TFM-560X AT Command Manual
- Agere Systems Controller-Based Modem AT Command Reference,
  August 2002, pages 9, 15-16 and 88-90.

Validation:

    ./lab selftest online-diagnostics

The remaining development roadmap is unchanged.
Online diagnostic behavior requires physical validation,
alongside the existing post-call diagnostic profiles.


## Windows serial mapping

Introduced in version 0.16.0-dev.

All Windows-hosted modems can use the existing
RFC 2217 transport, including PCIe serial ports
and USB-to-RS-232 adapters.

USB/IP is not required.

Native Linux serial devices remain supported.

Export the minimal Windows kit:

    ./lab serial kit DESTINATION

Compare the Windows mapping with the existing Linux
configuration without changing either file:

    ./lab serial map PATH_TO_WINDOWS_MAP

Run the software-only mapping and process tests:

    ./lab selftest windows-map

See windows/README.md for Windows installation,
port discovery, mapping, security and launcher usage.

Actual COM assignments and network addresses are
machine-specific and must remain outside version control.

No Windows networking or firewall settings are
changed automatically.

Windows driver behavior, modem control signals and
physical serial integrity remain subject to hardware
homologation.


## BinModem binary echo

Introduced in version 0.17.0-dev.

The binary echo adapter is a separate Rust executable
linked against the upstream modem, sip and line crates.

No tracked upstream source files are modified.

Build the adapter independently:

    ./lab build binmodem-echo

The ordinary BinModem and all-project build commands
also build the adapter after their existing build steps.

The generated Cargo project, lockfile, target directory
and executable remain under build/binmodem-echo.

The adapter build uses the upstream Cargo.lock as its
starting point and operates offline with the dependencies
already available to Cargo.

The build identity includes the upstream Git revision,
upstream lockfile hash, adapter source hash and binary hash.
Stale or modified binaries are rejected.

Run an automated physical-to-BinModem call:

    ./lab run agere binmodem --mode v90 --size 64K

Run a manual binary echo server:

    ./lab run manual binmodem --mode v92

The original upstream modem-sip remains available:

    ./lab server binmodem v90

Use the echo adapter directly:

    ./lab server binmodem v90 --echo

The adapter preserves the upstream headless SIP sample
processing and exact network PCM level handling.

Its ordinary waveform drive remains 0.1, as in upstream
modem-sip. Exact PCM levels are not scaled.

The adapter disables the local Hayes escape detector
with S2=255, as documented by the upstream implementation.
This setting applies only to the dedicated digital echo
endpoint, not to physical modem profiles.

E0 and Q1 separate binary payload from AT command echo
and result codes. Native line notes, modem state,
connection rates and error-control details remain logged.

All bytes received in DATA are fed back into the modem
without text conversion, newline insertion or filtering.

The echo queue is bounded. Queue overflow invalidates
the native session rather than silently dropping bytes.

Native RX counters represent bytes received from the
modem. Native TX counters represent bytes handed to
its outbound DTE interface, not proof of delivery.

The physical roundtrip client remains responsible for
integrity verification, and the unified orchestrator
requires matching byte counts and payload hashes.

The result includes negotiated modulation, rates,
error-control and compression details, frame counters
and the native session termination status.

Timeouts do not constitute successful automated calls.

BinModem's seconds option bounds the whole session.
The automated orchestrator therefore includes both
handshake and DATA budgets in the native runtime limit.

Manual calls still do not imply an independently
verified binary roundtrip.

Run native binary tests:

    ./lab selftest binmodem-echo

These tests connect two real instances of the BinModem
library through simulated samples in memory.

They verify every byte value, a guarded plus escape
sequence, and payload containing apparent AT result codes.

Run the local SIP startup smoke test:

    ./lab server binmodem v90 --echo --smoke

The smoke test does not establish a modem call.

Actual SIP binary transfer and physical interoperability
remain subject to the hardware validation stage.

The adapter supports explicit RAW and LAPM policies.
Compression and Quick Connect remain independently
controlled by the native implementation.


## Explicit error-control selection

Introduced in version 0.18.0-dev.

Supported policies:

- auto: preserve the existing backend negotiation behavior
- raw: buffered asynchronous data without error correction
- lapm: accept only confirmed LAPM connections

Examples:

    ./lab run agere v90modem --mode v90 --error-control raw
    ./lab run courier binmodem --mode v90 --error-control lapm
    ./lab run agere binmodem --mode v34 --error-control raw
    ./lab run manual dmodem --mode v92 --error-control lapm

The policy also applies to direct client and server
commands. BinModem explicit policy requires --echo.

Inspect physical initialization without opening a port:

    ./lab profile agere --error-control lapm
    ./lab profile courier --error-control raw

The new testing configuration key is:

    error_control_policy = "auto"

The previous error_control key was never enforced.
It is deliberately ignored to preserve the behavior
of existing installations.

An explicit CLI option overrides the configuration.

v90modem and D-Modem use +ES selection and +ER reporting,
with readback verification before answering.

libv90modem supports required LAPM with asynchronous
fallback and MNP disabled. Native EC status is recorded.

RAW in libv90modem remains explicitly unsupported
until coherent V.8 and Quick Connect protocol
advertisement controls are available.

Physical Agere uses N0 or N4 and +ER reporting.
USR profiles use M0 or M5 and A3 reporting.

USR M5 alone does not require LAPM exclusively.
The server requires LAPM and the client rejects any
other negotiated protocol before binary transfer.
No unverified S-register modifications are introduced.

Generic or custom profiles without explicit policy
support are rejected rather than silently approximated.

A bare CONNECT or ARQ indication is insufficient.
Unknown, conflicting or mismatched protocol evidence
cannot satisfy an explicit policy.

Results distinguish requested policy, applied settings,
observed protocol and verification status.

The combined call result requires matching evidence
from both participants, or from the digital server
alone in manual mode.

A startup smoke test confirms configuration only,
not a negotiated error-control protocol.

### BinModem RAW answerer limitation

At upstream revision e7ece07b4585498f2a2a41adf29e12cc08b7166b,
the N0 policy stalls the answerer during the tested
V.32 handshake.

The dedicated ModemLab answerer instead configures
ES=3,0,2, preserves V.42 detection, and applies the
public set_error_control(false) API after initialization.

The originating test endpoint uses N0 normally.

The alternative was verified using native in-memory
V.32 and V.34 modem pairs with an explicitly RAW
originator, without unsolicited bytes.

An AUTO originator can establish RAW but receive
unsolicited bytes during the protocol transition.
This was reproduced in V.32 and V.34.

No bytes are discarded to conceal this limitation.

The automated orchestrator applies RAW at both
participants and passes the caller requirement to
the native echo runner.

For a manual BinModem RAW call, configure the external
caller for RAW before running:

    ./lab run manual binmodem --mode v34 --error-control raw --peer-raw

For direct server operation:

    ./lab server binmodem v34 --echo --error-control raw --peer-raw

The peer-raw option is an operator assertion.
It does not configure or independently verify the
external modem.

A mismatched negotiated protocol stops the native
echo session rather than transmitting application data.

The API-based RAW configuration has not yet been
homologated through SIP and physical modems.
V.90 and V.92 remain unverified.

BinModem LAPM uses N4 with ES readback and native
protocol confirmation.

The native tests cover:

- V.21 automatic echo
- V.32 automatic echo
- V.32 explicit RAW echo
- V.32 required LAPM echo
- V.34 explicit RAW echo

Each test checks binary integrity, counters, and
absence of unsolicited DATA before the payload.
Failures do not prevent subsequent native tests.

Compression, modulation, Quick Connect, x2 and serial
flow control remain independent of the EC policy.

Run:

    ./lab selftest error-control
    ./lab selftest binmodem-echo

All hardware-specific behavior remains provisional
until physical interoperability validation.


## Consolidated validation bundles

Introduced in version 0.18.1-dev.

Run the software-only regression checkpoint:

    ./lab batch --name checkpoint --suite

All child bundles and console logs are collected
inside a single verified outer archive.

Independent tests continue after ordinary failures.
The final result records every command and its status.

Run a noninteractive command or installer:

    ./lab batch --name experiment -- COMMAND [ARGS]

Standard output and standard error are streamed live
and saved to console.log.

The child receives a private MODEMLAB_ARTIFACT_DIR.
Existing artifacts outside the batch are not modified.

Failure and interruption results are archived as well.

The software checkpoint includes host preparation,
build dependency checks, unit tests, virtual serial
tests, packet capture, native BinModem echo tests
and SIP startup smoke tests.

Run the complete checkpoint with:

    ./lab batch --suite

Text-only checks retain their complete console output.
Other checkpoint commands must produce their expected
diagnostic archives.

The checkpoint intentionally includes the strict PCAP
self-test. This does not make packet capture mandatory
for ordinary modem calls.

It does not open physical serial ports or establish
physical modem calls.

The direct software-to-software modem call test
remains separately available.

Explicit RAW remains unavailable in libv90modem.
The project does not substitute AUTO for RAW or
modify the upstream implementation to conceal this.


## Deterministic physical modem initialization

Introduced in version 0.18.3-dev.

Built-in physical hardware profiles establish a known
active configuration before each automated call.

USRobotics Courier and Sportster load the factory
hardware-flow-control template using AT&F1.

The Agere profile loads AT&F and explicitly disables
the speaker using ATM0.

The reset_commands sequence runs after initial AT
synchronization and before init_commands, modulation
selection, and explicit error-control selection.

Local init_commands overrides do not remove the
factory baseline.

A local reset_commands override replaces the baseline.
An empty array disables it.

Generic and custom profiles do not implicitly reset
the modem unless their profile requests a baseline.

Factory templates do not replace firmware and no
automatic NVRAM write is performed.

Hardware DIP switches must allow AT commands and
compatible DTR/DCD behavior.

Serial probes and profile inspection do not execute
the factory reset sequence.

Factory baseline behavior remains subject to
physical validation on the supported modems.


## Portable host preparation

Run after cloning or updating ModemLab:

    ./lab setup

Setup creates the Python virtual environment, installs
Python requirements and creates the local configuration
from its example when the configuration does not exist.

Existing local configuration is never overwritten.

For packet capture preparation:

    ./lab setup --capture

Capture preparation first checks whether the existing
tcpdump privileges are sufficient.

If they are sufficient, no privileged configuration
changes are performed.

If required, the explicit --capture option can install
tcpdump and capability utilities using DNF, YUM or APT.

On supported Linux systems, ordinary-user capture
can be configured with CAP_NET_RAW and a dedicated
modemlab-capture group.

This opt-in policy changes the packaged tcpdump
executable to root:modemlab-capture with mode 0750.
It restricts executable access to root and members
of the capture group.

Existing incompatible administrator policies are not
automatically overwritten.

Membership in the capture group permits network
packet capture beyond ModemLab. Only trusted users
should be granted membership.

A new login session may be needed to activate group
membership. Package upgrades may replace executable
permissions or capabilities; rerunning setup --capture
will detect and repair the managed configuration.

The normal call runners never invoke sudo.

The RFC2217 bridge uses a dedicated serial writer.
One pending serial write may block for up to 30 seconds
without blocking serial reception or modem-state polling.

Additional TCP input is held by transport backpressure
until the pending write finishes. Failed or partial
serial writes are never retried automatically.

Session cleanup cancels pending writes and drops DTR.
Unconfirmed writer shutdown prevents further sessions.

Run ./lab selftest bridge to validate this behavior.

D-Modem can run under an ordinary Linux account.
The runner discovers the actual /dev/pts device
announced by the daemon instead of requiring the
privileged /dev/ttyDM symbolic link.

Unprivileged D-Modem startup uses normal scheduling
and a private runtime directory owned by the caller.
The PTY must belong to the caller and have mode 0600.

The existing privileged startup path remains supported.
No setuid binaries or extra device permissions are needed.

The D-Modem runner consumes the complete CRLF delimiter
of the CONNECT response before entering binary echo mode.

It does not flush the serial receive buffer after CONNECT.
Any immediately following binary payload is preserved,
including CR, LF and NUL bytes.

Automated D-Modem roundtrips provide the requested payload
size to the server. The runner echoes exactly that many
binary bytes, then validates the complete NO CARRIER
response separately.

The terminal response is recorded in hexadecimal and is
not counted as payload or echoed back to the remote modem.
Unexpected trailing bytes and missing hangup responses
fail the automated test.

Manual and standalone echo sessions retain their existing
unbounded behavior.

Run the environment checks with:

    ./lab doctor

This checks the local configuration and, when packet
capture is enabled and available, performs the live
loopback PCAP self-test.

Packet capture is optional and enabled by default.
Missing tcpdump, insufficient privileges and capture
failures do not prevent modem calls.

No environment variable or explicit disabling is needed
to continue without packet capture.

The doctor reports unavailable capture as a warning
and intentional disabling as a skipped check.

The explicit ./lab selftest pcap command remains strict
and returns a failure if packet capture is not functional.

Packet capture startup errors are preserved separately
from subsequent PCAP validation and cleanup errors.

No physical modem, SIP server or ATA is needed for
this capture self-test.

Running these checks as root does not establish that
ordinary-user capture permissions are sufficient.

Automatic upstream build dependency installation,
Asterisk provisioning and Windows bridge installation
remain separate preparation stages.


## Build prerequisites

Introduced in version 0.19.0-dev.

Inspect build requirements without changing the host:

    ./lab deps check all

Inspect or prepare a single software modem:

    ./lab deps check v90modem
    ./lab deps install v90modem

The supported component names are v90modem, libv90modem,
dmodem, binmodem and all.

Component names are case-insensitive. D-Modem and
d-modem are accepted aliases for dmodem.

The check command does not install packages or initialize
submodules. Missing prerequisites produce a nonzero
return status.

The explicit install command can install missing packages
through DNF, YUM or APT and initialize missing submodules
at their pinned revisions.

Other distributions can supply the reported dependencies
through their own package managers.

Existing submodule revisions are not replaced automatically.

The installation command does not enable additional system
repositories. Some development packages may require an
administrator to enable the appropriate distribution
repository.

Existing Rust toolchains are not replaced automatically.

The pinned BinModem revision requires Rust and Cargo 1.97
or newer because it uses isolate_lowest_one(), stabilized
in Rust 1.97.

If the distribution supplies an older Rust compiler,
install a supported toolchain using a trusted package
source or Rustup (https://rustup.rs/).

For an existing Rustup installation, for example:

    rustup toolchain install 1.97.1 --profile minimal
    rustup default 1.97.1
    export PATH="$HOME/.cargo/bin:$PATH"

Then repeat:

    ./lab deps install binmodem
    ./lab build binmodem

The ModemLab dependency installer does not download
Rustup or replace an administrator's existing toolchain.

BinModem requires development libraries for ALSA, PulseAudio,
PipeWire and a loadable libclang even for headless SIP builds.

The v90modem build uses its bundled PJProject and SpanDSP
sources and builds only the sip_v90_modem target.

PJProject configuration requires a C++ compiler even
when building the C-based SIP modem target.

The v90modem and libv90modem builds also require
utilities provided by diffutils.

The pinned v90modem upstream makefile explicitly links
ALSA, FFmpeg (avformat, avcodec, swscale and avutil),
Video4Linux and Opus on Linux.

ModemLab installs the corresponding development packages
rather than changing upstream source files, makefiles,
codec configuration or linker flags.

On RPM-based distributions, FFmpeg development packages
are requested through their pkgconfig capabilities.

Enterprise Linux distributions may require CRB and EPEL
to provide these development libraries. Enable the
appropriate trusted repositories before running:

    ./lab deps install v90modem

ModemLab does not enable third-party repositories
automatically.

The four modem implementations remain pinned, unmodified
upstream submodules. Build artifacts and generated build
configuration are produced by their own build systems.

D-Modem is configured without unused PBX modules, embedded
libraries or upstream tests, and builds the dmodemd target.

The BinModem upstream build uses its pinned Cargo lockfile.

The normal build command runs a prerequisite check but
never installs system packages automatically.

The prerequisite check is not a guarantee of successful
compilation: toolchain compatibility, transitive dependencies,
network access and upstream build errors remain subject to
actual build validation.

Run the dependency management tests without privileges:

    ./lab selftest deps


## Optional Asterisk integration

Asterisk is not required for the software checkpoint or
direct software-to-software interoperability tests.

Generate configuration fragments for an existing PBX:

    ./lab asterisk render ./generated-pbx --transport transport-udp

The specified transport must already exist in Asterisk
and use UDP. The output directory must not exist.

For a remote PBX, supply the reachable IPv4 address
of the machine running ModemLab:

    ./lab asterisk render ./generated-pbx --transport transport-udp --modem-host 192.0.2.20

The generator uses configured server extensions and
SIP ports instead of hardcoded dial numbers.

Generated endpoints use static contacts, PCMU,
disabled direct media, disabled session timers
and no fax or T.38 negotiation.

The generated dialplan is isolated from existing
contexts. Review all object names and extension
collisions before including its routes.

Only authorized ATA contexts should include the
generated modem routing context.

The generator does not create ATA accounts, modify
system configuration or reload Asterisk.

Review the generated INSTALL.txt for integration steps.

Physical calls and live Asterisk parsing remain separate
validation stages.


### Dedicated Asterisk configuration

Generate a dedicated loopback-only configuration:

    ./lab asterisk dedicated ./generated-pbx

Generate a dedicated PBX with two authenticated ATA accounts:

    ./lab asterisk dedicated ./generated-pbx --bind 0.0.0.0 --ata 101 --ata 102

The second example explicitly enables listening on all
IPv4 interfaces. Restrict SIP and RTP access to trusted
networks before deployment.

ATA account numbers are configurable and cannot collide
with software modem extensions.

Each account uses an independently generated random
password. Credentials are stored in private output
files, not in the generated manifest or command output.

The output directory and files have restricted permissions.
Do not commit the generated configuration to version control
or include private configuration in diagnostic archives.

Generating a new configuration creates new ATA passwords.

The default RTP range is UDP 12000-12100 and can be
overridden using --rtp-start and --rtp-end.

Dedicated configuration generation does not install,
start, reload or replace any system Asterisk instance.

Integration with an existing PBX remains available
through the asterisk render command.


### Optional containerized Asterisk

On a Linux host with a local Docker engine:

    ./lab asterisk container build
    ./lab asterisk dedicated ./runtime/pbx
    ./lab asterisk container start ./runtime/pbx
    ./lab asterisk container status
    ./lab asterisk container stop

Create the runtime parent directory before generation.

The image uses Ubuntu 26.04 and verifies the installed
Asterisk major version is 22. Package versions follow
the distribution repository at image build time.

The image contains no user credentials. Configuration
is mounted read-only and copied into the container
with permissions suitable for the unprivileged
Asterisk process.

The container uses Linux host networking, not a
separate Docker SIP NAT layer. SIP and RTP port
conflicts must be avoided.

The default dedicated configuration binds SIP to
loopback. Non-loopback binding requires the explicit
--allow-lan option on container start.

This option does not configure a firewall. Restrict
SIP and RTP to trusted peers before using an ATA.

Docker Desktop and WSL external network reachability
may require additional configuration.

An existing native or remote Asterisk remains
supported. Docker is never required for the normal
software checkpoint.

The container is removed when stopped. Generated
configuration remains on the host. Runtime container
logs and registration state are not persistent.

The stop command only manages containers carrying
the ModemLab Asterisk role label.


### Automated Windows bridge installation

For managed RFC2217 access from WSL with working
Windows interoperability:

    ./lab serial windows-install --port courier=COM3:7000

Use the real modem names, COM devices and TCP ports.
The corresponding Linux serial URLs and baudrates
must match the selected Windows mapping.

For an existing managed installation:

    ./lab serial windows-install

This prepares a fresh Windows kit, reuses the existing
serial mapping and activates the new kit after its
native Python environment has been validated.

The previous kit is retained. Native Windows Python
3.9 or newer must already be installed.

Validate the installed bridge without opening a
physical serial port:

    ./lab serial lease-test

See windows/README.md for details.


### Optional native Asterisk installation

Docker is not required.

To compile the reference Asterisk release directly
from its official source distribution:

    ./lab asterisk native deps
    ./lab asterisk native build
    ./lab asterisk native install
    ./lab asterisk native verify

The reference version is Asterisk 22.12.0 LTS.

The source archive is verified against the SHA-256
checksum published by the Asterisk download server.

The build uses Asterisk's bundled PJProject.

Installation is staged using DESTDIR and published
under runtime/asterisk-native/22.12.0/prefix.

The installation does not replace an existing system
Asterisk, install sample configuration, configure
systemd or modify the global linker cache.

Existing native installations are never overwritten.

Only the explicit dependency installation command
requires administrative package-manager privileges.

Build directories are retained for diagnosis.

The project directory must use a simple Linux path
without whitespace or shell metacharacters.

System repositories remain administrator-owned.

The native verify command checks the executable version
and the presence of the required SIP, RTP, dialplan and
codec modules. It does not start the PBX.

The dedicated configuration generator remains
independent of the chosen installation method.

Native service lifecycle and live SIP validation
are separate from native compilation.


### Native Asterisk lifecycle

After compiling and installing the native Asterisk:

    mkdir -p runtime
    ./lab asterisk dedicated ./runtime/pbx
    ./lab asterisk native start ./runtime/pbx
    ./lab asterisk native status
    ./lab asterisk native stop

The native installation and configuration commands
do not require Docker or systemd.

Run the native PBX under an unprivileged Linux account.

Non-loopback SIP bindings require explicit --allow-lan
on the start command. Restrict access to trusted peers
before enabling them.

Root execution is refused by default. The explicit
--allow-root option is limited to loopback testing.

The instance has separate configuration, control socket,
database, spool and log directories.

No global Asterisk CLI socket or service is used.

The native supervisor tracks the executable, PID,
process start time and Linux boot ID.

Instance files are retained after shutdown for
diagnosis. They may contain private ATA credentials.
Do not include these directories in diagnostic archives.

The original generated configuration is retained.
Regenerate or edit it separately before starting
a new instance.

Automatic startup at boot is not configured.
An administrator may manage the native instance
separately using their preferred service manager.
