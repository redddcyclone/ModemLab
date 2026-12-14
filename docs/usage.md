# Using ModemLab

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

Run commands from the repository root after [installation](installation.md). Use the relevant command's `--help` for the current options; the examples below are independent calls, not a list of options to combine indiscriminately.

## Choose how to call

| What you want | Command |
| --- | --- |
| Software to software | `./lab run dmodem dmodem --mode v34 --size 4K` |
| Physical to software | `./lab run courier dmodem --mode v90 --size 64K` |
| External caller | `./lab run manual libv90modem --mode v90` |
| Standalone answerer | `./lab server binmodem v90 --echo` |
| Standalone physical client | `./lab client courier dmodem --mode v90` |
| Interactive native AT | `./lab console dmodem --mode v34` |

The first command connects two local software engines directly, without
Asterisk. Physical and external calls need a working telephone/SIP route;
see [physical modem setup](physical-modems.md). Start a standalone answerer
before a standalone physical client. Manual mode does not open a serial
port or independently verify the external caller's data.

`--mode` requests a modulation, not a guarantee of its selection. Software
calls require matching requested modes from `./lab capabilities`.
Physical `--client-mode` can be set independently, subject to the modem's
AT profile. Fallback is possible.

## Call options

| Option | Meaning |
| --- | --- |
| `--mode`, `--client-mode` | Requested server and caller modulation |
| `--error-control` | auto, raw, lapm or mnp, where supported |
| `--size` | Bytes transferred and echoed |
| `--rate` | Offered payload bit rate (0 = unlimited) |
| `--window` | Maximum outstanding payload bytes |
| `--seed` | Deterministic test data seed |
| `--timeout`, `--idle-timeout` | Transfer and inactivity limits in seconds |
| `--handshake-timeout`, `--startup-timeout` | Connection and server startup limits |
| `--repeat`, `--delay` | Independent calls and delay between them |
| `--dial` | Override physical dial string |
| `--wait` | Manual server runtime |
| `--json` | Also print the detailed result JSON |

Size suffixes are binary: 64K = 65,536 bytes. Rate suffixes are decimal:
16K = 16,000 bit/s. The offered payload rate is not the negotiated carrier
rate. Advanced link, PCM and SIP settings are covered in
[call controls](call-controls.md).

## Repeat and measure

```sh
./lab run courier dmodem --mode v90 --repeat 3 --delay 10
./lab run courier dmodem --mode v90 --size 4M --window 4096 --timeout 3600 --idle-timeout 120
```

Each call echoes the same deterministic payload, with SHA-256 verification;
this is not two independent traffic streams. Repetition generates a series
bundle containing the individual call artifacts. Failed negotiation is an
ordinary experimental outcome. Uncertain teardown can stop further calls
to prevent redialing an active line. Use Ctrl+C to interrupt.

## Read the result

The terminal summary reports connection status, carrier, upstream/downstream
line rates from the caller's perspective when available, transferred bytes,
payload throughput, hangup and capture status. CONNECT alone does not prove
data integrity. A correct payload at a fallback rate does not prove the
requested modulation. Missing or conflicting rate reports remain explicit.

`artifacts/` holds verified .tgz archives, including failed calls when
cleanup permits. A bundle contains the full JSON result, native logs,
AT transcripts and supported audio/packet captures. Its name includes
the requested mode, not necessarily the negotiated one. The archive is
verified before its source directory is removed.

```sh
MODEMLAB_ARTIFACT_DIR="$HOME/modem-results" ./lab run courier dmodem
MODEMLAB_PCAP=0 ./lab run courier dmodem
MODEMLAB_LIVE_LOG=0 ./lab run courier dmodem
MODEMLAB_DMODEM_RAW_LOG=1 ./lab run courier dmodem
```

Capture is optional and failure to capture does not itself invalidate
ordinary calls. Review bundles for credentials, audio and other private
data before sharing; see [security](security.md).

## More operations

- [Physical modems and SIP](physical-modems.md): serial ports, profiles,
  diagnostics, ATA and Asterisk.
- [Advanced call controls](call-controls.md): compression, V.92,
  native AT/DSP/SIP overrides and digital bearers.
- [Interactive services](services.md): consoles, PPP, external DATA, fax and BBS.
- [Library controls](library.md): native libv90modem settings and audio streams.
- [Native tools](native-tools.md): original frontends and analyzers.
- [Experiments](experiments/README.md): optional repeatable campaigns.
