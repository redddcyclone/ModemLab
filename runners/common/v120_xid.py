# SPDX-License-Identifier: MIT
"""Independent, receive-only V.120 XID evidence from local CLEARMODE RTP."""
import struct
from collections import defaultdict
from packet_capture import inspect_pcap

MODES = ("v120-verify", "v120-verify-56")

def crc(data):
    value = 0xffff
    for octet in data:
        value ^= octet
        for _ in range(8):
            value = (value >> 1) ^ (0x8408 if value & 1 else 0)
    return value

def decode(bits):
    """HDLC data octets are LSB first; DS0 time order is MSB first."""
    data = bytearray()
    ones = offset = octet = 0
    for bit in bits:
        if ones == 5:
            if bit:
                return None
            ones = 0
            continue
        ones = ones + 1 if bit else 0
        octet |= bit << offset
        offset += 1
        if offset == 8:
            data.append(octet)
            offset = octet = 0
    if offset or len(data) < 5 or crc(data) != 0xf0b8:
        return None
    return bytes(data[:-2])

class Wire:
    def __init__(self, rate):
        self.width = 7 if rate == 56000 else 8
        self.window = 0
        self.active = False
        self.bits = []
        self.events = []
        self.last = None
        self.gaps = 0

    def feed(self, seq, payload, packet):
        if self.last is not None and seq != (self.last+1) % 65536:
            self.gaps += 1
            self.active = False
            self.bits.clear()
            self.window = 0
        self.last = seq
        for octet in payload:
            for pos in range(7, 7-self.width, -1):
                bit = (octet >> pos) & 1
                self.window = ((self.window << 1) | bit) & 255
                if self.active:
                    self.bits.append(bit)
                if self.window == 0x7e:
                    frame = decode(self.bits[:-8]) if self.active else None
                    self.active = True
                    self.bits.clear()
                    # Pin uses default LLI 256, EA 0/1.
                    if frame and frame[0] in (8,10) and frame[1] == 1:
                        ctl = frame[2] & ~0x10
                        if ctl == 0xaf and len(frame) == 3:
                            self.events.append((packet, "response" if frame[0]&2 else "command"))
                        elif ctl == 3 and len(frame) >= 4:
                            self.events.append((packet,"ui"))
                elif len(self.bits) > 65536:
                    self.active = False
                    self.bits.clear()

def udp(frame, link):
    # Linux cooked v1/v2 (tcpdump -i any) and Ethernet loopback captures.
    if link == 113 and len(frame) >= 16 and frame[14:16] == b"\x08\x00":
        ip = frame[16:]
    elif link == 276 and len(frame) >= 20 and frame[:2] == b"\x08\x00":
        ip = frame[20:]
    elif link == 1 and len(frame) >= 14 and frame[12:14] == b"\x08\x00":
        ip = frame[14:]
    else:
        return None
    if len(ip)<20 or ip[0]>>4 != 4 or ip[9]!=17 or ip[12:20]!=b"\x7f\x00\x00\x01"*2:
        return None
    h=(ip[0]&15)*4
    if h<20 or len(ip)<h+8 or int.from_bytes(ip[6:8],"big")&0x3fff:
        return None
    src,dst,n,_=struct.unpack("!HHHH",ip[h:h+8])
    if n<8 or h+n>len(ip):
        return None
    return src,dst,ip[h+8:h+n]

def rtp(data):
    if len(data)<12 or data[0]>>6!=2 or not 96<=data[1]&127<=127:
        return None
    h=12+4*(data[0]&15)
    if data[0]&16:
        if len(data)<h+4:
            return None
        h+=4+4*int.from_bytes(data[h+2:h+4],"big")
    end=len(data)
    if data[0]&32:
        end-=data[-1]
    if h>end or end-h!=160:
        return None
    seq=int.from_bytes(data[2:4],"big")
    ssrc=int.from_bytes(data[8:12],"big")
    return seq,ssrc,data[1]&127,data[h:end]

def prove(a,b):
    def side(own,peer):
        commands=[n for n,k in own if k=="command"]
        responses=[n for n,k in peer if k=="response"]
        ui=[n for n,k in own if k=="ui"]
        return bool(commands and responses and ui and commands[0]<responses[0]<ui[0])
    return side(a,b) and side(b,a)

def observe(path,rate):
    meta=inspect_pcap(path)
    if meta["truncated_packets"] or meta["link_type"] not in (1,113,276):
        raise ValueError("Incomplete or unsupported XID capture")
    streams={}
    with path.open("rb") as stream:
        header=stream.read(24)
        endian="<" if header[:4] in (b"\xd4\xc3\xb2\xa1",b"\x4d\x3c\xb2\xa1") else ">"
        for index in range(meta["packets"]):
            _,_,n,_=struct.unpack(endian+"IIII",stream.read(16))
            packet=udp(stream.read(n),meta["link_type"])
            if not packet:
                continue
            src,dst,data=packet
            parsed=rtp(data)
            if parsed:
                seq,ssrc,pt,payload=parsed
                key=(src,dst,ssrc,pt)
                if key not in streams:
                    streams[key]=Wire(rate)
                streams[key].feed(seq,payload,index)
    # Require exactly one reverse-port pair with independent commands,
    # valid-FCS responses and UI following the response, no RTP gaps.
    matches=[]
    keys=list(streams)
    for i,k in enumerate(keys):
        for other in keys[i+1:]:
            if k[:2]!=other[:2][::-1] or k[3]!=other[3]:
                continue
            a,b=streams[k],streams[other]
            if not a.gaps and not b.gaps and prove(a.events,b.events):
                matches.append([{"ports":list(key[:2]),"ssrc":key[2],"pt":key[3],
                                 "commands":sum(t=="command" for _,t in wire.events),
                                 "responses":sum(t=="response" for _,t in wire.events),
                                 "ui":sum(t=="ui" for _,t in wire.events)}
                                for key,wire in ((k,a),(other,b))])
    return {"verified":len(matches)==1,"matching_pairs":matches,"rtp_streams":len(streams)}

def selftest():
    def framed(frame):
        raw=frame+(crc(frame)^0xffff).to_bytes(2,"little")
        bits=[]
        ones=0
        for octet in raw:
            for pos in range(8):
                bit=(octet>>pos)&1
                bits.append(bit)
                ones=ones+1 if bit else 0
                if ones==5:
                    bits.append(0)
                    ones=0
        return bits
    flag=[0,1,1,1,1,1,1,0]
    command=b"\x08\x01\xaf"
    response=b"\x0a\x01\xaf"
    ui=b"\x08\x01\x03\x83hello"
    for rate in (64000,56000):
        w=Wire(rate)
        for seq,frame in enumerate((command,response,ui)):
            bits=flag+framed(frame)+flag
            width=w.width
            bits+= [1]*((-len(bits))%width)
            data=bytes(sum(bit<<(7-j) for j,bit in enumerate(bits[i:i+width])) |
                       (1 if width==7 else 0) for i in range(0,len(bits),width))
            w.feed(seq,data,seq)
        assert [k for _,k in w.events]==["command","response","ui"]
    bad=framed(command)
    bad[0]^=1
    assert decode(bad) is None
    a=[(1,"command"),(3,"response"),(5,"ui")]
    b=[(2,"command"),(4,"response"),(6,"ui")]
    assert prove(a,b)
    assert not prove(a,[(2,"command"),(6,"ui")])
    assert not prove([(1,"command"),(3,"response"),(3,"ui")],b)
    return True
