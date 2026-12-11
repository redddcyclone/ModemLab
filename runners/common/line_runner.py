# SPDX-License-Identifier: MIT
"""Native leased-line and wideband simulation qualification."""

import argparse
from qualification import require, run_logged, install_cancel_handler
import hashlib
from functools import partial
import json
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from configuration import load_config, project_path
from lab_cli import new_bundle, archive_bundle


PROFILES = {
    # Frozen v2 candidate inventories. Simulation does not imply live SIP success.
    "link": (
        ("link_test", "link", "Link.Lapm*:Link.Mnp*:Link.V42bis*:Link.V44*:Link.AdpCellular", 63),
    ),
    "recovery": (
        ("core_test", "core/test",
         "Core.V80Retrain:Core.RetrainOnRequest:Core.Mnp10Climbs:Core.Mnp10DialModifiers:Link/V34Cleardown.EndsTheCall/*", 6),
        ("v34_b1_test", "dsp/test", "V34B1.*", 3),
    ),
    "leased": (
        ("leased_call_test", "dsp/test", "*", 52),
    ),
    "wideband": (
        ("vwb_test", "dsp/test", "*", 10),
        ("vwb_call_test", "dsp/test", "*", 5),
    ),
    "v52": (
        ("core_test", "core/test", "V52.*", 2),
    ),
    "fax": (
        ("fax_test", "dsp/test", "*", 74),
        ("t38_gateway_test", "dsp/test", "*", 13),
        ("class1_v34_test", "dsp/test", "*", 5),
        ("t38_test", "dsp/test", "*", 34),
        ("t30_v34_test", "dsp/test", "*", 3),
        ("class1_t38_test", "dsp/test", "*", 15),
        ("dmodem_fax_test", "dsp/test", "*", 16),
    ),
    # Core/DTE-level fax is distinct from the DSP and document campaigns.
    "fax-at": (
        ("core_test", "core/test",
         "Core.FaxClass1*:Core.Fax2*:Classes/CoreFax2.TwoPages/*", 24),
    ),
    "ppp-sync": (
        ("clear_call_test", "dsp/test", "Clear.PppFrames", 1),
    ),
    "services": (
        ("core_test", "core/test", "Modes/CoreText.*:CoreV18.*:Core.CallerId*:CoreContactId.*:CoreSms.*", 33),
        ("sms_pdu_test", "dsp/test", "*", 9),
    ),
    "vendor": (
        ("core_test", "core/test", "Core.SecondaryChannel:Core.ZyxelSecurity:Core.ZyxelAtck:Core.ZfaxCommands:Core.ZfaxRingCadence:Core.ZfaxPoll:Zb/CoreZfax.TwoPages/*", 8),
        ("hayes_test", "link", "*", 14),
        ("zcrypt_test", "link", "*", 6),
        ("link_test", "link", "Link.UsrFeature:Link.UsrFeatureSwitches:Link.UsrFeatureLater", 3),
    ),
    "voice": (
        ("voice_codec_test", "dsp/test", "*", 6),
        ("pump_test", "dsp/test", "V61.*", 10),
        ("core_test", "core/test", "Core.Voice*:Core.Dsvd*:Core.Asvd*:Core.RetrainOnRequestV61", 14),
        ("dsvd_audio_test", "dmodemd", "*", 2),
    ),
}


# Existing leased inventory subsets, not extra coverage.
LEASED_GROUPS = {
    "leased-2wire": (("leased_call_test", "dsp/test", "Leased/TwoWire.Connects/*", 9),),
    "leased-4wire": (("leased_call_test", "dsp/test", "Leased/FourWire.Connects/*", 11),),
    "leased-recovery": (("leased_call_test", "dsp/test", "FourWirePlain.*:FourWireRates.*:FourWireResync.*:Leased/TwoWireRetrain.*:TwoWireNoise.*", 9),),
    "leased-loops": (("leased_call_test", "dsp/test", "Leased/RemoteLoop.*:Leased/V22Loop2.*:RemoteLoopData.*:LocalLoop.*:V250Test.*", 17),),
    "leased-v13": (("leased_call_test", "dsp/test", "SimulatedCarrier.*", 1),),
    "leased-v91": (("leased_call_test", "dsp/test", "Leased/FourWireV91.*:FourWireV91Line.*", 5),),
}
ALL_PROFILES = tuple(PROFILES) + ("v80-native",)
PROFILES.update(LEASED_GROUPS)
PROFILES["v80-native"] = (
    ("link_test", "link", "Link.V80*", 9),
    ("core_test", "core/test", "Core.V80:Core.V80Retrain", 2),
)

def fetchcontent_option(allow_fetch=False):
    return "-DFETCHCONTENT_FULLY_DISCONNECTED=" + ("OFF" if allow_fetch else "ON")


def test_key(profile, target, combined):
    return f"{profile}--{target}" if combined else target


def inventory(text):
    suite = None
    names = set()

    for line in text.splitlines():
        value = line.split("#", 1)[0].strip()

        if not value:
            continue

        if not line[0].isspace() and value.endswith("."):
            suite = value
        elif line[0].isspace() and suite:
            names.add(suite + value)

    return names


def inspect_xml(root, expected):
    cases = {}

    for suite in root.iter("testsuite"):
        for case in suite.findall("testcase"):
            name = (
                case.attrib.get("classname", suite.attrib["name"])
                + "." + case.attrib["name"]
            )

            if name in cases:
                raise ValueError("Duplicate test result: " + name)

            if (
                case.find("failure") is not None
                or case.find("error") is not None
            ):
                status = "failed"
            elif (
                case.find("skipped") is not None
                or case.attrib.get("status") == "notrun"
                or case.attrib.get("result") in (
                    "skipped", "suppressed"
                )
            ):
                status = "skipped"
            else:
                status = "passed"

            cases[name] = status

    missing = sorted(expected - set(cases))
    unexpected = sorted(set(cases) - expected)

    passed = sum(
        value == "passed" for value in cases.values()
    )

    return {
        "expected": len(expected),
        "passed": passed,
        "missing": missing,
        "unexpected": unexpected,
        "cases": cases,
        "success": bool(
            expected
            and not missing
            and not unexpected
            and passed == len(expected)
        ),
    }


def selftest():
    expected = inventory(
        "Suite.\n  One\n  Two\n"
        "Param/Suite.  # TypeParam = int\n"
        "  Three/0  # GetParam() = 1\n"
    )

    root = ET.fromstring(
        '<testsuites>'
        '<testsuite name="Suite">'
        '<testcase classname="Suite" name="One"/>'
        '<testcase classname="Suite" name="Two"/>'
        '</testsuite>'
        '<testsuite name="Param/Suite">'
        '<testcase classname="Param/Suite" name="Three/0"/>'
        '</testsuite>'
        '</testsuites>'
    )

    checks = [
        len(expected) == 3,
        sum(items[0][3] for items in LEASED_GROUPS.values()) == 52,
        not set(LEASED_GROUPS).intersection(ALL_PROFILES),
        sum(item[3] for item in PROFILES["v80-native"]) == 11,
        fetchcontent_option() == "-DFETCHCONTENT_FULLY_DISCONNECTED=ON",
        fetchcontent_option(True) == "-DFETCHCONTENT_FULLY_DISCONNECTED=OFF",
        len({test_key(p, t[0], True) for p in PROFILES for t in PROFILES[p]})
        == sum(len(items) for items in PROFILES.values()),
        test_key("voice", "core_test", False) == "core_test",
        inspect_xml(root, expected)["success"],
        not inspect_xml(root, expected | {"Missing.Case"})["success"],
        not inspect_xml(root, {"Suite.One"})["success"],
        not inspect_xml(root, set())["success"],
    ]

    case = root.find(".//testcase")

    ET.SubElement(case, "failure")
    checks.append(not inspect_xml(root, expected)["success"])
    case.remove(case.find("failure"))

    ET.SubElement(case, "skipped")
    checks.append(not inspect_xml(root, expected)["success"])

    print(f"Passed: {sum(checks)}/{len(checks)}")
    return 0 if all(checks) else 1


def revision(repository):
    return subprocess.check_output(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        text=True,
    ).strip()


def clean(repository):
    return not subprocess.check_output([
        "git", "-C", str(repository), "status",
        "--porcelain", "--untracked-files=no",
    ]).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "profile", choices=(*PROFILES, "all", "selftest")
    )
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--target", help="Run only one target of a named profile")
    parser.add_argument("--timeout", type=int, default=1800,
                        help="Maximum seconds per native command")
    parser.add_argument("--allow-fetch", action="store_true",
                        help="Permit upstream CMake to fetch missing test dependencies")
    args = parser.parse_args()
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    if args.target and (
        args.profile not in PROFILES
        or args.target not in {item[0] for item in PROFILES[args.profile]}
    ):
        parser.error("--target must belong to a named profile")

    if args.jobs < 1:
        parser.error("--jobs must be positive")

    if args.profile == "selftest":
        return selftest()

    install_cancel_handler()
    run = partial(run_logged, timeout=args.timeout)
    config = load_config()
    repository = project_path(
        config["servers"]["dmodem"]["repository"]
    )

    directory = new_bundle(config, "line").resolve()
    binary = repository / "build/dmodemd/dmodemd"

    report = {
        "kind": "native-line-simulation",
        "profile": args.profile,
        "target": args.target,
        "dependency_fetch_allowed": args.allow_fetch,
        "tests": {},
        "success": False,
    }

    profiles = (
        ALL_PROFILES if args.profile == "all"
        else (args.profile,)
    )

    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith((
            "SIP_", "DSP_", "DMODEM_", "GTEST_",
        ))
    }

    try:
        report["revision"] = revision(repository)
        require(report["revision"] == "eca65efb557680bd723bb46d3124465fc7dd9d9b" and clean(repository), "Unexpected or modified D-Modem source")

        before = hashlib.sha256(binary.read_bytes()).hexdigest()
        report["production_before"] = before

        with tempfile.TemporaryDirectory(
            prefix="modemlab-line-", dir="/tmp"
        ) as tmp:
            build = Path(tmp)

            command = [
                "cmake", "-S", repository, "-B", build,
                "-DCMAKE_BUILD_TYPE=Release",
                "-DDMODEM_TESTS=ON",
                fetchcontent_option(args.allow_fetch),
                "-DDMODEM_DMODEMD=OFF",
                "-DDMODEM_ASTERISK=OFF",
                "-DDMODEM_APP_DMODEM=OFF",
                "-DDMODEM_FREESWITCH=OFF",
                "-DDMODEM_ARI=OFF",
                "-DDMODEM_USB=OFF",
            ]

            report["configure_rc"] = run(
                command, directory / "configure.log",
                build, env,
            )

            require(report["configure_rc"] == 0,
                    "CMake configure failed; see configure.log" + (
                        " (dependency fetch allowed)" if args.allow_fetch else
                        " (local GoogleTest required; --allow-fetch permits upstream retrieval)"))

            for profile in profiles:
                for target, subdir, selector, count in PROFILES[profile]:
                    if args.target and target != args.target:
                        continue
                    key = test_key(profile, target, args.profile == "all")
                    entry = {"success": False, "profile": profile, "target": target}
                    report["tests"][key] = entry

                    try:
                        entry["build_rc"] = run(
                            [
                                "cmake", "--build", build,
                                "--target", target,
                                "--parallel", str(args.jobs),
                            ],
                            directory / (key + "-build.log"),
                            build, env,
                        )

                        require(entry["build_rc"] == 0, "Native target build failed")

                        exe = build / subdir / target

                        require(exe.is_file(), f"Missing executable: {exe}")

                        entry["binary_sha256"] = hashlib.sha256(
                            exe.read_bytes()
                        ).hexdigest()

                        listing = directory / (key + "-inventory.log")

                        require(run(
                            [
                                exe,
                                "--gtest_filter=" + selector,
                                "--gtest_list_tests",
                            ],
                            listing, exe.parent, env,
                        ) == 0, "Native inventory failed")

                        expected = inventory(
                            listing.read_text(errors="replace")
                        )

                        require(len(expected) == count,
                                f"{target}: expected {count} tests, found {len(expected)}")

                        xml = directory / (key + ".xml")

                        rc = run(
                            [
                                exe,
                                "--gtest_filter=" + selector,
                                "--gtest_output=xml:" + str(xml),
                            ],
                            directory / (key + "-console.log"),
                            exe.parent, env,
                        )

                        entry.update(inspect_xml(
                            ET.parse(xml).getroot(), expected
                        ))
                        entry["returncode"] = rc
                        entry["success"] = (
                            entry["success"] and rc == 0
                        )

                        print(
                            "[PASS]" if entry["success"] else "[FAIL]",
                            target, entry["passed"], "/", count,
                            flush=True,
                        )

                    except Exception as exc:
                        entry["success"] = False
                        entry["error"] = str(exc) or repr(exc)
                        print("[FAIL]", target, entry["error"])

        report["production_unchanged"] = (
            hashlib.sha256(binary.read_bytes()).hexdigest() == before
        )

        report["source_unchanged"] = (
            clean(repository)
            and revision(repository) == report["revision"]
        )

        targets = {
            test_key(profile, item[0], args.profile == "all") for profile in profiles
            for item in PROFILES[profile]
            if not args.target or item[0] == args.target
        }

        report["success"] = bool(
            report["production_unchanged"]
            and report["source_unchanged"]
            and set(report["tests"]) == targets
            and all(
                x["success"] for x in report["tests"].values()
            )
        )

    except KeyboardInterrupt:
        report["interrupted"] = True
    except Exception as exc:
        report["error"] = str(exc) or repr(exc)

    finally:
        (directory / "result.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )

        print(json.dumps(report, indent=2), flush=True)

    archived = archive_bundle(directory)
    return 0 if archived == 0 and report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
