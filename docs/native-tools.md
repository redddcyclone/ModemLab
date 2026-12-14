# Native frontends and offline tools

[Home](../README.md) | [Usage](usage.md) | [Installation](installation.md)

These commands invoke original upstream programs. They are useful when an experiment needs the native interface rather than the managed binary echo runner.

## Discover original frontends

```sh
./lab native-frontends list
./lab native-frontends build modem-dial
./lab native-frontends run sip_v90_modem -- --help
```

Arguments after -- are native arguments. Build dmodemd and sip_v90_modem
with `./lab build dmodem` and `./lab build v90modem` respectively.
The original v90modem GUI/browser monitor uses its native options.

## BinModem operational native frontends

Use `--build` before the subcommand to build its original executable (omit it
on later launches). Cargo's isolated target follows the checked-out upstream.
The GUI build requires native graphical dependencies; no dependencies are
installed automatically. These commands are real sessions, not fixed fixtures.

```sh
./lab binmodem --build devices
./lab binmodem audio --in 'Virtual Cable' --out 'Virtual Cable'
./lab binmodem --build dial-in --in 'Virtual Cable' --out 'Virtual Cable' --carrier V34 --user guest
./lab binmodem dial-in --in 'Virtual Cable' --out 'Virtual Cable' --carrier HST --bbs localhost:2323
./lab binmodem com 5000 --telnet-in 2323
./lab binmodem --build sip --accounts ./sip.txt --account trunk --at 'AT+MS=V92' --at 'ATD1234' --memos ./v92-memos.txt
./lab binmodem sip --accounts ./sip.txt --account trunk --at 'AT+MS=V34' --answer --bbs ./board --seconds 3600
./lab binmodem gui --accounts ./sip.txt --sip trunk --at 'AT+MS=V34'
./lab binmodem gui --sip trunk --fax
./lab binmodem telnet localhost:2323
```

Audio uses native device names. The headless dial-in frontend offers native
login and PPP (PAP/CHAP or login first) and ICMP; its BBS gateway is an
alternative to PPP. Passwords passed as native command-line arguments may be
visible to local processes. Use disposable lab credentials. The COM frontend
binds to loopback by default; its native DOSBox nullmodem framing carries
control signals, while `--transparent` does not preserve carrier indication.
Telnet is not encrypted. Use trusted lab networks.

The SIP runner uses the actual named upstream account, so registrar, trunk,
UDP/TCP, codec and packetization settings belong in that file. It supports
native script AT lines, BBS, fax options, recordings and persistent V.92
memos. It inherits upstream time limits and exit status. For fax, the native
`--page` accepts a 1728-pixel-wide P4 PBM; provide the fax class and dial AT
commands yourself. No fixed transfer is required by ModemLab.

The GUI launcher opens the original network, terminal, fax and transfer
interfaces. The complete HTTP/HTTPS proxy, direct/far-end routing and
bidirectional file transfers are operated in the native GUI, not the
headless dial-in runner. The GUI's Fax tab handles its native PDF/PNG formats.
This CLI entry point does not imply that GUI-only switches have headless APIs.


## Native BinModem V.34 and modem-on-hold controls

The operational BinModem frontends accept named native V.34 MP requests:
```sh
./lab binmodem audio --in 'Virtual Cable' --out 'Virtual Cable' \\
  --v34-trellis 32 --v34-nonlinear off --v34-precoding off
./lab binmodem gui --sip trunk --v34-trellis 64 \\
  --v34-expanded on --v34-auxiliary on --v34-link-actions off \\
  --at 'AT+MS=V34'
./lab binmodem gui --sip trunk --moh on --moh-grant 5 --at 'AT+MS=V92'
```

Trellis, nonlinear encoding, expanded shaping and precoding are native
process environment controls on audio, COM, dial-in, SIP and GUI. S75/S76
and +PMH/+PMHT are native AT settings, injected before the user's --at
lines on SIP and GUI. In the interactive audio AT console, type the same
AT commands manually. Settings are requests, not proof of a negotiated
feature. With the auxiliary channel active, the native modem exchanges
link reports; no arbitrary application auxiliary-byte interface is claimed.
In a native interactive V.92 session, use guarded +++ then AT+PMHR to request
hold, AT+PMHF while held, and ATO to return. The grant code 0 refuses, 1..13
are the native V.92 codes. The headless SIP runner's --hold is a call-duration
setting, not an automatic modem-on-hold action. Upstream MOH limitations
remain, including return through retrain rather than Phase 1.


For switched V.23 at 600 bit/s, use native `AT+MS=V23S,0,0,600`.
The external DTE owns half-duplex operation. Arbitrary V.34 auxiliary bytes
have a native Rust API but no terminal protocol exposed here.

## Native D-Modem PBX frontends

```sh
./lab pbx list
./lab pbx build dmodem-ari
./lab pbx run dmodem-ari --config /path/to/dmodem.conf --verbose
./lab pbx build dmodem-ari-diag
./lab pbx build app_dmodem --define ASTERISK_INCLUDE_DIR=/usr/include
./lab pbx build codec_clearmode
./lab pbx build mod_dmodem
./lab pbx build freepbx_module
./lab pbx stage dmodem-ari ./ari-stage
```

Builds use the checked-out D-Modem and a separate build directory per
revision and target, with upstream tests disabled. The native build still
needs its own dependencies and PBX headers where applicable. No package
installation, PBX reload, configuration replacement or service enablement
is automatic. Stage uses native CMake install components with DESTDIR,
not the live system. The ARI frontend runs alongside the local Asterisk;
configure its ARI user, URL, application and Stasis dialplan using the
upstream docs. The diagnostic ARI/module variants expose native live stats.
Asterisk's app_dmodem binary is for local use only per upstream licensing;
prefer ARI when distributing a solution. The FreePBX package path is printed;
its native UI and fwconsole commands remain in FreePBX, not reimplemented.


## Read-only USRobotics x2 feature query

```sh
./lab console dmodem --mode v34 --service x2-query --listen --rings 1
```

Dial the console's SIP listener from the physical modem using a configured
PBX route. The native AT+ES=3,3,5 and AT+X2UP=1 request LAPM and read the
peer's feature records; no feature write is armed. Observe +X2UP: QUERIED
with identical before/after records, or NO REPLY, on the console. A read
query does not require x2 itself to negotiate. The protocol was reverse
engineered from Courier firmware; Sportster support is unknown. An absent
reply cannot distinguish unsupported firmware from link failure. The normal
interactive console still accepts operator AT input; do not issue write
commands if the intention is only to inspect the modem. Use the native PBX
menu for intentional feature changes on supported hardware.


## Operational x2 host preparation

```sh
./lab x2-host prepare ./x2-ari --extension 5553000 --pbx ari
./lab x2-host prepare ./x2-asterisk --extension 5553000 --pbx asterisk --implementation go
./lab x2-host prepare ./x2-fs --extension 5553000 --pbx freeswitch
```

Prepare follows the clean tracked checkout, copies/builds the original
host and writes PBX-specific profile/dialplan snippets. Unlike the legacy
render qualification command, prepare does not run a synthetic exchange.
Use only a dedicated lab extension and merge snippets into the existing
configuration (FreeSWITCH profile and extension XML fragments). ARI uses
Stasis and the configurable --ari-app name; app_dmodem uses DModem().
The native menu first queries the Courier; applying a feature change is
an explicit caller operation. It requires native PBX exec/control support,
LAPM, compatible firmware and feature-upgrade permission on the Courier.
No changes are applied during preparation. Set service-user permissions
for the host and log before activating the dialplan; firmware and NVRAM
changes remain entirely the upstream host's responsibility.


## Original upstream operational tools

`lab native-tool` gives direct access to the native analyzers without a
qualification campaign or a fixed historical revision. It exposes the original
arguments (after `--`), output and exit code. List the selected tools first:

```sh
./lab native-tool list
./lab native-tool list --backend libv90modem
./lab native-tool run libv90modem rtp2rec -- --list call.pcap
./lab native-tool run libv90modem rtp2rec -- call.pcap call.raw
./lab native-tool run libv90modem g711_path -- ingress.pcap egress.pcap
./lab native-tool run libv90modem v90m-replay -- -9 -s 0 call.raw
./lab native-tool run libv90modem qc-scan -- call.raw
./lab native-tool run libv90modem v32-scan -- call.raw
./lab native-tool run libv90modem hst-scan -- -b call.raw
./lab native-tool run libv90modem v8bis-scan -- call.raw
./lab native-tool run binmodem modem-review -- --fields call.wav
./lab native-tool run v90modem summarize_modem_trace -- call.log --json
./lab native-tool build dmodem dmodem-diag
```

The libv90modem compiled tools use explicit executable Make targets, not
similarly named targets that also run tests. Native Cargo/Go binaries and
Make outputs are stored in a revision-specific ModemLab build directory;
Cargo/Go dependency retrieval is opt-in with --allow-fetch, and no packages
are installed automatically. Python tools use the lab interpreter and may
require their own installed modules. No missing dependency is silently
substituted. The D-Modem diagnostic program requires its native PBX diagnostic
engine and configuration (see upstream docs/debug-line.md).

Native arguments, output files and return codes belong to the original tool.
For example an HST scanner can return a nonzero code when it detects a signal;
this is not a ModemLab integration failure. Tool output is not graded. The
working directory is unchanged by the Python launcher, and native outputs
are not automatically copied into a bundle. See the tool's own usage or
upstream documentation for all arguments, including tools without --help.
Existing `lab analyze` and `lab replay` file operations also follow the
checked-out clean revision, retaining their existing bundles and input
checks; legacy explicitly requested fixture campaigns retain their frozen
revision constraints. No new upstream test runner has been added.


## Bundled file analysis

Use `./lab analyze review call.wav`, `./lab analyze trace call.log` or
`./lab replay pcap call.pcap` for existing bundled analyses.
`./lab native-tool` instead preserves direct native output and exit codes.
The older explicit fixture campaigns remain optional and historically pinned.
