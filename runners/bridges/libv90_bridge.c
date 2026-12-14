/* SPDX-License-Identifier: GPL-2.0-only */
/* ModemLab G.711 bridge for the public libv90modem API. */

#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <v90modem.h>
#include <errno.h>
#include <limits.h>
#include <sys/socket.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/un.h>
#include <stddef.h>
#endif

#define BLOCK 80

/* An empty value preserves the mode-specific defaults. Native create()
 * remains responsible for validating combinations of public fields. */
static int config_int(const char *name, int *value)
{
    const char *text = getenv(name);
    if (!text || !*text)
        return 0;
    char *end = NULL;
    errno = 0;
    long n = strtol(text, &end, 10);
    if (errno || end == text || *end || n < INT_MIN || n > INT_MAX) {
        fprintf(stderr, "Invalid native library config %s\n", name);
        return -1;
    }
    *value = (int)n;
    fprintf(stderr, "MODEMLAB_LIB_CFG %s=%d\n", name, *value);
    return 0;
}

static v90m_t *modem;
static v90m_ec_t *ec;
static v90m_async_t *async_dte;
static int ec_on;
static int originator;
static int dte_fd = -1;
static int dte_ready;
static uint8_t pending_dte[256];
static size_t pending_length;
static const char *ec_policy = "auto";

/* Do not announce RAW on V.8/QC-dependent PCM modes. */
static int raw_mode(const char *mode)
{
    return !strcmp(mode, "v21") || !strcmp(mode, "b103") ||
           !strcmp(mode, "b212") || !strcmp(mode, "v22-1200") ||
           !strcmp(mode, "v22bis") || !strcmp(mode, "v32") ||
           !strcmp(mode, "v32bis") || !strcmp(mode, "v23c") ||
           !strcmp(mode, "v23-600") || !strcmp(mode, "v23-reverse") ||
           !strcmp(mode, "v23-reverse-600");
}

/* Generic MNP is answering-only, unlike linked HST XID. */
static int mnp_mode(const char *mode)
{
    return !strcmp(mode, "v22-1200") || !strcmp(mode, "v22bis") ||
           !strcmp(mode, "v32") || !strcmp(mode, "v32bis") ||
           !strcmp(mode, "v34");
}
static const char *compression_profile = "auto";
static const char *recovery_profile = "off";
static int recovery_requested;
static int recovery_stopped;
static int recovery_resumed;
static int native_cleardown;
static int cleardown_stage;
static unsigned cleardown_blocks;
static int policy_error;
static int bell103_answerer;
static int bell212_requested;
static int legacy_exact_conn;
static int legacy_exact_rate;
static int proprietary_pcm_originator;
static int hst_requested;
static int hst_xid;
static int hst_xid_stopped;
static int hst_xid_moving;
static int v23_requested;
static int v23_half;
static unsigned long v23_bytes;
static int v23_stage;
static int v23_last_turn = -1;
static int v23_saw_send, v23_saw_receive;
static int hst_link_ready;
static unsigned long long received;
static unsigned long long echoed;
static int control_abort;
static v90m_spec_t spectrum_rx, spectrum_tx;
static int spectrum_active, spectrum_saved;

static void spectrum_start(void)
{
    const char *enabled = getenv("MODEMLAB_LIB_CFG_STARTUP_SPECTRUM");
    if (!enabled || strcmp(enabled, "1"))
        return;
    if (!getenv("MODEMLAB_LIB_SPEC_RX") || !getenv("MODEMLAB_LIB_SPEC_TX")) {
        fprintf(stderr, "MODEMLAB_SPECTRUM_UNAVAILABLE missing output paths\n");
        return;
    }
    v90m_spec_init(&spectrum_rx);
    v90m_spec_init(&spectrum_tx);
    int rc = v90m_spec_attach(modem, &spectrum_rx, &spectrum_tx);
    spectrum_active = rc == V90M_OK;
    fprintf(stderr, "MODEMLAB_SPECTRUM_ATTACH rc=%d\n", rc);
}

static int spectrum_write(const char *path, const v90m_spec_t *spec)
{
    uint8_t data[V90M_SPEC_HDR + V90M_SPEC_SLICES * V90M_SPEC_BANDS];
    size_t n = v90m_spec_write(spec, data, sizeof data);
    if (n < V90M_SPEC_HDR || n > sizeof data)
        return -1;
    FILE *out = fopen(path, "wb");
    if (!out)
        return -1;
    int ok = fwrite(data, 1, n, out) == n;
    if (fclose(out))
        ok = 0;
    if (!ok)
        unlink(path);
    return ok ? 0 : -1;
}

static void spectrum_save(int final)
{
    if (!spectrum_active || spectrum_saved)
        return;
    if (!final && (!spectrum_rx.frozen || !spectrum_tx.frozen))
        return;
    if (final)
        v90m_spec_attach(modem, NULL, NULL);
    spectrum_saved = 1;
    int rx = spectrum_write(getenv("MODEMLAB_LIB_SPEC_RX"), &spectrum_rx);
    int tx = spectrum_write(getenv("MODEMLAB_LIB_SPEC_TX"), &spectrum_tx);
    fprintf(stderr, "MODEMLAB_SPECTRUM_SAVED rx=%d tx=%d rx_slices=%u tx_slices=%u\n",
            rx == 0, tx == 0, (unsigned)spectrum_rx.n, (unsigned)spectrum_tx.n);
}

/* Public getters only: no inferred modem measurements. */
static int phase2_text(char *reply, size_t len)
{
    v90m_phase2_t p;
    int rc = v90m_get_phase2(modem, &p, sizeof p);
    if (rc < 0) {
        snprintf(reply, len, "ERR rc=%d", rc);
        return rc;
    }
    snprintf(reply, len,
             "OK mode=%d short=%d info0=%d ours=0x%x peer=0x%x probed=%d tilt_valid=%d tilt_db10=%d up_sym=%d up_bps=%d down_bps=%d mp_up_max=%d cp_down=%d projections=%d,%d,%d,%d,%d,%d",
             (int)p.mode, (int)p.short_p2, (int)p.info0_exchanged,
             (unsigned)p.ours.bits, (unsigned)p.peer.bits,
             (int)p.probed, (int)p.tilt_valid, (int)p.tilt_db10,
             (int)p.up_sym_rate, (int)p.up_bps, (int)p.down_bps,
             (int)p.mp_up_max_bps, (int)p.cp_down_bps,
             (int)p.info1d[0].max_rate, (int)p.info1d[1].max_rate,
             (int)p.info1d[2].max_rate, (int)p.info1d[3].max_rate,
             (int)p.info1d[4].max_rate, (int)p.info1d[5].max_rate);
    return V90M_OK;
}

static int diagnostics_text(char *reply, size_t len)
{
    v90m_status s;
    int rc = v90m_get_status(modem, &s, sizeof s);
    if (rc < 0) {
        snprintf(reply, len, "ERR rc=%d", rc);
        return rc;
    }
    snprintf(reply, len,
             "OK selected=%s phase=%d error=%d data=%d tx=%d rx=%d tx_sym=%d rx_sym=%d snr_db10=%d mp_snr_db10=%d rtd=%d echo_delay=%d retrains=%u renegotiations=%u reversals=%u cm=0x%x jm=0x%x cm_pcm=0x%x jm_pcm=0x%x echo_valid=%d echo_in_db10=%d echo_res_db10=%d near_loss_db10=%d far_loss_db10=%d vfc_valid=%d",
             v90m_conn_name(s.diag.selected), (int)s.diag.phase, s.diag.error,
             s.diag.data_reached, s.state.tx_bps, s.state.rx_bps,
             s.tx_sym_rate, s.rx_sym_rate, s.stats.snr_db10, v90m_get_mp_snr(modem),
             s.stats.rtd, s.stats.echo_delay, s.stats.retrains,
             s.stats.renegotiations, s.stats.reversals, s.negotiation.cm_modes,
             s.negotiation.jm_modes, s.negotiation.cm_pcm, s.negotiation.jm_pcm,
             s.echo.valid, s.echo.in_db10, s.echo.res_db10,
             s.echo.near_loss_db10, s.echo.far_loss_db10, s.vfc.valid);
    return V90M_OK;
}

/* Native link diagnostics, not simulated frame counts. */
static void report_link(void)
{
    v90m_ec_status st;
    v90m_link_counts counts = {0};
    v90m_ec_get_status(ec, &st);
    if (st.state != V90M_EC_CONNECTED ||
        (st.protocol != V90M_EC_PROTO_LAPM && st.protocol != V90M_EC_PROTO_MNP))
        return;
    counts.size = sizeof counts;
    counts.peer_busy = st.peer_busy;
    counts.i_sent = (unsigned)st.tx_i;
    counts.i_again = (unsigned)st.tx_i_retx;
    counts.rej_sent = (unsigned)st.tx_rej;
    counts.rej_got = (unsigned)st.rx_rej;
    counts.bad = (unsigned)st.rx_frames_bad;
    counts.t401 = (unsigned)st.t401_expiries;
    v90m_link_report(modem, &counts);
}

#ifdef __linux__
/* Linux abstract datagrams leave no filesystem objects in a call bundle.
 * Every request must carry kernel-supplied credentials for our own UID.
 * Process at the sample-block boundary, never from a signal or extra thread. */
static int control_fd = -1;

static void control_open(void)
{
    struct sockaddr_un addr = {0};
    int one = 1;
    addr.sun_family = AF_UNIX;
    int n = snprintf(addr.sun_path + 1, sizeof addr.sun_path - 1,
                     "modemlab-lib-%lu-%ld", (unsigned long)getuid(), (long)getpid());
    if (n < 0 || (size_t)n >= sizeof addr.sun_path - 1)
        return;
    control_fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (control_fd < 0)
        return;
    if (setsockopt(control_fd, SOL_SOCKET, SO_PASSCRED, &one, sizeof one) ||
        bind(control_fd, (struct sockaddr *)&addr,
             (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + n))) {
        fprintf(stderr, "MODEMLAB_CONTROL_UNAVAILABLE %s\n", strerror(errno));
        close(control_fd);
        control_fd = -1;
        return;
    }
    fprintf(stderr, "MODEMLAB_LIBRARY_CONTROL pid=%ld\n", (long)getpid());
}

static int parse_number(const char *text, long long lo, long long hi, long long *out)
{
    char *end = NULL;
    if (!text || !*text) return -1;
    errno = 0;
    long long n = strtoll(text, &end, 10);
    if (errno || *end || end == text || n < lo || n > hi) return -1;
    *out = n;
    return 0;
}

static int control_request(char *request, char *reply, size_t len, uint32_t samples)
{
    char *save = NULL;
    char *cmd = strtok_r(request, " ", &save);
    char *a = strtok_r(NULL, " ", &save);
    char *b = strtok_r(NULL, " ", &save);
    char *extra = strtok_r(NULL, " ", &save);
    long long x, y;
    int rc = V90M_EINVAL;
    v90m_state state;
    v90m_get_state(modem, &state);

    if (!cmd || extra) return rc;
    if (!strcmp(cmd, "diagnostics") && !a)
        return diagnostics_text(reply, len);
    if (!strcmp(cmd, "phase2") && !a)
        return phase2_text(reply, len);
    if (!strcmp(cmd, "status") && !a) {
        v90m_ec_status st;
        v90m_link_status ls = {0};
        v90m_ec_get_status(ec, &st);
        if (ec_on && !async_dte)
            v90m_ec_get_link_status(ec, &ls);
        snprintf(reply, len,
                 "OK samples=%u connected=%d moving=%d tx=%d rx=%d ec=%d protocol=%d supervisor=%d limit=%d stalls=%u polls=%u cuts=%u raises=%u",
                 (unsigned)samples, state.connected, state.moving, state.tx_bps, state.rx_bps,
                 !ec_on ? -1 : async_dte ? V90M_EC_ASYNC : st.state,
                 !ec_on ? V90M_EC_PROTO_NONE : async_dte ? V90M_EC_PROTO_ASYNC : st.protocol,
                 ls.state, ls.limit, ls.stalls, ls.polls, ls.cuts, ls.raises);
        return V90M_OK;
    }
    if (!strcmp(cmd, "break") && !parse_number(a, 0, 192, &x) &&
        !parse_number(b, 0, 255, &y) && (x == 0 || x == 64 || x == 192)) {
        rc = ec_on && !async_dte ? v90m_ec_send_break(ec, (int)x, (int)y) : V90M_ESTATE;
    } else if (!strcmp(cmd, "abort") && !a) {
        if (!ec_on || async_dte) return V90M_ESTATE;
        v90m_ec_abort(ec);
        control_abort = 1;
        rc = V90M_OK;
    } else if (!strcmp(cmd, "retrain") && !a) {
        rc = v90m_retrain(modem);
    } else if (!strcmp(cmd, "renegotiate") && !a) {
        rc = v90m_renegotiate(modem);
    } else if (!strcmp(cmd, "gap") &&
               !parse_number(a, 0, UINT32_MAX, &x) &&
               !parse_number(b, 1, V90M_LINE_GAP_MAX, &y)) {
        rc = v90m_line_gap(modem, (uint32_t)x, (uint32_t)y);
    } else if ((!strcmp(cmd, "slip") || !strcmp(cmd, "hint")) &&
               !parse_number(a, -V90M_LINE_SLIP_MAX, V90M_LINE_SLIP_MAX, &x) &&
               !parse_number(b, 0, UINT32_MAX, &y)) {
        if (!strcmp(cmd, "slip"))
            rc = x ? v90m_line_slip(modem, (int32_t)x, (uint32_t)y) : V90M_EINVAL;
        else
            rc = v90m_line_hint(modem, (int32_t)x, (uint32_t)y);
    }
    snprintf(reply, len, "%s rc=%d", rc == V90M_OK ? "OK" : "ERR", rc);
    fprintf(stderr, "MODEMLAB_LIBRARY_COMMAND %s %s %s rc=%d\n",
            cmd, a ? a : "-", b ? b : "-", rc);
    return rc;
}

static void control_poll(uint32_t samples)
{
    if (control_fd < 0) return;
    /* Bound the work per 10-ms audio block. */
    for (int i = 0; i < 8; ++i) {
        char request[128], reply[1024] = "ERR invalid request";
        struct sockaddr_un peer = {0};
        struct iovec io = {request, sizeof request - 1};
        union {
            struct cmsghdr align;
            char bytes[CMSG_SPACE(sizeof(struct ucred))];
        } ancillary;
        struct msghdr msg = {0};
        msg.msg_name = &peer;
        msg.msg_namelen = sizeof peer;
        msg.msg_iov = &io;
        msg.msg_iovlen = 1;
        msg.msg_control = ancillary.bytes;
        msg.msg_controllen = sizeof ancillary.bytes;
        ssize_t n = recvmsg(control_fd, &msg, MSG_DONTWAIT);
        if (n < 0) break;
        int allowed = 0;
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
            if (c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_CREDENTIALS &&
                c->cmsg_len >= CMSG_LEN(sizeof(struct ucred))) {
                struct ucred credentials;
                memcpy(&credentials, CMSG_DATA(c), sizeof credentials);
                allowed = credentials.uid == getuid();
            }
        }
        if (!allowed || (msg.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) || n == 0 ||
            memchr(request, 0, (size_t)n))
            continue;
        request[n] = 0;
        control_request(request, reply, sizeof reply, samples);
        if (msg.msg_namelen > offsetof(struct sockaddr_un, sun_path))
            sendto(control_fd, reply, strlen(reply), MSG_DONTWAIT,
                   (struct sockaddr *)&peer, msg.msg_namelen);
        if (control_abort) break;
    }
}

static void control_close(void)
{
    if (control_fd >= 0) close(control_fd);
}
#else
static void control_open(void) {}
static void control_poll(uint32_t samples) { (void)samples; }
static void control_close(void) {}
#endif

/* Change only the public negotiation flags; never replace the codec. */
static void configure_compression(v90m_ec_cfg *cfg)
{
    if (!strcmp(compression_profile, "auto"))
        return;
    cfg->lapm.v42bis_tx = cfg->lapm.v42bis_rx =
        !strcmp(compression_profile, "v42bis");
    cfg->lapm.v44_tx = cfg->lapm.v44_rx =
        !strcmp(compression_profile, "v44");
}

/* Apply the same requested public fields at create and at CONNECTED reset.
 * The native API validates ranges and combinations. No codec is replaced. */
static int configure_ec_fields(v90m_ec_cfg *cfg)
{
    if (config_int("MODEMLAB_LIB_CFG_EC_DETECT", &cfg->detect)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_EC_FALLBACK", &cfg->fallback)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_EC_T400_MS", &cfg->t400_ms)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_EC_ESTABLISH_MS", &cfg->establish_ms)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_EC_COMP_POLICY", &cfg->comp_policy)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_USE_XID", &cfg->lapm.use_xid)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_K_TX", &cfg->lapm.k_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_K_RX", &cfg->lapm.k_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_N401_TX", &cfg->lapm.n401_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_N401_RX", &cfg->lapm.n401_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_FCS32", &cfg->lapm.fcs32)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V42BIS_TX", &cfg->lapm.v42bis_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V42BIS_RX", &cfg->lapm.v42bis_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V42BIS_P1", &cfg->lapm.v42bis_p1)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V42BIS_P2", &cfg->lapm.v42bis_p2)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_TX", &cfg->lapm.v44_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_RX", &cfg->lapm.v44_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_P1_TX", &cfg->lapm.v44_p1_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_P1_RX", &cfg->lapm.v44_p1_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_P2_TX", &cfg->lapm.v44_p2_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_P2_RX", &cfg->lapm.v44_p2_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_P3_TX", &cfg->lapm.v44_p3_tx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_V44_P3_RX", &cfg->lapm.v44_p3_rx)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_T401_MS", &cfg->lapm.t401_ms)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_T403_MS", &cfg->lapm.t403_ms)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_LAPM_N400", &cfg->lapm.n400)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_ENABLE", &cfg->mnp.enable)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_K", &cfg->mnp.k)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_N401", &cfg->mnp.n401)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_OPT", &cfg->mnp.opt)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_FRAMING", &cfg->mnp.framing)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_T401_MIN_MS", &cfg->mnp.t401_min_ms)) return -1;
    if (config_int("MODEMLAB_LIB_CFG_MNP_N400", &cfg->mnp.n400)) return -1;
    return 0;
}

static void log_decisions(void)
{
    v90m_decision d;
    while (v90m_get_decision(modem, &d, sizeof d) > 0) {
        fprintf(stderr,
                "MODEMLAB_LIBRARY_DECISION seq=%u ms=%u shadow=%d rule=%s action=%s tx=%d rx=%d target=%d snr_db10=%d margin_db10=%d evidence=0x%x\n",
                (unsigned)d.seq, (unsigned)d.ms, d.shadow,
                v90m_rule_name(d.rule), v90m_action_name(d.action),
                d.tx_bps, d.rx_bps, d.rx_bps_to, d.snr_db10,
                d.margin_db10, d.evid);
    }
}

static void log_negotiation(void)
{
    v90m_diag d;
    v90m_negotiation n;

    v90m_get_diag(modem, &d);
    v90m_get_negotiation(modem, &n);

    fprintf(stderr,
            "NEGOTIATION phase=%s selected=%s trying=%s basis=%s\n",
            v90m_phase_name(d.phase),
            v90m_conn_name(d.selected),
            v90m_conn_name(n.trying),
            v90m_basis_name(n.basis));

    if (n.far_menu)
        fprintf(stderr,
                "V8 CM modes=0x%x pcm=0x%x JM modes=0x%x pcm=0x%x\n",
                n.cm_modes, n.cm_pcm, n.jm_modes, n.jm_pcm);
}

static void log_line(void)
{
    v90m_stats st;

    v90m_get_stats(modem, &st);

    fprintf(stderr,
            "LINE modulation=%s tx=%d rx=%d",
            v90m_conn_name(st.modulation),
            st.tx_bps, st.rx_bps);

    if (st.snr_db10 >= 0)
        fprintf(stderr, " SNR=%.1f dB", st.snr_db10 / 10.0);

    if (st.rtd >= 0)
        fprintf(stderr, " RTD=%.3f ms", st.rtd / 8.0);

    if (st.echo_delay >= 0)
        fprintf(stderr, " echo_delay=%.3f ms", st.echo_delay / 8.0);

    fprintf(stderr, " retrains=%u renegotiations=%u\n",
            st.retrains, st.renegotiations);

    if (hst_requested)
        fprintf(stderr,
                "MODEMLAB_HST_LINE tx=%d rx=%d reversals=%u\n",
                st.tx_bps, st.rx_bps, st.reversals);
}

static const char *ec_state_name(int value)
{
    switch (value) {
    case V90M_EC_DETECT: return "DETECT";
    case V90M_EC_ESTABLISH: return "ESTABLISH";
    case V90M_EC_CONNECTED: return "CONNECTED";
    case V90M_EC_ASYNC: return "ASYNC";
    case V90M_EC_RELEASING: return "RELEASING";
    case V90M_EC_DISCONNECTED: return "DISCONNECTED";
    default: return "UNKNOWN";
    }
}

static void log_ec(void)
{
    v90m_ec_status st;
    const char *compression = "none";

    v90m_ec_get_status(ec, &st);

    if (st.comp_alg == V90M_EC_COMP_V42BIS)
        compression = "V.42bis";
    else if (st.comp_alg == V90M_EC_COMP_V44)
        compression = "V.44";

    fprintf(stderr,
            "EC state=%s reason=%d compression=%s tx=%d rx=%d "
            "window=%d/%d frame=%d/%d unacked=%d\n",
            ec_state_name(st.state), st.reason,
            compression, st.comp_tx, st.comp_rx,
            st.k_tx, st.k_rx, st.n401_tx, st.n401_rx,
            st.unacked);

    fprintf(stderr,
            "EC STATS frames=%lu bad=%lu tx_i=%lu rx_i=%lu "
            "retx=%lu tx_rej=%lu rx_rej=%lu t401=%lu "
            "violations=%lu\n",
            st.rx_frames, st.rx_frames_bad,
            st.tx_i, st.rx_i, st.tx_i_retx,
            st.tx_rej, st.rx_rej, st.t401_expiries,
            st.violations);

    if (hst_requested)
        fprintf(stderr,
                "MODEMLAB_HST_EC_STATUS "
                "protocol=%d state=%d reason=%d "
                "framing=%d opt=%d streamlined=%d "
                "hst=%d rates=0x%x back300=%d\n",
                st.protocol, st.state, st.reason,
                st.mnp_framing, st.mnp_opt,
                st.mnp_streamlined,
                st.hst, st.hst_rates, st.hst_back300);
}

static int get_bit(void *user)
{
    (void)user;
    if (!ec_on)
        return 1;

    if (async_dte)
        return v90m_async_getbit(async_dte);

    return v90m_ec_tx_bit(ec);
}

static void put_bit(void *user, int bit)
{
    (void)user;
    if (!ec_on)
        return;

    if (async_dte)
        v90m_async_putbit(async_dte, bit);
    else
        v90m_ec_rx_bit(ec, bit);
}

static void on_event(void *user, v90m_event event)
{
    v90m_state state;
    (void)user;

    v90m_get_state(modem, &state);

    switch (event) {
    case V90M_EV_NEGOTIATION:
        log_negotiation();
        break;

    case V90M_EV_DECISION: {
        v90m_decision decision;
        if (v90m_get_decision(modem, &decision, sizeof(decision)) == V90M_OK)
            fprintf(stderr, "MODEMLAB_NATIVE_DECISION %s action=%d\n",
                    v90m_rule_name(decision.rule), (int)decision.action);
        break;
    }

    case V90M_EV_CONNECTED: {
        v90m_ec_cfg cfg;

        if ((legacy_exact_conn && v90m_get_conn(modem) != legacy_exact_conn) ||
            (legacy_exact_rate && (state.tx_bps != legacy_exact_rate ||
                                   state.rx_bps != legacy_exact_rate))) {
            fprintf(stderr, "MODEMLAB_LEGACY_UNEXPECTED_CARRIER %s %d/%d\n",
                    v90m_conn_name(v90m_get_conn(modem)), state.tx_bps, state.rx_bps);
            policy_error = 1;
            break;
        }

        /* The upstream x2/K56 clients are digital test peers. A V.34
         * fallback is not a successful requested proprietary call. */
        if (proprietary_pcm_originator &&
            state.modulation != proprietary_pcm_originator) {
            fprintf(stderr, "MODEMLAB_PCM_UNEXPECTED_CARRIER %s\n",
                    v90m_conn_name(v90m_get_conn(modem)));
            policy_error = 1;
            break;
        }

        if (hst_requested &&
            state.modulation != V90M_CONN_HST &&
            !(hst_xid && state.modulation == V90M_CONN_V22BIS)) {

            fprintf(stderr,
                    "MODEMLAB_HST_UNEXPECTED_CARRIER %s\n",
                    v90m_conn_name(v90m_get_conn(modem)));

            policy_error = 1;
            break;
        }

        if (bell212_requested &&
            (state.modulation != V90M_CONN_BELL212A ||
             state.tx_bps != 1200 ||
             state.rx_bps != 1200)) {

            fprintf(stderr,
                    "MODEMLAB_B212_UNEXPECTED_CARRIER "
                    "%s %d/%d\n",
                    v90m_conn_name(v90m_get_conn(modem)),
                    state.tx_bps, state.rx_bps);

            policy_error = 1;
            break;
        }

        if (bell103_answerer &&
            (state.modulation != V90M_CONN_BELL103 ||
             state.tx_bps != 300 ||
             state.rx_bps != 300)) {

            fprintf(stderr,
                    "MODEMLAB_B103_UNEXPECTED_CARRIER "
                    "%s %d/%d\n",
                    v90m_conn_name(v90m_get_conn(modem)),
                    state.tx_bps, state.rx_bps);

            policy_error = 1;
            break;
        }

        if (v23_half &&
            (state.modulation != V90M_CONN_V23 ||
             state.tx_bps != v23_half || state.rx_bps != v23_half)) {
            fprintf(stderr, "MODEMLAB_V23_HALF_UNEXPECTED_CARRIER\n");
            policy_error = 1;
            break;
        }

        if (async_dte) {
            v90m_async_reset(async_dte);
            ec_on = 1;

            fprintf(stderr, "CONNECT %d/%d %s\n",
                    state.tx_bps, state.rx_bps,
                    v90m_conn_name(v90m_get_conn(modem)));

            log_line();

            fprintf(stderr,
                    "MODEMLAB_EC_PROTOCOL raw\n");

            break;
        }

        v90m_ec_cfg_default(&cfg, originator);
        configure_compression(&cfg);
        if (!hst_xid)
            cfg.detect = !state.odp_bypass;

        if (hst_requested) {
            cfg.mnp.enable = 1;
            if (!hst_xid)
                cfg.fallback = 0;
        }

        if (!strcmp(ec_policy, "lapm")) {
            cfg.fallback = 0;
            cfg.mnp.enable = 0;
        } else if (!strcmp(ec_policy, "mnp")) {
            cfg.detect = 1;
            cfg.fallback = 0;
            cfg.mnp.enable = 1;
        }

        if (configure_ec_fields(&cfg) != 0 ||
            v90m_ec_reset(ec, &cfg) != V90M_OK) {
            fprintf(stderr, "EC reset failed\n");
            policy_error = 1;
            break;
        }
        fprintf(stderr, "MODEMLAB_COMPRESSION_APPLIED %s\n", compression_profile);
        v90m_ec_set_rates(
            ec, state.tx_bps, state.rx_bps
        );

        ec_on = 1;

        if (hst_xid && state.modulation == V90M_CONN_V22BIS) {
            fprintf(stderr, "MODEMLAB_HST_XID_BOOTSTRAP %d/%d\n",
                    state.tx_bps, state.rx_bps);
        } else if (hst_requested) {
            fprintf(stderr,
                    "MODEMLAB_HST_CARRIER %d/%d\n",
                    state.tx_bps, state.rx_bps);
        } else {
            fprintf(stderr, "CONNECT %d/%d %s\n",
                    state.tx_bps, state.rx_bps,
                    v90m_conn_name(v90m_get_conn(modem)));
        }

        log_line();
        break;
    }

    case V90M_EV_RATES:
        if (ec_on && !async_dte)
            v90m_ec_set_rates(
                ec, state.tx_bps, state.rx_bps
            );

        fprintf(stderr, "RATES %d/%d\n",
                state.tx_bps, state.rx_bps);
        log_line();
        break;

    case V90M_EV_DATA_STOPPED:
        if (ec_on && !async_dte)
            v90m_ec_line_stopped(ec);

        if (hst_xid) {
            hst_xid_stopped = 1;
            hst_xid_moving = 0;
        }
        fprintf(stderr, "DATA STOPPED\n");
        if (recovery_requested)
            recovery_stopped = 1;
        break;

    case V90M_EV_DATA_MOVING:
        if (ec_on && !async_dte)
            v90m_ec_line_restored(ec);

        if (hst_xid && hst_xid_stopped && state.modulation == V90M_CONN_HST)
            hst_xid_moving = 1;
        fprintf(stderr, "DATA MOVING\n");
        if (recovery_requested && recovery_stopped && !recovery_resumed) {
            recovery_resumed = 1;
            fprintf(stderr, "MODEMLAB_RECOVERY_RESUMED rx=%llu\n", received);
        }
        break;

    case V90M_EV_ENDED: {
        v90m_diag d;
        v90m_data_end e;

        v90m_get_diag(modem, &d);
        v90m_get_data_end(modem, &e);

        if (state.end == V90M_END_CLEARDOWN_OURS)
            fprintf(stderr, "MODEMLAB_CLEARDOWN_OURS\n");
        fprintf(stderr, "NO CARRIER reason=%d\n",
                (int)state.end);

        fprintf(stderr,
                "END phase=%s selected=%s error=%s "
                "check=%s stage=%s data_reached=%d\n",
                v90m_phase_name(d.phase),
                v90m_conn_name(d.selected),
                v90m_err_name(d.error),
                v90m_stop_name(e.check),
                v90m_stage_name(e.stage),
                d.data_reached);

        log_line();
        break;
    }

    default:
        fprintf(stderr, "EVENT %d\n", (int)event);
        break;
    }
}

static int select_mode(v90m_cfg *cfg, const char *mode)
{
    if (!strcmp(mode, "v90")) {
        cfg->modulations &= ~V90M_MOD_V92;
    } else if (!strcmp(mode, "v92")) {
        cfg->modulations |=
            V90M_MOD_V90 | V90M_MOD_V92;
        cfg->max_up_bps = 48000;
    } else if (!strcmp(mode, "x2")) {
        cfg->modulations &=
            ~(V90M_MOD_V90 | V90M_MOD_V92);
        cfg->modulations |=
            V90M_MOD_V34 | V90M_MOD_X2;
        if (originator) {
            cfg->modulations = V90M_MOD_V34 | V90M_MOD_X2;
            proprietary_pcm_originator = V90M_CONN_X2;
        }
    } else if (!strcmp(mode, "k56")) {
        cfg->modulations &=
            ~(V90M_MOD_V90 | V90M_MOD_V92);
        cfg->modulations |=
            V90M_MOD_V34 | V90M_MOD_K56;
        if (originator) {
            cfg->modulations = V90M_MOD_V34 | V90M_MOD_K56;
            proprietary_pcm_originator = V90M_CONN_K56FLEX;
        }
    } else if (!strcmp(mode, "hst-xid")) {
        if (strcmp(ec_policy, "auto"))
            return -1;
        hst_requested = hst_xid = 1;
        cfg->modulations = V90M_MOD_V22 | V90M_MOD_HST;
        if (!originator)
            cfg->modulations |= V90M_OPT_HST_XID;
    } else if (!strcmp(mode, "hst")) {
        if (originator || strcmp(ec_policy, "auto"))
            return -1;

        hst_requested = 1;
        cfg->modulations = V90M_MOD_HST;
        cfg->max_down_bps = 16800;
        cfg->max_up_bps = 16800;
    } else if (!strcmp(mode, "v34")) {
        cfg->modulations = V90M_MOD_V34;
    } else if (!strcmp(mode, "v32")) {
        /* Exact V.32 is identified by the remote rate signal. A rate
         * ceiling alone cannot force a legacy V.32 wire handshake. */
        cfg->modulations = V90M_MOD_V32BIS;
        cfg->max_down_bps = cfg->max_up_bps = 9600;
        legacy_exact_conn = V90M_CONN_V32;
    } else if (!strncmp(mode, "v32bis-", 7)) {
        char *end = NULL;
        long rate = strtol(mode + 7, &end, 10);
        if (*end || (rate != 4800 && rate != 7200 && rate != 9600 &&
                     rate != 12000 && rate != 14400))
            return -1;
        cfg->modulations = V90M_MOD_V32BIS;
        cfg->max_down_bps = cfg->max_up_bps = (int)rate;
        legacy_exact_rate = (int)rate;
    } else if (!strcmp(mode, "v32bis")) {
        cfg->modulations = V90M_MOD_V32BIS;
    } else if (!strcmp(mode, "v32terbo")) {
        cfg->modulations = V90M_MOD_V32BIS | V90M_MOD_V32TERBO;
        cfg->max_down_bps = cfg->max_up_bps = 19200;
    } else if (!strcmp(mode, "vfc")) {
        cfg->modulations = V90M_MOD_VFC;
        cfg->max_down_bps = cfg->max_up_bps = 28800;
    } else if (!strcmp(mode, "v23c") || !strcmp(mode, "v23-600") ||
               !strcmp(mode, "v23-reverse") || !strcmp(mode, "v23-reverse-600") ||
               !strcmp(mode, "v23-half") || !strcmp(mode, "v23-half-600")) {
        if (strcmp(ec_policy, "auto") &&
            (strcmp(ec_policy, "raw") || strstr(mode, "half")))
            return -1;
        v23_requested = 1;
        cfg->modulations = V90M_MOD_V23;
        if (strstr(mode, "half")) {
            const char *count = getenv("MODEMLAB_V23_BYTES");
            char *end = NULL;
            v23_bytes = count ? strtoul(count, &end, 10) : 0;
            if (!count || !end || *end || !v23_bytes || v23_bytes > 256)
                return -1;
            v23_half = strstr(mode, "600") ? 600 : 1200;
            cfg->modulations |= V90M_OPT_V23_HALF;
            if (!originator)
                cfg->modulations |= V90M_MOD_V22;
        }
        if (strstr(mode, "reverse"))
            cfg->options |= V90M_OPT_V23_CALLER_FWD;
        if (strstr(mode, "600"))
            cfg->max_down_bps = cfg->max_up_bps = 600;
    } else if (!strcmp(mode, "v22-1200")) {
        /* The rate is selected by the peer; V.22 rate ceilings are unused. */
        cfg->modulations = V90M_MOD_V22;
        legacy_exact_conn = V90M_CONN_V22;
        legacy_exact_rate = 1200;
    } else if (!strcmp(mode, "v22bis")) {
        cfg->modulations = V90M_MOD_V22;
    } else if (!strcmp(mode, "v21")) {
        cfg->modulations = V90M_MOD_V21;
    } else if (!strcmp(mode, "b103")) {
        cfg->modulations = V90M_MOD_BELL103;

        if (!originator) {
            /*
             * The public library's Bell 103 answerer
             * enters legacy detection through V.22.
             *
             * Enable only the additional modulation
             * required to reach that detection path.
             * Reject non-Bell-103 connections in the
             * CONNECTED event before exposing DATA.
             */
            bell103_answerer = 1;
            cfg->modulations |= V90M_MOD_V22;

            fprintf(stderr,
                    "MODEMLAB_B103_ANSWER_MASK v22\n");
        }
    } else if (!strcmp(mode, "b212")) {
        bell212_requested = 1;

        cfg->modulations = V90M_MOD_BELL212A;

        if (!originator)
            cfg->modulations |= V90M_MOD_V22;

        fprintf(stderr,
                "MODEMLAB_B212_PROFILE %s\n",
                originator ? "originate" : "answer");
    } else {
        return -1;
    }

    cfg->modulations |= V90M_OPT_NEG_EVENTS;
    return 0;
}

/*
 * The originator receives and sends binary DTE bytes over
 * an inherited Unix socket. G.711 remains on stdin/stdout.
 * No terminal status is written to either binary stream.
 */
static size_t payload_write_space(void)
{
    if (!async_dte)
        return v90m_ec_write_space(ec);

    /* The asynchronous API has fixed 512-byte
     * queues. Count the transmitting character
     * conservatively as occupied space. */
    size_t pending = v90m_async_tx_pending(async_dte);

    return pending < 512 ? 512 - pending : 0;
}

static size_t payload_read(
    uint8_t *buf, size_t len
)
{
    if (async_dte)
        return v90m_async_read(async_dte, buf, len);

    int opt, len10ms;
    while (v90m_ec_get_break(ec, &opt, &len10ms))
        fprintf(stderr, "MODEMLAB_LIBRARY_BREAK_RX opt=0x%x len10ms=%d\n", opt, len10ms);
    return v90m_ec_read(ec, buf, len);
}

static size_t payload_write(
    const uint8_t *buf, size_t len
)
{
    if (async_dte)
        return v90m_async_write(async_dte, buf, len);

    return v90m_ec_write(ec, buf, len);
}

static int pump_originator(void)
{
    uint8_t input[256];
    size_t space;
    ssize_t n;
    int current = async_dte
        ? V90M_EC_ASYNC
        : v90m_ec_state(ec);

    if (current != V90M_EC_CONNECTED &&
        current != V90M_EC_ASYNC)
        return 0;

    if (!dte_ready) {
        dte_ready = 1;
        fprintf(stderr, "MODEMLAB_DTE_READY\n");
    }

    if (!pending_length) {
        pending_length = payload_read(
            pending_dte, sizeof pending_dte
        );
    }

    if (pending_length) {
        n = send(
            dte_fd, pending_dte, pending_length,
            MSG_DONTWAIT | MSG_NOSIGNAL
        );

        if (n > 0) {
            received += (unsigned long long)n;
            pending_length -= (size_t)n;

            memmove(
                pending_dte, pending_dte + n,
                pending_length
            );
        } else if (n == 0 ||
                   (errno != EAGAIN &&
                    errno != EWOULDBLOCK &&
                    errno != EINTR)) {
            fprintf(stderr, "DTE output failed\n");
            return -1;
        }
    }

    if (cleardown_stage)
        return 0;

    space = payload_write_space();

    if (v23_half) {
        if (echoed >= v23_bytes)
            return 0;
        if (space > v23_bytes - echoed)
            space = v23_bytes - echoed;
    }

    if (space > sizeof input)
        space = sizeof input;

    if (!space)
        return 0;

    n = recv(dte_fd, input, space, MSG_DONTWAIT);

    if (n > 0) {
        size_t written = payload_write(
            input, (size_t)n
        );

        echoed += written;

        if (written != (size_t)n) {
            fprintf(stderr, "Incomplete DTE input\n");
            return -1;
        }
    } else if (n == 0 && native_cleardown) {
        cleardown_stage = 1;
        fprintf(stderr, "MODEMLAB_CLEARDOWN_REQUEST\n");
    } else if (n == 0 ||
               (errno != EAGAIN &&
                errno != EWOULDBLOCK &&
                errno != EINTR)) {
        fprintf(stderr, "DTE input failed\n");
        return -1;
    }

    return 0;
}


/* Bounded two-turn experiment. Request the native switched carrier
 * only after the entire burst is queued; the answerer waits for a
 * received carrier and native QUIET, not a guessed timer. */
static int v23_half_tick(void)
{
    int turn = v90m_v23_turn(modem);
    if (turn < 0 || received > v23_bytes || echoed > v23_bytes)
        return -1;
    if (turn != v23_last_turn) {
        fprintf(stderr, "MODEMLAB_V23_TURN %d\n", turn);
        v23_last_turn = turn;
    }
    if (turn == V90M_V23_RECEIVING)
        v23_saw_receive = 1;
    if (turn == V90M_V23_SENDING && v23_stage == 1)
        v23_saw_send = 1;
    if (v23_stage == 0 && echoed == v23_bytes &&
        turn == V90M_V23_QUIET &&
        (originator || (v23_saw_receive && received == v23_bytes))) {
        int rc = v90m_v23_rts(modem, 1);
        fprintf(stderr, "MODEMLAB_V23_RTS on rc=%d bytes=%lu\n", rc, v23_bytes);
        if (rc != V90M_OK) return -1;
        v23_stage = 1;
    }
    if (v23_stage == 1 && v23_saw_send &&
        !v90m_async_tx_pending(async_dte)) {
        int rc = v90m_v23_rts(modem, 0);
        fprintf(stderr, "MODEMLAB_V23_RTS off rc=%d bytes=%lu\n", rc, v23_bytes);
        if (rc != V90M_OK) return -1;
        v23_stage = 2;
    }
    return 0;
}

int main(int argc, char **argv)
{
    v90m_cfg cfg;
    v90m_ec_cfg ecc;
    v90m_state state;

    uint8_t rx[2 * BLOCK], tx[2 * BLOCK], payload[256];
    int16_t linear_rx[BLOCK], linear_tx[BLOCK];
    const char *format = getenv("MODEMLAB_LIB_STREAM_FORMAT");
    int stream_linear_rx = 0, stream_linear_tx = 0;
    if (format && *format) {
        if (!strcmp(format, "linear")) {
            stream_linear_rx = stream_linear_tx = 1;
        } else if (!strcmp(format, "lin-rx")) {
            stream_linear_rx = 1;
        } else if (strcmp(format, "g711")) {
            fprintf(stderr, "Invalid native stream format\n");
            return 2;
        }
    }
    size_t rx_bytes = BLOCK * (stream_linear_rx ? 2 : 1);
    size_t tx_bytes = BLOCK * (stream_linear_tx ? 2 : 1);
    size_t got;

    int err = 0;
    int last_ec = -1;
    unsigned blocks = 0;
    int status = 0;

    const char *profile = argc > 1 ? argv[1] : "v90";
    const char *mode = profile;
    uint32_t profile_options = 0;
    int final_tx = 0, final_rx = 0;
    if (!strcmp(profile, "x2-31200")) {
        mode = "x2";
        profile_options = V90M_OPT_X2_UP31200;
    } else if (!strcmp(profile, "k56-real")) {
        mode = "k56";
        profile_options = V90M_OPT_K56_REAL;
    } else if (!strcmp(profile, "k56-v2")) {
        mode = "k56";
        profile_options = V90M_OPT_K56_V2_ONLY;
    } else if (!strcmp(profile, "k56-60k")) {
        mode = "k56";
        profile_options = V90M_OPT_K56_58_60;
    }

    if (argc > 2)
        ec_policy = argv[2];

    if (argc > 3) {
        char *end;
        long fd;

        if (argc != 5 || (strcmp(argv[3], "--originate") &&
                          strcmp(argv[3], "--answer-dte"))) {
            fprintf(stderr, "Invalid originator arguments\n");
            return 2;
        }

        fd = strtol(argv[4], &end, 10);

        if (*end || fd < 3 || fd > 1048576) {
            fprintf(stderr, "Invalid DATA descriptor\n");
            return 2;
        }

        originator = !strcmp(argv[3], "--originate");
        dte_fd = (int)fd;
    }

    const char *requested_cleardown = getenv("MODEMLAB_LIB_CLEARDOWN");
    native_cleardown = originator && requested_cleardown && !strcmp(requested_cleardown, "1");
    if (native_cleardown && (strcmp(ec_policy, "lapm") ||
        (strcmp(mode, "v34") && strcmp(mode, "v90") && strcmp(mode, "v92")))) {
        fprintf(stderr, "Unsupported native cleardown profile\n");
        return 2;
    }

    const char *requested_recovery = getenv("MODEMLAB_LIB_RECOVERY");
    if (requested_recovery)
        recovery_profile = requested_recovery;
    if (strcmp(recovery_profile, "off") &&
        (originator || strcmp(ec_policy, "lapm") ||
         (strcmp(mode, "v34") && strcmp(mode, "v90") && strcmp(mode, "v92")) ||
         (strcmp(recovery_profile, "retrain") && strcmp(recovery_profile, "renegotiate")))) {
        fprintf(stderr, "Unsupported recovery profile\n");
        return 2;
    }

    const char *requested_compression = getenv("MODEMLAB_LIB_COMPRESSION");
    if (requested_compression)
        compression_profile = requested_compression;
    if (strcmp(compression_profile, "auto") &&
        (strcmp(ec_policy, "lapm") ||
         (strcmp(mode, "v34") && strcmp(mode, "v90") && strcmp(mode, "v92")) ||
         (strcmp(compression_profile, "none") &&
          strcmp(compression_profile, "v42bis") && strcmp(compression_profile, "v44")))) {
        fprintf(stderr, "Unsupported compression profile\n");
        return 2;
    }

    if (strcmp(ec_policy, "auto") &&
        strcmp(ec_policy, "lapm") &&
        !(raw_mode(mode) && !strcmp(ec_policy, "raw")) &&
        !(!originator && mnp_mode(mode) && !strcmp(ec_policy, "mnp"))) {
        fprintf(stderr, "Unsupported EC policy: %s\n",
                ec_policy);
        return 2;
    }

    setvbuf(stderr, NULL, _IONBF, 0);

    v90m_cfg_default(&cfg);

    cfg.role = originator
        ? V90M_ROLE_ORIGINATE
        : V90M_ROLE_ANSWER;
    const char *law = getenv("MODEMLAB_LIB_G711");
    if (law && strcmp(law, "ulaw") && strcmp(law, "alaw")) {
        fprintf(stderr, "Invalid G.711 law\n");
        return 2;
    }
    cfg.alaw = law && !strcmp(law, "alaw");
    const char *unquantized = getenv("MODEMLAB_LIB_STREAM_UNQUANTIZED");
    if (unquantized && !strcmp(unquantized, "1")) {
        if (originator || !stream_linear_rx) {
            fprintf(stderr, "Unquantized receive requires an answering linear input\n");
            return 2;
        }
        cfg.codec_linear_rx = 1;
    }
    cfg.max_down_bps = 56000;
    cfg.max_up_bps = 33600;

    cfg.getbit = get_bit;
    cfg.putbit = put_bit;
    cfg.on_event = on_event;

    if (select_mode(&cfg, mode) != 0) {
        fprintf(stderr, "Unsupported mode: %s\n", mode);
        return 2;
    }

    if (!originator && !strcmp(ec_policy, "raw"))
        cfg.options |= V90M_OPT_NO_V8;

    if (profile_options) {
        if (strcmp(ec_policy, "auto") ||
            (!strcmp(profile, "k56-60k") && cfg.alaw)) {
            fprintf(stderr, "Unsupported proprietary PCM profile policy/law\n");
            return 2;
        }
        /* The real-server training and version advertisement are answerer
         * options. The two rate extensions are enabled at both ends. */
        if (!originator || (profile_options != V90M_OPT_K56_REAL &&
                            profile_options != V90M_OPT_K56_V2_ONLY))
            cfg.options |= profile_options;
        if (!strcmp(profile, "k56-60k")) {
            if (originator)
                cfg.max_up_bps = 60000;
            else
                cfg.max_down_bps = 60000;
        }
        if (originator)
            proprietary_pcm_originator = !strcmp(mode, "x2")
                ? V90M_CONN_X2 : V90M_CONN_K56FLEX;
    }

    if (cfg.alaw && !strcmp(mode, "x2"))
        cfg.options |= V90M_OPT_X2_ALAW;
    if (cfg.alaw && !strcmp(mode, "k56"))
        cfg.options |= V90M_OPT_K56_ALAW;

    /* x2/K56 test peers consume the original G.711 octets, unlike
     * the analogue V.90/V.92 receiver. Keep them on process_g711. */
    if (proprietary_pcm_originator) {
        if (stream_linear_rx) {
            fprintf(stderr, "Native proprietary PCM test caller requires exact G.711 codewords\n");
            return 2;
        }
        fprintf(stderr, "MODEMLAB_PCM_RX native-codewords\n");
    }

    const int pcm_originator = originator &&
        (!strcmp(mode, "v90") || !strcmp(mode, "v92"));

    if (pcm_originator) {
        cfg.modulations =
            V90M_MOD_V34 |
            V90M_MOD_V90 |
            V90M_OPT_NEG_EVENTS;

        if (!strcmp(mode, "v92"))
            cfg.modulations |= V90M_MOD_V92;

        if (stream_linear_rx)
            fprintf(stderr, "MODEMLAB_PCM_RX linear-host\n");
        else
            fprintf(stderr,
                    "MODEMLAB_PCM_RX linear-decoded-%s\n", cfg.alaw ? "pcma" : "pcmu");
    }

    const char *option_text = getenv("MODEMLAB_LIB_OPTIONS");
    uint32_t requested_options = 0;
    if (option_text && *option_text) {
        char *end = NULL;
        errno = 0;
        unsigned long n = strtoul(option_text, &end, 16);
        const uint32_t allowed = V90M_OPT_V34_TX_CAP |
        V90M_OPT_NO_QC |
        V90M_OPT_X2_SERVER_RETRAIN |
        V90M_OPT_K56_V1 |
        V90M_OPT_K56_V1_NO_TRN1B |
        V90M_OPT_V34_NO_3429 |
        V90M_OPT_NO_ECHO_SEARCH |
        V90M_OPT_V32_SLIP_REPAIR |
        V90M_OPT_RETRAIN_CLEAN |
        V90M_OPT_V92_RATE_UP |
        V90M_OPT_V92_UP_LC |
        V90M_OPT_V90_SLIP_REPAIR |
        V90M_OPT_UP_SLIP_REPAIR |
        V90M_OPT_CLICK_RENEG |
        V90M_OPT_NO_VFC_WEBTV_T1 |
        V90M_OPT_V23_EARLY |
        V90M_OPT_DECISION_EVENTS | V90M_OPT_NO_V8 |
        V90M_OPT_HST_FWD_FULL | V90M_OPT_HST_FULL_LEVEL | V90M_OPT_HST_ADAPT;
        if (errno || end == option_text || *end || n > UINT32_MAX ||
            (n & ~(unsigned long)allowed)) {
            fprintf(stderr, "Invalid native option mask\n");
            return 2;
        }
        requested_options = (uint32_t)n;
        cfg.options |= requested_options;
    }

    if (config_int("MODEMLAB_LIB_CFG_TX_LEVEL", &cfg.tx_level) ||
        config_int("MODEMLAB_LIB_CFG_MAX_TX_CODE", &cfg.max_tx_code) ||
        config_int("MODEMLAB_LIB_CFG_MAX_DOWN_BPS", &cfg.max_down_bps) ||
        config_int("MODEMLAB_LIB_CFG_MAX_UP_BPS", &cfg.max_up_bps) ||
        config_int("MODEMLAB_LIB_CFG_ECHO_DELAY", &cfg.echo_delay) ||
        config_int("MODEMLAB_LIB_CFG_SEND_CI", &cfg.send_ci) ||
        config_int("MODEMLAB_LIB_CFG_K56_SHIFT", &cfg.k56_shift) ||
        config_int("MODEMLAB_LIB_CFG_QC_LEVEL_DB10", &cfg.qc_level_db10))
        return 2;

    v90m_ec_cfg_default(&ecc, originator);
    configure_compression(&ecc);

    if (hst_requested) {
        ecc.mnp.enable = 1;
        if (!hst_xid)
            ecc.fallback = 0;
    }

    if (!strcmp(ec_policy, "lapm")) {
        ecc.fallback = 0;
        ecc.mnp.enable = 0;
    } else if (!strcmp(ec_policy, "mnp")) {
        ecc.detect = 1;
        ecc.fallback = 0;
        ecc.mnp.enable = 1;
    }

    if (configure_ec_fields(&ecc) != 0)
        return 2;
    ec = v90m_ec_create(&ecc, &err);

    if (!ec) {
        fprintf(stderr, "EC create error: %d\n", err);
        return 1;
    }

    /*
     * V.21 uses the public start-stop transport under
     * automatic policy. V.42 detection on this path
     * produced invalid application bytes during
     * interoperability testing.
     *
     * Bell 103 also uses start-stop without EC,
     * as documented by the public library API.
     *
     * Explicit EC policies and other modulations
     * retain their separate existing transport.
     */
    if (((!strcmp(mode, "v21") || !strcmp(mode, "b103") || v23_requested) &&
         !strcmp(ec_policy, "auto")) ||
        !strcmp(ec_policy, "raw")) {

        async_dte = v90m_async_create(&err);

        if (!async_dte) {
            fprintf(stderr,
                    "Async create error: %d\n", err);

            v90m_ec_destroy(ec);
            return 1;
        }

        if (!strcmp(ec_policy, "raw"))
            fprintf(stderr, "MODEMLAB_V14_RAW_TRANSPORT 1\n");
        if (!strcmp(mode, "b212") || !strcmp(mode, "b103") ||
            v23_requested || !strcmp(mode, "v21"))
            fprintf(stderr, "%s\n",
                    !strcmp(mode, "b212")
                        ? "MODEMLAB_B212_RAW_TRANSPORT 1"
                        : !strcmp(mode, "b103")
                            ? "MODEMLAB_B103_ASYNC_TRANSPORT 1"
                            : v23_requested ? "MODEMLAB_V23_ASYNC_TRANSPORT 1"
                            : "MODEMLAB_V21_ASYNC_TRANSPORT 1");
    }

    modem = v90m_create(&cfg, &err);

    if (!modem) {
        fprintf(stderr, "Modem create error: %d\n", err);
        v90m_async_destroy(async_dte);
        v90m_ec_destroy(ec);
        return 1;
    }

    if (hst_requested) {
        err = v90m_ec_link_hst(ec, modem);

        if (err != V90M_OK) {
            fprintf(stderr,
                    "HST endpoint link failed: %d\n", err);

            v90m_destroy(modem);
            v90m_async_destroy(async_dte);
            v90m_ec_destroy(ec);
            return 1;
        }

        fprintf(stderr,
                "MODEMLAB_HST_ENDPOINT_LINKED 1\n");
    }

    fprintf(stderr, "MODEMLAB_LIBRARY_OPTIONS %s requested=0x%x configured=0x%x\n",
            originator ? "caller" : "answerer", (unsigned)requested_options, (unsigned)cfg.options);
    fprintf(stderr, "MODEMLAB_EC_POLICY %s\n",
            ec_policy);

    fprintf(stderr, "MODEMLAB_G711_LAW %s\n", cfg.alaw ? "alaw" : "ulaw");
    fprintf(stderr,
            "READY libv90modem=%s mode=%s mask=0x%x\n",
            v90m_version(), profile, cfg.modulations);

    fprintf(stderr, "MODEMLAB_STREAM_FORMAT rx=%s tx=%s unquantized=%d\n",
            stream_linear_rx ? "s16le" : "g711",
            stream_linear_tx ? "s16le" : "g711", cfg.codec_linear_rx);
    spectrum_start();
    control_open();
    while ((got = fread(rx, 1, rx_bytes, stdin)) == rx_bytes) {
        spectrum_save(0);
        control_poll((uint32_t)(blocks * BLOCK));
        if (control_abort) {
            fprintf(stderr, "MODEMLAB_LIBRARY_LINK_ABORTED\n");
            status = 1;
            break;
        }
        if (stream_linear_rx) {
            for (size_t i = 0; i < BLOCK; ++i) {
                unsigned word = (unsigned)rx[2*i] | ((unsigned)rx[2*i+1] << 8);
                linear_rx[i] = (int16_t)((int)word - (word >= 32768u ? 65536 : 0));
            }
            if (stream_linear_tx) {
                err = v90m_process_linear(modem, linear_rx, linear_tx, BLOCK);
                if (err == V90M_OK) {
                    for (size_t i = 0; i < BLOCK; ++i) {
                        uint16_t word = (uint16_t)linear_tx[i];
                        tx[2*i] = (uint8_t)word;
                        tx[2*i+1] = (uint8_t)(word >> 8);
                    }
                }
            } else {
                err = v90m_process_lin_rx(modem, linear_rx, tx, BLOCK);
            }
        } else if (pcm_originator) {
            for (size_t i = 0; i < BLOCK; ++i)
                linear_rx[i] = v90m_g711_decode(cfg.alaw, rx[i]);

            err = v90m_process_lin_rx(
                modem, linear_rx, tx, BLOCK
            );
        } else {
            err = v90m_process_g711(
                modem, rx, tx, BLOCK
            );
        }

        if (err != V90M_OK) {
            fprintf(stderr, "DSP error: %d\n", err);
            status = 1;
            break;
        }

        if (fwrite(tx, 1, tx_bytes, stdout) != tx_bytes ||
            fflush(stdout) != 0) {
            status = 1;
            break;
        }

        if (requested_options & V90M_OPT_DECISION_EVENTS)
            log_decisions();

        if (policy_error) {
            status = 1;
            break;
        }

        if (ec_on) {
            size_t space, n, written;
            int current_ec;

            if (!async_dte) {
                v90m_ec_tick(ec, 10);
                report_link();

                current_ec = v90m_ec_state(ec);

                if (current_ec != last_ec) {
                    fprintf(stderr,
                            "EC STATE %d (%s)\n",
                            current_ec, ec_state_name(current_ec));
                    last_ec = current_ec;
                    log_ec();

                    if (current_ec == V90M_EC_CONNECTED ||
                        current_ec == V90M_EC_ASYNC) {
                        v90m_ec_status st;
                        const char *protocol = "unknown";

                        v90m_ec_get_status(ec, &st);

                        if (current_ec == V90M_EC_ASYNC ||
                            st.protocol == V90M_EC_PROTO_ASYNC)
                            protocol = "raw";
                        else if (st.protocol == V90M_EC_PROTO_LAPM)
                            protocol = "lapm";
                        else if (st.protocol == V90M_EC_PROTO_MNP)
                            protocol = "mnp";

                        fprintf(stderr,
                                "MODEMLAB_EC_PROTOCOL %s\n",
                                protocol);

                        if (hst_requested && !hst_xid) {
                            if (current_ec != V90M_EC_CONNECTED ||
                                st.protocol != V90M_EC_PROTO_MNP) {

                                fprintf(stderr,
                                        "MODEMLAB_HST_INVALID_LINK\n");

                                status = 1;
                                break;
                            }

                            if (!hst_link_ready) {
                                v90m_get_state(modem, &state);

                                if (state.modulation != V90M_CONN_HST) {
                                    status = 1;
                                    break;
                                }

                                hst_link_ready = 1;

                                fprintf(stderr,
                                        "MODEMLAB_HST_LINK_READY "
                                        "profile=%d rates=0x%x "
                                        "back300=%d\n",
                                        st.hst, st.hst_rates,
                                        st.hst_back300);

                                fprintf(stderr,
                                        "CONNECT %d/%d %s\n",
                                        state.tx_bps, state.rx_bps,
                                        v90m_conn_name(v90m_get_conn(modem)));
                            }
                        }

                        if ((!strcmp(ec_policy, "lapm") ||
                             !strcmp(ec_policy, "mnp")) &&
                            strcmp(protocol, ec_policy)) {
                            fprintf(stderr,
                                    "Required %s not established\n", ec_policy);
                            status = 1;
                            break;
                        }
                    }
                }
            }

            /* XID starts on V.22bis. The same EC endpoint owns the
             * transition; do not reset on RATES or release DTE data
             * until HST, MNP and DATA_MOVING all agree. */
            if (hst_xid && !hst_link_ready && hst_xid_moving &&
                v90m_ec_state(ec) == V90M_EC_CONNECTED) {
                v90m_state state;
                v90m_ec_status st;
                v90m_hst_info hi;
                v90m_get_state(modem, &state);
                v90m_ec_get_status(ec, &st);
                if (state.modulation == V90M_CONN_HST &&
                    st.protocol == V90M_EC_PROTO_MNP && st.hst &&
                    v90m_ec_get_hst_info(ec, &hi) == V90M_OK &&
                    hi.via == V90M_HST_VIA_XID &&
                    (hi.trigger == V90M_HST_BY_DM || hi.trigger == V90M_HST_BY_CARRIER)) {
                    hst_link_ready = 1;
                    fprintf(stderr,
                        "MODEMLAB_HST_XID_READY tx=%d rx=%d trigger=%d\n",
                        state.tx_bps, state.rx_bps, hi.trigger);
                    fprintf(stderr, "MODEMLAB_EC_PROTOCOL mnp\n");
                    fprintf(stderr, "CONNECT %d/%d %s\n",
                        state.tx_bps, state.rx_bps, v90m_conn_name(v90m_get_conn(modem)));
                }
            }

            if (dte_fd >= 0) {
                if ((originator ? (!hst_xid || hst_link_ready) : (!hst_requested || hst_link_ready)) &&
                    pump_originator() != 0) {
                    status = 1;
                    break;
                }
            } else if (!hst_requested || hst_link_ready) {
                space = payload_write_space();

                if (space > sizeof payload)
                    space = sizeof payload;

                n = payload_read(payload, space);

                if (n) {
                    received += n;
                    written = payload_write(payload, n);
                    echoed += written;

                    if (written != n) {
                        fprintf(stderr,
                                "Incomplete EC echo\n");
                        status = 1;
                        break;
                    }
                }
            }
        }

        if (v23_half && ec_on && v23_half_tick() != 0) {
            fprintf(stderr, "MODEMLAB_V23_HALF_POLICY_ERROR\n");
            status = 1;
            break;
        }

        /* One host request, outside the event callback and after user data.
         * Keep the EC endpoint and queues intact across the operation. */
        if (!originator && !recovery_requested &&
            strcmp(recovery_profile, "off") && ec_on && !async_dte &&
            v90m_ec_state(ec) == V90M_EC_CONNECTED && received >= 1024) {
            recovery_requested = 1;
            fprintf(stderr, "MODEMLAB_RECOVERY_REQUEST %s rx=%llu\n",
                    recovery_profile, received);
            int rc = !strcmp(recovery_profile, "retrain")
                ? v90m_retrain(modem) : v90m_renegotiate(modem);
            fprintf(stderr, "MODEMLAB_RECOVERY_RETURN %d\n", rc);
            if (rc != V90M_OK) {
                status = 1;
                break;
            }
        }

        /* Drain acknowledged user data, release LAPM, then end the carrier.
         * Keep processing samples throughout; no SIP shortcut qualifies. */
        if (cleardown_stage) {
            if (++cleardown_blocks > 1000) {
                fprintf(stderr, "Native cleardown timed out\n");
                status = 1;
                break;
            }
            if (cleardown_stage == 1 && v90m_ec_tx_idle(ec) && !pending_length) {
                fprintf(stderr, "MODEMLAB_CLEARDOWN_LAPM_RELEASE\n");
                v90m_ec_release(ec);
                cleardown_stage = 2;
            }
            if (cleardown_stage == 2 && v90m_ec_state(ec) == V90M_EC_DISCONNECTED
                && !v90m_ec_tx_busy(ec)) {
                fprintf(stderr, "MODEMLAB_CLEARDOWN_LAPM_DRAINED\n");
                int rc = v90m_cleardown(modem);
                fprintf(stderr, "MODEMLAB_CLEARDOWN_RETURN %d\n", rc);
                if (rc != V90M_OK) {
                    status = 1;
                    break;
                }
                cleardown_stage = 3;
            }
        }

        if (++blocks % 500 == 0 && ec_on) {
            log_line();

            if (!async_dte)
                log_ec();
        }

        v90m_get_state(modem, &state);

        if (state.moving && state.end == V90M_END_NONE) {
            final_tx = state.tx_bps;
            final_rx = state.rx_bps;
        }
        if (state.end != V90M_END_NONE)
            break;
    }

    if (format && *format && (ferror(stdin) || (got > 0 && got < rx_bytes))) {
        fprintf(stderr, "MODEMLAB_STREAM_TRUNCATED received=%zu expected=%zu\n", got, rx_bytes);
        status = 1;
    }

    if (ec_on && !async_dte)
        log_ec();

    if (hst_requested) {
        log_line();

        if (!hst_link_ready)
            status = 1;
    }

    if (v23_half) {
        int ok = v23_stage == 2 && v23_saw_send && v23_saw_receive &&
            received == v23_bytes && echoed == v23_bytes &&
            v90m_async_frame_errors(async_dte) == 0;
        fprintf(stderr, "MODEMLAB_V23_HALF_FINAL rate=%d bytes=%lu ok=%d\n",
                v23_half, v23_bytes, ok);
        if (!ok) status = 1;
    }

    if (async_dte)
        fprintf(stderr,
                "MODEMLAB_ASYNC_FRAME_ERRORS %lu\n",
                v90m_async_frame_errors(async_dte));

    if (!strcmp(mode, "x2")) {
        v90m_x2 x;
        v90m_get_x2(modem, &x);
        fprintf(stderr, "MODEMLAB_X2_FINAL law=%d marker=%d asked=%d up=%d\n",
                x.law, x.marker, x.asked_index, x.up_bps);
    } else if (!strcmp(mode, "k56")) {
        v90m_k56 k;
        v90m_get_k56(modem, &k);
        fprintf(stderr, "MODEMLAB_K56_FINAL law=%d agreed=%d chosen=%d\n",
                k.law, k.agreed, k.chosen);
    }

    if (profile_options) {
        fprintf(stderr, "MODEMLAB_PCM_PROFILE %s tx=%d rx=%d\n",
                profile, final_tx, final_rx);
        if (!strcmp(mode, "x2")) {
            v90m_x2 x;
            v90m_get_x2(modem, &x);
            fprintf(stderr, "MODEMLAB_X2_RECORD %04x %04x\n",
                    x.rec_w0, x.rec_w1);
        } else {
            v90m_k56 k;
            v90m_get_k56(modem, &k);
            fprintf(stderr, "MODEMLAB_K56_TRAIN offered=%d profile=%d trn1b=%d js=%d\n",
                    k.offered, k.profile, k.trn1b, k.js_words);
        }
    }
    if (!originator && !strcmp(mode, "v92")) {
        v90m_qc qc;
        v90m_get_qc(modem, &qc);
        fprintf(stderr, "MODEMLAB_V92_QC heard=%d accepted=%d toneq_ms=%d fallback=%d short2=%d\n",
                qc.heard, qc.accepted, qc.toneq_ms, qc.fallback, qc.short_p2);
    }
    fprintf(stderr, "STATS rx=%llu tx=%llu\n",
            received, echoed);

    if (dte_fd >= 0) {
        if (originator && pending_length)
            status = 1;

        close(dte_fd);
    }

    {
        char report[1024];
        if (diagnostics_text(report, sizeof report) == V90M_OK)
            fprintf(stderr, "MODEMLAB_LIBRARY_DIAGNOSTICS %s\n", report);
        if (phase2_text(report, sizeof report) == V90M_OK)
            fprintf(stderr, "MODEMLAB_LIBRARY_PHASE2 %s\n", report);
    }
    spectrum_save(1);
    control_close();
    v90m_destroy(modem);
    v90m_async_destroy(async_dte);
    v90m_ec_destroy(ec);

    return status;
}
