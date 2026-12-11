# SPDX-License-Identifier: MIT
"""Frozen v2 planner, campaign inventory and CI entry point checks."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"runners/common"))

from capabilities import PAIR_MODES, report
from library_options import OPTIONS
from bin_link import MODES, validate
from line_runner import LEASED_GROUPS, ALL_PROFILES, PROFILES

PINS={
    "D-Modem":"eca65efb557680bd723bb46d3124465fc7dd9d9b",
    "BinModem":"147ca40cab6ace0f09f6ce5868423a54fc8b486c",
    "libv90modem":"1078843fb7cf902b5b8ff89a15389e81de60d905",
    "v90modem":"d65c2a8c086351a8aed81afa359f77eee1eb762b",
}

class Inventory(unittest.TestCase):
    def test_frozen_tree(self):
        def entry(path):
            return subprocess.check_output(["git","ls-tree","HEAD","--",path],cwd=ROOT,text=True).split()
        self.assertEqual(entry("lab")[0],"100755")
        for path,pin in PINS.items():
            self.assertEqual(entry(path)[:3],["160000","commit",pin])

    def test_route_inventory(self):
        data=report()
        self.assertEqual(data["pairs"],16)
        self.assertEqual(data["routes"],327)
        self.assertEqual(len({(c,a,m) for (c,a),modes in PAIR_MODES.items() for m in modes}),327)
        self.assertEqual(data["scope"],"accepted_by_planner_not_qualification")

    def test_campaign_controls(self):
        for mode in MODES:
            self.assertIn(mode,PAIR_MODES["binmodem","binmodem"])
            for profile in ("none","v42bis","v44"):
                self.assertIsNone(validate(profile,"lapm",mode))
            for cls in (2,3,4):
                self.assertEqual(validate("none","mnp",mode,cls),cls)
            self.assertEqual(validate("mnp5","mnp",mode),4)
        for name,(_,role,modes) in OPTIONS.items():
            self.assertIn(role,("caller","answerer","both"))
            for mode in modes:
                self.assertIn(mode,PAIR_MODES["libv90modem","libv90modem"],name)
        self.assertEqual(sum(v[0][3] for v in LEASED_GROUPS.values()),52)
        self.assertFalse(set(LEASED_GROUPS)&set(ALL_PROFILES))
        self.assertEqual(sum(t[3] for t in PROFILES["fax-at"]),24)

    def test_cli_inventory(self):
        # Exercise actual lab dispatcher, not a separate hard-coded help page.
        p=subprocess.run(["bash",str(ROOT/"lab"),"capabilities"],cwd=ROOT,
                         text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(json.loads(p.stdout),report())

if __name__=="__main__":
    unittest.main(verbosity=2)
