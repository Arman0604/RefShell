# Installing and verifying RefShell 1.0.0

## Support matrix

| System | Python 3.12 | Python 3.13 |
| --- | --- | --- |
| Windows 11 x64 | Local tests, Git, tracking, offline AI and packaging | Local tests, Git and tracking without the AI extra |
| Linux | CI configured, pending | CI configured, pending |
| macOS | CI configured, pending | CI configured, pending |

The CI workflow defines six platforms and interpreter combinations.
Current local verification is recorded in docs/progress.md in the source
repository. Live provider, real VS Code, Docker Desktop and hosted runner
results are separate from fixture coverage. Docker integration has its own
manual workflow for a disposable Linux engine.

## Install and troubleshoot

Use a fresh environment. Check the two hashes against SHA256SUMS from
a trusted channel, then install the matching wheel with
`python -m pip install ./refshell-1.0.0-py3-none-any.whl` or the source
archive with `python -m pip install ./refshell-1.0.0.tar.gz`.
For a writable developer checkout see [development](development.md).

| Symptom | First check |
| --- | --- |
| PowerShell displays Windows help | Run `ref shell` and wait for `ref>` before typing `help`. Use `exit` once at that prompt. |
| Command missing or wrong version | Activate the intended environment. Check `Get-Command ref -All` or `type -a ref`, then `python -m refshell --version`. |
| Activation blocked | Call the environment's Scripts/ref.exe directly on Windows. Keep your execution policy intact. |
| Git access denied | Verify ownership, permissions and that Git trusts this worktree. Use a checkout you own. Avoid disabling ownership checks globally. |
| Docker or editor unavailable | Run `ref doctor`. Check the local engine context or install the VS Code CLI for the integration you need. |
| Stale resource | Inspect it and explicitly pin a new identity. RefShell does not automatically replace it. |
| Missing changes | Check `ref track-status .`. The tracker cannot recover earlier edits. |
| AI unavailable | Use a local command, or install the AI extra and configure a supported provider and model. Keep keys private. |

## Backup before upgrade

Stop all tracker and writer sessions. Use a private destination outside
the project and synced folders. Run this with the existing installation
before opening the store with a newer version. It reads the current
database in read-only mode and creates a new backup without overwriting
another one.

```python
from contextlib import closing
from pathlib import Path
import sqlite3
from refshell.core.config import load_settings

source = load_settings().data_dir / "store" / "refshell.sqlite3"
destination = Path.home() / "refshell-before-upgrade.sqlite3"
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
    destination.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(destination)) as backup:
        db.backup(backup)
        print(backup.execute("PRAGMA integrity_check").fetchone())
```

Expect a single ok value. Backups can contain captured output and tracked
content. Protect and retire them separately. Use an isolated copy and
the matching program version to test recovery. A downgrade cannot undo
later writes or guarantee compatibility with a newer schema.

## Build and gate

Use the development environment in CONTRIBUTING.md and a fresh output
folder. Install Twine, Bandit and pip-audit in a separate tools environment.
Run the scanner against the application environment's site-packages.
Use explicit archive names in PowerShell.

```text
python -m build --no-isolation --outdir dist/1.0.0/packages
python tools/check_dist.py dist/1.0.0/packages
python tools/verify_install.py dist/1.0.0/packages
python -I benchmarks/baseline.py
```

The archive check requires exactly two files. It verifies metadata, entry
points, source and migration contents, known credential patterns, paths
and file types. It creates SHA256SUMS next to the packages folder.
Additionally run `twine check --strict` on both artifacts,
`bandit -r src/refshell -ll` and `pip-audit --skip-editable --path SITE_PACKAGES`.
Review all low-severity findings separately. Keep the CI matrix green
before releasing. The optional offline installation mode uses a populated
uv cache. A source build needs the declared build dependencies.

## Publication controls and recovery

This build is local. Obtain explicit maintainer approval for any upload,
including TestPyPI. Confirm the license, name ownership and CLI conflicts
first. An absent project page does not reserve a name. Set up two-factor
authentication, protected version tags and protected environments named
testpypi and pypi with required independent reviewers. Configure each index
to trust this repository, release.yml and the matching environment.
Follow the [PyPI Trusted Publishing guide](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
and [PyPA publishing action](https://github.com/pypa/gh-action-pypi-publish).

Workflow dispatch defaults to verification only. Only the publisher job
on a protected matching version tag requests an identity token. It uses
the verified archives with attestations enabled. Rehearse an approved
prerelease on TestPyPI with a unique version. Install dependencies from
trusted PyPI separately, then use the test index alone with --no-deps.
Never add a fallback index. Before a stable upload, review the exact
artifact digests, change log and test evidence again. Keep tags immutable.
If a public build is faulty, stop distribution, notify users, yank the
affected version where appropriate and issue a new patch version.
Never overwrite an existing version or restore databases automatically.
