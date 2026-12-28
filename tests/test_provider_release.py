"""Tests for the steps of provider-release.yml.

Run: python3 -m unittest discover tests

Each test runs the workflow's own scripts against tests/fake_provider.sh, and
moves the files between jobs the way its artifacts do. `gh` is a stand-in that
keeps releases in a JSON file, so no test reaches GitHub. What only Actions can
check (real artifacts, the arm64 runner, the caller's permissions) runs as the
provider-release job in ci.yml.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

import yaml

from workflow_steps import WORKFLOWS, find_step, render, run_step

WORKFLOW = "provider-release.yml"
PLAN, PACK = "Resolve the name and version", "Check and pack the binary"
HARDENING = "Check the binary's hardening"
SCHEMA, ASSEMBLE, PUBLISH = "Write and check the config schema", "Assemble the assets", "Publish the release"
FAKE_PROVIDER = Path(__file__).resolve().parent / "fake_provider.sh"
NAME, VERSION, TAG = "anolis-provider-fake", "1.2.3", "v1.2.3"
BASE = f"{NAME}-{VERSION}"
TARBALLS = [f"{BASE}-linux-arm64.tar.gz", f"{BASE}-linux-x86_64.tar.gz", f"{BASE}-source.tar.gz"]
SCHEMA_FILES = [f"{BASE}-config-schema-manifest.json", f"{BASE}-config-schema.json"]
ASSETS = sorted(["SHA256SUMS", *TARBALLS, *SCHEMA_FILES])
ENVELOPE = {"config_schema_version": 1, "provider": NAME, "provider_version": VERSION, "schema": {"type": "object"}}

# Covers the calls the workflow makes and fails on any other. Like gh, `upload`
# without --clobber refuses an asset the release has, and `create` with a
# published release for the tag leaves a second, draft one.
STUB_GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

args, state = sys.argv[1:], Path(os.environ["GH_STATE"])
releases = json.loads(state.read_text())
with open(os.environ["GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")

def jq(data, expr):
    sys.exit(subprocess.run(["jq", "-r", expr], input=json.dumps(data), text=True).returncode)

def die(message):
    sys.exit(f"gh stub: {message}")

if os.environ.get("GH_FAIL") == " ".join(args[:2]):
    die("HTTP 502")
if args[0] == "api":
    assert args[1:3] == ["--paginate", "repos/acme/anolis-provider-fake/releases?per_page=100"], args
    jq(releases, args[args.index("--jq") + 1])
assert args[0] == "release" and os.environ["GH_REPO"] == "acme/anolis-provider-fake", args
verb, tag, rest = args[1], args[2], args[3:]
files = {Path(a).name: Path(a).read_text(errors="replace") for a in rest if a.startswith("out/")}
if os.environ.get("GH_DROP"):
    files.pop(os.environ["GH_DROP"], None)
found = sorted((r for r in releases if r["tag_name"] == tag), key=lambda r: r["draft"])
if verb == "create":
    assert "--draft" in rest and "--verify-tag" in rest, rest
    releases.append({"tag_name": tag, "draft": True, "assets": files})
elif not found:
    die("release not found")
elif verb == "upload":
    if "--clobber" not in rest and set(files) & set(found[0]["assets"]):
        die("asset under the same name already exists")
    found[0]["assets"].update(files)
elif verb == "view":
    jq({"assets": [{"name": n} for n in found[0]["assets"]]}, rest[rest.index("--jq") + 1])
elif verb == "edit":
    assert "--draft=false" in rest and "--verify-tag" in rest, rest
    found[0]["draft"] = False
else:
    die(f"unexpected call {args}")
state.write_text(json.dumps(releases))
'''


class ProviderReleaseTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.artifacts = {}  # name -> directory, as uploaded by the caller or a job
        for arch in ("x86_64", "arm64"):
            self.upload(f"{NAME}-linux-{arch}", {NAME: FAKE_PROVIDER.read_text()})
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(STUB_GH)
        (bin_dir / "gh").chmod(0o755)
        self.state, self.gh_log = self.root / "releases.json", self.root / "gh.log"
        self.state.write_text("[]")
        self.gh_log.touch()
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "GH_STATE": str(self.state), "GH_LOG": str(self.gh_log),
            "GITHUB_REPOSITORY": f"acme/{NAME}", "GITHUB_REF": f"refs/tags/{TAG}",
        }
        self.inputs = {"name": "", "version": "", "extra-artifact": "", "extra-files": "", "dry-run": False}

    def upload(self, name, files):
        """An artifact as a job downloads it: the executable bit is gone."""
        path = self.root / "artifacts" / name
        path.mkdir(parents=True)
        for file, content in files.items():
            (path / file).write_text(content)
            (path / file).chmod(0o644)
        self.artifacts[name] = path

    def releases(self):
        return json.loads(self.state.read_text())

    def step(self, name, cwd, values):
        """Run one step with its job's `env:`, and fail the run if it fails."""
        jobs = yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())["jobs"]
        job_env = next(j.get("env", {}) for j in jobs.values()
                       if any(s.get("name") == name for s in j["steps"]))
        env = {**self.env, **{k: render(v, values, {}) for k, v in job_env.items()}}
        result = run_step(WORKFLOW, name, cwd, values, {}, env)
        if result.rc:
            raise StepFailed(name, result.log)
        return result

    def release(self):
        """Run the jobs in order. Returns the assembled out/ directory."""
        values = {f"inputs.{k}": v for k, v in self.inputs.items()} | {"github.token": "stub"}
        plan = self.step(PLAN, self.root, values).outputs
        values |= {f"needs.plan.outputs.{k}": v for k, v in plan.items()}

        work = self.root / "publish"
        for arch in ("x86_64", "arm64"):
            job, values["matrix.arch"] = self.root / f"pack-{arch}", arch
            self.download(f"{plan['name']}-linux-{arch}", job / "staging" / "bin")
            self.step(PACK, job, values)
            if arch == "x86_64":
                self.step(SCHEMA, job, values)
            self.download_from(job / "out", work / "out")

        source = work / "source"
        (source / "config").mkdir(parents=True)
        (source / "config" / "conformance.yaml").write_text("a: 1\n")
        git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "x", "--no-verify"]):
            subprocess.run([*git, *command], check=True, capture_output=True)
        if self.inputs["extra-artifact"]:
            self.download(self.inputs["extra-artifact"], work / "extra")
        self.step(ASSEMBLE, work, values)
        if not self.inputs["dry-run"]:
            self.step(PUBLISH, work, values)
        return work / "out"

    def download(self, name, to):
        if name not in self.artifacts:  # as actions/download-artifact does
            raise StepFailed("download-artifact", f"Artifact not found for name: {name}")
        self.download_from(self.artifacts[name], to)

    @staticmethod
    def download_from(src, to):
        shutil.copytree(src, to, dirs_exist_ok=True)

    def assert_refused(self, step, message):
        """The run stops at `step` with `message`, having published nothing."""
        before = [r for r in self.releases() if not r["draft"]]
        with self.assertRaises(StepFailed) as caught:
            self.release()
        self.assertEqual(caught.exception.step, step, caught.exception.log)
        self.assertIn(message, caught.exception.log)
        self.assertEqual([r for r in self.releases() if not r["draft"]], before)

    # The release itself.

    def test_release_publishes_every_asset(self):
        out = self.release()
        [release] = self.releases()
        self.assertEqual((release["tag_name"], release["draft"]), (TAG, False))
        self.assertEqual(sorted(release["assets"]), ASSETS)

        sums = dict(reversed(line.split("  ")) for line in (out / "SHA256SUMS").read_text().splitlines())
        self.assertEqual(sorted(sums), sorted(TARBALLS + SCHEMA_FILES))
        for name, digest in sums.items():
            self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), digest)

        for arch in ("x86_64", "arm64"):
            with tarfile.open(out / f"{BASE}-linux-{arch}.tar.gz") as tar:
                [member] = tar.getmembers()
                self.assertEqual(member.name, f"bin/{NAME}")
                self.assertEqual(stat.S_IMODE(member.mode), 0o755)
        with tarfile.open(out / f"{BASE}-source.tar.gz") as tar:
            self.assertIn(f"{BASE}/config/conformance.yaml", tar.getnames())

        envelope = out / f"{BASE}-config-schema.json"
        self.assertEqual(json.loads((out / f"{BASE}-config-schema-manifest.json").read_text()), {
            "schema_version": 1, "repo": f"acme/{NAME}", "component": "provider-config-schema",
            "version": VERSION, "asset": envelope.name, "sha256": sums[envelope.name]})

    def test_assets_are_attached_while_the_release_is_a_draft(self):
        self.release()
        calls = [json.loads(line) for line in self.gh_log.read_text().splitlines()]
        verbs = [c[1] if c[0] == "release" else c[0] for c in calls]
        self.assertEqual(verbs, ["api", "create", "view", "edit"])

    def test_name_input_replaces_the_repository_name(self):
        self.env["GITHUB_REPOSITORY"] = "acme/drivers"
        self.inputs.update({"name": NAME, "version": VERSION, "dry-run": True})
        self.assertEqual(sorted(p.name for p in self.release().iterdir()), ASSETS)

    # The hardening check, on programs compiled here with every flag given, so
    # the result does not depend on this compiler's defaults.

    def hardening(self, *flags):
        """The errors the check prints for a program built with the hardened flags plus these."""
        binary = self.root / "job" / "staging" / "bin" / NAME
        binary.parent.mkdir(parents=True, exist_ok=True)
        source = self.root / "t.c"
        source.write_text("#include <stdio.h>\n#include <string.h>\n"
                          "int main(int argc, char **argv) {\n"
                          "  char b[16]; strcpy(b, argv[argc - 1]); return puts(b) < 0; }\n")
        subprocess.run(["cc", "-O2", "-fPIE", "-pie", "-fstack-protector-strong", "-U_FORTIFY_SOURCE",
                        "-D_FORTIFY_SOURCE=2", "-Wl,-z,relro", "-Wl,-z,now", "-Wl,-z,noexecstack",
                        *flags, "-o", str(binary), str(source)], check=True, capture_output=True)
        env = {"NAME": NAME, "ARCH": "x86_64"}
        result = run_step(WORKFLOW, HARDENING, self.root / "job", env=env)
        errors = [line for line in result.log.splitlines() if line.startswith("::error::")]
        self.assertEqual(result.rc, 1 if errors else 0, result.log)
        return errors

    def test_a_hardened_binary_passes(self):
        self.assertEqual(self.hardening(), [])

    def test_a_binary_without_one_property_is_refused_for_it_alone(self):
        for flag, missing in {
            "-no-pie": "position-independent executable",
            "-Wl,-z,norelro": "read-only relocations",
            "-Wl,-z,lazy": "immediate binding",
            "-Wl,-z,execstack": "non-executable stack",
            "-fno-stack-protector": "stack protector",
            "-U_FORTIFY_SOURCE": "fortified libc calls",
        }.items():
            with self.subTest(flag):
                [error] = self.hardening(flag)
                self.assertIn(f"the linux-x86_64 binary has no {missing}", error)

    def test_the_hardening_check_is_opt_in(self):
        doc = yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())
        # YAML 1.1 reads the `on` key as true.
        self.assertIs(doc[True]["workflow_call"]["inputs"]["check-hardening"]["default"], False)
        self.assertEqual(find_step(WORKFLOW, HARDENING)["if"], "inputs.check-hardening")

    # Dry run.

    def test_dry_run_off_a_tag_assembles_and_never_calls_gh(self):
        self.env["GITHUB_REF"] = "refs/pull/7/merge"
        self.inputs.update({"version": VERSION, "dry-run": True})
        self.assertEqual(sorted(p.name for p in self.release().iterdir()), ASSETS)
        self.assertEqual(self.gh_log.read_text(), "")

    def test_only_the_publish_step_gets_a_token_and_a_dry_run_skips_it(self):
        self.assertEqual(find_step(WORKFLOW, PUBLISH)["if"], "${{ !inputs.dry-run }}")
        text = (WORKFLOWS / WORKFLOW).read_text()
        self.assertEqual(text.count("github.token"), 1)
        self.assertNotIn("secrets.", text)

    def test_no_job_asks_for_a_permission(self):
        # A called workflow that asks for more than the caller grants does not
        # start, so contents: write here would break every read-only dry run.
        # None at all on the publish job: it takes the caller's grant.
        doc = yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())
        self.assertNotIn("permissions", doc)
        self.assertEqual({name: job.get("permissions") for name, job in doc["jobs"].items()},
                         {"plan": {}, "pack": {}, "publish": None})

    def test_scripts_interpolate_no_expression(self):
        doc = yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())
        for job in doc["jobs"].values():
            for step in job["steps"]:
                self.assertNotIn("${{", step.get("run", ""), step.get("name"))

    # Refusals before anything is packed.

    def test_dry_run_off_a_tag_needs_a_version(self):
        self.env["GITHUB_REF"] = "refs/heads/main"
        self.inputs["dry-run"] = True
        self.assert_refused(PLAN, "the version must be X.Y.Z")

    def test_release_off_the_version_tag_is_refused(self):
        self.inputs["version"] = VERSION
        for ref in ("refs/heads/main", "refs/tags/v1.2.4"):
            with self.subTest(ref=ref):
                self.env["GITHUB_REF"] = ref
                self.assert_refused(PLAN, "needs a run on tag v1.2.3")

    def test_prerelease_tag_is_refused(self):
        self.env["GITHUB_REF"] = "refs/tags/v1.2.3-rc1"
        self.assert_refused(PLAN, "the version must be X.Y.Z")

    def test_name_install_sh_cannot_use_is_refused(self):
        self.env["GITHUB_REPOSITORY"] = "acme/drivers"
        self.assert_refused(PLAN, "must be anolis-provider-<kind>")

    def test_extra_inputs_go_together(self):
        for given in ("extra-artifact", "extra-files"):
            with self.subTest(given=given):
                self.inputs.update({"extra-artifact": "", "extra-files": "", given: "x"})
                self.assert_refused(PLAN, "extra-artifact")

    # Refusals about the binaries.

    def test_any_text_around_the_version_is_accepted(self):
        # The executable profile asks for a string that contains X.Y.Z.
        self.inputs.update({"version": VERSION, "dry-run": True})
        for reported in (VERSION, f"v{VERSION}", f"{NAME} {VERSION}", f"{NAME} {VERSION} (built 2026)"):
            with self.subTest(reported=reported):
                for job in ("pack-x86_64", "pack-arm64", "publish"):
                    shutil.rmtree(self.root / job, ignore_errors=True)
                self.env["FAKE_VERSION"] = reported
                self.release()

    def test_wrong_version_is_refused(self):
        for reported in (f"{NAME} 1.2.4", "1.2.30", "11.2.3", f"{NAME} {VERSION}-dirty", NAME, ""):
            with self.subTest(reported=reported):
                shutil.rmtree(self.root / "pack-x86_64", ignore_errors=True)
                self.env["FAKE_VERSION"] = reported
                self.assert_refused(PACK, f"--version printed '{reported}'")

    def test_missing_architecture_is_refused(self):
        del self.artifacts[f"{NAME}-linux-arm64"]
        self.assert_refused("download-artifact", "linux-arm64")

    def test_artifact_without_the_binary_is_refused(self):
        (self.artifacts[f"{NAME}-linux-arm64"] / NAME).rename(
            self.artifacts[f"{NAME}-linux-arm64"] / "other-name")
        self.assert_refused(PACK, f"holds no file named {NAME}")

    def test_assemble_refuses_a_missing_asset(self):
        # needs: already stops a run whose pack job failed; this is the last check.
        values = {"inputs.extra-files": "", "needs.plan.outputs.name": NAME,
                  "needs.plan.outputs.version": VERSION}
        complete = self.release()
        for asset in TARBALLS[:2] + SCHEMA_FILES:
            with self.subTest(asset=asset):
                content = (complete / asset).read_bytes()
                (complete / asset).unlink()
                with self.assertRaises(StepFailed) as caught:
                    self.step(ASSEMBLE, complete.parent, values)
                self.assertIn(f"release asset missing: {asset}", caught.exception.log)
                (complete / asset).write_bytes(content)

    # Refusals about the schema.

    def refuse_schema(self, envelope, message):
        shutil.rmtree(self.root / "pack-x86_64", ignore_errors=True)
        self.env["FAKE_SCHEMA"] = envelope if isinstance(envelope, str) else json.dumps(envelope)
        self.assert_refused(SCHEMA, message)

    def test_missing_provider_version_is_refused(self):
        self.refuse_schema({k: v for k, v in ENVELOPE.items() if k != "provider_version"},
                           'provider_version is null, expected "1.2.3"')

    def test_wrong_provider_version_is_refused(self):
        self.refuse_schema(ENVELOPE | {"provider_version": "1.2.2"},
                           'provider_version is "1.2.2", expected "1.2.3"')

    def test_wrong_provider_is_refused(self):
        self.refuse_schema(ENVELOPE | {"provider": "fake"}, 'provider is "fake"')

    def test_reference_in_the_schema_is_refused(self):
        for key in ("$ref", "$dynamicRef", "$recursiveRef"):
            with self.subTest(key=key):
                schema = {"type": "object", "properties": {"a": {"anyOf": [{key: "#/$defs/a"}]}}}
                self.refuse_schema(ENVELOPE | {"schema": schema}, "contains a $ref")

    def test_ref_as_a_value_is_accepted(self):
        self.env["FAKE_SCHEMA"] = json.dumps(ENVELOPE | {"schema": {"description": "no $ref", "enum": ["$ref"]}})
        self.release()

    def test_invalid_envelope_is_refused(self):
        for version in (0, 1.5, "1", True, None):
            with self.subTest(config_schema_version=version):
                self.refuse_schema(ENVELOPE | {"config_schema_version": version}, "not an integer >= 1")
        self.refuse_schema(ENVELOPE | {"schema": "x"}, "schema is not an object")

    def test_missing_schema_is_refused(self):
        self.refuse_schema("", "not one JSON object")
        self.refuse_schema("not json", "not valid JSON")
        self.env["FAKE_SCHEMA_RC"] = "2"
        self.refuse_schema(ENVELOPE, "--config-schema failed")

    # Extra files.

    def test_extra_files_are_attached_and_only_those_named(self):
        self.upload("metrics", {"metrics.json": "{}", "tokei.txt": "x"})
        self.inputs.update({"extra-artifact": "metrics", "extra-files": "metrics.json"})
        self.release()
        self.assertEqual(sorted(self.releases()[0]["assets"]), sorted([*ASSETS, "metrics.json"]))

    def test_missing_extra_file_is_refused(self):
        self.upload("metrics", {"tokei.txt": "x"})
        self.inputs.update({"extra-artifact": "metrics", "extra-files": "metrics.json"})
        self.assert_refused(ASSEMBLE, "holds no file metrics.json")

    def test_extra_file_cannot_replace_an_asset(self):
        asset = f"{BASE}-linux-arm64.tar.gz"
        self.upload("extra", {asset: "x"})
        self.inputs.update({"extra-artifact": "extra", "extra-files": asset})
        self.assert_refused(ASSEMBLE, "has the name of a release asset")

    # Re-runs.

    def test_published_release_is_never_changed(self):
        # The second case: a published release and a leftover draft for one tag.
        published = {"tag_name": TAG, "draft": False, "assets": {"old": "x"}}
        for others in ([], [{"tag_name": TAG, "draft": True, "assets": {}}]):
            with self.subTest(others=others):
                shutil.rmtree(self.root / "publish", ignore_errors=True)
                self.state.write_text(json.dumps([*others, published]))
                self.gh_log.write_text("")
                self.assert_refused(PUBLISH, "already published")
                self.assertEqual(self.releases(), [*others, published])
                self.assertEqual(len(self.gh_log.read_text().splitlines()), 1)

    def test_existing_draft_is_finished(self):
        other = {"tag_name": "v1.2.2", "draft": False, "assets": {}}
        self.state.write_text(json.dumps([
            {"tag_name": TAG, "draft": True, "assets": {"SHA256SUMS": "stale"}}, other]))
        out = self.release()
        [draft, untouched] = self.releases()
        self.assertFalse(draft["draft"])
        self.assertEqual(sorted(draft["assets"]), ASSETS)
        self.assertEqual(draft["assets"]["SHA256SUMS"], (out / "SHA256SUMS").read_text())
        self.assertEqual(untouched, other)

    def test_draft_with_an_asset_not_built_is_refused(self):
        self.state.write_text(json.dumps([{"tag_name": TAG, "draft": True, "assets": {"manifest.json": "x"}}]))
        self.assert_refused(PUBLISH, "> manifest.json")

    def test_two_drafts_for_the_tag_are_refused(self):
        self.state.write_text(json.dumps([{"tag_name": TAG, "draft": True, "assets": {}}] * 2))
        self.assert_refused(PUBLISH, "more than one draft")

    def test_incomplete_upload_stays_a_draft(self):
        self.env["GH_DROP"] = f"{BASE}-linux-arm64.tar.gz"
        self.assert_refused(PUBLISH, f"< {BASE}-linux-arm64.tar.gz")
        self.assertTrue(self.releases()[0]["draft"])

    def test_failed_lookup_does_not_read_as_no_release(self):
        self.env["GH_FAIL"] = "api --paginate"
        self.assert_refused(PUBLISH, "HTTP 502")
        self.assertEqual(self.releases(), [])


class StepFailed(Exception):
    def __init__(self, step, log):
        super().__init__(f"{step}: {log}")
        self.step, self.log = step, log


if __name__ == "__main__":
    unittest.main()
