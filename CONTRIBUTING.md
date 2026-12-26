# Contributing to anolishq

This guide applies to every repository in the anolishq organization that has no
`CONTRIBUTING.md` of its own. A repository with its own guide carries the same
external-contribution policy, and its guide covers setup, style and checks.

## External contributions

We welcome contributions from people using the project or genuinely interested
in becoming involved.

Before implementing changes, prospective contributors should engage through an
issue or discussion, explain the problem or proposed improvement, and coordinate
with maintainers.

Open issues are not automatically invitations to submit implementations.
Unsolicited pull requests from accounts without prior project involvement or
maintainer coordination may be closed without review.

Automated contribution farming, mass-submitted PRs, and superficial changes
intended primarily to build contribution history are not accepted. AI-assisted
contributions are welcome when contributors understand, validate, and take
responsibility for their work.

## Deprecation and breaking changes

This rule applies to every repository in the organization, including those with
their own `CONTRIBUTING.md`. anolis-protocol is the exception: it is at 1.x and
providers outside the organization build on it, so its own
`docs/versioning.md` governs it. The decision behind the rule is
[anolishq/.github#205](https://github.com/anolishq/.github/issues/205).

### The rule

1. **Break by default.** Rename or remove in one release, with no alias. The
   changelog entry starts with **Breaking** and says what to change. While a
   repository is at 0.x, that is a minor release.
2. **Keep the old name only where a clean break is unsafe:** across parts that
   are installed separately and so can be at different versions. Today that
   means:
   - the anolis runtime's HTTP API, as the workbench uses it;
   - the provider protocol, which anolis-protocol's own policy covers;
   - data on disk (rule 4).

   Project config files are not on that list: they travel with their project
   and are checked at load. A rename there breaks cleanly, provided loading
   fails with a message that names the new key.
3. **Where an old name is kept, keep it for one minor release** and mark every
   place that has to go:

   ```text
   DEPRECATED(remove-in: 0.21.0): read `label` instead of `experiment_label`
   ```

   Schemas and OpenAPI files also set `deprecated: true`. The shared
   `version-sync` check fails once a marker's version is reached. To quote the
   marker in a checked repository's docs, write `DEPRECATED(remove-in: X.Y.Z)`:
   the check skips that placeholder, and a real version there would expire.
   This repository is not checked, so the example above can show one.
4. **Never remove the reader for stored records until they can be migrated.**
   Either the same release ships a one-shot migrate command, or the reader
   stays. Its marker's `remove-in` is no earlier than the release that ships
   the migration.

Replacing a build, test or CI path follows rule 1: switch over in one change,
and keep the old path only where rule 2 applies.

### Stages

The policy belongs to a stage, so that it tightens on purpose. The stage is set
per repository.

| Stage | Policy | Ends when |
| --- | --- | --- |
| 0.x, one operator | the rule above | someone outside the organization runs a machine or builds on an API |
| Others depend on it | keep old names by default, for a stated window, and warn at run time | the repository reaches 1.0 |
| 1.0 and later | removal only in a major release | |

From 1.0, anything still kept stays until the next major release, so settle old
names before a repository reaches 1.0.
