"""Transport-independent binary roundtrip engine."""

import hashlib
import random
import re
import time


def parse_size(value):
    match = re.fullmatch(
        r"(\d+)\s*(B|K|KB|KIB|M|MB|MIB|G|GB|GIB)?",
        str(value).strip().upper(),
    )

    if not match:
        raise ValueError(f"Invalid transfer size: {value}")

    number = int(match.group(1))
    suffix = match.group(2) or "B"

    powers = {
        "B": 0,
        "K": 1, "KB": 1, "KIB": 1,
        "M": 2, "MB": 2, "MIB": 2,
        "G": 3, "GB": 3, "GIB": 3,
    }

    size = number * 1024 ** powers[suffix]

    if size <= 0:
        raise ValueError("Transfer size must be positive")

    return size


def parse_rate(value):
    match = re.fullmatch(
        r"(\d+)\s*(BPS|K|KBPS|M|MBPS)?",
        str(value).strip().upper(),
    )

    if not match:
        raise ValueError(f"Invalid rate: {value}")

    number = int(match.group(1))
    suffix = match.group(2) or "BPS"

    multiplier = {
        "BPS": 1,
        "K": 1000,
        "KBPS": 1000,
        "M": 1000000,
        "MBPS": 1000000,
    }[suffix]

    rate = number * multiplier

    if 0 < rate < 8:
        raise ValueError(
            "Rate must be zero or at least 8 bit/s"
        )

    return rate


def transfer(
    port,
    size,
    rate_bps=0,
    window=4096,
    idle_timeout=30,
    timeout=3600,
    seed=1,
    progress=None,
    cancelled=None,
):
    """
    Send reproducible binary data and verify its echo.

    The transport must provide read(), write() and in_waiting.
    It must use a finite read timeout.

    Window limits outstanding unacknowledged payload bytes.
    Rate limits offered DTE payload, not modem carrier speed.
    """

    size = parse_size(size)
    rate_bps = parse_rate(rate_bps)

    if window < 1:
        raise ValueError("Window must be positive")

    if idle_timeout <= 0 or timeout <= 0:
        raise ValueError("Timeouts must be positive")

    rng = random.Random(seed)

    pending = bytearray()
    expected = bytearray()

    tx_hash = hashlib.sha256()
    rx_hash = hashlib.sha256()

    started = time.monotonic()
    last_activity = started
    last_progress = started

    result = {
        "requested_bytes": size,
        "requested_rate_bps": rate_bps,
        "window_bytes": window,
        "seed": seed,
        "sent_bytes": 0,
        "received_bytes": 0,
        "verified_bytes": 0,
        "peak_inflight_bytes": 0,
        "success": False,
        "status": "running",
    }

    try:
        while result["verified_bytes"] < size:
            if cancelled is not None and cancelled():
                result["status"] = "cancelled"
                break

            now = time.monotonic()

            if now - started >= timeout:
                result["status"] = "total_timeout"
                break

            if now - last_activity >= idle_timeout:
                result["status"] = "idle_timeout"
                break

            remaining = size - result["sent_bytes"]

            if not pending and remaining:
                pending.extend(
                    rng.randbytes(min(1024, remaining))
                )

            room = window - len(expected)

            allowance = min(
                room,
                remaining,
                len(pending),
                512,
            )

            if rate_bps:
                credit = (
                    int((now - started) * rate_bps / 8)
                    - result["sent_bytes"]
                )

                allowance = min(
                    allowance, max(0, credit)
                )

            moved = False

            if allowance > 0:
                chunk = bytes(pending[:allowance])
                written = port.write(chunk)

                if not isinstance(written, int):
                    raise RuntimeError(
                        "Invalid transport write result"
                    )

                if not 0 <= written <= len(chunk):
                    raise RuntimeError(
                        "Invalid transport write length"
                    )

                if written:
                    accepted = chunk[:written]

                    expected.extend(accepted)
                    tx_hash.update(accepted)

                    del pending[:written]

                    result["sent_bytes"] += written

                    result["peak_inflight_bytes"] = max(
                        result["peak_inflight_bytes"],
                        len(expected),
                    )

                    moved = True
                    last_activity = time.monotonic()

            waiting = port.in_waiting

            if expected or waiting:
                count = min(
                    4096,
                    max(1, len(expected), waiting),
                )

                incoming = port.read(count)

                if incoming:
                    moved = True
                    last_activity = time.monotonic()

                    result["received_bytes"] += len(incoming)
                    rx_hash.update(incoming)

                    comparable = min(
                        len(incoming), len(expected)
                    )

                    target = bytes(
                        expected[:comparable]
                    )

                    actual = incoming[:comparable]

                    if actual != target:
                        mismatch = next(
                            index
                            for index, pair in enumerate(
                                zip(actual, target)
                            )
                            if pair[0] != pair[1]
                        )

                        result["mismatch_offset"] = (
                            result["verified_bytes"]
                            + mismatch
                        )

                        result["expected_byte"] = target[mismatch]
                        result["actual_byte"] = actual[mismatch]

                        result["verified_bytes"] += mismatch
                        result["status"] = "data_mismatch"
                        break

                    result["verified_bytes"] += comparable

                    del expected[:comparable]

                    if len(incoming) > comparable:
                        result["status"] = "unexpected_data"
                        result["unexpected_bytes"] = (
                            len(incoming) - comparable
                        )
                        break

            now = time.monotonic()

            if progress and now - last_progress >= 5:
                progress(dict(result))
                last_progress = now

            if not moved:
                time.sleep(0.002)

        if result["status"] == "running":
            result["success"] = (
                result["sent_bytes"]
                == result["received_bytes"]
                == result["verified_bytes"]
                == size
                and not expected
                and not pending
            )

            result["status"] = (
                "ok" if result["success"]
                else "incomplete_transfer"
            )

    except KeyboardInterrupt:
        result["status"] = "interrupted"

    except Exception as exc:
        result["status"] = "transport_error"
        result["error"] = str(exc)

    elapsed = max(
        time.monotonic() - started, 0.000001
    )

    result["elapsed_seconds"] = round(elapsed, 6)
    result["sent_sha256"] = tx_hash.hexdigest()
    result["received_sha256"] = rx_hash.hexdigest()

    result["upload_bps"] = round(
        result["sent_bytes"] * 8 / elapsed, 2
    )

    result["download_bps"] = round(
        result["received_bytes"] * 8 / elapsed, 2
    )

    result["verified_bps"] = round(
        result["verified_bytes"] * 8 / elapsed, 2
    )

    result["aggregate_bps"] = round(
        (
            result["sent_bytes"]
            + result["received_bytes"]
        ) * 8 / elapsed,
        2,
    )

    result["hash_match"] = (
        result["sent_sha256"]
        == result["received_sha256"]
    )

    result["success"] = (
        result["success"]
        and result["hash_match"]
    )

    return result
