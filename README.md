# anolishq/.github

Shared reusable workflows, composite actions and configuration for the
anolishq repositories.

## Versioning

Pin a shared workflow or action to a commit SHA, with the tag it tracks as a
comment:

```yaml
uses: anolishq/.github/.github/workflows/docs-check.yml@<sha> # v2
```

Renovate reads the comment and re-pins the SHA when that tag moves. Do not pin
to `@<sha> # main`: Renovate would then re-pin on every commit to `main` and
open PRs across the org.

The tags:

| Tag | Kind | Used for |
| --- | --- | --- |
| `v2` | Moving | Most workflows and actions |
| `v2.N` | Annotated, immutable | A specific release; `setup-vcpkg` is pinned `# v2.5` |
| `clang-tidy-diff` | Moving | `clang-tidy-diff.yml` |
| `setup-clang-tools` | Moving | The `setup-clang-tools` action |

The shared Renovate preset,
[`anolishq/renovate-config`](https://github.com/anolishq/renovate-config/blob/main/default.json),
holds third-party GitHub Actions for 3 days but applies no hold to
`anolishq/.github`. Non-major updates to it, including SHA re-pins, automerge
once CI passes. A major update, such as `v2` to `v3`, opens a PR for review.

### Cutting a release

For a backward-compatible change, tag the new `main` commit as the next
`v2.N` and move `v2` to it:

```bash
git tag -a v2.<N> -m "v2.<N>" <sha>
git push origin v2.<N>
git tag -f v2 <sha>
git push -f origin v2
```

A tag ruleset blocks deleting or moving any `v*.*` tag, so check the
SHA before pushing `v2.N`; see [Branch protection](#branch-protection).

For a breaking change, cut `v3` and migrate the consumers.

## Reusable workflows

In the examples, `<sha>` is the commit the tag points at.

### docs-check.yml

Checks a repo's documentation. The repos with published docs that call it
(anolis, anolis-protocol, the providers, anolis-workbench and fluxgraph) run it
from their `ci.yml` as a `docs` job listed in the `needs` of the `ok`
aggregator, so a failure blocks the merge. For example, in
[`anolis`](https://github.com/anolishq/anolis/blob/main/.github/workflows/ci.yml):

```yaml
jobs:
  docs:
    name: Docs
    uses: anolishq/.github/.github/workflows/docs-check.yml@<sha> # v2

  ok:
    name: ok
    if: always()
    needs:
      - docs
      # ...the repo's other jobs
    runs-on: ubuntu-latest
    steps:
      - uses: anolishq/.github/.github/actions/require-needs-passed@<sha> # v2
        with:
          results: ${{ join(needs.*.result, ' ') }}
```

`require-needs-passed` passes only if every needed job ended as `success` or
`skipped`. Do not write this as a check for `failure` or `cancelled`: GitHub can
report a job that never ran as `abandoned`, and that check passes it
(anolishq/.github#168). List every job in `needs`: the action sees only direct
needs, so a job skipped because an unlisted job failed would pass. A repo may
gate the `docs` job on a path filter, and a skipped job does not fail `ok`.

Its jobs:

| Job | What it checks |
| --- | --- |
| Markdown Lint | markdownlint-cli2 over `markdownlint-globs` |
| VitePress Build | The docs build with VitePress, which catches Vue template parse errors |
| Link Check | lychee `--offline` over `docs/**/*.md` and `*.md`: local links only |
| Snippet Validation | YAML and JSON blocks against JSON Schemas; opt-in, see below |

Inputs:

| Input | Default | Description |
| --- | --- | --- |
| `docs-path` | `docs` | Docs directory copied into the VitePress build |
| `markdownlint-globs` | `docs/**/*.md`, `README.md`, `CONTRIBUTING.md` | Files to lint |
| `skip-vitepress` | `false` | Skip the VitePress build |
| `skip-link-check` | `false` | Skip the local link check |

#### Snippet validation

The job runs `scripts/validate_doc_snippets.py` at the commit the caller pins.
It does nothing unless the repo has a `doc-schemas.json` at its root, which
names each schema by a local `path` or a `url`, with an optional JSON
`pointer` to the schema inside the file:

```json
{
  "schemas": {
    "runtime-config": { "path": "schemas/runtime/runtime-config.schema.json" },
    "sim-config": { "url": "https://example.com/sim-config-schema.json", "pointer": "/schema" }
  }
}
```

It checks the published docs: `README.md` and `docs/**/*.md`, minus the names
in `docs/.indexignore`. Once a repo opts in, every `yaml`, `yml` or `json`
fenced block in them needs a `validate` comment as the nearest non-blank line
above it. A block without one fails. The forms:

```text
<!-- validate: runtime-config -->                              a complete document
<!-- validate: runtime-config fragment -->                     the schema's root `required` is dropped
<!-- validate: runtime-config pointer=/properties/providers --> validate against a subschema
<!-- validate: none -->                                        not a config example
```

A block's top-level keys must also be declared in the schema's `properties`,
even where the schema allows other keys. The runtime's loader only warns on an
unknown key, so a misspelled key would otherwise pass.

The script exits 1 when a block fails or has no annotation, and 2 on bad input:
an unknown schema name, an unreadable schema or a malformed annotation.

Renovate moves a schema `url` of the form
`https://raw.githubusercontent.com/anolishq/<repo>/v<x.y.z>/...` to that
repo's latest release.

### version-sync.yml

Fails when the version strings a repo keeps in several files disagree. It runs
`scripts/assert_version_sync.py`, at the commit the caller pins, against the
repo's `version-locations.txt`.

```yaml
jobs:
  version-sync:
    uses: anolishq/.github/.github/workflows/version-sync.yml@<sha> # v2
```

Inputs:

| Input | Default | Description |
| --- | --- | --- |
| `python-version` | `3.12` | Python used to run the script |
| `working-directory` | `.` | Directory holding `version-locations.txt`. Only `.` works: the script path `_github/scripts/...` resolves from this directory too |

`version-locations.txt` has one `path:regex` line per location. Blank lines
and lines starting with `#` are skipped. The line splits at its first `:`, so
the path cannot contain one and the regex can. The regex's first capture group
is the version:

```text
# version-locations.txt
CMakeLists.txt:project\(.* VERSION ([0-9]+\.[0-9]+\.[0-9]+)
vcpkg.json:"name": "<package>",\n\s+"version": "([0-9]+\.[0-9]+\.[0-9]+)"
```

The `vcpkg.json` regex starts at the package's own `name` because a bare
`"version": "..."` also matches an entry in `overrides`, which pins a
dependency's version.

Every match of every line is checked, with `re.MULTILINE`, so a file may hold
the version several times or be listed twice.

A line that starts with `group|` is checked against the other lines of that
group instead of the repo's own version. Use it for a doc that mirrors a
dependency pin:

```text
protocol|CMakeLists.txt: GIT_TAG v([0-9.]+)
protocol|docs/providers.md: protocol v([0-9.]+)
```

Once the versions agree, the script reads every file `git ls-files` lists and
checks its deprecation markers, the ones the deprecation rule in
[CONTRIBUTING.md](CONTRIBUTING.md#deprecation-and-breaking-changes) asks for:

```text
DEPRECATED(remove-in: 0.21.0): read `label` instead of `experiment_label`
```

A marker whose `remove-in` version is at or below the repo's own version (its
ungrouped lines) has expired, so the change that bumps the version is the one
that removes the code it marks. The literal `X.Y.Z` is a placeholder for docs
and is skipped. A near miss, such as another case, a space before the
parenthesis or `remove_in`, is reported as malformed rather than ignored. A
repo with only grouped lines has no version of its own, and its markers are
not checked.

A file copied unchanged from another repo can carry that repo's markers, which
follow its versions. Name the file in a `# vendored:` comment in
`version-locations.txt`, and its markers are not checked:

```text
# vendored: contracts/runtime-http.openapi.v0.yaml
```

The script exits 1 when any group's versions differ or a marker has expired,
and 2 on bad input: no `version-locations.txt`, a malformed or empty one, a
tracked file missing, a regex with no match, a `# vendored:` file that is not
tracked, a malformed marker, markers in a repo whose own version is not
`MAJOR.MINOR.PATCH`, or `git ls-files` failing.

### metrics.yml

Collects repository metrics with tokei, cloc and tree, and uploads them as a
`metrics-<repo>-<run number>` artifact kept for 90 days. The job summary shows
the tokei table.

```yaml
# .github/workflows/metrics.yml
name: Metrics
on:
  push:
    branches: [main]
  workflow_dispatch:
permissions:
  contents: read
jobs:
  collect:
    uses: anolishq/.github/.github/workflows/metrics.yml@<sha> # v2
```

`exclude-dirs` takes comma-separated directories to skip. A release workflow
passes `tag: ${{ github.ref_name }}`, which is written to `metrics.json` (the
short SHA by default); the `metrics-json-path` output gives that file's path.

### provider-release.yml

Packages and publishes a device provider's release, in the layout `install.sh`
and the workbench read (anolis,
[What a provider release must provide](https://github.com/anolishq/anolis/blob/main/docs/deploy/install-sh.md#what-a-provider-release-must-provide)).
It packages only: the caller builds, tests and runs conformance, then uploads
the binary for each architecture as an artifact.

The caller's artifacts are named `<name>-linux-x86_64` and
`<name>-linux-arm64`, each holding the binary at its root in a file named
`<name>`. Both are required. The workflow then:

1. Runs each binary on a native runner, and fails unless the version in what
   `--version` prints is the one being released.
2. Writes the `--config-schema` envelope. It fails unless the envelope is
   valid, `provider` and `provider_version` match the release, and the schema
   has no `$ref`, `$dynamicRef` or `$recursiveRef`: the workbench refuses to
   import anything else.
3. Creates a draft release with every asset attached, and publishes it only
   once they are all there, so an install never sees half a release.

```yaml
# .github/workflows/release.yml
name: Release
on:
  push:
    tags: ["v*"]
permissions:
  contents: read
jobs:
  build:
    strategy:
      matrix:
        include:
          - { arch: x86_64, runner: ubuntu-24.04 }
          - { arch: arm64, runner: ubuntu-24.04-arm }
    runs-on: ${{ matrix.runner }}
    steps:
      - uses: actions/checkout@<sha> # v7
      # ...build, test and run conformance...
      - uses: actions/upload-artifact@<sha> # v7
        with:
          name: anolis-provider-<kind>-linux-${{ matrix.arch }}
          path: build/anolis-provider-<kind> # this one file
          if-no-files-found: error

  release:
    needs: build
    permissions:
      contents: write # to create the release
    uses: anolishq/.github/.github/workflows/provider-release.yml@<sha> # v3
```

The assets:

| Asset | Contents |
| --- | --- |
| `<name>-<version>-linux-<arch>.tar.gz` | `bin/<name>` at the root, one per architecture |
| `<name>-<version>-source.tar.gz` | `git archive` of the tag, which the compatibility matrix reads `config/` from |
| `<name>-<version>-config-schema.json` | The `--config-schema` envelope |
| `<name>-<version>-config-schema-manifest.json` | The envelope's sha256 |
| `SHA256SUMS` | Every tarball and both schema files |

Inputs:

| Input | Default | Description |
| --- | --- | --- |
| `name` | The repository name | Provider name, `anolis-provider-<kind>` |
| `version` | The tag's version | `X.Y.Z`, without the `v`. Needed only for a dry run off a tag |
| `extra-artifact` | empty | Artifact of the same run that holds more files to attach |
| `extra-files` | empty | Space-separated names of the files in it to attach |
| `check-hardening` | `false` | Fail when a binary lacks the hardening listed below |
| `dry-run` | `false` | Do everything except create the release |

Set `check-hardening: true` for a provider compiled from C or C++, in the dry run
too, so a pull request fails before a tag does. Each binary must then be a
position-independent executable with read-only relocations, immediate binding, a
non-executable stack, the stack protector and fortified libc calls. GCC on the
Ubuntu runners adds all of these by default. Leave it off for a provider frozen
by PyInstaller: its executable is PyInstaller's prebuilt launcher, which is not
position-independent.

**The calling job must grant `contents: write`**, and nothing else. The
workflow asks for no permission itself, because GitHub does not start a called
workflow that asks for more than its caller grants, and a dry run needs only
`contents: read`. Only the publishing job receives the grant; the jobs that run
the binaries get a token with no permissions.

To attach `metrics.json`, run [metrics.yml](#metricsyml) in the same workflow,
add its job to `needs`, and name its artifact:

```yaml
    with:
      extra-artifact: metrics-${{ github.event.repository.name }}-${{ github.run_number }}
      extra-files: metrics.json
```

A published release is never changed: a run for a tag that has one fails. If a
run fails after creating the draft, re-run it and it finishes that draft. It
does not publish a draft that holds a file it did not build.

To try it in CI, where there is no tag, pass the version the build reports. The
assets go to a `provider-release` artifact instead of a release:

```yaml
  release-dry-run:
    needs: build
    permissions:
      contents: read
    uses: anolishq/.github/.github/workflows/provider-release.yml@<sha> # v3
    with:
      version: "1.2.3"
      dry-run: true
```

### The vcpkg binary cache

From v3, `setup-vcpkg` keeps vcpkg's built packages in the org's Cloudflare R2
bucket (`vars.VCPKG_R2_BUCKET`), through vcpkg's `x-aws` provider and the AWS
CLI on the runner images. Each package is one archive named by vcpkg's ABI
hash, which covers the triplet, compiler, port version, features and
dependencies, so a changed package misses on its own and everything else still
restores. There is no cache key to keep in sync and no per-repository limit.

The hash also covers the version of the CMake vcpkg runs. `setup-vcpkg`
exports `VCPKG_FORCE_DOWNLOADED_BINARIES=1`, so vcpkg runs the CMake its
baseline pins rather than the runner image's, and an image update that bumps
CMake leaves the cache valid (#198). A change to the compiler still misses.

What a run does with the bucket depends on its event:

| Run | Mode | Token |
| --- | --- | --- |
| `push` or `workflow_dispatch` on the default branch, `schedule` | `readwrite` | write |
| A pull request from a branch in the repo, any other branch or event | `read` | read |
| A fork pull request (no secrets) | none: builds without the remote cache | none |

A job also keeps its own packages between builds within the job. Packages go
up in one PUT each, not a multipart upload, since a multipart upload failed
intermittently against R2 (#175), and vcpkg reports a failed upload only as a
warning. A composite action can't read secrets, so the caller passes them:

```yaml
- uses: anolishq/.github/.github/actions/setup-vcpkg@<sha> # v3
  with:
    r2-endpoint: ${{ vars.VCPKG_R2_ENDPOINT }}
    r2-bucket: ${{ vars.VCPKG_R2_BUCKET }}
    r2-read-access-key-id: ${{ secrets.VCPKG_R2_READ_ACCESS_KEY_ID }}
    r2-read-secret-access-key: ${{ secrets.VCPKG_R2_READ_SECRET_ACCESS_KEY }}
    r2-write-access-key-id: ${{ secrets.VCPKG_R2_WRITE_ACCESS_KEY_ID }}
    r2-write-secret-access-key: ${{ secrets.VCPKG_R2_WRITE_SECRET_ACCESS_KEY }}
```

The `binary-cache-mode` output says which mode the run got. v3 ignores the
`triplet` and `cache-write` inputs, with a warning, for one release.

#### In the reusable workflows

`valgrind-leak.yml`, `fuzz.yml`, `clang-tidy-diff.yml` and
`dependency-scan.yml` use `setup-vcpkg` v3 too. A called workflow sees only the
secrets its caller passes, so the caller adds `secrets: inherit`:

```yaml
jobs:
  valgrind:
    uses: anolishq/.github/.github/workflows/valgrind-leak.yml@<sha> # v3
    secrets: inherit
    with:
      build-preset: ci-linux-release
```

Without it the job builds without the remote cache. Their `cache-write`
input, and `triplet` in all but `dependency-scan.yml`, are ignored and stay
accepted so callers that pass them keep working.

### valgrind-leak.yml

Builds a target with vcpkg and a CMake preset, then runs a command under
`valgrind --leak-check=full`. Only "definitely lost" counts as a leak.
"Possibly lost" and "still reachable" are reported and ignored.

The job is advisory by default: it succeeds and puts the leak summary in the
job summary and a `valgrind-log-<preset>` artifact. Set `enforce: true` to fail
on a definite leak.

With `enforce: true` the job also fails when valgrind wrote no leak summary,
because then nothing was checked: the `run` command was not found or not
executable, or valgrind was killed before the target finished. A target
stopped by a `duration` signal valgrind can catch, such as the default `INT`
or `TERM`, still gets a leak summary. `signal: KILL` kills valgrind itself, so
it writes no leak summary and fails under `enforce`. Without `enforce` the job
summary flags a missing leak summary and the job still passes.

```yaml
jobs:
  leak-check:
    uses: anolishq/.github/.github/workflows/valgrind-leak.yml@<sha> # v2
    with:
      build-preset: ci-linux-release
      build-target: anolis-runtime      # optional; faster than the whole preset
      run: "build/ci-linux-release/core/anolis-runtime --check-config test.yaml"
      # duration: "30s"                 # long-running binaries: send SIGINT after this
      # suppressions: valgrind.supp     # the default; applied when present
      # enforce: true
```

Other inputs: `triplet` (ignored), `signal` (default
`INT`), `manifest-dir` (default `.`). Pass `secrets: inherit` for the binary
cache; see [The vcpkg binary cache](#the-vcpkg-binary-cache).

vcpkg, gRPC, protobuf and abseil produce known false positives, so each repo
checks in its own `valgrind.supp`. Valgrind runs with `--gen-suppressions=all`,
so the log artifact holds suppression blocks ready to paste.

### fuzz.yml

Builds a repo's [libFuzzer](https://llvm.org/docs/LibFuzzer.html) targets with
Clang (`-fsanitize=fuzzer,address`) and runs each for a bounded time against its checked-in corpus. It is a
short regression run, not a soak: keep `max-total-time` small. Advisory by
default; crashes appear in the job summary and a `fuzz-crashes` artifact, and
`enforce: true` fails the job on a crash.

A repo needs:

- `templates/AddFuzzTarget.cmake`, copied into the repo (for example
  `cmake/AddFuzzTarget.cmake`) and included behind `option(ENABLE_FUZZING ...)`.
  Declare targets with `anolis_add_fuzz_target(NAME ... SOURCES ... LINK ...)`.
  A harness defines only `LLVMFuzzerTestOneInput`; libFuzzer provides `main()`.
- A CMake preset that uses Clang and sets `ENABLE_FUZZING=ON`.

```yaml
jobs:
  fuzz:
    uses: anolishq/.github/.github/workflows/fuzz.yml@<sha> # v2
    with:
      build-preset: ci-fuzz
      fuzz-binaries: "build/ci-fuzz/fuzz/fuzz_config build/ci-fuzz/fuzz/fuzz_frame"
      corpus-root: fuzz/corpus      # one subdirectory per binary name
      max-total-time: "60"          # seconds per target
      # enforce: true
```

Other inputs: `triplet` (ignored), `manifest-dir` (default
`.`). Pass `secrets: inherit` for the binary cache; see
[The vcpkg binary cache](#the-vcpkg-binary-cache).

### clang-tidy-diff.yml

Runs the pinned clang-tidy 18.1.8, with the repo's `.clang-tidy`, over only
the lines a pull request or a push changes. Findings appear as annotations
(inline on a PR's diff) and in the job summary. The job configures and builds
the preset first, because clang-tidy needs `compile_commands.json` and any
generated headers.

It is advisory by default. With `blocking: true` a finding on a changed line
fails the job; list it in the repo's `ok` aggregator so that blocks the merge.
In either mode the job fails when a PR or push changes C/C++ sources and
clang-tidy could not check them: no `compile_commands.json`, one with no
entries, a crash, or a clang-tidy that cannot start.

Which lines it lints depends on the event:

- `pull_request`: the PR's changes against its base branch.
- `push`: the pushed commits, `github.event.before...HEAD`. A push with no
  previous commit that creates a new branch is diffed against the default
  branch. The first push of the default branch itself has nothing to diff
  against: the job passes and the summary says that nothing was linted.
- `schedule` and `workflow_dispatch`: nothing. The job passes and the summary
  says that nothing was linted.
- Any other event, such as `merge_group`: the job fails, since it does not
  know which lines changed.

The job fails when it cannot compute that diff, for example when the commit
before a push is not in the checkout's history. A caller whose CI uses
`concurrency` with `cancel-in-progress` can cancel a push run on `main` when a
newer push lands; the newer run lints only its own commits, so the cancelled
commit's lines are linted by its PR run but not on `main`.

Callers pin it to the `clang-tidy-diff` tag:

```yaml
jobs:
  clang-tidy:
    permissions:
      contents: read
    uses: anolishq/.github/.github/workflows/clang-tidy-diff.yml@<sha> # clang-tidy-diff
    with:
      configure-preset: ci-linux-tidy
      triplet: x64-linux          # the repo's CI triplet
      apt-packages: graphviz      # build deps vcpkg does not provide
      blocking: true
```

Inputs:

| Input | Default | Description |
| --- | --- | --- |
| `configure-preset` | (required) | CMake configure preset; must export `compile_commands.json` to `build/<preset>` |
| `build-preset` | `configure-preset` | Build preset run before linting, to generate headers |
| `triplet` | `x64-linux-static` | Ignored since setup-vcpkg v3; accepted so callers that pass it keep working |
| `paths` | `*.c *.cc *.cpp *.cxx *.h *.hh *.hpp *.hxx` | Space-separated git pathspecs to lint |
| `blocking` | `false` | Fail the job on a finding on a changed line |
| `apt-packages` | empty | Space-separated apt packages installed before configuring |

What a caller must get right:

- **The configure preset keeps the default `binaryDir`, `build/<presetName>`,
  and sets `CMAKE_EXPORT_COMPILE_COMMANDS=ON`.** The job reads the database
  from `build/<configure-preset>`. A repo whose main preset overrides
  `binaryDir` adds a tidy preset that keeps it, with every optional component
  enabled so all sources are in the database.
- `triplet` matches the repo's CI triplet. Otherwise the job misses the warm
  vcpkg cache, builds the dependencies from source, and can hit its timeout
  (`timeout-minutes`, 30 by default). A cold cache does the same after a
  runner image update, until a writer on the new image saves; a caller whose
  dependencies take longer than that to build passes a larger
  `timeout-minutes`.
- A changed header borrows the compile command of the translation unit
  clang-tidy judges closest by name and path. If that unit lacks the header's
  include root, such as a generated `*.pb.cc`, the header's includes fail with
  `clang-diagnostic-error: file not found`. A `.cpp` beside the header or with
  the same name avoids this. Check a directory of headers with no `.cpp`
  locally before relying on the gate:

  ```bash
  cmake --preset <preset>
  cmake --build --preset <preset>   # generated headers, if any
  clang-tidy -p build/<preset> path/to/new_dir/header.hpp
  ```

### dependency-scan.yml

Scans a repo's vcpkg dependency set for known CVEs. Call it on a schedule.
Findings never fail the build; they go to the job summary and a
`cve-report-<triplet>` artifact. A failed vcpkg install, a failed tool install
or the 90-minute timeout still fails the job.

```yaml
# .github/workflows/dependency-scan.yml
name: Dependency Scan
on:
  schedule:
    - cron: "0 7 * * 1" # Mondays 07:00 UTC
  workflow_dispatch:
permissions:
  contents: read
jobs:
  scan:
    uses: anolishq/.github/.github/workflows/dependency-scan.yml@<sha> # v2
    with:
      triplet: x64-linux-static   # x64-linux for repos on the built-in triplet
      # features: "tests;json;yaml;server"   # only if deps are feature-gated
```

Other inputs: `overlay-triplets` (default `triplets`, used when the directory
exists), `manifest-dir` (default `.`), `cve-bin-tool-ref`. It needs no secrets
of its own; pass `secrets: inherit` for the binary cache (see
[The vcpkg binary cache](#the-vcpkg-binary-cache)).

vcpkg's SBOMs carry no CPE or purl, so generic SBOM scanners cannot match
them. The workflow installs the dependency set with vcpkg, reads each port's
version from its `vcpkg.spdx.json`, and maps the port to an NVD vendor and
product through a table in the workflow. Add an entry there when a repo gains
a dependency. It then runs
[`cve-bin-tool`](https://github.com/ossf/cve-bin-tool) twice: a version lookup
of the mapped ports, and a binary scan of the installed tree, which catches
linked libraries such as openssl and zlib. NVD data comes from the keyless
cveb.in mirror.

**An empty result is not a clean result when the NVD data did not load.** The
summary prints how many CVEs the database loaded, and marks coverage
INCOMPLETE when it is under 100,000.

Both cve-bin-tool runs write a JSON and an HTML report even when they find
nothing, so the artifact holds a record of a clean scan too. A summary section
with no report says why: the version lookup was skipped because no dependency
is mapped to an NVD product, or cve-bin-tool failed (with its exit status), or
the scan step did not finish (skipped, timed out or cancelled). A report that
is not valid JSON, or is valid JSON but neither a list nor an object whose
`report` is a list, is flagged as unreadable, not read as clean. Each run's
result is recorded as soon as it is known, so a timeout during the binary scan
still shows the version lookup's result. When no run reported the database
size, the summary says the size is unknown and marks coverage INCOMPLETE.

Each finding row gives product, version, CVE, severity and score, with the
version vcpkg resolved. Confirm the CVE applies, then fix it by moving the
vcpkg baseline or port version.

## External link check

`external-links.yml` checks the external links in `docs/**/*.md` and
`README.md` on the default branch of each repo in its `REPOS` list, with the
settings in [`lychee.toml`](lychee.toml). Add a public repo to `REPOS` when it
gains published docs. Code blocks are not checked. It runs on Sundays at 06:00
UTC and on demand.

It gates nothing. A run with broken links opens or updates one issue in this
repo, "Broken external links in published docs", and a clean run closes it. A
PR that changes the workflow or `lychee.toml` runs the check and only
reports.

## Shared configuration

### .markdownlint.json

docs-check fetches this file, at the commit the caller pins, when the caller
has no markdownlint config of its own: `.markdownlint.jsonc`, `.json`,
`.yaml`, `.yml`, `.cjs` or `.mjs`, or a `.markdownlint-cli2.*` file. A failed
download fails the job.

It enables every rule except line length (MD013). Inline HTML (MD033) is
flagged; a repo that needs it disables MD033 in its own config.

### Templates

C++ formatting and lint config for the device providers. The formatting and
the clang-tidy check set match the anolis runtime; the runtime also promotes
every clang-tidy finding to an error (`WarningsAsErrors: "*"`), which the
template does not. Copy each into the repo root:

| Template | Copy to | Purpose |
| --- | --- | --- |
| `templates/clang-format` | `.clang-format` | Google base, 120 columns, 4-space indent |
| `templates/clang-tidy` | `.clang-tidy` | bugprone, performance, analyzer and diagnostic checks; readability off. Set `HeaderFilterRegex` to the repo's source roots |
| `templates/editorconfig` | `.editorconfig` | Editor defaults that match `.clang-format` |
| `templates/provider.justfile` | `justfile` | `setup`, `fmt`, `fmt-check`, `lint`, `check`, `test`. Set `preset` to the repo's main CMake preset |
| `templates/AGENTS.md` | `AGENTS.md` | Per-repo notes for coding agents |

### Pinned clang tools

clang-format output differs between builds: Debian's `clang-format-18` is
18.1.8, Ubuntu noble's is 18.1.3, and they format differently. So the org runs
one build everywhere: static LLVM 18.1.8 binaries from
[`muttleyxd/clang-tools-static-binaries`](https://github.com/muttleyxd/clang-tools-static-binaries),
tag `master-796e77c`, verified by SHA-512. Do not install clang-format from
apt, pip or pre-commit.

- In CI, the
  [`setup-clang-tools`](.github/actions/setup-clang-tools/action.yml) action
  installs `clang-format` on `PATH`, on Linux x86-64 runners only. With
  `tidy: "true"` it also installs `clang-tidy`, its builtin headers,
  `run-clang-tidy` and `clang-tidy-diff`. Pin it to the `setup-clang-tools`
  tag.
- On a dev box, install the same binaries with the same SHA-512s.
- A repo's `justfile` calls `clang-format` and `clang-tidy` from `PATH`. To
  change the version, update the action and reformat the tree in one change.

## Branch protection

`scripts/apply-branch-protection.sh` applies the same settings to every repo
in its `REPOS` list:

- Classic protection on `main`: one required status check, `ok` (the
  aggregator job in the repo's `ci.yml`), branches up to date before merge,
  admins included, PRs required with no approvals, no force-pushes or
  deletions.
- A ruleset, `protect-version-tags`, that blocks deleting or moving
  tags matching `refs/tags/v*.*` or `refs/tags/*-*.*.*` (anolis-projects'
  `<project>-X.Y.Z` releases). The moving tags (`v1`, `v2`) have no dot, so
  the release flow can still move them.
- `allow_auto_merge` and `delete_branch_on_merge` set to `true`. Renovate's
  automerge needs the first. Without the second, a Renovate branch whose name
  recurs, such as `renovate/lock-file-maintenance`, survives its merge and
  Renovate stops updating it.
- For the repos in `MERGE_QUEUE_REPOS` (anolis), a ruleset,
  `main-merge-queue`, that sends merges to `main` through a merge queue
  (squash, one queued PR building and merging at a time), and
  classic protection without "up to date before merge": the queue tests each
  change against the latest `main` itself. Such a repo's CI must run on
  `merge_group` and report `ok` there, or queued PRs never merge.

```bash
./scripts/apply-branch-protection.sh --dry-run  # list what it would protect
./scripts/apply-branch-protection.sh            # apply, or heal drift
```

It needs `gh` with admin rights on the org's repos. It reports each repo as
OK, SKIPPED (archived) or FAILED, exits non-zero only on a failure, and lists
public, non-archived org repos that are not enrolled. Add a repo to `REPOS`
only once its CI has an `ok` job that runs on pull requests; otherwise no PR
in it can merge.

### Self-healing

`.github/workflows/branch-protection-heal.yml` runs the script on Wednesdays
at 06:00 UTC and on demand. The default `GITHUB_TOKEN` cannot write branch
protection or rulesets on other repos, so the workflow needs an admin token:

1. Create a fine-grained PAT with Administration: read and write on all
   anolishq repos, or a classic PAT with the `repo` scope.
2. Store it in this repo as the secret `BRANCH_PROTECTION_PAT`.

Without the secret the workflow fails at its "Verify admin PAT is present"
step, before touching any repo, with an error naming it.
