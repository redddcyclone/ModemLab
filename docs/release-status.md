# Version 2 release scope and qualification status

[Home](../README.md) | [Usage](usage.md) | [Capabilities](capabilities.md) | [Qualification](qualification.md) | [Parity ledger](upstream-parity.md) | [Changelog](../CHANGELOG.md)

This is the final v2.0.0 release evidence snapshot, reviewed on 2026-12-11
at candidate `5708213`. It records a bounded release, not complete
upstream operational parity.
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

All 22 selected campaigns below completed successfully. The census,
infrastructure, baseline and BinModem explicit-link runs are at the final
candidate. Earlier campaigns are revision-specific evidence: comparison
against the candidate found no changes to their targeted implementation
paths; shared CLI additions and unrelated evidence/adapter changes are
covered by the final infrastructure and census runs. This is not a claim
that all 22 campaigns were rerun at the final revision. Follow the links
for the original scope and logs.

| Campaign | Run | Revision | Observed status |
| --- | --- | --- | --- |
| BinModem explicit link qualification | [48872345968](https://github.com/redddcyclone/ModemLab/actions/runs/48872345968) | `5708213` | Passed |
| BinModem fax qualification | [48868215160](https://github.com/redddcyclone/ModemLab/actions/runs/48868215160) | `b167088` | Passed |
| Fax voice and supplementary services | [48868214839](https://github.com/redddcyclone/ModemLab/actions/runs/48868214839) | `b167088` | Passed |
| Infrastructure checks | [48872346103](https://github.com/redddcyclone/ModemLab/actions/runs/48872346103) | `5708213` | Passed |
| Library link qualification | [48856261117](https://github.com/redddcyclone/ModemLab/actions/runs/48856261117) | `525d236` | Passed |
| Link and recovery qualification | [48868215138](https://github.com/redddcyclone/ModemLab/actions/runs/48868215138) | `b167088` | Passed |
| Mixed native fax over SIP | [48868214815](https://github.com/redddcyclone/ModemLab/actions/runs/48868214815) | `b167088` | Passed |
| Native BBS and ZMODEM over SIP | [48859468791](https://github.com/redddcyclone/ModemLab/actions/runs/48859468791) | `4ba11d9` | Passed |
| Native PPP stack over digital clear channel | [48858522274](https://github.com/redddcyclone/ModemLab/actions/runs/48858522274) | `f476600` | Passed |
| Native V.80 synchronous access over SIP | [48859468680](https://github.com/redddcyclone/ModemLab/actions/runs/48859468680) | `4ba11d9` | Passed |
| Native analyzer qualification | [48868214848](https://github.com/redddcyclone/ModemLab/actions/runs/48868214848) | `b167088` | Passed |
| Native circuit and synchronous access qualification | [48859802998](https://github.com/redddcyclone/ModemLab/actions/runs/48859802998) | `bb737af` | Passed |
| Native clear channel framing over SIP | [48868214898](https://github.com/redddcyclone/ModemLab/actions/runs/48868214898) | `b167088` | Passed |
| Native external interfaces | [48868214828](https://github.com/redddcyclone/ModemLab/actions/runs/48868214828) | `b167088` | Passed |
| Native frontend build and CLI qualification | [48859802886](https://github.com/redddcyclone/ModemLab/actions/runs/48859802886) | `bb737af` | Passed |
| Native library API qualification | [48868214944](https://github.com/redddcyclone/ModemLab/actions/runs/48868214944) | `b167088` | Passed |
| Native library option qualification | [48863688171](https://github.com/redddcyclone/ModemLab/actions/runs/48863688171) | `f1e1f5f` | Passed |
| Native replay qualification | [48868214864](https://github.com/redddcyclone/ModemLab/actions/runs/48868214864) | `b167088` | Passed |
| Native x2 host staging qualification | [48855083767](https://github.com/redddcyclone/ModemLab/actions/runs/48855083767) | `d2b8564` | Passed |
| PPP and dial-in qualification | [48868214870](https://github.com/redddcyclone/ModemLab/actions/runs/48868214870) | `b167088` | Passed |
| Upstream baseline | [48872346092](https://github.com/redddcyclone/ModemLab/actions/runs/48872346092) | `5708213` | Passed |
| v2 final route census | [48872346071](https://github.com/redddcyclone/ModemLab/actions/runs/48872346071) | `5708213` | Passed |

See [historical baseline](history/v2.0.0-baseline.md) for original observations.

## Final route census

The [final census](https://github.com/redddcyclone/ModemLab/actions/runs/48872346071) completed all 327 routes at `5708213`. All four shards passed the execution/evidence gate. This is **286 routes with verified payload or dedicated positive framing evidence, including 61 strict passes**, not 327 successful modem connections. The 41 negative outcomes remain visible. The V.26bis BinModem-to-D-Modem natural-finalization fix was exercised in this run: the call remains a qualification failure but its complete native evidence was preserved.

| Originator | Attempted | Strict pass | Payload pass, carrier unconfirmed | Qualification failed | Integration/evidence failed |
| --- | ---: | ---: | ---: | ---: | ---: |
| D-Modem | 96 | 1 | 81 | 14 | 0 |
| BinModem | 77 | 4 | 64 | 9 | 0 |
| libv90modem | 61 | 18 | 35 | 8 | 0 |
| v90modem | 93 | 38 | 45 | 10 | 0 |
| **Total** | **327** | **61** | **225** | **41** | **0** |

### Negative routes in the final census

The following are the observed negative routes (grouped by originator and
receiver). These are not removed from the planner, and no cause is assigned
to an upstream without independent evidence.

| Originator | Receiver | Negative modes |
| --- | --- | --- |
| D-Modem | BinModem | b212, v26bis, hst |
| D-Modem | D-Modem | x2, x2-symm |
| D-Modem | libv90modem | b212, hst, vfc, v22-1200 |
| D-Modem | v90modem | v21, v23c, v92, k56, x2 |
| BinModem | D-Modem | v26bis, hst, x2 |
| BinModem | libv90modem | b212, hst, v32 |
| BinModem | v90modem | v23c, x2, k56 |
| libv90modem | BinModem | v22-1200, v32 |
| libv90modem | D-Modem | vfc |
| libv90modem | libv90modem | v23-half |
| libv90modem | v90modem | v21, v90, v22-1200, v32 |
| v90modem | BinModem | x2, k56 |
| v90modem | D-Modem | x2, k56 |
| v90modem | libv90modem | b212, k56, v32 |
| v90modem | v90modem | v22-1200, v120-v42bis, v120-v42bis-56 |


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

## Deferred operational scope

See the [current upstream gap audit](upstream-parity.md) for concrete
native features and API controls, separated from failed qualification.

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

## Release decision

The release is a bounded integration milestone, not a claim of complete
upstream operational parity. The remaining controls in the outstanding
scope section are deferred, not implemented or certified by this release.
Native frontends and fixtures do not substitute for dedicated operational
controls or physical interoperability. No additional DSP or upstream pin
changes are included.

The publication manifest records all 22 successful run IDs and their exact
revisions. The publication workflow checks these, candidate ancestry and
unchanged production code before tagging the documentation-only release
commit. The final census has zero integration/evidence failures. The
qualification failures and deferred controls are accepted as explicit
limitations for this bounded release, not reclassified as passes.


### First census: library originator negative outcomes

[Run 48862479330, library shard](https://github.com/redddcyclone/ModemLab/actions/runs/48862479330/job/150256833375) completed all 61 routes: 15 strict passes, 38 payload passes without bilateral carrier confirmation, five qualification failures and three evidence-gate failures. The original archive (artifact 16566696804) was reviewed. Both V.32 mixed routes (BinModem and v90modem receivers) negotiated V.32bis at 9600 and were explicitly rejected by the exact-mode library bridge; no payload was transferred. The V.23 half-duplex self-pair received a byte before its first user burst and failed exact payload comparison and switched-carrier proof. All three had complete captures, confirmed SIP BYE, no forced process teardown, and caller/answerer exit 1. The census now recognizes these narrow negative outcomes using native markers and structured evidence; they remain QUALIFICATION_FAILED, not passes. V.23's pretransfer data defect remains unqualified, not established as an upstream bug. Other unexpected exits, startup, archive, capture and cleanup failures still fail CI. No production code or upstream pin is changed by this classification.


### Census regression correction and BinModem review

The d590d52 infrastructure selftest failed on Python 3.9 and 3.13 because the V.32 native marker was over-escaped. It now uses exact line membership. The first BinModem shard (run 48862479330, artifact 16567237258) also completed 77/77 routes: four strict passes, 64 payload passes without bilateral carrier confirmation, nine evidence-gate failures. Eight of the nine were archived natural negative exits with no payload and complete captures: seven before CONNECT and one (V.23c to v90modem) before peer DATA readiness. They are now classified as qualification failures only when the native report, route, peer pin and termination evidence agree. The V.26bis to D-Modem case was different: the caller received SIGTERM before writing its native report. The adapter now allows a bounded eight-second natural finalization after the peer exits before DATA readiness; a missing report or signal exit remains a CI failure. Local replay of the two original artifacts accepted the eleven complete negative reports, rejected the incomplete V.26bis report, and rejected 77 mutated invalid-evidence cases. This is not a successful modem interoperability result. The new census runs its selftest before native builds to fail fast on classifier regressions.
