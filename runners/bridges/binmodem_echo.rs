// SPDX-License-Identifier: GPL-3.0-or-later
//! ModemLab binary echo adapter for BinModem.
//!
//! SIP sample and PCM codeword handling follows BinModem's
//! upstream modem-sip executable, GPL-3.0-or-later.
//! https://github.com/CasualArclamp/BinModem
//!
//! No changes to the upstream modem implementation are required.

mod fax_document;
mod ppp_dte;
use modem::{Modem, State};
use ppp::{auth::Account, lcp::Auth, link::{Authentication, Link}};
use std::collections::BTreeSet;
use std::io::{Read, Write, ErrorKind};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::{Duration, Instant};

const FS: f64 = 16_000.0;
const DRIVE: f32 = 0.1;
const MAX_QUEUE: usize = 1024 * 1024;

const MODES: &[&str] = &[
    "V90", "V91", "V92", "X2", "K56", "V34",
    "V32", "V32B", "V32T", "V22B",
    "V22B,0,1200,1200", "V21", "B103", "B212", "V23C", "HST", "V26T", "V26B", "B202", "V23S",
    "V26", "V26ALTB", "V33", "HST96",
    "V23C,0,0,600", "V23C,0,0,1200,0,1200", "V23C,0,0,1200,0,75",
    "V23C,0,0,600,0,600", "V23C,0,0,600,0,75",
    "VARC", "VARCQ", "VARCP",
];

#[derive(Default)]
struct Counters {
    rx: u64,
    tx: u64,
    peak_queue: usize,
}

// The originating DTE has separate binary and control
// channels. No Hayes result code enters the DATA stream.

struct CallerIo {
    uri: String,
    data: UnixStream,
    control: UnixStream,
    pending: Vec<u8>,
    hangup_requested: bool,
}

impl CallerIo {
    fn open(
        uri: String,
        data_path: &Path,
        control_path: &Path,
    ) -> Result<Self, String> {
        if !uri.starts_with("sip:") {
            return Err("Invalid SIP destination".into());
        }

        let data = UnixStream::connect(data_path)
            .map_err(|e| format!("DATA socket: {e}"))?;

        let control = UnixStream::connect(control_path)
            .map_err(|e| format!("Control socket: {e}"))?;

        data.set_nonblocking(true)
            .map_err(|e| e.to_string())?;

        control.set_nonblocking(true)
            .map_err(|e| e.to_string())?;

        Ok(Self {
            uri,
            data,
            control,
            pending: Vec::new(),
            hangup_requested: false,
        })
    }

    fn pump(
        &mut self,
        modem: &mut Modem,
        counters: &mut Counters,
    ) -> Result<(), String> {
        let output = modem.take_dte();

        if modem.state() == State::Data {
            if self.pending.len().saturating_add(output.len())
                > MAX_QUEUE
            {
                return Err("Caller output queue exceeded".into());
            }

            counters.rx += output.len() as u64;
            self.pending.extend(output);
        } else if !output.is_empty() {
            eprintln!(
                "terminal: {:?}",
                String::from_utf8_lossy(&output)
            );
        }

        if !self.pending.is_empty() {
            match self.data.write(&self.pending) {
                Ok(0) => {
                    return Err("DATA socket closed".into());
                }
                Ok(n) => {
                    self.pending.drain(..n);
                }
                Err(e) if e.kind() == ErrorKind::WouldBlock => {}
                Err(e) => return Err(e.to_string()),
            }
        }

        let mut control = [0u8; 1];

        match self.control.read(&mut control) {
            Ok(0) => {
                return Err("Control socket closed".into());
            }
            Ok(_) if control[0] == b'H' => {
                if modem.state() != State::Data
                    || self.hangup_requested
                {
                    return Err("Invalid hangup request".into());
                }

                if !self.pending.is_empty() {
                    return Err(
                        "Hangup requested with pending DATA".into()
                    );
                }

                self.hangup_requested = true;

                eprintln!("MODEMLAB_ORIGINATOR_HANGUP");

                modem.hang_up();
            }
            Ok(_) => {
                return Err("Unknown control command".into());
            }
            Err(e) if e.kind() == ErrorKind::WouldBlock => {}
            Err(e) => return Err(e.to_string()),
        }

        if modem.state() == State::Data
            && !self.hangup_requested
        {
            let room = MAX_QUEUE.saturating_sub(modem.queued());
            let mut buffer = [0u8; 4096];
            let count = room.min(buffer.len());

            if count > 0 {
                match self.data.read(&mut buffer[..count]) {
                    Ok(0) => {
                        return Err("DATA socket closed".into());
                    }
                    Ok(n) => {
                        for &byte in &buffer[..n] {
                            modem.feed_dte(byte);
                        }

                        counters.tx += n as u64;
                    }
                    Err(e) if e.kind() == ErrorKind::WouldBlock => {}
                    Err(e) => return Err(e.to_string()),
                }
            }
        }

        counters.peak_queue = counters.peak_queue
            .max(modem.queued())
            .max(self.pending.len());

        Ok(())
    }
}


fn type_at(modem: &mut Modem, command: &str) {
    for byte in command.bytes() {
        modem.feed_dte(byte);
    }

    modem.feed_dte(b'\r');
}

fn command(
    modem: &mut Modem,
    text: &str,
) -> Result<String, String> {
    if modem.state() != State::Command {
        return Err("Modem is not in command state".into());
    }

    type_at(modem, text);

    let output = modem.take_dte();
    let response = String::from_utf8_lossy(&output).into_owned();

    eprintln!("typed: {text}");
    eprint!("{response}");

    if response.lines().last().map(str::trim) != Some("OK") {
        return Err(format!(
            "AT command rejected: {text}: {response:?}"
        ));
    }

    Ok(response)
}

fn configure(
    modem: &mut Modem,
    mode: &str,
    policy: &str,
    answerer: bool,
    link_compression: &str,
    mnp_class: u8,
) -> Result<(), String> {
    command(modem, "ATE0Q0V1")?;

    // With an unspecified maximum rate, the upstream
    // V.8 menu can also offer V.32bis for V22B.
    // Preserve V.8 negotiation, but cap this selection
    // at the maximum V.22bis line rate.
    let selection = if mode == "V22B" {
        "V22B,1,0,2400"
    } else {
        mode
    };

    command(modem, &format!("AT+MS={selection}"))?;

    if mode == "V22B" {
        let response = command(modem, "AT+MS?")?;

        if !response.lines().any(
            |line| line.trim() == "+MS: V22B,1,0,2400"
        ) {
            return Err(format!(
                "Unexpected V.22bis selection: {response:?}"
            ));
        }

        eprintln!("MODEMLAB_V22BIS_CEILING 2400");
    }

    if mode == "V22B,0,1200,1200" {
        let response = command(modem, "AT+MS?")?;

        if !response.lines().any(
            |line| line.trim() == "+MS: V22B,0,1200,1200"
        ) {
            return Err(format!(
                "Unexpected V.22 1200 selection: {response:?}"
            ));
        }

        eprintln!("MODEMLAB_V22_1200_SELECTION 1");
    }

    let expected = match (policy, answerer) {
        ("auto", _) => None,

        // N0 is valid for the originating endpoint.
        ("raw", false) => {
            command(modem, r"AT\N0")?;
            Some("+ES: 1,0,1")
        }

        // The answerer must retain V.42 detection.
        // N0 disables detection and stalls the upstream
        // answerer in the tested revision.
        ("raw", true) => {
            command(modem, "AT+ES=3,0,2")?;
            Some("+ES: 3,0,2")
        }

        ("lapm", _) => {
            command(modem, r"AT\N4")?;
            Some("+ES: 3,3,5")
        }

        ("mnp", _) => {
            command(modem, r"AT\N2")?;
            Some("+ES: 4,4,6")
        }
        _ => return Err("Unsupported error-control policy".into()),
    };

    if let Some(expected) = expected {
        let response = command(modem, "AT+ES?")?;

        if !response.lines().any(|s| s.trim() == expected) {
            return Err("Error-control readback mismatch".into());
        }
    }

    if link_compression != "auto" || policy == "mnp" {
        let (ds, ds44, mnp5) = match (policy, link_compression) {
            ("lapm", "none") | ("mnp", "none") => (0, 0, 0),
            ("lapm", "v42bis") => (3, 0, 0),
            ("lapm", "v44") => (0, 3, 0),
            ("mnp", "mnp5") => (0, 0, 1),
            _ => return Err("Unsupported BinModem compression profile".into()),
        };
        if policy == "mnp" {
            if !(2..=4).contains(&mnp_class) || (mnp5 == 1 && mnp_class != 4) {
                return Err("Invalid native MNP class".into());
            }
            command(modem, &format!("AT+MNP={mnp_class}"))?;
            let readback = command(modem, "AT+MNP?")?;
            if !readback.lines().any(|s| s.trim() == format!("+MNP: {mnp_class}")) {
                return Err("MNP class readback mismatch".into());
            }
        } else if mnp_class != 0 {
            return Err("MNP class supplied for non-MNP link".into());
        }
        command(modem, &format!("AT%C{mnp5}"))?;
        let ds_setting = format!("{ds},0,2048,34");
        let ds44_setting = format!("{ds44},0,0,4096,4096,255,255,12288,12288");
        for (name, setting) in [("DS", ds_setting), ("DS44", ds44_setting)] {
            command(modem, &format!("AT+{name}={setting}"))?;
            let readback = command(modem, &format!("AT+{name}?"))?;
            if !readback.lines().any(|s| s.trim() == format!("+{name}: {setting}")) {
                return Err(format!("{name} readback mismatch"));
            }
        }
    }
    if matches!(policy, "lapm" | "mnp") {
        eprintln!("MODEMLAB_BIN_LINK_CONFIG {policy} {link_compression} {mnp_class}");
    }

    // Explicit native AT commands run before the binary-mode safeguards.
    // Their responses are retained as experiment evidence, including queries.
    if let Ok(extra) = std::env::var("MODEMLAB_BIN_EXTRA_AT") {
        for text in extra.lines() {
            if !text.to_ascii_uppercase().starts_with("AT") ||
                !text.bytes().all(|b| (32..=126).contains(&b)) {
                return Err("Invalid extra native AT command".into());
            }
            let response = command(modem, text)?;
            eprintln!("MODEMLAB_BIN_AT {text}: {response:?}");
        }
    }

    // This endpoint has no interactive terminal. Binary
    // payload must never trigger the Hayes escape detector.
    command(modem, "ATS2=255")?;

    let register = command(modem, "ATS2?")?;

    if !register.lines().any(|s| s.trim() == "255") {
        return Err("S2 verification failed".into());
    }

    // take_dte() combines AT result codes and DATA.
    // Q1 suppresses basic and extended result codes.
    // Native modem state and line notes remain logged.
    type_at(modem, "ATQ1");

    if !modem.take_dte().is_empty() {
        return Err("Unexpected ATQ1 response".into());
    }

    type_at(modem, "AT");

    if !modem.take_dte().is_empty() {
        return Err("AT quiet-mode verification failed".into());
    }

    // Apply the native override after the final AT command.
    // This preserves detection while declining error control.
    if policy == "raw" && answerer {
        modem.set_error_control(false);

        eprintln!("MODEMLAB_EC_METHOD raw-answerer-api");
    } else if policy == "raw" {
        eprintln!("MODEMLAB_EC_METHOD raw-originator-n0");
    } else if policy == "lapm" {
        eprintln!("MODEMLAB_EC_METHOD lapm-n4");
    } else if policy == "mnp" {
        eprintln!("MODEMLAB_EC_METHOD mnp-n2");
    }

    eprintln!("MODEMLAB_EC_POLICY {policy}");

    eprintln!(
        "[OK] Binary DTE configured: S2=255, E0, Q1"
    );

    Ok(())
}

fn protocol_matches(modem: &Modem, policy: &str) -> bool {
    let actual = modem.error_control_detail();

    match policy {
        "auto" => true,
        "raw" => actual == "off",
        "lapm" => matches!(
            actual,
            "V.42, FCS-16" | "V.42, FCS-32"
        ),
        "mnp" => matches!(actual, "MNP 2" | "MNP 3" | "MNP 4" | "MNP 5"),
        _ => false,
    }
}

// External PPP owns DTE bytes; SIP and DSP stay in the native modem.
struct PppIo {
    data: UnixStream,
    pending: Vec<u8>,
    ready: bool,
    ended: bool,
}

impl PppIo {
    fn open(path: &str) -> Result<Self, String> {
        let data = UnixStream::connect(path).map_err(|e| format!("PPP DATA socket: {e}"))?;
        data.set_nonblocking(true).map_err(|e| e.to_string())?;
        Ok(Self { data, pending: Vec::new(), ready: false, ended: false })
    }

    fn pump(&mut self, modem: &mut Modem, counters: &mut Counters) -> Result<(), String> {
        let output = modem.take_dte();
        if modem.state() == State::OnlineCommand {
            return Err("Unexpected online command during PPP".into());
        }
        if modem.state() != State::Data || self.ended {
            return Ok(());
        }
        if !self.ready {
            self.ready = true;
            eprintln!("MODEMLAB_PPP_DTE_READY");
        }
        if self.pending.len().saturating_add(output.len()) > MAX_QUEUE {
            return Err("PPP output queue exceeded".into());
        }
        counters.rx += output.len() as u64;
        self.pending.extend(output);
        if !self.pending.is_empty() {
            match self.data.write(&self.pending) {
                Ok(0) => return Err("PPP DATA write closed".into()),
                Ok(n) => { self.pending.drain(..n); }
                Err(e) if e.kind() == ErrorKind::WouldBlock || e.kind() == ErrorKind::Interrupted => {}
                Err(e) => return Err(e.to_string()),
            }
        }
        let mut buffer = [0u8; 4096];
        let count = MAX_QUEUE.saturating_sub(modem.queued()).min(buffer.len());
        if count > 0 {
            match self.data.read(&mut buffer[..count]) {
                Ok(0) => {
                    self.ended = true;
                    modem.hang_up();
                }
                Ok(n) => {
                    for &byte in &buffer[..n] { modem.feed_dte(byte); }
                    counters.tx += n as u64;
                }
                Err(e) if e.kind() == ErrorKind::WouldBlock || e.kind() == ErrorKind::Interrupted => {}
                Err(e) => return Err(e.to_string()),
            }
        }
        counters.peak_queue = counters.peak_queue.max(modem.queued()).max(self.pending.len());
        Ok(())
    }
}

fn echo_data(
    modem: &mut Modem,
    counters: &mut Counters,
) -> Result<(), String> {
    let state = modem.state();
    let output = modem.take_dte();

    if state == State::OnlineCommand {
        return Err("Unexpected online command state".into());
    }

    if state != State::Data {
        if !output.is_empty() {
            eprintln!(
                "terminal: {:?}",
                String::from_utf8_lossy(&output)
            );
        }

        return Ok(());
    }

    counters.rx += output.len() as u64;

    let queued = modem.queued();

    if queued.saturating_add(output.len()) > MAX_QUEUE {
        return Err("Binary echo queue limit exceeded".into());
    }

    for byte in output {
        modem.feed_dte(byte);
        counters.tx += 1;
    }

    counters.peak_queue = counters
        .peak_queue
        .max(modem.queued());

    Ok(())
}

// Bounded, loopback laboratory profiles, not a public dial-in service.
// PPP framing, authentication, IPCP and ICMP all belong to the upstream.
const PPP_SERVER: [u8; 4] = [10, 77, 0, 1];
const PPP_CLIENT: [u8; 4] = [10, 77, 0, 2];
const PPP_ID: u16 = 0x4d4c;
fn ping_payload(seq: u16) -> Vec<u8> {
    (0..96).map(|i| (i as u8).wrapping_mul(37).wrapping_add(seq as u8)).collect()
}

enum Terminal {
    Calling(login::Script),
    Serving(login::Server),
}
enum Web {
    Calling(proxy::Client),
    Serving(proxy::Server),
}

// The native proxy's test-only reach_anywhere() is permitted only on a
// network namespace with no interfaces other than loopback.
fn isolated_loopback() -> bool {
    std::fs::read_to_string("/proc/net/dev").is_ok_and(|s| {
        let names: Vec<_> = s.lines().filter_map(|l| l.split_once(':'))
            .map(|(name, _)| name.trim()).collect();
        names == ["lo"]
    })
}

struct Network {
    profile: String,
    caller: bool,
    link: Link,
    terminal: Option<Terminal>,
    terminal_verified: bool,
    web: Option<Web>,
    tcp_rx: usize,
    tcp_tx: usize,
    started: bool,
    up: bool,
    authenticated: bool,
    refused: bool,
    sent: u16,
    seen: BTreeSet<u16>,
    last_tick: Instant,
    complete_at: Option<Instant>,
    hangup: bool,
}

impl Network {
    fn new(profile: &str, caller: bool) -> Result<Self, String> {
        if !matches!(profile, "chap" | "pap" | "reject" | "terminal" | "http") {
            return Err("Unsupported PPP laboratory profile".into());
        }
        if profile == "http" && !isolated_loopback() {
            return Err("HTTP test requires an isolated loopback-only network namespace".into());
        }
        let password = if profile == "pap" { "" } else { "modemlab-test" };
        let seed = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH).map_err(|e| e.to_string())?
            .as_nanos() as u64 ^ u64::from(std::process::id());
        let link = if caller {
            let offered = if profile == "reject" { "wrong-test-password" } else { password };
            Link::with_authentication([0; 4], [0; 4], Authentication {
                account: Some(Account::new("lab", offered)), ..Authentication::default()
            })
        } else {
            Link::with_authentication(PPP_SERVER, PPP_CLIENT, Authentication {
                callers: (profile != "terminal").then(|| vec![Account::new("lab", password)]),
                name: "modemlab".into(), seed, ..Authentication::default()
            })
        };
        let terminal = if profile == "terminal" {
            let account = Account::new("lab", password);
            Some(if caller {
                Terminal::Calling(login::Script::new(account, "ppp"))
            } else {
                Terminal::Serving(login::Server::new(login::server::Config {
                    accounts: vec![account], ..login::server::Config::default()
                }))
            })
        } else { None };
        Ok(Self {
            profile: profile.into(), caller, link, terminal, terminal_verified: false,
            web: None, tcp_rx: 0, tcp_tx: 0, started: false, up: false,
            authenticated: false, refused: false, sent: 0, seen: BTreeSet::new(),
            last_tick: Instant::now(), complete_at: None, hangup: false,
        })
    }

    fn passed(&self) -> bool {
        if self.profile == "reject" {
            self.started && self.refused && !self.up && self.seen.is_empty()
        } else {
            self.up && self.authenticated && self.seen.len() == 3
                && (self.profile != "terminal" || self.terminal_verified)
                && (self.profile != "http" || (self.tcp_rx > 0 && self.tcp_tx > 0
                    && (!self.caller || std::fs::read_to_string("http-verified").is_ok_and(|s| s == "verified\n"))))
        }
    }

    fn pump_terminal(&mut self, modem: &mut Modem, counters: &mut Counters,
                     input: &[u8], ms: u32) -> Result<(), String> {
        let mut early = None;
        let output = match self.terminal.as_mut().ok_or("Missing login state")? {
            Terminal::Calling(script) => {
                script.feed(input);
                script.tick(ms);
                let output = script.take_output();
                match script.take_outcome() {
                    Some(login::script::Outcome::Ppp { early: bytes }) => early = Some(bytes),
                    Some(login::script::Outcome::Failed(_)) => return Err("Terminal login script refused".into()),
                    None => {}
                }
                output
            }
            Terminal::Serving(server) => {
                server.feed(input);
                server.tick(ms);
                let output = server.take_output();
                match server.take_outcome() {
                    Some(login::server::Outcome::Ppp { user, early: bytes }) => {
                        if user.as_deref() != Some("lab") {
                            return Err("Terminal authentication not established".into());
                        }
                        early = Some(bytes);
                    }
                    Some(login::server::Outcome::HangUp(_)) => return Err("Terminal server hung up".into()),
                    None => {}
                }
                output
            }
        };
        if modem.queued().saturating_add(output.len()) > MAX_QUEUE {
            return Err("Terminal output queue exceeded".into());
        }
        counters.tx += output.len() as u64;
        for byte in output { modem.feed_dte(byte); }
        if let Some(bytes) = early {
            self.terminal = None;
            self.terminal_verified = true;
            self.link.open();
            self.link.feed(&bytes);
            eprintln!("MODEMLAB_TERMINAL_LOGIN");
        }
        Ok(())
    }

    fn pump_web(&mut self, modem: &Modem, ms: u32) -> Result<(), String> {
        if self.profile != "http" || !self.link.up() { return Ok(()); }
        if self.web.is_none() {
            let (mru_in, mru_out) = self.link.mru();
            self.web = Some(if self.caller {
                let mut client = proxy::Client::routed("127.0.0.1:0", PPP_CLIENT,
                    PPP_SERVER, 0x4d4c_0123, proxy::Route::FarEnd)?;
                client.size_for_link(mru_in, mru_out);
                eprintln!("MODEMLAB_PROXY_READY {}", client.bound());
                Web::Calling(client)
            } else {
                if !isolated_loopback() { return Err("Proxy isolation lost".into()); }
                let mut server = proxy::Server::new(PPP_SERVER, 0x4d4c_0321);
                server.reach_anywhere();
                server.size_for_link(mru_in, mru_out);
                Web::Serving(server)
            });
        }
        let carried = self.link.take_carried();
        let room = self.link.room_for(modem.transmit_rate().unwrap_or(2400));
        let hears = modem.rate().unwrap_or(2400);
        let outgoing = match self.web.as_mut().ok_or("Missing proxy state")? {
            Web::Calling(client) => {
                for d in carried {
                    if d.protocol == ppp::ip::PROTOCOL_TCP {
                        self.tcp_rx += 1;
                        client.deliver(d.from, d.to, &d.payload);
                    }
                }
                client.pace(room, hears);
                client.tick(ms);
                client.take_outgoing()
            }
            Web::Serving(server) => {
                for d in carried {
                    if d.protocol == ppp::ip::PROTOCOL_TCP {
                        self.tcp_rx += 1;
                        server.deliver(d.from, d.to, &d.payload);
                    }
                }
                server.pace(room, hears);
                server.tick(ms);
                server.take_outgoing()
            }
        };
        for out in outgoing {
            if !self.link.send_to(out.to, ppp::ip::PROTOCOL_TCP, &out.payload) {
                return Err("Native proxy TCP segment rejected by PPP".into());
            }
            self.tcp_tx += 1;
        }
        Ok(())
    }

    fn pump(&mut self, modem: &mut Modem, counters: &mut Counters) -> Result<(), String> {
        let input = modem.take_dte();
        if modem.state() != State::Data {
            return Ok(());
        }
        if !self.started {
            self.started = true;
            if self.terminal.is_none() { self.link.open(); }
            self.last_tick = Instant::now();
            eprintln!("MODEMLAB_PPP_STARTED");
        }
        counters.rx += input.len() as u64;
        let ms = self.last_tick.elapsed().as_millis().min(1000) as u32;
        if ms > 0 { self.last_tick = Instant::now(); }
        if self.terminal.is_some() {
            return self.pump_terminal(modem, counters, &input, ms);
        }
        self.link.feed(&input);
        if ms > 0 { self.link.tick(ms); }
        if self.link.up() && !self.up {
            self.up = true;
            let expected = if self.caller { (PPP_CLIENT, PPP_SERVER) } else { (PPP_SERVER, PPP_CLIENT) };
            let auth = if self.caller { self.link.proved_with() } else { self.link.checked_with() };
            let wanted = if self.profile == "pap" { Auth::Pap } else { Auth::ChapMd5 };
            self.authenticated = self.link.addresses() == expected &&
                if self.profile == "terminal" {
                    self.terminal_verified && auth.is_none()
                } else {
                    auth == Some(wanted) && (self.caller || self.link.who() == Some("lab"))
                };
            if !self.authenticated || self.profile == "reject" {
                return Err("Unexpected PPP address or authentication outcome".into());
            }
            if self.profile == "terminal" {
                eprintln!("MODEMLAB_PPP_UP {:?} {:?} Terminal", expected.0, expected.1);
            } else {
                eprintln!("MODEMLAB_PPP_UP {:?} {:?} {:?}", expected.0, expected.1, wanted);
            }
        }
        for packet in self.link.take_arrived() {
            let e = packet.echo;
            let expected = if self.caller { (PPP_SERVER, PPP_CLIENT) } else { (PPP_CLIENT, PPP_SERVER) };
            if (packet.from, packet.to) != expected || e.reply != self.caller ||
                e.id != PPP_ID || !(1..=3).contains(&e.sequence) ||
                e.payload != ping_payload(e.sequence) {
                return Err("Unexpected ICMP data".into());
            }
            if self.seen.insert(e.sequence) {
                eprintln!("MODEMLAB_PPP_ECHO {}", e.sequence);
            }
        }
        if self.caller && self.link.up() && self.sent < 3 && usize::from(self.sent) == self.seen.len() {
            let seq = self.sent + 1;
            if self.link.ping(PPP_ID, seq, &ping_payload(seq)) {
                self.sent = seq;
            }
        }
        if self.link.ended() && self.profile == "reject" && !self.up {
            let why = self.link.trouble().unwrap_or_default();
            if why.contains(if self.caller { "did not accept" } else { "not right" }) && !self.refused {
                self.refused = true;
                eprintln!("MODEMLAB_PPP_REFUSED");
            }
        }
        self.pump_web(modem, ms)?;
        // Do not outrun the modem or discard pending native frames.
        let room = 4096usize.saturating_sub(modem.queued());
        let output = self.link.take_line_upto(room);
        counters.tx += output.len() as u64;
        for byte in output { modem.feed_dte(byte); }
        counters.peak_queue = counters.peak_queue.max(modem.queued());
        if self.caller && self.passed() {
            let at = self.complete_at.get_or_insert_with(Instant::now);
            if !self.hangup && at.elapsed() >= Duration::from_secs(2) &&
                self.link.waiting_octets() == 0 && modem.queued() == 0 {
                self.hangup = true;
                eprintln!("MODEMLAB_PPP_HANGUP");
                modem.hang_up();
            }
        }
        Ok(())
    }
}

fn run(
    accounts: &Path,
    mode: &str,
    seconds: f64,
    hold: f64,
    result_path: &Path,
    record: Option<&Path>,
    mut caller: Option<CallerIo>,
    network_destination: Option<String>,
) -> Result<bool, String> {
    let mut modem = Modem::new(FS);

    let policy = std::env::var("MODEMLAB_BINMODEM_EC")
        .unwrap_or_else(|_| "auto".to_owned());

    let is_originator = caller.is_some() || network_destination.is_some();
    let profile = std::env::var("MODEMLAB_PPP_PROFILE").unwrap_or_default();
    let mut network = if profile.is_empty() {
        if network_destination.is_some() { return Err("PPP profile required".into()); }
        None
    } else {
        if caller.is_some() || policy != "auto" || !matches!(mode, "V34" | "V22B") {
            return Err("PPP requires native laboratory mode, V.34/V.22bis and auto EC".into());
        }
        Some(Network::new(&profile, is_originator)?)
    };
    let mut external_ppp = match std::env::var("MODEMLAB_PPP_DATA_SOCKET") {
        Ok(path) if !path.is_empty() => {
            if is_originator || network.is_some() {
                return Err("External PPP is answerer-only".into());
            }
            Some(PppIo::open(&path)?)
        }
        _ => None,
    };
    let link_compression = std::env::var("MODEMLAB_BIN_LINK_COMPRESSION").unwrap_or_else(|_| "auto".to_owned());
    let mnp_class = std::env::var("MODEMLAB_BIN_LINK_CLASS").unwrap_or_else(|_| "0".to_owned()).parse::<u8>().map_err(|_| "Invalid MNP class")?;
    configure(&mut modem, mode, &policy, !is_originator, &link_compression, mnp_class)?;

    let accounts = sip::Account::load(accounts)
        .map_err(|e| format!("{e}"))?;

    let account = accounts
        .into_iter()
        .find(|a| a.name == "modemlab")
        .ok_or("No modemlab SIP account")?;

    let line = sip::Line::open(account, FS)
        .map_err(|e| format!("{e}"))?;

    let started = Instant::now();

    let note = |text: &str| {
        eprintln!(
            "[{:7.2}] {text}",
            started.elapsed().as_secs_f64()
        );
    };

    let mut counters = Counters::default();

    let mut varc_transport_reported = false;
    let mut from_line = Vec::<f32>::with_capacity(4096);
    let mut from_network = Vec::<f32>::with_capacity(2048);
    let mut to_line = Vec::<f32>::with_capacity(4096);

    let mut recording = Vec::<f32>::new();

    let mut previous_state = State::Command;
    let mut previous_phase = "";

    let mut answered = false;
    let mut call_active = false;
    let mut had_the_call = false;
    let mut asked_to_hang_up = false;

    let mut connected_at: Option<Instant> = None;
    let mut over_at: Option<Instant> = None;

    let mut connect = String::new();
    let mut standard = "";
    let mut error_control = "";
    let mut compression = "";
    let mut rx_rate = 0u32;
    let mut tx_rate = 0u32;
    let mut damaged_frames = 0u64;
    let mut undecodable_streams = 0u64;

    let mut termination = "runtime_timeout";
    let mut failure: Option<String> = None;

    if let Some(uri) = network_destination.as_deref().or_else(|| caller.as_ref().map(|io| io.uri.as_str())) {
        eprintln!("MODEMLAB_ORIGINATOR_READY");

        type_at(
            &mut modem,
            &format!("ATD {uri}"),
        );

        let destination = modem.take_dial_request()
            .ok_or("Native modem rejected dial request")?;

        line.dial(&destination);
    } else {
        eprintln!("MODEMLAB_ECHO_READY");
    }

    loop {
        for text in line.poll() {
            note(&text);

            if !is_originator
                && !answered
                && over_at.is_none()
                && text.contains("ATA to answer")
            {
                answered = true;
                note("typed: ATA");
                type_at(&mut modem, "ATA");
            }
        }

        if modem.take_answer_request() {
            line.answer();
        }

        // Preserve the normal upstream SIP integration.
        modem.serve_t38(&line);

        let was_active = call_active;

        call_active = line.up()
            || sip::ua::state::is_a_call(
                &line.status().call
            );

        let busy = modem.state() != State::Command;

        if busy && call_active {
            had_the_call = true;
        }

        if was_active && !call_active && busy {
            note("the call is over; telling the modem");
            modem.carrier_lost();

        } else if call_active
            && !busy
            && had_the_call
            && !asked_to_hang_up
        {
            note("the modem has hung up; ending the call");
            line.hang_up();
            asked_to_hang_up = true;
        }

        if !call_active {
            if had_the_call && over_at.is_none() {
                over_at = Some(Instant::now());
            }

            had_the_call = false;
            asked_to_hang_up = false;
        }

        from_line.clear();
        from_network.clear();

        line.receive_both(
            &mut from_line,
            &mut from_network,
        );

        if from_line.is_empty() {
            std::thread::sleep(
                Duration::from_millis(2)
            );

        } else {
            let levels: Vec<f64> = from_network
                .iter()
                .map(|level| f64::from(*level))
                .collect();

            to_line.clear();

            // V.ARC uses the network's own sample clock.
            // Based on pinned BinModem modem-sip.rs.
            if modem.varc_wanted().is_some() {
                let rate = if line.linear() {
                    modem.varc_exact_line(true);
                    line.linear_rate()
                } else {
                    modem.varc_codeword_line(Some(line.a_law()));
                    8000.0
                };

                if !varc_transport_reported {
                    note(&format!(
                        "MODEMLAB_VARC_TRANSPORT {} {rate}",
                        if line.linear() {
                            "linear"
                        } else if line.a_law() {
                            "alaw"
                        } else {
                            "mulaw"
                        }
                    ));
                    varc_transport_reported = true;
                }

                let mut exact: Vec<f32> =
                    Vec::with_capacity(levels.len());

                for &level in &levels {
                    let mut out = [0.0];

                    modem.varc_step(
                        rate, &[level], &mut out
                    );

                    exact.push(out[0] as f32);
                }

                // Preserve exact codewords. Never apply DRIVE.
                line.transmit_exact(&exact);

                // The optional diagnostic WAV runs at the
                // conventional local sample rate. Align its
                // output samples to the local audio clock.
                // This affects recording only, not RTP.
                if !exact.is_empty() {
                    for i in 0..from_line.len() {
                        let index = i * exact.len()
                            / from_line.len();

                        to_line.push(exact[index]);
                    }
                }
            } else {
                // Same digital PCM path as upstream modem-sip.
                // Do not scale exact G.711 or V.92 levels.
                let network_levels = line.carries_network_levels();

                modem.set_network_a_law(line.a_law());

                if network_levels {
                    modem.give_network_levels(&levels);
                }

                for &sample in &from_line {
                    let sent = modem.step(
                        f64::from(sample)
                    ) as f32;

                    let drive = if modem.exact_levels() {
                        1.0
                    } else {
                        DRIVE
                    };

                    to_line.push(sent * drive);
                }

                match modem.take_network_levels() {
                    Some(levels) if network_levels => {
                        let levels: Vec<f32> = levels
                            .iter()
                            .map(|level| *level as f32)
                            .collect();

                        line.transmit_exact(&levels);
                    }

                    _ => line.transmit(&to_line),
                }
            }

            if record.is_some() {
                for (&heard, &sent) in
                    from_line.iter().zip(to_line.iter())
                {
                    recording.push(heard);
                    recording.push(sent);
                }
            }
        }

        if modem.state() == State::Data
            && !protocol_matches(&modem, &policy)
        {
            let actual = modem.error_control_detail();

            note(&format!(
                "Error-control policy mismatch: {policy}, {actual}"
            ));

            failure = Some(
                "Negotiated protocol violates policy".into()
            );

            termination = "echo_error";

            modem.hang_up();
            line.hang_up();

            std::thread::sleep(
                Duration::from_millis(300)
            );

            break;
        }

        let dte_result = if let Some(session) = network.as_mut() {
            session.pump(&mut modem, &mut counters)
        } else if let Some(session) = external_ppp.as_mut() {
            session.pump(&mut modem, &mut counters)
        } else {
            match caller.as_mut() {
                Some(originator) => originator.pump(&mut modem, &mut counters),
                None => echo_data(&mut modem, &mut counters),
            }
        };

        if let Err(error) = dte_result {
            note(&error);

            failure = Some(error);
            termination = "echo_error";

            modem.hang_up();
            line.hang_up();

            std::thread::sleep(
                Duration::from_millis(300)
            );

            break;
        }

        for text in modem.take_line_notes() {
            note(&format!("  line: {text}"));
        }

        if modem.line_phase() != previous_phase {
            previous_phase = modem.line_phase();

            note(&format!(
                "phase: {previous_phase}"
            ));
        }

        if modem.state() == State::Data {
            rx_rate = modem.rate().unwrap_or(0);

            tx_rate = modem
                .transmit_rate()
                .unwrap_or(0);

            standard = modem.standard();
            error_control = modem.error_control_detail();

            compression = modem
                .compression_name()
                .unwrap_or("none");

            damaged_frames = modem.damaged_frames();

            undecodable_streams =
                modem.undecodable_streams();

            if connected_at.is_none() {
                connected_at = Some(Instant::now());

                connect = format!(
                    "CONNECT {rx_rate}/{tx_rate} {standard}"
                );

                note(&connect);
                if mode == "V92" {
                    eprintln!("MODEMLAB_V92_TRAINING quick={} short2={}",
                              u8::from(modem.quick_connected().is_some()),
                              u8::from(modem.short_phase2()));
                }

                if modem.varc_wanted().is_some() {
                    note(&format!(
                        "MODEMLAB_VARC_NATIVE_ARQ {}",
                        modem.error_controlled()
                    ));
                }

                note(&format!(
                    "error control: {error_control}; \
                     compression: {compression}"
                ));
            }
        }

        if modem.state() != previous_state {
            previous_state = modem.state();

            note(&format!(
                "modem: {previous_state:?}"
            ));
        }

        if over_at.is_some_and(
            |at| at.elapsed() >= Duration::from_secs(1)
        ) {
            termination = "call_ended";
            break;
        }

        if connected_at.is_some_and(
            |at| at.elapsed().as_secs_f64() >= hold
        ) {
            note("hold timeout");

            termination = "hold_timeout";

            modem.hang_up();
            line.hang_up();

            std::thread::sleep(
                Duration::from_millis(300)
            );

            break;
        }

        if started.elapsed().as_secs_f64() >= seconds {
            note("runtime timeout");

            modem.hang_up();
            line.hang_up();

            std::thread::sleep(
                Duration::from_millis(300)
            );

            break;
        }
    }

    if let Some(path) = record {
        match line::wav::write_channels(
            path,
            &recording,
            2,
            FS as u32,
        ) {
            Ok(()) => {
                note(&format!(
                    "kept {:.1} s as {}",
                    recording.len() as f64 / 2.0 / FS,
                    path.display()
                ));
            }

            Err(error) => {
                note(&format!(
                    "could not write recording: {error}"
                ));
            }
        }
    }

    let connected = connected_at.is_some();

    let caller_hangup_ok = caller.as_ref().map_or(
        true,
        |originator| {
            originator.hangup_requested
                && originator.pending.is_empty()
        },
    );

    let success = connected
        && termination == "call_ended"
        && failure.is_none()
        && network.as_ref().map_or((external_ppp.is_some() || counters.rx == counters.tx) && caller_hangup_ok,
             |session| session.passed() && (!session.caller || session.hangup));
    if let Some(session) = network.as_ref() {
        if session.profile == "http" {
            eprintln!("MODEMLAB_PROXY_TCP rx={} tx={}", session.tcp_rx, session.tcp_tx);
        }
        eprintln!("MODEMLAB_PPP_FINAL started={} up={} auth={} refused={} echoes={} hangup={} passed={}",
            session.started, session.up, session.authenticated, session.refused,
            session.seen.len(), session.hangup, session.passed());
    }

    let connect_json = if connected {
        format!("{connect:?}")
    } else {
        "null".to_owned()
    };

    // All strings here are controlled ASCII status values
    // or standard names provided by the modem library.
    let result = format!(
        concat!(
            "{{\n",
            "  \"ready\": true,\n",
            "  \"connected\": {},\n",
            "  \"success\": {},\n",
            "  \"termination\": {:?},\n",
            "  \"connect\": {},\n",
            "  \"standard\": {:?},\n",
            "  \"rx_rate\": {},\n",
            "  \"tx_rate\": {},\n",
            "  \"error_control\": {:?},\n",
            "  \"compression\": {:?},\n",
            "  \"rx_bytes\": {},\n",
            "  \"tx_bytes\": {},\n",
            "  \"peak_queue_bytes\": {},\n",
            "  \"damaged_frames\": {},\n",
            "  \"undecodable_streams\": {},\n",
            "  \"elapsed_seconds\": {:.3}\n",
            "}}\n"
        ),
        connected,
        success,
        termination,
        connect_json,
        standard,
        rx_rate,
        tx_rate,
        error_control,
        compression,
        counters.rx,
        counters.tx,
        counters.peak_queue,
        damaged_frames,
        undecodable_streams,
        started.elapsed().as_secs_f64(),
    );

    std::fs::write(result_path, result)
        .map_err(|e| format!("{e}"))?;

    note(&format!(
        "echo: RX={} TX={}; termination={termination}",
        counters.rx,
        counters.tx
    ));

    note(&format!(
        "line: {:?}",
        line.stats()
    ));

    Ok(success)
}

fn binary_pair(
    mode: &str,
    policy: &str,
) -> Result<(), String> {
    let mut caller = Modem::new(FS);
    let mut host = Modem::new(FS);

    configure(&mut caller, mode, policy, false, "auto", 0)?;
    configure(&mut host, mode, policy, true, "auto", 0)?;

    type_at(&mut host, "ATA");
    type_at(&mut caller, "ATD5551234");

    let mut expected = b"+++".to_vec();

    expected.extend(0..=255u8);

    expected.extend_from_slice(
        b"\r\nCONNECT 56000\r\nOK\r\n+++"
    );

    let mut received = Vec::<u8>::new();

    let mut counters = Counters::default();

    let mut caller_sample = 0.0;
    let mut host_sample = 0.0;

    let mut connected_at: Option<usize> = None;
    let mut escape_sent_at: Option<usize> = None;

    let mut remaining_sent = false;

    for index in 0..(60.0 * FS) as usize {
        let a = caller_sample;
        let b = host_sample;

        caller_sample = caller.step(b);
        host_sample = host.step(a);

        echo_data(&mut host, &mut counters)?;

        let output = caller.take_dte();

        if caller.state() == State::Data {
            received.extend(output);
        }

        if escape_sent_at.is_none()
            && (
                !received.is_empty()
                || counters.rx != 0
            )
        {
            return Err(format!(
                "{mode}/{policy}: unsolicited DATA before payload;                  caller={}, host={}",
                received.len(),
                counters.rx
            ));
        }

        if !expected.starts_with(&received) {
            return Err(format!(
                "{mode}: binary mismatch after {} bytes",
                received.len()
            ));
        }

        let both_up =
            caller.state() == State::Data
            && host.state() == State::Data;

        if both_up {
            let at = *connected_at.get_or_insert(index);

            if escape_sent_at.is_none()
                && index - at >= (2.0 * FS) as usize
            {
                for &byte in b"+++" {
                    caller.feed_dte(byte);
                }

                escape_sent_at = Some(index);
            }

            if !remaining_sent
                && received.len() == 3
                && escape_sent_at.is_some_and(
                    |at| index - at >= (3.0 * FS) as usize
                )
            {
                // The guarded +++ must have crossed both
                // modem endpoints as ordinary binary DATA.
                for &byte in &expected[3..] {
                    caller.feed_dte(byte);
                }

                remaining_sent = true;
            }

            if remaining_sent && received == expected {
                for endpoint in [&caller, &host] {
                    if !protocol_matches(endpoint, policy) {
                        return Err(format!(
                            "Protocol mismatch: {policy}, {}",
                            endpoint.error_control_detail()
                        ));
                    }
                }

                eprintln!(
                    "protocol: caller={}, host={}",
                    caller.error_control_detail(),
                    host.error_control_detail()
                );
                if counters.rx != expected.len() as u64
                    || counters.tx != expected.len() as u64
                {
                    return Err(
                        "Echo counter mismatch".into()
                    );
                }

                eprintln!(
                    "[OK] {mode}: {} binary bytes verified",
                    received.len()
                );

                return Ok(());
            }

        } else if connected_at.is_some() {
            return Err(format!(
                "{mode}: carrier lost during binary test"
            ));
        }
    }

    Err(format!(
        "{mode}: binary test timeout; \
         received={}/{}; caller={:?}; host={:?}",
        received.len(),
        expected.len(),
        caller.state(),
        host.state()
    ))
}

fn selftest() -> Result<bool, String> {
    let tests = [
        ("v21_binary_echo", "V21", "auto"),
        (
            "v32_binary_echo",
            "V32,0,9600,9600",
            "auto"
        ),
        (
            "v32_raw_echo",
            "V32,0,9600,9600",
            "raw"
        ),
        (
            "v32_lapm_echo",
            "V32,0,9600,9600",
            "lapm"
        ),
        ("v34_raw_echo", "V34", "raw"),
    ];

    let mut passed = true;

    for (name, mode, policy) in tests {
        match binary_pair(mode, policy) {
            Ok(()) => println!("[PASS] {name}"),

            Err(error) => {
                eprintln!("[FAIL] {name}: {error}");
                passed = false;
            }
        }
    }

    Ok(passed)
}

fn main_result() -> Result<bool, String> {
    let mut args: Vec<String> =
        std::env::args().skip(1).collect();

    if args.first().map(String::as_str) == Some("--ppp-dte") {
        return ppp_dte::run(&args[1..]);
    }
    if args.first().map(String::as_str) == Some("--fax-external-t38") {
        return fax_document::external_t38(&args[1..]);
    }
    if args.first().map(String::as_str) == Some("--fax-external") {
        return fax_document::external(&args[1..]);
    }
    if args.first().map(String::as_str) == Some("--fax-document") {
        return fax_document::run(&args[1..]);
    }

    if args.len() == 1 && args[0] == "--selftest" {
        return selftest();
    }

    let network_destination = if args.first().map(String::as_str) == Some("--ppp-originate") {
        if args.len() != 7 && args.len() != 8 { return Err("Invalid PPP originator arguments".into()); }
        let uri = args[1].clone();
        if !uri.starts_with("sip:") { return Err("Invalid PPP destination".into()); }
        args.drain(..2);
        Some(uri)
    } else { None };

    let caller = if args.first().map(String::as_str)
        == Some("--originate")
    {
        if args.len() != 9 && args.len() != 10 {
            return Err(
                "Usage: --originate URI DATA_SOCKET CONTROL_SOCKET                  ACCOUNTS MODE SECONDS HOLD RESULT [WAV]".into()
            );
        }

        let originator = CallerIo::open(
            args[1].clone(),
            Path::new(&args[2]),
            Path::new(&args[3]),
        )?;

        args.drain(..4);

        Some(originator)
    } else {
        None
    };

    if args.len() != 5 && args.len() != 6 {
        return Err(
            "Usage: modemlab-binmodem-echo \
             ACCOUNTS MODE SECONDS HOLD RESULT [WAV]"
                .into()
        );
    }

    let accounts = PathBuf::from(&args[0]);
    let mode = args[1].as_str();

    if !MODES.contains(&mode) {
        return Err(format!("Unsupported mode: {mode}"));
    }

    let seconds: f64 = args[2]
        .parse()
        .map_err(|_| "Invalid runtime")?;

    let hold: f64 = args[3]
        .parse()
        .map_err(|_| "Invalid hold duration")?;

    if !seconds.is_finite()
        || !hold.is_finite()
        || seconds <= 0.0
        || hold <= 0.0
    {
        return Err("Durations must be positive".into());
    }

    run(
        &accounts,
        mode,
        seconds,
        hold,
        Path::new(&args[4]),
        args.get(5).map(|s| Path::new(s)),
        caller,
        network_destination,
    )
}

fn main() -> ExitCode {
    match main_result() {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,

        Err(error) => {
            eprintln!("[ERROR] {error}");
            ExitCode::FAILURE
        }
    }
}
