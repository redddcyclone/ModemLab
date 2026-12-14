# Physical modems and SIP

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

A physical modem needs both a serial control connection to ModemLab and a real telephone interface (for example an ATA FXS port). Configure these separately.

## Serial connection

Edit the existing modem section in `config/lab.local.toml`:

```toml
[modems.courier]
model = "USR Courier 3453C"
profile = "usr-courier"
serial = "/dev/ttyUSB0"
baudrate = 115200
rtscts = true
```

Use a real RS-232 interface, not a TTL adapter. The Linux user needs device
permissions. For WSL with Windows-owned COM ports use the
[Windows serial bridge guide](../windows/README.md).

```sh
./lab serial list
./lab profile courier
./lab serial probe courier
```

## AT profiles and diagnostics

Profiles are stored under config/profiles/.

    ./lab profile courier
    ./lab profile agere --mode v90 --error-control lapm

The supplied physical modem profiles restore active factory
settings before applying initialization commands.

They do not permanently save those settings to NVRAM.

Local configuration can override reset, initialization,
mode and diagnostic commands.

An empty reset_commands array disables the factory baseline.

Ensure physical DIP switches permit normal DTR and DCD control.

The Sportster uses S6=2 to reduce its blind-dial delay.

For ATAs requiring a dial terminator, add the following
option to the existing testing section:

    dial_suffix = "#"

The default is an empty suffix.

Explicit --dial values are used verbatim.

### Post-call diagnostics

| Profile | Default post-call queries |
| --- | --- |
| usr-courier | ATI6, ATI11 |
| usr-sportster | ATI6, ATI11 |
| agere | ATI11 |
| generic | None |

Post-call queries require appropriate carrier and command-mode
conditions.

Supported ATI11 pagination is handled automatically.

Diagnostic collection status is independent of data integrity.

After a failed handshake, modem reports may describe a previous
successful call rather than the attempted connection.

Optional Agere online diagnostics:

    ./lab run agere dmodem --online-diagnostics

This opt-in feature remains provisional.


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

## First physical call

```sh
./lab run courier dmodem --mode v90 --size 4K
```

If your ATA needs a trailing #, set `testing.dial_suffix = "#"` in the
existing TOML section. Confirm the actual Asterisk extension and SIP port
match the configured backend. See [troubleshooting](troubleshooting.md)
if the modem never reaches CONNECT.
