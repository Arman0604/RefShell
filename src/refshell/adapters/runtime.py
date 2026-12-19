"""Bounded local process and TCP listener observations."""

import time
from dataclasses import dataclass, field
from pathlib import Path

import psutil


@dataclass
class Sample:
    # A recycled PID is a different process.
    processes: dict[tuple[int, float], set[int] | None] = field(default_factory=dict)
    partial: bool = False
    enumerated: set[int] | None = None


def sample(root: Path) -> Sample:
    result = Sample()
    seen: set[int] = set()
    deadline = time.monotonic() + 2
    for index, candidate in enumerate(psutil.process_iter()):
        if index >= 4096 or len(result.processes) >= 128 or time.monotonic() >= deadline:
            result.partial = True
            break
        try:
            seen.add(candidate.pid)
            proc = psutil.Process(candidate.pid)
            identity = (proc.pid, proc.create_time())
            cwd = Path(proc.cwd())
            if not cwd.is_absolute() or not cwd.is_relative_to(root):
                continue
            if not cwd.resolve(strict=True).is_relative_to(root):
                continue
            ports: set[int] | None = None
            try:
                ports = {
                    c.laddr.port
                    for c in proc.net_connections(kind="tcp")
                    if c.status == psutil.CONN_LISTEN and c.laddr
                }
                if len(ports) > 64:
                    ports = None
                    result.partial = True
            except (psutil.AccessDenied, NotImplementedError):
                result.partial = True
            if proc.is_running() and proc.cwd() == str(cwd):
                result.processes[identity] = ports
        except psutil.NoSuchProcess:
            continue
        except (psutil.Error, OSError, NotImplementedError, RuntimeError):
            result.partial = True
    else:
        result.enumerated = seen
    return result
