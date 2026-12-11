# Version 2 release scope and qualification status

[Home](../README.md) | [Usage](usage.md) | [Capabilities](capabilities.md) | [Qualification](qualification.md) | [Parity ledger](upstream-parity.md) | [Changelog](../CHANGELOG.md)

This is a release-candidate evidence snapshot taken on 2026-12-11 after
the documentation/evidence consolidation commit b167088. It is not a claim of
a tagged stable release or complete upstream operational parity.
The scope is fixed at four pinned engines and 327 planner-accepted direct
routes across 16 ordered pairs. Native campaigns are additional and are
not added to the route total.

## Pinned source revisions

| Backend | Git submodule pin |
| --- | --- |
| D-Modem | `eca65efb557680bd723bb46d3124465fc7dd9d9b` |
| BinModem | `147ca40cab6ace0f09f6ce5868423a54fc8b486c` |
| libv90modem | `1078843fb7cf902b5b8ff89a15389e81de60d905` |
| v90modem | `d65c2a8c086351a8aed81afa359f77eee1eb762b` |

No upstream DSP edits. Pin changes require a new qualification decision.

## Observed Actions results

The table records the latest visible run per workflow at the snapshot,
not the status of the final documentation commit. Follow links for live
status. Passed workflows validate their own bounded scope, not all
accepted routes; earlier results are not automatically requalified.

| Campaign | Run | Revision | Observed status |
| --- | --- | --- | --- |
| BinModem fax qualification | [48868215160](https://github.com/redddcyclone/ModemLab/actions/runs/48868215160) | `b167088` | Running |
| Link and recovery qualification | [48868215138](https://github.com/redddcyclone/ModemLab/actions/runs/48868215138) | `b167088` | Queued |
| Infrastructure checks | [48868215016](https://github.com/redddcyclone/ModemLab/actions/runs/48868215016) | `b167088` | Passed |
| Native library API qualification | [48868214944](https://github.com/redddcyclone/ModemLab/actions/runs/48868214944) | `b167088` | Running |
| Native clear channel framing over SIP | [48868214898](https://github.com/redddcyclone/ModemLab/actions/runs/48868214898) | `b167088` | Running |
| v2 final route census | [48868214889](https://github.com/redddcyclone/ModemLab/actions/runs/48868214889) | `b167088` | Running |
| PPP and dial-in qualification | [48868214870](https://github.com/redddcyclone/ModemLab/actions/runs/48868214870) | `b167088` | Running |
| Native replay qualification | [48868214864](https://github.com/redddcyclone/ModemLab/actions/runs/48868214864) | `b167088` | Passed |
| Native analyzer qualification | [48868214848](https://github.com/redddcyclone/ModemLab/actions/runs/48868214848) | `b167088` | Passed |
| Fax voice and supplementary services | [48868214839](https://github.com/redddcyclone/ModemLab/actions/runs/48868214839) | `b167088` | Queued |
| Native external interfaces | [48868214828](https://github.com/redddcyclone/ModemLab/actions/runs/48868214828) | `b167088` | Passed |
| Upstream baseline | [48868214818](https://github.com/redddcyclone/ModemLab/actions/runs/48868214818) | `b167088` | Running |
| Mixed native fax over SIP | [48868214815](https://github.com/redddcyclone/ModemLab/actions/runs/48868214815) | `b167088` | Running |
| Native library option qualification | [48863688171](https://github.com/redddcyclone/ModemLab/actions/runs/48863688171) | `f1e1f5f` | Passed |
| Native circuit and synchronous access qualification | [48859802998](https://github.com/redddcyclone/ModemLab/actions/runs/48859802998) | `bb737af` | Passed |
| Native frontend build and CLI qualification | [48859802886](https://github.com/redddcyclone/ModemLab/actions/runs/48859802886) | `bb737af` | Passed |
| Native BBS and ZMODEM over SIP | [48859468791](https://github.com/redddcyclone/ModemLab/actions/runs/48859468791) | `4ba11d9` | Passed |
| Native V.80 synchronous access over SIP | [48859468680](https://github.com/redddcyclone/ModemLab/actions/runs/48859468680) | `4ba11d9` | Passed |
| Native PPP stack over digital clear channel | [48858522274](https://github.com/redddcyclone/ModemLab/actions/runs/48858522274) | `f476600` | Passed |
| BinModem explicit link qualification | [48858522025](https://github.com/redddcyclone/ModemLab/actions/runs/48858522025) | `f476600` | Passed |
| Library link qualification | [48856261117](https://github.com/redddcyclone/ModemLab/actions/runs/48856261117) | `525d236` | Passed |
| Native x2 host staging qualification | [48855083767](https://github.com/redddcyclone/ModemLab/actions/runs/48855083767) | `d2b8564` | Passed |

See [historical baseline](history/v2.0.0-baseline.md) for original
observations and comparisons. Earlier infrastructure MNP-policy failures
and native frontend failures have later successful infrastructure/frontend
runs; the infrastructure run at f1e1f5f passed (48863688134); the new
b167088 run is tracked in the table. Earlier failed calls, including mixed legacy/V.FC routes,
remain negative or inconclusive evidence. The x2/K56flex log banners
showed asymmetric rates on both peers, but the evidence parser required
CONNECT on the answerer; the consolidation corrects this and checks
reciprocal rates. Requalification is required before claiming a new pass.

## Evidence categories

- **PASS:** strict payload/controls, appropriate bilateral carrier
  evidence, complete capture and expected termination where applicable.
- **PAYLOAD_PASS_CARRIER_UNCONFIRMED:** exact payload, but requested
  carrier is not independently established on both endpoints.
- **QUALIFICATION_FAILED:** an observed unsuccessful call or fixture;
  not automatically an upstream bug and not a pass.
- **INTEGRATION_OR_EVIDENCE_FAILURE:** startup, capture, archive, process
  or evidence contract failure; fails the census gate.
- Native fixtures validate the scope and exact revision in their logs,
  not arbitrary physical hardware or interactive services.

## Outstanding operational scope

The following are explicitly not claimed as complete: general library
RAW/V.8 controls, all V.80 transparent/flow variants, arbitrary fax DTE
and leased-line operational controls, vendor management/callback
interfaces, live x2 upgrade routing, arbitrary auxiliary-channel payload,
general PPP proxy/RAS/OS routing, independent pppd interoperability,
physical ISDN and hardware/platform-specific tests. Some have native
simulations or original frontend access, which is useful but different
from dedicated operational integration. Native analogue library x2/K56
origination is not implemented at the pinned upstream; digital self-pairs
are test peers. No additional DSP implementation is in scope.

## Publication gate

The candidate must have reviewed infrastructure and native campaign
results, a completed route census at the relevant code/evidence revision,
and explicit classification of remaining integration failures before a
stable tag. An observed negotiation failure is not a reason to suppress
a test or claim success. An unresolved integration/evidence failure
blocks stable publication. This document is deliberately date-stamped;
update the evidence snapshot when making the release decision.


### Source release publication

The reviewed publication workflow is armed only by adding
`.github/release/v2.0.0.json` to main. It verifies successful named
Actions runs, the candidate revision, ancestry, version, release notes
and absence of unreviewed code changes before creating the stable tag
and source release. The manifest is intentionally absent until the
census and all required campaigns have been reviewed. Earlier campaign
runs may be selected only after confirming relevant source is unchanged.
The release notes must record the actual census totals and explicitly
accepted limitations; the gate does not certify physical interoperability
or convert unsuccessful calls into passes.


### First census: library originator negative outcomes

[Run 48862479330, library shard](https://github.com/redddcyclone/ModemLab/actions/runs/48862479330/job/150256833375) completed all 61 routes: 15 strict passes, 38 payload passes without bilateral carrier confirmation, five qualification failures and three evidence-gate failures. The original archive (artifact 16566696804) was reviewed. Both V.32 mixed routes (BinModem and v90modem receivers) negotiated V.32bis at 9600 and were explicitly rejected by the exact-mode library bridge; no payload was transferred. The V.23 half-duplex self-pair received a byte before its first user burst and failed exact payload comparison and switched-carrier proof. All three had complete captures, confirmed SIP BYE, no forced process teardown, and caller/answerer exit 1. The census now recognizes these narrow negative outcomes using native markers and structured evidence; they remain QUALIFICATION_FAILED, not passes. V.23's pretransfer data defect remains unqualified, not established as an upstream bug. Other unexpected exits, startup, archive, capture and cleanup failures still fail CI. No production code or upstream pin is changed by this classification.


### Census regression correction and BinModem review

The d590d52 infrastructure selftest failed on Python 3.9 and 3.13 because the V.32 native marker was over-escaped. It now uses exact line membership. The first BinModem shard (run 48862479330, artifact 16567237258) also completed 77/77 routes: four strict passes, 64 payload passes without bilateral carrier confirmation, nine evidence-gate failures. Eight of the nine were archived natural negative exits with no payload and complete captures: seven before CONNECT and one (V.23c to v90modem) before peer DATA readiness. They are now classified as qualification failures only when the native report, route, peer pin and termination evidence agree. The V.26bis to D-Modem case was different: the caller received SIGTERM before writing its native report. The adapter now allows a bounded eight-second natural finalization after the peer exits before DATA readiness; a missing report or signal exit remains a CI failure. Local replay of the two original artifacts accepted the eleven complete negative reports, rejected the incomplete V.26bis report, and rejected 77 mutated invalid-evidence cases. This is not a successful modem interoperability result. The new census runs its selftest before native builds to fail fast on classifier regressions.
