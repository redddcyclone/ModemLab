# Usage

[Back to ModemLab](../README.md)

## Command overview

For the short operational guide, start with [quickstart](quickstart.md).
The historical qualification details below are retained as evidence.

| Command | Purpose |
| --- | --- |
| ./lab setup | Prepare Python environment |
| ./lab doctor | Inspect host readiness |
| ./lab status | Inspect revisions and builds |
| ./lab config check | Validate configuration |
| ./lab inventory | Collect inventory |
| ./lab profile MODEM | Inspect resolved AT profile |
| ./lab serial probe MODEM | Test serial communication |
| ./lab run MODEM SERVER | Automate a complete call |
| ./lab run manual SERVER | Serve an external client |
| ./lab client MODEM SERVER | Run the physical client separately |
| ./lab server SERVER MODE | Run a software modem separately |
| ./lab batch --suite | Run software checkpoint |

Use ./lab help and the relevant command's --help for details.

## Automated calls

    ./lab run courier dmodem --mode v90 --size 64K

The orchestrator starts the server, initializes the physical
modem, dials the configured route, transfers binary data,
hangs up and collects results.

## Direct software calls

    ./lab run dmodem v90modem --mode v34 --size 64K

Direct SIP calls require neither Asterisk nor physical modems.
Supported software pairings:

    ./lab run dmodem v90modem --mode v34
    ./lab run v90modem v90modem --mode v34
    ./lab run dmodem dmodem --mode v34
    ./lab run v90modem dmodem --mode v34

All four pairings are validated at V.34.
D-Modem as a direct answerer uses bounded binary echo and
requires NO CARRIER after the complete requested payload.

The v90modem self-pair supports V.34, V.90 and V.92
with automatic error control:

    ./lab run v90modem v90modem --mode v90 --size 64K
    ./lab run v90modem v90modem --mode v92 --size 64K

Direct V.92 calls explicitly enable experimental PCM upstream
in both endpoints.

Validated negotiated rates on the pinned upstream revision:

| Mode | Downstream | Upstream |
| --- | ---: | ---: |
| V.34 | 33600 | 33600 |
| V.90 | 56000 | 31200 |
| V.92 | 56000 | 48000 |

These results describe direct software calls over local SIP,
not interoperability with physical analogue telephone lines.
Requested modulation does not prohibit upstream fallback.

The libv90modem direct answerer supports V.34 experiments:

    ./lab run v90modem libv90modem --mode v34 --size 64K
    ./lab run dmodem libv90modem --mode v34 --size 64K

On the pinned upstream revisions, v90modem originating
toward libv90modem passed three binary roundtrip tests,
including 64 KiB transfers with and without pacing.

D-Modem originating toward libv90modem failed all three
V.34 attempts with DX_ERR_B1 during Phase 4.

The failing pairing remains available for interoperability
research. It is not classified as validated compatibility.

BinModem is also available as a direct software answerer:

    ./lab run dmodem binmodem --mode v34 --size 64K
    ./lab run v90modem binmodem --mode v34 --size 64K

Both pairings passed three V.34 tests each at 33600 bit/s,
including binary integrity and confirmed remote hangup.

The BinModem SIP implementation binds wildcard IPv4 sockets.
Use a trusted laboratory network, even for direct local calls.

BinModem can also originate direct software calls:

    ./lab run binmodem v90modem --mode v34 --size 64K
    ./lab run binmodem binmodem --mode v34 --size 64K

The native adapter exposes separate private Unix sockets
for binary DTE traffic and hangup control. The common Python
roundtrip engine verifies payload integrity and throughput.

BinModem originating calls are validated against all four
software answerers at V.34, including 64 KiB paced and
unpaced transfers:

    ./lab run binmodem dmodem --mode v34
    ./lab run binmodem libv90modem --mode v34

All four originating routes use the same binary DTE transport.

libv90modem can originate direct software calls:

    ./lab run libv90modem libv90modem --mode v34 --size 64K
    ./lab run libv90modem v90modem --mode v34 --size 64K

The originator uses the public libv90modem API, a local SIP/RTP
adapter and an isolated binary Unix socketpair.

The same roundtrip engine verifies data integrity for all
software originators. The libv90modem caller waits for the
native error-control layer to become ready before transferring
payload data.

All four libv90modem originating routes are validated at V.34,
including 64 KiB paced and unpaced transfers:

    ./lab run libv90modem dmodem --mode v34
    ./lab run libv90modem binmodem --mode v34

The libv90modem originator currently terminates calls with
a confirmed SIP BYE and clean DSP shutdown. This does not
claim a native modem-protocol cleardown.

### V.34 software interoperability matrix

All sixteen originating and answering combinations are implemented
and tested on the pinned upstream revisions.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | PASS | PASS | PASS | PASS |
| D-Modem | PASS | PASS | FAIL | PASS |
| libv90modem | PASS | PASS | PASS | PASS |
| BinModem | PASS | PASS | PASS | PASS |

Fifteen combinations completed verified binary transfers and
confirmed hangup. D-Modem originating toward libv90modem
failed during V.34 Phase 4 with DX_ERR_B1.

The opposite direction, libv90modem originating toward D-Modem,
is validated. Compatibility is therefore directional.

These observations describe the pinned revisions and tested
configuration, not a universal compatibility guarantee.

### v90modem PCM interoperability

The v90modem analogue originator supports V.90 and V.92
requests toward all four software answerers.

| Answerer | Requested V.90 | Requested V.92 |
| --- | --- | --- |
| v90modem | V.90 56000/31200 | V.92 56000/48000 |
| D-Modem | V.90 56000/31200 | V.90 fallback |
| libv90modem | V.90 56000/28800 | V.90 fallback |
| BinModem | V.90 56000/31200 | V.90 fallback |

Rates are downstream/upstream in bit/s.

All fifteen calls in the cross-backend experiment completed
verified binary transfers and confirmed hangup.

All six cross-backend V.90 attempts negotiated the requested
modulation. All six cross-backend V.92 attempts completed
successfully but negotiated V.90 instead.

Observed V.92 limitations:

- D-Modem offered PCM upstream, but the analogue originator
  reported a B1d timeout and restarted Phase 2.
- libv90modem attempted V.92 through Phase 4 before returning
  to V.90.
- BinModem negotiated V.90 without observed V.92 PCM training.

Successful fallback is not validated compatibility with the
originally requested modulation.

### BinModem PCM interoperability

BinModem can originate V.90 and V.92 requests toward
all four software answerers.

| Answerer | Requested V.90 | Requested V.92 |
| --- | --- | --- |
| v90modem | V.90 56000/31200 | V.90 fallback |
| D-Modem | V.90 56000/33600 | V.90 fallback |
| libv90modem | V.90 56000/26400 | V.90 fallback |
| BinModem | V.90 56000/31200 | V.90 fallback |

Rates are downstream/upstream in bit/s.

All seventeen calls completed verified binary transfers
and confirmed hangup. Eight V.90 attempts negotiated V.90.
Eight V.92 requests negotiated V.90 instead.

No V.92 training was observed in the originating native
logs of these eight V.92 requests.

### libv90modem PCM interoperability

The libv90modem analogue originator uses the public linear
receive API with decoded PCMU samples, while preserving
native G.711 transmit codewords.

| Answerer | Requested V.90 | Requested V.92 |
| --- | --- | --- |
| v90modem | DIL failure | V.92 48000/28000 |
| D-Modem | V.90 33333/31200 | V.92 48000/37333 |
| libv90modem | V.90 33333/28800 | V.92 48000/38666-40000 |
| BinModem | V.90 33333/31200 | V.90 fallback |

Rates are downstream/upstream in bit/s.

Fourteen of sixteen libv90modem PCM attempts completed
verified binary transfers. Twelve negotiated the requested
modulation, two negotiated V.90 fallback, and two failed
during V.90 Phase 3 with V90A_ERR_DIL.

The two DIL failures toward v90modem were reproduced
in a subsequent failure-finalization experiment.

After a confirmed SIP BYE, the supervisor allows the
answerer to finish naturally before interrupting it.
The failure-finalization experiment passed all 55
regression tests and preserved all five answerer archives,
including the two failed negotiations.

A failed negotiation remains a failed call even when
both native DSP processes return zero.

### D-Modem PCM roles

The pinned D-Modem implementation supports both
analogue and digital PCM roles over SIP.

Its SIP client supports V.90, V.92, K56flex and x2.
S117 selects automatic (0), digital (1), or
analogue (2) PCM operation on a digital line.

See the pinned upstream documentation in
D-Modem/docs/dsp/sip-client.md and its technical
details, and the corresponding role selection
in dsp/dp_v34.cpp.

The earlier restriction against D-Modem PCM
origination reflected an obsolete upstream
limitation. These originator routes require
separate ModemLab validation.

V.91 remains a distinct digital-to-digital mode.

### D-Modem analogue PCM origination

The D-Modem caller supports V.90 and V.92 over SIP
using the native analogue PCM role (S117=2).

A D-Modem answerer explicitly selects the digital
role (S117=1) for these profiles.

Both adapters verify the S117 readback.

    ./lab run dmodem dmodem --mode v90 --size 4K
    ./lab run dmodem libv90modem --mode v92 --size 4K

The initial matrix disabled quick connect with
DSP_V90A=1, DSP_V92A=1, DSP_V92A_UP=1 and
DSP_V92A_QC=0.

| Answerer | V.90 | V.92 |
| --- | --- | --- |
| D-Modem | 56000/33600 | 56000/41333 |
| libv90modem | 56000/28800 | 56000/44000 |
| BinModem | 56000/31200 (capture incomplete) | V.90 fallback |
| v90modem | 56000/31200 | B1u acquisition failure |

Rates are downstream/upstream in bit/s.

| Answerer | Mode | Useful bit/s per direction |
| --- | --- | --- |
| D-Modem | V.90 | 21534.99 |
| D-Modem | V.92 | 26893.32 |
| libv90modem | V.90 | 22186.93 |
| libv90modem | V.92 | 30915.63 |
| BinModem | V.90 | 19277.47 |
| v90modem | V.90 | 21558.16 |

All payloads were 4096 bytes.

Six of eight candidate calls established the requested
carrier and completed exact binary roundtrips.

Five of those six also had complete packet captures.
The BinModem V.90 call passed binary integrity and
native carrier cross-checks, but tcpdump reported
ten kernel-dropped packets. Capture revalidation is
required before full qualification.

The BinModem V.92 request completed a verified V.90
fallback at 56000/31200 bit/s.

The v90modem V.92 answerer failed to acquire B1u at
48000 bit/s after two attempts and retraining.
The caller reported a local CONNECT, but no payload
was verified. This is a failed call, not a valid
V.92 connection.

All ten answerer archives matched the embedded
answerer results. Nine of ten calls completed
verified roundtrips, including both references.

The collection audit reported failure solely because
of the incomplete BinModem V.90 packet capture.

Both V.91 and BinModem-to-D-Modem V.90 references
passed. All 121 regression tests passed.

The upstream repositories remain pinned and unchanged.

### D-Modem K56flex and x2 origination

The native D-Modem caller supports K56flex and x2
over SIP, using AT+MS=56 and AT+MS=X2.

    ./lab run dmodem dmodem --mode k56 --size 4K
    ./lab run dmodem libv90modem --mode x2 --size 4K

The legacy PCM protocols select their roles through
their native negotiation procedures.

| Answerer | K56flex | x2 |
| --- | --- | --- |
| D-Modem | 56000/31200 | 32000/24000 |
| libv90modem | 56000/31200 | 32000/24000 |
| BinModem | 56000/31200 | 32000/24000 |
| v90modem | NO CARRIER | NO CARRIER |

Rates are downstream/upstream in bit/s.

| Answerer | Mode | Useful bit/s per direction |
| --- | --- | --- |
| D-Modem | K56flex | 21023.73 |
| libv90modem | K56flex | 23410.19 |
| BinModem | K56flex | 20480.79 |
| D-Modem | x2 | 15887.18 |
| libv90modem | x2 | 18835.42 |
| BinModem | x2 | 17068.39 |

All six successful candidate calls negotiated the
requested carrier, with cross-checked native rates
and exact 4096-byte binary roundtrips.

The v90modem K56flex answerer detected the upstream
S/S-bar but exhausted subsequent audio acquisition.

The v90modem x2 answerer accepted the upstream MP
but timed out in RECORD_TX without receiving E.
The D-Modem caller did not recognize the expected
server record and attempted V.32bis fallback before
the call ended.

These are observed interoperability failures.
Their exact DSP causes remain unverified.

The successful x2 calls established the initial
32000/24000 rates. Higher rates and subsequent
renegotiation are not covered by these short calls.

The previously incomplete D-Modem-to-BinModem V.90
capture was repeated successfully at 56000/31200,
with 19278.77 useful bit/s and no capture drops.

The D-Modem-to-libv90modem V.92 reference also passed
at 56000/44000, with 30999.84 useful bit/s.

All ten calls produced complete packet captures and
matching answerer archives, including both failures.

All 121 regression tests passed. The collection
audit passed with no issues.

The sixteen additional D-Modem PCM originator
routes have now been evaluated:

- V.90: four of four.
- V.92: two of four.
- K56flex: three of four.
- x2: three of four.

The upstream repositories remain pinned and unchanged.

### V.92 quick connect and fast parameter exchange

Five D-Modem self-pair calls independently validated
full training, short phase 2, quick connect, and fast
parameter exchange initiated by either PCM endpoint.

All calls transferred 65536 bytes in each direction,
with matching SHA-256, native V.92 at 56000/41333
bit/s, confirmed hangup and complete packet captures.

| Experiment | Dial-to-CONNECT (s) | Useful bit/s per direction |
| --- | --- | --- |
| Full training | 14.740630 | 35520.96 |
| Short phase 2 | 12.541456 | 36259.36 |
| Quick connect and short phase 2 | 11.420814 | 36258.47 |
| Analogue-initiated FPE | 12.540749 | 34267.27 |
| Digital-initiated FPE | 12.540659 | 34583.57 |

Full training used DSP_V92A_QC=0, DSP_V92_QC=0
and DSP_V92_SHORT2=0.

Short phase 2 was then enabled independently.

Quick connect additionally enabled DSP_V92A_QC=1
and DSP_V92_QC=1. Native QC1a, QCA1d, ANSpcm and
TONEq evidence confirmed the abbreviated phase 1.

Short phase 2 saved 2.199174 seconds. Adding quick
connect saved a further 1.120642 seconds, for a
total reduction of approximately 22.5 percent.

FPE was triggered three seconds into native DATA:

- DSP_V92A_FPE=3000c (analogue endpoint).
- DSP_V92_FPE=3000 (digital endpoint).

Both endpoints confirmed FPE completion, including
E2u, FB1u and B1u, followed by continued DATA.

The upstream rate remained 41333 bit/s in both
FPE calls. Actual rate changes and automatic
adaptation to channel degradation are not covered
by this experiment.

These tests validate the abbreviated training
procedures, not persistent learned parameters
across calls or real telephone network call waiting.

All 121 regression tests passed. All five call
archives and their nested answerer archives were
verified. All five feature audits passed.

No adapter or upstream source changes were required.

### V.92 modem-on-hold

Five D-Modem self-pair calls evaluated the native
V.92 modem-on-hold procedure with PCM upstream.

The trigger DSP_V92_MOH_REQ=3000:5 was isolated
temporarily to the requesting endpoint.

DSP_V92_MOH=5 granted a T1 of 60 seconds.
DSP_V92_MOH=0 denied the request.

All calls requested 65536 bytes in each direction
and initially established V.92 at 56000/41333 bit/s.

| Experiment | MOH response | Resumption | Verified bytes |
| --- | --- | --- | --- |
| Control | None | Normal DATA | 65536 |
| Analogue request, granted | MHack | V.92 DATA | 65536 |
| Analogue request, denied | MHnack | Failed | 8192 |
| Digital request, granted | MHack | Failed | 10752 |
| Digital request, denied | MHnack | Failed | 10752 |

All four MOH transactions exchanged the requested
MH signals. Three failed during subsequent recovery.

The analogue-initiated granted hold resumed V.92
with PCM upstream at the original rates, retaining
the SIP session and completing an exact roundtrip
without a second serial CONNECT.

Transfer time increased from 14.179755 seconds
in the control to 32.319559 seconds with MOH.

Both denied requests exchanged MHnack and MHfrr.
However, both endpoints transmitted ANSam during
the fast reconnect procedure and eventually
disconnected without resuming DATA.

The granted digital-initiated request completed
MHack, the five-second hold and detection of ANSam.
Recovery failed during the subsequent training
with a no-tone-B timeout at the analogue endpoint.

These are limitations observed in the pinned
D-Modem implementation, not validated MOH variants.

All five answerer archives matched the embedded
results. All five packet captures were complete,
including the three failed calls.

All 121 regression tests passed. Collection
integrity passed independently of call success.

The experimental adapter changes were restored.
No upstream changes were made.

Real call waiting, external telephone calls during
hold and physical modem interoperability were
not tested.

### V.91 digital-to-digital calls

D-Modem supports direct digital V.91 calls:

    ./lab run dmodem dmodem --mode v91 --size 64K
    ./lab run dmodem dmodem --mode v91 --size 256K

Both endpoints select V.91 explicitly. All four validation
calls negotiated 62666 bit/s in each direction, with native
V.91 DATA evidence, verified binary integrity and confirmed
hangup.

| Payload | Offered payload rate | Verified throughput |
| --- | ---: | ---: |
| 4 KiB | Unlimited | 30365 bit/s |
| 64 KiB | Unlimited | 40023 bit/s |
| 256 KiB | Unlimited | 40643 bit/s |
| 64 KiB | 32000 bit/s | 31320 bit/s |

Verified throughput is measured per direction by the common
roundtrip engine. The 256 KiB test achieved approximately
81285 bit/s aggregate bidirectional payload throughput.

The negotiated carrier rate is distinct from application
throughput and does not guarantee identical performance
with different transfer windows or workloads.

V.91 is currently exposed only between two D-Modem endpoints.

### V.32bis interoperability

All sixteen software originator/answerer combinations
were validated at 14400 bit/s in both directions.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | PASS | PASS | PASS | PASS |
| D-Modem | PASS | PASS | PASS | PASS |
| libv90modem | PASS | PASS | PASS | PASS |
| BinModem | PASS | PASS | PASS | PASS |

All sixteen routes completed verified binary transfers
and confirmed hangup at the requested modulation.

BinModem uses its native V32B selection for V.32bis,
rather than V32, which selects the original V.32.

The final matrix expansion passed all 53 Python and
native regression tests, nine live calls and nine
packet captures.

D-Modem originating toward libv90modem works at V.32bis,
despite the observed V.34 Phase 4 incompatibility.

### V.32terbo interoperability

D-Modem and BinModem support V.32terbo in both
originating and answering roles.

    ./lab run dmodem binmodem --mode v32terbo --size 64K
    ./lab run binmodem dmodem --mode v32terbo --size 64K

The D-Modem adapter selects carrier 232. The BinModem
adapter selects V32T.

All four combinations completed both 4 KiB and 64 KiB
verified binary transfers at 19200 bit/s in each direction.

| Originator | Answerer | Verified 64 KiB throughput |
| --- | --- | ---: |
| D-Modem | D-Modem | 17246.31 bit/s |
| D-Modem | BinModem | 15348.03 bit/s |
| BinModem | D-Modem | 15395.80 bit/s |
| BinModem | BinModem | 15690.65 bit/s |

All 54 regression tests, eight V.32terbo calls and two
V.32bis reference calls passed. All ten answerer archives
were preserved.

All eight V.32terbo packet captures passed. The D-Modem
V.32bis reference capture reported 54 kernel drops without
affecting verified application data integrity.

No upstream modifications were required.

### V.32 interoperability

All nine combinations of v90modem, D-Modem and
BinModem were validated at 9600 bit/s in both directions.

| Originator / Answerer | v90modem | D-Modem | BinModem |
| --- | --- | --- | --- |
| v90modem | PASS | PASS | PASS |
| D-Modem | PASS | PASS | PASS |
| BinModem | PASS | PASS | PASS |

The caller and answerer explicitly select V.32.
Native DSP evidence confirms the V.32 family at 9600 bit/s.

The libv90modem public API shares its V.32 and V.32bis
modulation mask. A 9600 bit/s ceiling alone does not
exclude the V.32bis-specific 7200 bit/s rate. Explicit
V.32-only selection is therefore not exposed for that
backend.

The validation was performed without root on WSL2.
All 55 Python and native regression tests, nine V.32
calls and two V.32bis/V.32terbo reference calls passed.
All eleven packet captures completed without kernel drops.

### V.22bis interoperability

All sixteen software originator/answerer combinations
completed verified binary transfers in the V.22 family.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | 2400 | 2400 | 2400 | 1200 |
| D-Modem | 2400 | 2400 | 2400 | 2400 |
| libv90modem | 2400 | 2400 | 2400 | 2400 |
| BinModem | 2400 | 2400 | 2400 | 2400 |

Rates are symmetric line rates in bit/s.

The canonical ModemLab mode is v22bis. The v90modem
adapter translates it to the native v22 identifier,
preserving the existing native-mode alias.

The initial BinModem self-pair negotiated V.32bis
instead of V.22bis because its unrestricted maximum
rate allowed V.32bis in its V.8 menu.

The adapter now selects AT+MS=V22B,1,0,2400 and verifies
the native AT+MS? response before starting a call.
Both repeated self-pair calls then negotiated 2400 bit/s.

The v90modem-to-BinModem route consistently negotiates
1200 bit/s within the V.22 family. Two repeated calls
completed verified transfers at approximately 933 bit/s
of application payload, with LAPM and V.42bis.

The final validation passed 57 Python and native
regression tests, eleven live calls, eleven complete
packet captures and all answerer archives.

The libv90modem V.34 and V.92 reference calls also
passed without root in the preceding matrix experiment,
completing unprivileged validation of all four software
originator implementations.

### V.21 interoperability

All sixteen direct software routes can be selected
with the canonical v21 mode at 300 bit/s.

    ./lab run v90modem binmodem --mode v21 --size 256
    ./lab run libv90modem dmodem --mode v21 --size 256

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | PASS | PASS | PASS | PASS |
| D-Modem | Carrier failure | PASS | PASS | PASS |
| libv90modem | Carrier failure | PASS | PASS | PASS |
| BinModem | PASS | PASS | PASS | PASS |

Fourteen routes completed verified binary transfers at
300 bit/s in both directions.

Under the automatic direct-software V.21 profile:

- The v90modem adapter applies native RAW selection
  using AT+ES and verifies the negotiated protocol.
- The libv90modem adapter uses its public asynchronous
  start-stop API rather than V.42 detection.
- Routes involving v90modem, or originating with
  libv90modem, wait for positive local answerer DATA
  readiness before transferring application bytes.
- Other modulations retain their existing EC transport
  and do not use the V.21 readiness barrier.

The readiness barrier coordinates the two local
laboratory adapters. It does not insert modem protocol
messages, discard bytes or use a fixed handshake delay.

D-Modem and libv90modem originating toward v90modem
reproducibly fail before CONNECT. The latter reports
V8_ERR_NO_TONE. These directional carrier failures
remain visible as unsuccessful calls and are not
treated as successful binary transfers.

Natural answerer finalization is also allowed after
a native caller terminates following a dial attempt.
This preserves failure reports without implying that
the modem negotiation succeeded.

Final unprivileged WSL2 validation passed 77 regression
tests, fourteen V.21 calls and three reference calls
(V.34, V.22bis and V.92). Both known carrier failures
were reproduced, and all nineteen answerer archives
and packet captures were preserved.

All four upstream repositories remained unmodified
at their pinned revisions.

### V.22 at 1200 bit/s

The canonical mode v22-1200 selects the V.22 family
at 1200 bit/s in both directions.

    ./lab run v90modem binmodem --mode v22-1200 --size 512
    ./lab run dmodem dmodem --mode v22-1200 --size 512

All nine selectable direct software routes passed.

| Originator / Answerer | v90modem | D-Modem | BinModem |
| --- | --- | --- | --- |
| v90modem | RAW | AUTO | RAW |
| D-Modem | RAW | AUTO | RAW |
| BinModem | AUTO | AUTO | AUTO |

The v90modem adapter uses its native v22-1200 mode.
D-Modem uses AT+MS=V22,0,1200,1200.
BinModem uses AT+MS=V22B,0,1200,1200, with exact
native selection readback.

BinModem reports its V.22bis datapump family even
when operating at 1200 bit/s. The negotiated rate
and native datapump evidence are verified independently.

The public libv90modem API does not currently expose
an exclusive V.22 1200 selection. It is therefore
excluded from this explicit-rate software matrix.

Under automatic software policy, the four RAW
routes in the table use explicit native RAW on both
endpoints and wait for positive answerer DATA readiness.
The other five routes retain automatic native EC.

These profiles do not change the public software
error-control policy or other modulation profiles.

Final unprivileged validation passed 80 regressions,
all nine routes with 512-byte payloads, two additional
self-pair calls with 256 and 1024 bytes, and four
reference calls. All fifteen calls preserved complete
answerer archives and packet captures.

An earlier self-pair observation contained three
surplus answerer bytes after a verified payload.
It did not recur in the three traced final self-pair
calls. Its origin remains unconfirmed.

No byte filtering, tolerance or native process failure
suppression is used. An earlier intermittent V.34
answerer SIGSEGV also did not recur in the two final
V.34 reference calls.

All four upstream repositories remain pinned and
unmodified.

### Bell 103 interoperability

The canonical b103 mode selects Bell 103 at 300 bit/s.

    ./lab run v90modem libv90modem --mode b103 --size 256
    ./lab run libv90modem binmodem --mode b103 --size 256

All sixteen direct software routes passed verified
binary transfers at 300 bit/s in both directions.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | PASS | PASS | PASS | PASS |
| D-Modem | PASS | PASS | PASS | PASS |
| libv90modem | PASS | PASS | PASS | PASS |
| BinModem | PASS | PASS | PASS | PASS |

The v90modem adapter applies verified native RAW.
The libv90modem adapter uses its public asynchronous
start-stop transport. All Bell 103 routes coordinate
positive local answerer DATA readiness.

D-Modem selects AT+MS=B103,0.
BinModem selects its native B103 carrier.

The libv90modem originator offers Bell 103 alone.
Its answerer enables V90M_MOD_V22 together with
V90M_MOD_BELL103 to reach the public library's
legacy Bell detection path after V.8.

The adapter rejects unexpected negotiated carriers
before exposing DATA. Bell 212A is not enabled in
the Bell 103 answerer profile.

Final unprivileged validation passed 87 regressions,
all sixteen Bell 103 routes with 256-byte payloads,
and three reference calls. All nineteen calls
preserved complete answerer archives and packet
captures without kernel drops or truncation.

No upstream sources were modified.

The earlier intermittent V.22 self-pair surplus-byte
observation also recurred during Bell 103 development.
Its origin remains unconfirmed and strict byte
verification remains unchanged.

### Bell 212A interoperability

The canonical b212 mode selects Bell 212A at
1200 bit/s in both directions.

    ./lab run libv90modem v90modem --mode b212 --size 2K
    ./lab run dmodem binmodem --mode b212 --size 512

Thirteen of the sixteen selectable software routes
completed verified binary transfers and clean teardown.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | RAW | AUTO | V.22 rejected | AUTO |
| D-Modem | RAW | AUTO | V.22 rejected | RAW |
| libv90modem | RAW | AUTO | AUTO | AUTO |
| BinModem | RAW | AUTO | V.22 rejected | AUTO |

Under automatic software EC policy, the five RAW
routes use verified native RAW on both endpoints and
positive answerer DATA readiness. Other Bell 212A
routes retain their automatic EC behavior.

D-Modem selects AT+MS=B212,0. Its native logs identify
datapump 212 while using the shared V22 datapump name.
The v90modem adapter uses its native b212 mode and
BinModem selects B212.

The libv90modem caller offers V90M_MOD_BELL212A.
Its answerer requires V90M_MOD_V22 together with
V90M_MOD_BELL212A to reach legacy negotiation.

The adapter rejects any negotiated modulation other
than Bell 212A at 1200 bit/s. Three originators
reproducibly negotiate V.22 with that answerer and
are rejected before application DATA is exposed.
These calls remain unsuccessful.

The libv90modem RAW originator uses the public
asynchronous transport. The BinModem RAW originator
uses the existing native N0 profile, verified AT
readback and negotiated-protocol evidence.

Final validation on WSL2 passed 91 regression tests,
three earlier-modulation reference calls and two
additional 2048-byte RAW transfers.

The initial final matrix recorded one intermittent
v90modem originator SIGSEGV after a complete verified
payload and one capture with two kernel drops.
Both observations remain failures of their respective
strict checks.

A targeted recheck on exactly the same source passed
three additional calls per affected route, all six
with exact byte counts, matching SHA-256, clean native
teardown and complete captures without kernel drops.

No native failures, unexpected carriers or surplus
application bytes are suppressed. All four upstream
repositories remain pinned and unmodified.

### V.23 asymmetric interoperability

The canonical v23c mode selects constant-carrier
V.23 mode 2 with the default videotex direction.

    ./lab run v90modem binmodem --mode v23c --size 128
    ./lab run dmodem dmodem --mode v23c --size 128

The originator transmits at 75 bit/s and receives
at 1200 bit/s. The answerer transmits at 1200 bit/s
and receives at 75 bit/s.

Seven of nine selectable software routes passed.

| Originator / Answerer | v90modem | D-Modem | BinModem |
| --- | --- | --- | --- |
| v90modem | PASS | PASS | PASS |
| D-Modem | NO CARRIER | PASS | PASS |
| BinModem | Answerer carrier timeout | PASS | PASS |

The v90modem endpoints use verified native RAW.
All nine routes coordinate positive answerer DATA
readiness before transmitting application bytes.

D-Modem selects AT+MS=V23C,0.
BinModem selects its native V23C carrier.
The libv90modem revision does not expose V.23.

The ordinary binary echo benchmark is limited by
the slower channel. With 8N1 framing, its theoretical
payload limit is 60 bit/s per direction in the
roundtrip measurement.

Verified throughput for 128-byte payloads ranged
from 58.46 to 59.12 bit/s. Native evidence confirms
the asymmetric line rates independently of throughput.

D-Modem calling v90modem does not enter its V.23
datapump in the observed call. The answerer sends
the 1300 Hz mark while receiving silence in the
examined audio intervals.

BinModem calling v90modem reports CONNECT
1200/75 V.23 and transmits the 390 Hz backward
channel mark. The v90modem answerer does not qualify
that carrier and terminates without CONNECT.

Neither failed route exposes application DATA.
These are documented carrier-establishment
limitations, not successful transfers.

Validation passed 93 regressions, seven V.23 calls
and three earlier-modulation references. All twelve
observations preserved complete answerer archives
and packet captures without kernel drops.

Reverse channel assignment, V.23 mode 1 and
switched-carrier half-duplex operation were not
validated in this matrix.

All four upstream repositories remain pinned and
unmodified.

### Asymmetric x2 interoperability

The canonical x2 mode selects U.S. Robotics'
asymmetric PCM modulation.

    ./lab run v90modem v90modem --mode x2 --size 4K
    ./lab run binmodem libv90modem --mode x2 --size 4K

The pinned v90modem and BinModem implementations
support originating and answering x2 calls.
D-Modem and libv90modem are answerer-only.

Three of eight selectable routes completed verified
binary transfers using genuine x2.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | x2 | DATA failure | V.22bis fallback | Training failure |
| BinModem | Training failure | V.34 fallback | x2 | x2 |

The three confirmed routes transferred 4096 bytes
with matching SHA-256, exact answerer byte counts,
LAPM and clean native teardown.

The v90modem self-pair negotiated 56000/31200 bit/s.
The two successful BinModem-originated x2 calls
reported 54666/28800 bit/s.

Verified payload throughput was approximately
20.23, 20.97 and 19.93 kbit/s, respectively.

The v90modem to D-Modem route reached the x2
datapumps, but reported conflicting downstream
rates: 56000 and 32000 bit/s, respectively.
The originator failed LAPM and MNP negotiation,
fell back to RAW and encountered a mismatch at
the first application byte. The answerer never
reported an application CONNECT.

The v90modem to BinModem route stalled during
the x2 training sequence. In the reverse direction,
the v90modem answerer timed out in TONE_A.

Two additional routes completed binary transfers
using V.22bis at 2400 and V.34 at 21600 bit/s.
These are functional fallbacks, not x2 successes.

All 95 regression tests passed. Three reference
calls completed verified transfers, and all eleven
calls preserved complete answerer archives and
packet captures without kernel drops or truncation.

The initial experiment auditor did not recognize
v90modem's native X2 DATA-entry markers and used
incorrect symmetric CONNECT-rate assumptions for
the V.90 reference calls. Manual review of the
preserved native logs confirmed the three genuine
x2 routes and all three references.

No upstream DSP modifications, forced rate
adjustments or error suppression were introduced.
The symmetric x2 variant is outside this matrix.

### K56flex interoperability

The canonical k56 mode selects K56flex asymmetric
PCM modulation.

    ./lab run v90modem v90modem --mode k56 --size 4K
    ./lab run binmodem libv90modem --mode k56 --size 4K

The pinned v90modem and BinModem implementations
support both originating and answering K56flex calls.
D-Modem and libv90modem are answerer-only.

Four of eight selectable routes completed verified
binary transfers using genuine K56flex.

| Originator / Answerer | v90modem | D-Modem | libv90modem | BinModem |
| --- | --- | --- | --- | --- |
| v90modem | 52000/31200 | Training failure | Training failure | Training failure |
| BinModem | Training failure | 56000/31200 | 56000/31200 | 56000/31200 |

Rates are downstream/upstream in bit/s.

All four successful calls transferred 4096 bytes,
verified matching SHA-256 and exact answerer byte
counts, negotiated V.42 LAPM and completed clean
native teardown.

Measured useful roundtrip throughput was 20208.84,
14212.77, 16777.08 and 9811.51 bit/s respectively.

The four unsuccessful routes did not establish an
application CONNECT:

- v90modem to D-Modem: V.8bis succeeded, followed
  by client GATE_C failure.
- v90modem to libv90modem: K56D_ERR_NO_MP in phase 4.
- v90modem to BinModem: no valid peer V.8bis message,
  followed by unsuccessful training.
- BinModem to v90modem: V.8bis and phase 2 succeeded,
  but the caller could not locate Js after TRN1A.

No successful fallback transfers were observed.

The v90modem self-pair's generic engine DATA trace
uses V34 and NONE modulation labels. Its specific
K56flex DATA-entry records establish the actual
carrier and negotiated rates at both ends. The
initial auditor required manual review of these
records.

All 97 regression tests and three earlier-modulation
reference calls passed. All eleven answerer archives
were complete.

The BinModem self-pair transferred the full verified
payload and completed clean teardown, but its PCAP
reported two kernel drops. That observation remains
a capture-quality failure and is not a packet-perfect
capture qualification. A subsequent reference call
will exercise this route again.

All four upstream repositories remain pinned and
unmodified. No native failures, unexpected data or
capture errors are suppressed.

### Symmetric x2 interoperability

The canonical x2-symm mode selects the symmetric
digital-to-digital x2 variant. It is distinct from
ordinary asymmetric x2.

    ./lab run v90modem v90modem --mode x2-symm --size 64K

The pinned v90modem implementation supports both
roles. Only its self-pair is exposed in this matrix.

Both endpoints negotiated 64000 bit/s in both
directions using the ordinary direct PCMU transport.

Native evidence includes:

    X2 symmetric enter DATA: 64000 bit/s

Both calls established V.42 LAPM, transferred exact
binary payloads with matching SHA-256, preserved
complete answerer archives and finished with clean
native teardown.

| Payload per direction | Useful bit/s per direction | Aggregate bit/s |
| --- | --- | --- |
| 4096 bytes | 23416.32 | 46832.65 |
| 65536 bytes | 35284.97 | 70569.94 |

Both symmetric x2 captures had zero kernel drops
and zero truncated packets.

Validation passed 99 regression tests and three
previous-modulation reference transfers.

The BinModem K56flex self-pair recheck passed with
a complete capture, resolving the outstanding need
for a clean capture observation on that route.

The v90modem K56flex reference independently
reported four capture kernel drops despite exact
payload verification and clean teardown. That
capture remains a failed capture-quality check.

The initial validation uses PCMU only. PCMA and
physical symmetric x2 interoperability are outside
this software matrix.

All four upstream repositories remain pinned and
unmodified.

### HST interoperability

The canonical hst mode selects U.S. Robotics'
High Speed Technology modulation.

    ./lab run dmodem dmodem --mode hst --size 1K
    ./lab run binmodem binmodem --mode hst --size 1K

The initial HST matrix exposes D-Modem and
BinModem in both originating and answering roles.

| Originator / Answerer | D-Modem | BinModem |
| --- | --- | --- |
| D-Modem | HST 9600 | NO CARRIER |
| BinModem | NO CARRIER | HST 16800 |

Both self-pairs transferred 1024 bytes with exact
byte counts, matching SHA-256 and clean teardown.

D-Modem negotiated a 9600 bit/s forward channel
and a 300 bit/s back channel. Its startup begins
with V.22bis and V.42 XID, followed by HST training
and its native HST link.

BinModem negotiated a 16800 bit/s forward channel
and a 450 bit/s back channel using its direct
HST/MNP startup. Its symmetric-looking CONNECT
16800/16800 report does not imply symmetric line
rates. Its native HST link logs establish the
actual asymmetric rates.

Both implementations demonstrated multiple
forward/back-channel reversals during the transfer.

Verified useful echo throughput was 279.02 bit/s
for D-Modem and 408.38 bit/s for BinModem.
These are roundtrip measurements affected by
channel reversals and link scheduling, not
isolated forward-channel capacity measurements.

The two cross-backend calls ended without CONNECT.
The logs show different initial modulation and
link-negotiation procedures. Startup incompatibility
is the leading explanation for these observations.

Automatic native error control is retained.
No forced RAW profile or DSP modification is used.

Validation passed 101 regressions and all three
reference calls. All seven observations preserved
complete answerer archives and packet captures
without kernel drops or truncation.

The K56flex v90modem self-pair reference also
provided a clean capture after the earlier
capture-quality failure. Earlier failed capture
observations remain recorded.

#### libv90modem HST answerer

The pinned libv90modem public API also supports
the HST answering role. Two additional routes
are selectable, with automatic native EC only:

    ./lab run binmodem libv90modem --mode hst --size 1K
    ./lab run dmodem libv90modem --mode hst --size 1K

Neither additional route completed an application
connection during validation.

The bridge links its MNP endpoint using
v90m_ec_link_hst before processing the first audio
sample. It retains the documented CONNECTED-reset
initialization sequence.

Physical HST establishment is reported separately
from application CONNECT. Application DATA is
not exposed until the native MNP endpoint reaches
CONNECTED with the correct protocol.

D-Modem to libv90modem timed out during initial
negotiation, before establishing HST.

BinModem to libv90modem established physical HST
at 9600/450 bit/s, but its MNP link did not finish.

Two initialization strategies were compared:

- Reset the linked EC endpoint at CONNECTED.
- Feed and tick it from the first sample, without
  resetting it at CONNECTED.

Two attempts per strategy reproduced the same
failure. The receiver recognized the HST profile,
MNP framing mode 3, streamlined framing and rate
mask 0x78, but remained in ESTABLISH and eventually
disconnected with V90M_EC_R_N400.

Each attempt received two valid EC frames and
zero application bytes. No application CONNECT
was emitted. All four attempts preserved complete
answerer archives and packet captures.

The experimental initialization selector was
removed. Public native EC status diagnostics remain.

Both earlier HST self-pairs and the libv90modem
V.90 reference continued to pass. All 102
regression tests passed during both experiments.

The consolidated HST matrix contains six selectable
routes, of which two have completed verified binary
transfers. The remaining four are documented
interoperability limitations.

No upstream implementation was modified.

### V.26ter interoperability

The canonical v26ter mode selects the full-duplex
V.26 ter switched-network modulation, using echo
cancellation on a shared 1800 Hz carrier.

    ./lab run dmodem binmodem --mode v26ter --size 1K
    ./lab run binmodem dmodem --mode v26ter --size 1K

D-Modem and BinModem support both originating
and answering roles using their native V26T
carrier selections.

All four selectable software routes completed
verified binary transfers at 2400 bit/s in both
directions.

| Originator / Answerer | D-Modem | BinModem |
| --- | --- | --- |
| D-Modem | 1284.07 | 1575.47 |
| BinModem | 1681.56 | 1501.87 |

Values are useful roundtrip payload throughput
in bit/s per direction, measured with 1024-byte
payloads.

All four calls established native V.42 error
control. The D-Modem self-pair negotiated Zstandard
compression; the other three negotiated V.44.

Both cross-backend routes passed on their first
observed attempts, without special RAW profiles,
artificial DATA delays or DSP modifications.

Native datapump and negotiated-carrier records
confirm V.26ter independently of the CONNECT
rate and requested mode.

Validation passed 104 regression tests and three
earlier-modulation references. All seven calls
preserved complete answerer archives and packet
captures without kernel drops or truncation.

All payloads matched their SHA-256 references
and exact byte counts. Native teardown completed
normally in every call.

The initial matrix validates 2400 bit/s only.
Forced 1200 bit/s and physical-line interoperability
are outside this validation.

V.26 and V.26bis are separate modulations and
are not aliases for v26ter.

All four upstream repositories remain pinned
and unmodified.

### V.26bis interoperability

The canonical v26bis mode selects the native V26B
carrier in D-Modem and BinModem.

    ./lab run dmodem dmodem --mode v26bis --size 128 --window 128
    ./lab run binmodem binmodem --mode v26bis --size 128 --window 128

The pinned implementations use different duplex
arrangements.

D-Modem implements fixed asymmetric channels:
the caller transmits at 75 bit/s and receives
at 2400 bit/s, with reversed rates at the answerer.

BinModem implements switched-carrier half-duplex
operation at 2400 bit/s. The two endpoints take
turns transmitting on the same carrier.

Its CONNECT 2400/2400 report describes the rates
available in either direction, not simultaneous
full-duplex transmission.

| Originator / Answerer | D-Modem | BinModem |
| --- | --- | --- |
| D-Modem | PASS | Caller training timeout |
| BinModem | Answerer training timeout | PASS |

Both self-pairs transferred 128 bytes with matching
SHA-256, exact byte counts and clean native teardown.

Useful roundtrip throughput was 55.91 bit/s for
D-Modem and 624.23 bit/s for BinModem.

Automatic native EC policy is retained. The native
V.26bis implementations operate without error
correction. All four routes require positive
answerer DATA readiness before application transfer.

The D-Modem caller could not acquire the BinModem
answerer's synchronization signal and timed out in
native handshake state 4.

The D-Modem answerer could not acquire the expected
backward channel from the BinModem caller and
timed out in native handshake state 3.

These observations are consistent with the
different native duplex arrangements.

Neither cross-backend call transferred application
bytes. In the latter call, the BinModem originator
was terminated with SIGTERM after the answerer
exited before DATA readiness. Its native final
JSON report was unavailable. The parent and
answerer archives were preserved.

All 106 regression tests and three reference calls
passed. All seven observations preserved complete
answerer archives and packet captures without
kernel drops or truncation.

The existing roundtrip mechanism demonstrated
half-duplex operation without a new transfer
engine, using a bounded 128-byte window.

The initial matrix validates the 2400 bit/s
variant only. No upstream source was modified.

### Bell 202 and V.23 switched-carrier interoperability

The canonical b202 and v23s modes expose the
BinModem native half-duplex FSK implementations.

    ./lab run binmodem binmodem --mode b202 --size 512 --window 512
    ./lab run binmodem binmodem --mode v23s --size 512 --window 512

Bell 202 uses the B202 native carrier selection,
1200 Hz mark and 2200 Hz space at 1200 bit/s.
Its native turn-off procedure includes a 900 Hz
soft carrier turn-off tone.

V.23S uses the V23S native selection, with the
mode 2 forward channel at 1200 bit/s, 1300 Hz
mark and 2100 Hz space. The endpoints alternate
transmission instead of using a fixed 75 bit/s
backward channel.

V.23S is distinct from the asymmetric v23c mode.
The D-Modem four-wire Bell 202 implementation is
outside this half-duplex matrix.

Both selectable self-pairs completed two verified
transfers, using payloads and bounded windows of
128 and 512 bytes.

| Mode | 128-byte throughput | 512-byte throughput |
| --- | --- | --- |
| Bell 202 | 392.76 | 454.65 |
| V.23S | 394.88 | 455.66 |

Values are useful roundtrip bit/s per direction.

All four calls reported 1200 bit/s in both available
directions, without simultaneous full-duplex
operation. The native logs recorded one carrier
turn-off event at each endpoint during each call.

Automatic native EC policy is retained. Both
native datapumps operate without error correction
or compression. Positive answerer DATA readiness
is required before application transfer.

All payloads matched their SHA-256 references,
with exact byte counts and clean native teardown.

Validation passed 108 regression tests, four
new FSK calls and three earlier-modulation
reference calls.

All seven observations preserved complete answerer
archives and packet captures without kernel drops
or truncation.

No new transfer engine or upstream modifications
were required.

V.23S mode 1 at 600 bit/s is outside this initial
validation.

### V.26 alternatives A and B and V.33

The BinModem self-pair exposes three native
four-wire modulation profiles over direct SIP/RTP.

    ./lab run binmodem binmodem --mode v26 --size 4K
    ./lab run binmodem binmodem --mode v26-altb --size 4K
    ./lab run binmodem binmodem --mode v33 --size 16K

The v26 and v26-altb modes select V26 and V26ALTB
respectively. They use distinct differential
coding alternatives, both at 2400 bit/s.

The v33 mode selects V33 and negotiated
14400 bit/s in both directions.

| Mode | Payload bytes | Useful bit/s per direction |
| --- | --- | --- |
| V.26 A | 1024 | 1502.38 |
| V.26 A | 4096 | 1875.76 |
| V.26 B | 1024 | 1501.49 |
| V.26 B | 4096 | 1878.55 |
| V.33 | 4096 | 10338.27 |
| V.33 | 16384 | 11536.83 |

All six calls established native V.42 with
FCS-32 and V.44 compression. Both endpoints
confirmed matching native rates and carrier
selections.

The two V.26 alternatives report the same
negotiated standard name. Their distinct native
AT selections identify the requested coding.

All calls used automatic native EC and positive
answerer DATA readiness, without forced delays
or transfer-engine modifications.

All 110 regression tests passed. Six new calls
and three earlier-modulation references completed
exact binary transfers with matching SHA-256,
clean native teardown and complete packet captures.

These are software calls using independent
directional RTP audio streams. They do not
constitute physical four-wire line validation.

D-Modem's leased-line operation requires a
separate transport and lifecycle assessment.
Its four-wire implementations are not included
in this SIP matrix.

V.33 at 12000 bit/s and mixed V.26 coding
interoperability are outside this validation.

All four upstream repositories remain pinned
and unmodified.

### V.Fast Class and PEP

The D-Modem self-pair supports native V.FC and
the D-Modem implementation of Telebit's PEP
over direct SIP/RTP.

    ./lab run dmodem dmodem --mode vfc --size 16K
    ./lab run dmodem dmodem --mode pep --size 16K

Both profiles disable modulation automode through
their native AT selections:

- V.FC: AT+MS=VFC,0
- PEP: AT+MS=PEP,0

Native automatic error control remains enabled.

| Mode | Payload bytes | Useful bit/s per direction |
| --- | --- | --- |
| V.FC | 4096 | 19052.00 |
| V.FC | 16384 | 22755.78 |
| PEP | 4096 | 4025.97 |
| PEP | 16384 | 4410.41 |

Both V.FC calls negotiated symmetric 26400 bit/s,
V.42, FCS-32 and V.44 compression.

Both PEP calls returned CONNECT FAST at both
endpoints. Native teardown diagnostics reported
8992/8992 bit/s. Internal datapump diagnostics
reported directional line rates of 22622 bit/s,
509 active carriers and adaptive duplex operation.

The internal line rates are not simultaneous
full-duplex user data rates.

PEP established V.42 with FCS-32 and D-Modem's
Zstandard compression extension.

The PEP implementation follows documented Telebit
physical-layer characteristics, but uses its own
packet format, loading records and turn mechanisms
where the original protocol remains unknown.

This is D-Modem-to-D-Modem validation, not proven
interoperability with original Telebit hardware.

All four calls completed exact binary roundtrips
with matching SHA-256, confirmed hangup and
complete packet captures.

All 111 regression tests passed. Three earlier
modulation references also passed: V.34, V.26ter
and V.33.

All four upstream repositories remain pinned
and unmodified.

### Original HST 9600

The BinModem self-pair supports the original
1986 HST profile independently of later HST.

    ./lab run binmodem binmodem --mode hst96 --size 1K
    ./lab run binmodem binmodem --mode hst96 --size 4K

Both endpoints select AT+MS=HST96.

Native line diagnostics confirmed MNP establishment,
9600 bit/s forward and 300 bit/s backward.

| Payload bytes | Useful bit/s per direction |
| --- | --- |
| 1024 | 347.30 |
| 4096 | 388.97 |

The generic native rate fields report 9600 bit/s
for both directions. They do not describe the
asymmetric HST channels.

Likewise, the generic error_control field may
report off even though the native HST session
has established its own MNP link.

The HST line diagnostics are authoritative for
this carrier's channel rates and native MNP.

Both calls completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

All 112 regression tests passed. Earlier HST
16800/450, V.33 and PEP references also passed.

This validates the BinModem software self-pair,
not physical interoperability with a 1986 Courier.

All four upstream repositories remain pinned
and unmodified.

### V.ARC

The BinModem self-pair supports three native
V.ARC profiles over direct SIP/RTP.

    ./lab run binmodem binmodem --mode varc --size 16K
    ./lab run binmodem binmodem --mode varc-qam --size 16K
    ./lab run binmodem binmodem --mode varc-pcm --size 16K

Their native selections are VARC, VARCQ and VARCP.
The legacy 2W selectors are not exposed separately:
the pinned implementation detects echo automatically.

The external Rust adapter follows the upstream
modem-sip sample transport, selecting varc_step
when the native modem activates V.ARC.

The conventional modem sample path remains unchanged.

All six V.ARC calls used PCMU at 8000 Hz.

| Mode | Payload bytes | Useful bit/s per direction |
| --- | --- | --- |
| V.ARC/G.711 | 4096 | 17323.87 |
| V.ARC/G.711 | 16384 | 26944.55 |
| V.ARC/QAM | 4096 | 19890.29 |
| V.ARC/QAM | 16384 | 27889.05 |
| V.ARC/PCM | 4096 | 21955.87 |
| V.ARC/PCM | 16384 | 30824.77 |

Both VARC calls selected direct G.711 codeword
transport at 48640 bit/s in each direction.

The DMT waveform was not exercised in this initial matrix. A subsequent dedicated experiment validated forced DMT selection; see below.

Both QAM calls finished at 37000 bit/s in each
direction. Initial rate reports were adaptive
and could differ between endpoints.

The 16384-byte PCM call initially reported
41024 bit/s in each direction and finished
at 53312 bit/s in both native endpoint results.

All six calls confirmed V.ARC's own native ARQ.
Generic error-control and compression fields
do not describe V.ARC's internal link mechanisms.

No particular compression algorithm was verified.

All six calls completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

All 113 regression tests passed.

Earlier V.33, HST96 and V.90 references also
passed, including the asymmetric V.90 connection
at 56000/31200 bit/s.

V.ARC is a proprietary experimental protocol of
BinModem, not an ITU-T Recommendation.

These results validate the software self-pair,
not operation over a physical analogue line.

All four upstream repositories remain pinned
and unmodified.

### V.ARC/DMT waveform validation

The BinModem self-pair also demonstrated its native
multicarrier V.ARC/DMT waveform over PCMU at 8000 Hz.

A temporary external adapter modification disabled
the direct sample and codeword transport offers
using the public native APIs:

- varc_exact_line(false)
- varc_codeword_line(None)

The native modem retained responsibility for
negotiation, modulation, bit loading and ARQ.

| Mode | Payload bytes | Carrier bit/s | Useful bit/s per direction |
| --- | --- | --- | --- |
| V.34 reference | 4096 | 33600 | 20697.23 |
| V.ARC/G.711 reference | 4096 | 48640 | 17540.43 |
| V.ARC/DMT | 4096 | 25668 | 14228.56 |
| V.ARC/DMT | 16384 | 25668 | 19602.38 |

Both DMT calls established 25668 bit/s in each
direction, with matching native carrier reports,
native ARQ, exact binary roundtrips and complete
packet captures.

All four calls passed. All four nested answerer
archives matched the embedded results.

All 121 regression tests passed.

The experimental adapter was subsequently restored
to its original source, rebuilt and validated
with all five native adapter self-tests.

Forced DMT selection is not exposed as a permanent
CLI profile by this experiment.

The ordinary VARC selector continues to prefer
direct G.711 transport when appropriate.

Automatic fallback to DMT on a recoded line,
linear PCM transport and physical wideband
operation remain outside this validation.

All four upstream repositories remain pinned
and unmodified.

### V.29 FastPOS

The D-Modem self-pair supports Hypercom-style
V.29 FastPOS over direct SIP/RTP.

    ./lab run dmodem dmodem --mode v29-fastpos --size 128 --window 128
    ./lab run dmodem dmodem --mode v29-fastpos --size 1K --window 1024

Both endpoints select AT+MS=V29FP,0,4800,9600.

The native datapump uses 9600 bit/s with
half-duplex burst transmission.

The generic 9600/9600 rate report does not
represent simultaneous full-duplex operation.

The public software error-control policy remains
auto. The adapters select native asynchronous RAW
with verified +ES=1,0,1 and +ER: NONE.

Positive answerer DATA readiness is required.

| Payload bytes | Useful bit/s per direction |
| --- | --- |
| 64 | 517.72 |
| 128 | 906.93 |
| 512 | 2145.54 |
| 1024 | 2740.85 |

All four calls established the native V29FastPOS
carrier and confirmed one transmit burst at
each endpoint.

All four completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

The existing transfer and echo engines
required no modifications.

Validation used a transfer window equal to the
payload size. Larger payloads and multi-window
transactions remain outside this validation.

V.80/SDLC framed operation and interoperability
with original payment terminals were not tested.

The D-Modem implementation uses the full V.29
training sequence for each burst.

All 114 regression tests passed. Earlier V.34,
PEP and V.ARC/PCM references also passed.

All four upstream repositories remain pinned
and unmodified.

### FastConnect profiles

The D-Modem self-pair supports three asynchronous
FastConnect profiles.

    ./lab run dmodem dmodem --mode v22-fast --size 1K --window 1024
    ./lab run dmodem dmodem --mode v22bis-fast --size 1K --window 1024
    ./lab run dmodem dmodem --mode b212-fast --size 1K --window 1024

Both endpoints select the corresponding carrier
and enable S49=1 with verified register readback.

S49=3, which uses HDLC flags during the handshake,
is not exposed by these asynchronous profiles.

The public error-control policy remains auto.
Both adapters explicitly select native RAW,
verify +ES=1,0,1 and observe +ER: NONE.

Positive answerer DATA readiness is required.

| Profile | Payload bytes | Useful bit/s per direction |
| --- | --- | --- |
| V.22 FastConnect | 128 | 754.55 |
| V.22 FastConnect | 1024 | 928.87 |
| V.22bis FastConnect | 128 | 1249.76 |
| V.22bis FastConnect | 1024 | 1796.55 |
| Bell 212A FastConnect | 128 | 755.85 |
| Bell 212A FastConnect | 1024 | 928.87 |

Measured caller dial-to-CONNECT times for
the 1024-byte calls:

| Carrier | Conventional seconds | FastConnect seconds |
| --- | --- | --- |
| V.22 | 10.740664 | 3.140981 |
| V.22bis | 9.320840 | 3.720954 |
| Bell 212A | 6.800604 | 3.141003 |

The conventional references retain automatic
native error control. These comparisons include
the difference in error-control negotiation,
not only the shortened carrier handshake.

Native datapump logs confirmed fast connect
without flags at both endpoints in all six calls.

The actual carriers were V.22 at 1200 bit/s,
V.22bis at 2400 bit/s and Bell 212A at 1200 bit/s.

All six calls completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

All 115 regression tests passed, along with
three conventional references and one FastPOS
reference.

This validates the D-Modem software self-pair,
not interoperability with physical POS terminals.

All four upstream repositories remain pinned
and unmodified.

### ZyX

The D-Modem self-pair supports the native ZyX
carrier over direct SIP/RTP.

    ./lab run dmodem dmodem --mode zyx --size 4K
    ./lab run dmodem dmodem --mode zyx --size 16K

Both endpoints select AT+MS=ZYX without forcing
a particular line rate or enabling S115.

Both calls established ZyX at 19200 bit/s in
each direction, with native diagnostics confirming
the 2742.857 baud symbol rate.

V.42 with FCS-32 and the D-Modem Zstandard
compression extension were established.

| Payload bytes | Useful bit/s per direction |
| --- | --- |
| 4096 | 12319.64 |
| 16384 | 15946.00 |

Both calls completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

All 116 regression tests passed. Earlier
V.32terbo, V.FC and V.22bis FastConnect
references also passed.

The pinned ZyX implementation is partially
reconstructed from ZyXEL firmware.

The original peer identification and scrambler
are not fully established. Interoperability
with physical ZyXEL modems is not demonstrated.

This validates the D-Modem software self-pair
at 19200 bit/s, not all lower ZyX rates.

All four upstream repositories remain pinned
and unmodified.

### V.cvm

The D-Modem self-pair supports the experimental
V.cvm protocol over direct G.711 SIP/RTP.

    ./lab run dmodem dmodem --mode vcvm --size 1K
    ./lab run dmodem dmodem --mode vcvm --size 4K

Both endpoints select AT+MS=VCVM.

Both calls negotiated the native N200 profile,
with all sixteen tones, 8-DPSK and amplitude rings.

The raw modulation rate was 4000 bit/s.
After the 7/8 channel code, the native datapump
reported 3500 bit/s in each direction.

The native V.42 link established FCS-32 and
the Zstandard compression extension.

The V.cvm-specific preset dictionary 56434d01
(3660 octets) was selected in both directions.

| Payload bytes | Useful bit/s per direction |
| --- | --- |
| 1024 | 1329.89 |
| 4096 | 2367.59 |

Caller dial-to-CONNECT times were approximately
30.48 seconds in both calls.

Native diagnostics confirmed V.cvm negotiation
and phase 4, without modulation fallback.

Both calls completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

All 117 regression tests passed, together with
ZyX, V.FC and V.34 reference calls.

V.cvm is an experimental protocol proposed by
the D-Modem author, not an approved ITU-T
Recommendation.

These results validate V.cvm over G.711.
AMR, AMR-WB, EVS, actual mobile networks and
parametric voice-codec modulation profiles
remain outside this validation.

All four upstream repositories remain pinned
and unmodified.

### V.61 data-only operation

The D-Modem self-pair supports the native
V.61 carrier in data-only operation.

    ./lab run dmodem dmodem --mode v61 --size 4K
    ./lab run dmodem dmodem --mode v61 --size 16K

Both endpoints select AT+MS=V61.

Native diagnostics confirmed voice no, followed
by data-only operation at 14400 bit/s in each
direction, without modulation fallback.

The native V.42 link established FCS-32 and
the D-Modem Zstandard compression extension.

| Payload bytes | Useful bit/s per direction |
| --- | --- |
| 4096 | 9526.04 |
| 16384 | 12047.31 |

Both calls completed exact binary roundtrips
with matching SHA-256, clean native teardown
and complete packet captures.

Caller dial-to-CONNECT times were approximately
8.74 seconds.

All 118 regression tests passed, together with
V.34 and V.cvm reference calls.

This validates only the data-only mode of V.61.
Simultaneous analogue speech and data,
voice-driven rate transitions and physical
ASVD modem interoperability were not tested.

All four upstream repositories remain pinned
and unmodified.

### V.70 DSVD data channel

The D-Modem self-pair supports the data channel
of V.70 through the V.76 multiplexer.

    ./lab run dmodem dmodem --mode v70 --size 4K
    ./lab run dmodem dmodem --mode v70 --size 16K

Both endpoints select AT+MS=34,1 and enable
AT+A8E=1,1,,1+DSVD=1 with verified readback.

Both calls negotiated DSVD in V.8bis and
established V.34 at 33600 bit/s in each direction.

The answerer initiated V.76 and opened the
DLCI 0 data channel using V.75 OpenLogicalChannel
in error-recovery mode (ERM).

Both endpoints confirmed the logical channel
opening and acknowledgement.

Positive answerer DATA readiness is required.

| Payload bytes | Useful bit/s per direction |
| --- | --- |
| 4096 | 22808.28 |
| 16384 | 28942.41 |

The conventional V.34 reference achieved
19509.43 useful bit/s with a 4096-byte payload.

The V.76 data channel has no compression.

Both calls completed exact binary roundtrips
with matching SHA-256 and complete packet captures.

SIP teardown completed successfully in both calls.
The caller sent CloseLogicalChannel and the
answerer received it and sent its acknowledgement.

However, neither caller log confirmed receipt
of CloseLogicalChannelAck before call termination.

Thus, full graceful V.76 logical-channel closure
remains unverified. This is separate from the
successful SIP teardown and binary integrity.

No voice channel was opened.
Simultaneous voice and data, G.729A/B operation
and physical DSVD modem interoperability remain
outside this validation.

All 120 regression tests passed, together with
the V.34 and V.61 reference calls.

All four upstream repositories remain pinned
and unmodified.

Other modulation pairings remain outside the current matrix.
Explicit software RAW/LAPM is supported for the D-Modem
self-pair in V.32bis and V.34, as documented below.
Repeated software calls stop on the first failed attempt.

### Explicit software error-control policies

D-Modem self-pair calls support explicit RAW and
required LAPM in V.32bis and V.34.

    ./lab run dmodem dmodem --mode v32bis --error-control raw --size 4K
    ./lab run dmodem dmodem --mode v34 --error-control lapm --size 4K

Both endpoints apply and verify AT+ES and AT+ER.

RAW requires AT+ES=1,0,1 and negotiated +ER: NONE.
LAPM requires AT+ES=3,3,5 and negotiated +ER: LAPM.

The orchestrator verifies both participants.
A missing or mismatched negotiated protocol
prevents successful call qualification.

| Mode | Policy | Carrier bit/s | Useful bit/s per direction |
| --- | --- | --- | --- |
| V.32bis | auto | 14400 | 9526.29 |
| V.32bis | raw | 14400 | 10503.36 |
| V.32bis | lapm | 14400 | 9527.01 |
| V.34 | auto | 33600 | 19507.67 |
| V.34 | raw | 33600 | 21017.23 |
| V.34 | lapm | 33600 | 19510.98 |

All six calls transferred 4096 bytes per direction
with matching SHA-256, confirmed native carriers,
clean teardown and complete packet captures.

All four explicit-policy calls verified the
requested protocol at both endpoints and in the
global orchestrator result.

Native DATA readiness is required for explicit RAW
to prevent transmission before the remote DTE
has entered DATA.

The AUTO and LAPM calls negotiated FCS-32 and zstd
compression. RAW bypassed the negotiated link.

The measured throughput differences therefore
include compression, framing and buffering effects.

All 123 regression tests passed.

Other explicit software EC pairings remain rejected.
The automatic policy and existing native RAW
profiles remain unchanged.

All four upstream repositories remain pinned
and unmodified.

### LAPM compression profiles

Four D-Modem self-pair calls independently validated
the following compression configurations over V.34
at 33600 bit/s with required LAPM and FCS-32.

| Compression | +DS direction | +DS44 direction | +DSZ enabled | Useful bit/s per direction |
| --- | --- | --- | --- | --- |
| None | 0 | 0 | 0 | 28497.99 |
| V.42bis | 3 | 0 | 0 | 28374.28 |
| V.44 | 0 | 3 | 0 | 28371.00 |
| Zstandard | 3 | 3 | 1 | 26971.92 |

Each call transferred 16384 pseudo-random bytes
in each direction with seed 2026 and a 4096-byte
transfer window.

Both endpoints verified the AT settings and
negotiated the requested compression algorithm.
All compressed profiles negotiated both directions.

All four calls completed exact SHA-256-verified
roundtrips, confirmed teardown and complete
packet captures without kernel drops.

All 123 existing regressions passed, together
with 16 compression-specific configuration tests.

The temporary configuration hook was restored.
Compression selection is not exposed as a
permanent CLI option by this experiment.

These results validate negotiation and binary
integrity, not compression ratios or performance
on compressible application data.

No upstream modifications were made.

### FCS-16 and MNP link validation

Four calls validated FCS-16 negotiation and native
MNP link and compression profiles.

| Caller | Answerer | Carrier | Link and compression | Useful bit/s per direction |
| --- | --- | --- | --- | --- |
| D-Modem | libv90modem | V.90 56000/28800 | LAPM FCS-16, V.44 | 25600.62 |
| D-Modem | D-Modem | V.34 33600 | MNP 4, none | 26111.93 |
| D-Modem | D-Modem | V.34 33600 | MNP 4, MNP 5 | 22521.96 |
| D-Modem | D-Modem | V.34 33600 | MNP 4, V.42bis | 26107.91 |

The V.90 XID response did not accept FCS-32.
The pinned D-Modem HDLC implementation therefore
selected FCS-16 in both directions.

This is negotiation-based FCS evidence, not an
independent decoding of captured HDLC frames.

All three MNP calls selected framing mode 3,
window k=8, N401=256 and optimization flags 3.

MNP was required with AT+ES=4,4,6.
S113=0 disabled MNP 10 during these experiments.

The compression selections were:

- %C2 and S114=0: MNP without compression.
- %C1 and S114=0: MNP 5 compression.
- %C2 and S114=1: V.42bis over MNP.

V.42bis was negotiated in both directions
using LR parameter 14, N2=2048 and N7=32.

The native LT frame counters were:

| Profile | Caller sent | Answerer sent | Retransmissions |
| --- | --- | --- | --- |
| MNP 4 | 64 | 64 | 0 |
| MNP 5 | 73 | 76 | 0 |
| MNP with V.42bis | 65 | 65 | 0 |

MNP 5 expanded the pseudo-random test data and
required more frames than the uncompressed link.

All four calls completed exact 16384-byte
roundtrips with matching SHA-256, clean teardown
and complete packet captures.

All 123 existing regressions and 18 experimental
configuration tests passed.

Standalone MNP 2 and MNP 3, adaptive packet
assembly, MNP 10 and ETC are not established
by these results.

The temporary configuration hooks were restored.
No upstream modifications were made.

### MNP 10 and Enhanced Throughput Cellular

Four D-Modem self-pair calls evaluated native MNP 10,
the V.42-to-MNP-10 upgrade and cellular ETC.

| Experiment | Carrier bit/s | Payload bytes | Useful bit/s per direction |
| --- | --- | --- | --- |
| Native MNP 10 | V.34 33600 | 65536 | 25826.74 |
| V.42 to MNP 10 | V.34 33600 | 65536 | 26084.55 |
| ETC landline control | V.32bis 14400 | 16384 | 12069.53 |
| ETC cellular caller | V.32bis 12000 | 16384 | 9595.56 |

Native MNP 10 used +ES=4,4,6, S113=3,
S114=0, %C0 and -K0.

The upgrade used +ES=3,2,4 and -K1.
Both endpoints explicitly logged successful
MNP parameter negotiation through V.42 XID,
the upgrade and entry into MNP HDLC DATA.

Both calls negotiated 36 available rate rungs,
starting at 33600 bit/s.

| Experiment | Caller LT frames | Answerer LT frames | Retransmissions | Rate shifts |
| --- | --- | --- | --- | --- |
| Native MNP 10 | 291 | 290 | 0 | 0 |
| V.42 upgrade | 292 | 290 | 0 | 0 |

The original automatic audit qualified three
of four calls. Its upgrade check incorrectly
required +ER: ALT, while both endpoints reported
+ER: LAPM despite running MNP 10 after XID.

Independent review confirmed the upgrade and
MNP data transfer through native bilateral
protocol logs and LT frame counters.

This reporting discrepancy must not be treated
as reliable evidence of LAPM during upgraded DATA.

The ETC control used an ordinary caller and
the landline answerer profile &F6.

The cellular experiment used caller &F5
and answerer &F6. The latter detected the
1500 Hz calling tone and activated ETC.

Both cellular endpoints reported
CONNECT 12000/LAPM/ETC/ZSTD.

Negotiated LAPM N401 changed from 128/128
octets in the control to 64/64 with ETC.

All four calls completed exact binary roundtrips,
clean teardown and complete packet captures.
All four nested answerer archives matched.

All 123 regressions and 52 experimental
configuration tests passed.

The temporary adapter hooks were restored.
No upstream modifications were made.

Rate adaptation under line degradation,
actual rate shifts, physical cellular calls
and the MNP 10EC data pump remain unvalidated.

### Hayes ADC and proprietary XID sets

D-Modem self-pair calls validated the Hayes AFT/HMP
XID sets and all three compression selection rules.

All calls used V.34 at 33600 bit/s, required LAPM,
FCS-32 and 16384 pseudo-random bytes per direction.

| Profile | Negotiated compression | Useful bit/s per direction |
| --- | --- | --- |
| Hayes S46=136 | None | 28496.55 |
| Hayes S46=138 with V.42bis | V.42bis | 28492.52 |
| Hayes S46=138, asymmetric offers | ADC | 28249.58 |

The initial ADC attempt disabled V.42bis, V.44
and zstd at both endpoints. It transferred data
correctly but negotiated no compression.

The pinned D-Modem hayes_offer() implementation
clears the HMP compression flag unless Config::comp
allows compression in both directions.

The successful ADC experiment used asymmetric
compression offers, keeping S46=138 at both ends:

| Setting | Caller | Answerer |
| --- | --- | --- |
| +DS direction | 3 | 0 |
| +DS44 direction | 0 | 3 |
| +DSZ enabled | 0 | 0 |

Both endpoints retained bidirectional compression
capability without a common V.42bis or V.44 offer.

Both exchanged HMP 8a/01 and explicitly logged
Hayes ADC in both directions, followed by exact
SHA-256-verified binary transfer.

The successful ADC roundtrip took 4.639786 seconds.
Its capture contained 4062 packets without kernel
drops or truncated packets.

Both experimental rounds passed all 123 existing
regressions, plus 15 and 10 configuration tests,
respectively.

All four calls completed exact binary transfers.
Three qualified their intended compression profile;
the original ADC attempt remains a documented
configuration limitation.

All temporary adapter changes were restored.
No upstream modifications were made.

These results validate ADC and Hayes XID negotiation
between software peers, not physical Hayes modem
interoperability, AFT data framing or Express 96.

### Native link protocol audit

An isolated build of the pinned D-Modem revision
completed 54 native tests without failures:

| Executable | Passed | Total |
| --- | --- | --- |
| link_test | 37 | 37 |
| hayes_test | 14 | 14 |
| core_test | 3 | 3 |

The native tests covered MNP octet and HDLC framing,
operation without MNP 4 optimizations, recovery from
bit errors, MNP 10 negotiation and rate adaptation,
Hayes firmware vectors and V.80 synchronous access.

Core.Mnp10Climbs demonstrated nine successful rate
changes on one simulated modem connection:

| Modulation | Rate bit/s |
| --- | --- |
| V.22 | 1200 |
| V.22bis | 2400 |
| V.32bis | 4800 |
| V.32bis | 7200 |
| V.32bis | 9600 |
| V.32bis | 12000 |
| V.32bis | 14400 |
| V.32terbo | 16800 |
| V.32terbo | 19200 |
| V.34 | 33600 |

Both endpoints confirmed every rate change.
The final V.34 startup was requested at 21600
and established 33600 bit/s.

After climbing, the test verified 20000 bytes
in one direction and 15000 in the other,
with both carriers still active.

V.80 tests validated transparent and framed
synchronous access, FCS modes, shielding,
abort, underrun, overrun, retraining and
rate renegotiation.

Hayes AFT and Express 96 link tests passed
in their native loopback environments.
AFT call integration and Express 96 modulation
remain upstream limitations.

These are native link and simulated DSP tests,
not additional SIP interoperability routes.

All 123 ModemLab regressions also passed,
for 177 successful tests in this audit.

The isolated test build was removed afterward.
Production binaries and all four upstream
repositories remained unchanged.

### ISDN CLEARMODE transport

Four D-Modem self-pair calls validated native
64 kbit/s digital transport over SIP CLEARMODE.

| Profile | +B2 | Useful bit/s per direction |
| --- | --- | --- |
| RAW | 7 | 38327.42 |
| LAPM | 7 | 37667.61 |
| X.75 | 0 | 38106.79 |
| V.120 | 9 | 38107.43 |

Both endpoints selected AT+MS=CLEAR and
established 64000 bit/s in each direction.

The captured SIP offers and answers confirmed
CLEARMODE/8000 on RTP payload type 97.

All calls completed exact 16384-byte binary
roundtrips with matching SHA-256, confirmed
teardown and complete packet captures.

LAPM negotiated FCS-32 and zstd compression.
X.75 and V.120 established their native links.

The X.75 and V.120 calls reported +ER: NONE.
This indication does not describe their own
link-layer error-control mechanisms.

| Profile | Captured packets | Kernel drops |
| --- | --- | --- |
| RAW | 730 | 0 |
| LAPM | 838 | 0 |
| X.75 | 784 | 0 |
| V.120 | 782 | 0 |

All 123 existing regressions and 20 experimental
configuration tests passed.

The temporary adapter changes were restored.
No permanent CLEARMODE CLI profile was added.

Physical ISDN, V.110 rate adaptation, synchronous
PPP and CLEARMODE through Asterisk remain outside
this experiment.

All four upstream repositories remain unchanged.

### V.110 rate adaptation over CLEARMODE

Fourteen D-Modem self-pair calls evaluated V.110
rate adaptation and its supported link protocols.

| Profile | User bit/s | Payload bytes | Useful bit/s per direction | Result |
| --- | --- | --- | --- | --- |
| RAW | 300 | 128 | 226.10 | Pass |
| RAW | 1200 | 512 | 908.45 | Pass |
| RAW | 2400 | 1024 | 1816.79 | Pass |
| RAW | 4800 | 2048 | 3634.03 | Pass |
| RAW | 9600 | 4096 | 7266.61 | Pass |
| RAW | 14400 | 4096 | 10539.01 | Pass |
| RAW | 19200 | 8192 | 14533.79 | Pass |
| RAW | 28800 | 8192 | 21215.01 | Pass |
| RAW | 38400 | 16384 | 29067.93 | Pass |
| RAW | 56000 | 16384 | 0 verified | Fail |
| Autodetected RAW | 9600 | 4096 | 7267.54 | Pass |
| LAPM | 9600 | 4096 | 6554.31 | Pass |
| Synchronous X.75 | 9600 | 4096 | 8032.66 | Pass |
| Synchronous V.120 | 19200 | 8192 | 16284.49 | Pass |

All calls negotiated CLEARMODE and reported
the requested user rate at both endpoints.

All nine framed asynchronous rates passed,
including RA0 at 14400 and 28800 bit/s.

The answerer with +CBST=0 independently
detected the caller's 9600 bit/s frames.

The 56000 bit/s octet adaptation established
CONNECT at both endpoints but failed binary
verification at offset zero.

Before application transfer, the caller
already had 319 buffered bytes.

Direct inspection of the captured RTP packets
showed initial payloads of 160 repetitions
of 0xD5, followed by 0xFF idle octets.

0xD5 is A-law silence but represents data
on a transparent CLEARMODE channel.

The unframed 56000 bit/s adaptation enters
DATA immediately, unlike the synchronized
framed V.110 profiles.

The initial media is therefore the leading
explanation for the unsolicited DTE bytes.

The expected first application byte was
0x19, while the received byte was 0xB5.
No application bytes were verified.

SIP BYE and its 200 OK were captured,
but the bounded answerer did not complete
its expected transfer and timed out.

The 56000 bit/s RAW SIP profile remains
unqualified. No buffer flushing workaround
was used to hide the failure.

All thirteen successful calls completed
exact SHA-256-verified binary transfers
and clean teardown.

All fourteen captures were complete and
all fourteen nested answerer results matched.

All 123 regressions and 56 configuration
tests passed.

The temporary adapter hooks were restored.
No upstream modifications were made.

### Native ISDN audit and 56000 bit/s LAPM

The previously unsuccessful 56000 bit/s RAW SIP
profile was retested with required LAPM.

Both endpoints selected:

    AT+MS=CLEAR
    AT+B2=7
    AT+CBST=83,0,0
    AT+ES=3,3,5
    AT+ER=1

The call established native V.110 octet adaptation
at 56000 bit/s in both directions.

Captured SIP offer and answer confirmed
CLEARMODE/8000 on RTP payload type 97.

Both endpoints verified LAPM and negotiated
FCS-32 and zstd compression.

| Metric | Result |
| --- | --- |
| Payload bytes per direction | 16384 |
| Transfer seconds | 3.519509 |
| Useful bit/s per direction | 37241.56 |
| Aggregate useful bit/s | 74483.12 |
| SHA-256 match | Yes |
| Captured packets | 407 |
| Kernel drops | 0 |
| Truncated packets | 0 |
| Confirmed teardown | Yes |

The nested answerer result matched the caller's
record. Both modem processes returned zero.

No serial buffer flushing workaround was used.

The successful LAPM call does not qualify the
previously failed RAW SIP profile.

An isolated build of the pinned D-Modem
clear_call_test executable passed all 36 tests.

The suite covered all ten supported V.110 rates,
RA0, E7, autodetection, synchronization loss,
disconnect, PPP frame transport and invalid FCS
rejection, X.75 and V.120 recovery, and ZyXEL
DES and Triple DES link encryption.

These native tests exercise simulated digital
channels. PPP and encrypted physical ISDN or SIP
sessions are not established by this audit.

All 123 ModemLab regressions and four additional
configuration tests passed.

The isolated build and temporary configuration
hook were removed. All upstreams remain unchanged.

### V.150.1 modem relay and V.152 transport

The pinned D-Modem production binary passed
three upstream SIP reference-peer scenarios,
each exercising originating and answering calls.

| Scenario | Originating | Answering |
| --- | --- | --- |
| V.150.1 modem relay | Pass | Pass |
| V.152 RFC 2198 redundancy | Pass | Pass |
| V.152 10 ms packetization | Pass | Pass |

The relay established sessions reporting
33600 bit/s, exchanged data in both directions
and exercised remote CLEARDOWN.

The reported rate describes the relay session,
not a modulated V.34 waveform over the IP path.

The redundancy scenario deliberately discarded
one in three packets in each direction.

| D-Modem role | Recovered packets | Sent with redundancy | Residual media loss |
| --- | --- | --- | --- |
| Caller | 8 | 21 | 0 ms |
| Answerer | 7 | 19 | 0 ms |

Both redundant CLEARMODE calls transferred
data successfully at 64000 bit/s.

Both 10 ms packetization scenarios passed,
including SDP packetization negotiation.

All three SIP scenarios produced PCAP files
without reported kernel capture drops.

An isolated native build also completed:

| Executable | Passed | Total |
| --- | --- | --- |
| v150_test | 10 | 10 |
| rtp_red_test | 8 | 8 |

These tests covered SSE, SPRT headers,
reliable lossy transport, modulation selection,
bidirectional session data, session teardown,
compression capabilities and RFC 2198 encoding,
decoding and malformed-packet rejection.

All 123 ModemLab regressions passed.

The production binary SHA-256 remained:

    5e5bbfcadcbcd85d98fdbaa539244c176e4fda90c9d11548fdb805e7d343d140

No upstream sources or production binaries
were modified.

These results establish the tested reference-peer
scenarios, not full V.150.1 or V.152 conformance
or interoperability with commercial gateways.

### Leased lines, diagnostics and V.wb

An isolated build of the pinned D-Modem revision
passed all 69 selected native tests.

| Executable | Passed | Total |
| --- | --- | --- |
| leased_call_test | 52 | 52 |
| vwb_test | 10 | 10 |
| vwb_call_test | 5 | 5 |
| core_test (V.52) | 2 | 2 |

Two-wire leased-line tests covered V.34, V.32bis,
V.32, V.22bis, V.22, Bell 212A, V.21, V.23
and Bell 103.

Four-wire tests covered V.29 at 9600, 7200 and
4800 bit/s, V.33 at 14400 and 12000 bit/s,
V.27ter at 4800 and 2400 bit/s, V.26,
Bell 201, Bell 208 and Bell 202.

Symmetric four-wire V.91 passed with both
A-law and mu-law, including robbed-bit signaling
and recovery from line interruptions.

Additional tests covered rate fallback,
retrains, automatic reconnection, V.13 simulated
carrier, V.54 local and remote loopbacks,
and V.52 error-rate measurements.

The experimental V.wb wideband modem reached
148656 bit/s in each direction on a simulated pair.

A complete V.wb LAPM call transferred 400000 bytes
in each direction in 23.5 seconds, achieving
136402 useful bit/s per direction.

The simulated cable-length results at 50 dB were:

| Length km | Caller bit/s | Answerer bit/s |
| --- | --- | --- |
| 0.5 | 135779 | 135942 |
| 1.0 | 125347 | 128118 |
| 3.0 | 98941 | 101386 |
| 5.0 | 70253 | 72698 |

No bit errors occurred in these four scenarios.

Clock offsets of +100 and -100 ppm were tested
without errors during sustained transfers.

The raw pump dropout test recorded errors and
one retrain at each endpoint. The separate
LAPM recovery test passed.

At 48000 Hz sampling, V.wb achieved 60636 bit/s.
At 192000 Hz it achieved 148656 bit/s.
Insufficient sampling rates were correctly refused.

All 123 ModemLab regressions passed, bringing
this audit to 192 successful tests.

The isolated build was removed afterward.
The production binary remained unchanged.

These results establish native simulated-channel
coverage, not physical leased-line interoperability
or V.wb operation on real copper pairs.

No upstream modifications were made.

### Simultaneous voice and cellular codec resilience

An isolated D-Modem build on Rocky Linux 9.4
passed all 55 selected native tests.

| Executable | Passed | Total |
| --- | --- | --- |
| vcvm_test | 10 | 10 |
| vcvm_startup_test | 22 | 22 |
| vcvm_data_test | 14 | 14 |
| core_test | 9 | 9 |

No tests were skipped.

The build used OpenCORE AMR-NB and AMR-WB 0.1.6
and VisualOn AMR-WB Encoder 0.1.3.
CMake discovery and dynamic linkage were verified.

V.cvm startup negotiated the following DSP rates
from the perspective of the logged endpoint:

| Channel | TX bit/s | RX bit/s |
| --- | --- | --- |
| Clean | 4000 | 4000 |
| AMR 12.2 | 1550 | 1600 |
| AMR 7.4 | 200 | 400 |
| AMR-WB | 3200 | 2844 |

These are negotiated modulation rates,
not application throughput.

The AMR erasure scenario discarded six of 513
frames. Fifty octets were corrected, and all
960 delivered octets were correct.

The full AMR 12.2 and narrowband AMR-WB modem
scenarios each reported three bad records in
one direction, within the upstream test tolerance.

Renegotiation, retrain, line-cut recovery and
parametric-mode operation passed.

V.61 ASVD and V.70 DSVD passed native simultaneous
voice and data tests, including bidirectional voice
channel operation, data-only scenarios and unilateral
capability negotiation.

DSVD was selected when both ASVD and DSVD
were available.

Requested retrains in V.61 and V.92 also passed.

All 123 ModemLab regressions passed.

The production D-Modem binary remained unchanged:

    5e5bbfcadcbcd85d98fdbaa539244c176e4fda90c9d11548fdb805e7d343d140

These tests establish native simulated-channel
coverage with real speech codecs, not interoperability
over live cellular carrier networks.

No upstream sources or production binaries
were modified.

### Native line resilience and recovery

The pinned D-Modem revision passed 184 native tests
in an isolated build, without failures or skips.

| Executable | Passed | Total |
| --- | --- | --- |
| pump_test | 152 | 152 |
| dmodem_test | 20 | 20 |
| pcm_cp_test | 4 | 4 |
| v92a_su_test | 3 | 3 |
| core_test | 5 | 5 |

The runtime test inventories matched the XML results.

Selected simulated line results:

| Scenario | Caller TX/RX bit/s |
| --- | --- |
| V.34, 1150 ms RTT | 33600/33600 |
| V.34, asymmetric delay at 8000 Hz | 31200/33600 |
| V.34, 10 dB SNR | 2400/2400 |
| V.32bis, 11 dB SNR | 4800/4800 |
| V.61, voice at 20 dB SNR | 4800/4800 |
| V.21, 3000 ppm clock offset | 300/300 |
| V.22 through AMR 12.2 | 1200/1200 |

The V.22 AMR scenario satisfied its zero-bit-error
requirement.

MNP10 progressively changed modulation and rate
within one session:

    V.22 1200
    V.22bis 2400
    V.32bis 4800
    V.32bis 7200
    V.32bis 9600
    V.32bis 12000
    V.32bis 14400
    V.32terbo 16800
    V.32terbo 19200
    V.34 33600

V.91 digital-channel results were:

| Channel | Symmetric bit/s |
| --- | --- |
| G.711 | 62666 |
| Robbed bits | 61333 |
| 3 dB pad | 60000 |
| Law conversion | 62666 |
| A-law | 62666 |

The V.91 bulk scenario transferred 200000 bytes
in 27.7 simulated seconds, reporting 57803 bit/s.

Retrain and control-channel scenarios passed,
as did fallback to V.34 at 33600 bit/s.

PCM tests covered constellation usability,
invalid CP handling, V.90 and V.91 encoder
silencing, V.92 upstream Su reversals,
TRN2u magnitude ordering and 128-tap CPd parsing.

Additional tests covered stalled-transfer detection,
line failure, line delay, V.80 retraining,
V.34 pre-emphasis and nonlinear encoding.

The modem-on-hold command test passed; this does
not establish end-to-end PSTN call-waiting operation.

All 123 ModemLab regressions passed, for a total
of 307 successful tests in this audit.

The production D-Modem binary remained unchanged:

    5e5bbfcadcbcd85d98fdbaa539244c176e4fda90c9d11548fdb805e7d343d140

All four upstream pins were preserved.

These are native simulated-channel results under
upstream acceptance criteria, not universal
zero-BER guarantees or physical interoperability
certification.

The conventional interoperability matrix remains
182 qualified routes out of 219.

### Permanent CLEARMODE integration

Direct D-Modem software calls support CLEARMODE
with explicit RAW or LAPM policy:

    ./lab run dmodem dmodem --mode clear --error-control raw --size 16K
    ./lab run dmodem dmodem --mode clear --error-control lapm --size 16K

Both endpoints select AT+MS=CLEAR and verify AT+B2=7.

| Policy | Carrier bit/s | Useful bit/s per direction | Dial-to-CONNECT |
| --- | --- | --- | --- |
| RAW | 64000 | 38109.45 | 0.141101 s |
| LAPM | 64000 | 37454.50 | 0.660873 s |

Both calls verified 16384 bytes in each direction,
matching SHA-256 hashes, the requested native
error-control policy and clean teardown.

Both SIP offers and answers advertised
CLEARMODE/8000 on payload type 97.

The captures contained 366 and 425 packets,
respectively, without kernel drops or truncation.

All 139 selected ModemLab regression tests passed.

The four upstream revisions remained unchanged.

This permanent integration is restricted to
direct software calls between two D-Modem endpoints.
Physical ISDN and Asterisk CLEARMODE are not included.

### Permanent V.110, X.75 and V.120 integration

The direct D-Modem adapters share a verified ISDN
profile configuration module.

Examples:

    ./lab run dmodem dmodem --mode v110-9600 --error-control raw --size 4K
    ./lab run dmodem dmodem --mode v110-56000 --error-control lapm --size 16K
    ./lab run dmodem dmodem --mode clear-x75 --error-control auto
    ./lab run dmodem dmodem --mode clear-v120 --error-control auto
    ./lab run dmodem dmodem --mode v110-x75-9600 --error-control auto
    ./lab run dmodem dmodem --mode v110-v120-19200 --error-control auto

| Profile | User bit/s | Useful bit/s per direction |
| --- | --- | --- |
| clear RAW | 64000 | 38385.79 |
| clear LAPM | 64000 | 37670.53 |
| v110-300 RAW | 300 | 226.09 |
| v110-1200 RAW | 1200 | 908.38 |
| v110-2400 RAW | 2400 | 1816.83 |
| v110-4800 RAW | 4800 | 3633.23 |
| v110-9600 RAW | 9600 | 7267.08 |
| v110-14400 RAW | 14400 | 10607.63 |
| v110-19200 RAW | 19200 | 14539.48 |
| v110-28800 RAW | 28800 | 21215.07 |
| v110-38400 RAW | 38400 | 29068.07 |
| v110-9600 LAPM | 9600 | 6529.31 |
| v110-56000 LAPM | 56000 | 37243.96 |
| clear-x75 | 64000 | 38109.94 |
| clear-v120 | 64000 | 38108.95 |
| v110-x75-9600 | 9600 | 8032.54 |
| v110-v120-19200 | 19200 | 16304.96 |

All seventeen calls passed binary integrity,
native CONNECT rate verification and teardown.

X.75 and V.120 were verified independently
from the modem's generic error-control reporting.

Both endpoints verified B2 and CBST settings.

All seventeen captures were complete and all
nested answerer results matched.

All 142 selected ModemLab regression tests passed.

The V.110 56000 profile requires LAPM.
Other asynchronous profiles accept RAW or LAPM,
although not every LAPM rate was benchmarked.
X.75 and V.120 use their native link policy (auto).

Physical ISDN, automatic rate detection and
synchronous PPP are not included in this integration.

All upstream pins and the D-Modem production
binary remained unchanged.

### Permanent LAPM compression selection

Direct D-Modem V.34 self-pairs support explicit compression:

    ./lab run dmodem dmodem --mode v34 --error-control lapm --compression v42bis
    ./lab run dmodem dmodem --mode v34 --error-control lapm --compression v44
    ./lab run dmodem dmodem --mode v34 --error-control lapm --compression zstd
    ./lab run dmodem dmodem --mode v34 --error-control lapm --compression none

The default remains auto.

| Compression | Useful bit/s per direction |
| --- | --- |
| None | 28496.98 |
| V.42bis | 28374.65 |
| V.44 | 28376.58 |
| Zstandard | 26973.14 |

All four calls established V.34 at 33600 bit/s with
required LAPM and the requested compression profile.

Both endpoints verified the AT configuration and
the negotiated compression through extended CONNECT.

All calls verified 16384 bytes in each direction,
matching SHA-256 hashes, confirmed hangup and
complete packet captures without kernel drops.

All nested answerer results matched.
All 146 selected ModemLab regressions passed.

These results describe pseudo-random payloads,
not compression ratios on compressible data.

All upstream pins and the D-Modem production
binary remained unchanged.

### Permanent MNP and Hayes ADC integration

Direct D-Modem V.34 calls support:

    ./lab run dmodem dmodem --mode v34 --error-control lapm --compression adc
    ./lab run dmodem dmodem --mode v34 --error-control mnp --compression none
    ./lab run dmodem dmodem --mode v34 --error-control mnp --compression mnp5
    ./lab run dmodem dmodem --mode v34 --error-control mnp --compression v42bis

| Link | Compression | Useful bit/s per direction |
| --- | --- | --- |
| LAPM | None | 28498.42 |
| LAPM | Zstandard | 26971.93 |
| LAPM | Hayes ADC | 28248.46 |
| MNP | None | 26112.95 |
| MNP | MNP5 | 22528.61 |
| MNP | V.42bis | 26109.94 |

All six calls negotiated 33600 bit/s and verified
16384 pseudo-random bytes in each direction.

Both endpoints confirmed the requested link and
compression through native extended CONNECT.

All six captures were complete and all nested
answerer results matched.

All 147 selected ModemLab regression tests passed.

ADC uses asymmetric compression offers.
Explicit MNP disables MNP10 in this integration.
Physical client MNP is not yet exposed.

The four upstream revisions and the D-Modem
production binary remained unchanged.

### Permanent MNP10 integration

Direct D-Modem V.34 software calls support:

    ./lab run dmodem dmodem --mode v34 --error-control mnp --compression none --mnp10 native
    ./lab run dmodem dmodem --mode v34 --error-control auto --mnp10 upgrade

The native profile uses +ES=4,4,6 and -K0.
The upgrade profile uses +ES=3,2,4 and -K1.
Both use S113=3, S114=0 and %C0.

| Profile | Carrier bit/s | Useful bit/s per direction |
| --- | --- | --- |
| MNP reference | 33600 | 27364.62 |
| Native MNP10 | 33600 | 25827.71 |
| V.42 upgrade | 33600 | 26085.04 |

All three original calls verified 65536 bytes
in each direction and confirmed teardown.

Both MNP10 profiles negotiated 36 rate rungs.
Neither experienced retransmissions or rate shifts.

Native bilateral logs confirmed MNP10 negotiation,
rate rungs and LT frame counters.

The upgrade profile also requires explicit evidence
of the transition from V.42 into MNP10.

The upstream CONNECT result may still identify LAPM
after the upgrade. Therefore CONNECT alone cannot
establish the active data-link protocol.

The original upgrade capture had five kernel drops.
A subsequent targeted revalidation confirmed the
same profile with a complete packet capture.

All 149 original ModemLab regressions passed.

All upstream revisions and the D-Modem production
binary remained unchanged.

Actual rate shifts under line degradation,
cellular ETC and MNP10EC remain separate work.

### Permanent Enhanced Throughput Cellular integration

Direct D-Modem V.32bis self-pairs support:

    ./lab run dmodem dmodem --mode v32bis --etc landline
    ./lab run dmodem dmodem --mode v32bis --etc cellular

The default remains off.

The landline profile uses a normal caller and
an answerer configured with AT&F6.

The cellular profile uses AT&F5 at the caller
and AT&F6 at the answerer.

| Profile | Carrier bit/s | N401 | Useful bit/s per direction |
| --- | --- | --- | --- |
| Landline | 14400 | 128 | 12069.49 |
| Cellular ETC | 12000 | 64 | 9595.75 |

Both calls verified 16384 bytes in each direction,
matching SHA-256 hashes and clean teardown.

The cellular call confirmed S116=238 at the caller,
S116=176 at the answerer, detection of the 1500 Hz
calling tone and bilateral CONNECT /LAPM/ETC/ZSTD.

Both endpoints negotiated N401=64 in cellular mode.

Both captures were complete without kernel drops
or truncated packets. Nested answerer results matched.

All 151 selected ModemLab regressions passed.

These results validate ETC on a direct software
connection, not a physical cellular voice channel.

All upstream revisions and the D-Modem production
binary remained unchanged.

### Permanent V.92 training and FPE integration

Direct D-Modem V.92 self-pairs support:

    ./lab run dmodem dmodem --mode v92 --v92-training full
    ./lab run dmodem dmodem --mode v92 --v92-training short
    ./lab run dmodem dmodem --mode v92 --v92-training quick
    ./lab run dmodem dmodem --mode v92 --v92-training fpe-caller
    ./lab run dmodem dmodem --mode v92 --v92-training fpe-answerer

The default remains auto.

| Profile | Dial-to-CONNECT (s) | Useful bit/s per direction |
| --- | --- | --- |
| Full | 14.740729 | 37078.80 |
| Short phase 2 | 12.540814 | 36258.53 |
| Quick connect | 11.421206 | 36259.74 |
| Analogue FPE | 12.541645 | 34267.94 |
| Digital FPE | 12.540958 | 35330.09 |

All five calls established native V.92 with
56000 bit/s downstream and 41333 bit/s upstream.

All verified 65536 bytes in each direction,
matching SHA-256 hashes and clean teardown.

Quick connect and short phase 2 reduced
dial-to-CONNECT time by approximately 22.52 percent.

Both FPE profiles verified completion at both
endpoints, including E2u, FB1u and B1u evidence,
without changing the negotiated upstream rate.

All five captures were complete and all nested
answerer results matched.

All 153 selected ModemLab regression tests passed.

These results do not establish persistent learned
parameters across calls or actual FPE rate changes.

All upstream revisions and the D-Modem production
binary remained unchanged.

### Permanent V.92 modem-on-hold profiles

The direct D-Modem V.92 self-pair exposes four
modem-on-hold test profiles:

    ./lab run dmodem dmodem --mode v92 --v92-training moh-caller-grant
    ./lab run dmodem dmodem --mode v92 --v92-training moh-caller-deny
    ./lab run dmodem dmodem --mode v92 --v92-training moh-answerer-grant
    ./lab run dmodem dmodem --mode v92 --v92-training moh-answerer-deny

The requester triggers MOH three seconds into DATA,
requesting a five-second hold. Grant profiles use
T1=60 seconds.

| Profile | Negotiation | Recovery | Verified bytes |
| --- | --- | --- | --- |
| Caller grant | MHack | PASS | 65536 |
| Caller deny | MHnack | FAIL | 8192 |
| Answerer grant | MHack | FAIL | 10752 |
| Answerer deny | MHnack | FAIL | 10240 |

All four original calls established native V.92
at 56000/41333 bit/s.

All four negotiated their requested MOH response.

Only caller grant completed recovery, restored the
original rates, verified the full binary payload
and confirmed clean teardown.

Its transfer time was 32.259872 seconds, with
16252.02 useful bit/s per direction.

The other three profiles remain experimental and
are not qualified as working MOH recovery modes.
Their failures are reported as failures, not passes.

The answerer-grant profile reproduced the analogue
no-tone-B timeout during recovery.
Both denial profiles exchanged MHnack and MHfrr
without successful DATA recovery.

All 155 selected ModemLab regressions passed.
All four nested answerer results matched.

The original answerer-grant capture had four
kernel drops. A targeted recheck collected a
complete capture of that experimental profile.

The integration does not modify the upstream DSP,
implement real call waiting or establish physical
modem interoperability.

All upstream revisions and the D-Modem production
binary remained unchanged.

### SIP modem relay and voice-band data qualification

The native D-Modem reference peers are available through:

    ./lab protocol v150
    ./lab protocol v152-red
    ./lab protocol v152-ptime10
    ./lab protocol all
    ./lab protocol selftest

Each protocol profile exercises outgoing and incoming
SIP calls against a native upstream reference peer.

| Profile | Carrier bit/s | Result |
| --- | --- | --- |
| V.150.1 modem relay | 33600 | PASS |
| V.152 with RFC 2198 redundancy | 64000 | PASS |
| V.152 with 10 ms packetization | 64000 | PASS |

V.150.1 validates SSE, SPRT, relay initialization,
bidirectional data and remote CLEARDOWN.

The V.152 redundancy test deliberately drops one
packet in three. The original two calls recovered
7 and 8 packets without residual lost audio time.

The packetization profile validates the negotiated
10 ms packet size and bidirectional data delivery.

All eight protocol runner selftests passed.

The original V.150.1 capture had 29 kernel drops.
The shared capture runner now requests a 32 MiB
capture buffer while preserving immediate mode,
full packet snapshots and strict capture validation.

The live PCAP selftest and targeted V.150.1
capture revalidation passed.

These are live protocol qualification tests against
reference peers, not arbitrary payload throughput
benchmarks or physical gateway qualification.

No upstream sources or production binaries were changed.

### SRTP reference-peer qualification

    ./lab protocol srtp

Both incoming and outgoing CLEARMODE calls established
64000 bit/s over SRTP using AES_CM_128_HMAC_SHA1_80.

Bidirectional data delivery and all 11 protocol runner
selftests passed. The capture contained 206 complete
packets without kernel drops or truncation.

SRTP uses SDES key negotiation in SIP SDP. Unencrypted
SIP signaling and packet captures can expose the keys.

The upstream revisions and production binary remained
unchanged throughout the qualification.

### SRTP direct software calls

    ./lab run dmodem dmodem --mode v34 --error-control lapm --srtp
    ./lab run dmodem dmodem --mode clear --error-control lapm --srtp

Both endpoints require SRTP and verify the negotiated suite.

| Mode | Carrier bit/s | Useful bit/s per direction |
| --- | --- | --- |
| V.34 | 33600 | 26972.56 |
| CLEARMODE | 64000 | 37670.02 |

Both calls negotiated AES_CM_128_HMAC_SHA1_80,
verified 16384 bytes in each direction, confirmed
LAPM and hangup, and produced complete captures.

All 129 selected regression tests passed.
Both nested answerer results matched.

The default direct-call transport remains plain RTP.
SRTP uses SDES; SIP signaling and capture artifacts
must be treated as sensitive.

### Direct SIP media options

    ./lab run dmodem dmodem --mode v34 --error-control lapm --sip-red 2
    ./lab run dmodem dmodem --mode clear --error-control lapm --sip-red 3 --sip-jitter 120

Explicit RFC 2198 redundancy supports depths 0 through 3.
The optional jitter buffer setting accepts 20 through 1000 ms.

Both options currently require direct D-Modem V.34
or CLEARMODE self-pairs with explicit LAPM.

| Mode | RED depth | Useful bit/s per direction |
| --- | --- | --- |
| V.34 | 2 | 26972.76 |
| CLEARMODE | 3 | 34680.31 |

Both calls verified 16384 bytes per direction,
matching SHA-256 hashes and confirmed hangup.

Packet inspection independently confirmed the
requested redundancy depth in both calls.

Both answerers recovered one packet from redundancy,
without residual lost audio time.

The CLEARMODE call requested a 120 ms jitter buffer.
Actual end-to-end latency was not independently measured.

Both captures were complete, with zero kernel drops.
All 130 selected regression tests passed.

All upstream revisions and the production binary
remained unchanged.

### Leased-line and wideband simulation

    ./lab line leased
    ./lab line wideband
    ./lab line v52
    ./lab line all
    ./lab line selftest

These commands build selected native D-Modem tests
in an isolated temporary directory.

| Test suite | Passed |
| --- | --- |
| Leased lines | 52/52 |
| V.wb DSP | 10/10 |
| V.wb simulated calls | 5/5 |
| V.52 | 2/2 |
| Runner selftests | 7/7 |

The V.wb LAPM test transferred 400000 bytes in each
direction in 23.5 simulated seconds, achieving
136402 useful bit/s per direction at 148656 bit/s.

The simulated line tests cover two-wire and four-wire
circuits, retraining, automatic reconnection, V.13,
V.54, V.52 and symmetric digital V.91.

The all profile runs every named line simulation suite (211 native
tests). Shared targets have profile-qualified result keys and logs.
A named profile retains its original target-only result keys.

The runner verifies the complete GoogleTest inventory
against XML results, rejecting missing, unexpected,
failed and skipped tests.

The upstream sources and production binary remained
unchanged during qualification.

These tests are simulations, not physical leased-line
or wideband hardware qualification.

### Voice, ASVD and DSVD simulation

    ./lab line voice
    ./lab line voice --target dsvd_audio_test

| Native suite | Passed |
| --- | --- |
| Voice codecs | 6/6 |
| V.61 ASVD | 10/10 |
| Core voice, ASVD and DSVD | 14/14 |
| DSVD audio interface | 2/2 |

All 32 native tests and seven runner selftests passed.

The initial DSVD audio target built successfully,
but its executable was sought in the source-relative
directory instead of CMake's dmodemd build directory.

The corrected runner supports targeted revalidation
of individual targets using --target.

These tests qualify native voice codecs, simultaneous
voice and data, and the DSVD audio interface in
simulation, not physical audio hardware.

The upstream revision and production binary remained
unchanged throughout qualification.

### Fax and supplementary modem services

    ./lab line fax
    ./lab line services

| Native test suite | Passed |
| --- | --- |
| T.38 | 34/34 |
| T.30 V.34 | 3/3 |
| Class 1 T.38 | 15/15 |
| libdmodem fax API and gateway | 16/16 |
| V.18, Caller ID, SMS and Contact ID | 33/33 |
| SMS PDU | 8/8 |

All 109 native tests and seven runner selftests passed.

All six GoogleTest XML reports confirmed complete
execution without failed, disabled or skipped tests.

The tests qualify selected native implementations
in simulation, including T.38 error recovery,
fax gateway conversion and text telephone modes.

They do not constitute a live SIP fax service or
physical telephone network qualification.

All four upstream revisions and the D-Modem
production binary remained unchanged.

### Native PPP and network qualification

    ./lab network ppp
    ./lab network proxy
    ./lab network calls
    ./lab network all

The BinModem network runner builds native Rust tests
in an isolated temporary target directory, using
the existing Cargo lockfile and offline cache.

| Native suite | Passed |
| --- | --- |
| PPP | 140/140 |
| Proxy unit tests | 13/14 |
| Proxy direct integration | 5/5 |
| Proxy end-to-end integration | 9/9 |
| Proxy pump | 1/1 |
| PPP modem calls | 4/4 |
| HTTP modem calls | 2/2 |

174 of 175 native tests passed.

The proxy unit test
client::tests::a_browser_waits_while_the_route_is_found_out
failed in both the original run and targeted revalidation,
reporting zero waiting browser connections instead of one.

The cause has not been established. All 15 proxy
integration tests passed.

The failing test remains enabled and causes a nonzero
qualification result. No upstream workaround is applied.

Cargo uses --no-fail-fast to retain results from every
test target. Failed and ignored tests are rejected.

The qualification recorded seven passing runner parser selftests.
The release consistency checks add expected-count validation.

The BinModem revision, tracked sources and production
binaries remained unchanged.

This qualification exercises simulated modem calls,
not live SIP PPP or operating-system routing.

### Synchronous PPP simulation

    ./lab line ppp-sync

The native D-Modem Clear.PppFrames test passed.

The test verifies a 64000 bit/s PPP connection,
asynchronous-to-synchronous PPP frame conversion,
20 frames in each direction, rejection of an invalid
FCS and independent HDLC frame decoding.

All seven line runner selftests also passed.

The upstream revision and production binary
remained unchanged.

This is native simulation qualification, not a live
SIP PPP service or operating-system network connection.

## Qualification prerequisites and cancellation

Native line tests use a locally available GoogleTest CMake package by
default; implicit FetchContent downloads are disabled. If it is missing,
explicitly permit the upstream CMake dependency retrieval:

    ./lab line ppp-sync --allow-fetch
    ./lab line all --allow-fetch

This may download GoogleTest at the version selected by the pinned
D-Modem source (v1.14.0) into the temporary build directory. It does not
install system packages. Network tests require the locked Cargo dependencies
in the local cache. These are additional to production build prerequisites.

Both `line` and `network` accept `--timeout SECONDS` (default 1800 per
native command). A timed-out command returns 124; cancellation kills its
process group and preserves the report. Forced host termination cannot
guarantee archive creation. Direct D-Modem calls clear inherited DSP_, SIP_
and DMODEM_ variables before applying explicit profiles; physical/manual
server environment behavior remains unchanged.

## Benchmark parameters

| Option | Meaning |
| --- | --- |
| --mode | Requested server modulation |
| --client-mode | Physical modem mode; default auto |
| --error-control | auto, raw or lapm |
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

Requested, applied and observed policies are tracked separately.

Explicit RAW is not available with the current libv90modem
integration.

Unexpected RAW bytes and corrupted payload remain test failures.

Automated BinModem RAW calls configure both endpoints.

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
automated binary roundtrip.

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

Archive validation occurs before source deletion.
Failed validation retains source files.

Captures using the any interface may observe the same UDP
datagram on multiple interfaces.

Account for duplicate observations when calculating RTP
packet loss, particularly under WSL mirrored networking.

## Batch validation

    ./lab batch --name checkpoint --suite
    ./lab selftest bridge

The general checkpoint includes strict PCAP validation.

Managed Windows lifecycle test:

    ./lab serial lease-test

Consolidate a custom command and its generated artifacts:

    ./lab batch --name experiment -- ./lab run courier dmodem --repeat 3

Review [security precautions](security.md) before sharing archives.
