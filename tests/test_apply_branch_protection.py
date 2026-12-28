"""Tests for scripts/apply-branch-protection.sh, against a stub `gh`.

The script writes live settings across the org, so it never runs here with a
real token: a fake `gh` on PATH records each call and the body sent on stdin,
answers the reads the script makes, and succeeds on every write.

Run: python3 -m unittest discover tests
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "apply-branch-protection.sh"

FAKE_GH = r"""#!/usr/bin/env bash
# Record the call and, for writes, the JSON body on stdin.
n=$(ls "$GH_LOG" | wc -l)
printf '%s\n' "$@" > "$GH_LOG/$n.args"
if [[ " $* " == *" --input - "* ]]; then cat > "$GH_LOG/$n.body"; fi
# GH_REFUSE_QUEUE=1 makes the API refuse the merge queue ruleset.
if [[ "${GH_REFUSE_QUEUE:-}" == 1 && -f "$GH_LOG/$n.body" ]] && grep -q main-merge-queue "$GH_LOG/$n.body"; then
  exit 1
fi
case "$*" in
  "repo list"*) printf 'anolis\n' ;;
  *"/rulesets -H"*"--jq"*) ;;           # no existing rulesets: the script creates them
  *"--jq .archived"*) echo false ;;
esac
exit 0
"""


def run_script(**extra_env):
    log = tempfile.mkdtemp()
    bindir = tempfile.mkdtemp()
    gh = Path(bindir) / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", GH_LOG=log, **extra_env)
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=False)
    calls = []
    for args in sorted(Path(log).glob("*.args"), key=lambda p: int(p.stem)):
        body = args.with_suffix(".body")
        calls.append((args.read_text().split("\n")[:-1], json.loads(body.read_text()) if body.exists() else None))
    return result, calls


def writes(calls, repo, method, path_suffix):
    path = f"/repos/anolishq/{repo}{path_suffix}"
    return [body for args, body in calls if method in args and path in args]


class ApplyBranchProtectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result, cls.calls = run_script()

    def test_run_succeeds(self):
        self.assertEqual(self.result.returncode, 0, self.result.stdout + self.result.stderr)

    def test_merge_queue_repo_is_not_strict_and_gets_the_queue_ruleset(self):
        (protection,) = writes(self.calls, "anolis", "PUT", "/branches/main/protection")
        self.assertIs(protection["required_status_checks"]["strict"], False)
        self.assertEqual(protection["required_status_checks"]["checks"], [{"context": "ok"}])
        rulesets = writes(self.calls, "anolis", "POST", "/rulesets")
        queues = [r for r in rulesets if r["name"] == "main-merge-queue"]
        self.assertEqual(len(queues), 1)
        (rule,) = queues[0]["rules"]
        self.assertEqual(rule["type"], "merge_queue")
        self.assertEqual(rule["parameters"]["merge_method"], "SQUASH")
        self.assertEqual(queues[0]["conditions"]["ref_name"]["include"], ["refs/heads/main"])

    def test_other_repos_stay_strict_with_no_queue(self):
        (protection,) = writes(self.calls, "fluxgraph", "PUT", "/branches/main/protection")
        self.assertIs(protection["required_status_checks"]["strict"], True)
        names = [r["name"] for r in writes(self.calls, "fluxgraph", "POST", "/rulesets")]
        self.assertEqual(names, ["protect-version-tags"])

    def test_every_repo_keeps_its_tag_ruleset(self):
        for repo in ("anolis", "fluxgraph", ".github"):
            with self.subTest(repo):
                names = [r["name"] for r in writes(self.calls, repo, "POST", "/rulesets")]
                self.assertIn("protect-version-tags", names)


class RefusedMergeQueueTest(unittest.TestCase):
    """If the API refuses the queue ruleset, the repo must stay strict: dropping
    strict first would leave it with neither an up-to-date gate nor a queue."""

    def test_refused_queue_leaves_strict_in_place(self):
        result, calls = run_script(GH_REFUSE_QUEUE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("anolis", result.stdout.split("FAILED:")[-1])
        self.assertEqual(writes(calls, "anolis", "PUT", "/branches/main/protection"), [])
        (other,) = writes(calls, "fluxgraph", "PUT", "/branches/main/protection")
        self.assertIs(other["required_status_checks"]["strict"], True)


if __name__ == "__main__":
    unittest.main()
