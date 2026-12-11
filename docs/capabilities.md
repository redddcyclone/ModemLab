# Capabilities and accepted routes

[Home](../README.md) | [Usage](usage.md) | [Compatibility](compatibility.md)

Inventory for ModemLab 1.1.1, derived from the planner's PAIR_MODES and
ISDN_PROFILES: 16 ordered backend pairs and 233 accepted mode routes.
The live inventory is available with `./lab capabilities`.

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
for historical route-specific results. Live PPP networking, physical ISDN,
RAS/MLPPP and interactive voice/fax services are not provided.

## v2.0 development additions

The frozen development pins expand the planner from 233 to 295 routes.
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
