# RefShell

[Install from PyPI](#install-from-pypi) · [RefShell 1.2.0 on PyPI](https://pypi.org/project/refshell/1.2.0/) · Python 3.12 or 3.13

**A resource-oriented terminal for developers, with reusable references, natural-language commands and dependency-aware execution.**

RefShell lets you save a file, project, Git repository, process, container or command result under a short reference such as `@project`. You can reuse that reference across terminal sessions, inspect its details, discover its relationships and organize it with tags and metadata.

Local English interpretation is built in. Routine RefShell commands and supported natural-language requests work without an AI API key or a model download. Optional Groq and OpenAI integration provides additional model-assisted analysis.

![Recorded RefShell demo showing diagnostic resolution, relationships and conflict review](docs/demo.gif)

## Contents

- [Why RefShell?](#why-refshell)
- [Features](#features)
- [Install from PyPI](#install-from-pypi)
- [Quick start](#quick-start)
- [Installation from GitHub](#installation-from-github)
- [Feature walkthrough](#feature-walkthrough)
- [Natural-language commands and AI](#natural-language-commands-and-ai)
- [Infrastructure integrations](#infrastructure-integrations)
- [Tech stack](#tech-stack)
- [Architecture](#architecture)
- [Privacy and limitations](#privacy-and-limitations)
- [Documentation and development](#documentation-and-development)

## Why RefShell?

Development tasks often require moving between terminal commands, source files, logs, Git repositories, containers and infrastructure tools. RefShell brings these resources into a reusable, searchable workflow.

| Common problem | How RefShell helps |
| --- | --- |
| Repeatedly copying long paths or container identifiers | Pin resources once and reuse their short references. |
| Losing useful command output | Capture output and inspect it in a later session. |
| Finding the source of a failed test | Resolve diagnostic locations and open the corresponding files. |
| Switching between Git, Docker and project information | Follow related resources and enrich references with provider metadata. |
| Understanding dependencies before making changes | Explore a resource graph and review the potential impact of a service disruption. |
| Running commands in the wrong order | Detect supported execution conflicts and review a proposed plan. |
| Understanding what changed | Query recorded commits, command activity and tracked local edits. |
| Remembering command syntax | Use ordinary English for supported operations, or ask for command help. |

## Features

| Feature | Capabilities |
| --- | --- |
| Resource references | `pin`, `list`, `show`, `inspect`, `open`, `forget`, `run` |
| Capture and resolve | Save command output and identify file locations in supported diagnostics. |
| Resource navigation | Follow typed relationships, including file to Git repository and container to image. |
| Enrichment | Add Git status, last commit information and supported Docker fields. |
| Organization | Create collections, filter resources, attach tags, notes and metadata. |
| Relationship graphs | Discover resources and query dependencies and dependents. |
| Execution planning | Merge independent commands, detect supported conflicts and review saved plans. |
| Timeline | Review dated Git history, captured runs and foreground tracker observations. |
| AI assistance | Preview discovery evidence, analyze potential service impact and optionally request cloud review. |
| Smart terminal | Combine direct commands and supported natural-language requests in one interactive prompt. |

Explore files, folders, URLs, executables, processes, TCP endpoints, Git repositories and commits, Docker containers and images, Kubernetes pods, AWS EC2/RDS/S3 resources, collections and saved command results.

## Install from PyPI

Open PowerShell or a terminal in a folder you want to work with. Use Python **3.12 or 3.13** and activate your preferred Python environment. You can start without cloning the repository or setting up an API key.

```sh
python --version
python -m pip install --upgrade refshell
ref --version
ref shell
```

The install command also upgrades an existing installation. To install [version 1.2.0](https://pypi.org/project/refshell/1.2.0/) specifically, use `python -m pip install "refshell==1.2.0"` instead.

If your terminal cannot find `ref` or reports an older version, run `python -m refshell --version` and `python -m refshell shell` with the same Python you used for installation.

## Quick start

Once you see the `ref>` prompt, enter these commands one at a time. Leave out the prompt itself.

```text
help
pin . --as project
show @project.path
inspect @project
list
exit
```

`pin` saves the current folder as `@project`. The next commands display its full path, inspect the folder and list your saved references. If the name is already taken, choose another name and use it throughout the example.

`exit` returns you to your original terminal. Your references persist, so you can inspect the same folder later without starting an interactive session.

```sh
ref inspect '@project'
ref --help
ref doctor
```

### Optional PyPI extras

Run these in your regular terminal. Install only the extras you need.

| Feature | Command |
| --- | --- |
| AWS resources | `python -m pip install "refshell[aws]"` |
| Foreground file tracking | `python -m pip install "refshell[track]"` |
| Optional Groq or OpenAI review | `python -m pip install "refshell[ai]"` |

To uninstall RefShell from this Python environment, run `python -m pip uninstall refshell`.

## Installation from GitHub

Use this option to work with the source code or run the bundled demo projects.

### Requirements

- Python **3.12 or 3.13**.
- Git to clone the repository and use Git-related features.
- A terminal such as PowerShell, Bash or Zsh.

Docker, kubectl, AWS credentials, an editor such as VS Code and Node.js are only needed for the integrations that use them.

### Windows (PowerShell)

Copy the HTTPS clone URL from the repository's **Code** menu on GitHub. Replace `YOUR_USERNAME` below with the repository owner's GitHub username.

```powershell
git clone https://github.com/YOUR_USERNAME/RefShell.git
cd RefShell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\ref.exe doctor
.\.venv\Scripts\ref.exe shell
```

Alternatively, activate the virtual environment from the repository directory to make `ref` available in your current terminal.

```powershell
.\.venv\Scripts\Activate.ps1
ref shell
```

If activation is blocked by your terminal's execution policy, the full executable path in the first example works without changing that policy. If the Windows `py` launcher is unavailable, check `python --version` and use `python -m venv .venv` with a supported Python version.

### macOS and Linux

```bash
git clone https://github.com/YOUR_USERNAME/RefShell.git
cd RefShell
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install .
ref doctor
ref shell
```

Use the installed Python 3.13 interpreter instead if that is your supported version. If downloading a ZIP from GitHub, extract it, enter the extracted directory and start at virtual environment creation.

### Optional dependencies from source

Run these commands from the repository directory using your activated environment.

| Extra | Installation | Purpose |
| --- | --- | --- |
| AWS | `python -m pip install '.[aws]'` | AWS resource discovery and inspection |
| Tracking | `python -m pip install '.[track]'` | Foreground file tracking |
| Cloud AI | `python -m pip install '.[ai]'` | Optional Groq/OpenAI review |
| Development | `python -m pip install '.[dev]'` | Tests, linting, type checking and packaging |

If another application owns the command `ref`, use `python -m refshell` with the same arguments. Run `ref doctor` to check optional tools and `ref --version` to confirm installation.

### Try the repository README

Start RefShell from the cloned repository directory. Enter the following commands at the `ref>` prompt, one line at a time.

```text
pin README.md --as guide
show @guide.path
what do you know about @guide?
list
```

The references are saved locally and remain available in future sessions. Run `ref --help` in your terminal or type `help`, `ref --help`, or `-h` at the `ref>` prompt for the same guide. Use `help pin` inside RefShell or `ref pin --help` in your terminal for detailed syntax. Use `clear` to clear the screen and `exit` to return to your original terminal.

### Reference notation

| Syntax | Meaning |
| --- | --- |
| `@project` | A named reference |
| `@1` | A stable numeric alias assigned by RefShell |
| `@project.path` | A supported property of a reference |
| `@files[0]` | The first member of an ordered collection |
| `#review` | A dynamic selection by tag |

The following walkthrough uses the standalone `ref` command from an activated environment. Enter `exit` to return from the interactive prompt before trying these examples. Quote reference arguments in PowerShell, as shown in the examples. Run the local demo commands from the cloned repository root. Use unused names if your local store already contains these aliases.

## Feature walkthrough

### 1. Pin, inspect and reuse resources

```powershell
ref pin README.md --as readme
ref inspect '@readme'
ref show '@readme.path'
ref pin tool:python --as py
ref run -- '@py.path' --version
```

Use `ref open '@readme'` to request the configured editor. Use `ref forget '@readme'` to remove a saved alias while preserving the original file. References retain a verified resource identity, with stale or missing targets reported when relevant.

### 2. Capture output and resolve errors

Run the included intentionally failing Python example. The capture command returns the failing program's exit status and saves its output for later use.

```powershell
ref capture '@test' -- python -B examples/resolve_demo/demo.py
ref inspect '@test'
ref resolve '@test' --type file --save failedFiles
ref inspect '@failedFiles'
```

Use `ref open '@failedFiles'` to open the verified diagnostic locations in a compatible editor such as VS Code.

### 3. Follow relationships and enrich references

Inside a Git worktree, pin a file and discover its repository and Git metadata.

```powershell
ref pin README.md --as source
ref follow '@source' --to repository --save repo
ref enrich '@source' --with git.status,git.lastCommit
ref inspect '@source'
```

Other supported relationships include container to image, process to executable, and endpoint to owner.

### 4. Organize resources with collections and tags

```powershell
ref ls ./src/refshell --save sources
ref select --from '@sources' --type file --name '*.py' --save modules
ref group create reviewFiles --from '@modules'
ref tag '@reviewFiles[0]' review
ref note '@reviewFiles[0]' 'Review this module'
ref meta set '@reviewFiles[0]' owner backend-team
ref find --tag review
```

A collection preserves the identities and order of its members. Tag searches select resources dynamically.

### 5. Discover project relationships

Try the included project graph demo with static Compose manifests. It requires neither running services nor cloud AI.

```powershell
ref graph discover --project ./examples/graph_demo --no-runtime
ref graph show --project ./examples/graph_demo
ref dependencies service:web --project ./examples/graph_demo
ref dependents service:database --project ./examples/graph_demo
```

The graph distinguishes declared relationships, observed connections and inferred relationships. Evidence and coverage information show where each result came from.

### 6. Merge independent commands

```powershell
ref merge 'ls src' 'ls tests' --parallel --save listings
ref inspect '@listings'
```

RefShell organizes the command results, exit status, duration and output. Supported independent operations can execute in parallel. Sequential mode is available when ordering matters.

### 7. Detect conflicts and review a resolution plan

Listing a directory before it exists may fail. Preview a plan for the included merge demo.

```powershell
ref merge 'ls generated' 'mkdir generated' --cwd ./examples/merge_demo --parallel --ai --dry-run
```

RefShell can recommend creating the folder before listing it. The preview reports the conflict, the proposed order and a saved plan ID. Copy that ID to review the plan with `ref plan show PLAN_ID` or request execution with `ref apply PLAN_ID`. Applying it requires specific approval and revalidation. Planning requires no cloud API key.

### 8. Timeline and file tracking

```powershell
ref timeline . --last 2h --all
```

The timeline presents available dated events alongside current changes whose edit time is unknown. To collect future file changes, install the tracking extra and run the following in a separate terminal from the project directory.

```powershell
ref track . --metadata-only
```

Stop tracking with Ctrl+C. Run `ref track-status .` to check recorded coverage. Tracking content and runtime observations are additional opt-in settings.

### 9. AI discovery and impact analysis

```powershell
ref ai discover --project ./examples/graph_demo --preview --no-runtime
ref ai impact 'docker compose stop database' --project ./examples/graph_demo
```

These offline commands preview relationship evidence and possible service impact. Impact analysis examines available dependency paths without stopping the service. Optional cloud discovery can propose additional hypotheses using an explicitly selected provider.

### 10. Natural-language commands

See the following section for direct English usage of the same feature families.

## Natural-language commands and AI

Start `ref shell` and try the requests below. Replace aliases, plan IDs, regions and file names with resources that exist in your environment.

| Request inside RefShell | Intended operation |
| --- | --- |
| `please save my current directory as workspace` | Pin the current directory |
| `what do you know about @workspace?` | Inspect a saved reference |
| `show me my references` | List saved references |
| `follow @readme to repository and save as repo` | Navigate to a Git repository |
| `enrich @readme with git status and last commit` | Refresh Git metadata |
| `label @readme as important` | Tag a resource |
| `find everything tagged important` | Search by tag |
| `resolve errors from @test and save as issues` | Resolve captured diagnostics |
| `scan project relationships` | Discover a static resource graph |
| `list src and tests in parallel` | Plan independent folder listings |
| `check conflicts between ls build and mkdir build` | Preview a conflict resolution |
| `show changes for the last 2 hours` | Query the timeline |
| `list Docker containers` | List containers in the current context |
| `list Kubernetes pods in namespace default` | List pods in a namespace |
| `show AWS EC2 instances in us-east-1` | Read EC2 resources in a region |

Preview a natural-language request from your regular terminal with `ref ask "..." --dry-run`.

RefShell combines local parsing, a bundled semantic intent classifier derived from MiniLM word vectors and validation against its command catalog. Supported local requests require no separate inference server or API key. Unfamiliar or ambiguous requests may require clarification or an explicit command.

To enable optional cloud interpretation, install the `ai` extra and launch `ref shell --provider groq` or `ref shell --provider openai`. Each user configures their own `GROQ_API_KEY` or `OPENAI_API_KEY` privately. Groq also supports a hidden credential prompt for approved requests. RefShell previews filtered cloud requests and requires consent before sending them. Execution approval is separate.

More examples covering the command families are available in the [interactive shell guide](docs/shell.md#english-command-examples).

## Infrastructure integrations

| Integration | Supported operations | Local prerequisites |
| --- | --- | --- |
| Git | Repository and commit references, status, last commit and timeline | Git installed and a readable worktree |
| Docker | Container and image references, logs, enrichment, relationships and reviewed restart | Docker CLI with access to the intended engine/context |
| Kubernetes | Read-only pod selection, inspection and declared image relationships | `kubectl` with access to the intended context and namespace |
| AWS | Read-only EC2, RDS and S3 queries, plus supported network relationships | `aws` extra, authenticated AWS profile or supported credentials and region |

### Docker

List containers in the current Docker context, then choose the exact name of a container you want to inspect.

```powershell
ref select --type container
ref pin container:CONTAINER_NAME --as web
ref logs '@web' --tail 25
ref follow '@web' --to image --save webImage
ref enrich '@web' --with docker.status,docker.ports
```

Replace `CONTAINER_NAME` with an existing container name. `ref restart '@web' --dry-run` previews a restart. Actual restarts require confirmation.

### Kubernetes

```powershell
ref select --type pod --namespace default --save pods
ref pin '@pods[0]' --as api
ref inspect '@api'
ref graph discover --no-runtime --pod '@api'
```

Use an accessible namespace and select an existing pod. RefShell uses your current Kubernetes context and verifies the saved pod identity.

### AWS

Install the AWS extra and configure your own AWS access. Choose a region where you have permissions to read resources.

```powershell
ref select --type ec2 --region ap-south-1 --save fleet
ref pin '@fleet[0]' --as server
ref inspect '@server'
ref graph discover --no-runtime --aws '@server'
ref dependencies '@server'
```

Select EC2 instances, RDS database instances or general-purpose S3 buckets with `--type ec2`, `--type rds` or `--type s3`. Choose an existing collection member for subsequent inspection. AWS and Kubernetes integrations are read-only.

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.12/3.13 |
| CLI | Typer and Click |
| Interactive terminal | prompt-toolkit and Rich |
| Typed schemas and validation | Pydantic v2 |
| Persistent state | SQLite with schema migrations |
| User data directories | platformdirs |
| Resource graph | NetworkX, PyYAML and structured evidence |
| Runtime observation | psutil |
| Local language interpretation | MiniLM-derived English word vectors and typed intent parsing |
| Optional cloud analysis | LangGraph, OpenAI SDK and Groq-compatible API calls |
| Infrastructure adapters | Git CLI, Docker CLI, kubectl and optional boto3 |
| Optional foreground tracking | Watchdog |
| Packaging and quality | setuptools, pytest, Ruff, mypy and GitHub Actions |

## Architecture

```mermaid
flowchart TB
    A[CLI and interactive prompt] --> B[Command routing and intent interpretation]
    P[Optional cloud model review] -. approved proposals .-> B
    B --> C[Typed operation registry and validation]
    C --> D[Resource services and plan execution]
    D <--> E[(Local SQLite store)]
    D --> F[Resource and infrastructure adapters]
    E --> G[Transient NetworkX graph]
    D --> H[Rich terminal and JSON output]
    G --> H
```

Direct commands and natural-language requests share the resource services. The registry defines supported operations, and the execution layer reviews and validates plans. Adapters access external tools with structured arguments. SQLite persists identities, aliases, metadata, collections, command results, plans and recorded evidence. Rich provides structured terminal output, and `ref --json ...` provides machine-readable results.

