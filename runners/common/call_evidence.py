# SPDX-License-Identifier: MIT
"""Positive proof for a successful software roundtrip, independent of exit status.

Payload success is not a generic carrier identification. Requested explicit
controls must be positively verified; absence of an error is not proof.
"""
import re


def required_controls(plan):
    checks = []
    if plan.get("error_control_policy", "auto") != "auto":
        checks.append("error_control_verified")
    if plan.get("modem") == plan.get("server_name") == "binmodem" and plan.get("error_control_policy") in ("lapm","mnp"):
        checks.append("bin_link_verified")
    if plan.get("compression", "auto") != "auto" and plan.get("modem") in ("libv90modem","binmodem"):
        checks.append("compression_verified")
    for option, default, field in (
        ("library_options", [], "library_options_verified"),
        ("library_recovery", "off", "library_recovery_verified"),
        ("library_cleardown", False, "library_cleardown_verified"),
        ("v92_training", "auto", "v92_training_verified"),
        ("etc", "off", "etc_verified"),
        ("mnp10", "off", "mnp10_verified"),
        ("srtp", False, "srtp_verified"),
        ("sip_audio", {}, "sip_audio_verified"),
    ):
        if plan.get(option, default) != default:
            checks.append(field)
    media = plan.get("sip_media", {})
    if media.get("SIP_L16") == "yes":
        checks.append("l16_verified")
    if "SIP_RED" in media:
        checks.append("red_verified")
    if plan.get("client_mode") == "hst-xid":
        checks.append("hst_xid_verified")
    if plan.get("client_mode") in ("v23-half", "v23-half-600"):
        checks.append("v23_half_verified")
    from v90_bearer import PROFILES
    if plan.get("modem") == plan.get("server_name") == "v90modem" and plan.get("client_mode") in PROFILES:
        checks.append("v90_bearer_verified")
        from v120_xid import MODES as XID_MODES
        if plan.get("client_mode") in XID_MODES:
            checks.append("v120_xid_verified")
    if plan.get("modem") == plan.get("server_name") == "binmodem" and plan.get("client_mode") == "v91":
        checks.append("binmodem_v91_verified")
    from bin_v23 import PROFILES as BIN_V23
    if plan.get("modem") == plan.get("server_name") == "binmodem" and plan.get("client_mode") in BIN_V23:
        checks.append("binmodem_v23_verified")
    from library_pcm import PROFILES as PCM_PROFILES
    if plan.get("modem") == plan.get("server_name") == "libv90modem" and plan.get("client_mode") in PCM_PROFILES:
        checks.append("library_pcm_verified")
    if plan.get("modem") == plan.get("server_name") == "dmodem" and plan.get("client_mode") == "v34-aux":
        checks.append("v34_aux_verified")
    import library_legacy
    if library_legacy.required(plan):
        checks.append("library_legacy_verified")
    return checks


def pass_errors(report, plan):
    """Called only for a candidate successful software call."""
    size = plan.get("size")
    rt = report.get("roundtrip", {})
    peer = report.get("answerer_result", {})
    errors = []
    if type(size) is not int or size <= 0 or report.get("requested_bytes") != size:
        errors.append("requested_bytes")
    if not all(report.get(k) is True for k in
               ("connected", "data_success", "hangup_confirmed", "answerer_byte_match")):
        errors.append("call_completion")
    if (rt.get("success") is not True or rt.get("hash_match") is not True
            or rt.get("status") != "ok"
            or any(rt.get(k) != size for k in ("requested_bytes", "sent_bytes", "received_bytes", "verified_bytes"))):
        errors.append("roundtrip_counts")
    tx, rx = rt.get("sent_sha256"), rt.get("received_sha256")
    if not isinstance(tx, str) or not re.fullmatch(r"[0-9a-f]{64}", tx) or tx != rx:
        errors.append("roundtrip_hash")
    if peer.get("success") is not True or peer.get("rx_bytes") != size or peer.get("tx_bytes") != size:
        errors.append("peer_payload")
    if (report.get("caller_returncode") != 0 or report.get("answerer_returncode") != 0
            or report.get("client", {}).get("forced") or report.get("server", {}).get("forced")
            or report.get("answerer_forced") or report.get("interrupted")):
        errors.append("process_completion")
    if any(k == "error" or k.endswith("_error") for k in report):
        errors.append("reported_error")
    errors.extend(k for k in required_controls(plan) if report.get(k) is not True)
    return errors


def selftest():
    size = 128
    h = "a"*64
    plan = {"size":size,"modem":"libv90modem","client_mode":"v34"}
    base = {"requested_bytes":size,"connected":True,"data_success":True,
            "hangup_confirmed":True,"answerer_byte_match":True,"caller_returncode":0,
            "answerer_returncode":0,"answerer_result":{"success":True,"rx_bytes":size,"tx_bytes":size},
            "roundtrip":{"status":"ok","success":True,"hash_match":True,"requested_bytes":size,
                         "sent_bytes":size,"received_bytes":size,"verified_bytes":size,
                         "sent_sha256":h,"received_sha256":h}}
    checks = [not pass_errors(base,plan)]
    for patch in ({"roundtrip":{}},{"roundtrip":dict(base["roundtrip"],received_sha256="b"*64)},
                  {"roundtrip":dict(base["roundtrip"],verified_bytes=127)},
                  {"answerer_result":dict(base["answerer_result"],rx_bytes=127)},
                  {"caller_returncode":1},{"client":{"forced":True}},{"compression_error":"missing"}):
        checks.append(bool(pass_errors(dict(base,**patch),plan)))
    explicit = dict(plan,error_control_policy="lapm",compression="v44",library_recovery="retrain",
                    library_cleardown=True,sip_audio={"law":"ulaw"},srtp=True,
                    sip_media={"SIP_RED":"2","SIP_L16":"yes"},v92_training="quick",etc="on",mnp10="on")
    fields = required_controls(explicit)
    checks.append(len(fields)==11)
    complete = dict(base,**dict.fromkeys(fields,True))
    checks.append(not pass_errors(complete,explicit))
    for field in fields:
        checks.append(field in pass_errors(dict(complete,**{field:False}),explicit))
        missing = dict(complete)
        del missing[field]
        checks.append(field in pass_errors(missing,explicit))
    for mode, field in (("hst-xid","hst_xid_verified"),("v23-half","v23_half_verified"),("v23-half-600","v23_half_verified")):
        checks.append(field in pass_errors(base,dict(plan,client_mode=mode)))
        checks.append(not pass_errors(dict(base,**{field:True}),dict(plan,client_mode=mode)))
    print(f"Call evidence: {sum(checks)}/{len(checks)}")
    return all(checks)


if __name__ == "__main__":
    raise SystemExit(0 if selftest() else 1)
