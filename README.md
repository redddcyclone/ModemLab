# ModemLab

A command-line laboratory for experimenting with real dial-up modems and
software modem implementations. Make calls, transfer data, change native
modem settings and inspect what actually happened.

ModemLab connects existing modem engines; it does not implement modem DSP
or certify interoperability. A failed handshake or fallback is a useful
experimental result, not a reason to stop using the laboratory.

## What you can do

- Call a software modem from a physical serial modem, or connect two software
  modems directly over SIP without an ATA or PBX.
- Choose modulation, error control, compression, transfer size and repeat count.
- Use interactive AT consoles, external DATA applications, PPP dial-in, fax,
  BBS, voice and other native services.
- Inspect negotiated rates, transfer integrity, native logs and packet
  captures; replay recordings and use the original upstream analysis tools.

| Backend | Original implementation |
| --- | --- |
| `dmodem` | [D-Modem](https://github.com/D-Modem/D-Modem) |
| `binmodem` | [BinModem](https://github.com/CasualArclamp/BinModem) |
| `libv90modem` | [libv90modem](https://github.com/v9x-labs/libv90modem) |
| `v90modem` | [v90modem](https://github.com/cryan209/v90modem) |

Each engine is a Git submodule and retains its own license.

## Get started

On Linux or WSL, with Git and Python 3.9+:

```sh
git clone --recurse-submodules https://github.com/redddcyclone/ModemLab.git
cd ModemLab
./lab setup
./lab deps check dmodem
./lab deps install dmodem
./lab build dmodem
./lab run dmodem dmodem --mode v34 --size 4K
```

Dependency installation is explicit and may require administrative privileges.
Use `./lab build all` after installing the dependencies for all four engines
if you want the complete laboratory. See [installation](docs/installation.md)
for details. The software-only example needs no physical modem or Asterisk.

For a physical modem, configure its serial device and your SIP routes in
`config/lab.local.toml`. The usual path is:

```text
Serial modem -> analogue line / ATA -> Asterisk -> SIP -> software modem
```

```sh
./lab run courier dmodem --mode v90 --size 64K
./lab run courier dmodem --mode v90 --repeat 3
./lab run manual libv90modem --mode v90
```

Replace `courier` with a configured modem name. Manual mode waits for an
external caller. At the end of an automated call, the terminal reports
connection status, line rates when available, data integrity and the
location of its compressed diagnostic bundle.

## Documentation

Start with the guide that matches your task:

| Guide | Contents |
| --- | --- |
| [Installation](docs/installation.md) | Dependencies, builds, configuration and updates |
| [Quick start](docs/quickstart.md) | Your first software and physical calls |
| [Usage](docs/usage.md) | Calling, repetition, AT options, results and artifacts |
| [Physical modems and SIP](docs/physical-modems.md) | Serial profiles, ATA and PBX setup |
| [Interactive consoles and services](docs/services.md) | AT, DATA, PPP, fax, BBS and native hardware |
| [Advanced call controls](docs/call-controls.md) | Error control, compression, V.92, DSP and media |
| [Native library controls](docs/library.md) | libv90modem tuning, live control and audio streams |
| [Native frontends and tools](docs/native-tools.md) | BinModem, D-Modem PBX, x2 and offline analysis |
| [Troubleshooting](docs/troubleshooting.md) | Build, serial, handshake and capture problems |
| [Capabilities](docs/capabilities.md) | Accepted software routes and integration scope |
| [Security](docs/security.md) | Network exposure, privileges and diagnostic privacy |

[Experiments and historical results](docs/experiments/README.md) are kept
separately from the operating guides. They are optional, not prerequisites
for running calls.

## Updating

```sh
git pull --ff-only
git submodule update --init --recursive
./lab build all
```

Rebuild the engines you actually use. See the installation guide for
updating to newer upstream commits independently of ModemLab.

## License

ModemLab's original independent infrastructure is licensed under the
[MIT License](LICENSE). Upstreams and separately licensed adapters retain
their own terms; see [third-party notices](THIRD_PARTY_NOTICES.md).
