// SPDX-License-Identifier: GPL-3.0-or-later
//! Document I/O adapter. The call loop follows the pinned upstream
//! crates/modem/tests/t38_pair.rs (GPL-3.0-or-later); all fax logic is native.
use fax::{call::Phase, coding::Coding, jpeg, page::{Page, Resolution, WIDTH}, picture::Picture, t30::Modulation};
use modem::{Modem, State};
use std::{fs, io::Write, path::Path, thread, time::{Duration, Instant}};

fn page(path: &Path, resolution: Resolution) -> Result<Page, String> {
    // Python normalizes arbitrary valid P4 whitespace/comments before launch.
    let data = fs::read(path).map_err(|e| e.to_string())?;
    let mut parts = data.splitn(3, |b| *b == b'\n');
    if parts.next() != Some(b"P4".as_slice()) { return Err("Invalid P4".into()); }
    let dim = std::str::from_utf8(parts.next().ok_or("Missing dimensions")?).map_err(|e| e.to_string())?;
    let mut dims = dim.split_ascii_whitespace();
    let w: usize = dims.next().ok_or("Missing width")?.parse().map_err(|_| "Invalid width")?;
    let h: usize = dims.next().ok_or("Missing height")?.parse().map_err(|_| "Invalid height")?;
    let bits = parts.next().ok_or("Missing raster")?;
    if w != WIDTH || h == 0 || h > 2287 || dims.next().is_some() || bits.len() != h * WIDTH / 8 {
        return Err("Invalid fax raster".into());
    }
    Ok(Page { resolution, lines: bits.chunks_exact(WIDTH / 8)
        .map(|row| row.iter().flat_map(|b| (0..8).map(move |i| (*b & (0x80 >> i)) != 0)).collect())
        .collect() })
}

fn write_page(path: &Path, page: &Page) -> Result<(), String> {
    if page.lines.is_empty() || page.lines.len() > 2287 || page.lines.iter().any(|l| l.len() != WIDTH) {
        return Err("Unexpected received dimensions".into());
    }
    let mut file = fs::OpenOptions::new().write(true).create_new(true).open(path).map_err(|e| e.to_string())?;
    write!(file, "P4\n{} {}\n", WIDTH, page.lines.len()).map_err(|e| e.to_string())?;
    for line in &page.lines {
        let row: Vec<u8> = line.chunks_exact(8).map(|c| c.iter().fold(0, |v, b| (v << 1) | u8::from(*b))).collect();
        file.write_all(&row).map_err(|e| e.to_string())?;
    }
    Ok(())
}

// Python canonicalizes P5/P6 input. No image resampling or colour fallback
// is hidden in this adapter. Native JPEG encodes the fax CIELAB picture.
fn tone_page(path: &Path, components: usize) -> Result<(Page, Picture), String> {
    let data = fs::read(path).map_err(|e| e.to_string())?;
    let mut parts = data.splitn(4, |b| *b == b'\n');
    let magic = if components == 3 { b"P6" } else { b"P5" };
    if parts.next() != Some(magic.as_slice()) { return Err("Invalid tone raster".into()); }
    let dim = std::str::from_utf8(parts.next().ok_or("Missing dimensions")?).map_err(|e| e.to_string())?;
    let mut dims = dim.split_ascii_whitespace();
    let w: usize = dims.next().ok_or("Missing width")?.parse().map_err(|_| "Invalid width")?;
    let h: usize = dims.next().ok_or("Missing height")?.parse().map_err(|_| "Invalid height")?;
    if parts.next() != Some(b"255".as_slice()) { return Err("Expected 8-bit raster".into()); }
    let raster = parts.next().ok_or("Missing raster")?;
    if w != WIDTH || h == 0 || h > 2287 || dims.next().is_some() || raster.len() != w*h*components {
        return Err("Invalid tone dimensions".into());
    }
    let rgb = if components == 3 { raster.to_vec() } else {
        raster.iter().flat_map(|v| [*v; 3]).collect()
    };
    let mut picture = Picture::of_rgb(w, &rgb);
    if components == 1 { picture = picture.lightness(); }
    let page = Page { resolution: Resolution::Fine, lines: rgb.chunks_exact(w*3)
        .map(|row| row.chunks_exact(3).map(|p| u16::from(p[0])+u16::from(p[1])+u16::from(p[2]) < 384).collect()).collect() };
    picture.jpeg = jpeg::encode(&picture, jpeg::Options::default());
    Ok((page, picture))
}

fn write_picture(prefix: &str, sheet: usize, picture: &Picture) -> Result<(), String> {
    if picture.width != WIDTH || picture.height == 0 || picture.height > 2287 ||
        !matches!(picture.components, 1 | 3) || picture.pels_per_inch != 200 ||
        picture.samples.len() != picture.width*picture.height*picture.components || picture.jpeg.is_empty() {
        return Err("Invalid native fax picture".into());
    }
    for (suffix, data) in [("jpeg", picture.jpeg.as_slice()), ("lab", picture.samples.as_slice())] {
        let mut f = fs::OpenOptions::new().write(true).create_new(true)
            .open(format!("{prefix}-{sheet:03}.{suffix}")).map_err(|e| e.to_string())?;
        f.write_all(data).map_err(|e| e.to_string())?;
    }
    let rgb = picture.rgb();
    let mut f = fs::OpenOptions::new().write(true).create_new(true)
        .open(format!("{prefix}-{sheet:03}.ppm")).map_err(|e| e.to_string())?;
    write!(f, "P6\n{} {}\n255\n", picture.width, picture.height).map_err(|e| e.to_string())?;
    f.write_all(&rgb).map_err(|e| e.to_string())?;
    eprintln!("MODEMLAB_FAX_PICTURE {prefix} {sheet} {} {} {} {}", picture.width, picture.height, picture.components, picture.pels_per_inch);
    Ok(())
}

fn type_at(modem: &mut Modem, text: &str) {
    for b in text.bytes().chain(std::iter::once(b'\r')) { modem.feed_dte(b); }
}

pub fn run(args: &[String]) -> Result<bool, String> {
    if args.len() < 6 { return Err("fax document: ACCOUNT ROLE URI PROFILE RESOLUTION TIMEOUT [PAGES...]".into()); }
    let caller = match args[1].as_str() { "caller" => true, "server" => false, _ => return Err("Invalid role".into()) };
    let profile = args[3].as_str();
    if !matches!(profile, "t38" | "fallback" | "audio" | "v34") { return Err("Invalid profile".into()); }
    let components = match args[4].as_str() { "colour" => 3, "grey" => 1, _ => 0 };
    let resolution = match args[4].as_str() { "standard" => Resolution::Standard, "fine" | "colour" | "grey" => Resolution::Fine, _ => return Err("Invalid resolution".into()) };
    let timeout: u64 = args[5].parse().map_err(|_| "Invalid timeout")?;
    if !(30..=900).contains(&timeout) || (caller && !(7..=16).contains(&args.len())) || (!caller && args.len() != 6) {
        return Err("Invalid document size or timeout".into());
    }
    let mut accounts = sip::Account::load(Path::new(&args[0])).map_err(|e| e.to_string())?;
    if accounts.len() != 1 { return Err("Expected one laboratory account".into()); }
    let account = accounts.pop().ok_or("Missing account")?;
    let line = sip::Line::open(account, super::FS).map_err(|e| e.to_string())?;
    let mut modem = Modem::new(super::FS);
    modem.fax_identification = "MODEMLAB".into();
    modem.fax_offer = vec![Modulation::V27ter, Modulation::V29, Modulation::V17];
    modem.fax_error_correction = true;
    modem.fax_v34 = profile == "v34";
    if caller {
        if components == 0 {
            modem.fax_pages = args[6..].iter().map(|p| page(Path::new(p), resolution)).collect::<Result<_,_>>()?;
        } else {
            for (index, path) in args[6..].iter().enumerate() {
                let (page, picture) = tone_page(Path::new(path), components)?;
                let mut decoder = jpeg::Decoder::new(WIDTH);
                decoder.feed(&picture.jpeg);
                let mut decoded = decoder.picture().ok_or("Native JPEG self-decode failed")?;
                decoded.jpeg = picture.jpeg.clone();
                if decoded.components != components || decoded.height != picture.height {
                    return Err("Native JPEG reference dimensions changed".into());
                }
                write_picture("expected-tone", index+1, &decoded)?;
                modem.fax_pages.push(page);
                modem.fax_pictures.push(Some(picture));
            }
        }
    }
    type_at(&mut modem, "AT+FCLASS=1");
    eprintln!("MODEMLAB_FAX_READY");
    let start = Instant::now();
    let mut dialled = false;
    let mut had_call = false;
    let mut asked_hangup = false;
    let mut over_at: Option<Instant> = None;
    let mut received = 0usize;
    let mut pictures = 0usize;
    let mut tone_agreed = false;
    let mut on_t38 = false;
    let mut v34 = false;
    let mut ecm = false;
    let mut rate = 0u32;
    let mut done = false;
    let mut failed = false;
    let mut last = String::new();
    let (mut samples, mut pcm, mut output) = (Vec::new(), Vec::new(), Vec::new());
    while start.elapsed() < Duration::from_secs(timeout) {
        if caller && !dialled && start.elapsed() >= Duration::from_millis(500) {
            type_at(&mut modem, &format!("ATD {}", args[2]));
            dialled = true;
        }
        for message in line.poll() {
            if !caller && message.contains("ATA to answer") { type_at(&mut modem, "ATA"); }
            eprintln!("{message}");
        }
        if let Some(number) = modem.take_dial_request() { line.dial(&number); }
        if modem.take_answer_request() { line.answer(); }
        modem.serve_t38(&line);
        let active = line.up() || sip::ua::state::is_a_call(&line.status().call);
        let busy = modem.state() != State::Command;
        had_call |= active && busy;
        if active && !busy && had_call && !asked_hangup {
            line.hang_up();
            asked_hangup = true;
        }
        if had_call && !active && busy { modem.carrier_lost(); }
        if had_call && !active && over_at.is_none() { over_at = Some(Instant::now()); }
        samples.clear(); pcm.clear();
        line.receive_both(&mut samples, &mut pcm);
        if samples.is_empty() { thread::sleep(Duration::from_millis(2)); }
        else {
            output.clear();
            for &s in &samples { output.push(modem.step(f64::from(s)) as f32 * super::DRIVE); }
            line.transmit(&output);
        }
        while let Some((_, received_page)) = modem.take_received_page() {
            if caller || received >= 10 { return Err("Unexpected received page".into()); }
            received += 1;
            write_page(Path::new(&format!("received-{received:03}.pbm")), &received_page)?;
            eprintln!("MODEMLAB_FAX_PAGE {received} {:?} {}", received_page.resolution, received_page.height());
        }
        while let Some((sheet, picture)) = modem.take_received_picture() {
            if caller || components == 0 || sheet != pictures+1 || pictures >= 10 || picture.components != components {
                return Err("Unexpected received tone picture".into());
            }
            write_picture("received-tone", sheet, &picture)?;
            pictures += 1;
        }
        if let Some(fax) = modem.fax_call() {
            tone_agreed |= components != 0 && fax.coding() == Coding::Jpeg && fax.full_colour() == (components == 3);
            on_t38 |= fax.on_t38();
            v34 |= fax.v34_agreed();
            ecm |= fax.error_correction();
            if fax.rate() > 0 { rate = fax.rate(); }
            done |= fax.phase() == Phase::Done;
            failed |= fax.phase() == Phase::Failed;
            let state = format!("{} {} {}", fax.phase_name(), fax.rate(), fax.on_t38());
            if state != last { eprintln!("fax: {state}"); last = state; }
        }
        if over_at.is_some_and(|at| at.elapsed() >= Duration::from_millis(500)) { break; }
    }
    let ended = over_at.is_some();
    if !ended { line.hang_up(); }
    let passed = had_call && ended && !failed && ecm && rate > 0 &&
        (if caller { done } else { received > 0 }) &&
        (if profile == "t38" { on_t38 } else { !on_t38 }) &&
        (profile != "v34" || v34) &&
        (components == 0 || (tone_agreed && (caller || pictures == received)));
    if components != 0 {
        eprintln!("MODEMLAB_FAX_TONE jpeg={tone_agreed} components={components} pictures={pictures}");
    }
    eprintln!("MODEMLAB_FAX_FINAL ended={ended} done={done} failed={failed} ecm={ecm} t38={on_t38} v34={v34} rate={rate} pages={received} passed={passed}");
    Ok(passed)
}

// External fax engine using the native BinModem SIP/media transport only.
// Child protocol: 160 signed little-endian PCM samples in, 160 out and
// a single done flag. Native engine status is preserved on stderr.
pub fn external(args: &[String]) -> Result<bool, String> {
    use std::io::{Read, Write};
    use std::process::{Command, Stdio};
    if args.len()!=6 { return Err("External fax: ACCOUNT ROLE URI HOST TIFF TIMEOUT".into()); }
    let caller=match args[1].as_str() { "caller"=>true, "server"=>false, _=>return Err("Invalid role".into()) };
    let timeout:u64=args[5].parse().map_err(|_| "Invalid timeout")?;
    if !(30..=900).contains(&timeout) { return Err("Invalid timeout".into()); }
    let mut accounts=sip::Account::load(Path::new(&args[0])).map_err(|e|e.to_string())?;
    if accounts.len()!=1 { return Err("Expected one account".into()); }
    let account=accounts.pop().ok_or("Missing account")?;
    let line=sip::Line::open(account,8000.0).map_err(|e|e.to_string())?;
    let mut child=Command::new(&args[3]).args([&args[1],&args[4]])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit())
        .spawn().map_err(|e|e.to_string())?;
    let outcome=(|| -> Result<bool,String> {
        let mut input=child.stdin.take().ok_or("Missing PCM input")?;
        let mut output=child.stdout.take().ok_or("Missing PCM output")?;
        let mut ready=[0u8;1];
        output.read_exact(&mut ready).map_err(|e|e.to_string())?;
        if ready!=[0x4d] { return Err("External fax startup failed".into()); }
        eprintln!("MODEMLAB_FAX_READY");
        let start=Instant::now();
        let mut dialled=false;
        let mut active=false;
        let mut ended=false;
        let mut done_at:Option<Instant>=None;
        let mut hangup=false;
        let mut samples=Vec::new();
        let mut pending=Vec::<f32>::new();
        let mut blocks=0u64;
        while start.elapsed()<Duration::from_secs(timeout) {
            if caller && !dialled && start.elapsed()>=Duration::from_millis(500) {
                line.dial(&args[2]); dialled=true;
            }
            for msg in line.poll() {
                if !caller && msg.contains("ATA to answer") { line.answer(); }
                eprintln!("{msg}");
            }
            if line.up() {
                active=true;
                if line.t38().is_some() || line.linear() || line.a_law() {
                    return Err("Unexpected non-PCMU media".into());
                }
                samples.clear();
                line.receive(&mut samples);
                pending.extend_from_slice(&samples);
                while pending.len()>=160 {
                    let mut pcm=[0u8;320];
                    for (i,sample) in pending.drain(..160).enumerate() {
                        let value=(sample*32768.0).round().clamp(-32768.0,32767.0) as i16;
                        pcm[2*i..2*i+2].copy_from_slice(&value.to_le_bytes());
                    }
                    input.write_all(&pcm).map_err(|e|e.to_string())?;
                    input.flush().map_err(|e|e.to_string())?;
                    let mut reply=[0u8;321];
                    output.read_exact(&mut reply).map_err(|e|e.to_string())?;
                    let levels:Vec<f32>=reply[..320].chunks_exact(2)
                        .map(|s|f32::from(i16::from_le_bytes([s[0],s[1]]))/32768.0).collect();
                    line.transmit(&levels);
                    blocks+=1;
                    if reply[320]==1 && done_at.is_none() { done_at=Some(Instant::now()); }
                }
            }
            if done_at.is_some_and(|at|at.elapsed()>=Duration::from_secs(1)) && !hangup {
                line.hang_up(); hangup=true;
            }
            if active && !line.up() && !sip::ua::state::is_a_call(&line.status().call) {
                ended=true; break;
            }
            thread::sleep(Duration::from_millis(2));
        }
        if !ended { line.hang_up(); }
        drop(input);
        drop(output);
        let status=child.wait().map_err(|e|e.to_string())?;
        if !matches!(status.code(),Some(0|1)) { return Err("External fax process failure".into()); }
        eprintln!("MODEMLAB_EXTERNAL_FAX ended={ended} blocks={blocks} engine_rc={}",status.code().unwrap_or(2));
        Ok(ended && blocks>0 && status.success())
    })();
    if child.try_wait().ok().flatten().is_none() {
        let _=child.kill(); let _=child.wait();
    }
    outcome
}


// Negotiate T.38 before creating the external terminal: libdmodem's public
// fax API cannot migrate a running audio T.30 session to T.38.
pub fn external_t38(args: &[String]) -> Result<bool,String> {
    use std::io::{Read,Write};
    use std::process::{Command,Stdio};
    if args.len()!=6 { return Err("External T.38: ACCOUNT ROLE URI HOST TIFF TIMEOUT".into()); }
    let caller=match args[1].as_str() {"caller"=>true,"server"=>false,_=>return Err("Invalid role".into())};
    let timeout:u64=args[5].parse().map_err(|_|"Invalid timeout")?;
    if !(30..=900).contains(&timeout) { return Err("Invalid timeout".into()); }
    let mut accounts=sip::Account::load(Path::new(&args[0])).map_err(|e|e.to_string())?;
    if accounts.len()!=1 { return Err("Expected one account".into()); }
    let line=sip::Line::open(accounts.pop().ok_or("Missing account")?,8000.0).map_err(|e|e.to_string())?;
    line.set_fax(true);
    eprintln!("MODEMLAB_FAX_READY");
    let start=Instant::now();
    let mut dialled=false;
    let mut audio_at:Option<Instant>=None;
    let mut samples=Vec::new();
    let session=loop {
        if start.elapsed()>=Duration::from_secs(timeout.min(25)) {
            line.hang_up(); return Err("T.38 negotiation timeout".into());
        }
        if caller && !dialled && start.elapsed()>=Duration::from_millis(500) {
            line.dial(&args[2]); dialled=true;
        }
        for msg in line.poll() {
            if !caller && msg.contains("ATA to answer") { line.answer(); }
            eprintln!("{msg}");
        }
        line.set_fax(true);
        if let Some(session)=line.t38() { break session; }
        if line.t38_refused() { line.hang_up(); return Err("T.38 rejected".into()); }
        if line.up() {
            let at=audio_at.get_or_insert_with(Instant::now);
            samples.clear(); line.receive(&mut samples);
            if !samples.is_empty() { line.transmit(&vec![0.0;samples.len()]); }
            if at.elapsed()>=Duration::from_millis(500) { line.want_t38(); }
        }
        thread::sleep(Duration::from_millis(2));
    };
    if session.version>2 || session.far_max_datagram<96 {
        line.hang_up(); return Err("Unsupported negotiated T.38 parameters".into());
    }
    let budget=(session.far_max_datagram-32).min(1024) as u16;
    eprintln!("MODEMLAB_T38_NEGOTIATED version={} max={}",session.version,session.far_max_datagram);
    let mut child=Command::new(&args[3]).args([&args[1],&args[4]]).arg("t38")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::inherit())
        .spawn().map_err(|e|e.to_string())?;
    let outcome=(|| -> Result<bool,String> {
        let mut input=child.stdin.take().ok_or("Missing IFP input")?;
        let mut output=child.stdout.take().ok_or("Missing IFP output")?;
        let put=|stream:&mut std::process::ChildStdin,n:u16| stream.write_all(&n.to_le_bytes()).map_err(|e|e.to_string());
        let get=|stream:&mut std::process::ChildStdout| -> Result<u16,String> {
            let mut bytes=[0u8;2]; stream.read_exact(&mut bytes).map_err(|e|e.to_string())?;
            Ok(u16::from_le_bytes(bytes))
        };
        put(&mut input,u16::from(session.version))?;
        put(&mut input,budget)?;
        input.flush().map_err(|e|e.to_string())?;
        let mut ready=[0u8;1]; output.read_exact(&mut ready).map_err(|e|e.to_string())?;
        if ready!=[0x4d] { return Err("Native T.38 startup failed".into()); }
        let mut clock=0usize;
        let mut incoming=Vec::<Vec<u8>>::new();
        let mut ended=false;
        let mut done_at:Option<Instant>=None;
        let mut hung=false;
        let (mut blocks,mut tx,mut rx)=(0u64,0u64,0u64);
        while start.elapsed()<Duration::from_secs(timeout) {
            for msg in line.poll() { eprintln!("{msg}"); }
            if line.t38().is_some() {
                incoming.extend(line.receive_ifp());
                if incoming.len()>256 { return Err("IFP queue exceeded".into()); }
                samples.clear(); line.receive(&mut samples); clock+=samples.len();
                while clock>=160 {
                    clock-=160;
                    put(&mut input,incoming.len() as u16)?;
                    for packet in incoming.drain(..) {
                        if packet.is_empty() || packet.len()>4096 { return Err("Invalid received IFP".into()); }
                        put(&mut input,packet.len() as u16)?;
                        input.write_all(&packet).map_err(|e|e.to_string())?; rx+=1;
                    }
                    input.flush().map_err(|e|e.to_string())?;
                    let mut flag=[0u8;1]; output.read_exact(&mut flag).map_err(|e|e.to_string())?;
                    let count=get(&mut output)?;
                    if flag[0]>1 || count>256 { return Err("Invalid terminal reply".into()); }
                    for _ in 0..count {
                        let n=get(&mut output)?;
                        if n==0 || n>budget { return Err("IFP exceeds negotiated budget".into()); }
                        let mut packet=vec![0u8;n as usize];
                        output.read_exact(&mut packet).map_err(|e|e.to_string())?;
                        line.send_ifp(&packet); tx+=1;
                    }
                    blocks+=1;
                    if flag[0]==1 && done_at.is_none() { done_at=Some(Instant::now()); }
                }
            } else if !hung && line.up() { return Err("Unexpected return to audio".into()); }
            if done_at.is_some_and(|at|at.elapsed()>=Duration::from_secs(1)) && !hung {
                line.hang_up(); hung=true;
            }
            if !line.up() && !sip::ua::state::is_a_call(&line.status().call) {
                ended=true; break;
            }
            thread::sleep(Duration::from_millis(2));
        }
        if !ended { line.hang_up(); }
        drop(input); drop(output);
        let status=child.wait().map_err(|e|e.to_string())?;
        if !matches!(status.code(),Some(0|1)) { return Err("Native T.38 process failure".into()); }
        eprintln!("MODEMLAB_EXTERNAL_T38 ended={ended} blocks={blocks} tx={tx} rx={rx} engine_rc={}",status.code().unwrap_or(2));
        Ok(ended && blocks>0 && tx>0 && rx>0 && status.success())
    })();
    if child.try_wait().ok().flatten().is_none() { let _=child.kill(); let _=child.wait(); }
    outcome
}
