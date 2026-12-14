# Upstream parity: current integration gaps

[Home](../README.md) | [Capabilities](capabilities.md) | [Historical results](release-status.md) | [Historical development ledger](history/v2.0.0-parity-development.md)

This audit describes the four upstream revisions examined in December 2026,
not the moving upstream heads. It records integration gaps, not a release
checklist. Update it as native controls and adapters change. No new modem DSP or invented features are proposed.

**Definitions:** dedicated = a ModemLab operational control or runner;
fixture = a bounded native simulation or SIP qualification; native access
= original executable invocation, not a dedicated adapter. A failed
qualification is not automatically a missing feature or an upstream defect.

## D-Modem

| Existing upstream feature | Current ModemLab boundary |
| --- | --- |
| [Leased circuits and V.wb](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/leased.md), [wideband hardware](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/dsp/vwb.md) | Native leased/loop/wideband simulation; no dedicated operational leased-line, V.wb codec/USB or four-wire hardware session. V.27ter, V.29, V.33, V.26 and Bell 201/202/208 leased modes are not all direct D-Modem data profiles. V.wb requires >=48 kHz, not ordinary G.711. |
| [Native hardware and mISDN](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/reference/dmodemd.md) | Physical serial modems and SIP are integrated; native softmodem USB/ALSA and mISDN device selection are not managed lab transports. Native dmodemd invocation is available. |
| [Native SIP bearer controls](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/reference/environment.md) | V.150.1, V.152, L16, SIP TCP and T.38 have reference-peer/transport qualification. Not all are selectable as arbitrary operational direct-call media profiles; selected RED/SRTP/jitter and fax profiles are integrated. |
| [PBX modules](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/asterisk.md), [ARI](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/ari.md), [FreeSWITCH](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/freeswitch.md) | ModemLab provisions a SIP Asterisk path, not app_dmodem, dmodem-ari or mod_dmodem deployment. |
| [Voice, caller ID, ZyXEL ADPCM and vendor services](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/features.md) | V.61/V.70, V.18, SMS and Contact ID have bounded fixtures; arbitrary interactive voice/text/service endpoints, vendor security/callback, legacy DES and ZyXEL fax lack dedicated workflows. D-Modem's documented auxiliary channel sends ones by default; the lab also has a PRBS fixture. Do not assume an arbitrary user payload API exists upstream. |
| [Fax](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/dsp/fax.md) and [FastPOS](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/dsp/fastpos.md) | Document/AT fixtures and direct FastPOS profiles exist. External class 1/2/2.0 DTE session, full SDLC transaction control and all native fax settings are not managed interfaces. |
| [V.80 synchronous DTE](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/link.md) | 13 live cases cover selected framing/FCS, escape/resume and recovery; transparent SYN and remaining flow-control variants are not dedicated profiles. |
| [x2 upgrade host](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/proprietary/x2-upgrade.md) | Python/Go staging and read-only checks, not live PBX/Courier upgrade operation. |

PEP, V.FC, HST, ZyX, V.cvm, FastPOS, V.91, V.ARC and symmetric x2 already
have planner/adapter entries. Do not count them as missing implementations
because a route is negative or carrier-unconfirmed. V.cvm's upstream codec
limitations and ZyX real-hardware uncertainty are not ModemLab inventions.

## BinModem

| Existing upstream feature | Current ModemLab boundary |
| --- | --- |
| [V.34 controls and auxiliary bytes](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/status.md) | Native trellis/nonlinear/shaping/precoding knobs, S75/S76 link reports and arbitrary auxiliary data are not dedicated lab controls. Annex A modem control is absent upstream and excluded. |
| [V.92 MOH and additional native modes](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/status.md) | Native MOH/QC test coverage exists, but `--v92-training` is D-Modem-only. BinModem's native 600-bit/s switched V.23 is not a separate direct profile. Its V.91 transparent 64k requires an octet-exact bearer; the pinned SIP path merges mu-law zero codewords, so this is a native non-SIP transport limitation, not a missing SIP mode. The existing `v23s` and `v91` profiles are retained. |
| [PPP dial-in, HTTP/HTTPS proxy and direct routing](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/network.md) | Native tests, bounded PAP/CHAP/terminal/HTTP SIP sessions; general user-selected dial-in/ISP proxy and HTTPS CONNECT/direct-route operation are not managed lab sessions. The original GUI/native executable is accessible. |
| [Native SIP account and TCP transport](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/usage.md) | Managed direct calls use generated UDP accounts; native account/trunk and TCP selection are accessible through the original frontend, not general direct-call transport profiles. |
| [Sound card, terminal, Telnet and file transfer](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/usage.md) | Original frontend invocation, native tests and bounded BBS/ZMODEM downloads exist. No dedicated sound-card/virtual-cable lab transport or general interactive bidirectional transfer/terminal orchestration. |
| [Fax](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/fax.md) | Native colour/grey/monochrome document fixtures and standalone/mixed endpoints; the original GUI supports PDF input and PDF/PNG output, but the dedicated lab endpoints do not expose all native document formats and settings (e.g. PDF and JPEG quality). Mixed TIFF remains monochrome. |

V.33, Bell 202, V.26 variants, V.23 variants, V.91 and V.ARC are already
direct profiles. V.33 clause 10 multiplexing is explicitly absent upstream.

## libv90modem

The public [header](https://github.com/v9x-labs/libv90modem/blob/1078843fb7cf902b5b8ff89a15389e81de60d905/include/v90modem.h) and
[error-control API](https://github.com/v9x-labs/libv90modem/blob/1078843fb7cf902b5b8ff89a15389e81de60d905/docs/error-control.md) are the source of truth.

| Existing upstream feature | Current ModemLab boundary |
| --- | --- |
| General explicit RAW/V.14 | Bridge has native async handling for selected paths; `error_control.py` rejects general explicit RAW for this backend. |
| Explicit native MNP and compression configuration | Native V.42 endpoint supports optional MNP and configurable link/compression fields. ModemLab's general explicit MNP policy rejects the library; HST uses native policy. Explicit LAPM compression is limited to V.34/V.90/V.92. |
| V.8 bypass and HST controls | `V90M_OPT_NO_V8`, `HST_FWD_FULL`, `HST_FULL_LEVEL`, `HST_ADAPT` are not configured by the bridge. The old ECHO_SEARCH enable bit is now a no-op upstream; not a missing capability. |
| Host line notifications and link reporting | `v90m_line_gap`, `v90m_line_slip`, `v90m_line_hint`, `v90m_link_report` are not called by the bridge; native API fixtures are separate. |
| Link break/abort | `v90m_ec_send_break`, `v90m_ec_get_break`, `v90m_ec_abort` not integrated as host controls. |
| Diagnostics and host interfaces | Additional public getters, spectrum capture and linear processing exist upstream but are not all exposed by the SIP bridge; selected diagnostics/API/replay fixtures exist. Allocation/init alternatives are implementation choices, not missing modem modes. |
| Native option applicability | Named options are restricted to library self-pairs and selected modes; not every native role/peer combination is configurable. |

The upstream does not implement native analogue x2/K56 calling at this
pin. The lab's digital test peers are not a substitute for that role.
Exact V.22/V.32 and V.23 half-duplex failures remain qualification
findings, not missing DSP implementations.

## v90modem

| Existing upstream feature | Current ModemLab boundary |
| --- | --- |
| [Multi-line server](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/multi_line.md) | `--lines N`, worker recycling and isolation are native functionality; no dedicated ModemLab multi-line server orchestration. Native executable invocation is available. |
| [Fax AT interface](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/fax_class_at.md) | Native fax test access; ModemLab's operational fax endpoints are D-Modem/BinModem, not v90modem class 1/2.0/2.1 DTE sessions. Do not claim upstream legacy class 2 or T.38. |
| [Explicit AT link and V.92 controls](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/at_commands.md) | Native MNP2–4/MNP5, explicit compression, QC and MOH are implemented upstream. The direct-call planner does not expose explicit v90modem link/compression profiles or V.92 training/MOH controls; native AT access and tests remain available. |
| [V.91 transparent mode and loop 3](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/v91_conformance_audit.md) | Native transparent 64k, escape/retrain and V.54 loop control are not distinct operational V.91 profiles. |
| [G.711 law and RTP packetization](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/readme.md) | Native PCMU/PCMA and 10/20 ms RTP support; ModemLab's explicit law/ptime selectors do not include v90modem. |
| [Stored profiles and split DTE](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/usage.md) | Split PTYs are integrated for calls; persistent native AT profiles and arbitrary external DTE session management are not dedicated controls. |
| [GUI and browser monitor](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/gui_mode.md) | Original executable invocation is available; no managed GUI/browser session. Not a missing modulation. |
| [Native diagnostics and tools](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/README.md) | Native test lists are exposed; not every operational AT/line/recovery or offline tool is mapped to a lab command. |

V.91, V.110, V.120, CLEAR and symmetric x2 already have direct profiles.
V.120 Annex C has two negative census routes, not a missing planner
feature. HST, V.FC and V.32terbo are not callable datapumps at this pin;
do not propose implementing them in v90modem to achieve parity.

## Qualification, not feature gaps

The final census exercised all 327 routes: 61 strict passes, 225 payload
passes without bilateral carrier proof, 41 negative outcomes, zero
integration/evidence failures. The 41 and 225 are not additional features.
Native test lists, physical devices, external HSF/Courier peers, missing
recordings and independent pppd interoperability are separate evidence
or environment constraints. The upstream's
[MLPPP hardware campaign](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/eicon_mlppp_20261107.md)
uses external pppd; it is not proof of an embedded v90modem MLPPP stack.
Do not count a new PPP implementation as parity. A protocol already implemented but not
qualified is not an absent protocol.

This is a source-backed inventory of operational feature families and
specific API gaps, not an exhaustive claim about every AT register,
diagnostic switch, source symbol or upstream test. No arbitrary new
feature, extra DSP algorithm, or cross-product of all option combinations
is a parity requirement.

## Operational integration updates

The historical boundaries above are narrowed by the following later
changes. These are CLI capabilities, not guarantees about an upstream's
handshake or protocol success.

- All four answerers can attach a local DATA application or real Linux
  pppd. Native BinModem PPP proxy/routing remains distinct from pppd.
- Native BinModem BBS can be served to external callers via
  `lab server binmodem MODE --bbs-dir DIRECTORY`; this exposes the
  upstream BBS and its native downloads, not a general file-transfer
  client or a public authenticated service.
- v90modem native multi-line service is available via `lab multiline`;
  each line has separate SIP/RTP ports and external control/DATA PTYs.
  Automatic per-line PPP/application orchestration remains separate.
- v90modem G.711 and 10/20 ms packetization are selectable on standalone,
  physical/manual, multiline and v90modem self-pair calls. Packetization
  is a request unless separately measured.
- D-Modem native SIP transport/media settings, including V.150.1 and V.152
  offers, are exposed via `--answer-sip` and `--caller-sip`.
- Repeatable endpoint AT, DSP and public library configuration options
  are exposed. v90modem QC can use `--answer-at 'AT+PQC=0'` (native
  factory setting is 3); libv90modem HST and V.8 bypass options are
  exposed. These controls do not substitute for a live MOH/break or
  synchronous DTE command channel.
- Native frontend execution and Cargo builds follow the checked-out
  upstream revision rather than an old fixed campaign revision.

- The native console provides continuous D-Modem/v90modem AT/DTE access,
  V.18 presets, native SMS/Contact ID/voice and fax-class selection, plus
  D-Modem native ALSA/USB/mISDN, speaker, leased-line and wideband settings.
  ASVD/DSVD can attach a user-supplied native voice command. External DTEs
  own the protocol and stream. These are operational entry points; hardware
  and application interoperability are not asserted. v90modem fax uses
  its split DTE and is not a document converter.

- `lab binmodem` exposes native headless audio/AT, PPP login and ICMP
  dial-in, Telnet BBS gateway, DOSBox nullmodem/COM and native SIP accounts
  (including TCP), scripted AT calls, fax/BBS, recordings and persistent
  V.92 memos. The native GUI is selectable with audio/SIP, fax and terminal
  options. Full proxy routing and bidirectional file transfers remain native
  graphical operations; no invented headless proxy or transfer support.

- Explicit legacy V.14 RAW uses the native async API in both roles;
  the answerer disables V.8 for these modes. Explicit MNP answering
  enables native LR detection and requires actual MNP before DATA.
  Generic MNP origination is not upstream functionality; HST XID is
  separate. RAW on V.8/QC-dependent modes and explicit MNP compression
  remain excluded.

- Live Linux/WSL library control exposes native break, abort, retrain,
  renegotiate, host gap/slip/hint notifications and link supervisor status
  on a separate same-UID channel. Received breaks are logged at the native
  read boundary. Native link counters feed decision diagnostics. Notifications
  describe real host observations and do not themselves alter the bearer.

- Native EC configuration now shares the repeatable library caller/answerer
  tuning flags: LAPM windows, N401, FCS, XID, timers, directional V.42bis/V.44
  settings, encoder policy and MNP answering/framing/window/timers. Values
  survive the native reset at connection. Explicit policies retain their
  negotiation constraints; automatic MNP enable is answerer-only. Native
  decision records are logged when the existing decision-events option is used.

- v90modem interactive console supports native persistent stored profiles
  (Cisco-style/JSON), without overwriting restored AT settings. V.91
  transparent request/require, control-channel selection, specified DIL
  and stepdown window are named console switches. Native V.250 local loop,
  finite error controller, partial self-check and V.91 loop 3 are accessible
  on the original control PTY and documented; no duplicate diagnostic tests.

- D-Modem operational PBX build/stage/run exposes ARI and diagnostic ARI,
  local Asterisk modules, CLEARMODE codec, FreeSWITCH modules and native
  FreePBX packaging. No automatic live PBX changes or upstream tests.
- V.80 external binary DTE console exposes native +ES/+ESA/+ITF, including
  transparent and framed sub-mode controls owned by the external application.
- x2-host prepare uses current tracked D-Modem sources and native query-first
  menu for ARI/Asterisk/FreeSWITCH, without a synthetic fixture or automatic
  feature changes. Live PBX setup and physical Courier compatibility remain
  environment-dependent.

- BinModem operational frontends expose native V.34 MP trellis, nonlinear,
  expanded shaping and precoding requests, S75/S76 link-report controls,
  and native MOH enable/grant on scripted AT frontends. Interactive MOH
  commands are documented. Arbitrary auxiliary-byte API access remains
  separate; no invented terminal protocol.
- D-Modem console provides x2-query, a read-only startup using native
  AT+X2UP=1 and LAPM, without a PBX exec menu or any automatic EEPROM write.

- Live library diagnostics and Phase 2 expose native aggregate status,
  V.8 menus, symbol rates, SNR, echo and INFO0/INFO1d projections, with
  final reports in logs. Optional native startup RX/TX spectrograms are
  saved as V9SP in bundles and readable/exportable as CSV from the CLI.
  The linear host processing APIs remain separate from the G.711 SIP path.

- Native library-stream exposes headerless 8 kHz G.711, linear RX/codeword TX
  and linear RX/TX through the existing bridge, with independent DATA socket,
  native tuning, control and optional startup spectrum. No new SIP codec or
  audio driver, no invented analogue proprietary PCM caller and no assertion
  that linear TX preserves exact network codewords.

- Operational offline analysis: `lab native-tool list/run/build` exposes
  original native replay, signal and protocol scanners, RTP/G.711 comparison,
  waveform/trace analysis and D-Modem diagnostic executable. Compiled tools
  use explicit executable targets; native flags and exit codes are preserved.
  Existing file-based analyze/replay operations follow the installed revision;
  legacy fixture campaigns keep their historical pins. No new fixtures or
  upstream tests were added.
