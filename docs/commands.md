# Working with references

Use `ref` or `python -m refshell` in an installed environment. Put global
options before the command. Quote every reference in PowerShell.

Start [the interactive prompt](shell.md) with `ref shell`. Inside the prompt
you can omit `ref` and use references directly. To review a request from
PowerShell, try `ref ask "project changes 2h" --dry-run`.

## Reading command results

In an interactive terminal, follow the suggestions in the Next panel.
For example, after `pin README.md --as guide`, try `inspect @guide`.
The panel uses your selected alias. `open @guide` reports the launch
request. RefShell cannot tell whether the editor finished opening the file.
Stored enrichments include observation times. Use `enrich` for a fresh read.

Lists and collections use tables in wide windows and labeled panels in
smaller windows. For a saved group, `inspect @team` shows the members and
`inspect @team[0]` shows the first one. Tag searches, annotations, resolved
locations and captured results use the same reference and status labels.
Graph paths show direction, distance and certainty. AI previews identify
what would be shared. Tracking views distinguish retained observations
from missing history and label deletion previews.

Command streams and `show @check.stdout` or `show @check.stderr` remain
unformatted. Use `--json` before the command for structured data. Redirect
output or enable `plain = true` to use the text format without panels.

## Pin a resource

A successful interactive pin shows the saved alias, resource ID, details
and status. The suggested commands use the alias you just saved. Git or
Docker enrichments reflect earlier observations. Use `enrich` to refresh
them. Pinning does not run the suggested commands.

```powershell
ref pin . --as project
ref pin ./README.md --as guide
ref pin tool:python --as py
ref pin 'https://example.org' --as site
ref list
ref --json inspect '@guide'
ref show '@project.path'
```

A new resource receives a permanent number, even when you supply a name.
Omit `--as` for just a number. Use the actual number shown by `ref list`.
For example, `ref pin '@1' --as backup` adds a name to the resource at
`@1`. Names start with an ASCII letter and contain at most 64 ASCII letters,
digits, underscores or hyphens. Names ignore case and retain display spelling.

A name collision fails unless you pass `--replace`. Reassigning a name leaves
the original resource and its other aliases intact. `ref forget '@backup'`
deletes just that alias. Forgetting a number retires it permanently. The
underlying files and stored resource records remain. Re-pinning a resource
reuses its existing number if present.

`list` shows resources with at least one alias, including stale entries.
The default page size is 100. Use `--limit` (1 to 1000) and `--offset`.
The display index is separate from the saved aliases in the aliases column.

## Properties and snapshots

| Resource | Public properties |
| --- | --- |
| File, directory | `path`, `name`, `size` in bytes from the filesystem, `modified_at` in UTC |
| File location | `path`, `name`, `line`, `column`, `size`, `modified_at` |
| Executable | `path`, `name` |
| URL | `url`, `host` |
| Collection | `count` |
| Git worktree | `path`, `branch`, `changes` |
| Git commit | `path`, `hash`, `subject`, `timestamp` |
| Compose service | `name`, `project` (stored declaration) |
| Git change | `repository`, `hash`, `path`, `previous_path`, `change` |
| Timeline event | `event_id`, `source`, `source_id`, `occurred_at`, `summary`, `status` |
| Local endpoint | `protocol`, `host`, `port` |
| Process | `pid`, `create_time`, `name`, `executable`, `cwd`, `endpoints`, `coverage`, `unavailable` |
| Container | `id`, `context`, `name`, `image_id`, `image`, `status`, `published_ports` |
| Image | `id`, `context`, `name`, `image_tags` |
| Command result | `status`, `exit_code`, `stdout`, `stderr`, `cwd`, `started_at`, `ended_at`, `duration_ms`, `timed_out`, `truncated`, `operation` |

`show` displays the resource or a selected scalar value. Use `--json inspect`
for structured fields such as changes, endpoints and port mappings.
Collection inspection includes ordered member IDs. Directory sizes
are filesystem metadata and do not include recursive content totals.

```powershell
ref ls '@project'
ref ls ./src --save '@files'
ref show '@files.count'
ref show '@files[0].path'
```

A plain listing makes no new references. Saving creates a snapshot and
stores member identities in one transaction. Entries sort by name ignoring
case with a spelling tie-breaker. Indexing starts at zero. The listing
excludes symlinks, junctions and special files. Limit each directory to
1000 entries. Use `--save '@files' --replace` to take a new snapshot.
Membership stays fixed while file metadata is read live.

## Select and group resources

```powershell
ref ls ./src/refshell --save '@package'
ref select --from '@package' --type file --name '*.py' --save '@modules'
ref group create '@review' --from '@modules'
ref inspect '@review'
ref show '@review[0]'
```

Without `--from`, selection searches the stored resources with at least one
alias, in creation order. When filters narrow the type to just containers
or just images, it queries the current local Docker engine instead.
Selecting just pods queries Kubernetes in one namespace.
Selecting just `ec2`, `rds` or `s3` queries one AWS region.
Use `--from '@collection'` to filter a snapshot in its existing order, or
`--from '#tag'` to filter a live tag query. Only individual resources match.

- `--type` accepts `file`, `directory`, `url`, `executable`, `container`, `image`,
  `git_repo`, `git_commit`, `git_file`, `endpoint`, `process`, `file_location`,
  `compose_service`, `pod`, `pod_image`, `ec2`, `rds`, `s3`, `aws_subnet`,
  `aws_vpc`, `timeline_event` and `command_result`.
- `--name` matches a basename, URL host, Docker or process name, worktree
  name, commit hash, capture operation or named alias without its leading @. The comparison ignores case. Quote patterns such as `'dev-*'` so
  RefShell receives the glob and applies it to stored names.
- `--capability` accepts `inspect`, `tag`, `note`, `meta`, `open`, `ls`,
  `run`, `logs`, `restart`, `follow` and `enrich`. For example, only directories support `ls` and only tools support
  `run`. The filters apply together. An incompatible combination returns
  no matches.

Omit `--save` for a preview. Saving fixes the ordered member IDs, including
an empty set if nothing matched. Use `--replace` to reassign an existing
name. Groups are flat snapshots. Repeat `--from` on `group create` to combine
collections or live tag results. The first occurrence of each resource wins.
Filter tags containing collections with `select` before grouping.

Inspection reports each member in index order. Changing an alias, a source
listing or its tags leaves existing membership intact. A fresh inspection
reads current notes, tags, metadata and file status. When a member is stale,
RefShell reports every row and returns exit 6. It refuses to save a partial
snapshot or change its members. JSON retains the rows in `data.items` with
`error.code` set to `partial_result`. Selections, groups and tag lookups are
limited to 1000 matches. Open or run individual members by index.
You can also open a whole collection of resolved file locations.

## Tags, notes and metadata

Inside RefShell, `tag @totals --tag review,important` adds both tags to
the same resource. Use `tag @totals --tag -important` or
`untag @totals important` to remove one. Separate multiple names with
commas and keep additions and removals in separate commands. In PowerShell,
quote both the reference and the comma-separated value.

The terminal shows current tags, their unique count and suggested commands.
Narrow windows show a panel per resource. For `--members`, the summary counts
distinct tags across members and each row shows that member's own tags.
Invalid names and the 64-tag limit cancel the entire update.

```powershell
ref tag '@review[0]' important
ref note '@review[0]' 'Check authentication tests'
ref meta set '@review[0]' owner backend-team
ref meta get '@review[0]' owner
ref show '@review[0]'
ref find --tag important
ref inspect '#important'
ref group create '@priority' --from '#important'
ref untag '@review[0]' important
ref meta unset '@review[0]' owner
```

Tags, notes and custom fields belong to the resource UUID. Indexed, numbered
and named references to the same resource see the same data. Forgetting an
alias keeps the annotations. Replacing an alias leaves them with the original
resource. Updates only write to the local database.

`find --tag important` and `inspect '#important'` reflect current membership,
including resources that have lost their aliases. Removing a tag immediately
changes the query results. A group created from that tag retains its members.

A tag on a collection labels the collection itself. To apply a tag to each
member, use `ref tag '@review' important --members`. The same option works
with `untag`. RefShell previews the unique targets in the terminal. Only an
explicit y or yes applies the change. JSON mode and redirected input or
diagnostics refuse bulk approval. RefShell rechecks the original targets
after confirmation and applies the updates in one transaction.

- A tag starts with a letter or digit. A metadata key starts with a letter.
  Both accept ASCII letters, digits, hyphens and underscores up to 64
  characters. Tags match case-insensitively and preserve their first
  spelling. Repeated tagging or untagging is harmless. Keys use lowercase.
- Each resource can hold 64 tags, one note up to 4096 UTF-8 bytes and
  32 custom text fields up to 1024 UTF-8 bytes each. A new note replaces
  the old one. An empty note argument clears it.
- Custom fields are separate from public properties. Identity and provider
  fields are reserved. RefShell rejects common credential key names such
  as `api_key` and `password`. This cannot detect every secret. Keep sensitive
  values out of tags, notes and custom fields.

## Open or run

```powershell
ref open '@project'
ref open '@site'
ref run -- '@py.path' --version
ref --json run --timeout 10 -- '@py' -c 'import sys; print(sys.argv[1])' '@guide.path'
```

Opening uses the configured editor for files and folders and the system
browser for URLs. A successful command acknowledges the launch request.
It cannot verify that a window opened. Pinning a URL makes no request.

`run` executes an explicit, noninteractive program with your privileges and
current directory. Separate its arguments with `--`. Use a tool reference,
a trusted executable name on PATH, or an explicit path as the program.
CLI lookup ignores relative PATH entries and the current directory.
On Windows, batch files are refused. RefShell supports the standard
VS Code and npm layouts by locating Code.exe or the adjacent node.exe
and npm-cli.js. Use a trusted PATH and editor configuration.

Each reference occupies a whole argument. Files and executables default
to their paths and URLs to their full URL. Pass `'@@name'` to send a literal
`@name`. Select a specific member or property for collections. Option-like
expanded values are refused. RefShell supplies an argument vector without
shell interpolation. An explicitly chosen interpreter can still execute
code. Only run programs and arguments you trust.

The timeout defaults to 60 seconds and accepts 1 to 86400 seconds.
Timeout stops the direct child. Descendants can survive. The two streams
are drained separately and returned after execution, up to 256 KiB each.
Output is decoded as UTF-8 with replacement. The JSON result includes
`exit_code`, `stdout`, `stderr` and `truncated`. `run` saves no output.

## Capture output

```powershell
ref capture '@check' --timeout 30 -- '@py.path' --version
ref inspect '@check'
ref show '@check.stdout'
ref show '@check.exit_code'
ref select --type command_result
```

In text mode, `capture` displays complete lines as the child flushes them,
keeping stdout and stderr separate. The final unterminated line appears
at end of stream. Terminal escape sequences are stripped. JSON mode emits
one response after completion. Structured Docker listings display verified
rows after inspection.

Use the same argument boundary and limits as `run`. Omit the name for a
number only. A nonzero child exit still saves the result. A direct child
timeout saves any partial output and reports exit 6. A program that cannot
be launched has no child output to save. Inspection includes both streams,
the working directory, UTC start and end times, duration and status.

RefShell saves up to 256 KiB per stream before text decoding and attempts
to redact common credential patterns. It does not store the argument list.
The database is unencrypted. Output and paths can still contain secrets.
Forgetting or replacing an alias leaves the underlying capture in storage.

## Resolve diagnostics and open source files

From the project root, run this intentionally failing example. The capture
exits with code 1 and saves a traceback from three files.

```powershell
ref capture '@test' -- python -B examples/resolve_demo/demo.py
ref resolve '@test' --type file --save '@failedFiles'
ref show '@failedFiles[0].line'
ref open '@failedFiles'
ref open '@failedFiles[1]'
```

Omit `--save` to preview without creating references. RefShell uses the
working directory recorded when the command ran. It recognizes
`path:line[:column]` diagnostics, Python and pytest tracebacks, and Node
or Jest stack frames. For successful commands it requires an explicit
error marker. It keeps the first occurrence of each canonical path, line
and column. Coordinates start at 1. An omitted column defaults to 1.

Windows drive paths such as `C:\src\main.py:7` are supported on Windows.
On macOS and Linux, RefShell reports them as `unsupported` to avoid opening
an unrelated file relative to the captured directory.

Only existing regular files can be saved. RefShell reports missing files,
ambiguous locations and invalid positions. It does not search for files
with similar names, map generated files to sources, or create missing files.
For a partial result, `resolve` exits with code 6 and still saves verified
locations if requested. JSON exposes `data.items` and `data.unresolved`.

Paths outside the captured directory, including link targets, require
explicit approval for the displayed files. More than 20 editor requests
also require confirmation. Adjust `open_limit` in [config.toml](development.md).
Prompts accept y or yes at an interactive terminal. JSON and redirected
input cannot approve exceptions.

```powershell
ref pin ./examples/resolve_demo/demo.py --as demo
ref open '@demo' --line 5 --column 1
ref capture '@test2' --open-errors -- python -B examples/resolve_demo/demo.py
```

File locations use VS Code's `--reuse-window --goto` flags. Each request
rechecks file identity. Other locations are still attempted if a file
was removed or replaced. The summary counts launch requests and failures.
It cannot verify what appeared in the editor.

`--open-errors` attempts the same workflow after a nonzero command exit.
Success and timeouts skip automatic opening. The command keeps the child
exit code even when editor requests fail. JSON includes the resolution
summary under `data.resolution` when attempted.

## Inspect Git and local processes

Run these Git examples inside a worktree with at least one commit. The
PowerShell example targets the current shell's PID.

```powershell
ref pin repo:. --as worktree
ref --json inspect '@worktree'
ref pin git:HEAD --as commit
ref show '@commit.hash'
ref pin "process:$PID" --as shell
ref --json inspect '@shell'
```

Use `repo:PATH` to locate a worktree and `git:REVISION` in the current
worktree for a fixed commit. The commit stays pinned when HEAD moves.
Worktree inspection shows the branch and current changes, including paths
on both sides of a rename. It ignores submodule changes and refuses status
when repository configuration specifies an external clean or process filter.

Process inspection verifies the host, PID and creation time. It reports
up to 256 observed TCP and UDP endpoints. Check `coverage` and `unavailable`
for permission or output limits. An empty list cannot prove that the process
has no connections. Process references cannot terminate a process.

## Read AWS resources

EC2, RDS and S3 views show region and service details when available. A stored reference does not indicate current availability.

![Terminal preview with fictional aws resources](previews/aws.svg)

Install the `aws` extra. The adapter uses Boto3 and your existing AWS
authentication. It never asks you to paste credentials. Use trusted
profiles and credential helpers. For a named profile, set
`$env:AWS_PROFILE = 'development'` in PowerShell before starting RefShell.
Use your own profile and region. Region selection uses `--region`, then
`AWS_REGION`, then the SDK configuration. Remote reads use the active AWS
credentials and may incur AWS charges.

| Type | Required service permission | Selector matches |
| --- | --- | --- |
| `ec2` | `ec2:DescribeInstances` | Instance ID or alias |
| `rds` | `rds:DescribeDBInstances` | DB instance identifier or alias |
| `s3` | `s3:ListAllMyBuckets` | General purpose bucket name or alias |

The adapter also calls STS GetCallerIdentity to check the current account.
It reads metadata only. It never opens objects, connects to a database,
reads instance user data or changes infrastructure. Direct `ref run`
commands retain your own privileges.

```powershell
ref select --type ec2 --region ap-south-1
ref select --type rds --region ap-south-1 --name 'orders*' --save '@databases'
ref select --type s3 --region ap-south-1
```

Live lists are sorted by ID. Filters apply locally after reading up to
five pages and 500 resources. Queries that exceed either limit fail
without saving a partial collection. Direct pins request one EC2 or RDS
identifier. S3 uses a prefix query and requires an exact name match.
Supply real IDs and names from your own list for the examples below.

```powershell
ref pin aws:ec2:i-0123456789abcdef0 --region ap-south-1 --as server
ref pin aws:rds:orders --region ap-south-1 --as db
ref pin aws:s3:example-refshell --region ap-south-1 --as bucket
ref inspect '@server'
ref show '@db.engine'
ref show '@bucket.created'
ref graph discover --project . --no-runtime --aws '@server' --aws '@db' --aws '@bucket'
ref dependencies '@server' --project .
ref select --type aws_vpc
```

The saved region stays fixed. Individual show, inspect and argument
expansion verify the account and resource again. Bare references expand
to the verified ID or name. For EC2 the identity includes the instance
ID. For RDS it also includes the DB resource ID. For S3 the adapter
checks the owner and creation date. AWS can change that date after a
policy update. An S3 date is an imperfect identity check. Review a stale
reference before pinning again. See the [AWS ListBuckets fields](https://docs.aws.amazon.com/boto3/latest/reference/services/s3/client/list_buckets.html).

Lists of saved references, tags, stored collections and graph queries
stay offline. Local storage includes resource names, region, fingerprints
and network IDs. The adapter discards raw responses, account numbers,
ARNs, tags and private fields. Access failures and missing resources
leave the last snapshot intact.

Repeat `--aws` with aliases or collections for up to 20 distinct live
resources. `--no-runtime` skips local Docker and process discovery.
It still honors explicit `--aws` and `--pod` requests. Each successful
scan replaces the snapshot. Repeat the options to keep remote resources.
EC2 links follow configured subnet and VPC IDs. RDS links use the VPC
from the DB subnet group. If the VPC node is `@7`, run
`ref dependents '@7' --project .` to see which selected resources
depend on it. These links expire in five minutes. A common VPC does
not establish a client connection. S3 selection records project membership
only. RefShell cannot infer bucket use from ownership.

## Read Kubernetes pods

The Ready column shows the pod readiness condition separately from its phase. A Running pod can still be unready.

![Terminal preview with fictional kubernetes resources](previews/kubernetes.svg)

Use a trusted kubectl, kubeconfig and any authentication plugins it uses.
Check `kubectl config current-context` first. RefShell never switches
contexts or asks for cluster credentials. The adapter requests only
pod reads. Your account needs permission to get individual pods or list
pods in the selected namespace, depending on the command.

```powershell
ref select --type pod
ref select --type pod --namespace dev --name 'web-*' --save '@webPods'
ref inspect '@webPods'
ref inspect '@webPods[0]'
ref pin '@webPods[0]' --as web
ref show '@web.phase'
ref show '@web.ready'
```

Use a namespace and pattern with at least one match for the indexed
example. For a direct lookup, substitute an existing pod name in
`ref pin k8s:pod:dev/web-abc --as backend`. The short form
`k8s:pod:web-abc` uses the namespace of the current context, falling
back to `default`. Selection sorts by pod name. It reads one namespace
before applying local filters. Use `--from '@webPods'` to filter locally.

Individual pod reads check the saved context, a fingerprint of the cluster
name and server address, the saved namespace, pod name and UID. A changed
context or a replacement pod stops the operation with exit 3. Pin a new
identity explicitly. Changing the default namespace never moves a saved
reference. A bare pod argument expands to the verified UID. Use `@web.name`
if you explicitly want its name. Status and readiness are separate, so a
running pod can still report `ready=false`. Missing readiness is unknown.
The adapter supports neither pod logs nor cluster changes. Direct commands
through `ref run` retain your own permissions.

The following discovery reads the selected pods even with `--no-runtime`,
which skips local processes and Docker. Repeat `--pod` to include other
aliases or name a saved collection. Up to 20 distinct pods are allowed.

```powershell
ref graph discover --project . --no-runtime --pod '@webPods'
ref dependencies '@web' --project .
ref select --type pod_image
```

Look up the image's numeric alias in the graph. For example, if it is
`@7`, use `ref dependents '@7' --project .` to find pods declaring it.
The project link records your selection. Image dependencies come from
`spec.containers` and `spec.initContainers`. Image names are declarations
scoped to the context and cluster. They do not verify a pulled digest,
a local Docker image or a service connection. Pod edges expire after five
minutes. A failed read preserves the previous graph. Repeat the pod options
on subsequent scans to keep pods in the new snapshot.

General listing, saved collection summaries, graph queries and local
annotations use stored identities without polling Kubernetes. Names,
context, namespace, UID, endpoint fingerprint and graph image names can
remain in the local database. The adapter projects a small set of fields
through kubectl templates. It never saves raw pod responses, secrets,
environment variables, authentication details or server diagnostics.
Each invocation has a 12-second limit and a 256 KiB output cap per stream.
Selection accepts up to 1,000 pods. A pod can have up to 128 regular
and 128 init container images. Oversized queries fail without saving
partial results. Pin by name if the namespace listing is too large.

## Work with local Docker resources

Container lists show the Docker context, image and published ports. Use inspect or JSON for full IDs. Restart previews retain the exact arguments.

![Terminal preview with fictional docker resources](previews/docker.svg)

```powershell
ref capture -- docker ps
ref select --type container --name 'dev-*' --save '@dev'
ref restart '@dev' --dry-run
ref select --type image
```

Use an exact container name or a unique ID prefix of at least 12 hex digits
with `container:NAME` or `image:ID` (images require IDs). For an existing
number, substitute the container alias actually returned by capture for
`@2` below.

```powershell
ref pin '@2' --as backend
ref inspect '@backend'
ref logs '@backend' --tail 50
ref restart '@backend' --dry-run
```

The exact commands `docker ps`, `docker ps -a` and `docker ps --all` under
`capture` request full IDs and inspect selected fields. Saved stdout is
normalized JSON lines. Container rows get reusable references before the
command result. Environment variables and labels are excluded. Timed-out
listings and inspections save a timeout result without unverified rows.
Preflight errors such as a missing engine do not start a listing. Other
command forms run as explicit user programs with text output and can use
their own remote settings.

Docker operations require a local socket or named pipe and bind references
to the context, endpoint, engine and full object ID. A replacement with
the same name requires a new pin. Container selection includes stopped
containers. Logs default to 100 lines and accept 1 to 1000.

`--dry-run` validates and previews the exact restart targets. Omitting it
requires interactive confirmation with y or yes. JSON and redirected
confirmation are refused. RefShell checks every target before the prompt
and rechecks each ID before restart. A failure stops remaining restarts.
Earlier restarts cannot be undone. An acknowledgement does not verify
application readiness.

## Follow a relationship

Run `ref inspect '@name'` to see the supported relations and enrichment
fields. Follow accepts an individual resource, an indexed member or a
collection. Use names that exist in your store.

```powershell
ref follow '@backend' --to image --save '@image'
ref show '@image.id'
ref follow '@commit' --to changed-files --save '@changes'
ref inspect '@changes'
ref follow '@failedFiles' --to repository --save '@repos'
ref follow '@shell' --to executable --save '@shellTool'
ref pin 'endpoint:tcp://127.0.0.1:8000' --as webPort
ref --json follow '@webPort' --to owner --save '@owners'
```

| Source | Relation | Result |
| --- | --- | --- |
| Container | `image` | Image verified by full ID on the same local engine |
| Git commit | `changed-files` | Historical `git_file` records with the commit hash, path, change code and previous path for renames |
| File or file location | `repository` | Worktree found from the file's directory |
| Process | `executable` | Executable verified against the live process identity when accessible |
| Local endpoint | `owner` | Observed local processes and matching running containers on the selected local Docker engine |

The interactive **Follow Result** summary shows the source you typed,
the relationship, the number of distinct matches and any saved name.
For a saved collection, use the indexed references in the table, such as
`@repos[0]`. Without `--save`, use the numeric reference in the Result
column. The mapping below the table links multiple inputs to their matches
and shows any verification warnings.

For a repository saved as `@repo`, try `inspect @repo` or `show @repo.path`
at the RefShell prompt. Use `dependencies @repo` if the current project's
saved graph includes the repository.

Each unique target receives a reusable numeric alias, even without
`--save`. For one source, `image`, `repository` and `executable` save a
direct alias. Collection inputs, `changed-files` and `owner` save ordered
collections even if there is one match. Use `--replace` to reassign a name.
JSON `data.mapping` associates each input UUID with output UUIDs, aliases,
evidence, observation time and any errors. Incomplete discovery returns
exit 6 with the verified subset. A failed lookup with no verified matches
does not replace an existing alias.

Git compares the pinned commit with its first parent, or the empty tree
for a root commit. A missing parent in a shallow checkout is an error.
Change codes include A, M, R and D. Historical paths are repository-relative
and cannot be opened or expanded as live file arguments, even if reused.

Endpoint locators accept numeric IPv4 or bracketed IPv6 addresses and
`tcp` or `udp`. No connection is made to the port. TCP listeners and UDP
bindings are checked against the process again. A Docker mapping can appear
alongside a local forwarding process. These observations can change and
cannot prove exclusive ownership. Permission limits, missing owners or an
unavailable Docker engine can leave incomplete results.

## Enrich saved resources

At the RefShell prompt, try `enrich @totals --with git.status, git.lastCommit`
on a saved file. The summary shows the reference, requested fields, update
status and item count. Wide terminals show one row per resource. Narrower
windows show the same details in individual panels. An empty collection
shows a message with zero items. Failed members show their error and
`Not updated` so previous values cannot be mistaken for fresh results.
Use `inspect @totals` for stored observations and their timestamps.

```powershell
ref enrich '@files' --with git.status,git.lastCommit
ref enrich '@backend' --with docker.image,docker.status,docker.ports
ref --json inspect '@files[0]'
```

Files and file locations support `git.status` and `git.lastCommit`.
Status distinguishes clean, modified, untracked, ignored and outside a
repository. Index and worktree codes show staged and unstaged changes.
Last commit contains the hash and commit time, or null when no committed
history applies. Git status runs once per worktree. History is queried for
the relevant tracked paths against a fixed HEAD.

Containers support `docker.image` (ID and image name), `docker.status`
and `docker.ports` (published host bindings). Choose fields from one
provider per invocation. Each stored observation includes a value, source,
UTC observation time and status under `enrichments`. Refreshing selected
fields preserves all other fields, user annotations and collection order.
Inspection shows the last stored observations. Run `enrich` again to refresh.
Unknown fields fail before updates. Mixed or stale collections can return
exit 6 with per-member errors and updates for the verified members.

## Run multiple commands with MERGE

```powershell
ref merge 'ls src' 'ls tests' --parallel --jobs 2 --save '@state' --save-output
ref inspect '@state'
ref show '@state[0].stdout'
ref show '@state[1].exit_code'
ref --json merge 'ls src' 'ls tests' --dry-run
```

Supply 2 to 32 commands. Parallel mode is the default with up to four
workers. Set `--jobs` from 1 to 16. Each task has its own `--timeout` in
seconds (default 60). Use `--cwd PATH` to set a common working directory
without changing your terminal. Paths with spaces need quotes inside
the quoted command, for example `ref merge 'ls "my folder"' 'ls tests'`.
Backslashes are literal. No shell, pipes, redirects, substitutions,
globbing or variable expansion run. Quoted arguments are still data.
A whole argument such as `@project.path` expands to its reference value.
Use `@@` for a literal leading @.

For complex arguments create a UTF-8 file up to 64 KiB, for example
`commands.json` with this content.

```json
[["ls", "src"], ["ls", "tests"]]
```

Use `ref merge --commands-file commands.json --parallel`. Each inner
array contains one executable or built-in followed by its arguments.
Do not mix a commands file with positional commands.

### Preview and approval

| Operation | Scheduling rule |
| --- | --- |
| `ls [DIR]` | Reads the directory tree for conflict detection. Lists up to 1000 immediate regular files and directories. |
| `mkdir DIR` | Creates one directory and changes its parent's metadata. The parent must already exist. |
| `git status` | Reads the worktree and Git metadata with optional locking disabled. |
| `git switch BRANCH` | Writes the worktree and index. Requires an existing local branch. |
| `docker ps` | Reads the verified local engine and displays running container IDs, names and status. |
| `docker restart CONTAINER` | Changes availability. The plan fixes the local context and full container ID. |
| Other external programs, including npm scripts | Unknown effects require sequential execution and approval. |

`--dry-run` summarizes the commands and explains potential conflicts.
Add `--details` to inspect arguments, reads and writes. A preview may call
read-only Git or Docker probes to identify targets. A blocked parallel plan
returns 5 without starting its tasks, including during a dry run. Writes
overlapping another read or write and commands with unknown effects cannot
run in parallel. Ordinary MERGE preserves request order. For example, review
these plans before running a write.

```powershell
ref merge 'mkdir demo' 'ls demo' --parallel --dry-run
ref merge 'mkdir demo' 'ls demo' --sequential --dry-run
```

Omit `--dry-run` to run. For a write or unknown effect, check the preview
and type the displayed approval phrase. The phrase is tied to the current
plan. Approval expires 120 seconds after planning and is checked before
each start. JSON and redirected terminals cannot grant approval. There
is no override to force an unsafe parallel plan. Use trusted programs only.
External commands run with your permissions and closed standard input.
Interactive applications and shell commands are unsupported.

### Results and failures

The interactive Merge Result shows the execution mode, parent aliases
and each task's command label, duration, exit code, status and numbered
reference. Total duration is elapsed time for the whole run. Preview
panels show up to seven lines per stream and shorten long lines. At 88
columns or wider, panels appear in pairs. Errors have a separate preview.
Use `inspect` on the parent or a task to review the saved record. Include
`--save-output` when running the merge if you need the streams afterward.

Live output uses one-based task numbers such as `[1 stdout]` and
`[2 stderr]`. Saved references use zero-based indexes in input order.
JSON returns one response with `data.items` and separate streams.
Start and end offsets are monotonic milliseconds from the start of the run.
A nonzero exit or failure makes MERGE return 6. Independent tasks can
finish. Sequential mode stops on the first failure. Skipped tasks have
a null exit code. Interrupting returns 130. Cancellation and descendant
cleanup are best effort. An in-progress filesystem call or a detached
child can outlast a timeout. There is no automatic retry or rollback.

RefShell records the parent, child references, statuses and timings in one
transaction. Use `--save '@name'` to add a name to the numbered parent.
The database omits command arguments and output by default. Add
`--save-output` to persist up to 256 KiB of each stream per task.
Output is cleaned and masked but may still contain secrets. Saved child
output can be passed to `ref resolve '@state[0]' --type file`.

## Review and apply MERGE plans

`--ai` builds a saved plan for two to eight registered commands.
The local planner checks effects even when no model is configured.
It may propose changing parallel execution to sequential execution.
The preview explains which commands interfere and lists the recommended
order. In the terminal, Merge Analysis shows the requested mode, command
count and conflict explanation. The table describes each proposed step
and its purpose. Pending plans show their local expiry time and the
matching `ref apply` command. Blocked plans show the issues to resolve.
Plain and redirected output keep the compact text summary.
Add `--details` to `ref merge` or `ref plan show` for exact arguments,
working directories, timeouts, evidence, preconditions and effects.
RefShell always shows those details before execution approval. It preserves
explicit sequential order and blocks contradictory prerequisites.

The interactive `ref apply` screen shows the source, conflict explanation,
execution order and exact arguments for each task. Task numbers refer to
the displayed order. Check the working folders, effects, dependencies
and validation checks. The time remaining comes from the original plan.
Enter the displayed approval phrase to proceed once or press Enter to decline.

From PowerShell, try a preview with a new directory name.

```powershell
$preview = ref --json merge 'ls generated' 'mkdir generated' --cwd ./examples/merge_demo --parallel --ai --dry-run | ConvertFrom-Json
$id = $preview.data.plan_id
ref plan show $id
```

The plan puts `mkdir` before `ls` because listing a folder can fail before
it exists. Text previews show a short plan ID. Both `ref plan show` and
`ref apply` accept a unique prefix of at least 12 characters. Use the
full ID from `--details` or `--json` if two plans share a prefix.

To actually create and list that
directory, run `ref apply $id` within 120 seconds and review the
displayed plan. Type the exact `approve` phrase only if it matches
your intent. Press Enter to decline. Without `--dry-run`, interactive
MERGE offers the same approval immediately. A dry run may inspect
Git and Docker and save a local preview. It never starts a planned task.

JSON and redirected sessions only produce local previews. A successful
preview can describe a blocked request. Inspect `data.blocked`,
`data.blockers` and `data.status`. A blocked plan cannot be applied.
Approving a plan claims its full SHA-256 ID once. A changed graph,
container, context, file identity, script hash, Git target or alias may
invalidate the plan. Expiration prevents new task starts. A crash after
claiming leaves the plan unavailable for replay. Inspect actual resource
state before creating a replacement. Failure stops a sequential plan,
records partial results and skips remaining tasks. There is no rollback.

### Optional cloud review

Use `--provider groq` or `--provider openai` with `--ai` in a terminal,
or set `REFSHELL_AI_PROVIDER`. The [discovery provider settings](#request-cloud-discovery)
also apply here. For example, run the following from the repository root.

```powershell
ref merge 'ls generated' 'mkdir generated' --cwd ./examples/merge_demo --parallel --ai --provider groq --dry-run
```

Approval to send the displayed facts covers up to two requests.
The conflict agent sees operation types, opaque task and property IDs
and overlap facts. The planning agent orders a fixed list of step IDs
using required dependencies. Paths, command arguments, script text and
container names stay local. Agents cannot change commands or approve
execution. A disagreement with the local rules, an invalid response or a
model failure stops planning. A locally blocked request skips model calls.

### Database readiness example

Use a disposable project and local Docker engine. The example in
`examples/merge_demo` supplies Compose metadata, a PostgreSQL healthcheck
and a Node fixture. RefShell does not start Compose. Without a running
project container and fresh evidence, the following preview is blocked.
Avoid using an existing container named `postgres-db` from another project.

```powershell
ref graph discover --project ./examples/merge_demo
ref merge 'docker restart postgres-db' 'npm test' --cwd ./examples/merge_demo --parallel --ai --dry-run
```

With a verified project container and Node available the proposed order
is restart by full ID, poll Docker health, then run the approved test.
The poll is capped at 30 seconds or a shorter task timeout. The
application healthcheck must report healthy. A running state, a port
match or an inferred service label cannot satisfy the requirement.
The bundled Node test checks the Compose configuration. The database
readiness signal comes from the container's healthcheck.

### Supported plans

- In-project `ls` and `mkdir`, `git status` and local `git switch BRANCH`
  at a worktree root, `docker ps` and `docker restart NAME` are registered.
  Use literal arguments. Competing switches require choosing one goal.
- `npm test` and `npm run build` require a root `package.json` with an
  explicit `refshell.test.requires` or `refshell.build.requires` array
  of up to four observed project container names. Use an empty array
  for a task with no service requirements. See the
  [example contract](../examples/merge_demo/package.json).
- Supported script bodies are `node --check FILE` for one local JS,
  CJS or MJS file and the exact hash-verified bundled database test.
  The example build is a syntax check. RefShell runs the displayed
  Node argv directly. Lifecycle hooks, arbitrary npm scripts, linked
  files and missing contracts block the plan. After switching branches,
  changed inputs require reviewing a new plan.

## Discover and query the project graph

From the project root, try the offline example.

```powershell
$project = './examples/graph_demo'
ref graph discover --project $project --no-runtime
ref graph show --project $project
ref dependencies service:web --project $project --depth 1
ref dependencies service:web --project $project
ref dependents service:database --project $project
ref --json graph show --project $project --history
```

Use `--project .` or omit the option when working in the project directory.
Discovery stores the snapshot and assigns reusable numeric references.
To give a service a name, use its number from the latest output. For example,
if the backend appears as `@9`, run `ref pin '@9' --as backend` and
`ref dependencies '@backend' --project $project`. Service names use the
case-sensitive `service:NAME` syntax within a single project.

`dependencies` follows supported edges forward. `dependents` traces them
in reverse. Each reachable resource appears once along a shortest path,
with hop count, certainty and supporting evidence. Use `--depth 1` for
direct neighbors. Cycles do not repeat the starting node. An empty result
means the current snapshot has no supported path within the selected depth.

### What discovery reads

- The selected directory, Git worktree metadata when it has a Git marker,
  and allowlisted files at that directory's top level. The manifest limit
  is 128 KiB per file. Linked or malformed manifests are skipped.
- A single `compose.yaml`, `compose.yml`, `docker-compose.yaml` or
  `docker-compose.yml`. RefShell reads service names, required
  `depends_on` entries, numeric host port mappings and references to the
  local `config.json`. It skips optional or unresolved dependencies,
  ambiguous definitions, YAML aliases, explicit tags and merge keys.
  Configuration mounts suggest a possible read. They do not prove it.
- Conventional root files `main.py`, `app.py`, `index.js`, `index.ts`
  and `server.js` are recorded for optional source analysis.
- A simple `package.json` entry point and numeric TCP or UDP endpoints
  from `config.json`. See the [sample manifest](../examples/graph_demo/config.json).
  RefShell does not read `.env`, run package scripts or interpolate variables.
- Unless `--no-runtime` is set, local processes whose verified working
  directory is within the project and running containers with an exact
  Compose working-directory label on the selected local Docker engine.
  The scan records executable names, local bindings, socket peers, image
  IDs and published ports. It never starts services or probes application
  ports. Virtualized Docker paths and denied process access can leave gaps.

Discovery is bounded to 512 nodes and 1500 edges. An over-limit graph
fails without replacing the previous snapshot. Review the coverage line
or JSON `data.coverage_warnings` for missing tools, limits and partial data.
The local database can contain sensitive paths, service names, process IDs
and socket addresses.

### Reading the graph

`graph discover` and `graph show` display the project, scan mode and counts
above two tables. Use the Resources table's numeric aliases in commands.
The Relationships table repeats these IDs beside the source and target.
Evidence appears in Details or under the relation.
For example, `backend depends_on → database` with
`declared via compose.yaml:depends_on` means the Compose file declares
that dependency. Stale evidence is marked explicitly. Use `ref --json graph show`
for the full machine-readable snapshot.

### Reading evidence

Each edge has an ID, source and destination IDs, a relation, evidence IDs,
a source locator, observation time, expiry and status. Declarations
describe configuration. Observations describe runtime or filesystem facts.
Inferences are candidates. Only current declarations or user-confirmed
operational relationships qualify for dependency traversal. This version
derives required links from Compose, selected pod specifications and AWS network configurations.
Containment, shared runtimes, observed connections, matching ports and
observed Docker image use do not imply a required dependency.

AWS and pod links, observations and inferences based on observations expire within
five minutes. Local manifest declarations and source inferences expire
after 24 hours. Run discovery again to refresh. A successful refresh replaces
the current snapshot, including when runtime checks are skipped. Prior
evidence is kept and displayed as stale. `graph show --history` includes
up to four older snapshots alongside the latest. Queries read saved
evidence without polling processes or Docker and exclude stale edges.
These graph commands run locally without an AI agent.

## AI discovery and impact

Try the bundled project from the repository root. Both commands run locally
with a core install. No model or Docker service is required.

```powershell
ref ai discover --project ./examples/graph_demo --preview --no-runtime
ref ai impact 'docker compose stop database' --project ./examples/graph_demo
```

### Inspect what could be sent

`ai discover` loads the latest local graph or creates one if missing.
`--refresh` replaces the current snapshot, including its AI links, even
during preview or if you later decline cloud access. Earlier snapshots
remain in history. Refresh after changing source, manifests or runtime.
`--no-runtime` excludes runtime signals even from an existing snapshot.
`--preview` makes no provider request. Use `ref --json ai discover --preview`
with the same options for the eligible `signals` array. The readable names
in `local_summary` stay local.

The scanner checks up to eight eligible project-root files, each at most
32 KiB. It recognizes the JavaScript main file declared in package.json
and the conventional entry points `main.py`, `app.py`, `server.js`,
`index.js` and `index.ts`. It can recognize literal `require` or `open`
access to `config.json` and literal HTTP requests to known Compose services
through `fetch`, `requests.get/post` or `axios.get/post`. The lexical filter
skips comments, quoted examples and lines over 1024 characters. It cannot
resolve dynamic code or establish that a call actually runs. Runtime
signals pair fresh socket peers with published ports on the same endpoint.

### Request cloud discovery

Install the optional dependencies once in your active environment.

```powershell
python -m pip install -c constraints-dev.txt -c constraints-ai.txt -e '.[ai]'
```

**Groq** uses `openai/gpt-oss-120b` by default. That model ID names a
model hosted by Groq. Only Groq receives the request. Use a key from
[Groq Console](https://console.groq.com/keys). Check your account limits
before approving any request. Revoke and replace any key exposed in chat,
screenshots or source code.

```powershell
ref ai discover --provider groq --project ./examples/graph_demo --no-runtime --preview
ref ai discover --provider groq --project ./examples/graph_demo --no-runtime --confirm
```

The second command checks `GROQ_API_KEY`. When unset, a terminal prompt
accepts a hidden key for one run. RefShell does not save this key. Enter
it only at that prompt. You can set `$env:REFSHELL_AI_PROVIDER = 'groq'`
in PowerShell to select Groq for subsequent commands in the same session.
Use `--model openai/gpt-oss-20b` or `REFSHELL_GROQ_MODEL` to switch to
the smaller supported model. A rate limit or authentication error ends
the request without retrying or switching providers.

**OpenAI** remains the default when no provider is selected. Set
`OPENAI_API_KEY` through your environment and select a model that supports
structured responses. Keep keys out of command arguments and project files.

```powershell
$env:REFSHELL_OPENAI_MODEL = 'your-model-id'
ref ai discover --provider openai --project ./examples/graph_demo --no-runtime --confirm
```

Explicit `--provider` and `--model` options take precedence over environment
settings. RefShell discloses the project, provider,
model, eligible data and potential charges before requesting permission.
Type the displayed `send` phrase to authorize that run only. Approval
expires after 120 seconds. JSON and noninteractive sessions cannot grant
permission. Empty inventories return unknown without contacting a model.

The provider receives opaque resource and evidence IDs, operation types
and optional line numbers. It can see relationships and correlate repeated
IDs. Filtering reduces risk and cannot guarantee privacy. Review previews
before sharing. Paths, raw source, logs, aliases, IP addresses, URLs, names,
config values and file fingerprints stay outside model input. RefShell
does not read .env or give the agents filesystem, shell or network tools.

One agent selects source signals. Another proposes `reads_config` or
`calls` links. The verifier checks direction, resource IDs and supporting
evidence. A runtime proposal needs both a peer and a unique publisher.
Even valid citations can support a wrong interpretation. By default links
are saved as `inferred` and excluded from dependency queries. With
`--confirm`, type the displayed confirmation for each link you trust.
Skipping confirmation leaves a link inferred. Complete the review within
120 seconds. Only `user_confirmed` AI links enter dependency queries.
They expire with the evidence, within five minutes for runtime or
24 hours for source. Provider errors leave the local graph usable.

### Check impact without running a command

```powershell
ref ai impact 'docker stop postgres-db' --project .
ref ai impact 'docker compose restart database' --project ./examples/graph_demo
```

This local query accepts one literal container or Compose service name
and only the `stop` and `restart` operations. No flags, shell syntax or
multiple targets are allowed. It never runs the supplied command.
`--refresh` requests a local graph scan first, which records a new
snapshot. Otherwise the query uses saved evidence only.

The example Compose service `database` has a direct dependent `backend`
and an indirect one `web`. A container query needs a recent project-scoped
container observation. An unambiguous Compose label can connect that
container to service paths, with the mapping explicitly marked inferred.
The example alone does not establish a running container called
`postgres-db`. Unknown impact can mean missing evidence, expired links,
ambiguous identity or no supported path. Check `ref graph show` and
service health before deciding whether to act. A dependency path does
not predict an outage.

## File tracking

Install the optional Watchdog dependency with `python -m pip install -e '.[track]'`
from the RefShell source folder. Start the watcher in a project directory
or use an existing project alias. Choose one recording mode per session.

```powershell
ref track '@project' --metadata-only
ref track '@project' --content --ignore 'personal/*' --ignore '*.local.*' --days 2
```

With no mode, interactive use asks before saving text. Declining or using
a noninteractive session with neither flag leaves tracking off. Both modes
store relative paths, sizes and times locally. `--content` also stores
eligible text **unencrypted** in the RefShell database. Filters may miss
secrets. Use metadata-only mode for sensitive projects. No provider receives
these files. Hidden entries, dependency and build directories, common key
and credential names, links, junctions and the RefShell data directory are
excluded. Additional ignore globs match a basename or a slash-separated
relative path, ignoring case. These rules are independent of Git ignores.
Supported text includes UTF-8 source, Markdown, JSON, YAML and plain text.
Other formats, oversized files, invalid UTF-8 and detected sensitive
contents receive metadata only.

Wait for the baseline message before editing. In another terminal use
`ref track-status '@project'` to check the latest session, last successful
check, skips and gaps. `ref privacy inspect '@project'` shows the same details
including retained bytes and event counts across sessions. Press Ctrl-C
to reconcile once more and stop. There is no background watcher. A second
tracker for the same project and data directory is refused. A missing
heartbeat for 90 seconds marks a session interrupted on the next check.
Restarting creates a fresh baseline. A baseline is never an edit event.

| Setting | Default | Bounds |
| --- | --- | --- |
| `--max-files` | 5,000 files | 1–5,000 |
| `--max-kib` | 256 KiB per text file | 1–256 |
| `--max-mib` | 100 MiB of unique snapshot content across the local store | 1–100 |
| `--days` | 7 days from session start | 1–30 |

At the byte limit, new content falls back to metadata. Lowering the limit
doesn't remove existing history. SQLite metadata, journals and free pages
are additional disk usage. Each inventory visits up to 25,000 entries
and 32 levels. Each project retains at most 100 sessions and 30,000
records including baselines. Tracking stops at the session expiry or
record limit. Expired history is cleaned on the next tracking, status,
privacy or timeline operation. No cleanup service runs while RefShell is idle.

### Remove tracker history

Stop the tracker first. Preview with `ref privacy purge '@project'`, then
repeat that command with `--confirm` and the displayed token to remove the
reviewed tracker sessions. A changed history needs a new preview. The purge
keeps project files, Git history, command records and explicitly saved
collection entries. Saved file events retain only an ID, source, time
and generic summary. Text shared with another session remains until its
last reference expires or is purged. This is logical removal from SQLite,
with no guarantee of forensic erasure or removal from backups.

## Timeline

The interactive header shows the UTC window and the number of dated events.
Current Changes lists up to 12 pending Git changes separately because their
edit times are unknown. Coverage explains which sources contributed and
where history may be missing. To see all returned entries, repeat the command
with `--json` before `timeline`, keeping the same target and time options.

```powershell
ref timeline . --last 2h
ref timeline . --last 2h --diff
ref pin . --as project
ref timeline '@project' --since 2026-12-14T09:00:00+05:30 --until 2026-12-14T11:00:00+05:30
ref timeline ./README.md --last 1d
ref timeline . --last 30m --all --save '@changes'
ref inspect '@changes'
ref --json timeline . --last 30m --all
```

The target defaults to the current folder. Use a local folder, file,
file location or Git repository reference. The default window is the last
24 hours. Choose a positive duration in minutes, hours or days, or use
`--since` with an optional `--until` (defaults to now). Absolute timestamps
need a UTC offset or `Z`. Both endpoints are inclusive. Results use UTC.

- **Dated events** show commit time and, with `--all`, recorded RefShell
  runs by start time. Git history includes commits reachable from HEAD,
  including merged branches. Root commits compare against an empty tree
  and merges compare against their first parent. A file query follows
  detected renames, including renames after the requested end. Copies,
  ambiguous merges and incomplete history may leave gaps.
- **File observations** report net changes between checks in the nearest
  tracked project. Observation time is when RefShell saw the change.
  A commit can include the same change. Rapid saves can coalesce and
  edits between sessions, unsaved buffers and authors remain unknown.
  `--diff` shows available before/after text, including removed text only
  when the earlier snapshot exists. Metadata-only events cannot show text.
  Up to 200 recent file events are returned. Diffs compare up to 512 lines
  and 512 characters per line, with at most 8,192 characters per diff
  and a shared budget of 65,536 characters. Shortened diffs are flagged.
- **Current changes** show staged, unstaged, conflicting and untracked
  files at query time. Git cannot date these edits. Ignored files and
  changes inside submodules are excluded. A repository with no commits
  can still show current changes.
- **Coverage** explains missing sources, shallow clones and limits.
  RefShell reads the existing execution journal for the selected folder
  and descendants, including captures, MERGE runs and their task records.
  Task records may include skipped steps. Single-file queries omit runs
  because a working directory cannot prove which files a command used.
  No shell history, command arguments, streams, file snapshots or runtime
  monitoring are collected by this command. Missing history stays unknown.

`--save` creates a collection of historical events. Use `--replace` to
reassign a name. For a nonempty result, `ref inspect '@changes[0]'`
shows the first event's ID, source, time and summary. A historical
reference can't be passed to a command as a live path. Repeated queries
reuse event IDs. The local database stores source identities and times.
Saving also keeps the event summary, which can contain commit text.
Review commit subjects for sensitive information.

The terminal shows the last 20 events, six paths per commit and 12
current changes. `ref --json timeline` returns all collected rows in
`events` and `current_changes`, with the requested `window` and `coverage`.
Check `coverage.truncated` and `coverage.notes` even when the query succeeds.
Each query examines up to 100 commits, 1,000 historical changes, 1,000
current changes and 200 execution records. File queries walk from HEAD
to preserve renames, so newer commits count toward the 100-commit limit.
Each Git read is bounded to 256 KiB and 15 seconds. RefShell checks a
30-second budget between commit comparisons. External clean or process
filters disable status and single-file history for safety.

## Runtime evidence and AI review

```powershell
ref timeline . --last 2h --all
ref track . --metadata-only --runtime
# In a second terminal with the same project and environment
ref timeline . --last 30m --all
ref timeline . --last 30m --all --container '@db'
```

**Command results.** RefShell recognizes common test, start and restart
forms such as `npm test`, `python -m pytest`, `npm start` and
`docker restart`. Direct `ref run` matches and confirmed `ref restart`
attempts retain the activity category, working directory, times and result
in the local journal. The newest 10,000 direct records are retained across
projects. This journal excludes arguments and output. Captures and MERGE
retain their existing storage rules. Commands outside RefShell are unknown.
A successful start command or restart acknowledgement cannot establish
that a service is ready. A folder query includes its subfolders.

**Process observations.** Add `--runtime` when starting the foreground
tracker to sample processes whose working directory resolves inside the
selected project. The tracker matches PID and creation time and records
changes in visible TCP listeners. It stores no process command lines or
network traffic. Each check considers up to 4,096 processes, 128 project
processes and 64 ports per process with a two-second scan budget.
The first check records what is visible. Later absences can reflect a
changed working directory or access. Short-lived events can be missed.
Query the same project root with `--all` to see these observations.
`ref track-status .` lists sample counts and partial checks. The 10,000
observation limit applies per tracker session. Session expiry and
`ref privacy purge .` also cover these observations. Command journals
and saved collections have separate lifetimes.

**Docker replay.** Use `--all --container '@db'` with one pinned container.
This reads the requested interval through the present from its verified
local context. It filters lifecycle events by container ID and reconnects
once after an interrupted read. The engine can discard older events.
Selecting a container does not establish that the project depends on it.
Engine events and command results can describe the same operation.
Queries include at most 200 records per source for direct commands,
runtime samples and Docker replay. Source limits appear in coverage.

**AI review.** Install the optional `ai` extra in your active environment.
The provider selection, hidden Groq key prompt and one-run interactive
approval work as in AI discovery. Each request can count toward provider
usage. OpenAI requires an explicit model. Groq defaults to the existing
RefShell Groq model. No key is needed for offline preview.

```powershell
ref --json timeline . --last 2h --ai --provider groq --preview
ref timeline . --last 2h --ai --provider groq --question 'Why is the backend failing?'
ref timeline . --last 2h --ai --provider groq --diff --question 'Which files changed?'
```

`--ai` includes `--all`. It uses up to 24 recent dated events and eight
matching current dependency links from the stored graph. To refresh graph
evidence separately, use `ref graph discover --project . --no-runtime`.
Question focus and matching resource names are evaluated locally. The
single provider request uses short evidence IDs, UTC times, source and
operation categories, outcomes, change counts, optional diff line counts,
relationship types, question focus, match flags and coverage gaps. The
original question, file contents, paths, commit messages, process IDs,
ports and command streams stay local. Review the exact evidence under
`analysis.payload` in JSON preview. That preview sends nothing.

The model selects facts, potential impacts and investigation candidates.
RefShell checks each event and time, validates graph references and only
allows a hypothesis for a recorded change before a failure. It renders
the explanation locally. Short citations correspond to the event IDs
shown in the timeline. Unsupported claims fail validation. If no dated
events are available the command reports gaps without contacting a model.
An AI review cannot identify the author of an edit or prove causality.

## Storage and identity

The database is `store/refshell.sqlite3` under the platform's per-user data
directory for RefShell. Set an absolute `REFSHELL_HOME` for an isolated
configuration and data root. Choose a private local directory. The database
is unencrypted and includes annotations, paths and complete URLs. Avoid secrets in URL
queries. Embedded URL credentials are rejected.

Direct pins resolve links to canonical targets. Executable launch paths
preserve the final symlink for virtual environments. RefShell checks the
device, file ID and birth time where available before use. In-place edits
keep the same identity. A missing or replaced target requires an explicit
new pin. Filesystems can reuse IDs, and a target can change after checking.
A path-only identity is flagged when a file ID is unavailable.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 2 | Invalid input or alias conflict |
| 3 | Missing, inaccessible or stale target |
| 4 | Integration unavailable or launch failed |
| 5 | Policy refusal, including an unapproved bulk change or sensitive key |
| 6 | Partial result, timeout, failed MERGE or selection limit |
| 7 | Configuration, storage or internal failure |
| 130 | Interrupted |

`run` and `capture` pass through the child's exit code where possible. JSON distinguishes
a nonzero child exit with `error.code` set to `child_failed`.
