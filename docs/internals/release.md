# Release and promotion (ADR-020)

How a merge becomes a published release.
The short rules are in [`CLAUDE.md`](../../CLAUDE.md); keep both in step with the code.

Releases are automatic; never bump a version or push a tag by hand. Three shared reusable workflows, all pinned by SHA, chain:
- **`promote.yml` → `version` job:** after CI passes on a develop push, it rolls `CHANGELOG.md`'s `[Unreleased]` into a dated `## [X.Y.Z]` section through a `chore(release): roll changelog into X.Y.Z` PR from `chore/roll-changelog` (workflow-owned; don't push to it).
- **`promote.yml` → `promote` job:** runs only when nothing is left to roll, and opens or refreshes the develop → main promotion PR.
- **`release.yml`:** on a push to `main`, the shared release job tags the changelog's top section `vX.Y.Z` and creates the GitHub Release; `build` → artifact upload → `pypi-publish` are chained to it with `needs:`. A `GITHUB_TOKEN` tag starts no other workflow, so don't split publishing into an `on: push: tags` workflow. PyPI Trusted Publishing is bound to the file name `release.yml` + environment `pypi`. On the promotion PR the tag job is a dry run and `build` + smoke test run on the merge commit. These are the only pre-tag gate, because the tag exists before the release build runs. They are *not* required checks on `main` (the ruleset requires none), so a red one doesn't block the merge.

**The version source is the changelog:** `pyproject.toml` has `dynamic = ["version"]` and `[tool.hatch.version]` reads the first `## [X.Y.Z]` heading. Don't reintroduce a static `version`, since it would drift from the tag (`tests/test_packaging.py` guards this). Consequences:
- Every promotion is a release, so a change meant to ship needs a changelog entry, even CI-only (`### Infrastructure`). Dependency updates are the exception: `version` writes their `### Dependencies` entries itself, except for commits that only touch `.github/` or `uv.lock`, which start no release.
- `uv.lock` records the root version as dynamic, so a release no longer touches it.

Opening a roll-up or promotion PR is not approval. Merging is the maintainer's call, the promotion as a merge commit, never a squash.
