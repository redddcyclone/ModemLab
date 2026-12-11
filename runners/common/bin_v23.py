# SPDX-License-Identifier: MIT
"""Positive native BinModem asymmetric V.23 carrier evidence."""
import re

# Native BinModem banners list receive rate first, then transmit rate.
PROFILES = {"v23-600": (600,75), "v23-reverse": (75,1200),
            "v23-reverse-600": (75,600)}


def observe(mode, caller, answerer):
    def rates(banner):
        match = re.fullmatch(r"CONNECT\s+(\d+)/(\d+)\s+V\.?23",
                             str(banner or "").strip(), re.I)
        return tuple(map(int, match.groups())) if match else None
    expected = PROFILES[mode]
    return rates(caller) == expected and rates(answerer) == expected[::-1]
