# SPDX-License-Identifier: MIT
"""Planner, campaign inventory and CI entry point checks."""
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

BACKENDS = ("D-Modem", "BinModem", "libv90modem", "v90modem")

class Inventory(unittest.TestCase):
    def test_submodule_tree(self):
        def entry(path):
            return subprocess.check_output(["git","ls-tree","HEAD","--",path],cwd=ROOT,text=True).split()
        self.assertEqual(entry("lab")[0],"100755")
        for path in BACKENDS:
            item = entry(path)
            self.assertEqual(item[:2], ["160000", "commit"])
            self.assertRegex(item[2], r"^[0-9a-f]{40}$")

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
                # Native answerer-only options need not have a library self-pair.
                self.assertTrue(any(mode in accepted and
                    ((role in ("caller", "both") and c == "libv90modem") or
                     (role in ("answerer", "both") and a == "libv90modem"))
                    for (c, a), accepted in PAIR_MODES.items()), name)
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
