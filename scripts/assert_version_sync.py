#!/usr/bin/env python3
"""
assert_version_sync.py: Checks that the version strings listed in version-locations.txt agree.

Each line is `path: regex`, where the regex's first group captures a version.
Every match of every line is checked, so a file may be listed more than once
and may hold the version several times.

A line may start with `group|` to check it against the other lines of that
group instead of the repo's own version, e.g. a doc that mirrors a dependency
pin from CMakeLists.txt:

    protocol|CMakeLists.txt: GIT_TAG v([0-9.]+)
    protocol|docs/providers.md: protocol v([0-9.]+)

Once the versions agree, every tracked file is searched for deprecation
markers (anolishq/.github CONTRIBUTING.md, "Deprecation and breaking changes"):

    DEPRECATED(remove-in: 0.21.0): read `label` instead

A marker whose remove-in version is at or below the repo's version has
expired: the code it marks has to go in the change that reaches that version.
The literal `X.Y.Z` is a placeholder for documentation and is skipped. A near
miss (other case, a space before the parenthesis, `remove_in`) counts as
malformed, so a misspelt marker is not silently ignored.

A `# vendored: path` line names a file copied unchanged from another repo. Its
markers follow that repo's versions, so they are not checked here. It is a
comment, so that whatever else reads version-locations.txt skips it:

    # vendored: contracts/runtime-http.openapi.v0.yaml

Exit codes: 0 all agree and no marker has expired, 1 mismatch or an expired
marker, 2 bad input (malformed line, missing file, an invalid regex or one
with no capture group, a regex with no match, a vendored file that is not
tracked, a malformed marker, markers in a repo whose version is not
MAJOR.MINOR.PATCH, or git ls-files failing).
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()
LOCATIONS_FILE = ROOT / "version-locations.txt"
DEFAULT_GROUP = "version"
GROUP_PREFIX = re.compile(r"^([A-Za-z0-9_-]+)\|")

VENDORED = re.compile(r"^# *vendored:(.*)$")

entries = []  # (group, path, regex)
vendored = set()  # files whose deprecation markers belong to another repo

try:
    with open(LOCATIONS_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if m := VENDORED.match(line):
                vendored.add(m.group(1).strip())
            if not line or line.startswith("#"):
                continue
            group = DEFAULT_GROUP
            m = GROUP_PREFIX.match(line)
            if m:
                group, line = m.group(1), line[m.end():]
            if ':' not in line:
                print(f"Malformed line in version-locations.txt: {line}", file=sys.stderr)
                sys.exit(2)
            path, regex = line.split(':', 1)
            regex = regex.strip()
            try:
                if re.compile(regex).groups < 1:
                    print(f"Regex has no capture group for the version: {regex}", file=sys.stderr)
                    sys.exit(2)
            except re.error as exc:
                print(f"Invalid regex in version-locations.txt: {regex}: {exc}", file=sys.stderr)
                sys.exit(2)
            entries.append((group, path.strip(), regex))
except FileNotFoundError:
    print(f"version-locations.txt not found in {ROOT}", file=sys.stderr)
    sys.exit(2)

if not entries:
    print("No versions found. Check version-locations.txt.", file=sys.stderr)
    sys.exit(2)

groups = {}  # group -> list of (path, regex, version)

for group, relpath, regex in entries:
    fpath = ROOT / relpath
    if not fpath.exists():
        print(f"Error: tracked file not found: {relpath}", file=sys.stderr)
        sys.exit(2)
    content = fpath.read_text(encoding="utf-8")
    found = [m.group(1) for m in re.finditer(regex, content, re.MULTILINE)]
    if not found:
        print(f"Error: Could not find version in {relpath} using regex: {regex}", file=sys.stderr)
        sys.exit(2)
    groups.setdefault(group, []).extend((relpath, regex, v) for v in found)

failed = False
for group, found in groups.items():
    unique = {v for _, _, v in found}
    label = "Version" if group == DEFAULT_GROUP else f"Group '{group}'"
    if len(unique) > 1:
        failed = True
        print(f"{label} mismatch detected:", file=sys.stderr)
        for path, regex, ver in found:
            print(f"  {path} ({regex}): {ver}", file=sys.stderr)
    else:
        print(f"{label}: all {len(found)} string(s) match {unique.pop()}")

if failed:
    sys.exit(1)

# Deprecation markers, checked against the repo's own version.
# Anything that looks like a marker, so a misspelt one is reported, not skipped.
MARKER_START = re.compile(r"\bdeprecated\s*\(\s*remove[-_]in\b", re.IGNORECASE)
MARKER = re.compile(r"DEPRECATED\(remove-in:[ \t]*([^)\s]*)[ \t]*\)")
SEMVER = re.compile(r"^([0-9]+)\.([0-9]+)\.([0-9]+)$")
PLACEHOLDER = "X.Y.Z"

own = {v for _, _, v in groups.get(DEFAULT_GROUP, [])}
if not own:
    print("Deprecation markers: not checked, version-locations.txt has no ungrouped line for the repo's version")
    sys.exit(0)
own_version = own.pop()
own_parsed = SEMVER.match(own_version)
own_tuple = tuple(int(x) for x in own_parsed.groups()) if own_parsed else None

try:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
except subprocess.CalledProcessError as exc:
    detail = exc.stderr.decode("utf-8", "replace").strip()
    print(f"Error: git ls-files failed: {detail or exc}", file=sys.stderr)
    sys.exit(2)
except OSError as exc:
    print(f"Error: cannot run git ls-files: {exc}", file=sys.stderr)
    sys.exit(2)

tracked = set(filter(None, listed.decode("utf-8", "surrogateescape").split("\0")))
for rel in sorted(vendored - tracked):
    print(f"Error: vendored file not tracked: {rel or '(no path)'}", file=sys.stderr)
if vendored - tracked:
    sys.exit(2)

expired, malformed, unversioned, live = [], [], [], 0
for rel in sorted(tracked - vendored):
    fpath = ROOT / rel
    if not fpath.is_file():
        continue
    try:
        text = fpath.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        continue  # binary or unreadable: no markers to read
    if not MARKER_START.search(text):
        continue
    # read_text() already turned CRLF and CR into \n. Split on \n only, not
    # splitlines(), which also breaks at form feeds, so numbers match an editor's.
    for lineno, line in enumerate(text.split("\n"), 1):
        starts = [m.start() for m in MARKER_START.finditer(line)]
        if not starts:
            continue
        good = {m.start(): m.group(1) for m in MARKER.finditer(line)}
        for pos in starts:
            value = good.get(pos)
            if value == PLACEHOLDER:
                continue
            parsed = SEMVER.match(value) if value is not None else None
            if not parsed:
                malformed.append(f"  {rel}:{lineno}: {line.strip()}")
                continue
            live += 1
            if own_tuple is None:
                unversioned.append(f"  {rel}:{lineno}: {line.strip()}")
            elif tuple(int(x) for x in parsed.groups()) <= own_tuple:
                expired.append(f"  {rel}:{lineno}: remove-in {value}, repo is at {own_version}")

if expired:
    print("Expired deprecation marker: remove the code it marks, or move remove-in later on purpose:", file=sys.stderr)
    print("\n".join(expired), file=sys.stderr)
if malformed:
    print("Malformed deprecation marker (want DEPRECATED(remove-in: MAJOR.MINOR.PATCH), or X.Y.Z when quoting the rule):", file=sys.stderr)
    print("\n".join(malformed), file=sys.stderr)
if unversioned:
    print(f"Error: the repo's version {own_version} is not MAJOR.MINOR.PATCH, so these markers cannot be compared:", file=sys.stderr)
    print("\n".join(unversioned), file=sys.stderr)
if malformed or unversioned:
    sys.exit(2)
if expired:
    sys.exit(1)
skipped = f"; {len(vendored)} vendored file(s) not read" if vendored else ""
print(f"Deprecation markers: {live} live, none expired at {own_version}{skipped}")
sys.exit(0)
