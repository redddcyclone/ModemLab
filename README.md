# ModemLab

An automated dial-up modem interoperability and benchmarking
laboratory for physical serial modems and software modems
over SIP/G.711.

## Goals

- Keep upstream modem implementations unmodified.
- Provide reproducible interoperability tests.
- Support local and remote serial interfaces.
- Automate call setup, diagnostics and teardown.
- Verify bidirectional data transfers.
- Produce compressed diagnostic bundles.
- Support configurable hardware and SIP environments.

## Software modem implementations

- cryan209/v90modem
- georgica/libv90modem
- D-Modem/D-Modem
- CasualArclamp/BinModem

Each implementation is included as a Git submodule and
remains subject to its own upstream license.

## Getting started

    git clone --recurse-submodules REPOSITORY_URL
    cd modemlab
    cp config/lab.example.toml config/lab.local.toml
    ./lab status
    ./lab inventory
    ./lab build all

Local configuration, recordings, logs and diagnostic
bundles are excluded from version control.

## Development status

Initial infrastructure. Serial integration, automated calls,
roundtrip testing and PPP are not yet implemented.

