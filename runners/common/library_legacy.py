# SPDX-License-Identifier: MIT
"""Exact native library carrier observations for legacy peer/rate profiles."""
import re

RATES = (4800, 7200, 9600, 12000, 14400)
RATE_MODES = tuple(f"v32bis-{rate}" for rate in RATES)
LEGACY_MODES = ("v22-1200", "v32")

def required(plan):
    return ("libv90modem" in (plan.get("modem"), plan.get("server_name"))
            and plan.get("client_mode") in LEGACY_MODES + RATE_MODES)

def observe(mode, banner):
    # Both the library caller and server reports omit the CONNECT prefix.
    match = re.fullmatch(r"(?:CONNECT\s+)?(\d+)/(\d+)\s+(V\.?22|V\.?32(?:bis)?)",
                         str(banner or "").strip(), re.I)
    if not match:
        return False
    tx, rx = map(int, match.group(1, 2))
    name = match.group(3).lower().replace(".", "")
    if mode == "v22-1200":
        return name == "v22" and tx == rx == 1200
    if mode == "v32":
        return name == "v32" and tx == rx and tx in (4800, 9600)
    if mode in RATE_MODES:
        return name in ("v32", "v32bis") and tx == rx == int(mode.split("-")[1])
    return False

def verify(plan, caller_banner, answerer_banner):
    if not required(plan):
        return False
    return all(observe(plan["client_mode"], banner)
               for backend, banner in ((plan.get("modem"), caller_banner),
                                       (plan.get("server_name"), answerer_banner))
               if backend == "libv90modem")
