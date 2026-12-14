# Operational upstream parity

[Home](../README.md) | [Capabilities](capabilities.md) | [Usage](usage.md) | [Historical results](experiments/results.md)

## Scope and conclusion

ModemLab exposes the major documented operational feature families of the
four checked-out modem implementations, through either managed commands
or native interfaces launched from the CLI. It does not implement new DSP,
replicate native tests, require successful handshakes before use, or turn
every register and source symbol into a separate flag.

This consolidated inventory replaces the superseded gap tables and
append-only updates in the [previous audit](https://github.com/redddcyclone/ModemLab/blob/8ab6399ef2a9a524809c427aad231932458a0ff3/docs/upstream-parity.md).
It describes integration, not protocol certification. The audit is against
the submodule revisions below, not a promise about subsequent upstream heads.

| Upstream | Examined revision |
| --- | --- |
| D-Modem | [9c2cd73](https://github.com/D-Modem/D-Modem/tree/9c2cd730371c94f4ff5b3398a12d50bd51fe9f4d) |
| BinModem | [147ca40](https://github.com/CasualArclamp/BinModem/tree/147ca40cab6ace0f09f6ce5868423a54fc8b486c) |
| libv90modem | [0b85481](https://github.com/v9x-labs/libv90modem/tree/0b85481455d4f2e4b9482e089e33257b2d6e2595) |
| v90modem | [5129b59](https://github.com/cryan209/v90modem/tree/5129b59755aaba553c7aa86c59545af0b2da97cb) |

**Managed** means a ModemLab operational command or option.
**Native** means the original executable, console or external DTE protocol
is the operational interface. **Fixture only** means a bounded existing
experiment, not general-purpose operation. None implies a successful call.

## Shared interfaces

| Feature family | Entry point / scope |
| --- | --- |
| Physical, manual and software calling | `lab run`, `lab server`, `lab capabilities`; 327 accepted software routes across 16 pairs |
| DATA services | Native echo, external local DATA application, Linux pppd on all four answerers; BinModem also has its own BBS and PPP implementation |
| Native link settings | Error control, compression, endpoint AT/DSP/SIP, role-scoped library tuning; supported combinations are backend-specific |
| Operational tools | `lab native-frontends`, `lab native-tool`, `lab analyze`, `lab replay`; operational invocations follow the checked-out revision |
| Evidence | Logs, captures and bundles for managed calls; direct native-tool output and native exit status are preserved |

## D-Modem

| Feature family | Current access |
| --- | --- |
| Data pumps, including HST, PEP, V.FC, ZyX, V.cvm, FastPOS, V.ARC, V.91 and symmetric x2 | Managed profiles plus native AT |
| USB, ALSA, mISDN, leased 2/4 wire and V.wb | `lab console dmodem` hardware/leased options and native AT; appropriate real hardware and rates required |
| SIP bearer settings | `--answer-sip`, `--caller-sip`, console `--sip`; V.150.1/V.152 and other native settings; transport/peer support is separate |
| Voice, V.18, ASVD/DSVD, SMS, Contact ID | Console service/textphone presets, external DTE and native audio command |
| Fax | Managed document endpoints and console class 1/2/2.0/ZyXEL class 6 |
| V.80 | External binary DTE console, native +ES/+ESA/+ITF and in-band controls |
| PBX, ARI, FreeSWITCH, CLEARMODE, FreePBX | `lab pbx list/build/stage/run`, `lab native-tool ... dmodem-diag`; deployment is operator-controlled |
| x2 feature update host | `lab x2-host prepare` for ARI/Asterisk/FreeSWITCH; console x2-query is read-only at startup |

Source: [native feature list](https://github.com/D-Modem/D-Modem/blob/9c2cd730371c94f4ff5b3398a12d50bd51fe9f4d/docs/features.md).
Vendor commands (security/callback, caller ID, legacy DES, and other native AT
services) are available through the native AT interface rather than duplicated
ModemLab workflows. Native auxiliary data is not assumed to be arbitrary
application payload; the existing PRBS experiment is distinct. Native CAPI,
Q.931 and embedded interfaces have existing scoped access/campaigns; no new
physical ISDN stack is claimed. Physical compatibility and electrical setup
are not inferred from a CLI option.

## BinModem

| Feature family | Current access |
| --- | --- |
| Data pumps including V.33, V.26 family, Bell 202, V.23, HST, V.ARC, V.91 | Managed routes and original AT interface |
| Native audio, virtual serial/DOSBox, Telnet | `lab binmodem devices/audio/com/telnet` |
| Native PPP dial-in, login, BBS gateway | `lab binmodem dial-in`, native SIP BBS |
| SIP accounts, trunk and TCP | `lab binmodem sip/gui`, native account file |
| V.34 MP requests, S75/S76, V.92 QC/MOH | Named CLI controls, native memo file and AT |
| Fax, proxy, routing and bidirectional file transfer | Native GUI launched by `lab binmodem gui`; headless SIP fax has its own native options |
| Capture and signal analysis | `lab native-tool list --backend binmodem` |

Sources: [native status](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/status.md),
[network](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/network.md).
V.23 switched 600 bit/s is selectable through native `AT+MS=V23S,0,0,600`
(the native max-rate field selects mode 1); it is not a separate planner route.
Arbitrary V.34 auxiliary bytes have a Rust API but no exposed native terminal
protocol; S75 enables the channel and its native link reports, not a new DTE
payload transport. V.33 clause 10 multiplexing and V.34 Annex A modem control
are not upstream features. Transparent V.91 depends on the actual bearer,
including the native SIP path's treatment of the two mu-law zeros.

## libv90modem

| Feature family | Current access |
| --- | --- |
| Native caller/answerer and data pumps | Managed SIP profiles or `lab library-stream` |
| Explicit legacy V.14 RAW | Native async framing in both supported roles |
| MNP | Conventional answering, plus existing HST XID originator; public native EC tuning |
| LAPM, V.42bis/V.44 and native config | `--library-answer`, `--library-caller`, stream `--tuning` |
| Native option bits | `--library-option` on actual library endpoints, including mixed software pairs; mode/role restrictions apply |
| Break, abort, retrain, renegotiate, line notifications | `lab library-control` on active bridge; real host notifications are not artificial audio impairment |
| Diagnostics and Phase 2 | Live control and final logs; native RX/TX startup spectrum V9SP and CSV |
| G.711, mixed linear RX/G.711 TX, linear PCM | `lab library-stream`, separate DATA socket and host-provided audio clock |
| Native recording/replay and signal analysis | `lab native-tool`, `lab replay` |

Sources: [public header](https://github.com/v9x-labs/libv90modem/blob/0b85481455d4f2e4b9482e089e33257b2d6e2595/include/v90modem.h),
[error control](https://github.com/v9x-labs/libv90modem/blob/0b85481455d4f2e4b9482e089e33257b2d6e2595/docs/error-control.md).
Explicit RAW on V.8/QC-dependent modes remains excluded; no general MNP
originator or explicit MNP compression is claimed. Native analogue x2/K56
calling is absent; the native digital test peers are not analogue callers.
Allocation/init alternatives and low-level codec functions do not constitute
separate modem operating modes. The line host must preserve the required
PCM codewords and clock; a linear stream is not proof of an exact bearer.

## v90modem

| Feature family | Current access |
| --- | --- |
| Data modes, V.91, V.110, V.120, CLEAR and symmetric x2 | Managed profiles, native AT and scoped bearer endpoints |
| Multi-line, worker isolation | `lab multiline`, original executable |
| G.711 laws, 10/20 ms RTP | Managed call, console and multiline options |
| Error control, compression, V.92 QC/MOH | Native AT/DSP controls, supported direct-call profiles and interactive console |
| Native profiles, split DTE | `lab console v90modem --profile`, native control/DATA PTYs |
| Native fax Class 1/2.0/2.1 | Console service with external application; no legacy Class 2/T.38 claim |
| V.91 transparent request/require, V.54 and V.250 diagnostics | Named console settings and native AT commands |
| GUI/browser monitor, native analysis | `lab native-frontends run sip_v90_modem -- ...`, `lab native-tool list --backend v90modem` |

Source: [upstream documentation](https://github.com/cryan209/v90modem/tree/5129b59755aaba553c7aa86c59545af0b2da97cb/docs).
Native HST, V.FC and V.32terbo datapumps are not claimed. External pppd
and external hardware experiments do not constitute an embedded MLPPP
implementation. Split DTE is kept native, not converted into a conventional
single-port modem or arbitrary document converter.

## Remaining boundaries, not an endless implementation checklist

The concrete residual distinctions are native GUI-only operation versus
headless operation, native binary DTE protocols versus dedicated ModemLab
automation, API-only auxiliary bytes, certain RAW/EC mode combinations,
and hardware/peer/bearer restrictions described above. Some legacy
fixtures (e.g. synchronous V.110 or V.34 auxiliary PRBS) remain scoped
experiments. No claim is made that every possible upstream API is wrapped
or that every native operation has been executed on the current revision.
The integration target is CLI access to existing modem functionality,
not a new terminal/proxy/DSP implementation or a full upstream test suite.

The historical census exercised 327 routes: 61 strict passes, 225 payload
passes without bilateral carrier proof, 41 negative outcomes, zero
integration/evidence failures. These are historical observations, not
current guarantees or an outstanding feature count. Retain failed calls
and unexpected outcomes as useful experimental evidence. Do not require
a new qualification campaign, release, or version bump to use a feature.
