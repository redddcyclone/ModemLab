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
