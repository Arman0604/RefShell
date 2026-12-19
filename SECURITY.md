# Security and privacy

## Report a problem

Contact the project maintainer privately through the channel that supplied
the package. Use a private vulnerability report on the project repository
if the maintainer has enabled it. There is no public security mailbox yet.
Include the version, OS, minimal synthetic reproduction, expected behavior
and observed effect. Keep credentials, local databases, repository contents
and sensitive terminal transcripts out of issues. Revoke any exposed key
with its provider. The initial maintenance target is the 1.0 series.

## Trust boundaries

| Boundary | Controls and remaining risks |
| --- | --- |
| Programs | Typed arguments, option checks on expansion, verified executables and no shell interpolation. Direct commands and legitimate tools can still change data or run project code with your permissions. Trust the tools, PATH and working directory. |
| Files | Local identity checks, bounded directory reads, link checks at scoped boundaries and file descriptor checks for scanned inputs reduce path substitution. Concurrent replacement and filesystems without strong identity remain risks. |
| Git, Docker and processes | Check worktree, commit, engine scope, full IDs and process creation time. Some data needs additional privileges. A running service may still be unhealthy. |
| Agent requests | The intent model selects a restricted read operation and opaque candidate. Local policies validate references and evidence. Mutations and execution require reviewed, expiring, single-use approvals. Review each dependent target. Declining later leaves completed actions in place. |
| Cloud | No provider call at startup. A provider and explicit consent are required for cloud analysis. Filtered phrases or limited evidence may leave the computer. Redaction is best effort and the provider may charge for requests. Never include a secret in a prompt. |
| Storage | SQLite uses parameter binding and short transactions. Use a private, local, non-shared data directory with OS access controls. Windows inherits parent ACLs. The store and backups are unencrypted. |
| Availability | Command streams are bounded. Timeouts and interruption stop managed work where possible. Detached descendants and external effects can remain. |

## What persists

Run `ref doctor` to review settings. The default data location comes from
platformdirs. An absolute REFSHELL_HOME overrides it. The database is
`store/refshell.sqlite3` below that directory. Aliases, paths, annotations,
captures, plans and evidence can reveal project details. The tracker is
foreground only. Use metadata-only mode unless text storage is essential.
Use `ref privacy inspect .` and review `ref privacy purge .` for tracker
data. Purging tracker history does not erase other records or backups.
Forgetting an alias does not erase its underlying identity or saved data.
Shell history defaults to memory and supports opt-in filtered storage.
See [the prompt guide](docs/shell.md) for clearing history.

Avoid credentials in command arguments, URLs, notes, captured output and
project files. The launcher filters GROQ_API_KEY, OPENAI_API_KEY,
LANGSMITH_API_KEY and LANGCHAIN_API_KEY. Other environment variables can
still reach children. A child running as you may access your files.
No telemetry or always-on service is required.
