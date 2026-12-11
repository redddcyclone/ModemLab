// SPDX-License-Identifier: AGPL-3.0-only
// Native libdmodem fax host. No fax codec or signaling implementation here.
#include "dmodem.h"
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <array>
#include <memory>
#include <string>
#include <vector>
#include <utility>

struct Wire {
    std::vector<std::vector<unsigned char>> packets;
    unsigned long sent = 0, bytes = 0;
};
static void send_packet(void *ctx, const unsigned char *p, int32_t len) {
    auto &w = *static_cast<Wire *>(ctx);
    if (len > 0) {
        w.packets.emplace_back(p, p + len);
        ++w.sent;
        w.bytes += static_cast<unsigned long>(len);
    }
}
static void deliver(Wire &w, dmodem_fax *f) {
    auto packets = std::move(w.packets);
    w.packets.clear();
    for (auto &p : packets)
        dmodem_fax_t38_rx(f, p.data(), static_cast<int32_t>(p.size()));
}
static void report(const char *role, const struct dmodem_fax_status &s) {
    std::printf("MODEMLAB_TIFF %s done=%d complete=%d ok=%d pages=%d rate=%d ecm=%d fine=%d error=%s\n",
        role, s.done, s.complete, s.ok, s.pages, s.bps, s.ecm, s.fine, s.error ? s.error : "UNKNOWN");
}
int main(int argc, char **argv) {
    if (argc != 5) return 2;
    const std::string profile = argv[1];
    const int seconds = std::atoi(argv[4]);
    bool audio = profile == "ulaw" || profile == "alaw";
    if ((!audio && profile != "udptl" && profile != "fec" && profile != "rtp" &&
         profile != "tcp" && profile != "v34") || seconds < 30 || seconds > 900) return 2;
    struct dmodem_fax_config cfg = {};
    cfg.law = profile == "alaw" ? DMODEM_LAW_ALAW : DMODEM_LAW_ULAW;
    cfg.t38 = !audio;
    cfg.t38_version = (profile == "v34" || profile == "tcp") ? 3 : 2;
    cfg.t38_v34 = profile == "v34";
    cfg.t38_transport = profile == "tcp" ? DMODEM_T38_TPKT :
                        profile == "rtp" ? DMODEM_T38_RTP : DMODEM_T38_UDPTL;
    cfg.t38_ec = profile == "fec" ? DMODEM_T38_EC_FEC :
                 (profile == "tcp" || profile == "rtp") ? DMODEM_T38_EC_NONE : DMODEM_T38_EC_REDUNDANCY;
    cfg.t38_max_datagram = 400;
    cfg.t38_rtp_pt = 98;
    Wire ab, ba;
    cfg.t38_send = send_packet;
    cfg.t38_ctx = &ab;
    cfg.t38_rtp_ssrc = 0x4d4c0001;
    cfg.dir = DMODEM_FAX_SEND;
    cfg.ident = "100";
    cfg.file = argv[2];
    std::unique_ptr<dmodem_fax, decltype(&dmodem_fax_destroy)> sender(dmodem_fax_create(&cfg), dmodem_fax_destroy);
    cfg.t38_ctx = &ba;
    cfg.t38_rtp_ssrc = 0x4d4c0002;
    cfg.dir = DMODEM_FAX_RECEIVE;
    cfg.ident = "200";
    cfg.file = argv[3];
    std::unique_ptr<dmodem_fax, decltype(&dmodem_fax_destroy)> receiver(dmodem_fax_create(&cfg), dmodem_fax_destroy);
    if (!sender || !receiver) {
        std::fprintf(stderr, "Native fax creation failed\n");
        return 2;
    }
    std::puts("MODEMLAB_TIFF_READY");
    std::array<unsigned char,160> a,b,oa,ob;
    a.fill(profile == "alaw" ? 0xd5 : 0xff); b=a;
    struct dmodem_fax_status ss={}, rs={};
    int ticks=0;
    for (; ticks<seconds*50; ++ticks) {
        if (audio) {
            dmodem_fax_process_g711(sender.get(), b.data(), oa.data(), 160);
            dmodem_fax_process_g711(receiver.get(), a.data(), ob.data(), 160);
            a=oa; b=ob;
        } else {
            deliver(ab, receiver.get());
            deliver(ba, sender.get());
            dmodem_fax_t38_time(sender.get(),160);
            dmodem_fax_t38_time(receiver.get(),160);
        }
        dmodem_fax_status(sender.get(), &ss);
        dmodem_fax_status(receiver.get(), &rs);
        if (ss.done && rs.done) break;
    }
    report("sender",ss); report("receiver",rs);
    std::printf("MODEMLAB_TIFF_WIRE ticks=%d ab=%lu ba=%lu ab_bytes=%lu ba_bytes=%lu\n",
                ticks+1,ab.sent,ba.sent,ab.bytes,ba.bytes);
    bool ok=ss.done && rs.done && ss.complete && rs.complete && ss.ok && rs.ok &&
        ss.pages>0 && ss.pages==rs.pages && ss.ecm && rs.ecm && ss.bps>0 && rs.bps>0 &&
        (profile!="v34" || (ss.bps==33600 && rs.bps==33600)) &&
        (audio || (ab.sent>0 && ba.sent>0));
    sender.reset(); receiver.reset();
    return ok ? 0 : 1;
}
