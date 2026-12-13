"""Sequential call execution and safe repetition policy."""

import math
import time

from call_summary import details


def stop_reason(report, archived):
    if report.get("interrupted"):
        return "interrupted"

    client = report.get("client", {})
    server = report.get("server", {})

    for role, child in (
        ("client", client),
        ("server", server),
    ):
        if child.get("forced"):
            return role + "_forced_teardown"

        if child.get("bundle_error"):
            return role + "_bundle_error"

        if child.get("returncode") is None and child:
            return role + "_process_not_reaped"

    if not archived:
        return "archive_failure"

    if report.get("kind") == "software":
        if not report.get("success"):
            return "software_call_failed"
        if not report.get("hangup_confirmed"):
            return "software_hangup_not_confirmed"
        if client.get("returncode") != 0 or server.get("returncode") != 0:
            return "software_process_failure"
        return None

    c = client.get("result", {})
    s = server.get("result", {})

    if c.get("interrupted"):
        return "client_interrupted"

    if c.get("close_error"):
        return "client_close_error"

    if s.get("close_error"):
        return "server_close_error"

    if s.get("runtime_cleanup_error"):
        return "server_cleanup_error"

    if report.get("error"):
        recovered_server_failure = (
            report.get("error")
                == "Server failed during client session"
            and report.get("server_ready") is True
            and report.get(
                "client_failure_grace_completed"
            ) is True
            and isinstance(client.get("returncode"), int)
            and isinstance(server.get("returncode"), int)
            and client.get("stop_reason") is None
            and server.get("stop_reason") is None
            and not client.get("console_error")
            and not server.get("console_error")
            and not s.get("interrupted")
            and c.get("hangup_requested") is True
            and not c.get("hangup_error")
            and c.get("carrier_after_hangup") is False
            and (
                (
                    c.get("connected") is True
                    and c.get("hangup_confirmed") is True
                )
                or (
                    c.get("connected") is False
                    and c.get("diagnostics", {}).get(
                        "command_mode_confirmed"
                    ) is True
                )
            )
        )

        if not recovered_server_failure:
            return "supervision_error"

        # The original call remains failed. Only its
        # eligibility for safe repetition is changed.

    if not client:
        # No serial client was started. There is no
        # physical session to verify.
        return None

    if not c.get("hangup_requested"):
        return "hangup_not_requested"

    if c.get("hangup_error"):
        return "hangup_error"

    if c.get("carrier_after_hangup") is not False:
        return "carrier_not_confirmed_inactive"

    if (
        c.get("connected")
        and not c.get("hangup_confirmed")
    ):
        return "hangup_not_confirmed"

    return None


def attempt_summary(
    index, report, archived, location
):
    client = report.get("client", {})
    server = report.get("server", {})

    c = client.get("result", {})
    s = server.get("result", {})
    rt = c.get("roundtrip", {})

    return {
        "attempt": index,
        "display": report.get("display") or details(report, report.get("plan", {})),
        "success": bool(
            report.get("success") and archived
        ),
        "archive_verified": bool(archived),
        "artifact": str(location),
        "elapsed_seconds": report.get(
            "elapsed_seconds"
        ),
        "error_control_requested": report.get(
            "error_control_requested", "auto"
        ),
        "error_control_verified": report.get(
            "error_control_verified"
        ),
        "client_error_control": c.get(
            "error_control_observed", "unknown"
        ),
        "server_error_control": s.get(
            "error_control_observed", "unknown"
        ),
        "client_connect": c.get("connect"),
        "server_connect": s.get("connect"),
        "connected": c.get("connected"),
        "verified_bytes": rt.get("verified_bytes"),
        "hash_match": rt.get("hash_match"),
        "hangup_confirmed": c.get(
            "hangup_confirmed"
        ),
        "carrier_after_hangup": c.get(
            "carrier_after_hangup"
        ),
        "server_rx_bytes": s.get("rx_bytes"),
        "server_tx_bytes": s.get("tx_bytes"),
        "capture": report.get("capture"),
        "client_error": c.get("error"),
        "server_error": s.get("error"),
        "supervision_error": report.get("error"),
        "stop_reason": stop_reason(
            report, archived
        ),
    }


def repeat_calls(
    count,
    delay,
    execute,
    pause=time.sleep,
    notify=print,
):
    if not isinstance(count, int) or count < 1:
        raise ValueError(
            "Repeat count must be positive"
        )

    if not math.isfinite(delay) or delay < 0:
        raise ValueError(
            "Delay must be finite and non-negative"
        )

    started = time.monotonic()

    summary = {
        "requested_attempts": count,
        "delay_seconds": delay,
        "attempts": [],
        "stop_reason": None,
        "interrupted": False,
        "success": False,
    }

    try:
        for index in range(1, count + 1):
            notify(
                f"\n===== CALL {index}/{count} ====="
            )

            report, archived, location = execute(index)

            entry = attempt_summary(
                index, report, archived, location
            )

            summary["attempts"].append(entry)

            status = (
                "PASS" if entry["success"]
                else "FAIL"
            )

            notify(
                f"[{status}] Attempt {index}: "
                f"{entry['artifact']}"
            )

            if entry["stop_reason"]:
                summary["stop_reason"] = (
                    entry["stop_reason"]
                )

                if summary["stop_reason"] in (
                    "interrupted",
                    "client_interrupted",
                ):
                    summary["interrupted"] = True

                notify(
                    "[INFO] Stopping series: "
                    + summary["stop_reason"]
                )

                break

            if index < count and delay > 0:
                notify(
                    f"[INFO] Inter-call delay: "
                    f"{delay:g} seconds"
                )

                pause(delay)

    except KeyboardInterrupt:
        summary["interrupted"] = True
        summary["stop_reason"] = "interrupted"

    except Exception as exc:
        summary["stop_reason"] = "execution_error"
        summary["error"] = str(exc)

    entries = summary["attempts"]

    summary["completed_attempts"] = len(entries)

    summary["passed"] = sum(
        entry["success"] for entry in entries
    )

    summary["failed"] = (
        len(entries) - summary["passed"]
    )

    summary["not_executed"] = (
        count - len(entries)
    )

    summary["success"] = bool(
        len(entries) == count
        and summary["failed"] == 0
        and summary["stop_reason"] is None
    )

    summary["elapsed_seconds"] = round(
        time.monotonic() - started, 3
    )

    return summary
