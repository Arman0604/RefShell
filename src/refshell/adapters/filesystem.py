"""Resolve and revalidate local paths. Never search the implicit current directory."""

import os
import stat
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

from refshell.core.models import Local, RefError

# One prompt can move between folders without changing global process state.
session_directory: ContextVar[Path | None] = ContextVar("session_directory", default=None)


def cwd() -> Path:
    return session_directory.get() or Path.cwd()


def _unsafe_windows_path(path: Path) -> bool:
    if path.drive.startswith("\\\\") or ":" in str(path)[len(path.drive) :]:
        return True
    if hasattr(os.path, "isreserved"):
        return bool(os.path.isreserved(path))
    return path.is_reserved()


def canonical(path: Path, *, executable: bool = False) -> Path:
    try:
        if os.name == "nt" and _unsafe_windows_path(path):
            raise RefError("unsupported_path", "Use a local file or directory.")
        path = path.expanduser()
        if not path.is_absolute() and session_directory.get() is not None:
            path = cwd() / path
        resolved = path.resolve(strict=True)
        # Preserve the final launcher symlink for POSIX virtual environments.
        return path.parent.resolve(strict=True) / path.name if executable else resolved
    except (OSError, ValueError, RuntimeError):
        raise RefError("missing_target", "Path is missing or inaccessible.", 3) from None


def _check_program(path: Path) -> None:
    if os.name == "nt" and any(
        p.suffix.lower() not in (".exe", ".com") for p in (path, path.resolve())
    ):
        raise RefError("unsafe_launcher", "Use a native executable instead of a batch file.", 5)
    if not os.access(path, os.X_OK):
        raise RefError("not_executable", "File is not executable.", 4)


def local(path: Path, *, executable: bool = False) -> Local:
    path = canonical(path, executable=executable)
    try:
        info = path.stat()
        if stat.S_ISREG(info.st_mode):
            if executable:
                _check_program(path)
        elif not stat.S_ISDIR(info.st_mode) or executable:
            raise RefError("unsupported_target", "Expected a regular file or directory.", 3)
    except OSError:
        raise RefError("missing_target", "Cannot read file identity.", 3) from None
    return Local(
        kind="executable" if executable else "directory" if stat.S_ISDIR(info.st_mode) else "file",
        path=str(path),
        device=info.st_dev,
        inode=info.st_ino,
        birth_ns=getattr(info, "st_birthtime_ns", None),
    )


def properties(item: Local) -> dict[str, str | int]:
    path = Path(item.path)
    try:
        current = local(path, executable=item.kind == "executable")
        if current.model_copy(update={"resource_id": item.resource_id}) != item:
            raise RefError("stale_reference", "Identity changed.", 3)
        info = path.stat()
    except (OSError, RefError):
        raise RefError(
            "stale_reference", "Target missing or changed. Pin it again explicitly.", 3
        ) from None
    data: dict[str, str | int] = {"path": item.path, "name": path.name or path.anchor}
    if item.kind != "executable":
        data.update(
            size=info.st_size, modified_at=datetime.fromtimestamp(info.st_mtime, UTC).isoformat()
        )
    return data


def search_path(filename: str) -> Path | None:
    if not filename or Path(filename).name != filename or filename in (".", ".."):
        return None
    excluded = {Path.cwd().resolve(), cwd().resolve()}
    for entry in os.get_exec_path():
        directory = Path(entry)
        if not directory.is_absolute() or directory.drive.startswith("\\\\"):
            continue
        try:
            if directory.resolve() in excluded:
                continue
            candidate = directory / filename
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
        except (OSError, RuntimeError):
            continue
    return None


def program(name: str) -> Local:
    if not name or name.startswith("-") or "\0" in name:
        raise RefError("invalid_tool", "Specify an executable name or path.")
    path = Path(name)
    if path.name != name:
        return local(path, executable=True)
    if os.name == "nt" and path.suffix.lower() in (".bat", ".cmd"):
        raise RefError("unsafe_launcher", "Batch launchers are unsupported.", 5)
    if os.name == "nt" and path.suffix.lower() not in (".exe", ".com"):
        name += ".exe"
    found = search_path(name)
    if not found:
        raise RefError(
            "missing_tool", "Executable unavailable. Check PATH or use an absolute path.", 4
        )
    return local(found, executable=True)


def directory_items(directory: Local) -> list[Local]:
    if directory.kind != "directory":
        raise RefError("not_directory", "ls requires a directory.")
    properties(directory)
    try:
        members = []
        with os.scandir(directory.path) as entries:
            for index, entry in enumerate(entries):
                if index >= 1000:
                    raise RefError(
                        "listing_limit", "Choose a directory with at most 1000 entries.", 6
                    )
                path = Path(entry.path)
                if entry.is_symlink() or path.is_junction():
                    continue
                if entry.is_file(follow_symlinks=False) or entry.is_dir(follow_symlinks=False):
                    item = local(path)
                    if Path(item.path).parent != Path(directory.path):
                        raise RefError("directory_changed", "Directory changed during listing.", 3)
                    members.append(item)
        properties(directory)
        return sorted(members, key=lambda m: (m.path.casefold(), m.path))
    except OSError:
        raise RefError("inaccessible_directory", "Cannot list directory.", 3) from None


def read_member(root: Path, item: Local, label: str, limit: int) -> bytes:
    path = root / label
    if path.parent != root or Path(item.path) != path or path.is_symlink() or path.is_junction():
        raise ValueError
    properties(item)
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino) != (item.device, item.inode) or info.st_nlink != 1:
            raise ValueError
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError
        raw = stream.read(limit + 1)
    if len(raw) > limit or b"\x00" in raw:
        raise ValueError
    properties(item)
    return raw
