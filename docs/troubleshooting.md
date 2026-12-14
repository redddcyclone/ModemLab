# Troubleshooting

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

Start by identifying whether the problem is in the host setup, the serial/telephone path, modem negotiation or DATA transfer.

| Symptom | What to check |
| --- | --- |
| Missing binary or build fails | `./lab deps check BACKEND`, build log under logs/build/, repository path, `./lab provenance` |
| Serial port cannot open | Device/COM mapping, permissions, another process holding it, RFC2217 listener |
| No dial tone or no answer | ATA registration, dial suffix, PBX context, extension and SIP listener port |
| SIP call but no carrier | Codec/transcoding, echo suppression, jitter, native mode and peer support |
| CONNECT at unexpected rate | Both native carrier reports; requested mode is not negotiated mode |
| CONNECT but corrupted data | RAW vs LAPM/MNP, flow control, link state, byte counts and SHA-256 |
| Capture missing | tcpdump and privileges; ordinary calls can continue without PCAP |
| Repeated calls stop | Confirm carrier loss and teardown before redialing |

```sh
./lab config check
./lab doctor
./lab status
./lab profile courier
./lab serial probe courier
```

For WSL see [Windows serial access](../windows/README.md). Use
`./lab serial lease-test` to inspect managed bridge behavior.

Compare direct software calls with the physical path to isolate ATA or
PBX issues. Examine actual negotiated modulation rather than the requested
one. Post-call modem diagnostics may refer to a previous successful call
after a failed handshake. Packet capture on any may include duplicate
packets from multiple interfaces.

A missing build receipt does not automatically mean a binary is broken.
If an upstream refuses an option or fails training, preserve the native log
rather than changing the lab to hide the result.

Before sharing a bundle, remove sensitive data and review
[security](security.md). Historical failures and fixture prerequisites are
in [experiments](experiments/README.md).
