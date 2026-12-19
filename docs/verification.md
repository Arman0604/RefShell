# RefShell 1.0.0 local verification

14 December 2026 · Windows 11 x64 · Intel64 Family 6 Model 140 Stepping 2
· 8 logical CPUs · Python 3.12.7 and 3.13.14

## Acceptance evidence

The Windows Python 3.12 run passed 405 tests. Line coverage was 89%
overall and 94% for src/refshell/core. The Python 3.13 environment initially
passed 347 tests and skipped 58 optional provider tests. After installing
the AI extra, all 123 tests across the four affected modules passed on
3.13, including those 58. The rerun overlaps the first run.
All five clean installs and 50 offline README examples passed on 3.12.
See [the run log](progress.md) for commands and exclusions. These tests
do not measure live model performance.

- Nine migration tests used real SQLite databases at each earlier schema
  version, made consistent backups, preserved alias identity and numbering,
  and checked the original backup version and integrity after migration.
- Additional checks rejected a Windows junction in the data home and
  tested literal SQL-like strings, subprocess key filtering, cookie and
  bearer redaction. Existing tests exercise stale IDs, profile and context
  changes, missing files, bounded output, command injection, forged model
  responses, concurrency, interruption and approval replay.
- The offline interpretation dataset covers 142 scenarios with 141 distinct
  phrases. The same follow-up can require clarification or resolve to a
  valid prior collection. All 96 operation and argument checks, 37
  abstentions and nine direct-route decisions passed. Routing does not
  dispatch commands. Execution denial was tested separately. There was no
  live model call, billable evaluation or measured model accuracy.
- The demo replay checked all 17 command exits in a disposable Git project.
  An intentionally failed check and a denied action were expected.
  The [recording](demo.gif) contains ten selected real outputs. Its paths
  and timing are adjusted for sharing.

## Security review

The initial dependency audit reported pip 24.2 and setuptools 83.0.0.
The two development environments now use pip 26.3.1 and setuptools 84.2.1.
The project requires setuptools 84.1 or later within the 84 series.
The repeat pip-audit checks found no known vulnerabilities in the installed
third-party dependencies. The local editable project has no advisory index
entry in those checks. Source review and the test suite cover it separately.

The initial Bandit medium findings were a query that interpolates only
placeholder punctuation and two Compose wildcards used as data. Values
remain bound to SQL parameters. The manifest parser never opens a socket.
Those narrow cases are annotated in source. The medium-and-higher gate
passed. The full informational scan still reports 30 low findings covering
23 assertions, five subprocess imports or direct calls, and two token
or command literals. The command runner passes argument arrays without
a shell. Assertions narrow internal types and invariants. They do not
stand in for approval. Local data, tools and external processes still
need protection. Review [the security policy](../SECURITY.md).

## Performance baseline

Run `python -I benchmarks/baseline.py` in an installed development
environment. The first call warms each case. Values below use wall time
and nearest-rank p95. Peak memory comes from a separate tracemalloc run
and covers only Python allocations in the measuring process. In particular
the CLI subprocess memory is excluded. The two test suites were active
during the measurements. Recheck on an idle machine for a release comparison.

| Scenario | Runs | Median ms | p95 ms | Peak Python MiB |
| --- | ---: | ---: | ---: | ---: |
| Lookup @9999 | 100 | 5.73 | 7.89 | 0.01 |
| List 50 at offset 5000 | 20 | 19.72 | 26.27 | 0.09 |
| CLI version in new process | 7 | 769.72 | 886.15 | 0.00 |
| Execution window of 60 seconds | 20 | 14.51 | 18.68 | 0.10 |
| Graph traversal | 7 | 364.90 | 481.19 | 18.69 |
| Two 200 ms children, sequential | 7 | 783.39 | 886.74 | 0.29 |
| Two 200 ms children, parallel | 7 | 516.98 | 552.82 | 0.31 |

The lookup, page and timeline workloads used 10,000 numbered capture
records and 10,000 journal entries. The timeline query returned 60 events.
Graph traversal used 10,000 nodes and 30,000 directed edges with cycles.
The execution benchmark uses the runner directly with controlled sleeping
children and verifies their measured intervals. The CLI retains its
normal policy for unknown programs. A separate barrier test verifies
parallel progress and distinct streams.

## Artifact integrity

Use [the release guide](release.md) for installation and verification.
The source archive includes the demo, tests and benchmark. The wheel
contains the runtime package, migration SQL, license and metadata.
Both passed Twine strict validation and content checks. Three exact
malformed URL fixtures in two test files are explicitly allowed.
No generic exemption for tests is used. This local review cannot certify
a package free of defects, secrets or vulnerabilities.

No public tags, releases, uploads or attestations have been created.
Windows checks cannot establish macOS or Linux compatibility. The hosted
CI matrix and manual Docker workflow have not been run in this checkout.
