"""Non-privileged build prerequisite tests."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(
    0, str(ROOT / "runners/common")
)

import build_dependencies as deps


class DependencyTests(unittest.TestCase):

    def test_all_projects(self):
        self.assertEqual(
            deps.select_projects("all"),
            list(deps.PROJECTS),
        )

    def test_alias(self):
        aliases = {
            "D-Modem": "dmodem",
            "d-modem": "dmodem",
            "dmodem": "dmodem",
            "DMODEM": "dmodem",
            "BinModem": "binmodem",
            "binmodem-echo": "binmodem",
            "V90Modem": "v90modem",
            "libv90modem": "libv90modem",
        }

        for alias, expected in aliases.items():
            with self.subTest(alias=alias):
                self.assertEqual(
                    deps.select_projects(alias),
                    [expected],
                )

    def test_invalid_target(self):
        with self.assertRaises(ValueError):
            deps.select_projects("unknown")

    def test_versions(self):
        self.assertEqual(
            deps.version_tuple("rustc 1.97.1"),
            (1, 97, 1),
        )

        self.assertEqual(
            deps.version_tuple("cmake version 3.16"),
            (3, 16, 0),
        )

    def test_missing_tool(self):
        with patch.object(
            deps.shutil, "which",
            return_value=None,
        ):
            self.assertEqual(
                deps.tool_status("gcc")[0],
                "missing",
            )

    def test_outdated_rust(self):
        with patch.object(
            deps.shutil, "which",
            return_value="/usr/bin/rustc",
        ), patch.object(
            deps, "command_output",
            return_value="rustc 1.93.1",
        ):
            self.assertEqual(
                deps.tool_status("rustc")[0],
                "outdated",
            )

    def test_supported_rust(self):
        with patch.object(
            deps.shutil, "which",
            return_value="/usr/bin/rustc",
        ), patch.object(
            deps, "command_output",
            return_value="rustc 1.97.0",
        ):
            self.assertEqual(
                deps.tool_status("rustc")[0],
                "ok",
            )

    def test_library_without_pkgconfig(self):
        with patch.object(
            deps.shutil, "which",
            return_value=None,
        ):
            self.assertEqual(
                deps.library_status("alsa")[0],
                "deferred",
            )

    def test_component_isolation(self):
        self.assertNotIn(
            "rustc", deps.TOOLS["v90modem"]
        )

        self.assertNotIn(
            "cargo", deps.TOOLS["libv90modem"]
        )

        self.assertNotIn(
            "alsa", deps.LIBRARIES["dmodem"]
        )

        self.assertIn(
            "alsa", deps.LIBRARIES["binmodem"]
        )

    def test_package_mapping(self):
        checks = [
            {
                "kind": "library",
                "name": "alsa",
                "status": "missing",
            },
            {
                "kind": "library",
                "name": "alsa",
                "status": "missing",
            },
            {
                "kind": "tool",
                "name": "rustc",
                "status": "outdated",
            },
            {
                "kind": "tool",
                "name": "gcc",
                "status": "ok",
            },
        ]

        self.assertEqual(
            deps.missing_packages(checks, 0),
            ["alsa-lib-devel"],
        )

        self.assertEqual(
            deps.missing_packages(checks, 1),
            ["libasound2-dev"],
        )

    def test_libclang_missing(self):
        with patch.object(
            deps, "libclang_candidates",
            return_value=[],
        ):
            self.assertEqual(
                deps.libclang_status()[0],
                "missing",
            )

    def test_install_already_ready(self):
        with patch.object(
            deps, "source_status",
            return_value=("ok", "abc123"),
        ), patch.object(
            deps, "report",
            return_value=([], []),
        ), patch.object(
            deps, "admin"
        ) as admin:

            self.assertEqual(
                deps.install(["v90modem"]), 0
            )

            admin.assert_not_called()

    def test_revision_mismatch_rejected(self):
        with patch.object(
            deps, "source_status",
            return_value=("mismatch", "wrong revision"),
        ), patch.object(
            deps, "admin"
        ) as admin, patch.object(
            deps.subprocess, "run"
        ) as run:

            with self.assertRaises(RuntimeError):
                deps.install(["v90modem"])

            admin.assert_not_called()
            run.assert_not_called()

    def test_missing_sources_initialized(self):
        with patch.object(
            deps, "source_status",
            side_effect=[
                ("missing", "not initialized"),
                ("ok", "abc123"),
            ],
        ), patch.object(
            deps.subprocess, "run"
        ) as run:

            deps.initialize_missing_sources(
                ["binmodem"]
            )

            run.assert_called_once_with(
                [
                    "git", "submodule", "update",
                    "--init", "--recursive", "--",
                    "BinModem",
                ],
                cwd=deps.ROOT,
                check=True,
            )


    def test_pjproject_and_diffutils_requirements(self):
        self.assertIn("c++", deps.TOOLS["v90modem"])
        self.assertIn("cmp", deps.TOOLS["v90modem"])
        self.assertIn("diff", deps.TOOLS["v90modem"])
        self.assertIn("cmp", deps.TOOLS["libv90modem"])

        self.assertNotIn("c++", deps.TOOLS["libv90modem"])

        checks = [
            {
                "kind": "tool",
                "name": tool,
                "status": "missing",
            }
            for tool in ("c++", "cmp", "diff")
        ]

        self.assertEqual(
            deps.missing_packages(checks, 0),
            ["diffutils", "gcc-c++"],
        )

        self.assertEqual(
            deps.missing_packages(checks, 1),
            ["diffutils", "g++"],
        )

    def test_cargo_version_requirement(self):
        for version, expected in (
            ("cargo 1.85.0", "outdated"),
            ("cargo 1.93.1", "outdated"),
            ("cargo 1.96.0", "outdated"),
            ("cargo 1.97.0", "ok"),
            ("cargo 1.97.1", "ok"),
        ):
            with self.subTest(version=version):
                with patch.object(
                    deps.shutil, "which",
                    return_value="/usr/bin/cargo",
                ), patch.object(
                    deps, "command_output",
                    return_value=version,
                ):
                    self.assertEqual(
                        deps.tool_status("cargo")[0],
                        expected,
                    )


    def test_v90modem_media_requirements(self):
        media = {
            "alsa",
            "libavformat",
            "libavcodec",
            "libswscale",
            "libavutil",
            "libv4l2",
            "opus",
        }

        self.assertTrue(
            media.issubset(deps.LIBRARIES["v90modem"])
        )

        self.assertFalse(
            media.intersection(deps.LIBRARIES["libv90modem"])
        )

        self.assertFalse(
            media.intersection(deps.LIBRARIES["dmodem"])
        )

        self.assertEqual(
            media.intersection(deps.LIBRARIES["binmodem"]),
            {"alsa"},
        )

    def test_v90modem_media_packages(self):
        checks = [
            {
                "kind": "library",
                "name": name,
                "status": "missing",
            }
            for name in (
                "alsa",
                "libavformat",
                "libavcodec",
                "libswscale",
                "libavutil",
                "libv4l2",
                "opus",
            )
        ]

        self.assertEqual(
            set(deps.missing_packages(checks, 0)),
            {
                "alsa-lib-devel",
                "pkgconfig(libavformat)",
                "pkgconfig(libavcodec)",
                "pkgconfig(libswscale)",
                "pkgconfig(libavutil)",
                "libv4l-devel",
                "opus-devel",
            },
        )

        self.assertEqual(
            set(deps.missing_packages(checks, 1)),
            {
                "libasound2-dev",
                "libavformat-dev",
                "libavcodec-dev",
                "libswscale-dev",
                "libavutil-dev",
                "libv4l-dev",
                "libopus-dev",
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
