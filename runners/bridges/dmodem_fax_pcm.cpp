// SPDX-License-Identifier: AGPL-3.0-only
// Native fax engine for the existing SIP line adapter. No SIP or fax codec.
#include "dmodem.h"
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <memory>
#include <vector>

// IFP transport belongs to the SIP line. This host only advances the
// native terminal's clock and exchanges IFP messages, with bounded frames.
struct Packets {
    std::vector<std::vector<unsigned char>> out;
    unsigned long tx=0,rx=0;
    bool invalid=false;
};
static void send_ifp(void *ctx,const unsigned char *data,int32_t len) {
    auto &p=*static_cast<Packets*>(ctx);
    if (len<=0 || len>4096 || p.out.size()>=256) { p.invalid=true; return; }
    p.out.emplace_back(data,data+len); ++p.tx;
}
static int read16() {
    int lo=std::fgetc(stdin),hi=std::fgetc(stdin);
    return lo==EOF || hi==EOF ? -1 : lo|(hi<<8);
}
static bool write16(size_t n) {
    return n<=65535 && std::fputc(n&255,stdout)!=EOF && std::fputc((n>>8)&255,stdout)!=EOF;
}
static int t38(const char *role,const char *file) {
    bool caller=!std::strcmp(role,"caller");
    if (!caller && std::strcmp(role,"server")) return 2;
    // The SIP endpoint has already negotiated the version and maximum
    // datagram. The IFP budget leaves room for UDPTL headers/redundancy.
    int version=read16(),max=read16();
    if (version<0 || version>2 || max<64 || max>4096) return 2;
    Packets packets;
    struct dmodem_fax_config cfg={};
    cfg.law=DMODEM_LAW_ULAW;
    cfg.dir=caller?DMODEM_FAX_SEND:DMODEM_FAX_RECEIVE;
    cfg.ident=caller?"100":"200";
    cfg.file=file; cfg.t38=1; cfg.t38_ifp=1;
    cfg.t38_version=version; cfg.t38_max_datagram=max;
    cfg.t38_send=send_ifp; cfg.t38_ctx=&packets;
    std::unique_ptr<dmodem_fax,decltype(&dmodem_fax_destroy)> engine(dmodem_fax_create(&cfg),dmodem_fax_destroy);
    if (!engine || std::fputc(0x4d,stdout)==EOF || std::fflush(stdout)) return 2;
    struct dmodem_fax_status status={};
    unsigned long blocks=0;
    for (;;) {
        int count=read16();
        if (count<0 && std::feof(stdin)) break;
        if (count<0 || count>256) return 2;
        for (int i=0;i<count;++i) {
            int len=read16();
            if (len<=0 || len>4096) return 2;
            std::vector<unsigned char> data(len);
            if (std::fread(data.data(),1,len,stdin)!=static_cast<size_t>(len)) return 2;
            dmodem_fax_t38_rx(engine.get(),data.data(),len); ++packets.rx;
        }
        dmodem_fax_t38_time(engine.get(),160);
        dmodem_fax_status(engine.get(),&status);
        if (packets.invalid || std::fputc(status.done?1:0,stdout)==EOF || !write16(packets.out.size())) return 2;
        for (auto &data:packets.out)
            if (!write16(data.size()) || std::fwrite(data.data(),1,data.size(),stdout)!=data.size()) return 2;
        packets.out.clear();
        if (std::fflush(stdout)) return 2;
        ++blocks;
    }
    if (!status.done) {
        dmodem_fax_hangup(engine.get());
        dmodem_fax_status(engine.get(),&status);
    }
    std::fprintf(stderr,"MODEMLAB_TIFF %s done=%d complete=%d ok=%d pages=%d rate=%d ecm=%d fine=%d error=%s\n",
        caller?"sender":"receiver",status.done,status.complete,status.ok,status.pages,status.bps,status.ecm,status.fine,status.error?status.error:"UNKNOWN");
    std::fprintf(stderr,"MODEMLAB_IFP blocks=%lu tx=%lu rx=%lu version=%d\n",blocks,packets.tx,packets.rx,version);
    bool ok=blocks>0 && packets.tx>0 && packets.rx>0 && status.done && status.complete && status.ok && status.pages>0 && status.bps>0 && status.ecm;
    engine.reset();
    return ok?0:1;
}

int main(int argc,char **argv) {
    if (argc==4 && !std::strcmp(argv[3],"t38")) return t38(argv[1],argv[2]);
    if (argc!=3 || (std::strcmp(argv[1],"caller") && std::strcmp(argv[1],"server"))) return 2;
    bool caller=!std::strcmp(argv[1],"caller");
    struct dmodem_fax_config cfg={};
    cfg.law=DMODEM_LAW_ULAW;
    cfg.dir=caller?DMODEM_FAX_SEND:DMODEM_FAX_RECEIVE;
    cfg.ident=caller?"100":"200";
    cfg.file=argv[2];
    std::unique_ptr<dmodem_fax,decltype(&dmodem_fax_destroy)> engine(dmodem_fax_create(&cfg),dmodem_fax_destroy);
    if (!engine) return 2;
    if (std::fputc(0x4d,stdout)==EOF || std::fflush(stdout)) return 2;
    unsigned char bytes[320],reply[321];
    int16_t in[160],out[160];
    struct dmodem_fax_status status={};
    unsigned long blocks=0;
    for (;;) {
        size_t n=std::fread(bytes,1,sizeof bytes,stdin);
        if (!n && std::feof(stdin)) break;
        if (n!=sizeof bytes) return 2;
        for (int i=0;i<160;++i) in[i]=static_cast<int16_t>(unsigned(bytes[2*i])|(unsigned(bytes[2*i+1])<<8));
        dmodem_fax_process(engine.get(),in,out,160);
        dmodem_fax_status(engine.get(),&status);
        for (int i=0;i<160;++i) {
            uint16_t v=static_cast<uint16_t>(out[i]);
            reply[2*i]=v&255; reply[2*i+1]=v>>8;
        }
        reply[320]=status.done?1:0;
        if (std::fwrite(reply,1,sizeof reply,stdout)!=sizeof reply || std::fflush(stdout)) return 2;
        ++blocks;
    }
    if (!status.done) {
        dmodem_fax_hangup(engine.get());
        dmodem_fax_status(engine.get(),&status);
    }
    std::fprintf(stderr,"MODEMLAB_TIFF %s done=%d complete=%d ok=%d pages=%d rate=%d ecm=%d fine=%d error=%s\n",
        caller?"sender":"receiver",status.done,status.complete,status.ok,status.pages,status.bps,status.ecm,status.fine,status.error?status.error:"UNKNOWN");
    std::fprintf(stderr,"MODEMLAB_PCM_BLOCKS %lu\n",blocks);
    bool ok=blocks>0 && status.done && status.complete && status.ok && status.pages>0 && status.bps>0 && status.ecm;
    engine.reset();
    return ok?0:1;
}
