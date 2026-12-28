"""Tests for scripts/assert_version_sync.py. Run: python3 -m unittest discover tests"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "assert_version_sync.py"


def run(files, locations, untracked=None, git=True):
    """Write `files` and track them in a fresh git repo; `untracked` files are written but not added."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, text in {**files, **(untracked or {})}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, bytes):
                (root / name).write_bytes(text)
            else:
                (root / name).write_text(text, encoding="utf-8")
        (root / "version-locations.txt").write_text(locations, encoding="utf-8")
        if git:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "add", "version-locations.txt", *files], cwd=root, check=True)
        p = subprocess.run([sys.executable, str(SCRIPT)], cwd=root, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr


VERSION_ONLY = "v.txt: version ([0-9.]+)\n"


class VersionSyncTest(unittest.TestCase):
    def test_matching_versions_pass(self):
        rc, out = run({"a.txt": "version 1.2.3\n", "b.json": '"version": "1.2.3"\n'},
                      'a.txt: version ([0-9.]+)\nb.json: "version": "([0-9.]+)"\n')
        self.assertEqual(rc, 0, out)
        self.assertIn("1.2.3", out)

    def test_mismatch_across_files_fails(self):
        rc, out = run({"a.txt": "version 1.2.3\n", "b.txt": "version 1.2.4\n"},
                      "a.txt: version ([0-9.]+)\nb.txt: version ([0-9.]+)\n")
        self.assertEqual(rc, 1, out)

    def test_two_regexes_on_one_file_are_both_checked(self):
        rc, out = run({"README.md": "A=1.0.0\nB=2.0.0\n", "c.txt": "v 2.0.0\n"},
                      "README.md: ^A=([0-9.]+)\nREADME.md: ^B=([0-9.]+)\nc.txt: v ([0-9.]+)\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("1.0.0", out)

    def test_every_match_of_a_regex_is_checked(self):
        rc, out = run({"README.md": "download/v2.0.0/x and download/v9.9.9/y\n", "c.txt": "v 2.0.0\n"},
                      "README.md: download/v([0-9.]+)/\nc.txt: v ([0-9.]+)\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("9.9.9", out)

    def test_regex_with_no_match_fails(self):
        rc, out = run({"a.txt": "version 1.2.3\n"}, "a.txt: version ([0-9.]+)\na.txt: nothing ([0-9.]+)\n")
        self.assertEqual(rc, 2, out)

    def test_regex_without_a_capture_group_is_bad_input(self):
        rc, out = run({"a.txt": "version 1.2.3\n"}, "a.txt: version [0-9.]+\n")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("Traceback", out)

    def test_invalid_regex_is_bad_input(self):
        rc, out = run({"a.txt": "version 1.2.3\n"}, "a.txt: version ([0-9.]+\n")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("Traceback", out)

    def test_missing_file_fails(self):
        rc, out = run({"a.txt": "version 1.2.3\n"}, "a.txt: version ([0-9.]+)\ngone.txt: v ([0-9.]+)\n")
        self.assertEqual(rc, 2, out)

    def test_groups_are_checked_separately(self):
        files = {"CMakeLists.txt": "project(x VERSION 0.4.0)\nGIT_TAG v1.2.0\n",
                 "vcpkg.json": '"version": "0.4.0"\n', "docs/deps.md": "protocol v1.2.0\n"}
        rc, out = run(files, "CMakeLists.txt: VERSION ([0-9.]+)\nvcpkg.json: \"version\": \"([0-9.]+)\"\n"
                             "protocol|CMakeLists.txt: GIT_TAG v([0-9.]+)\nprotocol|docs/deps.md: protocol v([0-9.]+)\n")
        self.assertEqual(rc, 0, out)

    def test_mismatch_inside_a_group_fails(self):
        files = {"CMakeLists.txt": "GIT_TAG v1.3.0\n", "docs/deps.md": "protocol v1.2.0\n"}
        rc, out = run(files, "protocol|CMakeLists.txt: GIT_TAG v([0-9.]+)\nprotocol|docs/deps.md: protocol v([0-9.]+)\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("protocol", out)

    def test_regex_containing_a_pipe_is_not_a_group(self):
        rc, out = run({"a.txt": "version 1.2.3\n", "b.txt": "ver 1.2.3\n"},
                      "a.txt: (?:version|ver) ([0-9.]+)\nb.txt: (?:version|ver) ([0-9.]+)\n")
        self.assertEqual(rc, 0, out)



class DeprecationMarkerTest(unittest.TestCase):
    def test_a_marker_at_the_repo_version_has_expired(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "src/a.py": "# DEPRECATED(remove-in: 0.20.0): use b\n"}, VERSION_ONLY)
        self.assertEqual(rc, 1, out)
        self.assertIn("src/a.py:1", out)

    def test_a_marker_below_the_repo_version_has_expired(self):
        rc, out = run({"v.txt": "version 1.0.0\n", "a.md": "x\n<!-- DEPRECATED(remove-in: 0.21.0): old key -->\n"}, VERSION_ONLY)
        self.assertEqual(rc, 1, out)
        self.assertIn("a.md:2", out)

    def test_a_future_marker_passes(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "a.py": "# DEPRECATED(remove-in: 0.21.0): use b\n"}, VERSION_ONLY)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 live", out)

    def test_versions_compare_as_numbers_not_text(self):
        rc, out = run({"v.txt": "version 0.9.0\n", "a.py": "# DEPRECATED(remove-in: 0.10.0)\n"}, VERSION_ONLY)
        self.assertEqual(rc, 0, out)

    def test_a_malformed_marker_is_bad_input(self):
        for marker in ("DEPRECATED(remove-in: 0.21)", "DEPRECATED(remove-in: soon)", "DEPRECATED(remove-in: 0.21.0"):
            with self.subTest(marker=marker):
                rc, out = run({"v.txt": "version 0.20.0\n", "a.py": f"# {marker}\n"}, VERSION_ONLY)
                self.assertEqual(rc, 2, out)
                self.assertIn("a.py:1", out)

    def test_the_documentation_placeholder_is_skipped(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "AGENTS.md": "mark it `DEPRECATED(remove-in: X.Y.Z)`.\n"}, VERSION_ONLY)
        self.assertEqual(rc, 0, out)
        self.assertIn("0 live", out)

    def test_an_untracked_file_is_not_read(self):
        rc, out = run({"v.txt": "version 0.20.0\n"}, VERSION_ONLY,
                      untracked={"build/gen.py": "# DEPRECATED(remove-in: 0.1.0)\n"})
        self.assertEqual(rc, 0, out)

    def test_a_binary_file_is_skipped(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "blob.bin": b"\xff\xfeDEPRECATED(remove-in: 0.1.0)\x00"}, VERSION_ONLY)
        self.assertEqual(rc, 0, out)

    def test_two_markers_on_one_line_are_both_checked(self):
        rc, out = run({"v.txt": "version 0.20.0\n",
                       "a.py": "# DEPRECATED(remove-in: 0.30.0) and DEPRECATED(remove-in: 0.19.0)\n"}, VERSION_ONLY)
        self.assertEqual(rc, 1, out)

    def test_markers_are_not_checked_when_versions_disagree(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "w.txt": "version 0.21.0\n",
                       "a.py": "# DEPRECATED(remove-in: soon)\n"}, "v.txt: version ([0-9.]+)\nw.txt: version ([0-9.]+)\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("mismatch", out)

    def test_a_repo_with_only_grouped_lines_skips_the_markers(self):
        rc, out = run({"CMakeLists.txt": "GIT_TAG v1.2.0\n", "d.md": "protocol v1.2.0\n", "a.py": "# DEPRECATED(remove-in: 0.1.0)\n"},
                      "protocol|CMakeLists.txt: GIT_TAG v([0-9.]+)\nprotocol|d.md: protocol v([0-9.]+)\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("not checked", out)

    def test_a_near_miss_spelling_is_malformed_not_ignored(self):
        for marker in ("deprecated(remove-in: 0.1.0)", "DEPRECATED (remove-in: 0.1.0)",
                       "DEPRECATED( remove-in: 0.1.0)", "DEPRECATED(remove_in: 0.1.0)"):
            with self.subTest(marker=marker):
                rc, out = run({"v.txt": "version 0.20.0\n", "a.py": f"# {marker}\n"}, VERSION_ONLY)
                self.assertEqual(rc, 2, out)
                self.assertIn("Malformed", out)

    def test_identifiers_that_contain_the_words_are_not_markers(self):
        code = "if is_deprecated(remove_index): pass\nx = deprecated(remove_in_place=True)\nundeprecated(remove_inactive)\n"
        rc, out = run({"v.txt": "version 0.20.0\n", "a.py": code}, VERSION_ONLY)
        self.assertEqual(rc, 0, out)

    def test_a_non_semver_repo_version_passes_when_there_are_no_markers(self):
        rc, out = run({"v.txt": "version 1.2\n", "a.py": "print()\n"}, VERSION_ONLY)
        self.assertEqual(rc, 0, out)

    def test_a_non_semver_repo_version_cannot_compare_a_marker(self):
        rc, out = run({"v.txt": "version 1.2\n", "a.py": "# DEPRECATED(remove-in: 1.3.0)\n"}, VERSION_ONLY)
        self.assertEqual(rc, 2, out)
        self.assertIn("a.py:1", out)

    def test_line_numbers_count_newlines_only(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "a.py": "a\x0cb\n# DEPRECATED(remove-in: 0.1.0)\n"}, VERSION_ONLY)
        self.assertEqual(rc, 1, out)
        self.assertIn("a.py:2", out)

    def test_expired_markers_are_listed_beside_malformed_ones(self):
        rc, out = run({"v.txt": "version 0.20.0\n", "a.py": "# DEPRECATED(remove-in: 0.1.0)\n# DEPRECATED(remove-in: soon)\n"},
                      VERSION_ONLY)
        self.assertEqual(rc, 2, out)
        self.assertIn("a.py:1", out)
        self.assertIn("a.py:2", out)

    def test_markers_in_a_vendored_file_are_not_checked(self):
        files = {"v.txt": "version 1.0.0\n", "up/api.yaml": "# DEPRECATED(remove-in: 0.9.0)\n# deprecated(remove-in 1)\n"}
        rc, out = run(files, VERSION_ONLY)
        self.assertEqual(rc, 2, out)
        rc, out = run(files, VERSION_ONLY + "# vendored: up/api.yaml\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("0 live", out)
        self.assertIn("1 vendored file(s) not read", out)

    def test_a_vendored_line_covers_only_its_own_file(self):
        marker = "# DEPRECATED(remove-in: 0.9.0)\n"
        rc, out = run({"v.txt": "version 1.0.0\n", "up/api.yaml": marker, "up/api.yaml.py": marker},
                      VERSION_ONLY + "# vendored: up/api.yaml\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("up/api.yaml.py:1", out)

    def test_a_vendored_file_that_is_not_tracked_is_bad_input(self):
        for line in ("# vendored: gone.yaml\n", "#vendored:\n"):
            rc, out = run({"v.txt": "version 1.0.0\n"}, VERSION_ONLY + line)
            self.assertEqual(rc, 2, out)
            self.assertIn("vendored file not tracked", out)

    def test_outside_a_git_repo_says_why(self):
        rc, out = run({"v.txt": "version 0.20.0\n"}, VERSION_ONLY, git=False)
        self.assertEqual(rc, 2, out)
        self.assertIn("not a git repository", out)
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
