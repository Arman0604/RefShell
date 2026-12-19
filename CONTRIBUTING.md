# Contributing to RefShell

Work from a feature branch with Python 3.12 or 3.13 and Git. Create and
activate a local virtual environment. Run these checks from the checkout.

```text
python -m pip install --upgrade "pip>=26.2"
python -m pip install -c constraints-dev.txt -c constraints-ai.txt -e ".[dev,ai,track]"
python -m pip check
python -m pytest --cov=refshell --cov-report=term
ruff check .
ruff format --check .
mypy src/refshell
```

Use isolated REFSHELL_HOME directories, temporary repositories, fake
providers and fixture tools. Keep real secrets, personal paths and live
services out of tests. Verify that invalid input has no side effects.
Include CLI and JSON compatibility checks and update the command guide.
Keep optional imports lazy. Review any new persistence, permissions,
network calls, shell parsing or platform assumptions with the maintainer.

In a change request describe the user-visible change, tests run and
platforms skipped. Never upload a package as part of a pull request.
See [security reporting](SECURITY.md) and [release checks](docs/release.md).
