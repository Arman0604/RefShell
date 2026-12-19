"""Bounded project inventory. Only consented, screened text reaches snapshot storage."""

import hashlib
import os
import re
import stat
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from refshell.adapters import filesystem as fs
from refshell.core.models import Local, RefError
from refshell.core.privacy import has_key_or_url_credentials

EXCLUDE = {
    "node_modules",
    "venv",
    "__pycache__",
    "build",
    "dist",
    "target",
    "out",
    "coverage",
    "htmlcov",
    "vendor",
    "cache",
    "obj",
    "bin",
    "__pypackages__",
}
PRIVATE = re.compile(
    r"credential|secret|password|passwd|token|private|id_(rsa|dsa|ed25519|ecdsa)|"
    r"(?:^|[._-])(?:api[_-]?key|auth|key|env|netrc|kubeconfig)(?:[._-]|$)|"
    r"\.(?:pem|der|key|p12|pfx|jks|kdbx|crt|cer|keystore|pyc)$",
    re.I,
)
TEXT = set(
    [
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".css",
        ".html",
        ".htm",
        ".json",
        ".yaml",
        ".yml",
        ".md",
        ".mdx",
        ".txt",
        ".rst",
        ".toml",
        ".go",
        ".rs",
        ".java",
        ".cpp",
        ".c",
        ".h",
        ".hpp",
        ".cs",
        ".kt",
        ".swift",
        ".rb",
        ".php",
        ".sql",
        ".xml",
        ".sh",
        ".ps1",
        ".vue",
        ".svelte",
        ".scss",
        ".dart",
        ".r",
        ".lua",
        ".ini",
    ]
)
SENSITIVE = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY|(?i:\bbearer\s+\S+|(?:password|secret|api[_-]?key|"
    r"token|access[_-]?key|passwd|cookie|authorization|credential)s?\b['\x22]?\s*[:=])|"
    r"\b(?:glpat-|github_pat_|xox[baprs]-|AIza)[A-Za-z0-9_-]{10,}"
)


@dataclass(frozen=True)
class Options:
    content: bool = False
    max_files: int = 5000
    max_kib: int = 256
    max_mib: int = 100
    days: int = 7
    ignore: tuple[str, ...] = ()
    runtime: bool = False

    def __post_init__(self) -> None:
        if not (
            1 <= self.max_files <= 5000
            and 1 <= self.max_kib <= 256
            and 1 <= self.max_mib <= 100
            and 1 <= self.days <= 30
            and len(self.ignore) <= 64
            and all(0 < len(g) <= 256 for g in self.ignore)
        ):
            raise RefError("tracking_limits", "Check tracking limits and ignore patterns.")


@dataclass(frozen=True)
class File:
    identity: tuple[int, int, int | None]
    size: int
    mtime: int
    digest: str | None
    reason: str | None


def _read(path: Path, info: os.stat_result, limit: int) -> tuple[bytes | None, str | None]:
    if path.suffix.lower() not in TEXT and path.name.lower() not in {
        "readme",
        "makefile",
        "dockerfile",
    }:
        return None, "other_format"
    if info.st_size > limit:
        return None, "too_large"
    # Match the opened handle to the checked entry before reading any bytes.
    with path.open("rb") as stream:
        current = os.fstat(stream.fileno())
        if (
            not os.path.samestat(info, current)
            or current.st_nlink != 1
            or path.resolve(strict=True) != path
            or not stat.S_ISREG(current.st_mode)
        ):
            raise OSError
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    if (
        len(data) != info.st_size
        or after.st_mtime_ns != info.st_mtime_ns
        or not os.path.samestat(info, path.lstat())
        or path.resolve(strict=True) != path
    ):
        raise OSError
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        return None, "non_text"
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        return None, "non_text"
    if SENSITIVE.search(text) or has_key_or_url_credentials(text):
        return None, "sensitive"
    return data, None


class Inventory:
    def __init__(self, root: Local, home: Path, options: Options):
        self.local = root
        self.root = Path(root.path)
        self.home = home.resolve()
        self.options = options
        self.skipped: Counter[str] = Counter()
        self.incomplete = False
        self.visited = 0

    def entries(self, folder: str | None) -> Iterator[os.DirEntry[str]]:
        """Shared by the Watchdog polling adapter and independent reconciliation."""
        directory = Path(folder or self.root)
        if directory == self.root:
            self.visited = 0
            self.skipped.clear()
            self.incomplete = False
            fs.properties(self.local)
        if (
            not directory.is_relative_to(self.root)
            or directory.resolve(strict=True) != directory
            or directory.is_junction()
            or directory.is_symlink()
        ):
            raise OSError
        if len(directory.relative_to(self.root).parts) > 32:
            self.skipped["depth_limit"] += 1
            self.incomplete = True
            return
        with os.scandir(directory) as entries:
            for entry in entries:
                self.visited += 1
                if self.visited > 25000:
                    self.incomplete = True
                    self.skipped["entry_limit"] += 1
                    break
                path = Path(entry.path)
                name = entry.name.lower()
                relative = path.relative_to(self.root).as_posix()
                if (
                    name.startswith(".")
                    or name in EXCLUDE
                    or name.endswith(".egg-info")
                    or PRIVATE.search(name)
                    or has_key_or_url_credentials(entry.name)
                    or path.is_relative_to(self.home)
                    or not relative.isprintable()
                    or len(relative) > 1024
                    or any(
                        fnmatchcase(relative.lower(), g.lower()) or fnmatchcase(name, g.lower())
                        for g in self.options.ignore
                    )
                ):
                    self.skipped["excluded"] += 1
                    continue
                try:
                    if entry.is_symlink() or path.is_junction():
                        self.skipped["link"] += 1
                        continue
                except OSError:
                    self.incomplete = True
                    self.skipped["unreadable"] += 1
                    continue
                yield entry

    def scan(
        self, previous: dict[str, File], refresh: bool
    ) -> tuple[dict[str, File], dict[str, bytes]]:
        files: dict[str, File] = {}
        blobs: dict[str, bytes] = {}
        todo = [self.root]
        budget = self.options.max_mib * 1024 * 1024
        while todo:
            try:
                for entry in self.entries(str(todo.pop())):
                    path = Path(entry.path)
                    info = path.lstat()
                    if stat.S_ISDIR(info.st_mode):
                        todo.append(path)
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        self.skipped["link_or_special"] += 1
                        continue
                    if len(files) >= self.options.max_files:
                        self.skipped["file_limit"] += 1
                        self.incomplete = True
                        continue
                    name = path.relative_to(self.root).as_posix()
                    identity = (info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None))
                    cached = previous.get(name)
                    if (
                        cached
                        and (not refresh or cached.reason == "quota")
                        and cached.identity == identity
                        and cached.size == info.st_size
                        and cached.mtime == info.st_mtime_ns
                    ):
                        files[name] = cached
                        if cached.reason:
                            self.skipped[cached.reason] += 1
                        continue
                    reason: str | None = "metadata_only"
                    data = None
                    if self.options.content:
                        data, reason = _read(path, info, self.options.max_kib * 1024)
                    digest = None
                    if data is not None:
                        digest = hashlib.sha256(data).hexdigest()
                        if digest not in blobs:
                            if len(data) > budget:
                                digest, reason = None, "quota"
                            else:
                                blobs[digest] = data
                                budget -= len(data)
                    if reason:
                        self.skipped[reason] += 1
                    files[name] = File(
                        identity,
                        info.st_size,
                        info.st_mtime_ns,
                        digest,
                        reason,
                    )
            except (OSError, RuntimeError):
                self.incomplete = True
                self.skipped["unreadable"] += 1
        fs.properties(self.local)
        return files, blobs
