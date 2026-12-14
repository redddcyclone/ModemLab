# Installation

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

Linux or WSL, Git, Python 3.9+ and the chosen backend's toolchain are required. Physical calls also need a serial modem, ATA/telephone path and SIP routing. Docker is optional.

## 1. Clone and prepare

```sh
git clone --recurse-submodules https://github.com/redddcyclone/ModemLab.git
cd ModemLab
./lab setup
```

Setup creates .venv, installs Python requirements and creates
config/lab.local.toml from the example if missing. Existing configuration
is preserved. GitHub source ZIPs do not include the submodules.

## 2. Install dependencies and build

```sh
./lab deps check all
./lab deps install all
./lab build all
```

Use a backend name instead of all if you only need one engine.
Dependency installation is explicit; APT, DNF and YUM are supported.
Additional repositories and toolchains are not enabled automatically.

| Backend | Main requirements | Build |
| --- | --- | --- |
| dmodem | C/C++, CMake 3.16+ | `./lab build dmodem` |
| libv90modem | C, Make | `./lab build libv90modem` |
| v90modem | C/C++, Make, PJProject, SpanDSP, ALSA, FFmpeg, V4L2, Opus development libraries | `./lab build v90modem` |
| binmodem | Rust/Cargo 1.97+, audio libraries, libclang | `./lab build binmodem` |

Consult `./lab deps check BACKEND` for the exact packages. Use
[rustup](https://rustup.rs/) if your distribution lacks the required Rust
version. Build logs are in logs/build/. MODEMLAB_JOBS controls parallelism
where supported. The v90modem target is sip_v90_modem, not the default
upstream test build. BinModem also builds the external echo adapter;
rebuild it alone with `./lab build binmodem-echo`.

## 3. Configure and check

Edit `config/lab.local.toml`; `MODEMLAB_CONFIG` selects an alternate file.
For software-only calls, the example paths and local networking are usually
sufficient. For physical calls configure the actual modem and Asterisk
addresses and extensions in the existing TOML sections. See
[physical modem and PBX setup](physical-modems.md) and
[Windows serial access](../windows/README.md) for RFC2217/WSL.

```sh
./lab config check
./lab doctor
./lab status
./lab run dmodem dmodem --mode v34 --size 4K
```

Packet capture is attempted by default. Lack of tcpdump or permissions is
not a reason to prevent an ordinary call. Optionally run
`./lab setup --capture` to explicitly provision trusted-user capture access
(CAP_NET_RAW on tcpdump and a capture group); a new login may be needed.
Set `MODEMLAB_PCAP=0` for an individual call without capture.
The annotated [example TOML](../config/lab.example.toml) lists persistent
settings, defaults and backend-specific overrides. Per-call controls belong
on the CLI. Existing local files are not automatically migrated; compare
with the example after an update.
`capture.audio` controls supported standalone answerer recordings; direct
software calls and native tools can retain their own diagnostic audio.
See [security](security.md).

## 4. Update later

```sh
git pull --ff-only
git submodule sync --recursive
git submodule update --init --recursive
./lab setup
./lab deps check all
./lab build all
```

To intentionally follow newer upstream default branches:

```sh
git submodule update --remote -- D-Modem BinModem libv90modem v90modem
git submodule update --init --recursive
git diff --submodule=log
./lab build all
./lab provenance
```

Preserve local modifications first. Maintainers can commit changed
submodule references and push to main; no release or modem qualification
campaign is required. Updated dependencies or APIs may require adapter
maintenance. Provenance records source commits, binary hashes and local
build receipts, not reproducible-build certification.

For optional native frontends and tools see [native tools](native-tools.md).
