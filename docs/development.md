# Developing RefShell

Use an isolated Python 3.12 or 3.13 environment. The [README](../README.md)
shows installation steps. The console entry point and `python -m refshell`
both invoke `refshell.cli.main`. Run global options before the subcommand.

## Commands

| Invocation | Behavior |
| --- | --- |
| `ref`, `ref --help` | Show command help without loading configuration or probing tools. |
| `ref --version` | Read the installed package version. |
| `ref doctor` | Show the Python version, config status, tools and optional Python packages. |
| `ref --json doctor` | Return one JSON object with a UTC observation time and checks. |
| `ref --debug doctor` | Include the exception class on error. Arguments, paths and tracebacks stay private. |

A JSON response contains `schema_version` (currently 1), `ok`, `data`,
`warnings` and `error`. On failure, `error` contains
`code` and `message`. A failed child retains its result in `data`. Partial results keep per-member rows. Other
failures return null data. Text errors go to stderr. See the [command guide](commands.md)
for exit codes. Missing optional tools do not fail diagnostics.

## Local settings

RefShell uses the per-user data and config directories from platformdirs.
Set `REFSHELL_HOME` to an absolute directory to use it for both. RefShell reads
an optional UTF-8 `config.toml` up to 64 KiB.

```toml
plain = true
editor = "code"
open_limit = 20
```

The `open_limit` setting controls how many editor requests RefShell may
send at once without an extra prompt. It accepts integers from 1 to 1000.
Use a VS Code-compatible launcher for file locations.

The default for `plain` is false. The editor can be a trusted program name
on PATH or an absolute executable path without arguments. The default is
`code`. The [command guide](commands.md) explains storage and launcher behavior. A terminal shows a Rich diagnostics table by default.
Redirected output is always plain. Unknown keys or invalid values fail
validation. Keep credentials out of this file. Neither help nor diagnostics
creates a home directory, database or settings file.

## What diagnostics check

Use a trusted PATH. Detection searches absolute entries and excludes the
working directory. With Docker installed, RefShell reads the effective host
override or runs `docker context inspect` with a fixed format and a three-second
timeout to read local metadata. Windows batch launchers are never invoked.
The local check looks for a named pipe or Unix socket. It skips remote
endpoints and makes no engine API request. A visible endpoint cannot establish
readiness. Git, kubectl, VS Code and Node are located without launching them. Optional
packages are checked through distribution metadata. No API key is required.

The `ai` extra enables cloud discovery through Groq or OpenAI.
Offline preview and impact analysis use only core dependencies.
The `track` extra is reserved for a later phase.

## Reproduce the checks

Install the AWS extra with `python -m pip install -e ".[aws]"` and run
`python -m pytest tests/test_aws.py`. The tests use botocore Stubber,
temporary AWS configuration paths and blocked SDK transport. No personal
AWS profile or live account is needed. Core-only installations skip the
SDK-dependent cases. Diagnostics reads package metadata only.

Ordinary pod tests use a fake launcher. To test a trusted kubectl executable
against the loopback fixture in PowerShell, run

```powershell
$env:REFSHELL_TEST_KUBECTL = (Get-Command kubectl.exe).Source
python -m pytest -q tests/kubernetes_integration.py
```

The fixture supplies a temporary kubeconfig, user home, API server and
RefShell store. It requires no cluster, credentials or provider key.

From the repository root with the development environment active, run

```text
python -m pytest --cov=refshell --cov-report=term-missing
ruff check .
ruff format --check .
mypy src/refshell
python -I tests/smoke_install.py
python -m build --no-isolation
```

The smoke script expects a core or development install without optional extras.
It invokes both entry points from a temporary directory with tools hidden
and an isolated home. It pins a directory, looks it up from a second working
directory, saves a listing and runs a Python child with an indexed reference.
It then verifies tagging, annotations, selection, snapshots and captured
output across CLI processes. The core install includes psutil for local
PID inspection. Git and Docker use separately installed executables.

The regular suite uses temporary Git repositories, the test process and
simulated Docker responses. The optional `python -I tests/docker_integration.py
--disposable-engine` check needs a dedicated local Docker engine running
Linux containers with `busybox:1.37` already cached. It creates, restarts,
removes and recreates a uniquely labeled fixture to verify stale references.
It checks engine identity, label and full ID before removing each fixture.
Do not use a shared or production engine.

To check the wheel from PowerShell, use a fresh environment.

```powershell
python -m venv .venv-wheel
$wheel = (Get-ChildItem -Path dist -Filter refshell-1.0.0-*.whl).FullName
.\.venv-wheel\Scripts\python.exe -m pip install -c constraints-dev.txt $wheel
.\.venv-wheel\Scripts\python.exe -I tests/smoke_install.py
```

The CI workflow repeats these checks on Windows, Linux and macOS for both
Python versions. It has read-only repository access and no publication step.
To refresh development pins, use `uv pip compile pyproject.toml --extra dev
--universal --no-annotate --no-header --output-file constraints-dev.txt`.
Review the differences and run the checks before accepting changes.

## Graph development

The core install includes PyYAML for bounded manifest parsing and NetworkX
for in-memory traversal. SQLite migration 006 adds versioned project
snapshots, graph nodes, relationships and evidence. Discovery records
observations in a short transaction after reading the project. Each
project has one current snapshot. Keep observation, inference and
declaration separate when adding providers.

Run `python -m pytest -q tests/test_graph.py tests/test_storage.py` for
the focused suite. The tests use temporary projects and homes. The Node
test, when Node is available, starts the bundled native demo process
with an ephemeral loopback listener and restricts discovery to its PID.
Docker tests use simulated local responses. Tests do not start containers
or send requests to an AI provider.

To exercise process discovery manually, change to `examples/graph_demo`
in a separate terminal and run `node backend.js`. From the project root,
run `ref graph discover --project ./examples/graph_demo` within one minute.
The listener exits automatically. The optional `--connect` argument to the
Node fixture is intended only for isolated demo services already provisioned
on the two loopback ports in `config.json`. The supplied Compose example
expects `REFSHELL_DEMO_PASSWORD` for PostgreSQL at startup. Graph discovery
does not start Compose, resolve environment variables or require this value.

## Optional AI workflow

Install with `python -m pip install -c constraints-dev.txt -c constraints-ai.txt -e ".[ai]"`.
Keep a separate core-only environment for `tests/smoke_install.py`.
CI adds the AI extra after checking the core wheel. Regenerate the
optional constraints with `uv pip compile pyproject.toml --extra ai
--universal --no-annotate --no-header --constraint constraints-dev.txt
--output-file constraints-ai.txt`.

Run `python -m pytest -q tests/test_ai.py tests/test_semantic.py` in the AI environment.
The suite uses temporary projects, an injected provider and the actual
SDK with an in-memory HTTP transport. It needs no credentials or network.
Run `python -m pytest -q -s tests/test_ai.py -k golden` to display
fixture metrics. The scripted omission measures whether the evaluation
detects missing edges. These tests cannot estimate hosted model quality.

The [LangGraph workflow](https://docs.langchain.com/oss/python/langgraph/graph-api)
has five nodes for inventory, source selection, scoped runtime lookup,
proposal and verification. Both cloud adapters use fixed endpoints,
no tools or retries and disabled tracing. The [OpenAI adapter](https://developers.openai.com/api/docs/guides/structured-outputs)
uses Responses with `store=False`. The [Groq adapter](https://console.groq.com/docs/structured-outputs)
uses strict JSON schemas through the chat completions endpoint, an
isolated HTTP client and a 64 KiB response limit. Both run the same
local evidence validation. The maximum is 24 signals, two requests, 16 KiB of
estimated input across both calls including schema and instruction
allowances, 1536 output tokens per call, 12 proposals and 15 seconds
per request within a 32-second workflow. Input accounting uses bytes,
not exact provider billing units. User prompts and local graph scans
are separate. Evidence is rechecked before sending and saving. New
links and citations share one transaction guarded by the current run ID.

## MERGE conflict planning

Migration 007 adds the local plan ledger. The stored JSON covers the
scoped task specifications, graph references, manifest digests, dependencies,
result settings and expiration. Its SHA-256 digest is the full plan ID.
The approval transaction checks the serialized body and transitions one
pending plan to running. The runner checks identity and preconditions
again before each start. No locks are held while calling a model, waiting
for approval or running tasks. A running plan cannot be claimed again.

The conflict and schedule agents use the same provider settings and time
limits as discovery. Only locally registered tasks enter review. The
model receives numbered effects, including shared container availability.
It must identify the supported hazards and return a complete step order.
The allowed schedule is a set of independent parallel steps or a chain
respecting every local prerequisite. The local planner alone constructs
the executable arguments, including the bounded health poll.

Run `python -m pytest -q -s tests/test_semantic.py -k labelled_pairs`
to display the local rule benchmark. Docker observations and agent
responses are synthetic. The optional Git and Node checks run in a
temporary copy of the example. The digest pinned in
`execution/effects.py` covers the bundled test with LF line endings.
Review the test code before updating that digest.

## Timeline development

Migration 008 adds a deduplicated identity and time index and a view
over existing execution records. Each query verifies the worktree and HEAD,
reads Git outside the SQLite transaction, then records first observations.
Recheck reachability on every query to avoid showing commits from a previous
branch. Git directory queries use `--since-as-filter` and `--until`. Older
Git can fall back to a bounded log and local date filtering. File queries
trace parents in topological order before applying the window so a later
rename or a backdated commit cannot break the chain.

Run `python -m pytest -q tests/test_timeline.py tests/test_storage.py tests/test_git.py`
with local Git installed. The fixtures use isolated homes, disposable worktrees
and a local shallow clone. AI, Docker and a watcher are unnecessary.

## Foreground tracking

Install `.[dev,track]` to run the real Watchdog cases. Migration 009
keeps SHA-256 content blobs and their references in one SQLite transaction.
The foreground worker claims a per-project lease, scans outside the database
transaction and validates its lease again before each write. Watchdog polls
a filtered directory tree. Notifications wake the inventory scan and a
burst above 256 notifications marks a gap. Reconciliation runs at least
every five seconds when idle. Unchanged files reuse metadata between full
content checks about a minute apart. A final scan runs on Ctrl-C.

Use `python -m pytest -q tests/test_tracking.py` for the isolated watcher,
history, retention and privacy cases. The core smoke test still runs
before installing Watchdog in CI. See [tracking limits](commands.md#file-tracking).

## Implementation references

See [Typer callbacks](https://typer.tiangolo.com/tutorial/commands/callback/),
[Python packaging](https://packaging.python.org/en/latest/tutorials/packaging-projects/)
[Git status](https://git-scm.com/docs/git-status),
[Git revision verification](https://git-scm.com/docs/git-rev-parse)
and [Docker context inspection](https://docs.docker.com/reference/cli/docker/context/inspect/).

## Offline English model

The packaged english.vec file holds 21,719 MiniLM-derived static English word
vectors. The classifier ranks read-only examples by cosine similarity of
pooled vectors. It abstains on weak or close matches. This is a small intent
classifier with limited vocabulary and word-order sensitivity. No request
text is retained for training. See src/refshell/interactive/MINILM-LICENSE.txt.

To regenerate only, use a separate environment with CPU PyTorch (tested with
2.13.0) and NumPy. Run python tools/build_vectors.py SNAPSHOT with the
local all-MiniLM-L6-v2 snapshot identified in that script. The builder checks
the input hashes. Normal wheel and source builds use the included vectors.
