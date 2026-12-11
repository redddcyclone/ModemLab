# Frozen upstream parity ledger

## Final v2.0.0 release decision (2026-12-11)

The [final census](https://github.com/redddcyclone/ModemLab/actions/runs/48872346071) completed all 327 routes at `5708213`. All four shards passed the execution/evidence gate. This is **286 routes with verified payload or dedicated positive framing evidence, including 61 strict passes**, not 327 successful modem connections. The 41 negative outcomes remain visible. The V.26bis BinModem-to-D-Modem natural-finalization fix was exercised in this run: the call remains a qualification failure but its complete native evidence was preserved.

The release is a bounded integration milestone, not a claim of complete
upstream operational parity. The remaining controls in the outstanding
scope section are deferred, not implemented or certified by this release.
Native frontends and fixtures do not substitute for dedicated operational
controls or physical interoperability. No additional DSP or upstream pin
changes are included.

See [release status](release-status.md) for all 22 successful campaign runs,
negative routes, pins and deferred controls. The progression below is a
historical engineering ledger; its earlier pending notes are not current
workflow status. No further stage is required to publish this bounded release.

[Current release scope and CI status](release-status.md) | [Operational manual](usage.md)

This ledger preserves the original staged audit as engineering history.
Use the current status page for later evidence and the fixed release scope.

This is a gap audit, not a release certification. Source of truth is the
frozen revisions below, not upstream main or old README claims. A native
simulation, a CLI route, a successful payload and bilateral carrier proof
are different levels of evidence. See [campaign](history/v2.0.0-baseline.md)
and [qualification](qualification.md) for exact commands and observed runs.
The 327 accepted routes are not 327 successful calls.

## Source references

- [D-Modem features](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/docs/features.md) and [README](https://github.com/D-Modem/D-Modem/blob/eca65efb557680bd723bb46d3124465fc7dd9d9b/README.md).
- [BinModem status](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/docs/manual/status.md) and [README](https://github.com/CasualArclamp/BinModem/blob/147ca40cab6ace0f09f6ce5868423a54fc8b486c/README.md).
- [libv90modem API](https://github.com/v9x-labs/libv90modem/blob/1078843fb7cf902b5b8ff89a15389e81de60d905/docs/api.md) and [calling guide](https://github.com/v9x-labs/libv90modem/blob/1078843fb7cf902b5b8ff89a15389e81de60d905/docs/calling.md). The README lags the API for several calling roles.
- [v90modem environment inventory](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/docs/env_knobs.md) and [native fast tests](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/tests/fast.list). The pinned repository uses lowercase [readme.md](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/readme.md) and [makefile](https://github.com/cryan209/v90modem/blob/d65c2a8c086351a8aed81afa359f77eee1eb762b/makefile).

## Coverage and gaps

| Backend / family | Current ModemLab path | Open scope |
| --- | --- | --- |
| D-Modem conventional, PCM, proprietary modes | Direct SIP routes, including V.ARC, x2 symmetric, V.FC, PEP, FastPOS, ZyX and V.cvm | Candidate regression/fallback findings; no full strict matrix at these pins |
| D-Modem leased/four-wire, V.wb, V.52/V.54 | Native line campaign | Stage 6B5h splits the existing 52 native cases into six selectable circuit families and adds dedicated CI with V.52 and wideband. Physical copper/USB and live operational controls remain open |
| D-Modem ISDN, CLEARMODE, V.110, X.75, V.120, CAPI, Q.931, mISDN | CLI bearer profiles and native interfaces; fake-card cases | Physical ISDN and all control combinations not established |
| D-Modem V.42, MNP, compression, recovery, V.80/PPP | Selected SIP controls plus native line/link tests | Candidate direct failures; Stage 6B5g exposes native V.80 framing over SIP (no FCS, FCS16, FCS32, flags/marks), in-band escape/resume/carrier release and V.34 retrain/renegotiation. 13 cases pending CI; remaining transparent SYN/flow controls and recovery scenarios open |
| D-Modem V.18, SMS, Contact ID, voice, DSVD, supplementary services | Native services and voice tests; V.61/V.70 routes; stage 6B4g2 adds five localhost SMS/Contact ID DTE service campaigns | Live SMS/Contact ID passed at 9db93df; stage 6B4g3 adds bounded V.18 fixed/automode text sessions with verified bidirectional text, native mode reports and Baudot settings; interactive terminal remains open; stage 6B4g4 adds native voice pipe campaigns for simultaneous V.61/V.70 audio and data, pending live CI |
| D-Modem fax and T.38 | Native fax tests, document TIFF and mixed engines, reference TCP/RTP | Class 1/2/2.0 user interface, colour/grey and native live migration not all exposed; existing mixed TIFF path is limited to monochrome |
| D-Modem vendor security/callback/fax and x2 upgrade | Native service campaign is not equivalent to a full user-facing feature inventory | Stage 6B4g5a adds 31 selected native ZyXEL, Hayes and USR cases (security state machine, legacy crypto, fax controls, auxiliary-channel selection, ADC/AFT/E96 and feature exchange). Stage 6B4g5b exposes live V.34 auxiliary PRBS qualification. Stage 6B4g5c integrates both native x2 host fixture suites (24 cases), pending CI. Stage 6B5e stages native Python/Go executables and query-first exec profile/dialplan with read-only executable smoke. Actual Asterisk/app_dmodem or ARI deployment, live Courier upgrade and other vendor interfaces remain open; no new crypto or provisioning |
| BinModem conventional, PCM and four-wire | Direct SIP modes including V.33, V.23S, V.26 variants, HST, V.ARC | V.91 self-pair added in 6B2; native V.23 600/reverse, V.92 MOH/QC, cable fault and two-wire tests integrated in 6B4a; V.23 600/reversed profiles added in 6B4c. Live evidence and auxiliary channel controls remain open |
| BinModem link/PPP/proxy | Native network tests and live PAP/CHAP/terminal/HTTP | Stage 6B5d exposes explicit LAPM, V.42bis/V.44, MNP classes 2–4 and MNP5 via native AT, 35 SIP cases pending CI. HTTPS CONNECT/direct route live coverage and general user-facing RAS remain open |
| BinModem fax | Native 268-case campaign; independent PBM and mixed TIFF/T.38 | Stage 6B4g1 adds P5/P6 user pages and exact native JPEG/decoded-picture evidence over audio, T.38 and V.34; live CI pending, mixed-engine TIFF remains monochrome |
| BinModem terminal, telnet, ZMODEM, WAV/sound card | Stage 6B4 native terminal, Telnet, ZMODEM, file-over-modem, simulated sound-card loop and recovery suites | Stage 6B5c exposes native modem-sip BBS login, ANSI screens, bulletins, chat, online list, goodbye and ZMODEM downloads over D-Modem/BinModem SIP; bounded user-file fixture and independent rz receiver, pending CI. Stage 6B5h exposes original GUI, terminal/Telnet, RAS, COM bridge and sound-card frontend invocation. Build/help 6/7 passed at 64e65e8 ([CI](https://github.com/redddcyclone/ModemLab/actions/runs/48857961440)); varc-link status corrected, pending rerun. Interactive and physical qualification remain open |
| libv90modem conventional, V.FC, V.32terbo, V.23 and HST | Public bridge and native API suites; HST XID and switched carrier SIP profiles | HST XID and V.23 half pending; bounded turns only; Stage 6B5a adds mixed exact V.22/V.32 selection and five V.32-family self-pair rate profiles, pending live CI; the pin cannot force V.22 or V.32 legacy signaling on two library peers; additional native option coverage remains open |
| libv90modem x2/K56flex | Existing answerer plus stage 6B1 digital client self-pairs | Live self-pair qualification pending; real analogue originator not implemented upstream at pin; stage 6B4d exposes native A-law on self-pairs including x2/K56. Stage 6B4e adds x2 31200 upstream, K56 real training, version-2 advertisement and private 60k self-pair. Other experimental controls remain open |
| libv90modem V.42 and recovery | Native API/ABI, live LAPM/compression/retrain/renegotiation/cleardown | All public host controls and explicit raw policies not independently exposed; native API success is not live interoperability |
| libv90modem diagnostics/replay | Public fixtures and native offline CLI | Private recordings and ARM/physical deployments not qualified |
| v90modem conventional/PCM | Direct SIP including symmetric x2 and V.91 | Stage 6B2 adds CLEAR, 18 async and 12 sync V.110 rates, V.120 UI/ack; live CI samples nine profiles. Stage 6B4b adds restricted 56k and V.120 Annex C V.42bis profiles. Stage 6B4f adds a direct framed DTE transport campaign for transparent 64k and PPP 64k/56k. Stage 6B5b adds two UI XID profiles with independent PCAP evidence and scripted PPP LCP/IPCP/ICMP transcripts at both rates; pending live CI. Stage 6B5i integrates two native BinModem PPP Link peers on v90modem DTEs, CHAP/PAP at 64/56k, actual IPCP and bilateral ICMP/close; 4/4 passed at f476600 ([CI](https://github.com/redddcyclone/ModemLab/actions/runs/48858522274)). Independent pppd interoperability and OS routes remain open |
| v90modem link/recovery/media | Native trace tools and selected SIP data | Stage 6B3 integrates both pinned native test lists, including symbol-rate, framing/compression, V.92 MOH and recovery tests; live public controls still require review |
| v90modem external hardware/PPP/fax | Native fast list has hardware transport, PPP and fax-related tests | Native fast/slow suites now exposed for standalone cases; ten external HSF/Courier cases and one untracked reference recording remain blocked with explicit inventory. Individual capabilities and end-to-end scope must still be verified; do not infer full fax or MLPPP implementation from test names |

## Closure order

1. Finish live results for stages 5D and 6A; classify integration versus negotiation without waiving evidence.
2. Close documented missing modem/bearer selections first: library x2/K56flex test peers (implemented here, pending CI), BinModem V.91 and v90modem basic digital bearer profiles (implemented in 6B2, pending CI), then remaining bearer controls and exact legacy selections where supported.
3. Inventory native link/recovery/control test groups at the frozen pins and expose missing bounded qualification. Map supplementary, terminal, document and network gaps to actual public APIs, not guessed features.
4. Distinguish supported native functions from platform-specific drivers, GUI, provider provisioning, physical lab and unrelated upstream projects. These are not automatically new ModemLab features, but explicit unresolved scope decisions until reviewed. Do not silently exclude a native function from parity.
5. Reconcile the current docs and run the strict route/evidence campaign before tagging 2.0.0. Historical results belong to their original revisions.

No new DSP and no upstream edits. This first ledger covers major documented families; it is not an exhaustive per-symbol/per-test inventory and does not close stage 6B.

Stage 6B5f: 18 named role-scoped public option profiles exposed; exact native mask and carrier checked. Impairment-trigger, K56 v1 peer and QC-specific behavior not established by clean calls. Explicit raw and remaining host controls open.

Stage 6B5h adds nine native frontend entry points, seven isolated BinModem Cargo builds and two existing daemon binaries; dedicated circuit CI and 11 V.80 core/link cases (one retrain overlaps recovery). Leased subsets reuse 52 prior cases. At 8559eff BBS terminal and both downloads passed at V.32bis, while requested V.34 fell back. At 525d236 native clear framing passed (48856261068).

Stage 6B5j: correct stale MNP policy test after BinModem support. V.18 had 11/15 passing profiles, four early-probe cases failed post-detection. Separate discovery from fresh exact bidirectional payload; add three native Bell103/V21 automode selections. BBS V.34 requalification via V.8 both sides, strict carrier gate retained. V.80 requires an additional frame after ATO. Pending CI.

Stage 6B5k integrates the pinned core AT fax suite (24 native cases: 3 class-1, 13 class-2 controls, 8 parameterized document calls) in its own profile and CI. Covers T.31/T.32 command results, timeouts, post-page controls, polling, FNR, subaddressing, page conversions and T.38/V.34 cases. Not live external fax DTE qualification; pending native CI.

## Stage 6C: release consolidation checkpoint

The four pinned sources remain unchanged. The exact 327-route planner
inventory, native option mappings, and newer campaign selftests are now
checked in the infrastructure workflow. PPP digital 4/4 is confirmed
from the f476600 job logs, including authentication, IPCP, 12 request/
reply observations and matching cross-layer counters with zero bad FCS.
This is not independent pppd or hardware certification. No release tag
until the latest integration checks, pending campaigns and evidence
classification are reviewed. Historical failures are preserved.

Stage 6C1: V.110 synchronous generic binary echo is not a valid continuous DTE test: the frozen upstream explicitly delivers idle 0xff octets to the DTE. Dedicated framed test fixture now covers all 12 synchronous rates, retaining exact octets (including 0xff inside frames), FCS, native S/X/rate and carrier release. No data filtering inside frames. Generic echo historical failures remain; the dedicated fixture is pending CI. This does not add a modem protocol or claim foreign TA alignment interoperability.

Stage 6C2: the final route census derives 327 unique routes directly from PAIR_MODES in four caller shards. 12 continuous V.110 routes use the framed fixture rather than invalid raw echo. Every other route uses the normal lab run and retains strict call evidence, complete captures, payload and requested controls. Existing bilateral carrier verifiers distinguish full pass from payload-only. Observed qualification failures remain failures, not automatically upstream defects; startup/evidence/cleanup errors fail the CI gate. The workflow is explicitly dispatched or triggered by edits to its own campaign, not every unrelated commit. Pending execution; no release tag.

## Fixed release scope and outstanding evidence

Observed CI 48858522025: all five BinModem explicit-link jobs passed
(35 requested modulation/link/compression combinations). CI 48859468680:
V.80 13/13 passed, including retrain and post-ATO data. This supersedes
older pending notes, not other revision-specific failures.

The frozen four pins and 327 routes are the release scope. Do not add
new modulation algorithms or multiply combinations just to increase a
count. The existing native frontends give access to the original AT and
CLI interfaces, but are not proof of dedicated ModemLab exposure of each
control. Remaining explicit controls (library raw/V.8 selection, V.80
transparent/flow variants, fax DTE operations, leased line operations,
vendor interfaces, x2 routing, auxiliary channel and PPP proxy/RAS)
remain open wherever no existing native path is demonstrated. Do not
label them implemented merely because a simulation or frontend exists.

Release decision: review the existing final census and specialized CI,
fix verified integration regressions, report native limitations and
hardware-dependent cases separately, and record any explicitly deferred
operational control before tagging. No release tag is authorized by
this checkpoint alone. No new campaign is required solely to repeat a
previously verified native result at an unchanged relevant source.

Correct library V.32terbo evidence to use its actual V.32bis carrier
name with 16800/19200 rates; K56 v1 is a caller as well as an answerer
option, with the no-TRN1b bit only on the answerer. Regression checks
updated. These changes are not live qualification results.

The final candidate retains a finite scope, but the unexposed operational
controls listed above are not declared complete. The release-status page
classifies them as explicitly outstanding rather than treating native
frontend availability as an exhaustive dedicated integration.
