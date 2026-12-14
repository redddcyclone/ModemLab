# Usage

[Home](../README.md) | [Quick start](quickstart.md) | [Capabilities](capabilities.md)

Operational manual for ModemLab 2.0.0. See [compatibility](compatibility.md)
for recorded results, [qualification](qualification.md) for native tests,
and the [historical record](history/v1.1.0-campaign.md) for experiment details.

## Commands and preflight

Follow [installation](installation.md) and run commands from the repository root.

```sh
./lab help
./lab status
./lab config check
./lab doctor
./lab capabilities
./lab provenance
```

| Command | Purpose |
| --- | --- |
| setup, deps check, deps install, build | Prepare infrastructure and backends |
| inventory | Host and backend inventory |
| profile MODEM | Inspect AT configuration |
| serial list, serial probe MODEM | Serial transport diagnostics |
| serial lease-test, serial map, serial kit, serial windows-install | Windows bridge management |
| run MODEM SERVER | Automated physical or direct software call |
| run manual SERVER | External modem server |
| client MODEM SERVER, server SERVER MODE | Standalone components |
| asterisk | Native/container PBX management |
| selftest, batch | Checkpoints and custom batches |
| protocol, line, network | Native qualification |
| v90-native, bin-native, library-api, interface, replay, analyze | Native backend suites and diagnostics |
| v90-clear, ppp-clear, v80, voice-data, services, textphone | Dedicated direct SIP fixtures |
| fax, bbs | Native document and terminal/file campaigns |
| native-frontends, x2-host | Original frontend access and query-first x2 staging |

Use the relevant command's `--help` for options. Provenance reports source
pins, binary hashes and local build receipts. Missing receipts mark builds
as unrecorded, not invalid; receipts do not attest clean-room builds.

## Automated physical and direct software calls

```sh
./lab run courier dmodem --mode v90 --size 64K
./lab run dmodem dmodem --mode v34 --error-control lapm --size 64K
```

The first requires a configured physical modem, ATA and SIP route. The
second uses direct SIP without Asterisk or physical hardware. All four
software backends can originate and answer. Consult the accepted route
inventory; matching requested software modes are required, but fallback
can still occur. Direct D-Modem calls clear inherited DSP_, SIP_ and
DMODEM_ variables before applying explicit profiles. Physical/manual
server environment behavior is unchanged. BinModem can bind wildcard
IPv4 sockets; use a trusted network.

## Advanced direct D-Modem profiles

Examples are independent calls. Do not combine options arbitrarily.

### Digital bearers

```sh
./lab run dmodem dmodem --mode clear --error-control raw --size 16K
./lab run dmodem dmodem --mode v110-9600 --error-control raw --size 4K
./lab run dmodem dmodem --mode v110-56000 --error-control lapm --size 16K
./lab run dmodem dmodem --mode clear-x75 --error-control auto
./lab run dmodem dmodem --mode clear-v120 --error-control auto
./lab run dmodem dmodem --mode v110-x75-9600 --error-control auto
./lab run dmodem dmodem --mode v110-v120-19200 --error-control auto
```

CLEARMODE and asynchronous V.110 require explicit RAW or LAPM;
56000 requires LAPM. X.75 and V.120 use auto. V.110 rates:
300, 1200, 2400, 4800, 9600, 14400, 19200, 28800, 38400, 56000 bit/s. Physical ISDN is not included in these profiles. See the dedicated PPP
commands below for bounded live sessions, not host network routing.

### Compression and MNP10

```sh
./lab run dmodem dmodem --mode v34 --error-control lapm --compression v42bis
./lab run dmodem dmodem --mode v34 --error-control mnp --compression mnp5
./lab run dmodem dmodem --mode v34 --error-control mnp --compression none --mnp10 native
./lab run dmodem dmodem --mode v34 --error-control auto --mnp10 upgrade
```

| Link | Explicit compression choices |
| --- | --- |
| LAPM | none, v42bis, v44, zstd, adc |
| MNP | none, mnp5, mnp7, v42bis |

Compression defaults to auto; explicit MNP requires compatible explicit
compression. MNP7 shares the native %C1 offer with MNP5; the negotiated
algorithm must be verified. MNP10 native requires MNP and none, upgrade requires auto
link and compression. MNP10 defaults to off. Pseudo-random benchmark
data does not establish compression ratios for compressible files.

### Cellular ETC

```sh
./lab run dmodem dmodem --mode v32bis --etc landline --error-control auto
./lab run dmodem dmodem --mode v32bis --etc cellular --error-control auto
```

ETC requires V.32bis, auto link/compression and MNP10 off. Default is
off. Direct calls do not establish physical cellular interoperability.

### V.92 training, FPE and MOH

```sh
./lab run dmodem dmodem --mode v92 --v92-training quick --error-control auto
./lab run dmodem dmodem --mode v92 --v92-training fpe-caller --error-control auto
./lab run dmodem dmodem --mode v92 --v92-training moh-caller-grant --error-control auto
```

Profiles: auto, full, short, quick, fpe-caller, fpe-answerer,
moh-caller-grant, moh-caller-deny, moh-answerer-grant, moh-answerer-deny.
Explicit profiles require auto link/compression, MNP10 and ETC off.
Only caller-grant recovered DATA in the original four-profile MOH
campaign. FPE does not establish actual rate shifts or persistent learned
parameters across calls.

### SIP media

```sh
./lab run dmodem dmodem --mode v34 --error-control lapm --srtp
./lab run dmodem dmodem --mode v34 --error-control lapm --sip-red 2
./lab run dmodem dmodem --mode clear --error-control lapm --sip-red 3 --sip-jitter 120
```

Requires V.34 or CLEARMODE and explicit LAPM. RED depth is 0 through 3
(0 means no explicit override), jitter is 20 through 1000 ms.
Plain RTP is the default transport. SRTP uses SDES; SDP and captures
may expose media keys. Read [security](security.md) before sharing.
Jitter configuration is not a measurement of end-to-end latency.

For native G.711 law and packetization profiles, use e.g.

```sh
./lab run binmodem binmodem --mode v34 --sip-law alaw --sip-ptime 10
./lab run libv90modem libv90modem --mode v90 --sip-law alaw --size 4K
```

The explicit law selector is scoped to library self-pairs and BinModem
with BinModem/D-Modem. Explicit packetization is BinModem self-pair only.
Library calls use fixed 20 ms packets. These options are not general
v90modem or D-Modem self-pair media selectors.

## Benchmark parameters

| Option | Meaning |
| --- | --- |
| --mode | Requested server modulation |
| --client-mode | Physical modem mode or matching software mode; default auto |
| --error-control | auto, raw, lapm or restricted mnp |
| --size | Payload bytes per direction |
| --rate | Offered payload rate in bits/s |
| --window | Maximum outstanding payload bytes |
| --seed | Deterministic payload generator seed |
| --timeout | Data-transfer timeout in seconds |
| --handshake-timeout | Connection timeout in seconds |
| --startup-timeout | Server readiness timeout |
| --idle-timeout | Inactivity timeout |
| --repeat | Independent call count |
| --delay | Delay between calls |
| --dial | Explicit physical dial string |
| --wait | Manual server wait/runtime |
| --peer-raw | Operator confirmation for manual BinModem RAW |
| --online-diagnostics | Provisional Agere ATI11 before hangup |
| --compression, --mnp10, --etc, --v92-training | Restricted direct-call profiles |
| --srtp, --sip-red, --sip-jitter | Restricted direct SIP media profiles |
| --sip-law | Explicit ulaw/alaw on library self-pairs or BinModem with BinModem/D-Modem |
| --sip-ptime | Explicit 10/20/30/40 ms RTP packets on BinModem self-pairs |
| --bin-mnp-class | Native BinModem MNP class ceiling (2, 3, 4) |
| --library-option | Repeatable role/mode-scoped native library option |
| --library-recovery, --library-cleardown | Scoped library recovery/termination fixtures |
| --isdn-auto-rate | D-Modem self-pair automatic V.110 receive rate (1200, 2400, 4800, 9600, 19200, 38400) |

Size suffixes are binary. 64K means 65,536 bytes.
4M means 4,194,304 bytes.

Rate suffixes are decimal. 16K means 16,000 bit/s.
A rate of zero means unlimited offered payload rate.

The rate limiter does not set the negotiated carrier speed.

## Modulation selection

Server and physical client modes are independent.

    ./lab run agere dmodem --mode v90 --client-mode v90

Requested modulation does not necessarily prohibit fallback.

The supplied USRobotics profiles currently use automatic
modulation selection. Explicit modes require appropriate
manufacturer-specific AT commands.

## Error control

    ./lab run courier dmodem --error-control lapm
    ./lab run courier dmodem --error-control raw

- auto: permit normal error-control negotiation.
- lapm: require verified LAPM operation.
- raw: require asynchronous operation without error control.
- mnp: direct D-Modem V.34 or selected BinModem self-pairs with compatible explicit compression.

Requested, applied and observed policies are tracked separately.

Explicit RAW is not available with the current libv90modem
integration.

Unexpected RAW bytes and corrupted payload remain test failures.

Physical automated BinModem RAW calls configure both endpoints.
Direct explicit RAW remains scoped to applicable D-Modem self-pairs.
LAPM is also available on selected native library and BinModem self-pairs;
consult the specific mode/control restrictions in [qualification](qualification.md).

Manual BinModem RAW operation requires an operator assertion:

    ./lab run manual binmodem --mode v34 --error-control raw --peer-raw

Configure the external caller for RAW before making that assertion.

## Repetition

    ./lab run courier dmodem --size 64K --repeat 3 --delay 10

Each call produces its own diagnostic archive.

A series archive contains results and nested call artifacts.

Failed negotiation does not necessarily stop a series.

Unconfirmed carrier loss, forced cleanup, missing artifacts
or uncertain physical teardown may stop further calls.

Resolve those conditions before dialing again.

## Endurance

    ./lab run courier dmodem --mode v90 --error-control lapm --size 4M --window 4096 --timeout 3600 --idle-timeout 120

At 28 kbit/s useful throughput per direction, the transfer
takes approximately 20 minutes.

The same payload is echoed back. This is a bidirectional echo
benchmark, not two independent data streams.

Allow sufficient disk space for verbose DSP logs, audio
recordings and captures.

## Manual operation

    ./lab run manual libv90modem --mode v90
    ./lab run manual dmodem --mode v90 --wait 300 --timeout 60

Manual mode does not open a physical serial interface.

The external client is responsible for dialing and testing
the connection.

Manual server success is not an independently verified
automated binary roundtrip. D-Modem manual echo does not detect carrier
loss; use the hold limit or Ctrl+C.

Standalone BinModem echo server:

    ./lab server binmodem v90 --echo

Without --echo, the runner uses the upstream SIP executable.

Use Ctrl+C to request interruption. Interrupted calls are
not successful benchmarks.

## Hardware profiles

Profiles are stored under config/profiles/.

    ./lab profile courier
    ./lab profile agere --mode v90 --error-control lapm

The supplied physical modem profiles restore active factory
settings before applying initialization commands.

They do not permanently save those settings to NVRAM.

Local configuration can override reset, initialization,
mode and diagnostic commands.

An empty reset_commands array disables the factory baseline.

Ensure physical DIP switches permit normal DTR and DCD control.

The Sportster uses S6=2 to reduce its blind-dial delay.

For ATAs requiring a dial terminator, add the following
option to the existing testing section:

    dial_suffix = "#"

The default is an empty suffix.

Explicit --dial values are used verbatim.

## Diagnostics

| Profile | Default post-call queries |
| --- | --- |
| usr-courier | ATI6, ATI11 |
| usr-sportster | ATI6, ATI11 |
| agere | ATI11 |
| generic | None |

Post-call queries require appropriate carrier and command-mode
conditions.

Supported ATI11 pagination is handled automatically.

Diagnostic collection status is independent of data integrity.

After a failed handshake, modem reports may describe a previous
successful call rather than the attempted connection.

Optional Agere online diagnostics:

    ./lab run agere dmodem --online-diagnostics

This opt-in feature remains provisional.

## Live logs

Native logs are displayed during normal calls.

Suppress console forwarding:

    MODEMLAB_LIVE_LOG=0 ./lab run courier dmodem

The D-Modem console filter suppresses repetitive sample and
symbol-level messages while retaining the complete raw log.

Restore unfiltered console output:

    MODEMLAB_DMODEM_RAW_LOG=1 ./lab run courier dmodem

The libv90modem bridge reports negotiation phases, V.8 menus,
line statistics, error-control state and disconnect information
through its upstream public API.

## Interpreting results

CONNECT alone is not proof of a successful data connection.

Automated success requires verified payload integrity,
successful server completion and confirmed teardown.

Requested error-control policies must also be satisfied.

Review client and server results independently to distinguish
training failures, corruption, protocol mismatches and
infrastructure errors.

Optional diagnostic and packet capture failures are reported
separately.

Measured useful throughput differs from negotiated carrier rate.

## Artifacts

Archives are stored under artifacts/ by default.

MODEMLAB_ARTIFACT_DIR overrides the output location.

Only dedicated ModemLab bundles are eligible for automatic archiving.
Archive validation occurs before source deletion.
Failed validation retains source files.

Captures using the any interface may observe the same UDP
datagram on multiple interfaces.

Account for duplicate observations when calculating RTP
packet loss, particularly under WSL mirrored networking.

## Batch validation

```sh
./lab batch --name checkpoint --suite
./lab selftest bridge
./lab selftest maintenance
./lab batch --name experiment -- ./lab run courier dmodem --repeat 3
```

See [qualification](qualification.md) for native tests and prerequisites,
[troubleshooting](troubleshooting.md) for failures, and [security](security.md)
before sharing diagnostic artifacts.

## Native operational and experiment reference

Use `./lab help` for the complete dispatcher and `./lab capabilities`
for the exact accepted direct route list. The following are independent
examples, not options that can be combined indiscriminately.

| Task | Command |
| --- | --- |
| Native V.32-family rate | `./lab run libv90modem libv90modem --mode v32bis-7200 --size 1K` |
| Native x2 digital test peers | `./lab run libv90modem libv90modem --mode x2 --size 4K` |
| Native switched V.23 | `./lab run libv90modem libv90modem --mode v23-half --size 128` |
| BinModem LAPM/V.44 | `./lab run binmodem binmodem --mode v34 --error-control lapm --compression v44 --size 4K` |
| BinModem MNP class | `./lab run binmodem binmodem --mode v32bis --error-control mnp --compression none --bin-mnp-class 3 --size 4K` |
| Library option | `./lab run libv90modem libv90modem --mode v34 --library-option no-3429 --size 4K` |
| Native synchronous V.110 | `./lab v90-clear v110-sync-9600` |
| Native digital PPP | `./lab ppp-clear all` |
| Native PPP over modem SIP | `./lab network sip chap --mode v34` |
| V.80 synchronous access | `./lab v80 all --mode v34` |
| Voice/data | `./lab voice-data all` |
| Textphone and supplementary services | `./lab textphone all`, `./lab services all` |
| Native fax controls | `./lab line fax-at --allow-fetch` |
| Fax document | `./lab fax document PAGE.pbm --profile audio` |
| Mixed-engine fax | `./lab fax interop PAGE.pbm --direction all` |
| Native BBS/file transfer | `./lab bbs all --mode v32bis` |
| Native frontend inventory | `./lab native-frontends list` |
| Native x2 host staging | `./lab x2-host render ./x2-python --extension 5553000 --implementation python` |
| Native protocol and circuit | `./lab protocol all`, `./lab line leased-4wire --allow-fetch` |
| Replay and diagnostics | `./lab replay fixtures`, `./lab analyze fixtures` |
| External native interfaces | `./lab interface all --allow-fetch` |
| Native upstream test lists | `./lab v90-native inventory`, `./lab v90-native fast`, `./lab bin-native all` |

Use auto error control unless the profile explicitly requires a different
policy. Many routes may fail or fall back. The native library x2/K56
self-pairs are digital test peers, not real analogue originators.
The framed V.110 fixture distinguishes continuous idle marks from
payload; generic raw echo is not equivalent. Native PPP sessions do
not install kernel interfaces, routes or a public dial-in service.
Frontend arguments after `--` are passed to the original program:
review its upstream help and security implications before using external
accounts or hardware. Consult [qualification](qualification.md) for
exact options, positive evidence and prerequisites, and
[historical results](release-status.md) for observed results.

## End-of-call summary

Each automated, manual or repeated call prints a compact summary after archive
creation, with connection status, native carrier reports, directional line
rates (caller perspective), verified bytes, payload throughput, hangup and
capture status. Missing or conflicting rate reports are shown explicitly;
requested rates and measured payload throughput are not negotiated line rates.
The complete JSON remains in the diagnostic bundle. To also print it on the
terminal, use `./lab run courier dmodem --mode v90 --json`.

### Bundle names and physical V.92 experiments

Call and managed serial bridge bundles identify the caller, answerer and
requested server modulation (for example,
`courier-to-v90modem-v92-20261213-131056.tgz`). Names use a timestamp and
only add a numeric suffix (such as `-02`) if the timestamped name is already
occupied. Failed attempts use the same naming policy; the requested mode
is not proof of the negotiated modulation. Non-call bundles keep their
purpose-specific prefixes.

The v90modem answerer offers PCM upstream by default in V.92 mode
for direct, physical, manual and PPP calls. Explicitly disable it for
a comparison with conventional upstream:

```sh
./lab run courier v90modem --mode v92
./lab run courier v90modem --mode v92 --no-pcm-upstream
./lab run manual v90modem --mode v92 --no-pcm-upstream
```

The offer does not force the peer to accept it or prove that PCM upstream
was negotiated. The call summary reports dial-to-CONNECT time (or time
until failed dial), carrier disagreements and observed V.92 stages.
Explicit native markers are recognized for D-Modem, BinModem, libv90modem
and selected v90modem fallback/long-training events; unrecognized events remain
"not reported" rather than being guessed. A failed data call can still
have positive Quick Connect or short Phase 2 evidence.

### Quick Connect with physical modems

```sh
./lab run agere dmodem --mode v92 --client-mode v92 --client-v92-qc quick --repeat 3 --preserve-training
./lab run agere dmodem --mode v92 --client-mode v92 --client-v92-qc full --v92-answer-training full
./lab run agere dmodem --mode v92 --no-factory-reset
```

The default is still a factory reset on each physical call. With
`--preserve-training` (requires repetition), the first call resets and
later attempts skip the factory-reset command list while reapplying
other initialization. `--no-factory-reset` skips that list on every
attempt, including the first. The serial connection is reopened and the
answerer process restarted per call; cache retention depends on firmware.
No AT&W or persistent firmware settings are written by these controls.

For the Agere controller-based profile, `--client-v92-qc` selects
`auto` (no change), `full` (+PQC=3), `phase1` (+PQC=1), or
`quick` (+PQC=0), followed by +PSS=0. The controller-based reference
manual table 122 documents both +PQC=2 and +PQC=3 as disabling short
training; a short-phase-2-only caller preset is therefore not offered.
Other physical modem profiles retain native defaults.

The independent `--v92-answer-training` option configures native
answerer switches for physical, manual or PPP V.92 calls, without imposing
a successful training outcome. D-Modem supports full/short/quick;
BinModem and libv90modem support full/quick (disable or accept Quick
Connect; no separate short-phase-2-only control is claimed). BinModem
uses BINMODEM_V92_QC, libv90modem uses its public NO_QC option for full.
The latter is an opt-out of QC, not a guarantee about every later phase.
v90modem has no verified explicit Quick Connect control in this integration.
The strict `--v92-training` profiles remain reserved for software
self-pairs. Support for a specific training offer does not guarantee that
the peer requests it or that a carrier will be established.

## Real dial-in PPP service

Unlike the bounded native PPP fixtures, the experimental `--ppp` option
hands the connected binary DTE to Linux pppd. It uses the existing Asterisk
extensions and the chosen modem backend. No upstream code is modified.

Prerequisites: Linux with pppd (the distribution's `ppp` package), working
kernel PPP support and `/dev/ppp`, the normal ModemLab SIP setup, and
privilege to run pppd. On WSL2 the kernel/device requirement must be checked
first. Installing the userspace package alone does not add kernel support.
As a normal user, run `sudo -v` in the same terminal before starting the
server; only pppd is elevated. The service fails if authorization is missing.
If a long wait or repeated calls exhaust sudo's credential lifetime, refresh
it or use an administrator-configured privilege policy. No automatic package
installation or sudoers changes are made.

For a first isolated lab call, without authentication:

```sh
sudo -v
./lab server libv90modem v90 --ppp --ppp-auth none --seconds 600
```

The remote client uses ordinary dial-up PPP; dial the configured extension.
The defaults are local IP 10.77.0.1 and peer IP 10.77.0.2. Ping 10.77.0.1
from the caller once IPCP is established. Do not use unauthenticated mode
on an externally reachable line or a host with unrestricted forwarding.

All four answerers expose the same interface (select a mode supported by
the corresponding runner):

```sh
./lab server dmodem v90 --ppp
./lab server v90modem v90 --ppp
./lab server libv90modem v90 --ppp
./lab server binmodem v34 --ppp
```

BinModem requires rebuilding its external adapter after this change:
`./lab build binmodem-echo`. The libv90modem bridge is compiled on invocation.
The other two use their existing serial data paths.

CHAP is the default; choose PAP with `--ppp-auth pap`. Set up the matching
root-owned `/etc/ppp/chap-secrets` or `/etc/ppp/pap-secrets` using sudoedit.
Example entry (replace the password with a dedicated test-only password):

```text
modemlab-user modemlab "replace-this-test-password" 10.77.0.2
```

Use that username/password on the dial-up client. Secrets are not passed
in argv, written by ModemLab, or added to its bundles. The host's existing
pppd configuration and ip-up/ip-down hooks still apply. Audio/PCAP
recordings can contain actual PPP traffic and PAP credentials: treat
them as private. Use separate test credentials and do not publish bundles.

Options:

- `--ppp-local 10.77.0.1 --ppp-peer 10.77.0.2`: point-to-point IPv4 addresses.
- `--ppp-dns 1.1.1.1 --ppp-dns 8.8.8.8`: optional DNS addresses offered by IPCP.
- `--seconds 600 --hold 3600`: answer/training and session time limits.
  BinModem's seconds limit covers the entire native process, including the call.
- `--ppp-repeat 5`: sequential calls, restarting the selected answerer
  after each successful session. Stops on failure or interrupt.
- The original echo/smoke modes remain separate. Only ordinary asynchronous
  full-duplex modem modes are accepted, not synchronous or half-duplex bearers.

A successful modem CONNECT is not proof that PPP worked. Look for the
live `[PPP] UP` line, the local/peer IPv4 addresses, interface, pppd exit
code and archived `pppd.log` and result.json. A session is not reported
successful without matching IPCP addresses. End reasons are reported
separately; this is not an automatic end-to-end internet reachability test.

### Internet access and NAT

The PPP link provides real kernel IP connectivity; it does not automatically
change the default route, forwarding, firewall or NAT configuration.
For internet access, the Linux host must route traffic from the PPP peer
to an upstream network, with a return route or source NAT, and allow
the corresponding traffic in its firewall. Configure this explicitly
for your local network and firewall, limiting access to the intended
peer and using authenticated dial-in. Avoid opening the LAN indiscriminately.
WSL networking adds its own Windows-side routing constraints.

The automated selftest (`python tests/ppp_server_selftest.py`) verifies
configuration, evidence parsing and the bidirectional binary descriptor
handoff using a stand-in process. The separate PPP adapter experiment
workflow compiles the C and Rust adapters and runs an actual pppd-to-pppd
IPCP/ping test in isolated Linux network namespaces when the runner has
kernel PPP support. That kernel test does not validate physical modem
interoperability. Test actual IPCP, ping and disconnect with the selected
answerer before relying on it.

## Native answerer controls with external modems

The same native configuration switches used by direct software calls can now
be requested on an external answerer through `lab run` (physical or manual)
and `lab server`. These configure the answerer, not the remote modem.

```sh
./lab run agere dmodem --mode v34 --error-control mnp --compression mnp5
./lab run agere binmodem --mode v34 --error-control mnp --compression none --bin-mnp-class 3
./lab run courier libv90modem --mode v90 --error-control lapm --compression v44
./lab run manual dmodem --mode v32bis --etc cellular
./lab run manual dmodem --mode v34 --error-control mnp --compression none --mnp10 native
./lab run courier libv90modem --mode v90 --error-control lapm --library-recovery retrain --size 64k
./lab run manual libv90modem --mode v92 --library-option no-qc
./lab run manual binmodem --mode v34 --sip-law alaw --sip-ptime 30
```

The caller must support compatible settings. Explicit physical MNP is
currently available on the Agere controller-based profile (AT\\N2);
USR-specific MNP selection is not assumed. The selected error-control policy
is still checked as before. External D-Modem compression/ETC/MNP10 and
library option/recovery/compression observations remain visible in the
result independently of binary data success. Native failures are experiment
results, not release qualification.

For arbitrary native AT configuration without editing profiles or patches:

```sh
./lab run agere dmodem --mode v92 --client-at 'AT+PIG=0' --client-at 'AT+PQC=3' --answer-at 'ATS117?'
./lab run manual v90modem --mode v90 --answer-at 'AT+MS?'
./lab server dmodem v34 --answer-at 'ATS46?'
```

Repeat either AT option for multiple single-line commands. Commands run in
order after the built-in negotiation configuration, before dialing or
answering. Caller mandatory serial control settings are applied last.
Custom commands can change or invalidate selected policies; use commands
appropriate to the hardware, and avoid storing settings with AT&W unless
intended. Commands and responses are included in diagnostic bundles.
G.711 law and packetization settings apply to the answerer SIP leg; the
SIP peer (for example Asterisk) also needs compatible media configuration.

### Public libv90modem DSP configuration

```sh
./lab run courier libv90modem --mode v92 --library-answer max_up_bps=48000 --library-answer max_down_bps=45333
./lab run manual libv90modem --mode v90 --library-answer max_tx_code=23 --library-answer tx_level=2500
./lab server libv90modem v92 --library-answer qc_level_db10=-120
./lab run libv90modem libv90modem --mode v34 --library-caller send_ci=1 --library-answer echo_delay=-1
```

Use `--library-answer FIELD=VALUE` and, for a libv90modem software caller,
`--library-caller FIELD=VALUE`. The following public configuration fields
are exposed; omission preserves the adapter's mode-specific defaults.

| Field | Values / applicability |
| --- | --- |
| tx_level | 0..16384, native RMS units outside PCM modes |
| max_tx_code | 0..31, V.90/V.92 answerer downstream power code |
| max_down_bps | 0..60000, native transmit ceiling (0 = no ceiling) |
| max_up_bps | 0..60000, native receive ceiling (0 = no ceiling) |
| echo_delay | -1 (native measurement) or 0..4000 samples |
| send_ci | 0/1, software caller only |
| k56_shift | 0..23 symbols, K56flex answerer |
| qc_level_db10 | 0 or -95/-120/-150/-180, V.92 answerer |

The native max_down/max_up fields describe transmit/receive from the local
library role; their real-world direction reverses on a software caller.
Actual applicability and clipping are defined by the upstream, not guaranteed
by the CLI. Native configuration is recorded in the bridge log. The G.711
adapter does not claim to bypass quantization.

### BinModem PCM upstream and software AT commands

BinModem's upstream PCM-upstream default is off. Explicitly request the
native PCM offer on either software endpoint without changing that default:

```sh
./lab run courier binmodem --mode v92 --bin-answer-pcm-upstream on
./lab run binmodem binmodem --mode v92 --bin-answer-pcm-upstream on --bin-caller-pcm-upstream on
./lab run binmodem binmodem --mode v92 --bin-caller-qc always
```

The PCM controls accept auto/on/off. Caller QC accepts auto/off/always;
always requests the upstream short start-up even without a learned memo,
rather than claiming that a profile was saved. Auto leaves the upstream
environment/default intact.

Extra AT commands are also available for software D-Modem, v90modem and
BinModem endpoints. Use `--client-at` and `--answer-at` on the desired
role. BinModem applies its mandatory binary-mode safety settings last.

```sh
./lab run dmodem dmodem --mode v90 --client-at 'AT+MS?' --answer-at 'ATS117?'
./lab run courier binmodem --mode v92 --answer-at 'AT+MS?'
```

### Native DSP overrides without modifying the adapters

For experimental upstream DSP settings not covered by a named option, use
repeatable `--answer-dsp KEY=VALUE` and `--caller-dsp KEY=VALUE`:

```sh
./lab run agere dmodem --mode v92 --answer-dsp DSP_V92_SHORT2=0
./lab run courier v90modem --mode v92 --answer-dsp ME_V92_PCM_UPSTREAM=1
./lab run binmodem binmodem --mode v92 --caller-dsp BINMODEM_V92_QC=always
```

Only native DSP prefixes are allowed (D-Modem DSP_, v90modem ME_/VPCM_/V90_/V92_,
BinModem BINMODEM_). The adapter owns the transport, PCM role, framing and
capture paths. Explicit overrides take precedence over named DSP settings;
use documented upstream keys and inspect the native log. A forwarded setting
does not imply that the upstream recognizes it or that negotiation succeeded.
The selected settings are stored in the plan or server result.

### Additional native v90modem and HST controls

```sh
./lab run agere v90modem --mode v34 --error-control mnp --compression mnp5
./lab run courier v90modem --mode v90 --error-control lapm --compression v42bis
./lab run courier libv90modem --mode hst --library-option no-v8 --library-option hst-adapt
./lab server libv90modem hst --library-option hst-fwd-full --library-option hst-full-level
```

The v90modem compression controls set +DS, +DS44 and +MNP5; the native AT
readback is logged. Library NO_V8 and HST options are the public native
flags, not a different HST implementation. Use compatible peers.

### External DTE applications (all four answerers)

```sh
./lab server dmodem v34 --dte-command 'cat' --seconds 600
./lab server v90modem v90 --dte-command '/absolute/path/to/bbs' --hold 3600
./lab server binmodem v32bis --dte-command '/usr/bin/sz /absolute/path/file.bin'
./lab server libv90modem v34 --dte-command '/usr/bin/rz'
```

This uses the existing external binary DTE transport used by PPP, with
a user-selected local program in place of pppd. It does not run a shell,
elevate privileges, implement a BBS or duplicate ZMODEM. The program
receives binary modem data on stdin/stdout; stderr is archived. Use
absolute file paths, programs that support a noninteractive stream, and
a trusted isolated lab. Remote callers can interact with the chosen
program with the permissions of the lab user. Never attach an
unauthenticated shell or expose a sensitive file. The application runs
only after DATA; success requires a clean application exit and native
session completion. Carrier loss and interruption are reported.
This is a one-call asynchronous byte-stream service, not a V.80/fax
control channel or an interactive AT terminal.

### Operational SIP media controls

```sh
./lab run courier v90modem --mode v90 --sip-law alaw --sip-ptime 10
./lab run v90modem v90modem --mode v34 --sip-law ulaw --sip-ptime 10
./lab server v90modem v92 --sip-ptime 20
./lab run manual dmodem --mode v34 --answer-sip SIP_V150=yes
./lab run dmodem dmodem --mode v34 --answer-sip SIP_TCP=yes --caller-sip SIP_TCP=yes
./lab server dmodem v34 --answer-sip SIP_RED=2 --answer-sip SIP_JITTER=120
```

v90modem uses its native SIP_FORCE_PCMU/PCMA and --rtp-ptime settings.
Law is reported from native codec markers; packetization is a local
request, not claimed as observed without RTP evidence. Explicit G.711
options are not for CLEARMODE, V.91, V.110 or V.120.

D-Modem accepts repeatable native SIP overrides for SIP_TCP, SIP_RED,
SIP_JITTER, SIP_L16, SIP_T38, SIP_V150, SIP_V152, SIP_SRTP and
SIP_CLEARMODE. These deliberately override the usual lab media defaults.
The peer/PBX must support the requested protocol. Enabling a listener
transport does not force the peer or outbound URI to select it. This
does not provision a gateway or claim that modem relay was negotiated.

### Native multiline v90modem service

```sh
./lab multiline --lines 4 --mode v90 --sip-port 5090 --rtp-port 20000 --recycle
```

The upstream supervisor owns its process-isolated line workers. The
runner uses the configured v90modem bind address, prints individual
SIP/RTP ports and private control/DATA PTY paths, and archives supervisor
logs and optional capture when stopped. Configure the PBX to distribute
calls to SIP ports 5090 through 5093 in this example. RTP bases advance
by 100 per worker. Use a trusted isolated network; the listener is
unregistered and does not authenticate arbitrary SIP peers.

The external DTE application owns the DATA stream: this is not the
single-call echo/pppd runner. With --recycle, reopen PTY paths after the
worker is recreated. Omit --seconds for indefinite operation. The native
frontend command also follows the checked-out upstream revision rather
than rejecting an updated submodule solely because it differs from a
historical campaign pin; Cargo builds remain revision-specific.

### Native BBS with physical callers

```sh
mkdir -p "$HOME/modemlab-bbs"
./lab server binmodem v34 --bbs-dir "$HOME/modemlab-bbs" --seconds 600 --hold 3600
```

Dial the configured BinModem extension from a terminal on the physical
modem. This invokes the upstream `modem-sip --bbs` implementation, with
its own screens, chat and ZMODEM downloads from the board directory.
The board directory is user-managed and may be modified by the native
BBS; it is not copied wholesale into the experiment bundle. The runner
handles one native session per invocation. Native login is a demonstration,
not access control: do not publish the listener to an untrusted network.
It is an alternative to echo, pppd and external DTE commands. Native
`--answer-at`, DSP, G.711 and packetization controls can still be used;
explicit ModemLab link/echo qualification profiles are not used in BBS mode.

### Interactive native AT and textphone console

```sh
./lab console dmodem --mode v92 --peer-host 127.0.0.1
./lab console v90modem --mode v90 --listen --rings 1
./lab console dmodem --textphone tty --listen --rings 1
./lab console dmodem --textphone minitel --peer-host 127.0.0.1
./lab console v90modem --mode v92 --at 'AT+PQC=0' --external
```

The console starts the actual modem and keeps its DTE open. Type ATD/ATA
and subsequent native commands yourself. It does not send a fixed payload
or impose a successful carrier. D-Modem uses one command/data PTY; v90modem
has separate control and data channels. Ctrl-] followed by c or d selects
the outgoing channel; Ctrl-] q quits; Ctrl-] ] sends a literal Ctrl-].
Use --external for a terminal program or file-transfer application (e.g.
ZMODEM) that needs the raw PTY without the console escape keys or display
annotations. The application owns the stream; the runner does not read
the PTY in external mode. Reopen the PTYs only while the console is alive.

The D-Modem V.18 presets select native MV18S/MV18R/MBAUDOT settings,
including tty, tty50, telex, EDT, DTMF, V.21, Minitel, Bell 103 and
V.18 auto. The remote modem must offer a compatible protocol.
--listen enables answering; --rings 1 enables native auto-answer.
Without --rings, answer manually. --peer-host/--peer-port default to
the configured Asterisk, --bind-address defaults to the configured
backend bind address. D-Modem accepts SIP from the specified IPv4 peer.
v90modem uses an unregistered account and trusts the isolated lab network.
--at, --dsp and --sip are repeatable native options; --sip is D-Modem only.
Use --record-terminal to archive the typed and received bytes explicitly;
SIP/PCM capture remains controlled by the normal capture settings.
No automatic MOH timing or binary file-transfer protocol is added by the
console: it exposes the native command and data channels.

### Native hardware and service consoles

```sh
./lab console dmodem --service sms --listen --rings 1 --external
./lab console dmodem --service contactid --external
./lab console dmodem --service dsvd --dsvd-audio 'your-local-audio-command'
./lab console dmodem --service voice --external
./lab console dmodem --service fax-2 --listen --rings 1 --external
./lab console v90modem --service fax-2.0 --external
./lab console dmodem --usb auto --mode v92
./lab console dmodem --alsa hw:1 --rate 9600 --leased 4 --at 'AT+MS=V29'
./lab console dmodem --usb auto --rate 96000 --leased 2 --at 'AT+MS=VWB'
./lab console dmodem --misdn 0 --misdn-msn 1234 --mode clear --listen --rings 1
```

These options configure the real native modem, not a fixture. For SMS, Contact ID,
voice and fax, use the upstream DTE protocol or an external application. Fax
classes are backend-specific: D-Modem 1/2/2.0 and ZyXEL class 6; v90modem
1/2.0/2.1. v90modem uses its native split control/DATA PTYs, not a newly
implemented conventional single-port fax modem. The console does not convert
PDFs into fax pages. For ASVD/DSVD the optional trusted local command reads
received speech on stdin and writes transmitted speech on stdout, raw mono
signed 16-bit little-endian at 8 kHz. It is executed by D-Modem; do not pass
untrusted commands. Native speaker output is available via `--speaker`.
Hardware transports use native ALSA/USB/mISDN, with their existing driver,
permissions and electrical requirements; do not connect a bare sound card to a
telephone line. Native hardware sessions do not run a SIP capture. The bundle
retains native logs and any recordings produced upstream. `--at` remains
available for arbitrary native modulation, framing and service controls.

### BinModem operational native frontends

Use `--build` before the subcommand to build its original executable (omit it
on later launches). Cargo's isolated target follows the checked-out upstream.
The GUI build requires native graphical dependencies; no dependencies are
installed automatically. These commands are real sessions, not fixed fixtures.

```sh
./lab binmodem --build devices
./lab binmodem audio --in 'Virtual Cable' --out 'Virtual Cable'
./lab binmodem --build dial-in --in 'Virtual Cable' --out 'Virtual Cable' --carrier V34 --user guest
./lab binmodem dial-in --in 'Virtual Cable' --out 'Virtual Cable' --carrier HST --bbs localhost:2323
./lab binmodem com 5000 --telnet-in 2323
./lab binmodem --build sip --accounts ./sip.txt --account trunk --at 'AT+MS=V92' --at 'ATD1234' --memos ./v92-memos.txt
./lab binmodem sip --accounts ./sip.txt --account trunk --at 'AT+MS=V34' --answer --bbs ./board --seconds 3600
./lab binmodem gui --accounts ./sip.txt --sip trunk --at 'AT+MS=V34'
./lab binmodem gui --sip trunk --fax
./lab binmodem telnet localhost:2323
```

Audio uses native device names. The headless dial-in frontend offers native
login and PPP (PAP/CHAP or login first) and ICMP; its BBS gateway is an
alternative to PPP. Passwords passed as native command-line arguments may be
visible to local processes. Use disposable lab credentials. The COM frontend
binds to loopback by default; its native DOSBox nullmodem framing carries
control signals, while `--transparent` does not preserve carrier indication.
Telnet is not encrypted. Use trusted lab networks.

The SIP runner uses the actual named upstream account, so registrar, trunk,
UDP/TCP, codec and packetization settings belong in that file. It supports
native script AT lines, BBS, fax options, recordings and persistent V.92
memos. It inherits upstream time limits and exit status. For fax, the native
`--page` accepts a 1728-pixel-wide P4 PBM; provide the fax class and dial AT
commands yourself. No fixed transfer is required by ModemLab.

The GUI launcher opens the original network, terminal, fax and transfer
interfaces. The complete HTTP/HTTPS proxy, direct/far-end routing and
bidirectional file transfers are operated in the native GUI, not the
headless dial-in runner. The GUI's Fax tab handles its native PDF/PNG formats.
This CLI entry point does not imply that GUI-only switches have headless APIs.

### libv90modem explicit RAW and MNP answering

```sh
./lab run libv90modem libv90modem --mode v22bis --error-control raw
./lab server libv90modem v32bis --error-control raw
./lab server libv90modem v22bis --error-control mnp
```

RAW uses native V.14 8N1, with V.8 disabled on the legacy answerer.
It is selectable for V.21, Bell 103/212A, V.22/V.22bis, V.32/V.32bis
and constant/reversed V.23 profiles. Explicit RAW on modes requiring
V.8/QC is excluded; auto/HST/half-duplex paths are unchanged. Configure
a manual caller for matching RAW operation. MNP uses native answering
LR detection, without async fallback; only actual MNP satisfies the
requested policy. V.22, V.22bis, V.32, V.32bis and V.34 are selectable.
Generic native MNP cannot originate; HST XID is a separate existing
path. No MNP compression setting is claimed. Negotiation and transfer
success remain experimental outcomes.

### Live libv90modem link controls (Linux/WSL)

While a native libv90modem call is active, use another terminal:

```sh
./lab library-control list
./lab library-control PID status
./lab library-control PID break inseq 10
./lab library-control PID break expedited 10
./lab library-control PID retrain
./lab library-control PID renegotiate
```

Replace PID with an active bridge PID, also printed in the native call log.
The control channel is a same-UID local Linux socket, separate from DATA and
G.711. Commands execute at audio block boundaries; native return codes are
reported immediately. OK means the library accepted the request, not that a
peer completed it. Received breaks are logged at the native read boundary,
not injected as bytes. Destructive breaks may discard queued data; use
`break destructive LENGTH` only when intended. `abort` aborts the EC endpoint
and terminates the bridge without orderly release; a failed call is expected.

`gap FIRST_SAMPLE COUNT`, `slip DELTA AT_SAMPLE` and
`hint APPROX_DELTA AT_SAMPLE` submit actual host observations to the native
line APIs. Sample positions are the bridge's 8 kHz sample count (see status);
these commands do not insert/drop audio or fabricate a network impairment.
The native API determines whether reports are applicable. An approximate
zero hint denotes unknown displacement. The bridge also reports its real
LAPM/MNP counters to native decision diagnostics during calls.

### Fine-grained native libv90modem error-control configuration

The existing repeatable `--library-answer FIELD=VALUE` and
`--library-caller FIELD=VALUE` switches also accept the public EC fields.
For example:

```sh
./lab run libv90modem libv90modem --mode v34 --error-control lapm \\
  --library-answer lapm_k_rx=16 --library-caller lapm_k_tx=16 \\
  --library-answer lapm_fcs32=0 --library-caller lapm_fcs32=0
./lab server libv90modem v32bis --error-control mnp \\
  --library-answer mnp_framing=2 --library-answer mnp_k=4
./lab server libv90modem v34 --library-answer mnp_enable=1
```

All values are integers, with flags 0/1. Defaults remain native. The full
list (names correspond to the native structure, flattened with underscores):

| Field | Range |
| --- | --- |
| `ec_detect` | 0..1 |
| `ec_fallback` | 0..1 |
| `ec_t400_ms` | 0..2147483647 |
| `ec_establish_ms` | 0..2147483647 |
| `ec_comp_policy` | 0..2 |
| `lapm_use_xid` | 0..1 |
| `lapm_k_tx` | 1..32 |
| `lapm_k_rx` | 1..127 |
| `lapm_n401_tx` | 1..256 |
| `lapm_n401_rx` | 1..256 |
| `lapm_fcs32` | 0..1 |
| `lapm_v42bis_tx` | 0..1 |
| `lapm_v42bis_rx` | 0..1 |
| `lapm_v42bis_p1` | 512..2048 |
| `lapm_v42bis_p2` | 6..250 |
| `lapm_v44_tx` | 0..1 |
| `lapm_v44_rx` | 0..1 |
| `lapm_v44_p1_tx` | 256..2048 |
| `lapm_v44_p1_rx` | 256..2048 |
| `lapm_v44_p2_tx` | 32..255 |
| `lapm_v44_p2_rx` | 32..255 |
| `lapm_v44_p3_tx` | 512..8192 |
| `lapm_v44_p3_rx` | 512..8192 |
| `lapm_t401_ms` | 1..2147483647 |
| `lapm_t403_ms` | 0..2147483647 |
| `lapm_n400` | 1..2147483647 |
| `mnp_enable` | 0..1 |
| `mnp_k` | 1..8 |
| `mnp_n401` | 1..256 |
| `mnp_opt` | 0..3 |
| `mnp_framing` | 2..3 |
| `mnp_t401_min_ms` | 500..60000 |
| `mnp_n400` | 1..255 |

MNP enable is available on conventional MNP answerers in automatic policy;
explicit MNP already enables it. The HST path retains its own link policy.
RAW has no EC endpoint controls. Fallback cannot override a required
protocol; detection cannot override MNP/HST or V.92 Quick Connect.
Directional compression flags require automatic compression selection.
`ec_comp_policy` is the native encoder policy (0 automatic, 1 always,
2 never); it does not force a peer's compression negotiation. XID initiation
is caller-only, establishment timeout answerer-only. The native library
validates remaining parameter combinations. Values are reapplied at carrier
connection rather than lost when the EC endpoint is reset. The existing
`--library-option decision-events` also drains native decision records into
call logs (including shadow decisions, which are not actual actions).

### Persistent native v90modem profiles

```sh
mkdir -p "$HOME/.config/modemlab"
chmod 700 "$HOME/.config/modemlab"
./lab console v90modem --mode v34 --profile "$HOME/.config/modemlab/v90.conf"
```

On the control PTY, configure your AT settings and use `AT&W0` to save
profile 0, `AT&Y0` to choose it at power-on, `ATZ0` to recall it,
`AT&V` to inspect and `AT&F` to restore factory settings. Profile 1 is
also supported. A .json suffix selects the native JSON writer; the upstream
loads and validates either format. A missing file is allowed; native save
commands create it. Stored numbers use the native &Z/+ASTO implementation.
The profile is intentionally outside the transient bundle (use a private
location and one active modem per profile file). With --profile, ModemLab
skips its usual AT initialization, leaves S0 untouched unless --rings is
explicit, and does not force E/Q/V, +MR or +MS. --mode and --handshake still
set the native factory/startup defaults; stored settings can override them.
The --listen switch still selects the network role, independently of S0.
A quiet/numeric profile may not be compatible with the automatic --at or
--rings command helper; use the interactive control PTY in that case.

### Native V.91 negotiation controls

```sh
./lab console v90modem --mode v91 --v91-transparent request
./lab console v90modem --mode v91 --listen --rings 1 --v91-transparent require
./lab console v90modem --mode v91 --v91-control-channel off --v91-specify-dil
./lab console v90modem --mode v91 --v91-stepdown-ms 0
```

Transparent request may fall back to non-transparent V.91; require sets
INFO bit 41 and clears down if the peer refuses. A grant needs both native
CP grants and an unrestricted codeword-exact channel. Do not assume 64k
transparent mode will work through an analogue ATA or transcoding path.
The existing run/server DSP flags expose the same upstream values for
noninteractive calls, e.g. --answer-dsp ME_V91_TRANSPARENT=1 and
--caller-dsp ME_V91_SPECIFY_DIL=1. Native controls are requests, not a
claim of negotiated mode or successful transfer.

### Native V.54 / V.250 diagnostic operations

Use `./lab console v90modem --mode v34` (or --external) and establish a
call. The split control PTY remains in command mode. Use `AT+TLDL=1`
for the local digital interface loop, then DATA on the data PTY. Send
`AT+TLDL=0` to restore the normal routes. To invoke the upstream finite
BER/block-error controller while the loop is active, issue
`AT+TTER=3,511,100,1`, query progress with `AT+TTER?` and counters with
`AT+TNUM?`; stop with `AT+TTER=0`. `AT+TSELF=1` / `AT+TRES?`
invoke/read the native partial self-check, also available while idle.
These operations are native, not ModemLab test cases. The local digital
loop and its error controller do not measure the SIP/remote-modem path.
For the V.91-specific loop 3 on a connected V.91 call, the native &T3 and
&T0 controls request activation/deactivation; the native implementation
can refuse them. Remote digital and generic analogue loops are not claimed.

### Native D-Modem PBX frontends

```sh
./lab pbx list
./lab pbx build dmodem-ari
./lab pbx run dmodem-ari --config /path/to/dmodem.conf --verbose
./lab pbx build dmodem-ari-diag
./lab pbx build app_dmodem --define ASTERISK_INCLUDE_DIR=/usr/include
./lab pbx build codec_clearmode
./lab pbx build mod_dmodem
./lab pbx build freepbx_module
./lab pbx stage dmodem-ari ./ari-stage
```

Builds use the checked-out D-Modem and a separate build directory per
revision and target, with upstream tests disabled. The native build still
needs its own dependencies and PBX headers where applicable. No package
installation, PBX reload, configuration replacement or service enablement
is automatic. Stage uses native CMake install components with DESTDIR,
not the live system. The ARI frontend runs alongside the local Asterisk;
configure its ARI user, URL, application and Stasis dialplan using the
upstream docs. The diagnostic ARI/module variants expose native live stats.
Asterisk's app_dmodem binary is for local use only per upstream licensing;
prefer ARI when distributing a solution. The FreePBX package path is printed;
its native UI and fwconsole commands remain in FreePBX, not reimplemented.

### V.80 operational DTE

```sh
./lab console dmodem --mode v34 --service v80 --external
./lab console dmodem --mode v32bis --service v80 --listen --rings 1 --external \\
  --v80-esa 2,0,0,0,1,0,22,22 --v80-itf 383,128,0
```

The external application owns the binary PTY and native EM shielding,
transparent SYN/hunt, framed HDLC and in-band rate/retrain/control codes.
+ESA accepts eight native values, +ITF three; the modem validates supported
combinations. The session starts transparent; the external DTE switches
sub-mode using upstream V.80 codes. No fixed frames or payload required.

### Operational x2 host preparation

```sh
./lab x2-host prepare ./x2-ari --extension 5553000 --pbx ari
./lab x2-host prepare ./x2-asterisk --extension 5553000 --pbx asterisk --implementation go
./lab x2-host prepare ./x2-fs --extension 5553000 --pbx freeswitch
```

Prepare follows the clean tracked checkout, copies/builds the original
host and writes PBX-specific profile/dialplan snippets. Unlike the legacy
render qualification command, prepare does not run a synthetic exchange.
Use only a dedicated lab extension and merge snippets into the existing
configuration (FreeSWITCH profile and extension XML fragments). ARI uses
Stasis and the configurable --ari-app name; app_dmodem uses DModem().
The native menu first queries the Courier; applying a feature change is
an explicit caller operation. It requires native PBX exec/control support,
LAPM, compatible firmware and feature-upgrade permission on the Courier.
No changes are applied during preparation. Set service-user permissions
for the host and log before activating the dialplan; firmware and NVRAM
changes remain entirely the upstream host's responsibility.

### Native BinModem V.34 and modem-on-hold controls

The operational BinModem frontends accept named native V.34 MP requests:
```sh
./lab binmodem audio --in 'Virtual Cable' --out 'Virtual Cable' \\
  --v34-trellis 32 --v34-nonlinear off --v34-precoding off
./lab binmodem gui --sip trunk --v34-trellis 64 \\
  --v34-expanded on --v34-auxiliary on --v34-link-actions off \\
  --at 'AT+MS=V34'
./lab binmodem gui --sip trunk --moh on --moh-grant 5 --at 'AT+MS=V92'
```

Trellis, nonlinear encoding, expanded shaping and precoding are native
process environment controls on audio, COM, dial-in, SIP and GUI. S75/S76
and +PMH/+PMHT are native AT settings, injected before the user's --at
lines on SIP and GUI. In the interactive audio AT console, type the same
AT commands manually. Settings are requests, not proof of a negotiated
feature. With the auxiliary channel active, the native modem exchanges
link reports; no arbitrary application auxiliary-byte interface is claimed.
In a native interactive V.92 session, use guarded +++ then AT+PMHR to request
hold, AT+PMHF while held, and ATO to return. The grant code 0 refuses, 1..13
are the native V.92 codes. The headless SIP runner's --hold is a call-duration
setting, not an automatic modem-on-hold action. Upstream MOH limitations
remain, including return through retrain rather than Phase 1.

### Read-only USRobotics x2 feature query

```sh
./lab console dmodem --mode v34 --service x2-query --listen --rings 1
```

Dial the console's SIP listener from the physical modem using a configured
PBX route. The native AT+ES=3,3,5 and AT+X2UP=1 request LAPM and read the
peer's feature records; no feature write is armed. Observe +X2UP: QUERIED
with identical before/after records, or NO REPLY, on the console. A read
query does not require x2 itself to negotiate. The protocol was reverse
engineered from Courier firmware; Sportster support is unknown. An absent
reply cannot distinguish unsupported firmware from link failure. The normal
interactive console still accepts operator AT input; do not issue write
commands if the intention is only to inspect the modem. Use the native PBX
menu for intentional feature changes on supported hardware.

### Native library live diagnostics and startup spectrum

```sh
./lab library-control list
./lab library-control PID diagnostics
./lab library-control PID phase2
./lab server libv90modem v90 --library-answer startup_spectrum=1
./lab run libv90modem libv90modem --mode v34 \\
  --library-answer startup_spectrum=1 --library-caller startup_spectrum=1
```

Diagnostics use the public aggregate status getter: native rates, symbol
rates, SNR in tenths of dB, MP SNR, delay in samples, restarts, V.8 menus
and echo estimates. Negative unavailable values are not zero measurements.
Phase 2 is the native answering V.90/V.92 report, unavailable in other
roles/modes and during a new Phase 2. Its projections are the INFO1d rates
in units of 2400 bit/s, in symbol-rate order 2400/2743/2800/3000/3200/3429.
The final native reports are also written to the normal bridge log.

Startup spectrum is optional. The native library captures only pre-DATA
levels, up to 20 seconds, in 64 bands and 20 ms slices; it freezes on DATA
or end. The bridge saves RX/TX V9SP files in the endpoint bundle when
frozen or on normal exit, including a partial capture if the call fails.
An abrupt process kill before save may lose the capture. Export a file:

```sh
./lab library-control spectrum ./server-rx.v9sp
./lab library-control spectrum ./server-rx.v9sp --csv > ./server-rx.csv
```

The CSV reports native dBm0 levels (0.5 dB steps, floor -100 dBm0) and
slice end times in ms. It is not a new FFT or an audio reconstruction.
The spectrum option has no bearing on negotiation or transfer grading.

### Native libv90modem audio stream endpoint

`lab library-stream` exposes the bridge directly to a host application,
without SIP/RTP, sound-card selection or an internally generated test signal.
The host supplies the audio clock and consumes one output block per input.
The sample rate is 8000 Hz, blocks are 80 samples (10 ms), headerless binary.
All status and compiler output go to stderr; stdin/stdout carry audio only.

| Format | stdin (RX) | stdout (TX) | Native processing |
| --- | --- | --- | --- |
| g711 | 80 codewords | 80 codewords | process_g711 (existing V.90/V.92 caller decodes into lin_rx) |
| lin-rx | 160 bytes s16le | 80 codewords | process_lin_rx |
| linear | 160 bytes s16le | 160 bytes s16le | process_linear |

For example, with an existing linear RX capture and an echo answerer:

```sh
./lab library-stream answerer v34 --format linear --echo < rx.s16le > tx.s16le
./lab library-stream answerer v92 --format lin-rx --rx-unquantized --echo < rx.s16le > tx.ulaw
```

An external live host should connect stdin/stdout bidirectionally and provide
an already connected Unix DATA stream using --data-fd or listen on a Unix
socket for --data-socket. The modem initiates no telephone call itself.
--echo is available for the answerer only. DATA and audio are separate;
there are no AT commands on either. Use library-control for live requests.
The stream stops at EOF, a native call end or an error; a partial audio
block is rejected rather than silently padded. Output is not a replay
alignment or a claim of a successful handshake.

--rx-unquantized tells the answerer that linear input did not pass through
G.711 quantization, affecting native V.92 upstream design. Do not use it
on decoded G.711. The PCM server's downstream codewords must reach the
line unchanged; linear TX is not an assurance of an octet-exact path.
The upstream proprietary x2/K56 digital test caller requires codewords;
it is not an analogue receiver. V.90/V.92 analogue callers should receive
actual linear audio rather than a G.711-quantized stream. Existing SIP
adapters keep their original defaults and framing. --tuning, --library-option,
--error-control and --spectrum-dir expose the same native settings on this
external stream, without automatically creating a SIP capture or grading it.

### Original upstream operational tools

`lab native-tool` gives direct access to the native analyzers without a
qualification campaign or a fixed historical revision. It exposes the original
arguments (after `--`), output and exit code. List the selected tools first:

```sh
./lab native-tool list
./lab native-tool list --backend libv90modem
./lab native-tool run libv90modem rtp2rec -- --list call.pcap
./lab native-tool run libv90modem rtp2rec -- call.pcap call.raw
./lab native-tool run libv90modem g711_path -- ingress.pcap egress.pcap
./lab native-tool run libv90modem v90m-replay -- -9 -s 0 call.raw
./lab native-tool run libv90modem qc-scan -- call.raw
./lab native-tool run libv90modem v32-scan -- call.raw
./lab native-tool run libv90modem hst-scan -- -b call.raw
./lab native-tool run libv90modem v8bis-scan -- call.raw
./lab native-tool run binmodem modem-review -- --fields call.wav
./lab native-tool run v90modem summarize_modem_trace -- call.log --json
./lab native-tool build dmodem dmodem-diag
```

The libv90modem compiled tools use explicit executable Make targets, not
similarly named targets that also run tests. Native Cargo/Go binaries and
Make outputs are stored in a revision-specific ModemLab build directory;
Cargo/Go dependency retrieval is opt-in with --allow-fetch, and no packages
are installed automatically. Python tools use the lab interpreter and may
require their own installed modules. No missing dependency is silently
substituted. The D-Modem diagnostic program requires its native PBX diagnostic
engine and configuration (see upstream docs/debug-line.md).

Native arguments, output files and return codes belong to the original tool.
For example an HST scanner can return a nonzero code when it detects a signal;
this is not a ModemLab integration failure. Tool output is not graded. The
working directory is unchanged by the Python launcher, and native outputs
are not automatically copied into a bundle. See the tool's own usage or
upstream documentation for all arguments, including tools without --help.
Existing `lab analyze` and `lab replay` file operations also follow the
checked-out clean revision, retaining their existing bundles and input
checks; legacy explicitly requested fixture campaigns retain their frozen
revision constraints. No new upstream test runner has been added.

### Library options on mixed software pairs

```sh
./lab run binmodem libv90modem --mode v92 --library-option no-qc
./lab run libv90modem dmodem --mode v90 --library-option click-reneg
```

The option is delivered only to a libv90modem endpoint; a caller-only or
answerer-only setting requires that role. Self-pair behavior is unchanged.
Configuration/carrier evidence is collected from the actual library
endpoint(s), not from a different implementation's logs. Native acceptance
is not proof that the far modem negotiated the requested behavior.

For BinModem's native switched-carrier V.23 mode 1 (600 bit/s), use the
native AT interface, for example `AT+MS=V23S,0,0,600` in the audio terminal
or as `--at` on the native SIP/GUI frontend. It is not a separate managed
software-call route; the external application owns the half-duplex session.
