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
    "v120-verify": ("v120", 64000, False, False),
    "v120-verify-56": ("v120", 56000, False, False),
    "clear-56": ("clear", 56000, False, False),
    "v120-56": ("v120", 56000, False, False),
    "v120-ack-56": ("v120", 56000, False, True),
    "v120-v42bis": ("v120", 64000, False, True),
    "v120-v42bis-56": ("v120", 56000, False, True),
    **{f"v110-{r}": ("v110", r, False, False) for r in ASYNC_RATES},
    **{f"v110-sync-{r}": ("v110", r, True, False) for r in SYNC_RATES},
}


COMPRESSED = frozenset(("v120-v42bis", "v120-v42bis-56"))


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
    if mode in COMPRESSED:
        env["ME_V120_COMPRESS"] = "1"
    from v120_xid import MODES
    if mode in MODES:
        env["ME_V120_VERIFY"] = "1"


def configure(mode, command):
    if mode not in PROFILES:
        return
    native, rate, _, _ = PROFILES[mode]
    bounded = native == "v110" or rate == 56000
    setting = f"{native.upper()},0,0,{rate}" if bounded else native.upper()
    command("AT+MS=" + setting)
    response = command("AT+MS?")
    expected = f"+MS:{native.upper()},0,0,{rate},0,{rate}" if bounded else f"+MS:{native.upper()},1,0,0,0,0"
    if not response or expected not in ["".join(line.split()) for line in response]:
        raise RuntimeError(f"Digital bearer +MS readback mismatch: {response!r}")


def compression_observed(lines):
    text = "\n".join(lines or ())
    # These values are negotiated by native Annex C, not just environment settings.
    return bool(re.search(r"(?m)^V\.42bis over V\.120 P0 3 P1 1024 P2 32, sent \d+ -> \d+ octets$", text))


def read_compression(command):
    return command("ATI11")


def is_v91(connect):
    return bool(re.fullmatch(r"CONNECT\s+([1-9]\d*)/([1-9]\d*)\s+V\.?91",
                             str(connect or "").strip(), re.I))


def observe(mode, connect, log, diagnostics=()):
    native, rate, sync, ack = PROFILES[mode]
    codec = re.findall(r"\bCodec:\s+([A-Za-z0-9_-]+)", log)
    codec_ok = bool(codec) and all(c.upper() == "CLEARMODE" for c in codec)
    rate_ok = bool(re.match(r"^CONNECT\s+" + str(rate) + r"\b", str(connect or "")))
    restriction = "restricted, bit 8 = 1" if rate == 56000 else "unrestricted"
    if native == "v110":
        form = "synchronous" if sync else "async"
        framing = bool(re.search(rf"V\.110: {rate} bit/s {form} on a \d+ bit/s RA0 stream", log))
        framing = framing and bool(re.search(rf"V\.110: far end's S = X = ON; 107/109 ON, CONNECT {rate}\b", log))
    elif native == "v120":
        name = "V.120 Q.922 acknowledged mode" if ack else "V.120 UI frames"
        framing = f"{name}: {rate} bit/s on the DS0 ({restriction}), no V.8" in log
        if ack:
            states = re.findall(r"V\.120 acknowledged mode: link (up|UI|down), (\d+) UI fallbacks", log)
            released = ("V.120: DISC acknowledged" in log or "V.120: peer DISC answered with UA" in log)
            framing = framing and bool(states) and all(s != "UI" and n == "0" for s, n in states) and (states[-1][0] == "up" or released)
    else:
        framing = f"clear channel: {rate} bit/s on the DS0 ({restriction}), no V.8" in log
    comp = mode not in COMPRESSED or compression_observed(diagnostics)
    return {"verified": bool(codec_ok and rate_ok and framing and comp),
            "codec": codec, "rate_verified": rate_ok, "native_verified": framing,
            "annex_c_verified": comp if mode in COMPRESSED else None}
