# RefShell architecture

```text
PowerShell / Bash / ref>                 ref ask
          |                                 |
       router                         intent catalog
          |                           local validation
          |                                 |
          +--------- typed operations ------+
                            |
                approval and revalidation
                            |
          +-----------------+------------------+
          |                 |                  |
    OS adapters      SQLite store        MERGE scheduler
          |                 |                  |
 Git, Docker, files   fixed identities    separate streams
 processes, kubectl   dated evidence      result records
```

Typer exposes the CLI. The prompt uses prompt_toolkit, the same commands
and a session-scoped working directory. Direct commands use portable
argument parsing. For English requests, the deterministic grammar handles
known phrases. The optional LangGraph fallback receives a bounded catalog
and returns a typed choice. The model has no launcher or database handle.

The store maps aliases to immutable resource identities and collections to
ordered member IDs. Connections are short lived. Changes and single-use
claims are transactional. Commands and provider calls run outside the
database lock. Plans bind the reviewed inputs and expire. A changed
resource requires review again.

The Kubernetes adapter reads selected fields through a native kubectl
launcher. It checks the current context before and after a query and
explicitly sets the context and namespace on each get. The saved UID
prevents a replacement pod inheriting an alias. Graph scans include
only named pod references supplied by the user. A declared pod image
has its own type so it cannot become a local Docker execution target.

The optional AWS adapter loads Boto3 on explicit remote reads. It pins
regional identities with account fingerprints and checks STS before and
after successful queries. Only selected fields reach the CLI and store.
AWS network nodes describe configuration in a snapshot. They do not
authorize live operations. The graph never links workloads solely by
matching a name, region or network.

Graph discovery stores evidence in SQLite. NetworkX builds a temporary
traversal view. Declarations, observations and hypotheses carry different
weights. A port match alone proves no dependency. The timeline combines
reachable Git commits, saved executions and recorded tracker events.
Local calendar windows convert to UTC. Coverage gaps remain visible.

See [command contracts](commands.md), [prompt behavior](shell.md) and
[security and privacy](../SECURITY.md).
