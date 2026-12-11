# SPDX-License-Identifier: MIT
"""Pinned v90modem digital-bearer selections and native evidence."""
import re

ASYNC_RATES = (75, 110, 150, 200, 300, 600, 1200, 2400, 3600, 4800,
               7200, 9600, 12000, 14400, 19200, 24000, 28800, 38400)
SYNC_RATES = (600, 1200, 2400, 4800, 7200, 9600, 12000, 14400,
              19200, 24000, 28800, 38400)
# native power-on mode, user rate, synchronous V.110, acknowledged V.120
PROFILES = {
    "clear": ("clear", 64000, False, False),
    "v120": ("v120", 64000, False, False),
    "v120-ack": ("v120", 64000, False, True),
    **{f"v110-{r}": ("v110", r, False, False) for r in ASYNC_RATES},
    **{f"v110-sync-{r}": ("v110", r, True, False) for r in SYNC_RATES},
}


def apply_environment(env, mode):
    if mode not in PROFILES:
        return
    _, _, sync, ack = PROFILES[mode]
    for key in ("SIP_FORCE_PCMU", "SIP_FORCE_PCMA", "ME_V110_SYNC",
                "ME_V120_ACK", "ME_V120_VERIFY", "ME_V120_COMPRESS"):
        env.pop(key, None)
    env["ME_CLEARMODE"] = "1"
    if sync:
        env["ME_V110_SYNC"] = "1"
    if ack:
        env["ME_V120_ACK"] = "1"


def configure(mode, command):
    if mode not in PROFILES:
        return
    native, rate, _, _ = PROFILES[mode]
    command(f"AT+MS=V110,0,0,{rate}" if native == "v110" else f"AT+MS={native.upper()}")
    command("AT+MS?")


def is_v91(connect):
    return bool(re.fullmatch(r"CONNECT\s+([1-9]\d*)/([1-9]\d*)\s+V\.?91",
                             str(connect or "").strip(), re.I))


def observe(mode, connect, log):
    native, rate, sync, ack = PROFILES[mode]
    codec = re.findall(r"\bCodec:\s+([A-Za-z0-9_-]+)", log)
    codec_ok = bool(codec) and all(c.upper() == "CLEARMODE" for c in codec)
    rate_ok = bool(re.match(r"^CONNECT\s+" + str(rate) + r"\b", str(connect or "")))
    if native == "v110":
        form = "synchronous" if sync else "async"
        framing = bool(re.search(rf"V\.110: {rate} bit/s {form} on a \d+ bit/s RA0 stream", log))
        framing = framing and bool(re.search(rf"V\.110: far end's S = X = ON; 107/109 ON, CONNECT {rate}\b", log))
    elif native == "v120":
        name = "V.120 Q.922 acknowledged mode" if ack else "V.120 UI frames"
        framing = f"{name}: {rate} bit/s on the DS0 (unrestricted), no V.8" in log
        if ack:
            states = re.findall(r"V\.120 acknowledged mode: link (up|UI|down), (\d+) UI fallbacks", log)
            released = ("V.120: DISC acknowledged" in log or "V.120: peer DISC answered with UA" in log)
            framing = framing and bool(states) and all(s != "UI" and n == "0" for s, n in states) and (states[-1][0] == "up" or released)
    else:
        framing = f"clear channel: {rate} bit/s on the DS0 (unrestricted), no V.8" in log
    return {"verified": bool(codec_ok and rate_ok and framing),
            "codec": codec, "rate_verified": rate_ok, "native_verified": framing}
