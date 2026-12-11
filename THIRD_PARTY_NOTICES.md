# Third-party notices and licensing

## ModemLab

The original, independently implemented ModemLab infrastructure
and documentation are licensed under the MIT License unless
otherwise indicated.

The root MIT License does not relicense upstream projects,
third-party code, or the separately licensed adapters below.

## Separately licensed adapters

### libv90modem bridge

- File: `runners/bridges/libv90_bridge.c`
- License: GPL-2.0-only
- License text: [GPL-2.0-only](LICENSES/GPL-2.0-only.txt)
- Upstream: https://github.com/v9x-labs/libv90modem

This adapter links against the upstream libv90modem library.

### BinModem binary echo adapter

- File: `runners/bridges/binmodem_echo.rs`
- License: GPL-3.0-or-later
- License text: [GPL-3.0-or-later](LICENSES/GPL-3.0-or-later.txt)
- Upstream: https://github.com/CasualArclamp/BinModem

The SIP sample and PCM codeword handling follows the upstream
modem-sip implementation. The adapter retains the applicable
upstream licensing terms.

### Native document and PPP adapters

- `runners/bridges/fax_document.rs` and `runners/bridges/ppp_dte.rs`: GPL-3.0-or-later, see [license](LICENSES/GPL-3.0-or-later.txt). They use the pinned BinModem crates; the fax call loop follows the upstream `crates/modem/tests/t38_pair.rs`.
- `runners/bridges/dmodem_fax_document.cpp` and `runners/bridges/dmodem_fax_pcm.cpp`: AGPL-3.0-only, see [license](LICENSES/AGPL-3.0-only.txt). They link against the pinned D-Modem native fax API.

The original native algorithms are not relicensed or reimplemented by these adapters.

## Upstream modem implementations

ModemLab integrates the following independently maintained
projects through Git submodules.

| Project | Declared upstream license |
| --- | --- |
| [v90modem](https://github.com/cryan209/v90modem) | GPL-2.0, as declared in the upstream README |
| [D-Modem](https://github.com/D-Modem/D-Modem) | GNU AGPL v3 |
| [libv90modem](https://github.com/v9x-labs/libv90modem) | GPL-2.0 |
| [BinModem](https://github.com/CasualArclamp/BinModem) | GPL-3.0-or-later |

Consult each pinned upstream revision for its complete
license, copyright notices and additional terms.

ModemLab does not claim ownership of upstream implementations.
Upstream source files and build systems remain unmodified.

## Additional dependencies

ModemLab may use Python packages, Rust crates, native libraries,
Asterisk, PJSIP, SpanDSP, tcpdump and other system utilities.

These components retain their respective licenses and copyright
notices. Consult their original distributions for complete terms.

The project builds modem executables locally. ModemLab source releases do not bundle precompiled modem binaries.

Anyone distributing compiled or combined works is responsible
for complying with all applicable license obligations.

## Trademarks

Product and manufacturer names are used to identify tested
hardware and software. ModemLab is an independent project and
does not imply endorsement by those manufacturers or developers.
