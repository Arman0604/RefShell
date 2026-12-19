"""Foreground observation. Notifications wake a bounded reconciliation pass."""

import os
import threading
from collections.abc import Callable
from importlib import import_module
from pathlib import Path

from refshell.adapters import git
from refshell.core.models import Local, RefError
from refshell.core.storage import Store
from refshell.timeline.inventory import Inventory
from refshell.timeline.journal import Session
from refshell.timeline.service import _target


def project(store: Store, token: str) -> Local:
    item, repo = _target(store, token)
    path = Path(item.path)
    if (
        item.kind != "directory"
        or path.parent == path
        or path == Path.home()
        or path.is_relative_to(store.path.parent.parent.resolve())
    ):
        raise RefError(
            "tracking_target", "Select a project folder outside RefShell's data directory."
        )
    if repo and git.worktree(path) != repo:
        raise RefError("stale_reference", "Git worktree identity changed.", 3)
    return item


class Wakeups:
    """Coalesce repeated notifications without retaining untrusted paths."""

    def __init__(self) -> None:
        self.lock = threading.Condition()
        self.pending = 0

    def dispatch(self, event: object) -> None:
        with self.lock:
            self.pending = min(self.pending + 1, 257)
            self.lock.notify()

    def drain(self, timeout: float = 0) -> bool:
        with self.lock:
            if not self.pending and timeout:
                self.lock.wait(timeout)
            overflow = self.pending > 256
            self.pending = 0
            return overflow


def watch(session: Session, ready: Callable[[], None], stop: threading.Event | None = None) -> None:
    try:
        polling = import_module("watchdog.observers.polling")
    except ImportError:
        raise RefError(
            "tracking_unavailable", "Install the optional refshell[track] extra.", 4
        ) from None
    inventory = Inventory(session.root, session.store.path.parent.parent, session.options)
    signals = Wakeups()
    # Filter even the observer's directory walk. Native recursive watches can
    # traverse excluded trees or junctions on some platforms.
    observer = polling.PollingObserverVFS(os.lstat, inventory.entries, polling_interval=0.65)
    observer.schedule(signals, session.root.path, recursive=True)
    session.start()
    done = False
    try:
        try:
            observer.start()
            ready()
            while stop is None or not stop.is_set():
                overflow = signals.drain(5)
                if not observer.is_alive() or not all(t.is_alive() for t in observer.emitters):
                    raise RefError("tracking_interrupted", "File observer stopped unexpectedly.", 6)
                session.sync(overflow=overflow)
        except KeyboardInterrupt:
            pass
        finally:
            observer.stop()
            if observer.is_alive():
                observer.join()
        # Final reconciliation covers pending notifications and edits between polls.
        session.sync(overflow=signals.drain())
        done = True
    except OSError:
        raise RefError("tracking_interrupted", "Cannot read this project safely.", 6) from None
    finally:
        session.close(interrupted=not done)
