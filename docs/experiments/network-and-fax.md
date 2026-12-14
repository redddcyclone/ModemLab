# Network, fax and service experiments

[Experiment index](README.md) | [Operating guides](../usage.md)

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
