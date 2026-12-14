"""Explicit error-control policy and negotiated protocol evidence."""

import re


POLICIES = ("auto", "raw", "lapm", "mnp")

LIB_RAW_MODES = ("v21", "b103", "b212", "v22-1200", "v22bis", "v32",
                 "v32bis", "v23c", "v23-600", "v23-reverse", "v23-reverse-600")
LIB_MNP_ANSWER_MODES = ("v22-1200", "v22bis", "v32", "v32bis", "v34")

ES = {
    "raw": "1,0,1",
    "lapm": "3,3,5",
    "mnp": "4,4,6",
}

PHYSICAL = {
    "agere": {
        "raw": [r"AT\N0", "AT+ER=1"],
        "lapm": [r"AT\N4", "AT+ER=1"],
        "mnp": [r"AT\N2", "AT+ER=1"],
    },
    "usr-courier": {
        "raw": ["AT&M0", "AT&A3"],
        "lapm": ["AT&M5", "AT&A3"],
    },
    "usr-sportster": {
        "raw": ["AT&M0", "AT&A3"],
        "lapm": ["AT&M5", "AT&A3"],
    },
}


def validate_policy(value):
    if not isinstance(value, str) or value not in POLICIES:
        raise ValueError(
            "Error-control policy must be auto, raw, lapm or mnp"
        )

    return value


def select_policy(config, explicit=None):
    if explicit is not None:
        return validate_policy(explicit)

    # Preserve behavior of existing configurations.
    # The old error_control setting was never enforced.
    return validate_policy(
        config.get("testing", {}).get(
            "error_control_policy", "auto"
        )
    )


def add_option(parser):
    parser.add_argument(
        "--error-control",
        choices=POLICIES,
        default=None,
        help="Error-control policy: auto, raw, LAPM or MNP",
    )


def add_peer_option(parser):
    parser.add_argument(
        "--peer-raw",
        action="store_true",
        help="Confirm a manually configured RAW BinModem caller",
    )


def validate_server_policy(server, policy, mode=None):
    validate_policy(policy)

    if policy == "mnp" and (
        not (server == "dmodem" and mode == "v34")
        and not (server == "binmodem" and mode in ("v22-1200","v22bis","v32","v32bis","v34"))
        and not (server == "v90modem" and mode in ("v22bis","v32","v32bis","v34","v90","v92"))
        and not (server == "libv90modem" and mode in LIB_MNP_ANSWER_MODES)
    ):
        raise ValueError("Explicit MNP requires a supported native answerer mode")

    if server == "libv90modem" and policy == "raw" and mode not in LIB_RAW_MODES:
        raise ValueError(
            "Library RAW requires a legacy V.14 mode; "
            "V.8/QC-dependent protocol selection is not exposed"
        )

    if (
        server in ("binmodem", "libv90modem")
        and mode in ("hst", "hst-xid")
        and policy != "auto"
    ):
        raise ValueError(
            "HST requires its native error-control policy"
        )

    return policy


def validate_peer(server, policy, peer_raw, smoke=False):
    requires_raw_peer = (
        server == "binmodem"
        and policy == "raw"
    )

    if peer_raw and not requires_raw_peer:
        raise ValueError(
            "--peer-raw is only applicable to BinModem RAW"
        )

    if requires_raw_peer and not peer_raw and not smoke:
        raise ValueError(
            "BinModem RAW requires an explicitly RAW caller; "
            "configure the caller and specify --peer-raw"
        )


def physical_commands(modem):
    policy = validate_policy(
        modem.get("error_control_policy", "auto")
    )

    if policy == "auto":
        return []

    profile = modem.get("profile", "generic")

    if profile not in PHYSICAL:
        raise ValueError(
            f"No explicit error-control policy for {profile}"
        )

    if policy not in PHYSICAL[profile]:
        raise ValueError(f"No explicit {policy} policy for physical profile {profile}")
    return list(PHYSICAL[profile][policy])


def policy_fields(policy):
    return {
        "error_control_requested": validate_policy(policy),
        "error_control_applied": False,
        "error_control_observed": "unknown",
        "error_control_evidence": [],
        "error_control_verified": None,
    }


def protocol_from_lines(lines):
    values = set()
    evidence = []

    for original in lines:
        line = original.strip().upper()

        match = re.fullmatch(
            r"\+ER:\s*(NONE|LAPM|ALT|MNP|LAPM/SREC)",
            line,
        )

        found = []

        if match:
            found = [match.group(1)]

        elif line.startswith("CONNECT"):
            found = [
                token.strip()
                for token in line.split("/")[1:]
                if token.strip() in (
                    "NONE", "LAPM", "ALT",
                    "MNP", "HST", "SYNC",
                    "V.120", "V.76",
                )
            ]

        for value in found:
            if value == "NONE":
                values.add("raw")

            elif value in ("LAPM", "LAPM/SREC"):
                values.add("lapm")

            elif value in ("ALT", "MNP"):
                values.add("mnp")

            else:
                values.add("other")

        if found:
            evidence.append(original)

    if len(values) == 1:
        return values.pop(), evidence

    if len(values) > 1:
        return "conflict", evidence

    return "unknown", evidence


def binmodem_protocol(value):
    if value == "off":
        return "raw"

    if value in (
        "V.42, FCS-16",
        "V.42, FCS-32",
    ):
        return "lapm"

    if value in (
        "MNP 2", "MNP 3", "MNP 4", "MNP 5",
    ):
        return "mnp"

    return "unknown"


def observe(result, protocol, evidence):
    result["error_control_observed"] = protocol
    result["error_control_evidence"] = list(evidence)

    policy = result["error_control_requested"]

    result["error_control_verified"] = (
        None
        if policy == "auto"
        else bool(
            result["error_control_applied"]
            and protocol == policy
        )
    )

    return result["error_control_verified"]


def observe_lines(result, lines):
    protocol, evidence = protocol_from_lines(lines)
    return observe(result, protocol, evidence)


def require_match(result):
    policy = result["error_control_requested"]

    if (
        policy != "auto"
        and result["error_control_verified"] is not True
    ):
        raise RuntimeError(
            "Error-control verification failed: "
            f"requested={policy}, "
            f"observed={result['error_control_observed']}"
        )


def configure_at(command, policy, result):
    if policy == "auto":
        return

    expected = ES[policy]

    command("AT+ES=" + expected)

    response = command("AT+ES?")

    values = [
        re.sub(r"\s+", "", line.upper())
        for line in response
    ]

    if values.count("+ES:" + expected) != 1:
        raise RuntimeError(
            "Error-control selection readback mismatch"
        )

    command("AT+ER=1")

    response = command("AT+ER?")

    values = [
        re.sub(r"\s+", "", line.upper())
        for line in response
    ]

    if values.count("+ER:1") != 1:
        raise RuntimeError(
            "Error-control reporting readback mismatch"
        )

    result["error_control_applied"] = True
    result["error_control_setting"] = expected


def verify_call_policy(report, plan):
    policy = validate_policy(
        plan.get("error_control_policy", "auto")
    )

    manual = plan.get("kind") == "manual"

    report["error_control_requested"] = policy
    report["error_control_enforced"] = False

    if policy == "auto":
        report["error_control_verified"] = None
        return

    roles = ("server",) if manual else ("server", "client")

    checks = {}

    for role in roles:
        native = report.get(role, {}).get("result") or {}

        checks[role] = bool(
            native.get("error_control_requested") == policy
            and native.get("error_control_applied") is True
            and native.get("error_control_observed") == policy
            and native.get("error_control_verified") is True
        )

    report["error_control_participants"] = checks
    report["error_control_verified"] = all(checks.values())
    report["error_control_enforced"] = all(checks.values())

    if not report["error_control_verified"]:
        report["success"] = False
