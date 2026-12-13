# Windows serial access

ModemLab supports physical Windows serial ports through an
RFC 2217 bridge.

Install Python 3.9 or newer and the project requirements:

    py -3 -m pip install -r requirements.txt

List the available Windows serial ports:

    py -3 -m serial.tools.list_ports -v

Run the bridge from the project root, using the actual serial
device, interface address, TCP port and allowed client address.

The bridge program is:

    runners/bridges/rfc2217_bridge.py

Its command-line options are available with:

    py -3 runners/bridges/rfc2217_bridge.py --help

Run one bridge process for each physical serial port.

Each bridge accepts one active serial client at a time.
The serial port is opened only when a permitted client
connects. DTR is lowered when the session closes.

RFC 2217 has no authentication or encryption. Restrict the
listener to a trusted interface, configure the allowed
client address explicitly, and restrict Windows Firewall
accordingly. Never expose a bridge to the Internet.

USB serial devices directly available to Linux do not need
a bridge. Configure their Linux serial device names instead.

The Linux configuration accepts RFC 2217 URLs and native
serial device paths through the same modem serial setting.

## Unified Windows serial mapping

This launcher is the recommended way to manage multiple
Windows-hosted serial modems. The direct bridge
commands documented above remain available.

Windows-hosted modems use RFC 2217 independently of
the underlying serial hardware.

Supported hardware includes PCIe serial ports and
USB-to-RS-232 adapters with the required modem
control signals.

USB/IP and artificial Linux TTY devices are not
required for Windows-hosted serial ports.

Native Linux serial access remains supported.

### Minimal Windows kit

From the Linux project:

    ./lab serial kit DESTINATION

The destination must not already exist.

The kit contains only the Windows launcher, example
map, existing RFC 2217 bridge and Python requirements.

It excludes upstream modem implementations, private
configuration, credentials, diagnostic archives and
runtime files.

### Windows Python environment

Run the following in PowerShell from the kit root:

    py -3 -m venv windows\.venv
    $Python = ".\windows\.venv\Scripts\python.exe"
    & $Python -m pip install -r requirements.txt

Python 3.9 or newer is required.

### Enumerate Windows serial ports

    & $Python windows\serial_map.py list

PCIe and USB adapters are discovered using the same
pySerial enumeration interface.

The operator must identify which physical modem is
connected to each COM port. Device names are never
assigned automatically based only on their order.

### Local map

The private map is stored at windows/serial.local.json.

For example, with WSL mirrored networking:

    & $Python windows\serial_map.py init --port courier=COM3:7000 --port sportster=COM4:7001 --port agere=COM5:7002

These COM numbers are examples only. Replace them
with the actual mappings discovered on the machine.

The init command refuses to overwrite an existing map.

An alternative map path can be supplied using --map
before the subcommand.

Each modem must have a unique COM device and TCP port.

For a non-loopback configuration, specify the Windows
interface address with --bind and one or more restricted
IPv4 client networks with --allow.

RFC 2217 is unencrypted and unauthenticated.

Never expose these bridges to the public Internet.
Use loopback where possible, or restrict access using
both the bridge allowlist and Windows Firewall.

No firewall rules or WSL networking settings are
modified automatically.

### Inspect configuration

    & $Python windows\serial_map.py check
    & $Python windows\serial_map.py urls

These commands do not open serial devices.

### Start all bridges

    & $Python windows\serial_map.py start

The launcher starts a separate process for each
configured serial port.

It checks that the configured COM ports are present
and waits for all RFC 2217 listeners to become ready.

The bridge opens the physical serial port only when
an authorized client establishes a session.

Each serial port supports one client at a time.

The launcher remains active in the foreground.
Ctrl+C requests coordinated bridge shutdown.

A failed child stops the group and leaves native
bridge logs in runtime/windows-bridge.

If forced shutdown is necessary, physical carrier
state must be checked before another call.

Unattended Windows service or scheduled-task
installation is not included in this version.

### Linux configuration

Copy the displayed RFC 2217 URL to the serial setting
of the corresponding modem in the local Linux TOML.

For example:

    [modems.courier]
    serial = "rfc2217://127.0.0.1:7000?timeout=3"

Retain the other modem settings already present in
the local configuration.

With WSL mirrored networking, IPv4 loopback can be
used between the Windows host and WSL.

With WSL NAT networking, use the Windows host address
reachable from WSL instead. Restrict the bridge to
the intended client address or network.

Linux can compare the Windows map with its existing
local configuration without modifying either file:

    ./lab serial map PATH_TO_WINDOWS_MAP

If the map is stored in windows/serial.local.json
inside the project, the path may be omitted:

    ./lab serial map

This is a configuration comparison, not a network
reachability or physical modem test.

Physical serial and modem control signal operation
must be verified on each actual installation.


## On-demand bridges from WSL

For WSL mirrored networking, the Linux CLI can start
the required native Windows RFC2217 bridge automatically.

The private windows/bridge.local.json file contains:

    {"kit": "/mnt/c/path/to/the/exported/serial-kit"}

The kit must contain its Windows Python virtual
environment and windows/serial.local.json mapping.

Stop previously launched foreground bridges before
enabling managed operation.

With matching loopback mappings, these commands
automatically manage a single bridge:

    ./lab serial probe courier
    ./lab run courier v90modem --mode v90
    ./lab client courier v90modem

The bridge stays available for an entire repeated
call series and stops afterwards.

Native Windows Python is invoked directly through
WSL interoperability without a PowerShell launcher.

A heartbeat lease limits the lifetime of the bridge
if its Linux supervisor disappears.

The bridge closes the serial session and lowers DTR
on normal supervisor shutdown or lease expiration.
A blocked serial driver may prevent timely shutdown
and requires operator review.

No automatic reuse of existing listeners is attempted.

Native Linux serial ports, external RFC2217 listeners
and manual call mode retain their existing behavior.

Managed calls and probes produce one outer archive
including bridge logs and nested runner bundles.

The readiness stream is stored in ready.log.
Native diagnostic output is stored in bridge.log.

The streams must remain separate because WSL
interoperability can interleave merged output.

Test the lifecycle without physical serial hardware:

    ./lab serial lease-test

This exercises native Windows Python, a simulated
serial port, RFC2217 binary transfer, EOF shutdown
and heartbeat expiration.


## Automated managed installation from WSL

Native Windows Python 3.9+ and working WSL
interoperability are required. The installer does
not install the base Python interpreter.

For a first installation, specify the actual mappings:

    ./lab serial windows-install --port courier=COM3:7000 --port sportster=COM4:7001

Alternatively, supply a validated JSON mapping:

    ./lab serial windows-install --map PATH_TO_MAP

The Linux TOML must already contain matching RFC2217
URLs and baudrates. Any mismatch stops installation
before creating a new kit.

An existing managed installation can be refreshed:

    ./lab serial windows-install

The installer discovers Windows LocalAppData,
exports a new versioned kit, creates a native
Windows virtual environment and installs the
project requirements.

The local managed bridge pointer is replaced only
after validation. Existing kits are retained.

The installation validates native Windows Python,
PySerial, serial enumeration and the local map.
It does not open a COM device.

Test actual WSL-to-Windows loopback connectivity
and bridge cleanup separately:

    ./lab serial lease-test

Automatic management requires working IPv4 loopback
connectivity between WSL and Windows. Mirrored
networking is the expected configuration.

Firewall, WSL networking, USB drivers, modem
identification and physical connections remain
under operator control.

## Native backend notes

The Windows RFC2217 bridge remains the physical serial transport for WSL.
Native frontend discovery and direct software qualification run on the
Linux/WSL side; they do not require Windows serial devices. See
[installation](../docs/installation.md), [usage](../docs/usage.md) and
[historical results](../docs/release-status.md). Avoid exposing the serial
listener to networks beyond the configured trusted peer.
