// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise the pinned BinModem PPP stack on external DTE descriptors.
use ppp::{auth::Account, lcp::Auth, link::{Authentication, Link}};
use std::collections::BTreeSet;
use std::fs::File;
use std::io::{Read, Write, ErrorKind};
use std::os::fd::FromRawFd;
use std::time::{Duration, Instant};

const A: [u8;4] = [192,0,2,1];
const B: [u8;4] = [192,0,2,2];

fn payload(id:u16, seq:u16)->Vec<u8> {
    (0..128).map(|n| (n as u8).wrapping_mul(37).wrapping_add(id as u8).wrapping_add(seq as u8)).collect()
}

struct Peer {
    io: File,
    link: Link,
    own: [u8;4],
    remote: [u8;4],
    id: u16,
    caller: bool,
    up: bool,
    sent: u16,
    requests: BTreeSet<u16>,
    replies: BTreeSet<u16>,
    pending: Vec<u8>,
}

impl Peer {
    fn new(fd:i32, caller:bool, password:&str, seed:u64)->Self {
        // Caller passes an owned inherited nonblocking DTE descriptor.
        let io=unsafe { File::from_raw_fd(fd) };
        let (own,remote,id)=if caller {(A,B,0x4d41)} else {(B,A,0x4d42)};
        let link=if caller {
            Link::with_authentication([0;4],[0;4],Authentication {
                account:Some(Account::new("lab",password)), ..Authentication::default()
            })
        } else {
            Link::with_authentication(B,A,Authentication {
                callers:Some(vec![Account::new("lab",password)]),
                name:"modemlab-clear".into(),seed,..Authentication::default()
            })
        }.without_header_compression();
        Self {io,link,own,remote,id,caller,up:false,sent:0,requests:BTreeSet::new(),
              replies:BTreeSet::new(),pending:Vec::new()}
    }

    fn pump(&mut self, ms:u32, auth:Auth, closing:bool)->Result<(),String>{
        let mut buf=[0u8;4096];
        match self.io.read(&mut buf) {
            Ok(n)=>self.link.feed(&buf[..n]),
            Err(e) if matches!(e.kind(),ErrorKind::WouldBlock|ErrorKind::Interrupted)=>{},
            Err(e)=>return Err(e.to_string()),
        }
        if ms>0 {self.link.tick(ms);}
        if self.link.up() && !self.up {
            let method=if self.caller {self.link.proved_with()} else {self.link.checked_with()};
            if method!=Some(auth) || self.link.addresses()!=(self.own,self.remote) ||
                (!self.caller && self.link.who()!=Some("lab")) {
                return Err("Unexpected native authentication or IPCP addresses".into());
            }
            self.up=true;
            eprintln!("PPP_DTE_UP {} {:?} {:?} {:?}",self.id,self.own,self.remote,auth);
        }
        for p in self.link.take_arrived() {
            let e=p.echo;
            let wanted=if e.reply {self.id} else {if self.caller {0x4d42} else {0x4d41}};
            if (p.from,p.to)!=(self.remote,self.own) || e.id!=wanted ||
                !(1..=3).contains(&e.sequence) || e.payload!=payload(wanted,e.sequence) {
                return Err("Unexpected ICMP datagram".into());
            }
            let seen=if e.reply {&mut self.replies} else {&mut self.requests};
            if seen.insert(e.sequence) {
                eprintln!("PPP_DTE_ECHO {} {} {}",self.id,if e.reply {"reply"} else {"request"},e.sequence);
            }
        }
        if !closing && self.link.up() && self.sent<3 && usize::from(self.sent)==self.replies.len() {
            let seq=self.sent+1;
            if self.link.ping(self.id,seq,&payload(self.id,seq)){self.sent=seq;}
        }
        if self.pending.is_empty(){
            self.pending=self.link.take_line_upto(4096);
        }
        if !self.pending.is_empty(){
            match self.io.write(&self.pending) {
                Ok(n)=>{self.pending.drain(..n);},
                Err(e) if matches!(e.kind(),ErrorKind::WouldBlock|ErrorKind::Interrupted)=>{},
                Err(e)=>return Err(e.to_string()),
            }
        }
        if self.pending.len()>65536 {return Err("DTE queue limit".into());}
        Ok(())
    }

    fn complete(&self)->bool{
        self.up && self.requests.len()==3 && self.replies.len()==3 && self.sent==3
    }
    fn drained(&self)->bool{self.pending.is_empty() && self.link.waiting_octets()==0}
}

pub fn run(args:&[String])->Result<bool,String>{
    if args.len()!=3{return Err("Usage: --ppp-dte CALLER_FD ANSWERER_FD chap|pap".into());}
    let a:i32=args[0].parse().map_err(|_|"Bad caller fd")?;
    let b:i32=args[1].parse().map_err(|_|"Bad answerer fd")?;
    if a<3||b<3||a==b{return Err("Invalid DTE descriptors".into());}
    let (auth,password)=match args[2].as_str(){
        "chap"=>(Auth::ChapMd5,"modemlab-fixture"),
        "pap"=>(Auth::Pap,""),
        _=>return Err("Unknown PPP authentication profile".into()),
    };
    let seed=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .map_err(|e|e.to_string())?.as_nanos() as u64 ^ u64::from(std::process::id());
    let mut caller=Peer::new(a,true,password,seed);
    let mut answer=Peer::new(b,false,password,seed);
    caller.link.open();
    answer.link.open();
    let start=Instant::now();
    let mut tick=start;
    let mut closing=false;
    let mut settled=None;
    while start.elapsed()<Duration::from_secs(80){
        let now=Instant::now();
        let ms=now.duration_since(tick).as_millis().min(1000) as u32;
        if ms>0{tick=now;}
        caller.pump(ms,auth,closing)?;
        answer.pump(ms,auth,closing)?;
        if !closing && (caller.link.ended() || answer.link.ended()){
            return Err("Native PPP ended before qualification".into());
        }
        if !closing && caller.complete() && answer.complete() && caller.drained() && answer.drained(){
            closing=true;
            eprintln!("PPP_DTE_CLOSE");
            caller.link.close();
        }
        if closing && caller.link.ended() && answer.link.ended() && caller.drained() && answer.drained(){
            let when=settled.get_or_insert_with(Instant::now);
            if when.elapsed()>=Duration::from_millis(500){
                let ca=caller.link.counters();
                let cb=answer.link.counters();
                let ok=caller.complete() && answer.complete() && ca.bad_frames==0 && cb.bad_frames==0
                    && ca.dropped_in==0 && cb.dropped_in==0 && ca.frames_in==cb.frames_out
                    && cb.frames_in==ca.frames_out && ca.frames_in>6 && cb.frames_in>6;
                eprintln!("PPP_DTE_FINAL caller rx={} tx={} bad={} ended=true",ca.frames_in,ca.frames_out,ca.bad_frames);
                eprintln!("PPP_DTE_FINAL answerer rx={} tx={} bad={} ended=true",cb.frames_in,cb.frames_out,cb.bad_frames);
                return Ok(ok);
            }
        } else {settled=None;}
        std::thread::sleep(Duration::from_millis(2));
    }
    Err("Native PPP DTE session timed out".into())
}
