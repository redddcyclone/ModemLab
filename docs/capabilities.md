# Capabilities and accepted routes

The [final census](https://github.com/redddcyclone/ModemLab/actions/runs/48872346071) completed all 327 routes at `5708213`. All four shards passed the execution/evidence gate. This is **286 routes with verified payload or dedicated positive framing evidence, including 61 strict passes**, not 327 successful modem connections. The 41 negative outcomes remain visible. The V.26bis BinModem-to-D-Modem natural-finalization fix was exercised in this run: the call remains a qualification failure but its complete native evidence was preserved.

The progression below records historical development observations; consult
[release status](release-status.md) for the final census and campaign outcomes.

[Home](../README.md) | [Usage](usage.md) | [Compatibility](compatibility.md)

**Version 2.0.0 inventory:** 16 ordered backend pairs and
327 accepted mode routes. The exact current list is available with
`./lab capabilities` (JSON, generated from the planner). The table below
is the historical 1.1.1 inventory (233 routes), retained for comparison.
The v2.0 additions are recorded beneath it. See the
[parity ledger](upstream-parity.md) for qualification and unresolved scope.

Accepted does not mean qualified. A call may fail training, negotiate a
fallback, fail data verification or require a specific link policy.
The historical 182/219 qualification result describes an earlier inventory.

| Caller | Answerer | Routes | Accepted mode names |
| --- | --- | ---: | --- |
| binmodem | binmodem | 26 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `v26ter`, `v26bis`, `b202`, `v23s`, `v26`, `v26-altb`, `v33`, `hst`, `hst96`, `varc`, `varc-qam`, `varc-pcm`, `v34`, `v90`, `v92`, `x2`, `k56` |
| binmodem | dmodem | 17 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `v26ter`, `v26bis`, `hst`, `v34`, `v90`, `v92`, `x2`, `k56` |
| binmodem | libv90modem | 11 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `hst`, `v90`, `v92`, `x2`, `k56` |
| binmodem | v90modem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| dmodem | binmodem | 17 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `v26ter`, `v26bis`, `hst`, `v34`, `v90`, `v92`, `k56`, `x2` |
| dmodem | dmodem | 43 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `zyx`, `vcvm`, `v61`, `v70`, `v26ter`, `v26bis`, `hst`, `v34`, `v90`, `v92`, `k56`, `x2`, `v91`, `clear`, `vfc`, `pep`, `v29-fastpos`, `v22-fast`, `v22bis-fast`, `b212-fast`, `v110-300`, `v110-1200`, `v110-2400`, `v110-4800`, `v110-9600`, `v110-14400`, `v110-19200`, `v110-28800`, `v110-38400`, `v110-56000`, `clear-x75`, `clear-v120`, `v110-x75-9600`, `v110-v120-19200` |
| dmodem | libv90modem | 11 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `k56`, `x2`, `hst` |
| dmodem | v90modem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `k56`, `x2` |
| libv90modem | binmodem | 8 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92` |
| libv90modem | dmodem | 8 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92` |
| libv90modem | libv90modem | 8 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92` |
| libv90modem | v90modem | 8 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92` |
| v90modem | binmodem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| v90modem | dmodem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| v90modem | libv90modem | 10 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| v90modem | v90modem | 14 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56`, `x2-symm` |

The caller and answerer must request the same mode; auto client mode inherits
the server mode. This table is not a list of physical or standalone server
capabilities, and does not authorize arbitrary combinations of options.

## Advanced capabilities

| Feature | Scope |
| --- | --- |
| Explicit RAW/LAPM | D-Modem self-pairs in V.32bis, V.34 or applicable ISDN profiles |
| Explicit MNP and compression | D-Modem V.34 self-pair; compatible link and compression required |
| MNP10, ETC, V.92 training | Selected D-Modem self-pairs |
| CLEARMODE, V.110, X.75, V.120 | D-Modem self-pair |
| SRTP, RED and jitter | D-Modem V.34 or CLEARMODE self-pair with LAPM |
| V.150.1, V.152 and SRTP reference peers | Live SIP qualification |
| Leased lines, V.wb, V.52, voice, fax, services, synchronous PPP | Native simulation |
| BinModem PPP and proxy | Native simulation |

See [usage](usage.md) for profile restrictions, [qualification](qualification.md)
for native test scope and the [campaign record](history/v1.1.0-campaign.md)
for historical route-specific results. The historical 1.1.1 scope did not provide live PPP networking,
physical ISDN, RAS/MLPPP or interactive voice/fax services. The v2.0
native frontend and dedicated campaigns below extend that scope without
claiming physical interoperability.

## Version 2 additions (historical inventory progression)

The first frozen development expansion took the planner from 233 to 295 routes; subsequent additions below bring the final inventory to 327.
This is an integration inventory, not a compatibility certification.

| Modulation | Newly accepted direct routes |
| --- | --- |
| V.ARC, V.ARC/QAM, V.ARC/PCM | D-Modem self and both D-Modem/BinModem directions |
| V.32terbo | libv90modem self and both directions with D-Modem and BinModem |
| V.FC | libv90modem self and both directions with D-Modem |
| Symmetric x2 | D-Modem self, both digital roles |
| V.91 | v90modem self |
| V.23 duplex | libv90modem self: 1200/75 or 600/75, either forward direction |

V.23 self-pair profiles: `v23c` (answerer sends forward channel),
`v23-600`, `v23-reverse`, `v23-reverse-600`.
They use start-stop characters and automatic link policy. Half duplex (`v23-half`, `v23-half-600`) uses native RTS with one bounded
burst in each direction. `hst-xid` adds native HST origination. The library
`x2` and `k56` self-pairs use native digital test peers, not analogue
client qualification. These five additional routes await live evidence. See [campaign status](history/v2.0.0-baseline.md).

Stage 6B2 adds BinModem V.91 and 33 v90modem self-pair profiles:
CLEAR, 18 async V.110 rates, 12 synchronous V.110 rates, V.120 UI and
V.120 acknowledged mode. Use auto policy for these v90modem profiles;
D-Modem's existing explicit policies are unchanged. See qualification
and the [parity ledger](upstream-parity.md). Pending live evidence.

Stage 6B4b extends the accepted route inventory to 300, with v90modem
restricted CLEAR and V.120 at 56000 bit/s and V.120 Annex C compression
at 64000/56000 bit/s. All require auto policy and a direct self-pair;
compression is intrinsic to the named native V.120 profile.

Stage 6B4c adds the BinModem self-pair V.23 mode 1 and the reversed
1200/75 and 600/75 profiles (303 accepted routes). Both reported rates
and V.23 identity are required in each direction. Pending SIP evidence.

Stage 6B4e adds four libv90modem proprietary PCM self-pair profiles,
bringing the route inventory to 307. See qualification for commands,
strict negotiated rate/record criteria and private-table restrictions.

Stage 6B4g5b adds the D-Modem self-pair v34-aux profile (308 routes).
The native 200 bit/s auxiliary PRBS must be independently verified on
both ends; no arbitrary auxiliary payload interface is claimed.

Stage 6B5a adds twelve mixed library legacy routes (V.22 1200 and exact
V.32, with each of the other three backends in both directions) and five
library self-pair V.32-family rate ceiling profiles (`v32bis-4800`, `v32bis-7200`, `v32bis-9600`, `v32bis-12000`, `v32bis-14400`).
325 accepted routes. The V.22/V.32 selection depends on the other modem;
no legacy library self-pair is advertised. Exact library carrier and
bilateral self-pair rates are required. Pending live qualification.

Stage 6B5b adds V.120 UI-only XID verification at 64000 and 56000 bit/s
(327 accepted routes). A complete capture with independent positive
XID wire evidence is required. Two additional dedicated scripted PPP
protocol transcript campaigns run over the existing native PPP framing.

### Additional dedicated v2.0 campaigns (not counted as routes)

- `./lab bbs`: terminal and ZMODEM; V.32bis passed, V.34 requalification pending.
- `./lab ppp-clear`: native CHAP/PAP at 64/56 kbit/s, 4/4 passed at f476600.
- `./lab native-frontends`: native executable build/invocation; later [CI 48859802886](https://github.com/redddcyclone/ModemLab/actions/runs/48859802886) passed after the earlier build/help failure.
- `./lab x2-host`: Python and Go staging, both read-only fixtures passed.
- `./lab v80`: native synchronous DTE and recovery profiles, 13/13 passed at 4ba11d9.
- `./lab line fax-at`: 24 native fax DTE fixtures, pending CI.
- `--library-option`, `--bin-mnp-class`, `--compression`: additional scoped native controls; consult qualification before selecting combinations.

For synchronous V.110, use `./lab v90-clear sync-all` or `./lab v90-clear v110-sync-RATE`. The native continuous stream includes 0xff idle; the dedicated fixture distinguishes framed data from idle without filtering payload. Generic raw echo remains a separate observation. Pending CI.

Confirmed: BinModem explicit link 35/35 (CI 48858522025); V.80 SIP
13/13 (CI 48859468680). Pending and historical notes above must be
interpreted at their recorded revisions.

For current CI status and native controls that are not dedicated operational
interfaces, see [release status](release-status.md). Historical pending
notes in this progression are superseded only by a matching recorded result.
