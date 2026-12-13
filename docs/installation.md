# Installation and configuration

[Back to ModemLab](../README.md)

## Requirements

- Linux or WSL.
- Git and Python 3.9 or newer.
- Native build toolchains required by the selected backends.
- Network access for upstream sources and dependencies.

Physical calls additionally require a serial modem, an analog
telephone interface and a working SIP/G.711 path.

Docker and Windows are optional.

## Initial setup

Use the main branch for the current laboratory. GitHub's source ZIP does
not populate Git submodules; clone with Git instead.

    git clone --recurse-submodules https://github.com/redddcyclone/ModemLab.git
    cd ModemLab
    ./lab setup

Setup creates .venv, installs Python requirements and creates
config/lab.local.toml from its example when necessary.

Existing local configuration is never overwritten.

MODEMLAB_CONFIG can select an alternative configuration file.

The example contains active settings only (plus the documented examples).
Binary integrity is always verified for automated benchmarks; archives
use the fixed verified .tgz format. The old verify_data, log_dir,
archive_format, capture.compress, capture.serial, phone_line,
testing.compression and [ppp].enabled placeholders do not control those
features. Existing local configuration files are not rewritten.
Use --compression for an explicit supported call profile and the
dedicated network/PPP commands for native sessions. Capture settings
enabled/rtp control packet capture; audio controls supported native
recordings independently.

## Build dependencies

Inspect requirements:

    ./lab deps check all
    ./lab deps check dmodem

Install dependencies explicitly:

    ./lab deps install all

DNF, YUM and APT are supported. Other distributions can install
the reported requirements through their own package managers.

The installer does not enable additional repositories or replace
existing toolchains automatically.

Enterprise Linux systems may require CRB, EPEL or other appropriate
development repositories managed by the administrator.

| Backend | Important requirements |
| --- | --- |
| v90modem | C/C++, Make, PJProject and SpanDSP dependencies |
| libv90modem | C and Make |
| D-Modem | C/C++ and CMake 3.16+ |
| BinModem | Rust/Cargo 1.97+, audio libraries and libclang |

The pinned v90modem makefile links ALSA, FFmpeg, Video4Linux and
Opus on Linux. Install the corresponding development packages
rather than modifying upstream build files.

BinModem requires native audio development libraries even for
headless SIP builds.

The pinned BinModem revision requires Rust and Cargo 1.97 or newer.
See https://rustup.rs/ if an appropriate toolchain is unavailable
from the distribution.

## Build

    ./lab build all

Individual builds:

    ./lab build v90modem
    ./lab build libv90modem
    ./lab build dmodem
    ./lab build binmodem

The upstream targets are sip_v90_modem, lib, dmodemd and modem-sip,
respectively.

The BinModem build also prepares the external binary echo adapter.

To rebuild only that adapter:

    ./lab build binmodem-echo

MODEMLAB_JOBS controls build parallelism where applicable.

Build logs are stored under logs/build/.

Builds do not automatically change upstream revisions. To update the lab
and use the recorded commits:

    git pull --ff-only
    git submodule sync --recursive
    git submodule update --init --recursive
    ./lab setup
    ./lab deps check all
    ./lab build all

To test the latest upstream default branches:

    git submodule update --remote -- D-Modem BinModem libv90modem v90modem
    git submodule update --init --recursive
    git diff --submodule=log
    ./lab build all
    ./lab provenance

Preserve local source changes before updating. Maintainers can commit
the four changed gitlinks and push to main without a release or modem
qualification requirement. Dependency and native API changes may require
adapter maintenance; the actual build and call results are experimental
observations. See [historical results](release-status.md) for older
reference revisions, not a required pin list.

Native frontend builds are separate: `./lab native-frontends list` shows
available programs. For the seven Cargo programs, `./lab native-frontends build PROGRAM`
prepares an isolated executable. For dmodemd and sip_v90_modem use
`./lab build dmodem` or `./lab build v90modem` respectively.

## Native serial access

Edit the appropriate existing modem section in
config/lab.local.toml:

    [modems.courier]
    serial = "/dev/ttyUSB0"
    baudrate = 115200
    rtscts = true

Retain the remaining model and profile settings.
Do not create duplicate TOML sections.

The operating-system user must have access to the serial device.

Use proper RS-232 equipment with functional DTR, DCD, RTS and CTS.
USB-to-TTL adapters are not RS-232 interfaces.

## Managed Windows serial access

Install native Windows Python 3.9 or newer and ensure WSL
interoperability and IPv4 loopback connectivity are working.

Identify the actual COM device connected to each modem.

Configure the matching Linux TOML entry:

    [modems.courier]
    serial = "rfc2217://127.0.0.1:7000?timeout=3"
    baudrate = 115200
    rtscts = true

Install and validate the bridge:

    ./lab serial windows-install --port courier=COM3:7000
    ./lab serial lease-test
    ./lab serial probe courier

COM3 and TCP port 7000 are examples only.

Managed calls automatically start the selected Windows bridge
and stop it after the call or repeated series.

Stop existing foreground bridges using the same ports first.

The installer does not configure firewalls, networking or
the base Windows Python interpreter.

See the [Windows serial guide](../windows/README.md) for standalone
bridges, custom mappings and remote Windows hosts.

## SIP configuration

Default example routes:

| Backend | Extension | SIP UDP port |
| --- | ---: | ---: |
| v90modem | 99 | 5072 |
| D-Modem | 299 | 5074 |
| BinModem | 399 | 5076 |
| libv90modem | 499 | 5078 |

All values are configurable.

Use G.711 mu-law (PCMU), avoiding transcoding and unnecessary
voice-processing features.

Disable echo cancellation, adaptive echo cancellation, echo
suppression and silence suppression on the modem audio path.

Use an appropriate low-jitter buffer configuration.
A 20 ms RTP packet interval is a practical starting point.

The ATA and PBX must agree on the dial plan and DTMF method.

### Existing Asterisk PBX

    mkdir -p runtime
    ./lab asterisk render runtime/pbx-fragments --transport transport-udp

The destination must not already exist.

The named UDP transport must exist in the target Asterisk.

For a remote PBX:

    ./lab asterisk render runtime/pbx-fragments --transport transport-udp --modem-host 192.0.2.20

Replace the example IP with the reachable modem-host address.

Review the generated INSTALL.txt and configuration fragments.
Generation does not modify or reload the system PBX.

### Dedicated native Asterisk

    ./lab asterisk native deps
    ./lab asterisk native build
    ./lab asterisk native install
    ./lab asterisk native verify

The reference version is Asterisk 22.12.0.

The source archive is verified against the published SHA-256
checksum before compilation.

The isolated installation is stored under
runtime/asterisk-native/22.12.0/prefix.

It does not replace a system Asterisk installation or configure
systemd or the global linker cache.

Use a simple Linux project path without whitespace or shell
metacharacters.

Generate and start a loopback-only instance:

    mkdir -p runtime
    ./lab asterisk dedicated runtime/pbx
    ./lab asterisk native start runtime/pbx
    ./lab asterisk native status

Stop it:

    ./lab asterisk native stop

For a physical ATA on a trusted network, generate an appropriate
non-loopback configuration with authenticated accounts.

Example:

    ./lab asterisk dedicated runtime/pbx-lan --bind 192.0.2.10 --ata 101 --ata 102
    ./lab asterisk native start runtime/pbx-lan --allow-lan

Replace the example IP with an address owned by the host.

Adjust the local Asterisk host and modem network settings
accordingly.

ATA credentials are stored in private configuration files.

Non-loopback binding requires explicit authorization.
Configure firewall restrictions independently.

Run native Asterisk as an unprivileged user. The allow-root
option is limited to explicit loopback testing.

### Optional Docker deployment

    ./lab asterisk container build
    mkdir -p runtime
    ./lab asterisk dedicated runtime/pbx-container
    ./lab asterisk container start runtime/pbx-container
    ./lab asterisk container status

Stop the container:

    ./lab asterisk container stop

The reference image uses Ubuntu 26.04 and Asterisk 22.

It uses Linux host networking and read-only configuration mounts.
Avoid conflicting SIP and RTP ports.

Non-loopback configurations require --allow-lan.

The container is removed when stopped. Generated host
configuration remains available.

## Packet capture

Packet capture is attempted by default but is optional.

Missing tcpdump, insufficient privileges or capture failures
do not prevent ordinary modem calls.

    ./lab doctor

Optionally provision ordinary-user capture permissions:

    ./lab setup --capture

This explicit administrative operation may create a
modemlab-capture group and configure CAP_NET_RAW on tcpdump.

Only trusted users should receive these permissions.

Existing incompatible administrator policies are not
automatically replaced. A new login session may be required.

Run strict capture validation:

    ./lab selftest pcap

Disable capture for a particular call:

    MODEMLAB_PCAP=0 ./lab run courier dmodem

## Preflight

    ./lab config check
    ./lab doctor
    ./lab status
    ./lab inventory
    ./lab profile courier
    ./lab serial probe courier

Verify the serial interface, modem control signals and
telephone path before making physical calls.

See [usage](usage.md) and [security](security.md).
