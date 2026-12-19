# RefShell progress

## Phase 0 · 13 December 2026

**Complete on the local Windows test matrix.** Hosted CI is pending.
The project is paused before Phase 1 pending the owner's instruction.

### Scope and files

Reviewed the 16-page product document including all 28 embedded images,
START_HERE.md, AGENTS.md and IMPLEMENTATION_PLAN.md. The workspace was empty.
Initialized Git on main and copied AGENTS.md and IMPLEMENTATION_PLAN.md unchanged.

- [x] Added setuptools packaging in pyproject.toml, development pins in
  constraints-dev.txt, MANIFEST.in, .gitignore and a provisional MIT LICENSE.
- [x] Added the package under src/refshell with both CLI entry points, a
  Typer root callback, diagnostics service, injectable UTC clock, console
  output and validated per-user TOML settings.
- [x] Added tests under tests/, setup instructions in README.md and
  docs/development.md, and six CI jobs in .github/workflows/ci.yml.
- [x] Verified the CLI outside the repository using editable and wheel installs.
- [x] Checked help, version, diagnostics, JSON success and failure responses,
  isolated homes, missing dependencies, secret suppression, timeouts, Windows
  launcher selection and local versus remote Docker endpoints.

### Local evidence

Windows x86-64, CPython 3.12.7 and 3.13.14, Git 2.48.1.windows.1 and uv 0.11.31.
Python 3.13 was installed under the ignored .cache directory with no registry
or PATH changes. The isolated environments are .venv and .venv313 for development
and .venv-wheel and .venv313-wheel for the core wheel.

| Command or check | Observed result | Exit |
| --- | --- | --- |
| `uv pip compile pyproject.toml --extra dev --universal` with output options | Resolved 30 packages. See constraints-dev.txt for exact pins. | 0 |
| `uv pip install -c constraints-dev.txt -b constraints-dev.txt -e '.[dev]'` | Editable install succeeded on both versions. Also reinstalled editable core from an external working directory on 3.12. | 0 |
| `ref --help` and `python -m refshell --help` | Identical usage and doctor command listing. | 0 |
| `ref --version` and `python -m refshell --version` | `0.1.0.dev0` | 0 |
| `ref doctor` | Found Git, Docker CLI, VS Code and Node. Local Docker endpoint unavailable. Optional Python packages missing. | 0 |
| `ref --json doctor` | Parsed schema version 1 and checks. | 0 |
| `python -m refshell --json nope` | Expected `invalid_arguments` JSON response. | 2 |
| Invalid settings via test fixture | Expected `config_error`, with sensitive values omitted. | 7 |
| `python -m pytest -q --cov=refshell --cov-report=term-missing` | 26 passed on each interpreter. 93% line coverage on each, 192 statements and 13 missed. | 0 |
| `ruff check .` | All checks passed on both. | 0 |
| `ruff format --check .` | 11 files already formatted on both. | 0 |
| `mypy src/refshell` | Success, no issues found in 7 source files on both. | 0 |
| `python -m build --no-isolation` | Built refshell-0.1.0.dev0.tar.gz and refshell-0.1.0.dev0-py3-none-any.whl under dist/ on 3.12. | 0 |
| `uv --offline pip install` with wheel and constraints from outside the repository | Installed 16 packages in each fresh wheel environment. | 0 |
| `uv pip check` | All installed packages are compatible in all four environments. | 0 |
| `python -I tests/smoke_install.py` | All four installs passed. Each starts both entry points in a temporary directory with an isolated home, no external tools on PATH and no AI or tracking extras. | 0 |
| Archive inspection using zipfile and tarfile | Inspected both manifests. Final wheel code, metadata and license matched both tested installations byte for byte. | 0 |

### Decisions and limits

- A first Windows smoke test found an extensionless Docker launcher ahead
  of docker.exe. Lookup now explicitly prefers the executable on Windows.
  A regression test covers this case.
- Diagnostics only check Docker CLI context metadata and local endpoint
  presence. No engine request, container operation or remote probe is performed.
  The observed daemon state is unknown. No AI service was called.
- Configuration and diagnostics are read-only. Help works with invalid settings.
  Debug mode includes exception classes without echoing arbitrary arguments.
- Optional extras resolved together with development constraints using
  `uv pip compile --all-extras --universal` (exit 0). The resolver selected
  LangGraph 1.3.3, OpenAI 2.54.0 and Watchdog 6.0.0. Runtime testing of these
  integrations belongs to their implementation phases.
- All hosted GitHub Actions jobs are pending, including macOS and Linux.
  No publication, account setup or release claim. Confirm license and name
  availability before publication.

**Phase 0 handoff** — Phase 1 covers persistent resource references, SQLite,
local files, directories, executables and URLs. No Phase 1 code was added.

## Phase 1 · 13 December 2026

**Complete on the local Windows matrix.** RefShell 0.1.0.dev1 adds persistent
references. Work stopped before Phase 2 for owner review.

### Scope and files

- [x] Added the reference grammar, typed resource models and service under
  `src/refshell/core/`. Updated settings, CLI and console output. Both entry
  points support `pin`, `list`, `show`, `inspect`, `forget`, `ls`, `open` and `run`.
- [x] Added the SQLite store and two packaged migrations. The store keeps
  UUIDs, aliases, counters and ordered collection membership. Foreign keys,
  WAL, a five-second busy timeout and explicit transactions protect writes.
- [x] Added filesystem, URL and launcher adapters. Local identity and
  executable permissions are checked on use. URL pins stay offline.
- [x] Added storage, reference and child-process tests, extended
  `tests/smoke_install.py` and updated packaging, README and developer docs.
  See the [command guide](commands.md) for examples and exit codes.

### Verification

Windows x86-64, CPython 3.12.7 and 3.13.14, SQLite 3.45.3 on Python 3.12,
and the existing development constraints. Tests use temporary or explicitly
isolated data roots.

| Command or check | Observed result | Exit |
| --- | --- | --- |
| Phase 0 baseline using `python -m pytest -q` | 26 passed before changes | 0 |
| `python -m pytest -q -W error --cov=refshell --cov-report=term-missing` | 85 passed on each Python version. 93% coverage, 784 statements, 57 missed on 3.12 and 54 on 3.13. | 0 |
| `ruff check .` and `ruff format --check .` | All checks passed. 22 files already formatted. | 0 |
| `mypy src/refshell` | No issues found in 15 source files on both interpreters | 0 |
| Simultaneous writes | Eight simultaneous connections allocated unique numbers. Two independent CLI processes sharing a fresh home received @1 and @2. SQLite integrity returned ok, with zero foreign-key failures. | 0 |
| Migration and alias tests | Failed upgrade rolled back. Alias collisions, replacement and number retirement preserved unrelated bindings. | 0 |
| CLI tests | Invalid grammar and stale identities failed as expected. Indexed expansion, spaces, Unicode, literal shell metacharacters, child exit propagation, timeout and output caps passed. | 0 |
| `python -m build --no-isolation` | Built `dist/refshell-0.1.0.dev1-py3-none-any.whl` and `dist/refshell-0.1.0.dev1.tar.gz`. Both contain the two migrations. | 0 |
| `python -I tests/smoke_install.py` | Both editable environments and initial wheel environments passed the help, diagnostics, cross-directory persistence and expansion checks. | 0 |
| Final wheel checks from temporary directories | Fresh offline core installs on both interpreters passed dependency checks. Installed code and SQL matched the final wheel. Separate CLI processes pinned, retrieved, listed and ran against a saved member. | 0 |

The first command test exposed an option parsing issue with `ls`. Its path is
now positional. A deprecated Windows path check was replaced on Python 3.13.
Setuptools initially warned about migration discovery. Adding an explicit
package and SQL package data removed the warning on rebuild.

### Decisions and limitations

- The app creates a private store directory with mode 0700. The Windows
  fixture ACL showed owner rights, SYSTEM and administrators. The database
  contains full URLs and paths and is unencrypted. No command output is persisted.
- `ls` uses a 1000-entry bound and excludes links. `run` defaults to 60 seconds
  and retains up to 256 KiB per stream. It runs explicit user commands with
  user privileges and stops the direct child on timeout. Descendants may survive.
  Reused file IDs and changes after validation remain possible.
- Editor and browser tests used fake launches. No actual UI, live npm project,
  Docker container or external service was operated. Hosted CI, macOS and Linux
  runs are pending. No publication.

**Phase 1 handoff** — Phase 2 extends collections with selection and grouping and
adds tags, notes, custom metadata and search.

## Phase 2 · 13 December 2026

**Complete on the local Windows matrix.** Version 0.1.0.dev2 supports stored
selections, groups, tags, notes and custom metadata. Paused before Phase 3.

### Implemented and checked

- [x] Updated `cli.py`, `console.py` and `core/references.py`. Added
  `core/organization.py`, `core/selectors.py` and `core/metadata.py`.
  Selection supports type, case-insensitive name patterns and capability.
  Saved selections and groups keep ordered resource UUIDs. A group union
  keeps the first occurrence of each member. Indices remain stable after
  directory changes or source alias replacement.
- [x] Updated `core/models.py`, `core/storage.py` and added migration
  `003_metadata.sql` with tags, annotations, enrichments and lookup
  indexes. Enrichment processing remains scheduled for Phase 5.
- [x] Tags, notes and custom text fields persist by resource ID. Named,
  numbered and indexed references share the data. Repeated tags preserve
  the first spelling. Tag queries update as labels change and can span
  different resource types. Tests confirmed unchanged file contents,
  modification time and identity.
- [x] Inspected groups return every member, with partial results for stale
  targets. Mixed unsupported opens fail before launch. Bulk tag and untag
  operations require an explicit interactive confirmation, recheck targets
  and roll back the whole change on a failed write.
- [x] Updated the README, command guide, development notes, package version
  and test suite. Added `tests/test_organization.py`, extended storage and
  installation tests, and shared the JSON CLI fixture in `tests/conftest.py`.

### Verification

Windows x86-64, CPython 3.12.7 and 3.13.14. Local tests used isolated homes,
temporary files and synthetic URLs. Dependency constraints are unchanged.

| Check | Observed result | Exit |
| --- | --- | --- |
| Phase 1 baseline, `python -m pytest -q -W error` | 85 passed on 3.12 before edits | 0 |
| `python -m pytest -q -W error --cov=refshell --cov-report=term-missing` | 142 passed on each interpreter with 94% line coverage on each | 0 |
| `ruff check .` and `ruff format --check .` | All checks passed, 26 files already formatted | 0 |
| `mypy src/refshell` | No issues in 18 source files on both versions | 0 |
| Schema upgrade using the Phase 1 wheel and Phase 2 CLI | Migrated schema 2 to 3. Kept the resource UUID, collection index, file bytes and next alias number. SQLite integrity and foreign keys passed. | 0 |
| `python -m build --no-isolation` | Built the 0.1.0.dev2 wheel and source archive. Inspected both and verified all three SQL migrations. | 0 |
| Offline fresh wheel installs and `uv pip check` | 16 compatible packages on each interpreter | 0 |
| `python -I tests/smoke_install.py` | Fresh wheels passed on both versions. Separate processes and working directories verified alias access, live tag changes, group stability, notes and custom fields. | 0 |

### Decisions and limits

- Selection works on known individual resources. It does not discover new
  OS resources. A tag query is live. Saving its members creates a fixed
  snapshot. The maximum selection size is 1000. Open and run remain
  single-target operations.
- Ordinary annotation commands act on one UUID, including a collection's
  own UUID. Only `tag` and `untag` accept `--members`. JSON and noninteractive
  bulk changes fail closed. Tests simulated approval and refusal without
  opening an editor, browser or external service.
- Annotations are unencrypted local data. Reserved fields and common secret
  key names are rejected. Value limits and key filtering cannot detect
  all secrets. See [the command guide](commands.md) for the exact limits.
- Hosted CI, Linux and macOS runs remain pending. No publication or live
  Docker, editor, cloud or AI integration was performed.

**Phase 2 handoff** — Phase 3 covers Docker, Git and process adapters and
command capture. It has not been started.

## Phase 3 · 13 December 2026

**Status** — Implemented in 0.2.0.dev0 and tested on Windows. Live
Docker verification remains pending.

### Acceptance checklist

- [x] Added `adapters/docker.py` for local contexts, full container and image
  identities, published ports, bounded logs and confirmed restarts. Tests
  simulate missing tools, denied access, remote and changed contexts, engine
  changes, ambiguous names, restart, recreation and partial group failure.
- [x] Added `adapters/git.py` for worktree status and fixed commit references.
  Real temporary repositories covered spaces, Unicode renames, HEAD changes,
  invalid options, non-commit objects and refusal of configured filters.
- [x] Added `adapters/process.py` and pinned psutil in the dependency
  constraints. Inspected the test runner's own PID. Simulated PID reuse,
  denied and missing processes, TCP and UDP observations and partial access.
- [x] Extended the CLI, console, launcher and reference services. Added
  `core/operations.py`, `core/privacy.py` and migration `004_executions.sql`.
  Explicit capture keeps bounded streams, timestamps, duration, working
  directory and child exit code. Tests cover failures, timeouts, masking,
  truncation, alias conflicts and output retrieval from another directory.
- [x] Extended selection, grouping, metadata protection and inspection.
  Capturing a supported Docker listing assigns numbers to verified objects.
  The command result and its row links are saved atomically.
- [x] Updated README, command and development guides. Added Git, Docker,
  process and capture tests, an opt-in Docker integration script and
  extended storage and installed CLI checks.

### Verification

Windows x86-64, CPython 3.12.7 and 3.13.14, Git 2.48.1 and psutil 7.2.2.
Tests used temporary homes, isolated databases and fixture resources.

| Check | Observed result | Exit |
| --- | --- | --- |
| Phase 2 baseline, `python -m pytest -q -W error` | 142 passed on 3.12 | 0 |
| `python -m pytest -q -W error --maxfail=2 --cov=refshell --cov-report=term-missing` | 165 passed with 93% line coverage on each interpreter | 0 |
| `ruff check .` and `ruff format --check .` | All checks passed, 36 files already formatted | 0 |
| `mypy src/refshell` | No issues in 23 source files on both interpreters | 0 |
| Phase 2 to Phase 3 wheel upgrade | Migrated schema 3 to 4, retained tags, UUID, collection index, file contents and alias counter. Verified capture, SQLite integrity and foreign keys. | 0 |
| `python -m build --no-isolation` | Built the wheel and source archive. Checked all four migrations and compared wheel Python and SQL files against source. | 0 |
| Offline clean installs and `uv pip check` | 17 compatible packages on both versions | 0 |
| `python -I tests/smoke_install.py` | Passed on both installed wheels using both CLI entry points and a restricted PATH without Docker or Git. | 0 |

The full suite caught a directory timestamp mismatch when creating a
database inside a pinned folder. RefShell now reads the directory metadata
after saving the reference. An installed CLI check exposed Windows line
endings displayed as question marks. A regression test now checks the
display and original JSON output. A runtime interruption caused concurrent
package checks to time out. Sequential reruns passed with unchanged limits.

### Decisions and limits

- Captured output is unencrypted and may contain secrets despite masking.
  No argument list is persisted. Forgetting an alias does not erase output.
  A timeout stops the direct child only. A timed-out Docker listing discards
  unverified data and saves a failure result. See [the guide](commands.md).
- Docker integration commands require a local endpoint. Restart previews
  fixed IDs, requires a terminal and positive confirmation, and revalidates
  each target. An acknowledgement cannot establish application readiness.
  A failed group operation can leave earlier members restarted.
- The Docker CLI was present but no local engine pipe was available.
  The optional disposable-engine check was not run. No user containers
  were touched. Linux, macOS and hosted CI remain unverified. Nothing
  was published.

**Phase 3 handoff** — Phase 4 covers RESOLVE and editor integration. It has
not been started.

## Phase 4 · 13 December 2026

**Status** — Implemented in 0.2.0.dev1. Verified on Windows with focused
checks and a simulated editor.

### Changes and acceptance

- [x] Capture streams complete stdout and stderr lines separately in human
  mode, cleans terminal escape sequences and masks common secrets. JSON
  stays a single response. Capture storage stays bounded.
- [x] Added `core/locations.py` and the `file_location` resource. Generic
  diagnostics, Python and pytest tracebacks, and Node or Jest frames resolve
  against the captured directory. The existing SQLite locator and collection
  tables store the file identity and coordinates without a schema change.
- [x] Updated the CLI, console, reference service, configuration, selectors
  and editor launcher. Added `resolve`, `open --line` with optional column,
  and `capture --open-errors`. Locations use absolute paths and VS Code
  goto arguments. Revalidation and failures are per location.
- [x] Added the deliberately failing three-file example under
  `examples/resolve_demo`, updated the README and command and development
  guides, added `tests/test_locations.py` and updated capture tests.
- [x] Confirmed canonical deduplication, path formats, changed working
  directory, missing files, invalid locations, unsupported output, scope
  approval, the open limit, child status and success without editor calls.

### Focused verification

Windows x86-64, CPython 3.12.7. Both local editable environments
(3.12.7 and 3.13.14) report 0.2.0.dev1.

| Check | Result | Exit |
| --- | --- | --- |
| `python -m pytest -q tests/test_locations.py` | 5 passed, including a real failing Python process and exact mocked editor arguments | 0 |
| `python -m pytest -q tests/test_capture.py tests/test_run.py tests/test_references.py -k "capture or bounded_streams or editor or open or stale"` | 13 passed, 45 deselected | 0 |
| Ruff formatting and lint on changed source, examples and tests | Passed after sorting imports | 0 |
| `mypy src/refshell` | No issues in 24 source files | 0 |

### Decisions and limits

The captured directory is the default scope. Including external files
and exceeding the configured open limit (20 by default) require interactive
approval. Missing and ambiguous locations are reported. RefShell does not
infer source maps. The editor summary records requests, not visible windows.
The real VS Code UI, other operating systems, full test matrix and package
build were outside this focused check.

**Phase 4 handoff** — Phase 5 covers FOLLOW and ENRICH. It has not been started.

## Phase 5 · 13 December 2026

**Status** — FOLLOW and ENRICH implemented in 0.3.0.dev0. Focused
Windows checks passed. External integration coverage is limited to fixtures.

### Acceptance checklist

- [x] Added `core/relations.py`, relation and field registries, and CLI
  help and inspection. Single references and collections return reusable
  targets. The per-input mapping retains UUIDs, evidence, timestamps and
  partial results when several inputs point to one target.
- [x] Implemented container to immutable image, file or resolved location
  to worktree, commit to historical changes, process to executable and
  host-scoped endpoint to observed owners. Git root commits compare
  against an empty tree. Merge commits use the first parent.
- [x] Added `core/enrichment.py` and connected the existing SQLite
  enrichments table. Files share one Git status query per worktree.
  Provider observations refresh independently of tags, notes, custom
  fields and snapshot membership. Container observations use the
  existing restricted Docker inspection fields.
- [x] Updated resource models, storage, metadata, selectors, references,
  Git and process adapters, CLI, console output, package version, README,
  command and development guides. Added focused coverage in
  `test_git.py`, `test_docker.py` and `test_process.py`.

### Verification

Windows x86-64, isolated homes and temporary repositories. The focused
pytest command was `python -m pytest -q tests/test_git.py tests/test_docker.py
tests/test_process.py -k "follow or enrich" --tb=short`.

| Check | Observed result | Exit |
| --- | --- | --- |
| Focused pytest on Python 3.12.7 | 6 passed, 17 deselected | 0 |
| Focused pytest on Python 3.13.14 with the additional resolved-location workflow | 7 passed, 17 deselected | 0 |
| `ruff check .` and `ruff format --check .` | All checks passed, 43 files formatted. The final Git test was also formatted and linted. | 0 |
| `mypy src/refshell` | No issues in 26 source files | 0 |
| Offline editable installs and `ref --version` | 0.3.0.dev0 on both interpreters | 0 |

The temporary Git tests covered clean, staged and unstaged, ignored,
untracked and outside-repository paths, renames, deletion and recreation,
root and merge commits, deduplication, stale members, preservation of user
metadata and repeated refreshes. Simulated engine and process responses
covered fixed image IDs, stale context, published ports, wildcard
listeners, host mismatch and denied executable access.

### Decisions and limits

- A single one-to-one lookup saves a direct alias. Collection inputs,
  changed files and owner lookups save ordered snapshots. Even without
  a name, verified targets receive reusable numbers.
- Historical changes have their own `git_file` identity. They cannot be
  opened as current files. Socket owners and Docker bindings are observations
  that may change. No application ports were contacted.
- Schema 4 already supports typed locators and provider metadata. The new
  locator kinds require the updated reader. Relationship mappings are
  returned in JSON with stable IDs for later graph ingestion. No graph
  storage or historical reconstruction was added.
- Optional branch discovery and Docker statistics were omitted. Live
  Docker and host-wide socket checks, hosted CI, other operating systems,
  release builds and the full suite were outside these focused checks.

**Phase 5 handoff** — Phase 6 covers concurrent MERGE and deterministic
safety checks. It has not been started.

## Phase 6 · 13 December 2026

**Status** — Concurrent MERGE and deterministic conflict checks implemented
in 0.3.0.dev1. Focused Windows checks passed.

### Changes and acceptance

- [x] Added `execution/plans.py` and `execution/runner.py`, the CLI command,
  plan previews, terminal confirmation and tagged output. Quoted command
  strings and JSON argv arrays share the same planning and execution rules.
- [x] Plans check path ancestry, parent metadata, reference UUIDs, Git
  worktree and metadata paths, and Docker engine scope. Unknown effects
  block parallel launches. Writes and unknown effects require a terminal
  approval tied to the plan digest, expiring after 120 seconds. Workers
  revalidate identities and check expiry before starting.
- [x] Implemented portable listing and directory creation, protected Git
  status and branch switching, and local Docker listing and restart plans.
  Reused Git launch settings in the adapter. No graph or AI dependency.
- [x] Implemented bounded async subprocess execution, threaded filesystem
  work, independent stream buffers, timeout and cancellation cleanup,
  monotonic timings, exit codes and ordered results. Default concurrency
  is four, configurable up to sixteen for at most 32 commands.
- [x] Updated models, storage, references, metadata and location resolution.
  Parent and child executions share one SQLite transaction. Numbered
  references work without a name. `--save` names the parent and
  `--save-output` opts into bounded local streams. No argv is journaled.
- [x] Updated package version, README, command and development guides.
  Added `tests/test_merge.py` and Git, Docker and migration coverage.

### Verification

Windows x86-64 with isolated temporary homes, directories, processes,
Git repositories and a simulated Docker engine.

| Check | Observed result | Exit |
| --- | --- | --- |
| Python 3.12.7, `python -m pytest -q tests/test_merge.py tests/test_storage.py tests/test_capture.py -k "merge or new_database or phase_one_upgrade or failure_persisted" --tb=short` | 12 passed, 11 deselected | 0 |
| Python 3.13.14, `python -m pytest -q -s tests/test_merge.py tests/test_git.py tests/test_docker.py tests/test_storage.py -k merge --tb=short` | 12 passed, 24 deselected | 0 |
| `ruff check .` and `ruff format --check .` | All checks passed, 47 files formatted | 0 |
| `mypy src/refshell` | No issues in 29 source files | 0 |
| Offline editable installs and `ref --version` | 0.3.0.dev1 on both interpreters | 0 |

Each barrier fixture child waited for the other's marker before exiting.
The measured worker windows on 3.13 were 1–131 ms and 2–137 ms from the
run start. Both produced distinct stdout and stderr. These are observations
from one run, not a performance guarantee. The runner test used controlled
fixture processes directly. CLI checks separately verified that unknown
commands cannot be forced into parallel mode. Other cases covered quoting,
shell operators, output floods, approval refusal and expiry, stale bindings,
sequential failure, skipped tasks, timeouts and cancellation of a live child.

The first run exposed a schema 4 constraint requiring exit codes for skipped
tasks. Migration `005_task_results.sql` preserves existing codes and streams,
keeps a required result code and permits null child exits. Migration and
failure-path tests passed after the fix.

### Decisions and limits

- Parallel is the default. Sequential execution stops on the first failure.
  The plan never reorders, retries or rolls back commands. Per-stream
  display and storage are limited to 256 KiB. See [commands](commands.md).
- Standard input is closed. External programs run with the caller's privileges.
  Descendant cleanup is best effort. A detached process or an in-progress
  filesystem operation may survive cancellation. Tests simulated the async
  cancellation path without sending Ctrl-C to a user's terminal.
- Live Docker, hosted CI, other operating systems, full regression testing
  and release packaging were outside the focused checks. No publication.

**Phase 6 handoff** — Phase 7 covers the deterministic resource graph.
It has not been started.

## Phase 7 · 13 December 2026

**Status** — Deterministic graph implemented in 0.4.0.dev0 and checked
on Windows. No AI agent or model participates in these commands.

### Changes and acceptance

- [x] Added `src/refshell/graph/` for scoped discovery, bounded manifest
  parsing, evidence, storage and NetworkX traversal. Added migration
  `006_graph.sql` to record snapshot membership, directed relationships
  and evidence with stable resource UUIDs.
- [x] Added `graph discover`, `graph show`, `dependencies` and `dependents`
  with text and JSON output, project selection, service names, references,
  direction, depth, shortest paths and certainty. Added stored Compose
  services to the resource model, selectors and reference handling.
- [x] Git metadata, Compose services and required dependencies, config
  summaries, scoped processes, socket observations, running project
  containers, image IDs and published bindings have distinct evidence.
  The Docker adapter filters by exact Compose working directory.
- [x] Cycles terminate. Unknown, optional, inferred, inventory and stale
  edges stay out of dependency traversal. Refresh preserves superseded
  evidence. A changed Docker context aborts publication of the scan.
- [x] Added `examples/graph_demo/` with a native Node fixture and Compose
  declarations for PostgreSQL and Redis. Updated package dependencies,
  constraints, example packaging, README and command and development
  guides. Added `tests/test_graph.py` and updated storage checks.

### Verification

Windows x86-64, CPython 3.12.7 and 3.13.14. Temporary project copies and
isolated homes kept test state separate. The Git check initialized a
temporary worktree. The native Node test inspected only its own fixture
and an ephemeral loopback listener. Docker and denial scenarios used
controlled fixtures.

| Check | Observed result | Exit |
| --- | --- | --- |
| Editable installs, `uv pip check`, `ref --version` | Both environments compatible, 0.4.0.dev0 | 0 |
| 3.12, `python -m pytest tests/test_graph.py tests/test_storage.py -q --tb=short --maxfail=3` | 22 passed in the initial graph and storage run | 0 |
| 3.12, `python -m pytest -q tests/test_graph.py -k "dependency_answers or context_changed or denied_socket or real_node" --tb=short -W error` | All 4 additional graph tests passed | 0 |
| 3.13, `python -m pytest tests/test_graph.py -q --tb=short --maxfail=2 -W error` | All 17 graph tests passed | 0 |
| Installed `ref.exe` in four separate processes with external tools hidden | Offline discovery returned 11 resources and 16 edges. Show, dependencies and dependents returned the expected paths. | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | Lint passed, 54 files formatted, no type issues in 35 source files | 0 |

### Scenario results and limits

- The eight forward and reverse queries over four demo services matched
  the expected target sets and distances, including three empty answers.
  The web service reached both database and Redis through the backend.
  The reverse database query found backend directly and web indirectly.
- Other checks covered cycles, absent services, optional dependencies,
  two projects using the same ports, an unrelated process using the same
  runtime, missing Docker, access denial, engine changes, expiry and
  refresh. Malformed, oversized, aliased and linked manifests were skipped.
  The credential sentinel and untrusted command text were absent from
  graph output and the SQLite dump.
- The default freshness windows are five minutes for observations and
  24 hours for declarations and inferences. A new snapshot supersedes
  the previous one. Configuration files are restricted to the documented
  allowlist and 128 KiB each. Graphs are limited to 512 nodes and 1500 edges.
- No live Docker services, hosted CI, other OS runs or cloud calls were
  used. No optional manual graph-link command was needed. These results
  measure deterministic behavior only. AI decisions have not been tested.

## Phase 8 — AI graph discovery and impact analysis (F07)

**Status** — Implemented and verified against offline fixtures on Windows
on 13 December 2026. Live model quality remains unmeasured.
Local editable version 0.4.0.dev1. No release or publication.

### Acceptance checklist

- [x] Added `src/refshell/ai/` with closed Pydantic contracts, a provider
  protocol, an optional OpenAI adapter and a five-node LangGraph workflow.
  The model selects source signals and proposes relationships. Local
  code checks resource IDs, direction, evidence coverage and status.
- [x] Added `ref ai discover` with offline preview, per-project one-run
  cloud approval, explicit refresh and optional user confirmation. The
  CLI rejects noninteractive cloud permission. Revalidation and short
  SQLite transactions protect the current graph. No schema change.
- [x] Added local `ref ai impact` for a single Docker or Compose stop or
  restart. It reuses reverse graph traversal. It rejects unsupported
  grammar, reports unknown when evidence is insufficient and never
  launches the requested operation.
- [x] Updated `cli.py`, `console.py`, graph manifests and queries,
  packaging, optional constraints, CI, README and command and development
  guides. Added `tests/test_ai.py` for provider, workflow, privacy,
  persistence, command parsing and impact behavior.

### Verification

Windows x86-64. CPython 3.12.7 had the AI extra, CPython 3.13.14
had core and developer dependencies only. All project and database
fixtures used temporary locations. No real OpenAI or Docker requests.

| Check | Observed result | Exit |
| --- | --- | --- |
| `uv pip compile pyproject.toml --extra ai --universal --no-annotate --no-header --constraint constraints-dev.txt --output-file constraints-ai.txt` and AI install | Optional pins resolved and installed, including OpenAI 2.54.0 and LangGraph 1.3.3 | 0 |
| Editable installs, `ref --version` and `uv pip check` | Both reported 0.4.0.dev1. All 72 and 37 installed packages compatible | 0 |
| 3.12, `python -m pytest -q tests/test_ai.py tests/test_graph.py -k "not real_node" --tb=short -W error` | 54 passed, 1 deselected in 19.01s | 0 |
| 3.13, `python -m pytest -q tests/test_ai.py -k "preview_and_deny or core_without_extras or invalid_operation or impact or text_output" --tb=short -W error` | 14 passed, 24 deselected in 10.54s | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | All checks passed, 61 files formatted, no type issues in 41 source files | 0 |
| Installed `ref.exe` in three separate processes with tools and keys unavailable | Preview identified backend.js line 7. Compose database impact found backend and web. Unobserved postgres-db returned unknown | 0 |

### Agent decisions and limitations

Eight hand-labelled examples exercised the real workflow using a scripted
provider. The run printed `Fixture precision 4/4, recall 4/5, grounded 4/4,
abstention 4/4`. One deliberately incomplete response omitted a valid
service call. The four empty cases included three local exclusions and
one model abstention. Four fabricated, reversed or incorrectly typed
proposals accompanying a valid response were rejected. These metrics
describe fixtures and verification behavior only.

Other checks covered quoted and commented code, malicious instructions,
secret files, a URL password, a sentinel key, log content, links and
path traversal, malformed and oversized input, missing provider,
expiry, budget exhaustion, timeout, changed files and concurrent graph
refresh. The secret sentinel was absent from requests, captured logs
and SQLite. The real SDK parsed two synthetic responses using an
in-memory HTTP transport. No remote model was evaluated.

Source patterns cover a limited set of root files and literal operations.
The cloud receives structural signals and opaque IDs. Even minimized
signals reveal relationships. Matching evidence cannot prove semantic
correctness or predict an outage. AI suggestions remain inferred unless
the user explicitly confirms them. Runtime links require matching
endpoint identity and a unique publisher. Refresh to account for changes
since the snapshot.

The optional native Node integration, live Docker, real paid API,
other operating systems, hosted CI and release checks were outside this
focused run. A live model evaluation requires separate explicit approval
and a budget.

### Phase 8 follow-up - Groq discovery, 13 December 2026

**Status** ? Implemented and verified offline on Windows. No live model
evaluation or account changes. The new adapter uses the existing AI extra.

- [x] Added `src/refshell/ai/providers.py` and updated discovery, workflow,
  CLI and console rendering. Select Groq explicitly for either discovery
  agent. Both share the existing project consent and evidence checks.
  OpenAI remains the default. Impact and preview stay local.
- [x] Added a hidden one-run Groq key prompt for interactive terminals
  without `GROQ_API_KEY`. No secrets in project configuration. Each
  adapter uses a fixed destination and its own credential. No redirect,
  fallback or retry on failure. No credentials supplied in chat were
  used in testing.
- [x] Updated `tests/test_ai.py`, the implementation plan, README,
  command reference and development guide. Used temporary homes and
  project copies, simulated credentials and an in-memory HTTP transport.

| Check | Observed result | Exit |
| --- | --- | --- |
| 3.12, `python -m pytest -q tests/test_ai.py -k groq --tb=short -x -W error` | 12 passed, 38 deselected | 0 |
| 3.12, `python -m pytest -q tests/test_ai.py --tb=short -W error` | 50 passed in 21.09s | 0 |
| 3.13 core, `python -m pytest -q tests/test_ai.py -k "groq_preview_isolation or groq_hidden_prompt or core_without_extras or preview_and_deny" --tb=short -W error` | 4 passed, 46 deselected | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | After formatting the adapter, all checks passed, 62 files formatted and 42 source files type checked | 0 |
| Installed `ref ai discover --provider groq --no-runtime --preview` on the demo copy | Selected openai/gpt-oss-120b and found the line 7 config read | 0 |
| Same command without preview, redirected input and no key | Expected refusal with ai_key | 7 |

Groq cases covered valid output, source abstention, forged IDs, attempted
status elevation, invalid credentials, rate limits, redirects, malformed,
oversized and incomplete responses, plus provider selection and hidden
input. These checks verify the request format and local behavior.

### Phase 8 live Groq check — 13 December 2026

With owner authorization, ran the installed CLI on Windows with Python
3.12 using a temporary copy of `examples/graph_demo` and an isolated
`REFSHELL_HOME`. Used the hidden credential prompt and approved the
filtered demo signal for this run only.

`ref ai discover --provider groq --model openai/gpt-oss-120b --project <demo-copy> --no-runtime`
exited 0. Live source selection and relationship reasoning produced
one accepted proposal, one saved and zero rejected. The demo graph had
11 resources and 17 relationships. The inferred `backend.js` read of
`config.json` cited the matching `require_config` operation on line 7.
The temporary graph was discarded after this run. The test verifies
one positive case. Runtime analysis, broader live accuracy and account
billing were not evaluated.

## Phase 9 — Semantic MERGE conflict detection (F08)

**Status** — Implemented and verified with local tests on 14 December
2026. Both editable installations report 0.5.0.dev0. No publication.

### Acceptance checklist

- [x] Registered scoped operations and effect checks in
  `execution/effects.py`, `plans.py` and `semantic.py`. These use
  project graph evidence, verified container identity, exact local
  scripts, file hashes and explicit package contracts. Added the
  disposable example under `examples/merge_demo`.
- [x] Added conflict and order proposals in `ai/conflict.py` with
  shared contracts, cloud settings and separate disclosures. The local
  policy validates the complete order and dependencies. It blocks
  unknown effects, inferred-only targets, contradictory goals, extra
  commands and unverifiable readiness.
- [x] Added `merge --ai`, `plan show` and `apply` in the CLI and
  console. Migration 007 and `execution/ledger.py` bind interactive
  approval to a single plan for 120 seconds. The runner checks the
  approved identity and inputs before each step. Readiness uses the
  Docker health status with a 30-second cap. Timeout skips dependent
  tasks and records partial failure without rollback or automatic retry.
- [x] Updated Docker and filesystem adapters, result alias checks,
  credential redaction, packaging, CI and documentation. Added
  `tests/test_semantic.py` and adjusted AI and storage regression tests.

### Checks and results

Windows, Python 3.12.7 with AI dependencies and Python 3.13.14 with
core and development dependencies. Tests used isolated homes and
temporary project copies. An early native check caught the dotted
fixture filename. A regression also caught provider construction
before consent. Both fixes are included in the passing results.

| Check | Observed result | Exit |
| --- | --- | --- |
| 3.12, `python -m pytest -q tests/test_semantic.py tests/test_ai.py tests/test_merge.py tests/test_storage.py --tb=short -W error --maxfail=3` | 113 passed in 23.76s | 0 |
| 3.13, `python -m pytest -q tests/test_semantic.py -k "offline_plan or script_plan or stale_rejected or partial_result or race or labelled_pairs or real_node or native_git or noninteractive" --tb=short -W error` | 16 passed, 30 deselected in 9.28s | 0 |
| Labeled pair check with output enabled | 16 cases, zero false positives and zero false negatives | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | Lint passed, 68 files formatted, 47 source files type checked | 0 |
| Installed CLI, temporary project and store | Preview proposed mkdir before ls, plan show matched, missing Docker evidence produced a blocked preview | 0 |
| Installed CLI, unattended `apply` | Expected approval_refused. No directory created | 5 |

The 16 labeled pairs measure local policy on eight conflicts and eight
independent cases. Tests exercised the two agents with scripted responses
and the Groq adapter with in-memory HTTP. They covered omission, invented
steps, injected commands, cycles, reversed dependencies, attempted
self-approval, missing readiness, timeout and refusal. Additional tests
covered competing applies, expiry, tampered plans, script changes between
steps, changed container IDs and Docker context drift. Native Git switch and
Node syntax checks ran on local fixtures.

These results do not establish general model accuracy. No live model
request, Docker restart, hosted CI, cross-platform run or release check
was performed for Phase 9. Only explicitly supported scripts qualify.
The demo test checks Compose configuration. Container readiness is
established separately by the configured healthcheck.

### Phase 9 follow-up — Simpler MERGE previews, 14 December 2026

Updated `plan_text.py`, console rendering, CLI help and plan lookup.
Text previews explain conflicts with the command names, show a proposed
order for saved plans and distinguish blocked plans from runnable ones.
`--details` retains technical output. JSON and the full pre-execution
review remain available. A unique prefix of 12 or more hex characters
resolves to the full hash before the approval and single-use checks.
Updated the plan, README, command reference and semantic MERGE tests.

Windows, Python 3.12, isolated homes and project copies. No network or
live Docker activity was needed for this display change.

| Check | Observed result | Exit |
| --- | --- | --- |
| `python -m pytest -q tests/test_semantic.py tests/test_merge.py --tb=short -W error --maxfail=2` | 58 passed | 0 |
| `python -m pytest -q tests/test_semantic.py -k "compact or collision or friendly or approval_still or text_plan" --tb=short -W error` after wording changes | 5 passed | 0 |
| Installed CLI on a temporary directory | The ls and mkdir preview proposed creating the folder first. Independent reads and missing evidence produced distinct messages. No folder was created. | 0 |
| Ordinary parallel MERGE with conflicting directory commands | Blocked with the command names and reason | 5 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | Lint passed, 69 files formatted and 48 source files type checked | 0 |

## Phase 10A · 14 December 2026

**Implemented and verified locally on Windows.** TIMELINE now covers Git
commits, current working tree status and saved RefShell runs. No tracker,
model request or background task runs during a timeline query.

### Scope and acceptance

- [x] Added `ref timeline` with path and alias scope, UTC date ranges,
  injected clock, stable ordering, `--all`, `--save`, `--replace` and JSON.
  Try `ref timeline . --last 2h --all`. The default is one day.
- [x] Checked root and merge comparisons, both time boundaries, backdated
  commits, file renames across a window, deletion and replacement, an
  empty repository, a shallow clone and bounded fallback filtering.
- [x] Kept pending files separate from dated changes. Tested missing
  snapshots, external filter refusal and compact terminal output.
- [x] Checked execution scope, MERGE tasks, capture privacy, missing Git,
  historical collection inspection, stable IDs and deduplication.
  Queries exclude captured output and command arguments. Saved events
  retain historical IDs and summaries and cannot expand as command inputs.

The new `src/refshell/timeline/` package uses the Git adapter and migration
`008_timeline.sql`. Updated the CLI, console, resource models, references,
selectors, storage, package version, README, command and development guides,
`tests/test_storage.py` and `tests/test_timeline.py`. The migration indexes
source IDs and timestamps, reuses the execution journal and stores no file
contents. Commit subjects receive best-effort masking. Worktree identity
and HEAD are checked again before saving. Git hooks, external diffs and
text conversion are disabled during history collection.

### Checks

Windows, Git 2.48.1.windows.1, Python 3.12.7 in `.venv` and 3.13.14 in
`.venv313`. Git and execution tests used disposable projects and isolated
RefShell homes.

| Check | Observed result | Exit |
| --- | --- | --- |
| Offline editable install via `uv --cache-dir .cache/uv --offline pip install --python <venv-python> --no-deps --no-build-isolation --link-mode copy -e .` and `ref --version` | Both environments reported 0.6.0.dev0 | 0 |
| 3.12 `python -m pytest -q tests/test_timeline.py tests/test_storage.py tests/test_git.py --tb=short -W error` | 26 passed in 25.43s | 0 |
| 3.13 `python -m pytest -q tests/test_timeline.py --tb=short -W error` | 9 passed in 17.20s | 0 |
| Installed `ref timeline --help`, `ref timeline . --last 2h --all --save '@changes'` and `ref inspect '@changes[0]'` | One commit saved as historical. An unstaged edit and an untracked file appeared separately. | 0 |
| 3.12 `python -m pytest -q tests/test_timeline.py -k 'compact or separate' --tb=short -W error` after wording cleanup | 2 passed, 7 deselected | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | All checks passed, 74 files formatted, 52 source files type checked | 0 |

The focused checks covered Windows only. The older Git fallback used a
simulated unsupported option and real local log output. Full CI and
release gates were outside this check. File history is bounded and can
have gaps at ambiguous merges or shallow boundaries. Current changes
have no recoverable edit time here. Runtime collection and AI summaries
remain for 10C.

## Phase 10B · 14 December 2026

**Implemented and verified locally on Windows.** The optional foreground
tracker supports explicit text consent or metadata only. It ran in
temporary projects during validation. No user project was tracked.

### Scope and acceptance

- [x] Added `ref track . --metadata-only`, `ref track . --content`,
  `ref track-status .`, `ref privacy inspect .` and previewed,
  token-confirmed `ref privacy purge .`. The foreground watcher checks its
  lease, detects missed heartbeats, rejects duplicate trackers and
  reconciles pending changes at shutdown.
- [x] Added bounded baselines, SHA-256 deduplication, transactional SQLite
  blobs and references, expiry and garbage collection. Verified exclusions,
  invalid UTF-8, oversized files, a Windows junction, the data directory,
  sensitive content, shared blobs and project-specific purge confirmation.
- [x] Checked real Watchdog creation, modification, rename and deletion,
  editor replacement, repeated content, timestamp changes and a final
  pending edit. Simulated a keyboard interrupt, missed heartbeat and
  notification overflow. Checked restart with a fresh baseline and gaps.
- [x] `ref timeline . --last 30m --diff` shows bounded local diffs and
  tracker intervals. Tests distinguish observed file changes from Git
  commits and verify missing before-images and shortened text output.

Changed the timeline package (inventory, journal, watcher, observations,
events and service), CLI, console, core models, privacy and storage,
migration 009, package version, CI workflow, README and command/development
guides. Added `tests/test_tracking.py` and extended Git and storage tests.

### Checks

Windows with Git 2.48.1.windows.1 and Watchdog 6.0.0. Both editable
installations reported version 0.6.1.dev0. The tests isolated RefShell
homes, project directories and Git worktrees.

| Check | Observed result | Exit |
| --- | --- | --- |
| Python 3.12.7 `python -m pytest -q tests/test_tracking.py tests/test_timeline.py tests/test_storage.py tests/test_git.py --tb=short -W error` | 36 passed in 27.78s | 0 |
| Python 3.13.14 `python -m pytest -q tests/test_tracking.py --tb=short -W error` | 9 passed in 5.78s | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | All checks passed, 79 formatted files, 56 source files type checked | 0 |
| Installed `ref track-status .`, `ref timeline . --last 30m --diff`, `ref privacy purge .` on a temporary session | One edit, expected text comparison, stopped session preview and original project file preserved | 0 |

Tracking records net changes visible on disk. Polling can miss rapid
intermediate saves. The default seven-day expiry starts at session creation.
Expired data is removed on subsequent tracking or timeline access.
The 100 MiB cap covers snapshot payloads. SQLite overhead is additional.
Text is unencrypted and secret screening is best effort. See the
[command guide](commands.md#file-tracking) for controls and limitations.
Hosted CI, macOS and Linux remain unverified. No AI, Docker, publication
or release checks ran during this phase.

## Phase 10C · 14 December 2026

**Implemented and verified locally on Windows.** This finishes the bounded
TIMELINE phase. Both editable installations report 0.6.2.dev0.

### Changes and acceptance

- [x] Added migration 010, categorized direct start, restart and test
  command results, and integrated capture and MERGE activities without
  duplicating recorded runs. Direct records exclude argv and output.
- [x] Added opt-in project process and TCP listener sampling during
  foreground tracking with creation-time identity checks, partial
  coverage, limits, expiry and cascading purge. Verified a real temporary
  loopback listener and project scope. Simulated PID reuse and missing
  process evidence.
- [x] Added bounded lifecycle replay for a pinned container on its local
  Docker engine. Checked the exact filter, time bounds, a read reconnect,
  duplicate events and rejected identities with a simulated engine.
- [x] Added `ref timeline . --last 2h --ai --provider groq --preview`,
  optional question focus, graph-backed impacts and cited hypotheses.
  Project consent is required per live invocation. The agent receives
  categories and counts, including optional diff statistics, through
  one read-only projection. No raw question, snapshot text or output
  streams are sent. AI results are validated before any requested save.
- [x] Checked failure, file, impact, test and runtime questions, hostile
  instructions, abstention, timeouts, empty history, denied consent and
  missing keys. Rejected invented IDs, times, links, extra claims,
  unsupported gaps, reversed chronology and missing or duplicate citations.

Changed the CLI, console, migration and storage registration, core models
and operations, Docker and runtime adapters, timeline modules, AI
contracts/providers and new AI timeline service. Updated package version,
README, command and development guides, storage checks and
`tests/test_timeline_ai.py`.

### Checks

Windows, Python 3.12.7 with AI and tracking extras, Python 3.13.14 with
tracking. Used temporary projects and isolated databases.

| Check | Observed result | Exit |
| --- | --- | --- |
| 3.12 `python -m pytest -q tests/test_storage.py tests/test_run.py tests/test_capture.py tests/test_docker.py --tb=short --maxfail=2` | 33 passed | 0 |
| 3.12 `python -m pytest -q tests/test_timeline_ai.py --maxfail=2 --tb=short -W error` | 20 passed before adding the listener case | 0 |
| 3.12 `python -m pytest -q tests/test_timeline.py tests/test_tracking.py --tb=short --maxfail=2 -W error` | 18 passed | 0 |
| 3.13 `python -m pytest -q tests/test_timeline_ai.py -k 'direct or sampling or docker or consent or no_history' --tb=short --maxfail=2 -W error` | 5 passed | 0 |
| 3.12 `python -m pytest -q tests/test_timeline_ai.py -k 'process_adapter or sampling or (questions and failing)' --tb=short -W error` after display and sampling updates | 3 passed, including the real listener | 0 |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | All checks passed, 83 files formatted and 59 source files type checked | 0 |
| Offline editable refresh and `ref --version` in both environments | 0.6.2.dev0 | 0 |

### Live provider check

With owner authorization, used the hidden one-run prompt and interactive
approval for a synthetic Compose project with a tracked manifest edit
and a fixture test failure. The CLI ran
`ref timeline <temporary-project> --last 2h --ai --provider groq --question 'Why is the backend failing?'`.
Groq's `openai/gpt-oss-120b` returned two valid event citations, a
backend-to-database dependency to check, an investigation hypothesis and
an explicit uncertainty statement. Exit 0. No key was added to project
files. This was one live request. Other model cases used test providers.

No real Docker engine, hosted CI, release gates, macOS or Linux checks ran.
Runtime sampling and Docker replay can miss events. AI review considers
the latest 24 dated events and can only suggest investigation leads.

**Next phase** — Phase 11, the natural language interface. Awaiting owner instruction.

## Phase 11 · Hybrid prompt · 14 December 2026

Using the owner's RefShell_Phase_11.md for subphases 11.0 through 11.8.

### 11.0 · Prerequisites

Inspected the Typer command catalog, store, launcher, graph and timeline APIs,
effect contracts, approval ledger and earlier local checks. The installed
MERGE parser check passed (Python 3.12, pytest -k 'syntax or overlap',
1 passed, 16 deselected, exit 0). Resolved prompt-toolkit 3.0.53 and
wcwidth 0.9.6 in both development environments. The existing adapters
lack CPU, memory, Git author, stopped-container filtering and a verified
process-to-project relation. Keep those cases explicit. Only existing
verified Node test contracts are eligible for an intent-driven test run.

### 11.1 · Prompt lifecycle

Added the terminal-only shell, isolated directory state, help, cancellation
and EOF handling. Python 3.12, pytest -q tests/test_interactive.py with
warnings as errors, 1 passed, exit 0. Tested child status handling with
an injected dispatcher.

### 11.2 · Direct execution

Reused Typer in-process, the portable MERGE lexer and directory built-ins,
typed expansion and the native launcher. Scoped cwd via ContextVar.
Python 3.12, pytest -q tests/test_dispatch.py tests/test_interactive.py,
2 passed, exit 0. Included an actual child, nonzero exit, spacing, alias
expansion, credential isolation, invalid syntax and session cwd restoration.

### 11.3 · Routing

Added typed route decisions and local argument-shape validation. Invalid
commands, typos and unsupported syntax stay local. Python 3.12, pytest -q
tests/test_router.py tests/test_dispatch.py, 26 passed, exit 0.

### 11.4 · Intent service

Added the restricted catalog, typed steps and output bindings, bounded
local lookup and optional one-turn LangGraph interpretation with an
expiring consent check. Both entry points share the same service.
Python 3.12, pytest -q tests/test_intent.py, 2 passed, exit 0. Tested
offline parity and a fake provider returning valid and forged proposals.

### 11.5 · Fragments and context

Added the local phrase grammar, typed clarification, alias and collection
matching, follow-up guards and local calendar date conversion. Python 3.12,
pytest -q tests/test_context.py tests/test_intent.py, 6 passed, exit 0.
A reassigned alias or changed folder invalidates the prior selection.

### 11.6 · Staged execution

Reused Phase 9 claims, typed output bindings, verified script contracts,
diagnostic resolution, metadata and parallel MERGE. Each stage gets an
independent interactive preview. Only a fingerprint and receipt are stored
for intent approval. Python 3.12, pytest -q tests/test_stages.py
tests/test_intent.py, 6 passed, exit 0 after correcting a Windows path
assertion. Covered rejected/expired/replayed approvals, changed aliases,
a failed test with fake launcher/editor, and real temporary folder operations.

### 11.7 · Prompt controls

Added Tab completion from local records and registered commands, filtered
memory history, optional local history, off and clear controls, help and
docs/shell.md. Python 3.12, pytest -q tests/test_prompt.py
tests/test_interactive.py tests/test_dispatch.py, 4 passed, exit 0.
Verified that free text and credentials stay out of recall and completion
does not launch a program.

### 11.8 · Evaluation and acceptance

**Phase 11 implemented and verified locally on Windows, 14 December 2026.**
Version 0.7.0.dev0. The repository copy of RefShell_Phase_11.md matches
the supplied file by SHA-256. No shell profile changes, background service,
publication or Phase 12 work.

- [x] One prompt, direct commands, reference expansion, session directory,
  one-shot requests, contextual selections, help, completion and history.
- [x] Closed operation catalog, one optional model turn, local validation,
  expiring single-use approvals and staged diagnostic actions. Explicit
  programs retain user privileges. No model-supplied argv or hidden retry.
- [x] Local calendar windows, recorded additions, timeline graph evidence
  and existing MERGE conflict and concurrency policy. Unsupported fields and
  missing verified contracts stop with guidance.
- [x] Offline tests, documentation, install outside the source tree and
  optional provider CI coverage. README.md and docs/shell.md include examples.

Changed src/refshell/interactive, cli.py, diagnostics.py, ai contracts,
providers and intent, filesystem, Git and launch adapters, core references
and capture, execution runner and ledger, packaging, CI, docs and tests.
The new dataset covers all ten features and eight routes. The initial run
exposed resource kind ambiguity, container-name matching, apostrophes and
a missing owner argument in the expected endpoint binding. Corrected those
and reran the evaluation. The final deterministic checks matched 142/142
routes and policy expectations, 96/96 planned operation and argument sets,
37/37 abstentions and nine direct cases. The planning harness never
dispatches commands. Staged security tests separately verified denial,
changed targets, interruption, timeout, forged evidence and replay.
No unauthorized execution was observed in these fixtures. No live model
accuracy was measured.

| Check on Windows | Result | Exit |
| --- | --- | --- |
| Python 3.12.7, `python -m pytest -q --cov=refshell --cov-report=term --tb=short --maxfail=5` | 384 passed, 80% coverage before the additional evaluation and final prompt checks | 0 |
| Python 3.12.7, `python -m pytest -q` on the eight Phase 11 modules with `-W error` | 44 passed including fake LangGraph provider and prompt input | 0 |
| Python 3.13.14, same focused tests | 43 passed, one skipped because LangGraph was absent | 0 |
| Final Python 3.12 rerun of dispatch, interactive, diagnostics and two editor/launcher tests after hardening help and child environments | 16 passed | 0 |
| `ruff check .` and `ruff format --check .` | All checks passed, 102 files formatted | 0 |
| `mypy src/refshell` | No issues in 70 source files | 0 |
| `python -m build --no-isolation --outdir .cache/phase11-dist` | Built wheel and source archive. Inspected wheel module list | 0 |
| Offline uv core wheel install, `uv pip check`, `python -I tests/smoke_install.py` in .venv-phase11-wheel | 21 packages compatible. Installed CLI passed on Python 3.12.7 | 0 |

Focused test modules are test_context, test_dispatch, test_intent,
test_interactive, test_prompt, test_router, test_stages and test_evaluation.
Earlier focused failures included an unsuitable directory fixture for
file-only Git metadata. Kept the rejection test and added a valid file case.
The focused checks overlap the full run. Counts are not additive.

Skipped Linux, macOS, live providers, interactive desktop/editor and live
Docker integration. The local shell check used prompt_toolkit pipe input.
Release-only Twine, pip-audit and Bandit were unavailable and not run.
Real providers require separate project consent. Arbitrary test runners,
stopped-only selection and process-to-project inference remain unsupported.
No release claim. Wait for owner review before starting Phase 12.

### Phase 11 follow-up · Help and exit

Updated interactive/session.py, tests/test_interactive.py and docs/shell.md.
At `ref>`, `help` now lists session commands and registered RefShell
commands and subcommands with an individual role on each line. Detailed
help remains available through `help pin` or `help graph show`.
Exact exit and quit inputs now ignore case, print a return message and
return from the prompt loop. No shell command is launched and no PowerShell
profile was modified. PowerShell still handles exit at its own prompt.

Windows, Python 3.12.7. `python -m pytest -q tests/test_interactive.py tests/test_dispatch.py`
passed 7 tests, exit 0, including a prompt_toolkit pipe session, command
coverage, 80-column output and exit without dispatch. `ruff check .`,
`ruff format --check .` (102 files) and `mypy src/refshell` (70 files)
all passed with exit 0. No separate desktop terminal was launched.
Phase 12 remains pending.

## Phase 12 · 14 December 2026 · Final planned phase

**Local implementation and Windows release checks complete.** Version
1.0.0 is installed in the project environment. The archives are local
builds. No tag, upload, public release or attestation was created.

### Changes and acceptance checklist

- [x] Hardened child environment filtering, cookie and bearer redaction,
  and SQLite path checks in `adapters/launch.py`, `core/privacy.py` and
  `core/storage.py`. Reviewed parameter binding and Compose metadata in
  storage and `graph/manifests.py`. Test environments strip provider keys.
- [x] Added 12 tests in `tests/test_release.py` including real Windows
  junctions, redaction and SQL-like inputs. Nine migrations from schemas
  1 through 9 to 10 preserved alias identity, numbering and backup integrity.
  Backups are explicit. See [upgrade instructions](release.md).
- [x] Updated package metadata, development constraints and manifest.
  Added archive and clean install checks under `tools/`, performance
  measurements under `benchmarks/`, and a disposable project replay in
  `examples/demo-project/`. Updated the README, architecture, development
  and release guides, contribution and security policies and changelog.
- [x] Checked the Windows builds, installed commands, migration files,
  optional dependencies, offline demo and README examples below.
- [ ] Hosted Windows, Linux and macOS checks, external integrations and
  publication remain unverified. The CI, manual Docker and protected
  release workflows in `.github/workflows/` were parsed locally only.

### Checks and outcomes

Windows 11 x64, Python 3.12.7 in `.venv`, Python 3.13.14 in `.venv313`,
separate packaging and security tools in `.venv-release`. The following
final runs exited 0 except where an exit code is given.

| Command or check | Observed result |
| --- | --- |
| `python -m pytest -q --tb=short --cov=refshell --cov-report=term` on 3.12 | 405 passed in 398.47 s, 89% line coverage |
| `python -m coverage report --include '*/refshell/core/*'` | 94% core coverage |
| `python -m pytest -q --tb=short` on 3.13 before installing AI | 347 passed, 58 skipped in 335.00 s |
| `python -m pytest tests/test_ai.py tests/test_intent.py tests/test_semantic.py tests/test_timeline_ai.py -q --tb=short --maxfail=2` on 3.13 with AI | 123 passed in 196.05 s, including the 58 skipped cases. Counts overlap the full run. |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | Lint passed, 110 files formatted, 70 files type checked with no errors |
| `python -m pip check`, `ref --version` | Both environments compatible, local CLI 1.0.0 |
| `python -m pip_audit --path <venv>/Lib/site-packages --skip-editable --cache-dir .cache/audit --progress-spinner off` | Initial exit 1 for pip and setuptools. After upgrades to 26.3.1 and 84.2.1 respectively, both environments reported no known third-party vulnerabilities. |
| `python -m bandit -r src/refshell -ll` | No medium or high findings after reviewing three alerts and narrowly annotating the SQL placeholders and Compose wildcards. Full informational scan without severity filter exited 1 with 30 low findings. |
| `python -I benchmarks/baseline.py` | Lookup p95 7.89 ms with 10,000 records. See [verification](verification.md) for timings and residual risks. |
| `python -I examples/demo-project/replay.py --simulated --record .cache/replay.json` | 17 expected exits including a failed check and a denied action. Rendered [demo](demo.gif) from ten actual outputs. |
| `python -I .cache/readme_check.py` (local sandbox harness) | 50 examples, zero deviations after correcting the harness to expect exit 5 for the deliberate parallel conflict. Verified no target was created. |
| `python -m build --no-isolation --outdir dist/1.0.0/packages` | Built wheel and source archive |
| `python -m twine check --strict` on both archives and `python tools/check_dist.py dist/1.0.0/packages` | Both passed. Inspected 86 wheel and 153 source files. Reviewed and allowed three exact malformed URL test fixtures flagged initially. Both hashes matched `dist/1.0.0/SHA256SUMS`. |
| `python -u -I tools/verify_install.py dist/1.0.0/packages --offline` | Five fresh 3.12 environments outside the repository passed using cached dependencies. Core wheel, core source, AI wheel, tracking wheel and combined wheel verified. |

### Remaining external checks and owner decisions

No live model calls, Docker Desktop or real editor launches were made
for this phase. Offline tests exercised 142 interpretation scenarios.
The name lookup returned HTTP 404 and PowerShell found no conflicting
`ref` outside the environment. Neither check reserves a name. There is no
configured Git remote. Hosted CI, TestPyPI rehearsal, publication and
attestations need a configured repository and appropriate account access.
Review the provisional MIT license and [release procedure](release.md)
before authorizing publication. No optional Phase 13 work was started.

## Phase 13 · 14 December 2026 · Kubernetes pod references and graph

**Implemented and verified locally on Windows 11 x64.** The project
environment uses 1.1.0.dev0. The prior 1.0.0 archives are unchanged.
This development build is unpublished.

### Acceptance checklist

- [x] Added the read-only kubectl adapter in `adapters/kubernetes.py`.
  The CLI supports `pin k8s:pod:[NAMESPACE/]NAME`, live `select --type pod`
  with optional namespace, saved collections, show, inspect and local
  annotations. Diagnostics checks PATH only. Added completion properties
  and context, namespace and readiness to the table display.
- [x] Updated core models, references, selectors, organization and storage.
  Existing SQLite tables store pod and declared image identities. Live
  reads validate context, cluster fingerprint, namespace, name and UID.
  Local summaries stay offline. Older builds cannot decode these new kinds.
  Back up the database before using the new build if a downgrade is needed.
- [x] Extended graph discovery, evidence and repository expiry. Explicit
  `--pod` options accept aliases and collections of up to 20 distinct pods.
  The graph supports both dependency directions for regular and init
  container image declarations. The five-minute snapshot records evidence,
  excludes project membership from traversal and survives failed rescans.
- [x] Updated the implementation plan, package version, README, changelog,
  architecture, development and command guides. Added
  `tests/test_kubernetes.py` and `tests/kubernetes_integration.py`.
  See [pod commands](commands.md#read-kubernetes-pods) for examples.

### Actual local results

Final checks below exited 0. The real kubectl executable used a loopback
HTTP fixture, temporary kubeconfig and isolated home. No user cluster,
provider, user database or live credentials were used.

| Check | Result |
| --- | --- |
| Python 3.12.7, `python -m pytest -q tests/test_kubernetes.py tests/kubernetes_integration.py tests/test_graph.py tests/test_docker.py tests/test_organization.py tests/test_interactive.py tests/test_diagnostics.py tests/test_references.py --tb=short` | 167 passed in 60.59 s |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | Lint passed, 113 files formatted, 71 source files with no type errors |
| `python -m bandit -q -ll -r src/refshell/adapters/kubernetes.py` | No medium or high findings |
| Offline editable installation with uv using `.cache/uv`, `ref --version` and `python -m pip check` | 1.1.0.dev0, no broken requirements |
| `python -m build --no-isolation --outdir dist/1.1.0.dev0/packages`, `python tools/check_dist.py dist/1.1.0.dev0/packages` | 87 wheel files and 156 source files checked, SHA-256 sums written |
| `python -m twine check --strict` on both local archives | Both passed |
| Clean Python 3.13.14 wheel install outside checkout, `uv pip check` and `python -I -m pytest -q --tb=short` on both Kubernetes modules | 25 installed packages compatible, CLI 1.1.0.dev0, 21 passed in 12.62 s |

Initial test failures came from loopback server logging to CLI stderr and
incorrect test expectations for the existing list envelope and restart
error code. Corrected the fixtures and reran. The default uv cache was
inaccessible, so the successful install used the workspace cache.

### Scope and remaining work

The native adapter uses fixed argument arrays, projected fields, time and
size limits, and sanitized failures. Kubeconfig and authentication helpers
must be trusted. Readiness is reported separately from pod phase. Pod
logs, cluster writes, service topology and live image verification are
outside this phase. Live cluster authentication, actual RBAC, Linux and
macOS remain unverified. The tests covered simulated access denial,
malformed and oversized replies, context and UID changes, replacement,
empty results, offline browsing, graph scope, expiry and atomic failure.
This was a targeted run. No new AI execution path or live model call was
needed. Await owner instruction before the proposed Phase 14 AWS work.

## Phase 14 · 14 December 2026 · AWS metadata and dependency graph

**Implemented and verified offline on Windows 11 x64.** Local build
1.2.0.dev0 is installed in the project's Python 3.12 environment. The
optional `aws` extra uses Boto3. No AWS account, live cloud resources,
user credentials or AI provider were used. No upload or tag was created.

### Acceptance checklist

- [x] Added `adapters/aws.py`, resource models and shared storage, selector,
  reference, CLI, table, prompt, completion and diagnostic support. EC2,
  RDS and S3 are the initial AWS service scope. Use
  `ref select --type ec2 --region ap-south-1` with an authenticated profile.
- [x] Typed metadata reads bound to account, saved region and resource
  fingerprint. Account changes, missing targets and inconsistent responses
  fail closed. Listings are limited to five pages and 500 results. Stored
  summaries and annotations stay local. Cloud intent classification cannot
  dispatch a live AWS inspection. No infrastructure writes or object reads.
- [x] Extended graph discovery and expiry with explicit `--aws` selections
  for up to 20 resources. Verified EC2 subnet and VPC and RDS VPC paths,
  reverse paths, deduplication, five-minute expiry and retention of the
  previous snapshot on failure. S3 membership implies no dependency.
- [x] Updated the implementation plan, README, architecture, developer
  guide, changelog, [command reference](commands.md#read-aws-resources),
  package metadata, CI, release workflow and packaging tools.

### Results

Final checks exited 0. Earlier runs exposed an extra queued STS response
in the missing-bucket test and the old extra list in the archive checker.
The test fixture and package checks were corrected before rerunning.

| Check | Outcome |
| --- | --- |
| Python 3.12.7, `python -m pytest -q tests/test_aws.py tests/test_graph.py tests/test_kubernetes.py tests/test_organization.py tests/test_references.py tests/test_interactive.py tests/test_cli.py tests/test_diagnostics.py --tb=short --maxfail=3` | 187 passed, including 17 AWS cases |
| `ruff check .`, `ruff format --check .`, `mypy src/refshell` | Lint passed, 115 formatted files, 72 source files with no type errors |
| `python -m bandit -q -ll src/refshell/adapters/aws.py`, `python -m pip check` | No medium or high adapter findings, no broken requirements |
| `python -m build --no-isolation --outdir dist/1.2.0.dev0/packages`, `python tools/check_dist.py dist/1.2.0.dev0/packages` | 158 source and 88 wheel files inspected, SHA-256 sums written |
| `python -m twine check --strict` on both local archives | Both passed |
| Python 3.13.14, offline uv wheel install in a temporary environment outside the checkout | Core CLI 1.2.0.dev0 worked without Boto3 and returned missing_aws on explicit S3 selection. Installed the aws extra and pytest, 32 packages compatible, four selected AWS tests passed, 13 deselected. |

The new tests in `tests/test_aws.py` use Boto3 and botocore 1.44.23
with Stubber and blocked HTTP transport. `tests/conftest.py` isolates
AWS settings and disables instance metadata. No live IAM, profile,
credential helper, latency, hosted CI or other OS verification was done.
S3 owner and date are imperfect identity signals. An AWS policy update
can change the date, requiring manual review. See the command guide.
Earlier builds cannot read the new record kinds. Use a backup before
downgrading. Phase 15 Kafka remains pending owner instruction.

## 15 December 2026 · Interactive prompt update

Updated the Phase 11 specification, implementation plan, session welcome,
built-in command routing and shell guide. Starting `ref shell` now points
to help, clear and exit. The new `clear` command uses prompt_toolkit to
erase the visible display without launching a program or changing history,
saved references or session context. Terminal scrollback may remain.

Windows, Python 3.12. The pipe session test in `tests/test_interactive.py`
verified the welcome, screen erase, subsequent reference lookup, help
and exit using a test display. `python -m pytest -q tests/test_interactive.py
tests/test_router.py tests/test_dispatch.py` passed 32 tests. Ruff check,
format check (115 files) and mypy (72 source files) passed. All exited 0.
No separate terminal window was tested. The editable installation uses
the updated source. Existing distribution archives were not rebuilt.

## 15 December 2026 · Graph presentation

Updated `console.py`, command documentation and the Phase 7 plan.
Discovery and saved graph output now present a summary, numbered resources
with their aliases, and directed relationships with evidence below each
arrow. Empty results and stale evidence are explicit. Plain and redirected
output use simple headings. The JSON contract and traversal logic are unchanged.

Windows, Python 3.12. `python -m pytest tests/test_graph.py -q -k "panels or plain_graph or demo_paths"`
passed 4 tests, exit 0. The initial narrow test inherited TERM=dumb and
Rich used 80 columns. The corrected fixture exercised 42 and 88 columns,
plus plain output, control filtering, empty relationships, stale evidence
and existing JSON and traversal checks. Ruff check and format check passed
(115 files), mypy passed (72 source files). Tested via simulated terminals
and a temporary graph store. No standalone desktop terminal or release
build was run. Restart an open editable session to load the changes.

## 15 December 2026 · Resource Discovery tables

Updated the graph views in console.py and cli.py, the Phase 7 plan,
commands guide and tests/test_graph.py. The project and mode summary
now sits above resource and relationship tables with actual numeric
aliases, type badges, evidence and a completion line. Saved graphs have
their own heading and footer. Narrow displays stack fields. MERGE
conflict rules and JSON output are unchanged.

Windows, Python 3.12. The focused pytest selection in tests/test_graph.py
(`-k "panels or plain_graph or demo_paths"`) passed four tests, exit 0.
Verified 42 and 88 columns, plain and stale output, empty relationships,
JSON and dependency traversal. Ruff check, format check (115 files) and
mypy (72 files) passed with exit 0. Terminal checks used simulated
screens. No new wheel or standalone desktop terminal test.

## 15 December 2026 · MERGE conflict presentation

Updated console.py, cli.py, plan_text.py, the Phase 9 specification and
command guide. Terminal previews show requested mode, command count,
local or provider review, conflict reasons and a step table with purposes.
Only pending saved plans show local expiry and an apply command.
Blocked plans give guidance. Detailed approval, plain output and JSON
retain their existing contracts. No planning or execution rules changed.

Windows, Python 3.12. The 44-column preview initially split the apply
command across lines. It now starts on its own line in compact mode.
`python -m pytest -q tests/test_semantic.py -k "terminal_merge_preview or compact_preview or friendly_previews or approval_still or text_plan"`
passed six tests, exit 0, including simulated 44 and 106 column screens,
safe, blocked and reordered plans, saved plan lookup and approval details.
Ruff check, format check (115 files) and mypy (72 files) passed.
Used isolated data, no live provider or desktop terminal. The editable
install picks up the changes on restart. No new distribution was built.

## 15 December 2026 · Interactive MERGE approval

Updated console.py, the Phase 9 plan, command guide and tests/test_semantic.py.
The apply view shares the preview's order table, adds a source and status
header, conflict explanation and task cards with exact argument vectors,
effects, checks, dependency positions and evidence. The prompt displays
the original expiry and remaining seconds. The ledger still verifies
the approval phrase, expiry and single-use claim before execution.

Windows, Python 3.12. Ran `python -m pytest -q tests/test_semantic.py
-k "apply_terminal_review or approval_still or terminal_merge_preview or compact_preview or offline_plan_cli"`.
Seven tests passed, exit 0. Simulated 44 and 106 column terminals
declined and accepted plans in temporary projects. Verified reordered
dependencies and folder creation only after approval. Ruff check, format
check (115 files) and mypy (72 source files) passed. No live provider,
separate desktop terminal or package build was used.

## 15 December 2026 · Prompt visibility

Updated the shared prompt in interactive/session.py, CLI preference
handling, Phase 11 specification and shell guide. Every input now has
a blank line above it and a bold pink marker, with unstyled input.
Plain mode and NO_COLOR retain the spacing without the pink styling.
Windows Python 3.12, `python -m pytest -q tests/test_interactive.py
tests/test_prompt.py` passed 11 tests after using an isolated pipe and
dummy display for the headless runner. Ruff check, format check (115
files) and mypy (72 files) passed, exit 0. Actual color depends on the
terminal palette. No standalone desktop test or wheel rebuild.

### Timeline display update — 2026-12-15

Updated the terminal renderer, command guide and Phase 10 plan. The UTC
header counts dated events separately from pending Git changes. Added
status badges, a 12-row preview and coverage bullets. Plain and JSON
paths remain available. No data collection or permission changes.

Windows, Python 3.12. `python -m pytest -q tests/test_timeline.py` passed
11 tests. After refining the divider and shortening a long hint,
`python -m pytest -q tests/test_timeline.py -k panels` passed both
simulated widths (44 and 110 columns), including empty and populated
history. Final `ruff check .`, `ruff format --check .` (115 files) and
`mypy src/refshell` (72 files) passed. All final checks exited 0.
No desktop terminal visual check or wheel rebuild.

### Docker, AWS and Kubernetes terminal views (2026-12-15)

Updated the console, CLI and interactive dispatch for single-type lists,
empty selections, inspection panels and Docker restart previews. The new
infrastructure renderer uses supplied observations only. Docker restart
arguments remain complete. Mixed lists, logs, plain text and JSON keep
their existing formats. Updated the plan and command guide. Exported three
104-column SVG previews with fictional data and verified XML parsing.

Windows, Python 3.12. The first narrow test used a headless 80-column
fallback. Setting TERM explicitly in the test enabled the requested widths.
Final `python -m pytest -q tests/test_infrastructure_output.py tests/test_aws.py
tests/test_docker.py tests/test_kubernetes.py tests/test_interactive.py`
passed 59 tests including 44- and 106-column rendering. `ruff check .`,
`ruff format --check .` (117 files) and `mypy src/refshell` (73 files)
passed. All final checks exited 0. No live providers, desktop terminal
or release build tested.

### Interactive help refresh (2026-12-15)

Added a Rich guide in interactive/help.py and connected it to the session
loop. Included reference notation, quick start, nine groups, command
syntax and examples. The guide uses two columns at 120 or more terminal
columns. Detailed CLI help and command execution are unchanged. Updated
the plan, shell guide and interactive tests. Help needs no provider calls.

Windows, Python 3.12. `python -m pytest -q tests/test_interactive.py
tests/test_dispatch.py` passed 16 tests, including command coverage,
36/80/120/144-column layouts and plain and styled terminal rendering.
`ruff check .`, `ruff format --check .` (118 files) and
`mypy src/refshell` (74 files) passed. All checks exited 0.
Inspected the 134-column text rendering. No desktop terminal or wheel test.

### Help wording (2026-12-15)

Restored the five Basic idea bullets from the supplied screenshot and
indented wrapped lines. Added a wording regression test. On Windows
with Python 3.12, `python -m pytest -q tests/test_interactive.py -k help`
passed 8 tests. Ruff lint and formatting checks passed for both edited
Python files. No command behavior changed.

### Pin confirmation (2026-12-15)

Added pin_view.py and connected the CLI, console, interactive dispatch
and approved pin actions. Shared status badges and formatting with the
infrastructure views. Terminal confirmations use the saved alias, actual
properties, saved enrichments and supported follow-up commands. Rendering
does not query providers or execute suggestions. Updated the command guide
and plan. Added coverage for aliases, literal paths, status, stored Git
values, plain text and 46/128-column layouts in test_references.py.

Windows, Python 3.12. Final checks exited 0. Ruff check and format check
passed (119 files), mypy passed (75 files). The focused command
`python -m pytest -q tests/test_references.py tests/test_dispatch.py tests/test_infrastructure_output.py -k 'pin or plain_and_rich or dispatch or service_views'`
passed 11 tests with 40 deselected. Used simulated terminals and fixture
data. No desktop, live provider or release build check.

### Follow result display (2026-12-15)

Added follow_view.py and updated CLI, console and interactive dispatch
to preserve the requested source and save name for presentation. Added
a summary, responsive results table, mappings, partial warnings and
suggestions. Repository suggestions use show for the path because open
does not support git_repo. No new provider queries or automatic actions.
Updated the plan and command guide.

Windows, Python 3.12. Tests in test_follow_view.py and test_git.py cover
terminal widths, numeric and indexed references, warnings, duplicate
aliases, and plain output. The command
`python -m pytest -q tests/test_follow_view.py tests/test_git.py tests/test_docker.py tests/test_process.py -k follow`
passed 11 tests with 20 deselected. Ruff lint and format check (121 files)
and mypy (76 files) passed. All checks exited 0. Reviewed a 100-column
sample. Used a temporary Git repository and simulated terminals. No live
Docker engine, desktop terminal or release build tested.

### Enrichment results (2026-12-15)

Added enrich_view.py and updated CLI, console and interactive dispatch.
The Git and Docker displays show requested fields, update counts, error
details and next commands. Reused the pin footer and infrastructure badges.
Narrow windows use panels. Empty collections and failures have explicit
messages. Failed rows never display cached observations as fresh data.
Accepted spaces after commas and verified the screenshot command routes
to RefShell. Updated the plan and command guide.

Windows, Python 3.12. Tests in test_enrich_view.py and test_git.py cover
wide and narrow layouts, empty, failed and partial updates, literal names,
Git history and Docker ports. Final run of
`python -m pytest -q tests/test_enrich_view.py tests/test_git.py tests/test_docker.py tests/test_references.py tests/test_infrastructure_output.py -k "enrich or pin_confirmation or service_views"`
passed 11 tests, 65 deselected. Ruff check and format check (123 files)
and mypy (77 files) passed. All final checks exited 0. Used temporary Git
and fixture Docker data. No live Docker engine or desktop terminal tested.

### Completed merge display (2026-12-15)

Added merge_view.py and threaded transient task labels through the CLI,
console and interactive execution paths. Added status, aliases, recorded
timings, task references, paired previews, errors and inspection hints.
Preserved live output, approvals, journal retention and JSON. Updated the
command guide, plan and tests/test_merge.py.

Windows, Python 3.12. The focused command
`python -m pytest -q tests/test_merge.py tests/test_semantic.py -k "terminal_results or terminal_failed or readonly_journal or builtin_preview or offline_plan_cli"`
passed six tests, 59 deselected. Verified 50- and 126-column layouts and
matching preview heights at 106 columns. Ruff check and format check
(124 files) and mypy (78 files) passed. Final checks exited 0. Used
temporary projects and simulated terminals. No desktop or release build.

### Tag result display and multi-tag updates (2026-12-15)

Added tag_view.py and updated the CLI, console, interactive help and
execution, organization service and storage. Tag and untag show committed
tags, distinct counts, resource details and next commands. The new option
supports comma-separated additions or removals in a single transaction.
Existing member confirmation and single-tag JSON fields are retained.
Updated docs/commands.md, the plan and tests/test_organization.py.

Windows, Python 3.12. The initial organization selection covering labels,
tags, bulk confirmation and identity rechecks passed 14 tests. The final
`python -m pytest -q tests/test_organization.py tests/test_interactive.py -k "terminal_tag or multi_tag or bulk_limit or help_covers"`
passed 5 tests, including simulated 48- and 144-column terminals, duplicates,
removals, validation and rollback. Ruff check, format check (125 files)
and mypy (79 files) passed. All reported checks exited 0.
No desktop terminal test or release build.

### Related command output (2026-12-15)

Added result_view.py and integrated shared terminal formatting into the CLI,
console, shell dispatch, session, intent and engine. Covered reference
details and launch requests, lists, collections, tag queries, notes,
metadata, command results, resolution, graph traversal, AI previews,
tracking, privacy, saved plans, folder commands and diagnostics.
Shared Git and Docker observation formatting across infrastructure,
enrichment and inspection. Updated the command and shell guides and plan.
Added tests/test_result_view.py. No automatic next actions or new provider
requests. Raw streams, approval flow, stored data and JSON remain separate
from display formatting.

Windows and Python 3.12. The focused pytest selection for result views,
CLI, graph, references, infrastructure, timeline, dispatch, semantic plans,
shell, run, capture, organization and AI passed 42 tests, 255 deselected.
After sharing observation formatting, the focused enrichment, inspection,
infrastructure and listing selection passed 8 tests, 54 deselected.
Ruff check and format check (127 files) and mypy (80 files) passed.
All final commands exited 0. Terminal widths included 46 and 130 columns.
Used temporary projects, mocked launches and offline AI examples. No live
cloud, container, desktop editor, release build or full-suite checks.

## 2026-12-15 - Offline inspection requests verified

Updated the Phase 11 local matcher and shell guide. The dispatch regression test
covers direct and polite inspection, the specific inpect typo, quoted, named
and numeric aliases, a missing target and an unknown reference. The existing
inspect operation handles lookup and validation. Tests used temporary resources
and blocked cloud interpretation. No live provider calls were needed.

Windows virtual environment checks passed (exit 0).
- python -m pytest -q tests/test_dispatch.py tests/test_intent.py tests/test_router.py --tb=short --maxfail=2 (29 passed)
- ruff check . and ruff format --check . (127 files already formatted)
- mypy src/refshell (80 source files clean)

Full suite and other platforms were outside this focused check.

## 2026-12-15 - Conversational inspection and Groq routing

Verified "you have to inspect @2" locally and through the approved interpreter
with a simulated Groq provider. Updated the language matcher, provider guidance,
shell guide and plan. Dispatch and intent tests cover the exact wording, opaque
target substitution and equality with direct inspection. No live key configured
in the test environment. Live Groq availability and other platforms unverified.

Windows venv checks exited 0. python -m pytest -q tests/test_dispatch.py
tests/test_intent.py tests/test_router.py --tb=short --maxfail=2 passed 29 tests.
ruff check . passed after wrapping a long message, ruff format --check . passed
for 127 files and mypy src/refshell passed for 80 source files.

## 2026-12-15 - Conversational resource reads and optional AI review

Implemented and verified local requests with extra words and punctuation,
including "just inspect @2 now". Updated interactive routing, language,
context, intent and session startup, AI consent and provider instructions,
the implementation plan and shell guide. Unrecognized interactive requests
can offer a single filtered Groq review. Consent precedes key entry. Native
and direct commands retain explicit routes. Model operations remain read-only.

Windows virtual environment checks exited 0.
- python -m pytest -q tests/test_dispatch.py tests/test_intent.py tests/test_router.py tests/test_context.py tests/test_interactive.py tests/test_prompt.py --tb=short --maxfail=3 (54 passed)
- ruff check . (passed), ruff format --check . (127 files already formatted)
- mypy src/refshell (80 source files clean)

Added tests in dispatch, intent and router for paraphrases, ambiguity, negation,
program collisions, dependency direction, redaction, consent and simulated
Groq responses. No live provider call, full suite or other OS verification.
Live model accuracy remains unverified.

## 2026-12-15 - AI approval input verified

The shared AI prompt in console.py now shows the exact approval phrase on its
own line and accepts one optional pair of matching single or double quotes.
Updated the intent consent message, shell guide and implementation plan.
The complete code, 120-second deadline and terminal checks remain required.
Added input tests in tests/test_ai.py for quoted, plain and invalid replies.

Windows venv checks exited 0.
- python -m pytest -q tests/test_ai.py tests/test_intent.py -k "approval or hidden_prompt or interactive_groq_offer or model_is_scoped" --tb=short --maxfail=1 (12 passed, 50 deselected)
- ruff check . passed, ruff format --check . verified 127 files, mypy src/refshell verified 80 files.
No live API calls or full suite run. Provider responses were simulated.

## 2026-12-15 - Keyless English requests verified on Windows Python 3.12

Local grammar and a bundled nearest-example classifier now precede optional
cloud fallback. The classifier uses 21,719 static, quantized English vectors
derived from MiniLM and can only propose supported reads. Normal requests
require no key, optional libraries, server or download. Unresolved requests
stay offline unless a provider is explicitly selected and consent is granted.
The classifier can abstain or misclassify unfamiliar wording. It does not
provide open-ended generation. Existing write approval rules are unchanged.

Updated interactive intent, language, router, semantic and session modules,
AI fallback, packaging, model attribution, offline generator, archive check,
README, implementation plan, shell and development guides. Added keyless
tests, adjusted fallback tests and added installed-package smoke coverage.

All final checks exited 0 in the Windows virtual environment.
- python -m pytest -q tests/test_keyless.py tests/test_evaluation.py tests/test_release.py tests/test_intent.py tests/test_dispatch.py tests/test_context.py tests/test_router.py tests/test_prompt.py tests/test_interactive.py --tb=short --maxfail=2 (70 passed, including the 142-case evaluation)
- ruff check . passed, ruff format --check . (130 files), mypy src/refshell (81 files)
- python -m build --no-isolation --outdir dist/keyless/packages and python tools/check_dist.py dist/keyless/packages (175 source files, 99 wheel files)
- Installed the wheel with pip --no-index --no-deps --target in an isolated
  package directory using existing core dependencies. Five CLI requests
  matched direct output in a temporary workspace with provider keys removed
  and torch, numpy, openai, langgraph and httpx imports blocked.

No live cloud requests, package publication, full suite or other OS checks.


English command coverage verified on Windows. Extended local matching, session controls, typed plans and approvals. Added command-tree checks, temporary Git execution and simulated AWS/Kubernetes tests. Focused pytest run passed 72 tests including the 142-case evaluation. Ruff check and format passed for 132 files and mypy passed for 82. No live infrastructure or cloud calls. See docs/shell.md for examples and limits.

## 2026-12-19 - GitHub README

Rewrote README.md for prospective users with the project motivation, ten core
feature families, source installation, interactive and standalone examples,
Docker/AWS/Kubernetes prerequisites, local and optional cloud interpretation,
tech stack, architecture diagram, recorded demo and supporting documentation.
The GitHub repository URL remains a clearly identified placeholder because
there is no configured Git remote. No version or code changes were required.

Verification in the existing Windows Python 3.12 environment:

- All 14 relative document and image paths checked successfully.
- `python -m refshell --version` returned `1.2.0.dev0`.
- `python -I examples/demo-project/replay.py` exited 0, including the expected
  failing diagnostic example and declined destructive request.
- `python -m build --wheel --no-isolation --outdir .cache/readme-verification`
  built the wheel successfully. `twine check --strict` passed.

No publication, live cloud calls or live infrastructure tests. Installation
from the future GitHub URL has not been independently verified.

### Unified help guide — verified locally

Root CLI help and interactive help flags now use the grouped guide. Added
terminal usage and global flags. JSON and subcommand help retain parser output.
Added regression tests for CLI aliases and prompt input including `ref --help`.
On Windows in the project virtual environment, `python -m pytest -q tests/test_cli.py
tests/test_interactive.py -x` reported 32 passed. Ruff check and format --check
passed on the five changed Python files. Both `ref --help` and
`python -m refshell --help` displayed RefShell Help. No release uploaded or
external installations changed. Other operating systems were not tested.

### PyPI installation guide for 1.2.0

Added PyPI installation, upgrades, optional extras, troubleshooting and a
folder-based quick start to README.md. Kept source installation separate.
Windows smoke test exited 0 using the local 1.2.0 wheel installed with
`pip install --no-index --no-deps --target` in a temporary directory with
existing dependencies and isolated REFSHELL_HOME. Verified version 1.2.0,
RefShell Help, pin, show, inspect and list. The live PyPI page was inaccessible
to the browser. No public download, upload or interactive session tested.

### GitHub Actions — doctor terminal regression

All six jobs in run 50482103972 failed at pytest. Reproduced the reported
`test_terminal_and_plain_preference` failure on Windows with TERM=xterm-256color
and NO_COLOR=1. Rich emitted ANSI bold even with colors disabled. Doctor now
disables ANSI styling in that mode while keeping the diagnostics table.
The regression test sets TERM explicitly. No CI checks were disabled.

After the fix, `python -m pytest -q tests/test_cli.py --tb=short` passed 16 tests,
Ruff check and format passed on both Python files, mypy passed 82 source files
and git diff --check passed. Full runs launched before the edit are not
post-fix verification. The development environment has optional SDKs, so the
core-only smoke test's missing-package assertion failed there. Hosted matrix
verification awaits a new push.

### GitHub Actions — diagnostic paths and combined verification

The supplied macOS log reported two failures, 434 passes and 78 skips. In
addition to the doctor regression above, the diagnostic parser test assumed
Windows drive paths were local on every OS. Added explicit PureWindowsPath
and PurePosixPath cases and documented the existing rejection of foreign
drive paths. No file access restrictions changed.

On Windows, `python -m pytest -q tests/test_cli.py tests/test_locations.py
--tb=short` exited 0 with 23 passed. Ruff check and format --check passed
across the repository. Git diff --check passed with line-ending warnings.
Earlier full runs started before the fixes completed with 514 passed and
437 passed / 77 skipped (optional imports blocked), respectively. Native
macOS, Linux and the hosted matrix still require a new CI run.

### Local-only security document

Removed the tracked security document from the index, source manifest and
archive allowlist. Updated links. On Windows, git check-ignore matched the
root rule, Test-Path returned True and git diff --check passed. No archives
were rebuilt, published or removed.
