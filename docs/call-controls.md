# Advanced call controls

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

These are native configuration requests, not promises of a negotiated feature. Start with automatic settings; add one control at a time and compare the native logs.

## Error control and compression

```sh
./lab run courier dmodem --error-control lapm
./lab run dmodem dmodem --mode v34 --error-control raw
./lab run binmodem binmodem --mode v34 --error-control lapm --compression v44
./lab run binmodem binmodem --mode v32bis --error-control mnp --compression none --bin-mnp-class 3
```

Auto permits normal negotiation. RAW requests asynchronous data without
error correction, LAPM requires LAPM and MNP requests the native alternative
protocol. Supported combinations depend on backend, mode and role.
The physical modem's AT profile must support the requested setting.
For manual BinModem RAW, configure the external caller and add
`--peer-raw`. For libv90modem RAW and MNP see [library controls](library.md).

## Compression and MNP10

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

## Cellular ETC

```sh
./lab run dmodem dmodem --mode v32bis --etc landline --error-control auto
./lab run dmodem dmodem --mode v32bis --etc cellular --error-control auto
```

ETC requires V.32bis, auto link/compression and MNP10 off. Default is
off. Direct calls do not establish physical cellular interoperability.

## V.92 training, FPE and MOH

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

## Digital bearers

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
300, 1200, 2400, 4800, 9600, 14400, 19200, 28800, 38400, 56000 bit/s. Physical ISDN is not included in these profiles. For host PPP dial-in, see
[interactive services](services.md#real-dial-in-ppp-service).

## SIP transport and media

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

For native G.711 law and packetization, use:

```sh
./lab run binmodem binmodem --mode v34 --sip-law alaw --sip-ptime 10
./lab run libv90modem libv90modem --mode v90 --sip-law alaw
```

BinModem supports 10/20/30/40 ms packetization on applicable routes;
libv90modem uses fixed 20 ms. See the native media controls below for
v90modem and D-Modem.

## Operational SIP media controls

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

## Quick Connect with physical modems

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
v90modem provides native AT controls; the managed answerer-training selector
does not claim an independently verified v90modem QC mode.
The strict `--v92-training` profiles remain reserved for software
self-pairs. Support for a specific training offer does not guarantee that
the peer requests it or that a carrier will be established.

For v90modem, native `--answer-at 'AT+PQC=0'` is also available; this
does not establish that short training occurs. The v90modem V.92 answerer
offers PCM upstream by default; use `--no-pcm-upstream` to disable its offer.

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

## BinModem PCM upstream and software AT commands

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

## Native DSP overrides without modifying the adapters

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

## Additional native v90modem and HST controls

```sh
./lab run agere v90modem --mode v34 --error-control mnp --compression mnp5
./lab run courier v90modem --mode v90 --error-control lapm --compression v42bis
./lab run courier libv90modem --mode hst --library-option no-v8 --library-option hst-adapt
./lab server libv90modem hst --library-option hst-fwd-full --library-option hst-full-level
```

The v90modem compression controls set +DS, +DS44 and +MNP5; the native AT
readback is logged. Library NO_V8 and HST options are the public native
flags, not a different HST implementation. Use compatible peers.

## Digital and proprietary profiles

Use [capabilities](capabilities.md) for accepted pairs/modes. The library
x2/K56 self-pairs are native digital test peers, not analogue originators.
Synchronous V.110 and half-duplex sessions have distinct DTE requirements;
see [experiments](experiments/README.md) for bounded framed examples.
