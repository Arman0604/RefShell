# Using the RefShell prompt

The built-in `pwd`, `cd`, `ls` and `mkdir` commands show folder results in
panels. Use `ref ls .` to see resource details or `ref ls . --save files`
to save a collection. Next panels suggest commands for the displayed
reference. Suggestions are never executed automatically.

Each command starts after a blank line with a bold pink `ref>` marker.
Your input keeps the default terminal color. Setting `plain = true` in
config.toml or setting `NO_COLOR` to a nonempty value keeps the spacing
and disables the pink prompt.

Run `ref shell` from any folder with the installed environment active. Type
`help` at `ref>` for a one-line description of each command and subcommand.
The guide starts with reference notation and a quick start. At 120 columns
or wider, read down the left side first, then the right. Smaller windows
and redirected output use a single column. The nine groups include examples
for saving resources and finding file locations in captured output.

Use `help pin` or `help graph show` for detailed options. Tab completes commands,
flags, saved names and common public properties. Use `cd "a folder"`, `cd ..`,
`cd @project.path` or `pwd`. Changing folders clears the conversational
selection and leaves your parent terminal in its original folder.

The welcome message points to `help`, `clear` and `exit`. Type `clear` at
`ref>` for a clean screen. Your folder, saved references, recent selections
and command history remain available. Your terminal may retain scrollback.
Use `:clear-history` to clear RefShell's input history separately.

At `ref>`, type `exit` or `quit` once to return to your original terminal.
Once you see `PS ...>`, PowerShell handles `help` and `exit`. Typing `exit`
there closes the PowerShell session.

## Choosing a command

| You enter | What RefShell does |
| --- | --- |
| `git status`, `docker ps`, `python --version` | Launches direct noninteractive argv locally |
| `ls Downloads`, `mkdir demo` | Uses portable folder operations |
| `pin . --as project`, `ref ls . --save files` | Runs a registered RefShell command |
| `code @project.path`, `show @files[0].name` | Expands whole reference tokens, with indexes starting at zero |
| `save cwd project`, `saved refs` | Proposes saving a name or lists references |
| `backend image`, `port 8080 owner` | Follows a saved relationship or proposes a local TCP endpoint first |
| `files git status`, `database tag Important` | Reviews metadata changes before writing |
| `docker ps git status parallel` | Checks independent effects before MERGE |
| `project dependency discovery`, `database dependents` | Reviews discovery or reads saved graph evidence |
| `postgres restart npm test parallel` | Prepares a Phase 9 conflict review only |
| `last 2h changes`, `files created today` | Queries recorded history. Today uses local midnight and displays UTC bounds |
| `test errors open tag needs-fixing` | Reviews a verified test, then resolves, opens and tags validated locations in stages |
| `open them`, `their git status` | Uses the latest compatible collection if still valid |

Names in examples must exist unless the command creates them. Use
`:native PROGRAM ARGS` for explicit native execution, `ref COMMAND` for
registered commands and `:ask TEXT` for interpretation. Quote paths with
spaces. Use `@@name` for a literal leading @. There is no shell expansion,
piping, redirection, chaining, interactive child terminal or OS sandbox.
Use the original terminal for advanced shell syntax. Explicit commands run
with your privileges and can change files. Prefer previews when unsure.

## Previews, AI and local data

```powershell
ref ask "save cwd project" --dry-run
ref --json ask "saved refs" --dry-run
ref shell --history off
```

Dry runs can inspect local context. They skip execution and saving.
Requests with external effects or storage changes require a terminal and
a separate yes for each reviewed stage. Approval expires after two minutes.
Results are bound by identity. A later cancellation leaves completed work
in place. A failing test may still produce diagnostics and retains its
nonzero status. Only the existing verified Node test contracts are supported
for requests. Use explicit `ref capture` for other runners you trust.
Unknown parallel effects, stopped-only discovery, process-to-project
inference and unregistered CPU, memory or author fields are unavailable.
Missing historical events cannot be recovered.

Inside `ref shell`, use `list` to find a saved reference. Direct commands such
as `inspect @2` stay local. The offline interpreter identifies the requested
read and its target separately, so `just inspect @2 now`, `please examine @2`
and `could you describe @2 for me?` all request inspection. It can ask which
resource you meant. Use `:native` to explicitly run a program such as `just`
when its arguments look like a request to inspect a reference.

Normal commands work without an API key, an AI extra or a model download.
RefShell checks the local command grammar first. For less familiar English
phrasing it uses a compact semantic classifier built from MiniLM word vectors.
Try 'What do you know about @2?', 'What have I saved?' or 'What does @2 rely on?'.
The model matches read requests and paraphrased verbs. Local patterns validate
arguments before building a command. Check the preview with ref ask --dry-run.

Unresolved requests stay offline by default. Optional cloud interpretation
requires the AI extra, explicit provider selection (for example 'ref shell
--provider groq') and per-request approval. A recognized local read stays
local even when a provider is selected. Features such as AI timeline review
have separate cloud settings. Review the filtered phrase before entering
the entire displayed send code. Press Enter to decline. Each user supplies
their own key for cloud features via GROQ_API_KEY or OPENAI_API_KEY. Groq
can also prompt privately after approval for an unfamiliar phrase.
Never ship credentials in the package or paste them into command history.

By default the arrow keys recall only fixed forms such as `pwd`, `list`
and `git status` in memory. `--history local` opts into the last 100 such
entries in shell-history.txt in the RefShell data directory (overridable
with REFSHELL_HOME). Use `:clear-history` in that mode to clear the file.
`--history off` disables recall. `:clear-context` forgets conversational
selections. Neither command erases saved references, notes, captured output
or approval receipts in SQLite. Ctrl+C cancels input or requests task
interruption. Child descendants may survive depending on the OS.
EOF or `exit` closes the session. Run `doctor` to check missing tools.

## English command examples

Start ref shell. Use your own references and plan IDs. Enter 'where am I?',
'go to @project', 'show all commands', 'clear the screen' or 'leave RefShell'
for session controls. For a preview try ref ask "list Docker containers" --dry-run.
Provider queries require the usual local tools and account access. Container
restart and history purge requests only preview. Use direct commands for
custom programs. Plan application still requires its own approval.

| Request | Planned command |
| --- | --- |
| `check my installation` | `ref doctor` |
| `please save my current directory as home` | `ref pin . --as home` |
| `Show me my references` | `ref list` |
| `What is the path of @readme?` | `ref show '@readme.path'` |
| `Tell me more about @readme` | `ref inspect '@readme'` |
| `Forget the alias @readme` | `ref forget '@readme'` |
| `list files here` | `ref ls .` |
| `list files here and save them as allFiles` | `ref ls . --save allFiles` |
| `could you open @readme?` | `ref open '@readme'` |
| `run git status` | `ref run -- git status` |
| `capture git status as worktree` | `ref capture '@worktree' -- git status` |
| `resolve errors from @test and save as issues` | `ref resolve '@test' --type file --save issues` |
| `list Docker containers` | `ref select --type container` |
| `list Kubernetes pods in namespace team` | `ref select --type pod --namespace team` |
| `show AWS EC2 instances in us-east-1` | `ref select --type ec2 --region us-east-1` |
| `list S3 buckets in ap-south-1` | `ref select --type s3 --region ap-south-1` |
| `list RDS databases in eu-west-1` | `ref select --type rds --region eu-west-1` |
| `create group docs from @files` | `ref group create docs --from '@files'` |
| `Label @readme as important` | `ref tag '@readme' important` |
| `remove the tag important from @readme` | `ref untag '@readme' important` |
| `find everything tagged important` | `ref find --tag important` |
| `leave a note on @readme saying Check This Later` | `ref note '@readme' 'Check This Later'` |
| `set owner of @readme to Team Blue` | `ref meta set '@readme' owner 'Team Blue'` |
| `get metadata owner of @readme` | `ref meta get '@readme' owner` |
| `unset owner on @readme` | `ref meta unset '@readme' owner` |
| `preview AI discovery` | `ref ai discover --preview --no-runtime` |
| `what happens if I stop @web?` | `ref ai impact 'docker stop app'` |
| `scan project relationships` | `ref graph discover --project . --no-runtime` |
| `show the project graph` | `ref graph show --project .` |
| `What does @readme need?` | `ref dependencies '@readme'` |
| `what depends on @readme?` | `ref dependents '@readme'` |
| `follow @readme to repository and save as repo` | `ref follow '@readme' --to repository --save repo` |
| `enrich @readme with git status and last commit` | `ref enrich '@readme' --with 'git.status,git.lastCommit'` |
| `show Docker ports for @web` | `ref enrich '@web' --with docker.ports` |
| `review plan abc123abc123` | `ref plan show abc123abc123` |
| `apply plan abc123abc123` | `ref apply abc123abc123` |
| `list src and tests in parallel` | `ref merge 'ls src' 'ls tests' --parallel` |
| `check conflicts between ls build and mkdir build` | `ref merge 'ls build' 'mkdir build' --parallel --ai --dry-run` |
| `show the last 25 lines of logs for @web` | `ref logs '@web' --tail 25` |
| `preview restart of @web` | `ref restart '@web' --dry-run` |
| `show changes for the last 2 hours` | `ref timeline . --last 2h --all` |
| `start tracking this project` | `ref track . --metadata-only` |
| `check tracking status` | `ref track-status .` |
| `review privacy report` | `ref privacy inspect .` |
| `preview purge of tracking history` | `ref privacy purge .` |
| `make a folder called reports` | `mkdir reports` |
| `generate a group called docs from @files` | `ref group create docs --from '@files'` |
| `present the path of @readme` | `ref show '@readme.path'` |
| `please tag @readme with important and review now` | `ref tag '@readme' --tag 'important,review'` |
| `hey could you list my references for me?` | `ref list` |
| `please add a note to @readme saying Review now?` | `ref note '@readme' 'Review now?'` |
| `show #important` | `ref find --tag important` |
| `obtain metadata owner for @readme` | `ref meta get '@readme' owner` |
