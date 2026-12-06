# Compatibility and validation

[Back to ModemLab](../README.md)

These results summarize the physical validation campaign
for the initial public release.

They describe specific upstream revisions, modem firmware
and laboratory conditions, not universal compatibility.

## Reference upstream revisions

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
- PPP is outside the initial release scope.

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
