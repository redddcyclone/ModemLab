# Supplementary service and operational campaigns

[Experiment index](README.md) | [Operating guides](../usage.md)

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
