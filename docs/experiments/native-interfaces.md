# Native interfaces, replay and modem experiments

[Experiment index](README.md) | [Operating guides](../usage.md)

## Stage 5A: native D-Modem external interfaces

```sh
./lab interface capi --allow-fetch
./lab interface q931 --allow-fetch
./lab interface misdn --allow-fetch
./lab interface embed --allow-fetch
./lab interface all --allow-fetch
```

CAPI 2.0 (13 native cases, including RCAPI TCP and PTY/DTR,
X.75, V.110, V.120, clear channel and modem calls); Q.931 call
control (14 native cases); fake mISDN cards with four call outcomes
(clear channel 64000 and V.22bis 2400 with bilateral data, BUSY,
NO ANSWER); public embedded library with AT/ATI3, SIP connection,
payload and rejection of a disallowed source address.
Build into a temporary directory, retain native GTest XML and
inventories, native reference logs, fake-card log and SIP PCAP.
Verify frozen revision and production daemon unchanged.
The native embedded test transfers data B to A, not a bilateral
binary payload. The fake card test uses upstream LD_PRELOAD and is
not a physical ISDN qualification. These are qualification commands,
not a new CAPI server provisioning or hardware management CLI.

## Stage 5B: public library API and diagnostic contracts

```sh
./lab library-api api
./lab library-api diagnostics
./lab library-api all
```

The full pinned libv90modem public API inventory consists of 43
host executables (including six HST answerer partitions and three
HST XID partitions). The runner compares the upstream print-golden
API inventory against fixed expected targets and independently
checks every native final assertion summary against its golden
reference label. Reference assertion counts are recorded, not
assumed invariant on timing-dependent paths. Native assertion failures
remain visible; incomplete execution or inconsistent exit status is
an integration/evidence failure. The five build-contract checks
cover symbols, shared-library SONAME, version, standalone headers
and diagnostic error names. These are strict CI gates. Temporary
builds preserve production archive and pinned sources. No replay,
ARM qualification or live host-control exposure is implied.

## Stage 5C1: library replay and capture analysis

```sh
./lab replay fixtures
./lab replay streams capture.pcap
./lab replay pcap capture.pcap --sent 127.0.0.1:4000
./lab replay answer recording.raw --native-options -9 -Q -F
./lab replay caller server.g711 --modulation x2
./lab replay hst recording.raw
./lab replay fields recording.raw
./lab replay levels recording.raw
```

The fixture campaign requires all ten public real-modem recordings,
their golden traces, native replay options, HST reference tests,
Courier reversal and answering, and seven RTP reconstruction checks
(including RED, reordered/lost packets, IPv6 and pcapng).
A missing or skipped recording cannot count as a pass. Each stage
has a separate log and native return status. User recordings are
copied into private bundles; output bits and reconstructed RAW are
retained. The native recording uses 80 received and 80 sent G.711
octets, or V90DLIN1 with 80 linear receive samples and 80 sent octets.
Specify A-law when applicable; levels is native mu-law only.
Caller replay is an open-loop analysis of the server G.711 channel,
not a live handshake. Successful tool execution does not mean
carrier or data transfer. Private upstream proof recordings and
external emulator/recording corpora are not in automated CI.
No native source or production archive edits.

### Stage 5C2: remaining backend analyzers

```sh
./lab analyze fixtures --backend dmodem
./lab analyze fixtures --backend binmodem
./lab analyze fixtures --backend v90modem
./lab analyze review recording.wav --fields
./lab analyze trace server.log
./lab analyze v42 server.log
./lab analyze mnp bits.txt --rate 14400
./lab analyze slips receive.g711 --rate 3200
./lab analyze rtp-path capture.pcap --source ADDR:PORT --relay ADDR:PORT --peer ADDR:PORT
```

The pinned campaigns include nine dmodem-diag Go tests, 12 native
Python and 12 Go x2 upgrade host tests, four BinModem review library tests and two native recorded-call tests
(V.34/V.90), plus six v90modem Python trace and RTP path tests.
The user analysis commands call the existing native tools; trace
retains JSON and review accepts the native WAV format. MNP rate is
bit/s, slips rate is symbols/s and requires optional NumPy.
RTP path comparison uses the upstream endpoint syntax and optional
--tx-tap. Tool exit success does not imply carrier or detected
frames. Input copies, output logs and source/production hashes are
retained in private bundles. Native builds use temporary targets.
The D-Modem interactive diagnostic server and hardware-specific
investigation scripts are outside these offline tests. No native
DSP or upstream code changed.

### Stage 5D1: HST origination via XID

```sh
./lab run libv90modem libv90modem --mode hst-xid --size 1K --error-control auto --timeout 180
```

Separate from the existing answer-only HST profile. Both endpoints
offer V.22bis and HST; the answerer offers the native XID option.
The native MNP endpoint is linked before the first sample, reset
at initial CONNECTED and retained across the stop/rate/resume
transition. No DTE payload until the HST carrier, native XID
trigger, MNP and resumed line are confirmed. Both endpoints must
report complementary initial HST rates, native evidence and exact
roundtrip payload; fallback to V.22bis is not accepted. Adds one
live self-pair route, leaving legacy HST and other peer routes
unchanged. Native simulator API qualification already passed;
see final campaign evidence for live SIP scope.

### Stage 5D2: V.23 switched carrier

```sh
./lab run libv90modem libv90modem --mode v23-half --size 128 --error-control auto --timeout 180
./lab run libv90modem libv90modem --mode v23-half-600 --size 128 --error-control auto --timeout 180
```

Two bounded native half-duplex self-pair profiles, 1200 and 600 bit/s.
One unpaced burst of 1–256 bytes, DTE window at least the burst size.
Caller queues the full burst, asserts native RTS, waits for native
sending and queue drain, then releases RTS. Answerer queues its echo
but requests RTS only after receiving the full burst and observing
native quiet following a received carrier. Both sides record native
turn changes, RTS return codes, rates, zero frame errors and exact byte
counts. A normal binary roundtrip hash and bilateral turn proof are
required. This is not an arbitrary interactive half-duplex terminal
or an automatic multi-burst protocol. A standalone answerer needs
testing.v23_half_bytes configured to the expected burst size.
Existing asymmetric V.23 profiles are unchanged. See final campaign evidence.

## Stage 6A: positive evidence audit

Software roundtrip success now requires explicit positive byte counts,
matching full SHA-256 values, clean process completion, native peer byte
counts and success, and affirmative verification of requested explicit
controls. The shared proof is applied after error-control verification
and independently by the baseline/modulation CI gates. PCAP remains
optional for manual lab runs, required for positive CI observations.
A payload that traverses a fallback does not qualify the requested
carrier: the modulation campaign distinguishes confirmed bilateral
carrier, library-side-only confirmation, and unconfirmed carrier.
Forced retained runs are labeled incomplete teardown, not a pass;
they are kept as non-blocking observations in this campaign rather
than asserted to be upstream defects. Known baseline failures retain
their existing explicit classification. No changes to native DSP.

## Stage 6B1: native library x2 and K56flex client test peers

```sh
./lab run libv90modem libv90modem --mode x2 --error-control auto --size 4K --timeout 180
./lab run libv90modem libv90modem --mode k56 --error-control auto --size 4K --timeout 180
```

The frozen library implements digital client test peers for its own
answerer. The bridge passes the original PCMU codewords directly to
v90m_process_g711 (not the analogue V.90/V.92 linear receive path),
requests V.34 plus the proprietary mode, and rejects an unexpected
caller carrier before accepting DTE bytes. CI independently records
both native CONNECT names and verifies payload and teardown. Existing
answerer routes are unchanged. These are not general analogue clients;
no physical or mixed-backend qualification is claimed. See final campaign evidence.

## Stage 6B2: V.91 and native digital bearers

```sh
./lab run binmodem binmodem --mode v91 --size 4K --error-control auto
./lab run v90modem v90modem --mode clear --size 1K --error-control auto
./lab run v90modem v90modem --mode v110-9600 --size 1K --error-control auto
./lab run v90modem v90modem --mode v110-sync-14400 --size 1K --error-control auto
./lab run v90modem v90modem --mode v120-ack --size 1K --error-control auto
```

BinModem uses its native V.91 data pump, and both CONNECT banners must
identify V.91. The v90modem self-pair profiles use its own RFC 4040
codec and clear-channel engine, not D-Modem's +CBST/+B2 interface.
All 18 async V.110 rates (75 to 38400) and 12 native synchronous rates
(600, 1200, 2400, 4800, 7200, 9600, 12000, 14400, 19200, 24000,
28800, 38400) are selectable. Use small payloads at low rates. CLEAR
uses its automatic V.14 framing; V.120 has UI and acknowledged
profiles. Require both negotiated codec logs, exact CONNECT rates,
native data/framing status and zero V.120 UI fallbacks with positive
acknowledged-link or release evidence. The live campaign samples nine
bearer profiles; the final census exercises the accepted rates.
Restricted 56k, transparent/PPP clear channel, V.120 verification and
Annex C compression are not claimed in this package. No upstream edits.

## Stage 6B3: v90modem native test suite

```sh
./lab v90-native inventory
./lab v90-native fast --jobs 4
./lab v90-native slow --jobs 4
./lab v90-native all --jobs 4
```

The frozen makefile's own test-build target and native test runner are
used in a detached temporary Git worktree, without rebuilding the
production binary in place. The 889 fast and 34 slow command rows are
inventoried with original line numbers. Two fast and eight slow rows
require separate cruft/native-HSF or courier-emu repositories and are
excluded from standalone runs explicitly, not counted as passes.
887 fast and 26 slow rows are selected. The per-row native output,
rotation segments, timings, final summary and excluded rows are saved
in one private bundle. Missing cases, timeouts, abnormal exits,
missing dependencies, incomplete logs or modified source/production
state are integration/evidence failures. Completed exit-1 native test
failures are reported separately without attributing root cause. Manual
runs remain strict; CI accepts only complete native failure findings.
Requires upstream build prerequisites plus its requirements-tools.txt
in the lab Python environment; no automatic local package installation.
This is native coverage (some rows exercise SIP loopback), not a claim
of arbitrary live adapter interoperability or hardware qualification.

## Stage 6B4: BinModem native terminal, file transfer and modem suites

```sh
./lab bin-native terminal
./lab bin-native transfer
./lab bin-native modem
./lab bin-native all
```

Runs the upstream's release-mode Rust tests, with a temporary Cargo target,
locked/offline dependency resolution, and one log per target. The inventory
is 349 named cases across 25 targets: 344 active, five explicitly ignored
(recording/diagnostic-only). The transfer suite includes native ZMODEM
unit and loopback tests, four independent lrzsz receiver tests, and two
file-over-modem tests. Install lrzsz (sz) separately for this suite; the
runner refuses missing or skipped sz tests, even if upstream returns OK.
The modem suite includes native MOH, QC, V.23 rate/direction, simulated
sound-card faults, real-time local SIP, and legacy modulation tests.
These are native qualification, not arbitrary-file SIP transfer or a new
interactive BBS interface. Complete native assertion failures are findings
in CI; missing evidence or dependency errors still fail CI. Manual runs
are strict. Production binaries and Cargo.lock must remain unchanged.

## Stage 6B4b: restricted 56k and V.120 Annex C

```sh
./lab run v90modem v90modem --mode clear-56 --size 1K --error-control auto
./lab run v90modem v90modem --mode v120-56 --size 1K --error-control auto
./lab run v90modem v90modem --mode v120-ack-56 --size 1K --error-control auto
./lab run v90modem v90modem --mode v120-v42bis --size 1K --error-control auto
./lab run v90modem v90modem --mode v120-v42bis-56 --size 1K --error-control auto
```

Require exact +MS readback for all v90modem digital bearer profiles.
Restricted mode requires CONNECT 56000 and the native restricted bearer
marker on both sides. Annex C requires native Q.922 acknowledged link,
no UI fallback, and live ATI11 evidence of bidirectional V.42bis
(P0 3 P1 1024 P2 32), not just setting ME_V120_COMPRESS. This proves
negotiation; incompressible payload is not expected to shrink.
Generic roundtrip cannot qualify transparent or PPP clear channel:
transparent forwards idle octets, PPP needs actual RFC 1662 frames.
These and V.120 XID verification remain covered by native clear_channel_test,
not claimed as live ModemLab data profiles. See final campaign evidence.

## Stage 6B4c: BinModem V.23 mode 1 and reverse direction

```sh
./lab run binmodem binmodem --mode v23-600 --size 128 --error-control auto --timeout 180
./lab run binmodem binmodem --mode v23-reverse --size 128 --error-control auto --timeout 180
./lab run binmodem binmodem --mode v23-reverse-600 --size 128 --error-control auto --timeout 180
```

The native +MS receive limits select the forward direction independently
at each endpoint. Require bilateral CONNECT rx/tx banners with 600/75,
75/1200 or 75/600 on the caller, and reciprocal answerer rates. Reverse
600 follows the same pinned V.23 plan's forward-rate selection; it is
a candidate introduced for live testing; see final census.
No mixed backend routes are added. See final campaign evidence.

## Stage 6B4d: libv90modem G.711 A-law

```sh
./lab run libv90modem libv90modem --mode v90 --sip-law alaw --size 4K
./lab run libv90modem libv90modem --mode x2 --sip-law alaw --size 4K
./lab run libv90modem libv90modem --mode k56 --sip-law alaw --size 4K
```

Both endpoints select static RTP payload type 8 (PCMA) or 0 (PCMU),
validate the SDP mapping, reject the opposite RTP payload type, and use
law-appropriate silence and capture suffixes. The native cfg.alaw and
x2/K56 A-law options are set explicitly. The V.90/V.92 originator's
linear receive path decodes the actual negotiated law; proprietary PCM
clients receive original codewords. Explicit law requires positive
bilateral native configuration and received/sent RTP; x2/K56 also
require native final negotiation fields and matching carrier. CI adds
10 self-pair cases (five modes, two laws). Fixed 20 ms; default PCMU,
no new mixed-backend routes and no analogue x2/K56 claims. See final campaign evidence.

## Stage 6B4e: proprietary PCM negotiation profiles

```sh
./lab run libv90modem libv90modem --mode x2-31200 --size 8K --error-control auto
./lab run libv90modem libv90modem --mode k56-real --size 8K --error-control auto
./lab run libv90modem libv90modem --mode k56-v2 --size 8K --error-control auto
./lab run libv90modem libv90modem --mode k56-60k --size 8K --error-control auto
```

Use the pinned public options X2_UP31200, K56_REAL, K56_V2_ONLY and
K56_58_60. Require the native negotiated carrier and reciprocal final
moving-state rates. x2 must negotiate 31200 upstream and record F37C;
K56 real must report the real training profile at both ends; K56 v2
requires the answerer's actual version advertisement and agreed v2;
60k requires exactly 60000 downstream, not a 56k or 58k fallback.
The 60k tables are private to this library, mu-law only. All four
profiles are restricted to direct localhost self-pairs; do not use them
with physical or other backend clients. No version-1 interoperability
claim. These four calls are candidates see final campaign evidence.

### Native v90modem CI evidence correction

The frozen native runner separates its failed-case ID and command by two
spaces. The initial evidence parser expected one, which rejected real
failed-case evidence. The corrected parser matches the exact native
format, and missing logs/commands/startup errors still fail integration.
The pinned tree does not track the recording used by fast.list:242;
its archived scratch log explicitly reports that the file cannot be
opened. Mark this case blocked by unavailable reference data, separate
from ten external-peer dependencies. The standalone inventory is now
886 fast + 26 slow = 912 selected, 11 blocked, 923 total. A local
recording is not copied into the isolated frozen checkout implicitly.
Historical counts in earlier sections describe earlier runs.

## Stage 6B4f: transparent and RFC 1662 clear-channel transport

```sh
./lab v90-clear transparent
./lab v90-clear ppp
./lab v90-clear ppp-56
./lab v90-clear all
```

Use two pinned sip_v90_modem processes with split DTEs, direct localhost
SIP and native ME_DATA_FRAMING=transparent/ppp. Do not route these
profiles through the binary echo planner. Exchange independent RFC 1662
frames in each direction (including all octet values, a 1500-byte
payload, and escaped flag/control bytes). The transparent case requires
exact stuffed frame bytes and accepts only idle 0xff or empty flags
outside frames; PPP requires valid FCS and identical decoded frames,
including native RX/TX frame totals and zero bad DTE FCS/overlong frames.
Both sides must report negotiated CLEARMODE, exact CONNECT rates and
native framing, and disconnect naturally after ATH. Transparent is
64k only because the restricted bearer robs one bit. A single private
bundle contains results, native logs, serial transcripts, frame bytes
and optional packet capture. This tests transport, not PPP LCP/IP
negotiation, pppd routing, or multilink. Manual and CI runs are strict;
no failure is attributed to the upstream automatically. See final campaign evidence.

### BinModem native inventory correction

Run 48809959852: all modem and transfer targets passed their strict
inventories, including independent lrzsz. Terminal executed 71 passed
and Telnet 24 passed, but the terminal expectation omitted the six
CP437 cases. The frozen sources contain 60 lib.rs, 5 format.rs and
6 cp437.rs tests. Correct the expected count to 71, for 355 inventoried
cases, 350 active and five explicitly ignored. No test is waived.
The original run remains failed due to our inventory mismatch.
