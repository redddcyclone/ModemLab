# Experiments and historical results

[Home](../../README.md) | [Usage](../usage.md) | [Capabilities](../capabilities.md)

These records are separate from the user manual. They preserve reproducible
experiments, observed outcomes, prerequisites and exact historical revisions.
They are optional, not installation steps or publication requirements.

## Run an experiment

```sh
./lab batch --suite
./lab protocol all
./lab line all
./lab network all
```

The batch checkpoint checks the laboratory and backend startup; native
line/network/protocol campaigns exercise existing upstream functions and
reference peers. Use named cases and the original command help to narrow
the scope. Some old fixture campaigns require their original revision.
A native test failure is not automatically a ModemLab integration failure.

## Records and reference

| Document | Contents |
| --- | --- |
| [Infrastructure and link](infrastructure-and-link.md) | Preflight, SIP, line and network simulation, link recovery |
| [Network and fax](network-and-fax.md) | PPP, RAS, fax and document campaigns |
| [Native interfaces](native-interfaces.md) | Public APIs, replay, native modem tests and bearer experiments |
| [Operational campaigns](operational-campaigns.md) | Services, V.18, V.34 auxiliary, x2 and BBS |
| [Final census](final-census.md) | Native controls, V.80, V.110 and route inventory |
| [Original campaign index](native-campaigns.md) | Historical reference and navigation |
| [Compatibility](compatibility.md) | Physical and software observations from previous campaigns |
| [Historical results](results.md) | Workflow runs, 327-route census and negative outcomes |
| [Operational parity](../upstream-parity.md) | Current integration inventory and native interface limits |
| [Historical development ledger](../history/v2.0.0-parity-development.md) | Implementation chronology |
| [Earlier campaign](../history/v1.1.0-campaign.md) | Detailed earlier experiments |
| [Baseline](../history/v2.0.0-baseline.md) | Historical v2 baseline |

The original logs are intentionally retained, not presented as present-day
compatibility guarantees. Use the public operating guides for current
commands, and report actual failures with the corresponding call bundle.
