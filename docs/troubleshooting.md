# Troubleshooting

[Home](../README.md) | [Installation](installation.md) | [Usage](usage.md)

## Host and builds

Use `./lab config check`, `./lab doctor`, `./lab status` and
`./lab deps check all`. Check configured repository paths and pins.
Inspect `./lab provenance` for stale or unrecorded builds; missing
receipts alone do not establish a broken binary.

## Serial and physical initialization

Use `./lab profile MODEM`, `./lab serial list` and `./lab serial probe MODEM`.
Check port mapping, baud rate, hardware flow control, DTR/DCD and serial
ownership. For Windows/WSL consult the [serial guide](../windows/README.md)
and `./lab serial lease-test`. Verify the model-specific reset and AT
initialization, and USRobotics DIP switch settings. For ATAs requiring
a dial terminator, set testing.dial_suffix (for example "#"); explicit
dial values are used verbatim.

## SIP, training and fallback

Compare ATA configuration before suspecting hardware. Check codec
selection, transcoding, echo cancellation/suppression, silence
suppression, jitter and fax/modem passthrough. Direct software calls
bypass the physical path and Asterisk. Review the native logs of both
endpoints for actual negotiated modulation, not only the requested mode.

## Data and teardown

CONNECT alone is not a pass. Inspect bytes, SHA-256, link evidence and
each endpoint result. RAW can expose unexpected bytes or corruption.
Resolve unconfirmed carrier loss or forced cleanup before redialing.
Post-call diagnostics can describe a previous connection after failed
training. Capture and optional diagnostics have independent status.

## Qualification

For missing GoogleTest, provide a local package or explicitly use
`./lab line all --allow-fetch`. Network tests require locked offline
Cargo test dependencies. Select a named profile or line target and
adjust timeout for slow builds. Known proxy failures remain failures;
see [qualification](qualification.md).

## Artifacts

Review plans, results, console logs and nested archives. Captures on
the any interface may contain duplicate observations. SDES signaling
can expose media keys. See [security](security.md) before sharing.

## Version 2 native profiles

For a failed direct call, inspect the exact requested route in
`./lab capabilities`, the negotiated caller/answerer banners, native
control readback, SHA-256 and cleanup. A correct payload at a fallback
rate is not proof of the requested modulation. For continuous synchronous
V.110 use `./lab v90-clear sync-all` rather than generic raw echo.
If a native fixture fails, preserve its bundle and report the exact
upstream pins and CLI command. Distinguish infrastructure/evidence
failure from a modem negotiation failure; neither is a positive result.
See [release status](release-status.md) and [qualification](qualification.md).
Do not weaken the evidence checks or edit an upstream solely to obtain
a green workflow.
