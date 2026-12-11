# SPDX-License-Identifier: MIT
"""A deterministic PPP protocol transcript for bearer qualification, not a PPP stack."""
import struct
from ipaddress import IPv4Address

def checksum(data):
    if len(data)%2:
        data+=b"\0"
    total=sum(int.from_bytes(data[i:i+2],"big") for i in range(0,len(data),2))
    while total>>16:
        total=(total&0xffff)+(total>>16)
    return (~total)&0xffff

def control(protocol, code, ident, options=b""):
    return b"\xff\x03"+struct.pack("!HBBH",protocol,code,ident,4+len(options))+options

def echo(src,dst,reply):
    payload=b"ModemLab PPP clear channel "+bytes(range(256))
    icmp=struct.pack("!BBHHH",0 if reply else 8,0,0,0x1234,1)+payload
    icmp=icmp[:2]+struct.pack("!H",checksum(icmp))+icmp[4:]
    ip=struct.pack("!BBHHHBBH4s4s",0x45,0,20+len(icmp),0x3141,0,64,1,0,
                   IPv4Address(src).packed,IPv4Address(dst).packed)
    ip=ip[:10]+struct.pack("!H",checksum(ip))+ip[12:]
    return b"\xff\x03\x00\x21"+ip+icmp

def steps():
    # Each Configure-Ack copies exactly the remote request's ID and options.
    a,b="192.0.2.1","192.0.2.2"
    opts=b"\x01\x04\x05\xdc"
    ia=b"\x03\x06"+IPv4Address(a).packed
    ib=b"\x03\x06"+IPv4Address(b).packed
    return [
        (1,"lcp-request",control(0xc021,1,1,opts)),
        (2,"lcp-request",control(0xc021,1,2,opts)),
        (2,"lcp-ack",control(0xc021,2,1,opts)),
        (1,"lcp-ack",control(0xc021,2,2,opts)),
        (1,"ipcp-request",control(0x8021,1,3,ia)),
        (2,"ipcp-request",control(0x8021,1,4,ib)),
        (2,"ipcp-ack",control(0x8021,2,3,ia)),
        (1,"ipcp-ack",control(0x8021,2,4,ib)),
        (1,"icmp-echo",echo(a,b,False)),
        (2,"icmp-reply",echo(b,a,True)),
        (1,"lcp-terminate",control(0xc021,5,5)),
        (2,"lcp-terminate-ack",control(0xc021,6,5)),
    ]

def selftest():
    rows=steps()
    assert len(rows)==12 and all(sum(d==n for d,_,_ in rows)==6 for n in (1,2))
    for req,ack in ((0,2),(1,3),(4,6),(5,7),(10,11)):
        r,a=rows[req][2],rows[ack][2]
        assert r[:4]==a[:4] and r[5:]==a[5:] and a[4]==r[4]+1
    for _,_,body in rows[8:10]:
        ip=body[4:]
        assert checksum(ip[:20])==0 and checksum(ip[20:])==0
        assert int.from_bytes(ip[2:4],"big")==len(ip)
    assert rows[8][2][24]==8 and rows[9][2][24]==0
    assert rows[8][2][16:24]==rows[9][2][20:24]+rows[9][2][16:20]
    return True
