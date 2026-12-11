# Quick start and current capabilities

[Back to ModemLab](../README.md) | [Operational manual](usage.md) | [Capabilities](capabilities.md)

Install and configure the pinned backends using [installation](installation.md).
The laboratory does not guarantee every combination of mode and backend.

```sh
./lab status
./lab provenance
./lab capabilities
./lab run dmodem dmodem --mode v34 --error-control lapm --size 64K
./lab run courier dmodem --mode v90 --size 64K
```

`capabilities` emits JSON for accepted software routes, not their success
rates. Consult [compatibility](compatibility.md) for recorded results;
requested and negotiated modulations can differ.

`provenance` reports the binary hash, source pin and build receipt for the
four main upstream builds. A successful `./lab build` records a receipt
under `build/receipts/`; an existing binary without a receipt is unrecorded,
not automatically invalid. A receipt records a local build invocation,
not a clean-room reproducible build or proof that incremental objects were
rebuilt. The BinModem echo adapter retains its separate identity check.

## Qualification

```sh
./lab batch --suite
./lab protocol all
./lab line all
./lab network all
```

Line qualification is offline by default. If GoogleTest is unavailable,
use `./lab line all --allow-fetch` to explicitly allow the upstream CMake
fetch in its isolated build directory.

The checkpoint covers infrastructure and backend startup. The native
line and network tests are simulations, and the protocol runner uses
live reference peers. See the [qualification guide](qualification.md) for prerequisites,
timeouts and limitations. BinModem has a documented failing proxy unit
case; the network suite intentionally does not hide it.

Read [security](security.md) before sharing diagnostic archives.

## Version 2 campaign examples

```sh
./lab run binmodem binmodem --mode v34 --error-control lapm --compression v44 --size 4K
./lab ppp-clear all
./lab v80 all --mode v34
./lab v90-clear sync-all
./lab native-frontends list
```

The last four are dedicated native qualification or discovery commands,
not generic binary benchmarks. Consult [usage](usage.md) for operational
options and [release status](release-status.md) for actual CI evidence.
