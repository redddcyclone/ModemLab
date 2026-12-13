# Compatibility and validation

The [final census](https://github.com/redddcyclone/ModemLab/actions/runs/48872346071) completed all 327 routes at `5708213`. All four shards passed the execution/evidence gate. This is **286 routes with verified payload or dedicated positive framing evidence, including 61 strict passes**, not 327 successful modem connections. The 41 negative outcomes remain visible. The V.26bis BinModem-to-D-Modem natural-finalization fix was exercised in this run: the call remains a qualification failure but its complete native evidence was preserved.

[Back to ModemLab](../README.md)

These results summarize the initial physical validation campaign and
later software qualification.

They describe specific upstream revisions, modem firmware
and laboratory conditions, not universal compatibility.

## Historical reference upstream revisions (v1.0/1.1)

These pins apply to the historical physical measurements below, not the
December 2026 campaign. Its four reference revisions are listed in [historical results](release-status.md). Use `git submodule status` or `./lab provenance` for current revisions.

| Backend | Revision |
| --- | --- |
| v90modem | 17a0aa5b89993a165d5c558e7ac1c7f522f0215f |
| libv90modem | 503a124890d3efd1ca1a560d37865023a7c30693 |
| D-Modem | 9668cd7be3fe51287ef7c4fc2b7e4a10fe408a12 |
| BinModem | e7ece07b4585498f2a2a41adf29e12cc08b7166b |

Upstream source trees remained unmodified.

## Physical hardware

| Modem | Profile |
| --- | --- |
| USRobotics Courier 3453C | usr-courier |
| USRobotics Sportster 5686E | usr-sportster |
| Agere/Lucent TRENDnet TFM-560X | agere |

The reference Courier and Sportster used firmware 5.4.79.

Physical DTR and DCD operation was validated using appropriate
RS-232 interfaces.

The reference telephone path used an ATA, Asterisk and
G.711 mu-law. Windows serial access used managed RFC2217 bridges.

## Basic interoperability

Three 64 KiB calls per combination were performed using
automatic error-control negotiation and requested V.90 mode.

The Courier/libv90modem entry includes its successful retest
after correction of remote-cleardown handling.

| Backend | Courier | Sportster | Agere |
| --- | ---: | ---: | ---: |
| D-Modem | 3/3 | 3/3 | 3/3 |
| libv90modem | 3/3 | 3/3 | 3/3 |
| v90modem | 3/3 | 3/3 | 0/3 |
| BinModem | 3/3 | 2/3 | 0/3 |

Successful connections with the first three backends used V.90.

Successful BinModem calls used V.34 fallback and showed less
consistent performance.

The Agere/v90modem combination failed during training in the
pinned revision. Explicit client V.90 did not resolve it.

Earlier experimental revisions had established connections
with that modem. A specific regression commit was not identified.

## Explicit error-control validation

Representative tests used the Courier.

| Backend | LAPM | RAW |
| --- | --- | --- |
| D-Modem | 2/2 passed | Negotiated; unexpected trailing bytes |
| libv90modem | 2/2 passed | Unsupported |
| v90modem | 1/2 passed | Negotiated; payload corruption |
| BinModem | Payload verified; teardown mismatch | Negotiated; corruption |

BinModem explicit-policy tests requested V.34.

RAW negotiation alone is not classified as a successful
binary benchmark.

BinModem may report error control as off during disconnection.
This can produce a teardown policy mismatch despite verified
payload.

The adapter retains strict verification because the same
status can also indicate a genuinely unavailable link.

## Endurance

Three 4 MiB bidirectional echo benchmarks passed using the
Courier and explicit LAPM.

| Backend | Useful throughput per direction | Result |
| --- | ---: | --- |
| D-Modem | 28.81 kbit/s | Passed |
| libv90modem | 24.12 kbit/s | Passed |
| v90modem | 24.12 kbit/s | Passed |
| BinModem | Not tested | Not tested |

Each successful benchmark verified 4,194,304 bytes in each
direction, matching SHA-256 hashes and confirmed teardown.

Frame errors and retransmissions occurred during long calls,
without payload corruption delivered to the benchmark client.

These observations are not guaranteed throughput figures.

## Software validation

The development campaign covered:

- Host and dependency preparation.
- Asterisk configuration and lifecycle.
- Direct software-to-software SIP interoperability.
- Serial transport and Windows bridge management.
- Binary integrity and error-control policies.
- AT profiles, diagnostics and repetition.
- Process supervision, interruption and archive handling.
- Optional packet capture.

Serial cleanup failure handling was regression-tested under
Linux and native Windows Python.

Software smoke tests do not replace physical interoperability
tests.

## Limitations

- Backend integration does not guarantee every modulation.
- Requested and negotiated modes may differ.
- RAW can expose data corruption and unsolicited bytes.
- Explicit Agere RAW/LAPM and endurance remain untested.
- Online Agere diagnostics remain provisional.
- General OS-routed PPP networking remains outside the operational scope;
  version 2 adds bounded native PPP sessions over direct SIP.

## Version 1.1 development qualification

| Capability | Scope |
| --- | --- |
| Four software backends | Direct SIP calls across all 16 ordered backend pairs; not all mode combinations pass |
| Conventional and proprietary modulation | Historical matrix: 182 qualified routes of 219 |
| Compression, MNP10, ETC, V.92 training | Selected operational software-call profiles |
| CLEARMODE, V.110, X.75, V.120 | Selected operational D-Modem direct-call profiles |
| SRTP, RFC 2198, jitter | Selected D-Modem V.34 and CLEARMODE direct calls |
| V.150.1, V.152, SRTP | Live SIP reference-peer qualification |
| Leased lines, V.wb, V.52, voice, fax, services, synchronous PPP | Native simulation, 211 passing tests |
| BinModem PPP and proxy | Native simulation, 174/175 passing tests |

The conventional matrix is a historical campaign result, not the
count of every current CLI profile or a new physical qualification.
V.92 MOH negotiation passed in the selected scenarios, but only one
of four recovered data transfer in the recorded campaign.
The BinModem proxy waiting-connection unit test failed twice;
all 15 proxy integration tests passed. The failure remains enabled.
See the [campaign record](history/v1.1.0-campaign.md) for individual
results, [capabilities](capabilities.md) for accepted routes, and
[qualification](qualification.md) for test commands and scope.
No physical wideband, live PPP or interactive fax/voice qualification
is implied by native tests.

## Version 1.1.1 maintenance validation

The checkpoint passed 30/30 commands, six native BinModem PPP/HTTP call
tests, synchronous PPP, and direct V.92 QC and V.34 SRTP calls with 16 KiB
verified in each direction. Infrastructure CI passed on Linux and Windows.
This does not rerun the historical matrix or physical qualification.

## Version 2 qualification

Version 2.0.0 accepts 327 direct routes across 16 ordered backend pairs.
Confirmed revision-specific evidence includes 35/35 BinModem link cases,
13/13 V.80 cases, 4/4 digital native PPP sessions and two read-only x2
host fixtures. The full route census and other campaigns have separate
status; do not treat the route count as successful calls. See
[historical results](release-status.md) for exact runs, pins, final census evidence
and limitations. The earlier physical measurements are not requalified
at the v2 pins by these software tests.

## Troubleshooting

If one telephone path works and another fails, compare ATA
configuration before assuming a modem or cable is defective.

Check codec selection, transcoding, echo cancellation, adaptive
echo cancellation, echo suppression, silence suppression,
jitter buffering and fax/modem passthrough.

In the reference laboratory, correcting inconsistent ATA audio
processing resolved extensive Courier training failures.

For USRobotics modems, ensure DIP switches do not force DTR
or DCD permanently active.

Consult the manual for the exact physical modem model.
