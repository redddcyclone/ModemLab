# ModemLab

An automated dial-up modem interoperability and benchmarking
laboratory for physical serial modems and software modems over SIP/G.711.

## Features

- Automated physical-to-software and direct software-to-software modem calls.
- Explicit compression, selected cellular and V.92 training profiles.
- Selected digital bearer profiles and SIP media options.
- Native protocol, line simulation and network qualification runners.
- Four independently maintained software modem backends.
- Reproducible binary roundtrips with SHA-256 verification.
- Configurable modulation, error control, transfer size and rate.
- Automatic call repetition and safe teardown.
- Manual operation with external modem clients.
- Native serial and RFC 2217 support.
- Managed Windows serial bridges for WSL.
- Manufacturer-specific AT profiles and diagnostics.
- Live DSP logs, audio recordings and optional packet captures.
- Verified compressed diagnostic archives.
- Optional native and containerized Asterisk provisioning.

## Architecture

    ModemLab client
          |
    Serial / RFC2217
          |
    Physical modem
          |
    Analog telephone line
          |
       ATA / FXS
          |
     SIP / G.711
          |
       Asterisk
          |
     SIP / G.711
          |
    Software modem
          |
    ModemLab echo adapter

ModemLab orchestrates the call, verifies the returned binary payload
and collects diagnostics from both endpoints.

Direct software calls also connect two local software backends over SIP,
without a physical modem, ATA or Asterisk.

Upstream modem implementations remain unmodified.

## Supported backends

| Backend | Upstream |
| --- | --- |
| v90modem | [cryan209/v90modem](https://github.com/cryan209/v90modem) |
| libv90modem | [v9x-labs/libv90modem](https://github.com/v9x-labs/libv90modem) |
| dmodem | [D-Modem/D-Modem](https://github.com/D-Modem/D-Modem) |
| binmodem | [CasualArclamp/BinModem](https://github.com/CasualArclamp/BinModem) |

Each backend is included as a pinned Git submodule.

Backend support does not guarantee interoperability with every
physical modem, firmware, modulation or error-control policy.

The `dev/v2.0.0` branch has 327 accepted direct software routes and
additional dedicated native campaigns. Accepted routes are not a pass
count. See the [frozen parity ledger](docs/upstream-parity.md) and
[qualification guide](docs/qualification.md) for observed results and
remaining limitations. This development branch is not a release.

## Quick start

Linux or WSL and Python 3.9 or newer are required.

    git clone --recurse-submodules https://github.com/redddcyclone/ModemLab.git
    cd ModemLab
    ./lab setup
    ./lab deps check all
    ./lab deps install all
    ./lab build all

Dependency installation is explicit and may require administrative
privileges. Normal modem calls do not invoke sudo.

Edit config/lab.local.toml to match your serial devices, SIP
environment and modem profiles.

    ./lab config check
    ./lab doctor
    ./lab status

See the installation guide for complete hardware and SIP setup.

## Benchmarks

Run a physical-to-software modem call:

    ./lab run courier dmodem --mode v90 --size 64K

Run a direct software call:

    ./lab run dmodem dmodem --mode v34 --error-control lapm --size 64K

Run three independent calls:

    ./lab run courier dmodem --mode v90 --size 64K --repeat 3

Run a 4 MiB endurance benchmark:

    ./lab run courier dmodem --mode v90 --error-control lapm --size 4M

Start a server for an external modem:

    ./lab run manual libv90modem --mode v90

Replace courier with the appropriate locally configured modem name.

## Diagnostic artifacts

Calls produce compressed diagnostic archives under artifacts/.

Depending on the backend and configuration, these include:

- Requested call parameters and upstream revision.
- Client and server results.
- Transfer counters and SHA-256 hashes.
- Native modem logs and AT transcripts.
- Post-call diagnostics.
- Audio recordings and SIP/RTP packet captures.
- Serial bridge and process cleanup information.

Archives are verified before their source directories are removed.
Failed calls also produce diagnostic artifacts when cleanup permits.

Packet capture is optional and does not determine modem call success.

Review diagnostic archives before sharing them.

## Validation

Run the general software checkpoint:

    ./lab batch --name checkpoint --suite

The checkpoint includes bridge and qualification-runner selftests.
For independent upstream qualification, use:

    ./lab protocol all
    ./lab line all
    ./lab network all

The network suite has one documented upstream proxy test failure.
See the [compatibility report](docs/compatibility.md) for scope and limitations.

The checkpoint includes strict packet capture validation.

Managed Windows installations can additionally run:

    ./lab serial lease-test

Physical modems are not required for these software tests.

## Documentation

- [Installation and configuration](docs/installation.md)
- [Quick start and current capabilities](docs/quickstart.md)
- [Usage and benchmark workflows](docs/usage.md)
- [Accepted routes and capabilities](docs/capabilities.md)
- [Compatibility and validation results](docs/compatibility.md)
- [Native qualification](docs/qualification.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Historical campaign records](docs/history/v1.1.0-campaign.md)
- [Security and operational precautions](docs/security.md)
- [Windows serial access](windows/README.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## Scope

ModemLab focuses on interoperability, binary data transport,
benchmarking and diagnostic automation.

It does not implement modem DSP algorithms or attempt to repair
upstream implementations.

Native PPP and proxy simulation tests are available. Live PPP over
SIP, operating-system routing and interactive fax/voice services are
not provided by these qualification runners.

## License

The original independent infrastructure is licensed under the
[MIT License](LICENSE).

Separately licensed adapters and upstream projects retain their
respective licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).
