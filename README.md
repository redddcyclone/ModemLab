# ModemLab

An automated dial-up modem interoperability and benchmarking
laboratory for physical serial modems and software modems over SIP/G.711.

## Features

- Automated physical-to-software and direct software-to-software modem calls.
- Explicit compression, selected cellular and V.92 training profiles.
- Digital bearer profiles: CLEARMODE, V.110, V.120, X.75 and selected SIP media options.
- Native fax document transfer, textphone, SMS, Contact ID, simultaneous voice/data, V.80, PPP, terminal and BBS qualification.
- Native frontend build/invocation and read-only x2 host staging.
- Native protocol, line simulation and network qualification runners.
- Four independently maintained software modem backends.
- Reproducible binary roundtrips with SHA-256 verification.
- Configurable modulation, error control, transfer size and rate.
- Automatic call repetition and safe teardown.
- Manual operation with external modem clients.
- Experimental Linux pppd dial-in service over all four answerer adapters (see [usage](docs/usage.md#real-dial-in-ppp-service)).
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

Each backend is included as a Git submodule. The main branch is the
current laboratory; there is no formal release or certification cycle.
Submodule commits identify the source revisions used in an experiment
and can be updated at any time.

ModemLab is a test instrument, not a modem certification suite. A failed
handshake, fallback, corrupted payload or upstream regression is a valid
experimental outcome. The lab must expose native controls, execute calls
and preserve accurate evidence; it does not guarantee modem interoperability.

Use [accepted routes](docs/capabilities.md), [usage](docs/usage.md) and
[upstream gaps](docs/upstream-parity.md) to find available controls.
[Historical experiment results](docs/release-status.md) describe only
the recorded revisions, not the current upstream heads.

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

## Updating

Update the laboratory and check out the recorded upstream commits:

    git pull --ff-only
    git submodule sync --recursive
    git submodule update --init --recursive
    ./lab build all

To experiment with the latest upstream revisions instead:

    git submodule update --remote -- D-Modem BinModem libv90modem v90modem
    git submodule update --init --recursive
    git diff --submodule=log
    ./lab build all
    ./lab provenance

To publish changed submodule references (maintainers):

    git add D-Modem BinModem libv90modem v90modem
    git commit -m "Update upstream modem engines"
    git push origin main

If there are no changes, no commit is needed. Preserve local modifications
before updating. A failed modem experiment is not a reason to block a
submodule update.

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

## Laboratory selftests and optional experiments

Automatic CI checks the laboratory infrastructure without requiring
successful modem calls or specific upstream commits. Native campaigns
are optional experiments and can be launched manually in GitHub Actions.
Their results are not publication gates.

Run the general software checkpoint (includes upstream startup smokes):

    ./lab batch --name checkpoint --suite

The checkpoint includes bridge and qualification-runner selftests.
For independent upstream experiments, use:

    ./lab protocol all
    ./lab line all
    ./lab network all

Historical network experiments include an upstream proxy test failure.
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
- [Native experiments](docs/qualification.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Historical experiment results](docs/release-status.md)
- [Upstream controls and integration gaps](docs/upstream-parity.md)
- [Historical v1 campaign](docs/history/v1.1.0-campaign.md) and [v2 baseline](docs/history/v2.0.0-baseline.md)
- [Changelog](CHANGELOG.md)
- [Security and operational precautions](docs/security.md)
- [Windows serial access](windows/README.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## Scope

ModemLab focuses on interoperability, binary data transport,
benchmarking and diagnostic automation.

It does not implement modem DSP algorithms or attempt to repair
upstream implementations.

Native PPP and proxy simulations, bounded live SIP PPP sessions, fax
document transfer, textphone, voice/data, BBS and supplementary service
campaigns exercise the pinned implementations. These are not a general
ISP, OS routing service, production PBX, interactive fax/voice suite or
proof of arbitrary physical hardware interoperability. See the historical experiment results for revision-specific evidence and
the upstream gap audit for outstanding controls.

## License

The original independent infrastructure is licensed under the
[MIT License](LICENSE).

Separately licensed adapters and upstream projects retain their
respective licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).
