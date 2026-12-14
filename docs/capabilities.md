# Capabilities and accepted routes

[Home](../README.md) | [Usage](usage.md) | [Experiments](experiments/README.md) | [Operational upstream parity](upstream-parity.md)

The planner accepts 327 direct software routes across 16 ordered backend
pairs. Native console, hardware, stream, PBX and offline interfaces are
additional operational entry points; their availability is not counted
in this route matrix. The live planner inventory is `./lab capabilities`. The table lists accepted requests, not guaranteed connections.

## Direct software routes

| Caller | Answerer | Routes | Accepted mode names |
| --- | --- | ---: | --- |
| binmodem | binmodem | 30 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `v26ter`, `v26bis`, `b202`, `v23s`, `v26`, `v26-altb`, `v33`, `hst`, `hst96`, `varc`, `varc-qam`, `varc-pcm`, `v34`, `v90`, `v92`, `x2`, `k56`, `v91`, `v23-600`, `v23-reverse`, `v23-reverse-600` |
| binmodem | dmodem | 20 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `v26ter`, `v26bis`, `hst`, `v34`, `v90`, `v92`, `x2`, `k56`, `varc`, `varc-qam`, `varc-pcm` |
| binmodem | libv90modem | 14 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `hst`, `v90`, `v92`, `x2`, `k56`, `v32terbo`, `v22-1200`, `v32` |
| binmodem | v90modem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| dmodem | binmodem | 20 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `v26ter`, `v26bis`, `hst`, `v34`, `v90`, `v92`, `k56`, `x2`, `varc`, `varc-qam`, `varc-pcm` |
| dmodem | dmodem | 48 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v32terbo`, `zyx`, `vcvm`, `v61`, `v70`, `v26ter`, `v26bis`, `hst`, `v34`, `v90`, `v92`, `k56`, `x2`, `v91`, `clear`, `vfc`, `pep`, `v29-fastpos`, `v22-fast`, `v22bis-fast`, `b212-fast`, `v110-300`, `v110-1200`, `v110-2400`, `v110-4800`, `v110-9600`, `v110-14400`, `v110-19200`, `v110-28800`, `v110-38400`, `v110-56000`, `clear-x75`, `clear-v120`, `v110-x75-9600`, `v110-v120-19200`, `varc`, `varc-qam`, `varc-pcm`, `x2-symm`, `v34-aux` |
| dmodem | libv90modem | 15 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `k56`, `x2`, `hst`, `v32terbo`, `vfc`, `v22-1200`, `v32` |
| dmodem | v90modem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `k56`, `x2` |
| libv90modem | binmodem | 11 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `v32terbo`, `v22-1200`, `v32` |
| libv90modem | dmodem | 12 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `v32terbo`, `vfc`, `v22-1200`, `v32` |
| libv90modem | libv90modem | 28 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `v32terbo`, `vfc`, `v23c`, `v23-600`, `v23-reverse`, `v23-reverse-600`, `hst-xid`, `v23-half`, `v23-half-600`, `x2`, `k56`, `x2-31200`, `k56-real`, `k56-v2`, `k56-60k`, `v32bis-4800`, `v32bis-7200`, `v32bis-9600`, `v32bis-12000`, `v32bis-14400` |
| libv90modem | v90modem | 10 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `v22-1200`, `v32` |
| v90modem | binmodem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| v90modem | dmodem | 13 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56` |
| v90modem | libv90modem | 12 | `v21`, `b103`, `b212`, `v22bis`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56`, `v22-1200`, `v32` |
| v90modem | v90modem | 55 | `v21`, `b103`, `b212`, `v23c`, `v22bis`, `v22-1200`, `v32`, `v32bis`, `v34`, `v90`, `v92`, `x2`, `k56`, `x2-symm`, `v91`, `clear`, `v120`, `v120-ack`, `v120-verify`, `v120-verify-56`, `clear-56`, `v120-56`, `v120-ack-56`, `v120-v42bis`, `v120-v42bis-56`, `v110-75`, `v110-110`, `v110-150`, `v110-200`, `v110-300`, `v110-600`, `v110-1200`, `v110-2400`, `v110-3600`, `v110-4800`, `v110-7200`, `v110-9600`, `v110-12000`, `v110-14400`, `v110-19200`, `v110-24000`, `v110-28800`, `v110-38400`, `v110-sync-600`, `v110-sync-1200`, `v110-sync-2400`, `v110-sync-4800`, `v110-sync-7200`, `v110-sync-9600`, `v110-sync-12000`, `v110-sync-14400`, `v110-sync-19200`, `v110-sync-24000`, `v110-sync-28800`, `v110-sync-38400` |

Matching requested modes are required; auto client mode inherits the
server mode. Fallback may still occur. This inventory is not a list of
physical modem or standalone answerer capabilities. Native synchronous
V.110 routes are exercised using the dedicated framed DTE fixture.

## Beyond the route matrix

The [operational inventory](upstream-parity.md) covers native consoles,
hardware, PBX, services, stream processing and diagnostics. These interfaces
are not counted in the automated software route matrix. See [usage](usage.md)
for practical commands and [historical results](experiments/results.md) for
the separate recorded census.
