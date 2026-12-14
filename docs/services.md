# Interactive consoles and services

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

Use these commands when you want to operate an actual modem, attach your own application or accept calls, rather than automatically send an echo-test payload.

## Interactive native AT and textphone console

```sh
./lab console dmodem --mode v92 --peer-host 127.0.0.1
./lab console v90modem --mode v90 --listen --rings 1
./lab console dmodem --textphone tty --listen --rings 1
./lab console dmodem --textphone minitel --peer-host 127.0.0.1
./lab console v90modem --mode v92 --at 'AT+PQC=0' --external
```

The console starts the actual modem and keeps its DTE open. Type ATD/ATA
and subsequent native commands yourself. It does not send a fixed payload
or impose a successful carrier. D-Modem uses one command/data PTY; v90modem
has separate control and data channels. Ctrl-] followed by c or d selects
the outgoing channel; Ctrl-] q quits; Ctrl-] ] sends a literal Ctrl-].
Use --external for a terminal program or file-transfer application (e.g.
ZMODEM) that needs the raw PTY without the console escape keys or display
annotations. The application owns the stream; the runner does not read
the PTY in external mode. Reopen the PTYs only while the console is alive.

The D-Modem V.18 presets select native MV18S/MV18R/MBAUDOT settings,
including tty, tty50, telex, EDT, DTMF, V.21, Minitel, Bell 103 and
V.18 auto. The remote modem must offer a compatible protocol.
--listen enables answering; --rings 1 enables native auto-answer.
Without --rings, answer manually. --peer-host/--peer-port default to
the configured Asterisk, --bind-address defaults to the configured
backend bind address. D-Modem accepts SIP from the specified IPv4 peer.
v90modem uses an unregistered account and trusts the isolated lab network.
--at, --dsp and --sip are repeatable native options; --sip is D-Modem only.
Use --record-terminal to archive the typed and received bytes explicitly;
SIP/PCM capture remains controlled by the normal capture settings.
No automatic MOH timing or binary file-transfer protocol is added by the
console: it exposes the native command and data channels.

## Native hardware and service consoles

```sh
./lab console dmodem --service sms --listen --rings 1 --external
./lab console dmodem --service contactid --external
./lab console dmodem --service dsvd --dsvd-audio 'your-local-audio-command'
./lab console dmodem --service voice --external
./lab console dmodem --service fax-2 --listen --rings 1 --external
./lab console v90modem --service fax-2.0 --external
./lab console dmodem --usb auto --mode v92
./lab console dmodem --alsa hw:1 --rate 9600 --leased 4 --at 'AT+MS=V29'
./lab console dmodem --usb auto --rate 96000 --leased 2 --at 'AT+MS=VWB'
./lab console dmodem --misdn 0 --misdn-msn 1234 --mode clear --listen --rings 1
```

These options configure the real native modem, not a fixture. For SMS, Contact ID,
voice and fax, use the upstream DTE protocol or an external application. Fax
classes are backend-specific: D-Modem 1/2/2.0 and ZyXEL class 6; v90modem
1/2.0/2.1. v90modem uses its native split control/DATA PTYs, not a newly
implemented conventional single-port fax modem. The console does not convert
PDFs into fax pages. For ASVD/DSVD the optional trusted local command reads
received speech on stdin and writes transmitted speech on stdout, raw mono
signed 16-bit little-endian at 8 kHz. It is executed by D-Modem; do not pass
untrusted commands. Native speaker output is available via `--speaker`.
Hardware transports use native ALSA/USB/mISDN, with their existing driver,
permissions and electrical requirements; do not connect a bare sound card to a
telephone line. Native hardware sessions do not run a SIP capture. The bundle
retains native logs and any recordings produced upstream. `--at` remains
available for arbitrary native modulation, framing and service controls.


## Persistent native v90modem profiles

```sh
mkdir -p "$HOME/.config/modemlab"
chmod 700 "$HOME/.config/modemlab"
./lab console v90modem --mode v34 --profile "$HOME/.config/modemlab/v90.conf"
```

On the control PTY, configure your AT settings and use `AT&W0` to save
profile 0, `AT&Y0` to choose it at power-on, `ATZ0` to recall it,
`AT&V` to inspect and `AT&F` to restore factory settings. Profile 1 is
also supported. A .json suffix selects the native JSON writer; the upstream
loads and validates either format. A missing file is allowed; native save
commands create it. Stored numbers use the native &Z/+ASTO implementation.
The profile is intentionally outside the transient bundle (use a private
location and one active modem per profile file). With --profile, ModemLab
skips its usual AT initialization, leaves S0 untouched unless --rings is
explicit, and does not force E/Q/V, +MR or +MS. --mode and --handshake still
set the native factory/startup defaults; stored settings can override them.
The --listen switch still selects the network role, independently of S0.
A quiet/numeric profile may not be compatible with the automatic --at or
--rings command helper; use the interactive control PTY in that case.

## Native V.91 negotiation controls

```sh
./lab console v90modem --mode v91 --v91-transparent request
./lab console v90modem --mode v91 --listen --rings 1 --v91-transparent require
./lab console v90modem --mode v91 --v91-control-channel off --v91-specify-dil
./lab console v90modem --mode v91 --v91-stepdown-ms 0
```

Transparent request may fall back to non-transparent V.91; require sets
INFO bit 41 and clears down if the peer refuses. A grant needs both native
CP grants and an unrestricted codeword-exact channel. Do not assume 64k
transparent mode will work through an analogue ATA or transcoding path.
The existing run/server DSP flags expose the same upstream values for
noninteractive calls, e.g. --answer-dsp ME_V91_TRANSPARENT=1 and
--caller-dsp ME_V91_SPECIFY_DIL=1. Native controls are requests, not a
claim of negotiated mode or successful transfer.

## Native V.54 / V.250 diagnostic operations

Use `./lab console v90modem --mode v34` (or --external) and establish a
call. The split control PTY remains in command mode. Use `AT+TLDL=1`
for the local digital interface loop, then DATA on the data PTY. Send
`AT+TLDL=0` to restore the normal routes. To invoke the upstream finite
BER/block-error controller while the loop is active, issue
`AT+TTER=3,511,100,1`, query progress with `AT+TTER?` and counters with
`AT+TNUM?`; stop with `AT+TTER=0`. `AT+TSELF=1` / `AT+TRES?`
invoke/read the native partial self-check, also available while idle.
These operations are native, not ModemLab test cases. The local digital
loop and its error controller do not measure the SIP/remote-modem path.
For the V.91-specific loop 3 on a connected V.91 call, the native &T3 and
&T0 controls request activation/deactivation; the native implementation
can refuse them. Remote digital and generic analogue loops are not claimed.


## V.80 operational DTE

```sh
./lab console dmodem --mode v34 --service v80 --external
./lab console dmodem --mode v32bis --service v80 --listen --rings 1 --external \\
  --v80-esa 2,0,0,0,1,0,22,22 --v80-itf 383,128,0
```

The external application owns the binary PTY and native EM shielding,
transparent SYN/hunt, framed HDLC and in-band rate/retrain/control codes.
+ESA accepts eight native values, +ITF three; the modem validates supported
combinations. The session starts transparent; the external DTE switches
sub-mode using upstream V.80 codes. No fixed frames or payload required.


## Real dial-in PPP service

Unlike the bounded native PPP fixtures, the experimental `--ppp` option
hands the connected binary DTE to Linux pppd. It uses the existing Asterisk
extensions and the chosen modem backend. No upstream code is modified.

Prerequisites: Linux with pppd (the distribution's `ppp` package), working
kernel PPP support and `/dev/ppp`, the normal ModemLab SIP setup, and
privilege to run pppd. On WSL2 the kernel/device requirement must be checked
first. Installing the userspace package alone does not add kernel support.
As a normal user, run `sudo -v` in the same terminal before starting the
server; only pppd is elevated. The service fails if authorization is missing.
If a long wait or repeated calls exhaust sudo's credential lifetime, refresh
it or use an administrator-configured privilege policy. No automatic package
installation or sudoers changes are made.

For a first isolated lab call, without authentication:

```sh
sudo -v
./lab server libv90modem v90 --ppp --ppp-auth none --seconds 600
```

The remote client uses ordinary dial-up PPP; dial the configured extension.
The defaults are local IP 10.77.0.1 and peer IP 10.77.0.2. Ping 10.77.0.1
from the caller once IPCP is established. Do not use unauthenticated mode
on an externally reachable line or a host with unrestricted forwarding.

All four answerers expose the same interface (select a mode supported by
the corresponding runner):

```sh
./lab server dmodem v90 --ppp
./lab server v90modem v90 --ppp
./lab server libv90modem v90 --ppp
./lab server binmodem v34 --ppp
```

BinModem requires rebuilding its external adapter after this change:
`./lab build binmodem-echo`. The libv90modem bridge is compiled on invocation.
The other two use their existing serial data paths.

CHAP is the default; choose PAP with `--ppp-auth pap`. Set up the matching
root-owned `/etc/ppp/chap-secrets` or `/etc/ppp/pap-secrets` using sudoedit.
Example entry (replace the password with a dedicated test-only password):

```text
modemlab-user modemlab "replace-this-test-password" 10.77.0.2
```

Use that username/password on the dial-up client. Secrets are not passed
in argv, written by ModemLab, or added to its bundles. The host's existing
pppd configuration and ip-up/ip-down hooks still apply. Audio/PCAP
recordings can contain actual PPP traffic and PAP credentials: treat
them as private. Use separate test credentials and do not publish bundles.

Options:

- `--ppp-local 10.77.0.1 --ppp-peer 10.77.0.2`: point-to-point IPv4 addresses.
- `--ppp-dns 1.1.1.1 --ppp-dns 8.8.8.8`: optional DNS addresses offered by IPCP.
- `--seconds 600 --hold 3600`: answer/training and session time limits.
  BinModem's seconds limit covers the entire native process, including the call.
- `--ppp-repeat 5`: sequential calls, restarting the selected answerer
  after each successful session. Stops on failure or interrupt.
- The original echo/smoke modes remain separate. Only ordinary asynchronous
  full-duplex modem modes are accepted, not synchronous or half-duplex bearers.

A successful modem CONNECT is not proof that PPP worked. Look for the
live `[PPP] UP` line, the local/peer IPv4 addresses, interface, pppd exit
code and archived `pppd.log` and result.json. A session is not reported
successful without matching IPCP addresses. End reasons are reported
separately; this is not an automatic end-to-end internet reachability test.

### Internet access and NAT

The PPP link provides real kernel IP connectivity; it does not automatically
change the default route, forwarding, firewall or NAT configuration.
For internet access, the Linux host must route traffic from the PPP peer
to an upstream network, with a return route or source NAT, and allow
the corresponding traffic in its firewall. Configure this explicitly
for your local network and firewall, limiting access to the intended
peer and using authenticated dial-in. Avoid opening the LAN indiscriminately.
WSL networking adds its own Windows-side routing constraints.


PPP uses the host's kernel routing, not a built-in NAT/router. Configure
forwarding and firewall rules explicitly if needed.

## External DTE applications (all four answerers)

```sh
./lab server dmodem v34 --dte-command 'cat' --seconds 600
./lab server v90modem v90 --dte-command '/absolute/path/to/bbs' --hold 3600
./lab server binmodem v32bis --dte-command '/usr/bin/sz /absolute/path/file.bin'
./lab server libv90modem v34 --dte-command '/usr/bin/rz'
```

This uses the existing external binary DTE transport used by PPP, with
a user-selected local program in place of pppd. It does not run a shell,
elevate privileges, implement a BBS or duplicate ZMODEM. The program
receives binary modem data on stdin/stdout; stderr is archived. Use
absolute file paths, programs that support a noninteractive stream, and
a trusted isolated lab. Remote callers can interact with the chosen
program with the permissions of the lab user. Never attach an
unauthenticated shell or expose a sensitive file. The application runs
only after DATA; success requires a clean application exit and native
session completion. Carrier loss and interruption are reported.
This is a one-call asynchronous byte-stream service, not a V.80/fax
control channel or an interactive AT terminal.


## Native multiline v90modem service

```sh
./lab multiline --lines 4 --mode v90 --sip-port 5090 --rtp-port 20000 --recycle
```

The upstream supervisor owns its process-isolated line workers. The
runner uses the configured v90modem bind address, prints individual
SIP/RTP ports and private control/DATA PTY paths, and archives supervisor
logs and optional capture when stopped. Configure the PBX to distribute
calls to SIP ports 5090 through 5093 in this example. RTP bases advance
by 100 per worker. Use a trusted isolated network; the listener is
unregistered and does not authenticate arbitrary SIP peers.

The external DTE application owns the DATA stream: this is not the
single-call echo/pppd runner. With --recycle, reopen PTY paths after the
worker is recreated. Omit --seconds for indefinite operation. The native
frontend command also follows the checked-out upstream revision rather
than rejecting an updated submodule solely because it differs from a
historical campaign pin; Cargo builds remain revision-specific.

## Native BBS with physical callers

```sh
mkdir -p "$HOME/modemlab-bbs"
./lab server binmodem v34 --bbs-dir "$HOME/modemlab-bbs" --seconds 600 --hold 3600
```

Dial the configured BinModem extension from a terminal on the physical
modem. This invokes the upstream `modem-sip --bbs` implementation, with
its own screens, chat and ZMODEM downloads from the board directory.
The board directory is user-managed and may be modified by the native
BBS; it is not copied wholesale into the experiment bundle. The runner
handles one native session per invocation. Native login is a demonstration,
not access control: do not publish the listener to an untrusted network.
It is an alternative to echo, pppd and external DTE commands. Native
`--answer-at`, DSP, G.711 and packetization controls can still be used;
explicit ModemLab link/echo qualification profiles are not used in BBS mode.


## Standalone fax document endpoints

```sh
./lab fax receive --local-port 5094 --peer-port 5096
./lab fax send PAGE.pbm --local-port 5096 --peer-port 5094
./lab fax tiff-endpoint build
./lab fax tiff-endpoint --help
```

Use separate terminals for independent send/receive endpoints. Check
each command's help for the native page format, transport and peer options.
For arbitrary fax applications, use the native fax-class console above.
The BinModem native GUI handles its own PDF/PNG formats. The bounded
mixed-engine and document fixtures are in the [experiment guide](experiments/README.md).
