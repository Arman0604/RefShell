"""Read-only diagnostics. Never connect to a Docker engine or load optional modules."""

import os
import platform
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from shutil import which

from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.core.config import Settings


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


@dataclass(frozen=True)
class Report:
    checked_at: datetime
    checks: list[Check]


def utc_now() -> datetime:
    return datetime.now(UTC)


def _docker_context(docker: str) -> list[Check]:
    # Inspect local CLI metadata only. Never print the endpoint or child diagnostics.
    host = os.getenv("DOCKER_HOST")
    if not host or os.getenv("DOCKER_CONTEXT"):
        try:
            result = subprocess.run(
                [docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                cwd=fs.session_directory.get(),
                env=launch.child_env(None),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=True,
            )
            host = result.stdout.decode("utf-8").strip()
        except (OSError, UnicodeError, subprocess.SubprocessError):
            return [
                Check("Docker context", "unknown", "Check docker context ls."),
                Check("Docker daemon", "skipped", "Cannot determine the active endpoint."),
            ]
    if re.fullmatch(r"npipe:////\./pipe/[a-zA-Z0-9_.-]+", host) and os.name == "nt":
        endpoint = Path(r"\\.\pipe") / host.rsplit("/", 1)[1]
        detected = endpoint.exists()
    elif host.startswith("unix:///") and not host.startswith("unix:////") and os.name == "posix":
        try:
            detected = Path(host.removeprefix("unix://")).is_socket()
        except (OSError, ValueError):
            detected = False
    else:
        return [
            Check("Docker context", "skipped", "Remote or unsupported endpoint."),
            Check("Docker daemon", "skipped", "Only local pipes and sockets are checked."),
        ]
    return [
        Check("Docker context", "local", "Local IPC endpoint selected."),
        Check("Docker daemon", "detected", "Endpoint present. Readiness unverified.")
        if detected
        else Check("Docker daemon", "unknown", "Endpoint unavailable. Check the engine."),
    ]


def _find_tool(command: str, path: str) -> str | None:
    if os.name != "nt":
        return which(command, path=path)
    # Windows distributions can include a POSIX script next to the real launcher.
    # Use explicit suffixes and F_OK to avoid the implicit current-directory lookup.
    for suffix in (".exe", ".cmd", ".bat"):
        candidate = which(command + suffix, path=path, mode=os.F_OK)
        if candidate and candidate.lower().endswith(suffix):
            return candidate
    return None


def diagnose(settings: Settings, clock: Callable[[], datetime] = utc_now) -> Report:
    checks = [
        Check("Python", "available", platform.python_version()),
        Check("Config", "defaults" if settings.using_defaults else "loaded", "config.toml"),
    ]
    # Do not implicitly search the working directory on Windows.
    path = os.pathsep.join(
        os.path.normpath(p)
        for p in os.get_exec_path()
        if Path(p).is_absolute() and Path(os.path.normpath(p)) != Path.cwd()
    )
    for label, command in (
        ("Git", "git"),
        ("Docker", "docker"),
        ("Kubernetes", "kubectl"),
        ("VS Code", "code"),
        ("Node.js", "node"),
    ):
        executable = _find_tool(command, path)
        if executable:
            checks.append(Check(label, "found", f"{command} on PATH"))
            if command == "docker":
                if os.name == "nt" and not executable.lower().endswith(".exe"):
                    checks.append(Check("Docker context", "skipped", "Requires docker.exe."))
                    checks.append(Check("Docker daemon", "skipped", "Cannot inspect context."))
                else:
                    checks.extend(_docker_context(executable))
        else:
            checks.append(Check(label, "missing", f"Optional. Add {command} to PATH."))
            if command == "docker":
                for item in ("Docker context", "Docker daemon"):
                    checks.append(Check(item, "skipped", "Docker CLI unavailable."))

    for package, extra in (
        ("boto3", "aws"),
        ("openai", "ai"),
        ("langgraph", "ai"),
        ("watchdog", "track"),
    ):
        try:
            checks.append(Check(package, "installed", version(package)))
        except PackageNotFoundError:
            checks.append(Check(package, "missing", f"Optional extra [{extra}]"))
    return Report(clock(), checks)
