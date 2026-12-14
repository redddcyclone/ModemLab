# Native controls and final route census

[Experiment index](README.md) | [Operating guides](../usage.md)

## Stage 6B5f: native library options

```sh
./lab run libv90modem libv90modem --mode v34 --library-option no-3429 --library-option v34-slip-repair --size 4K
./lab run libv90modem libv90modem --mode v90 --library-option v90-slip-repair --library-option up-slip-repair --size 4K
./lab run libv90modem libv90modem --mode v92 --library-option no-qc --size 4K
```

18 repeatable named option profiles map to frozen `v90m_cfg.options`
flags with role and mode restrictions. Native creation, applied mask,
exact carrier, payload and termination required. Native decision events
logged when selected. Clean SIP tests configuration/interoperation only,
not noise/slip, QC, version-1 peer or rate-up trigger evidence. Existing
native API fixtures remain the impairment evidence. No upstream edits.

## Stage 6B5g: V.80 synchronous access on direct SIP

```sh
./lab v80 selftest
./lab v80 all --mode v32bis
./lab v80 all --mode v34
./lab v80 recovery --mode v34
```

Uses native `AT+ES=6,,8`, `+ESA`, `+ITF` and `+ER` controls. Six
framing profiles (no FCS, FCS16, FCS32, flags/marks) per V.32bis/V.34;
additional V.34 in-band retrain and capped renegotiation campaign.
Native DCE framing, shielding, frame indications, payload identity and
escape/ATO/EOT/ATH required. FCS0 means no native FCS, not CRC validation.
Raw DTE traces, capture, settings, native logs and source snapshots are
retained. All 13 live cases passed at 4ba11d9 ([CI 48859468680](https://github.com/redddcyclone/ModemLab/actions/runs/48859468680)); no new synchronous modem implementation.

## Stage 6B5h: native frontends and circuit selection

```sh
./lab native-frontends list
./lab native-frontends build binmodem
./lab native-frontends run binmodem -- --telnet localhost:2323
./lab native-frontends run binmodem -- --devices
./lab native-frontends run binmodem -- --live --in INPUT --out OUTPUT
./lab native-frontends run binmodem -- --sip ACCOUNT
./lab native-frontends build modem-dial
./lab native-frontends run modem-dial -- --list
./lab native-frontends run dmodemd -- --help
./lab line leased-2wire --allow-fetch
./lab line leased-4wire --allow-fetch
./lab line leased-recovery --allow-fetch
./lab line leased-loops --allow-fetch
./lab line leased-v13 --allow-fetch
./lab line leased-v91 --allow-fetch
./lab line v80-native --allow-fetch
```

Native args after `--` pass unchanged via exec. GUI includes RAS, Telnet
BBS, COM/DOSBox, ZMODEM and audio. Build requires native dependencies and
Rust; no automatic install. `--offline` disallows Cargo fetch. Output in
build/native-frontends/<pin> leaves production binaries alone. Daemons
use existing lab builds. CI tests seven builds/help, not actual GUI,
external calls or hardware. Leased subsets partition 52 existing tests;
V.80 native covers nine link and two core tests (one overlaps recovery).

## Stage 6B5i: native PPP stack over digital clear channel

```sh
./lab ppp-clear selftest
./lab ppp-clear all
./lab ppp-clear chap-64000
```

The frozen BinModem PPP `Link` state machines operate on inherited
nonblocking DTE descriptors, while two v90modem processes handle native
PPP framing over CLEARMODE SIP. CHAP and PAP at 64k/56k (four calls),
actual authentication and IPCP addresses, three checked ICMP requests
and replies each way, native LCP termination, exact cross-layer frame
counters and clean carrier release are required. No new PPP stack,
no pppd, kernel interface, IP routing, credentials or host networking
changes. Native adapter build identity includes the new module. All four
cases passed at f476600 ([CI 48858522274](https://github.com/redddcyclone/ModemLab/actions/runs/48858522274)); independent pppd and OS routing remain unqualified.

## Stage 6B5j: qualification corrections

V.18 early discovery bytes remain in separate probe traces. Fresh online
payload must match both directions exactly without echo or extra bytes;
failure logs include phase and received bytes. Three native Bell103/V21
automode selections added. BBS V.34 now attempts native V.8, still
requires exact carrier. V.80 requires fresh frame after ATO. Stale MNP
negative policy assertion updated with positive and negative cases.

## Stage 6B5k: native fax DTE control qualification

```sh
./lab line fax-at --allow-fetch
```

Runs the original `core_test` Class 1/2 controls and parameterized
Class 2/2.0 document calls: 24 pinned cases, independent of the DSP
suite. Includes timeouts, +FCERROR, +FNR reporting, post-page DLE,
polling (including V.34), subaddress, format/width/length conversion,
procedure interrupt, nonstandard frames, T.38 and class-2 document
calls. Native simulation, not an external fax application or physical
line certification. Service CI records actual native test failures
separately from infrastructure/evidence errors.

## Stage 6C1: continuous V.110 synchronous DTE

```sh
./lab v90-clear sync-all
./lab v90-clear v110-sync-9600
```

The native synchronous V.110 DTE delivers idle 0xff at the user rate;
raw echo cannot distinguish those marks from payload. The dedicated
campaign exercises all 12 native synchronous rates using a test-only
framed fixture (RFC 1662 octet escaping and FCS). Ignore only 0xff
outside frames, verify every octet inside, including actual 0xff,
verify both directions, native synchronous rate/S-X and carrier
release. The `all` selector remains the five clear/PPP profiles; use
`sync-all` for the 12 synchronous profiles. Generic raw echo results
remain separate; no unconditional removal of 0xff from user data.

## Stage 6C2: final route census

The `v2 final route census` workflow exercises all 327 accepted routes
in four originator jobs, including 12 dedicated V.110 synchronous fixtures.
It runs on campaign/evidence-script changes or workflow dispatch, not unrelated documentation commits.
Each job retains complete archived call evidence, revision, case list,
command, result and status counts. A payload pass without bilateral
carrier evidence is explicitly distinguished from a full pass. Observed
qualification failures do not assert upstream causality and never count
as success. Infrastructure or evidence errors fail the job. Physical
hardware and dedicated control campaigns remain separate. For a local
run with all backends already built:

```sh
.venv/bin/python .github/scripts/release-matrix.py --selftest
.venv/bin/python .github/scripts/release-matrix.py --caller binmodem
```
