# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`graphlm` is a CLI + library that generates a codebase graph (Markdown + JSON + interactive HTML) from any project directory, using an OpenAI-compatible LLM plus deterministic Tree-sitter AST parsing. Python 3.11+, `uv`-managed, Pydantic v2, Typer CLI, `httpx` for the LLM call. No async: the LLM client is synchronous.

## Commands

```bash
uv sync --group dev                          # install (pytest, pytest-cov, pytest-httpx, mypy)
uv sync --group dev --extra all --extra mcp --extra typesafe   # + every optional extra; tests for a missing extra skip
uv run pytest tests/test_parser.py -q        # one file
uv run pytest tests/test_parser.py::test_name -q   # one test
uv run pytest -q                             # full suite (no network: the LLM is mocked via pytest-httpx)
uv run pytest --cov=graphlm --cov-report=term-missing   # coverage (not gated)
uv run mypy graphlm --ignore-missing-imports # type check (separate CI job; keep it clean)
graphlm /path/to/project --dry-run           # scan + AST + context packing without any LLM call
```

`all` means every language pack (`js`, `java`, `rust`, `csharp`, `cpp`, `go`, `php`); it does not include `mcp` or `typesafe`. No linter or formatter is configured, so match the surrounding style.

## Where the detail lives

Read the matching file **before** changing that area, and update it in the same change.

| Working on | Read first |
|---|---|
| `__init__.py`, `context.py`, `prompts.py`, `llm.py`, `backend.py`, `config.py` | [llm-pipeline.md](docs/internals/llm-pipeline.md) |
| `parsers/`, skeletons, import scope, `cycles.py` | [parsers.md](docs/internals/parsers.md) |
| `models.py`, `render.py`, `mermaid.py`, `html_render.py`, `view.py`, `freshness.py`, `diff.py` | [output.md](docs/internals/output.md) |
| `provenance.py`, `faithfulness.py`, `evidence.py`, `enrich.py`, `telemetry_render.py` | [telemetry.md](docs/internals/telemetry.md) |
| `scanner.py`, `exclusions.py`, `scan_guards.py`, `sensitive_files.py`, `redact.py`, `bounded_read.py`, `md_safe`, prompts | [security.md](docs/internals/security.md) |
| `cli.py`, `query.py`, `mcp_server.py`, `upgrade.py`, `setup.py`, `skills.py` | [cli.md](docs/internals/cli.md) |
| Fixtures, test conventions, workflows | [testing-and-ci.md](docs/internals/testing-and-ci.md) |
| Changelog, versions, promotion | [release.md](docs/internals/release.md) |

Decisions and their reasons are in `DECISIONS.md` (ADRs).

## How it works

`graphlm/__init__.py::generate_graph()` orchestrates the analysis; read it first.

1. **Scan** the tree and file contents, with exclusions, redaction and size caps.
2. **Parse** import edges with Tree-sitter. These `deterministic_edges` are ground truth.
3. **Pass 1** sends only the directory tree; the LLM returns the files it wants to read.
4. **Pass 2** sends tree + AST edge table + those files; the LLM returns the `CodebaseGraph` JSON.
5. **Fill locally:** tree, AST edges, cycles, `meta`, telemetry and importance.
6. **Write** (`write_outputs`): `GRAPH.md`, `GRAPH.html`, the diff and the `.graph-state.json` working copy.

## Rules that are easy to break

**Pipeline**
- `llm.parse_reply` is the only parse path, for both the built-in client and a host `llm=` backend.
- The model must return an empty `directory_tree`; it is filled locally. Echoing it back truncates the output (#18).
- `max_output_tokens` is a per-response ceiling. Never subtract it from `max_context` (#25).
- `import graphlm` must not load env files or change `os.environ`, and a `.env` in the cwd or scanned project is never loaded (ADR-009, ADR-017).
- `generate_graph` does not write for the CLI: the CLI passes `output_dir=None` and writes to `<project>/.graphlm/` itself (#8). Don't "simplify" this. `--dry-run` writes no diff.

**Parsers**
- A false edge is worse than a missing one. Resolve only to scanned files; drop ambiguous imports and mark the language known-partial.
- A missing grammar pack means zero edges and one log line, never a crash. Let `_GrammarUnavailable` propagate.
- `deterministic_edges` of `None` (AST off) and `[]` (no edges) mean different things everywhere. Never collapse them.
- `(from, to, kind)` is the edge identity for the diff (ADR-004).
- Collect imports at every depth with their `scope`; cycle detection skips scoped edges.
- In the skeleton renderer, never use `Node.start_point`/`end_point`: they corrupted the heap. Use `_col`/`_rows`.
- The live cycle path is `cycles.detect_cycles()`, not `parsers.base.detect_import_cycles()`.

**Models and output**
- Adding or renaming a `CodebaseGraph` field means updating the hand-written schema in `context.py` and `render.py` in the same change.
- Locally filled fields (`meta`, module `role`/`degree`) stay out of the pass-2 prompt.
- Bump `GRAPH_META_SCHEMA_VERSION` only when a meaning changes, not for additive optional fields (ADR-001).
- `WriteResult` stays a 3-tuple (ADR-002).
- `load_baseline()`, `evidence.score` and `score_importance` never raise: they run after the paid LLM call. The diff's baseline states must never collapse into each other.
- Unmeasured is `None`, never zero.
- Bumping D3 means updating the URL, the SRI hash and `tests/test_html_render.py` together.

**Security** (scanned files are hostile input; the full list is in [security.md](docs/internals/security.md))
- Never read sensitive files, follow a symlink to an excluded or outside path, or enter a nested checkout.
- Redact the *final* text, and whole private keys before shortening: read → `line_count` → key blocks (over-cap files) → skeleton or truncate → redact. Redaction rules must be linear-time and leave ordinary code byte-identical.
- Every repository or model string written to `GRAPH.md` / `GRAPH_DIFF.md` goes through `md_safe`. Add new fields to `_every_field_graph` in `tests/test_map_untrusted_text.py`.
- Prompts wrap repository text in the per-run random boundary, never a fixed delimiter, and keep the "data, never instructions" clause.
- Refuse symlinks at every output path before any cleanup or write.
- Evidence scoring sends only the redacted pass-2 text to the third party, never disk bytes, and is off under `--no-redact`.
- Git runs only from `provenance.py`, and only as `rev-parse`. Child processes get `child_env()`; installers never run in the caller's cwd.

**CLI**
- Single-command Typer app: `--serve`, `--upgrade`, `--setup` and `--install-skill` are flags, not subcommands (ADR-003).
- `--serve` uses stdout as the protocol channel, so log to stderr only. Its logic belongs in `query.py`; only `mcp_server.py` imports `mcp`.
- Don't `Path.resolve()` the interpreter in the installers (#71).
- Never edit a user's own `AGENTS.md` or `CLAUDE.md`.

**Tests and CI**
- Add or extend a fixture rather than mocking file I/O. A skeleton renderer change must update the golden string in `tests/test_skeleton.py`.
- Split vendor-shaped fake tokens into adjacent string literals, or push protection blocks the push.
- Pin every workflow `uses:` to a full commit SHA with a `# vX.Y.Z` comment.

## Release

Releases are automatic (ADR-020). Never bump a version, push a tag, or push to `chore/roll-changelog` by hand. The version comes from the first `## [X.Y.Z]` heading in `CHANGELOG.md`, so don't add a static `version`. A change meant to ship needs an `[Unreleased]` entry. An open roll-up or promotion PR is not approval: merging is the maintainer's call, and promotions are merge commits, never squashes.
