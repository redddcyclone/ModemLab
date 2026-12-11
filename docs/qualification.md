# Qualification

The [final census](https://github.com/redddcyclone/ModemLab/actions/runs/48872346071) completed all 327 routes at `5708213`. All four shards passed the execution/evidence gate. This is **286 routes with verified payload or dedicated positive framing evidence, including 61 strict passes**, not 327 successful modem connections. The 41 negative outcomes remain visible. The V.26bis BinModem-to-D-Modem natural-finalization fix was exercised in this run: the call remains a qualification failure but its complete native evidence was preserved.

For the final v2.0.0 evidence snapshot, exact pins and outstanding
scope see [release status](release-status.md). This manual retains detailed
campaign commands and revision-specific historical observations. The commands and scope below are retained from development. Current
workflow outcomes are in the release status; historical observations
are not assertions of current failure or success. Native tests and live SIP fixtures do not
constitute general physical interoperability certification.

[Home](../README.md) | [Usage](usage.md) | [Compatibility](compatibility.md)

## Infrastructure

```sh
./lab batch --name checkpoint --suite
./lab selftest maintenance
```

The 1.1.1 checkpoint passed 30/30 commands, including dependency checks
and seven startup smokes. It is not a rerun of the interoperability matrix.
Linux (Python 3.9 and 3.13) and Windows (Python 3.13) CI check selected
infrastructure tests, without rebuilding all upstreams.

## Live SIP reference peers

```sh
./lab protocol v150
./lab protocol v152-red
./lab protocol v152-ptime10
./lab protocol srtp
./lab protocol l16
./lab protocol sip-tcp
./lab protocol all
./lab protocol selftest
```

D-Modem exercises outgoing and incoming calls against native reference
peers. V.150.1 verifies relay and cleardown; V.152 verifies redundancy
recovery or 10 ms packetization; SRTP verifies encrypted media and data
delivery. L16 verifies RTP payload length and network byte order via
the outgoing packets and incoming answer tone; SIP/TCP verifies the
oversized INVITE transport and UDP fallback when TCP is refused. Neither
of these two tests claims a completed modem data call. TCP is included
in the capture for the signaling test. Protocol subprocess timeout is 150 seconds. This is not
arbitrary payload benchmarking or physical gateway qualification.

## D-Modem line simulation

```sh
./lab line all
./lab line voice --target dsvd_audio_test
./lab line ppp-sync --allow-fetch
./lab line selftest
```

| Profile | Recorded native tests passed |
| --- | ---: |
| leased | 52 |
| wideband | 15 |
| v52 | 2 |
| fax | 68 |
| ppp-sync | 1 |
| services | 41 |
| voice | 32 |
| Total | 211 |

The runner verifies the GoogleTest inventory against XML, rejecting
missing, unexpected, failed and skipped tests. Named profiles support
`--target`; combined results use profile-qualified keys. Parallel
build jobs default to four (`--jobs`).

GoogleTest must be available locally by default. Explicit `--allow-fetch`
allows the pinned upstream CMake to obtain missing test dependencies
(GoogleTest v1.14.0) in its temporary build directory, without installing
system packages. These simulations do not qualify physical line
hardware or live fax, voice and PPP services.

## BinModem network simulation

```sh
./lab network ppp
./lab network proxy
./lab network calls
./lab network all
./lab network selftest
```

| Native suite | Recorded result |
| --- | ---: |
| PPP | 140/140 |
| Proxy unit and integration tests | 28/29 |
| PPP and HTTP modem calls | 6/6 |
| Total | 174/175 |

Cargo uses locked offline dependencies and isolated build output.
A production build may not have cached all test dependencies.
The proxy unit test `client::tests::a_browser_waits_while_the_route_is_found_out`
failed twice. All 15 proxy integration tests passed. The cause is
unconfirmed; the failure remains enabled and makes the suite fail.
Expected counts are enforced and ignored tests are rejected.
Native simulated calls do not provide live SIP PPP or OS routing.

## Timeouts and evidence

Line and network accept `--timeout SECONDS` (default 1800 per native
command). A timed-out command returns 124. Cancellation terminates the
process group and preserves reports when cleanup permits. Forced host
termination cannot guarantee archive creation.

Qualification checks upstream source and production binary identity
without rebuilding production executables. Read [security](security.md)
before sharing artifacts, especially SRTP captures. Detailed original
results and retests remain in the [campaign record](history/v1.1.0-campaign.md).

## Digital bearer and media controls

```sh
./lab run dmodem dmodem --mode v110-9600 --error-control raw --isdn-auto-rate
./lab run dmodem dmodem --mode varc --sip-l16
```

The first option sets CBST=0 on the answerer only, reads it back and
still requires the expected CONNECT rate on both ends. The framed
1200, 2400, 4800, 9600, 19200 and 38400 bit/s rates are eligible;
300, 14400, 28800 and 56000 cannot be detected unambiguously by this
upstream interface. The second option requests L16 first at both ends
and requires bilateral native media evidence in addition to normal
payload and teardown checks. It does not prove V.ARC carrier selection.

### G.711 and RTP packetization

```sh
./lab run binmodem binmodem --mode v34 --sip-law alaw --sip-ptime 10
./lab run binmodem dmodem --mode v34 --sip-law alaw
./lab run dmodem binmodem --mode v34 --sip-law ulaw
```

Explicit G.711 law is supported through BinModem's native account
configuration (single offered/accepted law); the peer must actually
negotiate that law. Packetization of 10, 20, 30 or 40 ms is exposed
for BinModem self-pairs only. Both endpoints must report the requested
media settings before a strict payload result can pass. Packetization
evidence is the native negotiated interval, not a packet-level
loss/jitter measurement. Unspecified options retain the previous
mu-law/20 ms account defaults. No A-law support is inferred for the
libv90modem SIP adapter or v90modem.

## Link and recovery qualification

```sh
./lab run dmodem dmodem --mode v34 --error-control mnp --compression mnp7
./lab line link --allow-fetch
./lab line recovery --allow-fetch
```

At the frozen upstream pin, D-Modem's %C1 offers MNP5 and MNP7 and
prefers MNP7 when both peers support it. Both profiles request this
native setting, but require their own exact CONNECT compression token.
MNP5-only selection is not exposed by this upstream control; a
D-Modem self-pair that selects MNP7 does not qualify MNP5.

The new native profiles target 63 link tests and nine recovery tests,
including MNP7 firmware-derived vectors, MNP10 cellular link behavior,
V.42/V.42bis/V.44, LAPM recovery and flow control, retrain requests,
V.34 cleardown, and B1 transitions. These are expected inventories at
the frozen pin, not measured pass counts. MNP10EC data-pump changes are
explicitly not implemented by D-Modem. The separate link campaign CI
preserves strict command status and native test failures.

### libv90modem native compression

```sh
./lab run libv90modem libv90modem --mode v34 --error-control lapm --compression v44
./lab run libv90modem libv90modem --mode v90 --error-control lapm --compression v42bis
```

The explicit LAPM policy and none/V.42bis/V.44 profiles are accepted
for library self-pairs in V.34, V.90 and V.92. The bridge applies native
v90m_ec_cfg flags at creation and at the negotiated carrier's EC reset.
Both CONNECTED native EC states must report the requested algorithm
and both compression directions, with LAPM and a successful payload.
This verifies negotiation, not the compression ratio of the random
payload. The native V.42 test suite runs separately in isolated build
output on CI, preserving each executable's logs and status.

### Active library recovery

```sh
./lab run libv90modem libv90modem --mode v34 --error-control lapm --size 8192 --library-recovery retrain
./lab run libv90modem libv90modem --mode v92 --error-control lapm --size 8192 --library-recovery renegotiate
```

One host request is made by the answerer after receiving at least 1024
user octets, using the upstream API on its normal DSP processing thread.
The call requires LAPM, a minimum of 8192 octets, ordered stop/resume
events, at least another 1024 received octets after resume, and the
existing exact payload and teardown checks. Both endpoints must report
recovery events. Default calls do not request recovery. The native
campaign also executes eight isolated retrain, renegotiation, end-state,
line-event and bearer tests. This does not implement active host
cleardown through the SIP bridge; existing SIP BYE behavior is unchanged.

### Native library cleardown

```sh
./lab run libv90modem libv90modem --mode v90 --error-control lapm --library-cleardown
```

Opt-in caller release after an exact roundtrip. The caller half-closes
its private DATA socket, leaving the RTP sample path active. The bridge
waits for acknowledged data, releases LAPM, waits for the endpoint to
disconnect and drain, then calls v90m_cleardown. The test requires the
local native end event, the remote native cleardown reason, and the
remote SIP BYE, with no caller SIP BYE shortcut. A bounded timeout
retains failure evidence. Default SIP hangup is unchanged.

## Stage 3A: native RAS and PPP qualification

```sh
./lab network login
./lab network ras
./lab network all
./lab line ppp-sync --allow-fetch
```

The login crate adds 19 native tests and dialin_call adds three
end-to-end simulated modem calls (text login and PPP/ping, direct
CHAP, refusal of invalid credentials). The PPP suite must include
the existing PAP, CHAP and authentication rejection cases. CI
requalifies these together with PPP, HTTP proxy and simulated calls.
Every test outcome and summary must agree; missing/ignored tests and
build/process failures remain CI failures. A completed upstream test
assertion failure remains a strict CLI failure and is reported
separately by the campaign. The D-Modem link CI also runs its existing
PPP synchronous framing test. Counts from previous versions are
historical expectations; see the final campaign evidence for the frozen pin.
This is not a live SIP RAS service or OS PPP routing, and the
BinModem PPP protocol list does not include RFC 1990 multilink PPP.

### Live SIP PPP laboratory profiles

```sh
./lab network sip chap --mode v34
./lab network sip pap --mode v22bis
./lab network sip reject --mode v34
```

The external BinModem adapter now drives the native PPP Link in DATA
mode instead of binary echo for these bounded direct calls. Both
endpoints must report native IPCP addresses and the requested PAP or
CHAP method; three distinct 96-byte ICMP payloads must cross and
return exactly. The rejection profile requires native refusal on both
ends without network phase or IP delivery. Uses synthetic test-only
accounts, isolated loopback SIP peers, no OS routing, no external
network targets, no new PPP implementation. Captures and native logs
are archived. This is not a general-purpose RAS service; terminal
login and live proxy integration remain separate.

### Terminal login and HTTP over live SIP (stage 3C)

```sh
./lab network sip terminal --mode v34
```

The native login server and caller script own the DTE until their
PPP transition, including the early frame bytes. The server must
identify the synthetic account and both ends must reach IPCP without
a second PAP/CHAP exchange, then pass the exact ICMP test.

The HTTP profile uses the native BinModem client (FarEnd route) and
server TCP proxy, with a local HTTP origin serving 2048 deterministic
binary bytes. The browser connects only to the client's loopback
proxy; the origin must see one request and the returned body must
match exactly. Both endpoints must record PPP TCP traffic. The
upstream test-only reach_anywhere switch is allowed only in a
loopback-only Linux network namespace, checked by both the runner
and Rust adapter. The GitHub workflow creates a fresh namespace,
enables loopback and drops back to the runner user. No host routing,
DNS or firewall changes. For manual qualification only, on Linux
with unshare, ip and runuser available:

```sh
sudo unshare --net -- bash -c 'ip link set lo up && exec runuser -u "$1" -- ./lab network sip http --mode v34 --timeout 180' bash "$(id -un)"
```

The HTTP fixture is not a public ISP or open proxy. HTTPS CONNECT
and the provider-direct route remain covered by native proxy tests,
not live SIP qualification in this package.

## Stage 4A: D-Modem fax, voice and supplementary services

```sh
./lab line fax --allow-fetch
./lab line voice --allow-fetch
./lab line services --allow-fetch
./lab protocol t38-transport
```

The fax inventory now includes 74 fax/T.30/audio tests, 13 T.38
gateway cases, five Class 1.0 V.34 cases and the existing 68
T.38, V.34 and library cases (160 total). The voice inventory
contains 32 tests and supplementary services 42. A dedicated matrix
workflow preserves complete native failure evidence.

The T.38 reference peer tests incoming/outgoing TCP and RTP with
DTE HDLC frames in both directions, plus refusal of TCP for version
zero. The parser requires all five cases, not merely PASS, and PCAP
includes TCP. This is transport qualification, not a live end-to-end
SIP document transfer. See final campaign evidence for the validated inventory.

## Stage 4B: BinModem fax qualification

```sh
./lab fax native
./lab fax sip
./lab fax all
```

The pinned fax crate contributes 204 expected unit cases, and nine
selected integration targets contribute 64 cases, including three
real loopback SIP fax calls. These test T.30/ECM, T.4/MR/MMR, JBIG,
JPEG, Annex F, colour, V.27ter/V.17 and Super G3. The T.38 pair
asserts native phase, ECM and page equality, the audio fallback when
T.38 is refused, and acceptance of T.38 with a V.34-capable answerer.
The new runner retains Cargo logs and captures the three live calls.
CI requires full case counts and capture evidence; upstream assertions
may fail without being confused with missing build/test evidence.
Manual commands keep strict exit status. Recording-dependent
diagnostics and ignored benchmarks are not included. This exposes
the upstream reference document fixtures, not yet arbitrary user
document send/receive. BinModem supports T.38 UDPTL, not TCP/RTP or
Super G3 over T.38 at this pin.

### Stage 4C: external PBM document input

```sh
./lab build binmodem
./lab fax document page1.pbm page2.pbm --profile t38
./lab fax document page1.pbm --profile audio --resolution fine
```

The BinModem adapter accepts 1–10 monochrome P4 PBM pages, 1728 pels
wide and 1–2287 rows, with one selected standard/fine resolution
for the whole document. The runner canonicalizes the headers and
retains the original raster, receives each native decoded page
as a PBM, and compares page count, order, dimensions, resolution,
and SHA-256. Both caller and answerer use the native T.30/ECM
engine. Profiles: T.38 UDPTL, audio-only, T.38 refused with audio
fallback, and audio Super G3 (requires native V.34 agreement).
The caller must reach Done and the SIP call must end. The bundle
contains the sent and received PBMs, logs and optional PCAP; CI
requires complete capture. Documents are private artifact content.
This is an isolated direct BinModem pair, not yet a standalone
dial-out/dial-in fax service or cross-backend adapter. No PDF
conversion is implied. Four live CI profiles use externally
generated input files.

### Stage 4D: external TIFF through libdmodem

```sh
./lab fax tiff document.tif --profile all --allow-fetch
./lab fax tiff document.tif --profile v34 --allow-fetch
```

Uses libdmodem's public native TIFF fax API and a bounded simulated
line (not SIP). Profiles: G.711 mu-law/A-law, UDPTL redundancy/FEC,
T.38 RTP, TPKT (TCP stream framing), V.34 over T.38 version 3.
The last requires 33600 bit/s on both endpoints. All profiles require
ECM, native complete/done status, page count and the upstream fax_doc
comparison of monochrome page rasters and resolution. TIFF container
hashes may differ. Build and compare in temporary output without
changing the production daemon or upstream source. Bundles contain
private input and received TIFF files. Colour/lossy comparison is
not supported by this strict monochrome comparison path. CI uses
the upstream two-page fixture. Live SIP TIFF and cross-backend fax
are separate; the public library does not supply SIP signaling.

### Independent BinModem fax endpoints (stage 4E1)

Run one bounded receive and one independent send in separate terminals
within the same loopback-only network namespace, with explicit SIP ports:

```sh
./lab fax receive --local-port 15060 --peer-port 15061 --profile t38 --expect-pages 2
./lab fax send page1.pbm page2.pbm --local-port 15061 --peer-port 15060 --profile t38
```

For a trusted, firewall-isolated host lab, append
`--allow-host-network` to **both** commands. The native SIP listener
may bind wildcard addresses and has no authenticated peer filter;
peer-port configures the loopback destination, not authorization.
Do not expose this service to an untrusted network. Without opt-in,
only a loopback-only network namespace is accepted. No registration
or arbitrary remote URI is implemented in this direct endpoint.

Both roles support the existing audio, t38, fallback and v34 profiles.
Receive stores pages in its own private bundle, optionally checks the
expected count and resolution, and otherwise accepts a uniform
standard or fine resolution. Send confirms native fax completion,
not remote raster equality. Receive confirms native status, page
events and stored raster dimensions; neither can independently prove
the other file is identical. The CI runs separate CLI processes and
compares the two archived documents byte-for-byte in audio and T.38.
Timeouts and failed calls retain separate evidence. No change to the
existing paired document command.

### Mixed fax engines over SIP audio (stage 4E2)

```sh
./lab fax interop page1.pbm page2.pbm --direction all
```

Requires both pinned production builds and Pillow installed in the lab
Python environment. Pillow is used solely to normalize PBM and bilevel
TIFF containers and check raster equality, not for fax coding. The
D-Modem fax API runs in a supervised PCM child; the existing BinModem
SIP line supplies PCMU/RTP in both directions. The other endpoint uses
the native BinModem fax engine. Two directions, ECM, native completion,
page count, resolution and exact decoded raster comparison. CI uses
two fine-resolution pages per direction, captures SIP/RTP and checks
the independent archive. This qualifies mixed fax engines, not mixed
native SIP stacks: the D-Modem daemon is not the SIP endpoint.
T.38 interop and a standalone D-Modem TIFF SIP service remain separate.

### Independent TIFF SIP endpoints (stage 4E3)

With both production builds available and Pillow installed in the
lab Python environment:

```sh
./lab fax tiff-endpoint build
./lab fax tiff-endpoint receive --local-port 15060 --peer-port 15061 --expect-pages 2
./lab fax tiff-endpoint send document.tif --local-port 15061 --peer-port 15060
```

Build once in the ModemLab tree; the generated host is checked against
a receipt (native revision, adapter, builder, production binary and
compiled executable hashes). Run send and receive independently in
the same isolated loopback namespace, or explicitly opt into a
trusted firewall-isolated host via --allow-host-network on both.
This is a one-call PCMU endpoint using the BinModem SIP line and
libdmodem's native T.30. The TIFF input is monochrome, 1–10 pages,
1728 pels wide, uniform standard or fine fax resolution. Each role
keeps its own TIFF, logs and optional PCAP. The receive count and
resolution checks are optional; the receiver never asserts equality
with an unknown remote original. CI verifies both resolutions and
rejects an incorrect expected page count even after native success.
No provider registration, arbitrary remote URI, T.38 switching or
new fax engine. The mixed SIP qualification remains separate.

### Stage 4E4: mixed-engine T.38

```sh
./lab fax interop page1.pbm page2.pbm --direction all --profile t38
```

The libdmodem public terminal cannot migrate from audio to T.38.
The external SIP endpoint therefore negotiates UDPTL before creating
its native T.30 terminal. The call begins with PCMU signaling/media
and switches via the existing SIP line; no external T.30 audio state
is started or restarted. Once negotiated, the public libdmodem IFP
mode exchanges packets with the existing BinModem UDPTL transport
and advances its native clock in 160-sample intervals. Both ends
must report T.38, native completion, ECM and exact page rasters.
The external host and SIP side must agree on IFP tx/rx counters and
version. Two new CI calls, both directions. No fallback in this
explicit profile; refusal or negotiation timeout fails. Not V.34
relay; BinModem does not implement that feature. This is mixed fax
engines, not mixed SIP stacks. Independent TIFF endpoints retain
their existing PCMU-only interface.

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

## Stage 6B4g1: BinModem tone fax document adapter

```sh
./lab fax document page.pgm --tone grey --profile audio
./lab fax document page1.ppm page2.ppm --tone colour --profile t38
./lab fax document page.ppm --tone colour --profile v34
```

Accept canonical 8-bit P5 (grey) or P6 (colour), 1728 pixels across,
1–2287 lines, up to ten pages of the same tone. The pinned native
Picture/JPEG API performs CIELAB conversion and encoding at 200 ppi.
No silent resampling or monochrome fallback qualifies as tone fax.
Both endpoints must positively report JPEG and the requested component
count. Archive the caller's encoded JPEG and its native decoded reference,
receiver JPEG, CIELAB samples and an sRGB PPM preview. Require exact JPEG,
decoded samples and preview equality page by page, not equality with the
original lossy source. Three new CI calls cover grey audio, two colour
T.38 pages and colour V.34. Existing monochrome profiles unchanged.
No D-Modem colour interoperability claim.

## Stage 6B4g2: D-Modem supplementary services over direct SIP

```sh
./lab services sms
./lab services sms-deliver
./lab services sms-empty
./lab services contactid
./lab services contactid-retry
./lab services all
```

These bounded local qualification calls use two unmodified D-Modem
processes and native +MS=SMS or +MS=CONTACTID on their serial DTEs.
The SMS cases exercise GSM 7-bit (including escapes), UCS2, raw TPDU,
invalid input, a named service-centre delivery and empty SMS_REL.
Contact ID uses synthetic reports, automatic checksum insertion,
invalid input and a deliberately bad checksum followed by a valid
report. Require exact native DTE messages and ACK/NAK/error order,
CONNECT 1200 or 40 respectively, positive native pump markers and
remote NO CARRIER after release/HUPCL. No external SIP targets or
alarm/SMS services are contacted. Capture is optional as elsewhere;
results and native logs are consolidated per invocation. These are
qualification interfaces, not public SMS gateways or alarm receivers.
V.18 and concurrent audio/data have separate dedicated campaigns.

## Stage 6B4g3: native V.18 text telephones over SIP

```sh
./lab textphone tty
./lab textphone telex
./lab textphone minitel
./lab textphone v18
./lab textphone auto-tty
./lab textphone all
```

15 direct localhost D-Modem profiles: tty, telex, edt, dtmf, v21,
bell103, minitel, v18, auto-tty, auto-tty50, auto-edt, auto-dtmf,
auto-v21, auto-minitel and call-minitel. Select the native +MV18S,
+MV18R and +MBAUDOT settings and read them back. Require exact CONNECT
rates, mode report before CONNECT on automoding endpoints, actual pump
creation and discovered mode in logs, and complete text in each direction
including native Baudot uppercase conversion. For carrierless auto
answering the caller can transmit a first message before answerer
CONNECT, after the upstream's documented 2.5 s guard; keep subsequent
DTE bytes without flushing. Half-duplex turns are separated by a quiet
guard. Require remote NO CARRIER after HUPCL. New CI job and parser/
negative evidence selftests. No claim of an interactive accessibility
service, additional upstream-unimplemented V.18 options or physical
textphone interoperability. See final campaign evidence.

## Stage 6B4g4: simultaneous voice and data over native SIP

```sh
./lab voice-data v61
./lab voice-data v70
./lab voice-data all
```

Two D-Modem processes use the pinned --dsvd-audio interface and V.8 bis
ASVD/DSVD negotiation. Each voice subprocess supplies an independent
440/700 Hz S16_LE 8 kHz tone and records the received PCM with monotonic
sample timestamps. During bidirectional paced DTE payload transfer,
require opposite-tone energy in both receivers, exact bytes and native
channel open/close, V.61 4800 or V.70 V.76 audio/data evidence. No audio
loopback, injected receive samples or external calls. This is a bounded
qualification of concurrent channels, not a microphone/speaker UI.

CI triage: textphone run 48821632539 failed with SIP 480 before answer;
the reused originator did not pass -L. Artifact 16542418636 also showed
MNP10 start at V.22. Service artifact 16543011724 showed numeric +MS
readback (12 SMS, 5 Contact ID), not a name. Enable listening only for
answerers, disable MNP10 and EC on text/service pumps, and verify actual
numeric selection. Original failures remain recorded; see final campaign evidence for subsequent runs.

## Stage 6B4g5a: vendor native controls and numeric SIP dial targets

```sh
./lab line vendor --allow-fetch
```

31 pinned native GoogleTest cases: eight core (secondary-channel AT
selection, ZyXEL security state machine, ATCK and legacy fax controls,
two-page variants), 14 Hayes ADC/XID/AFT/E96 cases, six ZyXEL legacy
cryptographic protocol vectors, three USR feature exchanges. Strict
inventory and XML evidence, isolated build, no production edits. Native
simulation is not a user-facing callback, fax or encryption service;
legacy crypto is not recommended for protecting real information.

Service CI triage: artifacts 16544746585 and 16542434245 show the
caller failing with "no error correction: the link fails" after pump
selection. The frozen Modem::read_dial_mods scans the whole URI for
J/K/O; O in anonymous sets reliable MNP and overrides +ES. For direct
D-Modem self-pairs use numeric sip:99@127.0.0.1, also in SMS, textphone
and voice/data. Verify RAW readback for the two carrierless services.
Mixed-backend routing remains unchanged in that historical change.
Rerun baseline, link and service campaigns because this changes actual
link selection, not merely a label. Prior voice/data run passed both
profiles but was affected by the accidental dial modifier; retain
that historical evidence and requalify with the numeric URI.

## Stage 6B4g5b: V.34 auxiliary channel and mixed SIP dial targets

```sh
./lab run dmodem dmodem --mode v34-aux --size 16K --error-control auto --timeout 180
```

The frozen native pump implements MP bit 28, 200 bit/s in each direction,
and DSP_V34_AUX=2, an internal PRBS generator/checker. Request AT*S1
and set the native test mode on both ends. Require V.34 data-rate logs
with negotiated auxiliary channel and at least 100 error-checked bits
with zero errors on each endpoint, plus ordinary exact payload and
hangup evidence. Minimum 4 KiB, default campaign 16 KiB. No claim of
user-accessible auxiliary DTE: the upstream only exposes ones or PRBS.
Only direct loopback D-Modem self-pairs; not physical or mixed routes.

D-Modem's dial modifiers also affect the other backend names, all of
which contain O. Use numeric sip:99 for every D-Modem direct originator,
matching the already-used v90modem destination convention. Keep other
originators' URIs and all physical/user dial strings unchanged. Rerun
mixed baseline to verify the change. See final campaign evidence; no upstream edits.

## Stage 6B4g5c: native x2 upgrade host qualification

```sh
./lab analyze fixtures --backend dmodem
./lab analyze selftest
```

The native tools campaign includes the two pinned host test suites, 12
cases each. Exact per-suite case names, totals and process status are
required; skipped, missing and unknown cases cannot pass. These tests
exercise the host menu, feature selection, no-change paths, control
errors, report parsing, timeouts and result handling with simulated DTE
and control streams. They do not run a live modem call or change a
physical modem's feature records. The native D-Modem link tests remain
separate. Operational exec-profile routing and Courier interoperability
remain open. No firmware, upstream code or production binary changes.

## Stage 6B5a: library legacy carrier and rate controls

```sh
./lab run libv90modem dmodem --mode v22-1200 --size 256 --error-control auto
./lab run dmodem libv90modem --mode v32 --size 256 --error-control auto
./lab run libv90modem libv90modem --mode v32bis-7200 --size 1K --error-control auto
```

Both mixed directions are accepted with D-Modem, BinModem and v90modem.
The frozen public API ignores rate ceilings for V.22; the remote peer
requests the mode. V.32 identity comes from the remote rate signal, not
a rate cap. The adapter uses the native modulation mask and rejects
wrong library carrier before releasing data. Five V.32-family self-pair
profiles expose the native symmetric ceiling at 4800, 7200, 9600,
12000 and 14400; both initial connection banners must match the requested
rate. These are rate profiles, not a forced V.32 handshake. All 17 routes
have live CI cases with exact payload and normal termination; see final campaign evidence.

## Stage 6B5b: digital-bearer XID and PPP protocol transcript

```sh
./lab run v90modem v90modem --mode v120-verify --size 1K
./lab run v90modem v90modem --mode v120-verify-56 --size 1K
./lab v90-clear ppp-session
./lab v90-clear ppp-session-56
```

Native ME_V120_VERIFY is used for UI-only verification. A complete PCAP
is required for this specific profile: independently decode both
CLEARMODE RTP streams, remove HDLC bit stuffing, verify FCS and require
both XID commands and responses before UI data. Payload alone cannot
prove XID, since the upstream proceeds after unanswered retries.
Ordinary capture policy for other modes is unchanged.
The dedicated PPP fixtures exchange 12 valid RFC 1661/1332/791/792
frames in protocol order, including LCP, IPCP, IPv4 ICMP echo/reply and
termination. Every frame must arrive byte-exact with valid async FCS
and native frame counts. This is a scripted DTE transcript, not an
independent PPP stack, pppd network session or IP routing test.
See final campaign evidence; no upstream edits.

## Stage 6B5c: native BBS and ZMODEM over mixed SIP

```sh
./lab bbs selftest
./lab bbs all --mode v32bis
./lab bbs all --mode v34
./lab bbs file --file ./example.bin --mode v34
```

The pinned BinModem `modem-sip --bbs` serves its own ANSI screens,
login demo, bulletins, online list, chat and goodbye. D-Modem originates
on localhost. Three profiles per mode exercise terminal and native
ZMODEM sending of text and binary files through real SIP. The independent
lrzsz `rz` receiver must return success, exactly one file, matching bytes
and SHA-256, and the native sender must report Done. User file (1..65536
bytes) is copied into the private campaign directory as MODEMLAB.BIN;
its contents and the received copy remain in the resulting bundle.
Use non-sensitive inputs. Demo login does not authenticate users. No
public BBS deployment or new protocol implementation. See final campaign evidence.

## Stage 6B5d: explicit BinModem link controls

```sh
./lab run binmodem binmodem --mode v34 --error-control lapm --compression v44 --size 4K
./lab run binmodem binmodem --mode v32bis --error-control mnp --compression none --bin-mnp-class 3 --size 4K
./lab run binmodem binmodem --mode v22bis --error-control mnp --compression mnp5 --size 1K
```

V.22 1200, V.22bis, V.32, V.32bis and V.34 self-pairs expose LAPM
(none/V.42bis/V.44) and MNP (class 2/3/4 without compression, class 4
with MNP5). `+ES`, `+DS`, `+DS44`, `+MNP` readback is checked natively;
`%C` is applied for MNP5. Actual error-control and compression names on
both endpoints, payload and hangup must match. The class setting is a
ceiling; requested exact negotiated class is required by qualification.
The 35 live cases are independent of the conventional route count.
All 35 passed at f476600 ([CI 48858522025](https://github.com/redddcyclone/ModemLab/actions/runs/48858522025)); no upstream edits.

## Stage 6B5e: native x2 host operational profile staging

```sh
./lab x2-host selftest
./lab x2-host render ./x2-python --extension 5553000 --implementation python
./lab x2-host render ./x2-go --extension 5553000 --implementation go
```

Creates a new private directory, the pinned Python source or an offline
native Go build, `dmodem.conf`, `extensions.conf` and manifest. Both
profiles use `mode = exec` and `AT+X2UP=1`: the host first queries records;
only the caller can elect to apply changes in the native menu. A synthetic
read-only query without a control fd exercises the staged executable.
No service installation, global config changes or automatic routing.
Use a private caller context and review permissions; actual service
requires native app_dmodem or dmodem-ari and a suitable Courier. Logs
can contain modem serial numbers and caller ID. Both read-only host
fixtures passed ([CI 48855083767](https://github.com/redddcyclone/ModemLab/actions/runs/48855083767)); live upgrade remains unqualified.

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
