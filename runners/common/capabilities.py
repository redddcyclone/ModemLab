# SPDX-License-Identifier: MIT
"""Accepted route inventory, not a successful-call matrix."""
import json
from isdn_profiles import ISDN_PROFILES
from v90_bearer import PROFILES as V90_BEARERS

PAIR_MODES = {
    ("dmodem", "v90modem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v34", "v90", "v92", "k56", "x2",),
    ("v90modem", "v90modem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v34", "v90", "v92", "x2", "k56", "x2-symm"),
    ("dmodem", "dmodem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v32terbo", "zyx", "vcvm", "v61", "v70", "v26ter", "v26bis", "hst", "v34", "v90", "v92", "k56", "x2", "v91", "clear", "vfc", "pep", "v29-fastpos", "v22-fast", "v22bis-fast", "b212-fast"),
    ("v90modem", "dmodem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v34", "v90", "v92", "x2", "k56"),
    ("dmodem", "libv90modem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "v90", "v92", "k56", "x2", "hst",),
    ("v90modem", "libv90modem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "v90", "v92", "x2", "k56"),
    ("dmodem", "binmodem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v32terbo", "v26ter", "v26bis", "hst", "v34", "v90", "v92", "k56", "x2",),
    ("v90modem", "binmodem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v34", "v90", "v92", "x2", "k56"),
    ("binmodem", "v90modem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v34", "v90", "v92", "x2", "k56"),
    ("binmodem", "binmodem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v32terbo", "v26ter", "v26bis", "b202", "v23s", "v26", "v26-altb", "v33", "hst", "hst96", "varc", "varc-qam", "varc-pcm", "v34", "v90", "v92", "x2", "k56"),
    ("binmodem", "dmodem"): ("v21", "b103", "b212", "v23c", "v22bis", "v22-1200", "v32", "v32bis", "v32terbo", "v26ter", "v26bis", "hst", "v34", "v90", "v92", "x2", "k56"),
    ("binmodem", "libv90modem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "hst", "v90", "v92", "x2", "k56"),
    ("libv90modem", "v90modem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "v90", "v92"),
    ("libv90modem", "libv90modem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "v90", "v92"),
    ("libv90modem", "dmodem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "v90", "v92"),
    ("libv90modem", "binmodem"): ("v21", "b103", "b212", "v22bis", "v32bis", "v34", "v90", "v92"),
}

PAIR_MODES[("dmodem", "dmodem")] += tuple(
    mode for mode in ISDN_PROFILES if mode != "clear"
)

# Frozen v2.0 pins: routable requests, not successful-call claims.
for caller in ("dmodem", "binmodem"):
    for answerer in ("dmodem", "binmodem"):
        if (caller, answerer) != ("binmodem", "binmodem"):
            PAIR_MODES[(caller, answerer)] += ("varc", "varc-qam", "varc-pcm")

for peer in ("dmodem", "binmodem", "libv90modem"):
    for pair in {("libv90modem", peer), (peer, "libv90modem")}:
        PAIR_MODES[pair] += ("v32terbo",)

for pair in (("libv90modem", "libv90modem"),
             ("dmodem", "libv90modem"), ("libv90modem", "dmodem")):
    PAIR_MODES[pair] += ("vfc",)

PAIR_MODES[("dmodem", "dmodem")] += ("x2-symm", "v34-aux")
PAIR_MODES[("v90modem", "v90modem")] += ("v91",) + tuple(V90_BEARERS)
PAIR_MODES[("binmodem", "binmodem")] += ("v91", "v23-600", "v23-reverse", "v23-reverse-600")
PAIR_MODES[("libv90modem", "libv90modem")] += (
    "v23c", "v23-600", "v23-reverse", "v23-reverse-600", "hst-xid", "v23-half", "v23-half-600", "x2", "k56", "x2-31200", "k56-real", "k56-v2", "k56-60k",
)

# A non-library peer requests the legacy wire mode; the library must
# independently identify it. No library legacy self-pair is advertised.
for peer in ("dmodem", "binmodem", "v90modem"):
    for pair in (("libv90modem", peer), (peer, "libv90modem")):
        PAIR_MODES[pair] += ("v22-1200", "v32")
PAIR_MODES[("libv90modem", "libv90modem")] += ("v32bis-4800", "v32bis-7200", "v32bis-9600", "v32bis-12000", "v32bis-14400",)

SUPPORTED_PAIRS = frozenset(PAIR_MODES)

def report():
    return {
        "scope": "accepted_by_planner_not_qualification",
        "pairs": len(PAIR_MODES),
        "routes": sum(len(modes) for modes in PAIR_MODES.values()),
        "pair_modes": [
            {"caller": caller, "answerer": answerer, "modes": list(modes)}
            for (caller, answerer), modes in sorted(PAIR_MODES.items())
        ],
    }


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
