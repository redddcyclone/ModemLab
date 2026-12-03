"""Asterisk configuration generation tests."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

from configuration import tomllib
from asterisk_setup import render, save
from asterisk_setup import ROUTE_CONTEXT, DENY_CONTEXT


class AsteriskSetupTests(unittest.TestCase):

    def setUp(self):
        with (ROOT / "config/lab.example.toml").open("rb") as f:
            self.config = tomllib.load(f)

    def render(self, host=None):
        return render(self.config, "transport-udp", host)

    def test_four_routes(self):
        files = self.render()
        manifest = json.loads(files["manifest.json"])

        self.assertEqual(len(manifest["routes"]), 4)

        pjsip = files["pjsip-modemlab.conf"]
        dialplan = files["extensions-modemlab.conf"]

        for route in manifest["routes"]:
            self.assertIn(
                f"contact=sip:{route['extension']}@"
                f"127.0.0.1:{route['sip_port']}",
                pjsip,
            )

            self.assertIn(
                f"Dial(PJSIP/{route['endpoint']})",
                dialplan,
            )

    def test_media_policy(self):
        pjsip = self.render()["pjsip-modemlab.conf"]

        for setting in (
            "allow=ulaw",
            "direct_media=no",
            "timers=no",
            "fax_detect=no",
            "t38_udptl=no",
            "dtmf_mode=inband",
            "qualify_frequency=0",
        ):
            self.assertEqual(
                pjsip.splitlines().count(setting), 4
            )

    def test_custom_extension_and_port(self):
        self.config["servers"]["v90modem"].update(
            extension="0088",
            sip_port=5092,
        )

        files = self.render()

        self.assertIn(
            "contact=sip:0088@127.0.0.1:5092",
            files["pjsip-modemlab.conf"],
        )

    def test_duplicate_extension(self):
        self.config["servers"]["dmodem"]["extension"] = "99"

        with self.assertRaisesRegex(ValueError, "Duplicate extension"):
            self.render()

    def test_duplicate_port(self):
        self.config["servers"]["dmodem"]["sip_port"] = 5072

        with self.assertRaisesRegex(ValueError, "Duplicate SIP port"):
            self.render()

    def test_invalid_values(self):
        for value in ("99\n[evil]", "_X.", "${EXTEN}"):
            self.config["servers"]["v90modem"]["extension"] = value

            with self.assertRaises(ValueError):
                self.render()

        self.config["servers"]["v90modem"]["extension"] = "99"

        for port in (0, -1, 65536, True, "5072"):
            self.config["servers"]["v90modem"]["sip_port"] = port

            with self.assertRaises(ValueError):
                self.render()

    def test_transport_validation(self):
        for name in ("", "udp\nallow=all", "udp;invalid"):
            with self.assertRaises(ValueError):
                render(self.config, name)

    def test_context_validation(self):
        for context in (ROUTE_CONTEXT, DENY_CONTEXT, "bad\nname"):
            self.config["asterisk"]["context"] = context

            with self.assertRaises(ValueError):
                self.render()

    def test_local_port_conflict(self):
        self.config["servers"]["v90modem"]["sip_port"] = 5060

        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.render()

    def test_remote_pbx(self):
        self.config["asterisk"]["host"] = "192.0.2.10"

        with self.assertRaisesRegex(ValueError, "Remote PBX"):
            self.render()

        files = self.render("192.0.2.20")

        self.assertIn(
            "contact=sip:99@192.0.2.20:5072",
            files["pjsip-modemlab.conf"],
        )

    def test_invalid_address(self):
        for address in ("0.0.0.0", "224.0.0.1", "bad", "::1"):
            with self.assertRaises(ValueError):
                self.render(address)

    def test_partial_configuration(self):
        del self.config["servers"]["binmodem"]

        files = self.render()
        manifest = json.loads(files["manifest.json"])

        self.assertEqual(len(manifest["routes"]), 3)

    def test_deterministic_and_nonmutating(self):
        before = copy.deepcopy(self.config)

        self.assertEqual(self.render(), self.render())
        self.assertEqual(self.config, before)

    def test_save_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "generated"

            files = self.render()

            save(destination, files)

            for name, contents in files.items():
                path = destination / name

                self.assertEqual(path.read_text(), contents)

            with self.assertRaises(FileExistsError):
                save(destination, files)

    def test_access_context_isolation(self):
        files = self.render()

        self.assertIn(
            f"context={DENY_CONTEXT}",
            files["pjsip-modemlab.conf"],
        )

        self.assertIn(
            f"[{ROUTE_CONTEXT}]",
            files["extensions-modemlab.conf"],
        )

        self.assertNotIn(
            "[interno]",
            files["extensions-modemlab.conf"],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
