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

## Headless BinModem

ModemLab builds the upstream `modem-sip` executable:

    cargo build --release -p modem --bin modem-sip

No graphical session or physical audio device is required
for SIP operation. The upstream build still requires the
development libraries used by its audio-related dependencies.

## Diagnostic archives

All diagnostic bundles must use the shared archive utility:

    runners/common/archive-bundle DIRECTORY

The utility validates the compressed archive against its
source files before removing the original directory.
If archiving or validation fails, the source files are retained.
Existing archives are never overwritten.

## Live modem logs

Normal server runs display native modem diagnostics in real
time while retaining the complete original logs in diagnostic
bundles.

To suppress live native logs:

    MODEMLAB_LIVE_LOG=0 ./lab server v90modem v90

To enable native logs explicitly during a smoke test:

    MODEMLAB_LIVE_LOG=1 ./lab server dmodem v90 --smoke

Software-to-software call self-tests suppress the answerer's
native live logs by default to keep the test output readable.
