/* SPDX-License-Identifier: GPL-2.0-only */
/* ModemLab G.711 bridge for the public libv90modem API. */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <v90modem.h>

#define BLOCK 80

static v90m_t *modem;
static v90m_ec_t *ec;
static int ec_on;
static const char *ec_policy = "auto";
static int policy_error;
static unsigned long long received;
static unsigned long long echoed;

static int get_bit(void *user)
{
    (void)user;
    return ec_on ? v90m_ec_tx_bit(ec) : 1;
}

static void put_bit(void *user, int bit)
{
    (void)user;
    if (ec_on)
        v90m_ec_rx_bit(ec, bit);
}

static void on_event(void *user, v90m_event event)
{
    v90m_state state;
    (void)user;

    v90m_get_state(modem, &state);

    switch (event) {
    case V90M_EV_CONNECTED: {
        v90m_ec_cfg cfg;

        v90m_ec_cfg_default(&cfg, 0);
        cfg.detect = !state.odp_bypass;

        if (!strcmp(ec_policy, "lapm")) {
            cfg.fallback = 0;
            cfg.mnp.enable = 0;
        }

        if (v90m_ec_reset(ec, &cfg) != V90M_OK) {
            fprintf(stderr, "EC reset failed\n");
            policy_error = 1;
            break;
        }
        v90m_ec_set_rates(
            ec, state.tx_bps, state.rx_bps
        );

        ec_on = 1;

        fprintf(stderr, "CONNECT %d/%d %s\n",
                state.tx_bps, state.rx_bps,
                v90m_conn_name(state.modulation));
        break;
    }

    case V90M_EV_RATES:
        if (ec_on)
            v90m_ec_set_rates(
                ec, state.tx_bps, state.rx_bps
            );

        fprintf(stderr, "RATES %d/%d\n",
                state.tx_bps, state.rx_bps);
        break;

    case V90M_EV_DATA_STOPPED:
        if (ec_on)
            v90m_ec_line_stopped(ec);

        fprintf(stderr, "DATA STOPPED\n");
        break;

    case V90M_EV_DATA_MOVING:
        if (ec_on)
            v90m_ec_line_restored(ec);

        fprintf(stderr, "DATA MOVING\n");
        break;

    case V90M_EV_ENDED:
        fprintf(stderr, "NO CARRIER reason=%d\n",
                (int)state.end);
        break;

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
    } else if (!strcmp(mode, "k56")) {
        cfg->modulations &=
            ~(V90M_MOD_V90 | V90M_MOD_V92);
        cfg->modulations |=
            V90M_MOD_V34 | V90M_MOD_K56;
    } else if (!strcmp(mode, "v34")) {
        cfg->modulations = V90M_MOD_V34;
    } else if (!strcmp(mode, "v32bis")) {
        cfg->modulations = V90M_MOD_V32BIS;
    } else if (!strcmp(mode, "v22bis")) {
        cfg->modulations = V90M_MOD_V22;
    } else if (!strcmp(mode, "v21")) {
        cfg->modulations = V90M_MOD_V21;
    } else if (!strcmp(mode, "b103")) {
        cfg->modulations = V90M_MOD_BELL103;
    } else if (!strcmp(mode, "b212")) {
        cfg->modulations =
            V90M_MOD_V22 | V90M_MOD_BELL212A;
    } else {
        return -1;
    }

    cfg->modulations |= V90M_OPT_NEG_EVENTS;
    return 0;
}

int main(int argc, char **argv)
{
    v90m_cfg cfg;
    v90m_ec_cfg ecc;
    v90m_state state;

    uint8_t rx[BLOCK], tx[BLOCK], payload[256];

    int err = 0;
    int last_ec = -1;
    int status = 0;

    const char *mode = argc > 1 ? argv[1] : "v90";

    if (argc > 2)
        ec_policy = argv[2];

    if (strcmp(ec_policy, "auto") &&
        strcmp(ec_policy, "lapm")) {
        fprintf(stderr, "Unsupported EC policy: %s\n",
                ec_policy);
        return 2;
    }

    setvbuf(stderr, NULL, _IONBF, 0);

    v90m_cfg_default(&cfg);

    cfg.role = V90M_ROLE_ANSWER;
    cfg.alaw = 0;
    cfg.max_down_bps = 56000;
    cfg.max_up_bps = 33600;

    cfg.getbit = get_bit;
    cfg.putbit = put_bit;
    cfg.on_event = on_event;

    if (select_mode(&cfg, mode) != 0) {
        fprintf(stderr, "Unsupported mode: %s\n", mode);
        return 2;
    }

    v90m_ec_cfg_default(&ecc, 0);

    if (!strcmp(ec_policy, "lapm")) {
        ecc.fallback = 0;
        ecc.mnp.enable = 0;
    }

    ec = v90m_ec_create(&ecc, &err);

    if (!ec) {
        fprintf(stderr, "EC create error: %d\n", err);
        return 1;
    }

    modem = v90m_create(&cfg, &err);

    if (!modem) {
        fprintf(stderr, "Modem create error: %d\n", err);
        v90m_ec_destroy(ec);
        return 1;
    }

    fprintf(stderr, "MODEMLAB_EC_POLICY %s\n",
            ec_policy);

    fprintf(stderr,
            "READY libv90modem=%s mode=%s mask=0x%x\n",
            v90m_version(), mode, cfg.modulations);

    while (fread(rx, 1, BLOCK, stdin) == BLOCK) {
        err = v90m_process_g711(modem, rx, tx, BLOCK);

        if (err != V90M_OK) {
            fprintf(stderr, "DSP error: %d\n", err);
            status = 1;
            break;
        }

        if (fwrite(tx, 1, BLOCK, stdout) != BLOCK ||
            fflush(stdout) != 0) {
            status = 1;
            break;
        }

        if (policy_error) {
            status = 1;
            break;
        }

        if (ec_on) {
            size_t space, n, written;
            int current_ec;

            v90m_ec_tick(ec, 10);

            current_ec = v90m_ec_state(ec);

            if (current_ec != last_ec) {
                fprintf(stderr,
                        "EC STATE %d\n", current_ec);
                last_ec = current_ec;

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

                    if (!strcmp(ec_policy, "lapm") &&
                        strcmp(protocol, "lapm")) {
                        fprintf(stderr,
                                "Required LAPM not established\n");
                        status = 1;
                        break;
                    }
                }
            }

            space = v90m_ec_write_space(ec);

            if (space > sizeof payload)
                space = sizeof payload;

            n = v90m_ec_read(ec, payload, space);

            if (n) {
                received += n;
                written = v90m_ec_write(ec, payload, n);
                echoed += written;

                if (written != n) {
                    fprintf(stderr,
                            "Incomplete EC echo\n");
                    status = 1;
                    break;
                }
            }
        }

        v90m_get_state(modem, &state);

        if (state.end != V90M_END_NONE)
            break;
    }

    fprintf(stderr, "STATS rx=%llu tx=%llu\n",
            received, echoed);

    v90m_destroy(modem);
    v90m_ec_destroy(ec);

    return status;
}
