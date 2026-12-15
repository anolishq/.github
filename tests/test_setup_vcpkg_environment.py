"""setup-vcpkg's exported environment (#198).

Run: python3 -m unittest discover tests

Runs the action's "Configure environment" step and reads what it writes to
$GITHUB_ENV. vcpkg puts the version of the CMake it runs into every package's
ABI hash; VCPKG_FORCE_DOWNLOADED_BINARIES makes it run the CMake its baseline
pins rather than the runner image's, so an image update keeps the cache.
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ACTION = ROOT / ".github" / "actions" / "setup-vcpkg" / "action.yml"
STEP = "Configure environment"


def step():
    action = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
    found = [s for s in action["runs"]["steps"] if s.get("name") == STEP]
    if len(found) != 1:
        raise LookupError(f"{len(found)} steps named {STEP!r}, want 1")
    return found[0]


def exported(workspace="/work"):
    script = step()["run"].replace("${{ github.workspace }}", workspace)
    if "${{" in script:
        raise KeyError(f"unhandled expression in {STEP!r}: {script}")
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp, "env")
        env = {"PATH": os.environ["PATH"], "GITHUB_ENV": str(env_file)}
        subprocess.run(["bash", "--noprofile", "--norc", "-e", "-c", script],
                       env=env, check=True, capture_output=True)
        return dict(line.split("=", 1) for line in env_file.read_text().splitlines())


class ConfigureEnvironmentTest(unittest.TestCase):
    def test_exports_vcpkg_root(self):
        self.assertEqual(exported()["VCPKG_ROOT"], "/work/vcpkg")

    def test_exports_force_downloaded_binaries(self):
        self.assertEqual(exported().get("VCPKG_FORCE_DOWNLOADED_BINARIES"), "1")

    def test_runs_on_every_os_with_bash(self):
        # The Windows bootstrap step is pwsh; this one must not be split by OS.
        self.assertNotIn("if", step())
        self.assertEqual(step()["shell"], "bash")


if __name__ == "__main__":
    unittest.main()
