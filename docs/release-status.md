# Version 2 release scope and qualification status

[Home](../README.md) | [Usage](usage.md) | [Capabilities](capabilities.md) | [Qualification](qualification.md) | [Parity ledger](upstream-parity.md) | [Changelog](../CHANGELOG.md)

This is a release-candidate evidence snapshot taken on 2026-12-11 before
the documentation/evidence consolidation commit. It is not a claim of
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
| Infrastructure checks | [48863688134](https://github.com/redddcyclone/ModemLab/actions/runs/48863688134) | `f1e1f5f` | Queued |
| Upstream baseline | [48863688228](https://github.com/redddcyclone/ModemLab/actions/runs/48863688228) | `f1e1f5f` | Queued |
| Native library options | [48863688171](https://github.com/redddcyclone/ModemLab/actions/runs/48863688171) | `f1e1f5f` | Queued |
| Final route census | [48862479330](https://github.com/redddcyclone/ModemLab/actions/runs/48862479330) | `ac39220` | Queued; prior evidence parser |
| Fax, voice, supplementary services | [48862098932](https://github.com/redddcyclone/ModemLab/actions/runs/48862098932) | `97922dc` | Queued |
| Native analyzer | [48862098918](https://github.com/redddcyclone/ModemLab/actions/runs/48862098918) | `97922dc` | Queued |
| Library API | [48862098632](https://github.com/redddcyclone/ModemLab/actions/runs/48862098632) | `97922dc` | Running |
| PPP and dial-in | [48862098611](https://github.com/redddcyclone/ModemLab/actions/runs/48862098611) | `97922dc` | Running |
| Link and recovery | [48862098608](https://github.com/redddcyclone/ModemLab/actions/runs/48862098608) | `97922dc` | Passed |
| Replay | [48862098545](https://github.com/redddcyclone/ModemLab/actions/runs/48862098545) | `97922dc` | Passed |
| BinModem fax | [48862098538](https://github.com/redddcyclone/ModemLab/actions/runs/48862098538) | `97922dc` | Queued |
| Mixed fax | [48862098523](https://github.com/redddcyclone/ModemLab/actions/runs/48862098523) | `97922dc` | Running |
| External interfaces | [48862098513](https://github.com/redddcyclone/ModemLab/actions/runs/48862098513) | `97922dc` | Passed |
| Clear channel framing | [48862098482](https://github.com/redddcyclone/ModemLab/actions/runs/48862098482) | `97922dc` | Queued |
| Circuit/synchronous access | [48859802998](https://github.com/redddcyclone/ModemLab/actions/runs/48859802998) | `bb737af` | Passed |
| Native frontend build/CLI | [48859802886](https://github.com/redddcyclone/ModemLab/actions/runs/48859802886) | `bb737af` | Passed |
| BBS/ZMODEM | [48859468791](https://github.com/redddcyclone/ModemLab/actions/runs/48859468791) | `4ba11d9` | Running |
| V.80 | [48859468680](https://github.com/redddcyclone/ModemLab/actions/runs/48859468680) | `4ba11d9` | Passed (13/13) |
| Native digital PPP | [48858522274](https://github.com/redddcyclone/ModemLab/actions/runs/48858522274) | `f476600` | Passed (4/4) |
| BinModem explicit link | [48858522025](https://github.com/redddcyclone/ModemLab/actions/runs/48858522025) | `f476600` | Passed (35/35) |
| Library link | [48856261117](https://github.com/redddcyclone/ModemLab/actions/runs/48856261117) | `525d236` | Passed |
| x2 host staging | [48855083767](https://github.com/redddcyclone/ModemLab/actions/runs/48855083767) | `d2b8564` | Passed (2 fixtures) |

See [historical baseline](history/v2.0.0-baseline.md) for original
observations and comparisons. Earlier infrastructure MNP-policy failures
and native frontend failures have later successful infrastructure/frontend
runs; the most recent infrastructure run at the time of the snapshot was
still queued. Earlier failed calls, including mixed legacy/V.FC routes,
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
