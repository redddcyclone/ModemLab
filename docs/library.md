# libv90modem controls

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

These options configure the public native library API. For ordinary automated calls use `lab run` or `lab server`; for live commands use a second terminal.

## libv90modem explicit RAW and MNP answering

```sh
./lab run libv90modem libv90modem --mode v22bis --error-control raw
./lab server libv90modem v32bis --error-control raw
./lab server libv90modem v22bis --error-control mnp
```

RAW uses native V.14 8N1, with V.8 disabled on the legacy answerer.
It is selectable for V.21, Bell 103/212A, V.22/V.22bis, V.32/V.32bis
and constant/reversed V.23 profiles. Explicit RAW on modes requiring
V.8/QC is excluded; auto/HST/half-duplex paths are unchanged. Configure
a manual caller for matching RAW operation. MNP uses native answering
LR detection, without async fallback; only actual MNP satisfies the
requested policy. V.22, V.22bis, V.32, V.32bis and V.34 are selectable.
Generic native MNP cannot originate; HST XID is a separate existing
path. No MNP compression setting is claimed. Negotiation and transfer
success remain experimental outcomes.

## Live libv90modem link controls (Linux/WSL)

While a native libv90modem call is active, use another terminal:

```sh
./lab library-control list
./lab library-control PID status
./lab library-control PID break inseq 10
./lab library-control PID break expedited 10
./lab library-control PID retrain
./lab library-control PID renegotiate
```

Replace PID with an active bridge PID, also printed in the native call log.
The control channel is a same-UID local Linux socket, separate from DATA and
G.711. Commands execute at audio block boundaries; native return codes are
reported immediately. OK means the library accepted the request, not that a
peer completed it. Received breaks are logged at the native read boundary,
not injected as bytes. Destructive breaks may discard queued data; use
`break destructive LENGTH` only when intended. `abort` aborts the EC endpoint
and terminates the bridge without orderly release; a failed call is expected.

`gap FIRST_SAMPLE COUNT`, `slip DELTA AT_SAMPLE` and
`hint APPROX_DELTA AT_SAMPLE` submit actual host observations to the native
line APIs. Sample positions are the bridge's 8 kHz sample count (see status);
these commands do not insert/drop audio or fabricate a network impairment.
The native API determines whether reports are applicable. An approximate
zero hint denotes unknown displacement. The bridge also reports its real
LAPM/MNP counters to native decision diagnostics during calls.


## Public libv90modem DSP configuration

```sh
./lab run courier libv90modem --mode v92 --library-answer max_up_bps=48000 --library-answer max_down_bps=45333
./lab run manual libv90modem --mode v90 --library-answer max_tx_code=23 --library-answer tx_level=2500
./lab server libv90modem v92 --library-answer qc_level_db10=-120
./lab run libv90modem libv90modem --mode v34 --library-caller send_ci=1 --library-answer echo_delay=-1
```

Use `--library-answer FIELD=VALUE` and, for a libv90modem software caller,
`--library-caller FIELD=VALUE`. The following public configuration fields
are exposed; omission preserves the adapter's mode-specific defaults.

| Field | Values / applicability |
| --- | --- |
| tx_level | 0..16384, native RMS units outside PCM modes |
| max_tx_code | 0..31, V.90/V.92 answerer downstream power code |
| max_down_bps | 0..60000, native transmit ceiling (0 = no ceiling) |
| max_up_bps | 0..60000, native receive ceiling (0 = no ceiling) |
| echo_delay | -1 (native measurement) or 0..4000 samples |
| send_ci | 0/1, software caller only |
| k56_shift | 0..23 symbols, K56flex answerer |
| qc_level_db10 | 0 or -95/-120/-150/-180, V.92 answerer |

The native max_down/max_up fields describe transmit/receive from the local
library role; their real-world direction reverses on a software caller.
Actual applicability and clipping are defined by the upstream, not guaranteed
by the CLI. Native configuration is recorded in the bridge log. The G.711
adapter does not claim to bypass quantization.


## Fine-grained native libv90modem error-control configuration

The existing repeatable `--library-answer FIELD=VALUE` and
`--library-caller FIELD=VALUE` switches also accept the public EC fields.
For example:

```sh
./lab run libv90modem libv90modem --mode v34 --error-control lapm \\
  --library-answer lapm_k_rx=16 --library-caller lapm_k_tx=16 \\
  --library-answer lapm_fcs32=0 --library-caller lapm_fcs32=0
./lab server libv90modem v32bis --error-control mnp \\
  --library-answer mnp_framing=2 --library-answer mnp_k=4
./lab server libv90modem v34 --library-answer mnp_enable=1
```

All values are integers, with flags 0/1. Defaults remain native. The full
list (names correspond to the native structure, flattened with underscores):

| Field | Range |
| --- | --- |
| `ec_detect` | 0..1 |
| `ec_fallback` | 0..1 |
| `ec_t400_ms` | 0..2147483647 |
| `ec_establish_ms` | 0..2147483647 |
| `ec_comp_policy` | 0..2 |
| `lapm_use_xid` | 0..1 |
| `lapm_k_tx` | 1..32 |
| `lapm_k_rx` | 1..127 |
| `lapm_n401_tx` | 1..256 |
| `lapm_n401_rx` | 1..256 |
| `lapm_fcs32` | 0..1 |
| `lapm_v42bis_tx` | 0..1 |
| `lapm_v42bis_rx` | 0..1 |
| `lapm_v42bis_p1` | 512..2048 |
| `lapm_v42bis_p2` | 6..250 |
| `lapm_v44_tx` | 0..1 |
| `lapm_v44_rx` | 0..1 |
| `lapm_v44_p1_tx` | 256..2048 |
| `lapm_v44_p1_rx` | 256..2048 |
| `lapm_v44_p2_tx` | 32..255 |
| `lapm_v44_p2_rx` | 32..255 |
| `lapm_v44_p3_tx` | 512..8192 |
| `lapm_v44_p3_rx` | 512..8192 |
| `lapm_t401_ms` | 1..2147483647 |
| `lapm_t403_ms` | 0..2147483647 |
| `lapm_n400` | 1..2147483647 |
| `mnp_enable` | 0..1 |
| `mnp_k` | 1..8 |
| `mnp_n401` | 1..256 |
| `mnp_opt` | 0..3 |
| `mnp_framing` | 2..3 |
| `mnp_t401_min_ms` | 500..60000 |
| `mnp_n400` | 1..255 |

MNP enable is available on conventional MNP answerers in automatic policy;
explicit MNP already enables it. The HST path retains its own link policy.
RAW has no EC endpoint controls. Fallback cannot override a required
protocol; detection cannot override MNP/HST or V.92 Quick Connect.
Directional compression flags require automatic compression selection.
`ec_comp_policy` is the native encoder policy (0 automatic, 1 always,
2 never); it does not force a peer's compression negotiation. XID initiation
is caller-only, establishment timeout answerer-only. The native library
validates remaining parameter combinations. Values are reapplied at carrier
connection rather than lost when the EC endpoint is reset. The existing
`--library-option decision-events` also drains native decision records into
call logs (including shadow decisions, which are not actual actions).


## Library options on mixed software pairs

```sh
./lab run binmodem libv90modem --mode v92 --library-option no-qc
./lab run libv90modem dmodem --mode v90 --library-option click-reneg
```

The option is delivered only to a libv90modem endpoint; a caller-only or
answerer-only setting requires that role. Self-pair behavior is unchanged.
Configuration/carrier evidence is collected from the actual library
endpoint(s), not from a different implementation's logs. Native acceptance
is not proof that the far modem negotiated the requested behavior.

For BinModem's native switched-carrier V.23 mode 1 (600 bit/s), use the


## Native library live diagnostics and startup spectrum

```sh
./lab library-control list
./lab library-control PID diagnostics
./lab library-control PID phase2
./lab server libv90modem v90 --library-answer startup_spectrum=1
./lab run libv90modem libv90modem --mode v34 \\
  --library-answer startup_spectrum=1 --library-caller startup_spectrum=1
```

Diagnostics use the public aggregate status getter: native rates, symbol
rates, SNR in tenths of dB, MP SNR, delay in samples, restarts, V.8 menus
and echo estimates. Negative unavailable values are not zero measurements.
Phase 2 is the native answering V.90/V.92 report, unavailable in other
roles/modes and during a new Phase 2. Its projections are the INFO1d rates
in units of 2400 bit/s, in symbol-rate order 2400/2743/2800/3000/3200/3429.
The final native reports are also written to the normal bridge log.

Startup spectrum is optional. The native library captures only pre-DATA
levels, up to 20 seconds, in 64 bands and 20 ms slices; it freezes on DATA
or end. The bridge saves RX/TX V9SP files in the endpoint bundle when
frozen or on normal exit, including a partial capture if the call fails.
An abrupt process kill before save may lose the capture. Export a file:

```sh
./lab library-control spectrum ./server-rx.v9sp
./lab library-control spectrum ./server-rx.v9sp --csv > ./server-rx.csv
```

The CSV reports native dBm0 levels (0.5 dB steps, floor -100 dBm0) and
slice end times in ms. It is not a new FFT or an audio reconstruction.
The spectrum option has no bearing on negotiation or transfer grading.

## Native libv90modem audio stream endpoint

`lab library-stream` exposes the bridge directly to a host application,
without SIP/RTP, sound-card selection or an internally generated test signal.
The host supplies the audio clock and consumes one output block per input.
The sample rate is 8000 Hz, blocks are 80 samples (10 ms), headerless binary.
All status and compiler output go to stderr; stdin/stdout carry audio only.

| Format | stdin (RX) | stdout (TX) | Native processing |
| --- | --- | --- | --- |
| g711 | 80 codewords | 80 codewords | process_g711 (existing V.90/V.92 caller decodes into lin_rx) |
| lin-rx | 160 bytes s16le | 80 codewords | process_lin_rx |
| linear | 160 bytes s16le | 160 bytes s16le | process_linear |

For example, with an existing linear RX capture and an echo answerer:

```sh
./lab library-stream answerer v34 --format linear --echo < rx.s16le > tx.s16le
./lab library-stream answerer v92 --format lin-rx --rx-unquantized --echo < rx.s16le > tx.ulaw
```

An external live host should connect stdin/stdout bidirectionally and provide
an already connected Unix DATA stream using --data-fd or listen on a Unix
socket for --data-socket. The modem initiates no telephone call itself.
--echo is available for the answerer only. DATA and audio are separate;
there are no AT commands on either. Use library-control for live requests.
The stream stops at EOF, a native call end or an error; a partial audio
block is rejected rather than silently padded. Output is not a replay
alignment or a claim of a successful handshake.

--rx-unquantized tells the answerer that linear input did not pass through
G.711 quantization, affecting native V.92 upstream design. Do not use it
on decoded G.711. The PCM server's downstream codewords must reach the
line unchanged; linear TX is not an assurance of an octet-exact path.
The upstream proprietary x2/K56 digital test caller requires codewords;
it is not an analogue receiver. V.90/V.92 analogue callers should receive
actual linear audio rather than a G.711-quantized stream. Existing SIP
adapters keep their original defaults and framing. --tuning, --library-option,
--error-control and --spectrum-dir expose the same native settings on this
external stream, without automatically creating a SIP capture or grading it.
