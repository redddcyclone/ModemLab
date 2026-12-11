"""Strict native fax, voice and supplementary service campaigns."""
import argparse
import json
import os
from pathlib import Path
from importlib import import_module

ROOT = Path(__file__).resolve().parents[2]
native = import_module("link-qualification").native
reference = import_module("bearer-qualification").reference
PROFILES = {
    "fax": {"fax_test": 74, "t38_gateway_test": 13, "class1_v34_test": 5,
            "t38_test": 34, "t30_v34_test": 3, "class1_t38_test": 15,
            "dmodem_fax_test": 16},
    "fax-at": {"core_test": 24},
    "voice": {"voice_codec_test": 6, "pump_test": 10, "core_test": 14, "dsvd_audio_test": 2},
    "services": {"core_test": 33, "sms_pdu_test": 9},
    "vendor": {"core_test": 8, "hayes_test": 14, "zcrypt_test": 6, "link_test": 3},
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=(*PROFILES, "t38-transport"))
    args = parser.parse_args()
    root = ROOT / "artifacts" / ("service-qualification-" + args.profile)
    root.mkdir(parents=True, exist_ok=False)
    try:
        row = (reference(root / "reference", args.profile) if args.profile == "t38-transport"
               else native(root / "native", args.profile, PROFILES[args.profile]))
    except Exception as exc:
        row = {"status": "INTEGRATION_OR_EVIDENCE_FAILURE", "error": str(exc)}
    row["profile"] = args.profile
    print(json.dumps(row), flush=True)
    (root / "results.json").write_text(json.dumps(row, indent=2) + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            stream.write(f"\n### {args.profile}\n\nResult: {row['status']}\n\n")
            if "passed" in row:
                stream.write(f"Native cases: {row['passed']}/{row['expected']}\n")
    return int(row["status"] == "INTEGRATION_OR_EVIDENCE_FAILURE")


if __name__ == "__main__":
    raise SystemExit(main())
