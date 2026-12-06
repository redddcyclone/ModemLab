// SPDX-License-Identifier: GPL-3.0-or-later
//! ModemLab binary echo adapter for BinModem.
//!
//! SIP sample and PCM codeword handling follows BinModem's
//! upstream modem-sip executable, GPL-3.0-or-later.
//! https://github.com/CasualArclamp/BinModem
//!
//! No changes to the upstream modem implementation are required.

use modem::{Modem, State};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::{Duration, Instant};

const FS: f64 = 16_000.0;
const DRIVE: f32 = 0.1;
const MAX_QUEUE: usize = 1024 * 1024;

const MODES: &[&str] = &[
    "V90", "V92", "X2", "K56", "V34",
    "V32", "V22B", "V21", "HST",
];

#[derive(Default)]
struct Counters {
    rx: u64,
    tx: u64,
    peak_queue: usize,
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
) -> Result<(), String> {
    command(modem, "ATE0Q0V1")?;
    command(modem, &format!("AT+MS={mode}"))?;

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

        _ => return Err("Unsupported error-control policy".into()),
    };

    if let Some(expected) = expected {
        let response = command(modem, "AT+ES?")?;

        if !response.lines().any(|s| s.trim() == expected) {
            return Err("Error-control readback mismatch".into());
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
        _ => false,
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

fn run(
    accounts: &Path,
    mode: &str,
    seconds: f64,
    hold: f64,
    result_path: &Path,
    record: Option<&Path>,
) -> Result<bool, String> {
    let mut modem = Modem::new(FS);

    let policy = std::env::var("MODEMLAB_BINMODEM_EC")
        .unwrap_or_else(|_| "auto".to_owned());

    configure(&mut modem, mode, &policy, true)?;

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

    eprintln!("MODEMLAB_ECHO_READY");

    loop {
        for text in line.poll() {
            note(&text);

            if !answered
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

        if let Err(error) = echo_data(
            &mut modem,
            &mut counters,
        ) {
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

    let success = connected
        && termination == "call_ended"
        && failure.is_none()
        && counters.rx == counters.tx;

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

    configure(&mut caller, mode, policy, false)?;
    configure(&mut host, mode, policy, true)?;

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
    let args: Vec<String> =
        std::env::args().skip(1).collect();

    if args.len() == 1 && args[0] == "--selftest" {
        return selftest();
    }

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
