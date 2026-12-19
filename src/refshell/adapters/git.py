"""Read worktree identity, fixed commits and NUL-delimited status via Git."""

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.core.models import Commit, GitFile, RefError, Repository, Worktree
from refshell.core.privacy import clean_output, redact


def environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_LITERAL_PATHSPECS="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_ALLOW_PROTOCOL="",
        LC_ALL="C",
    )
    return env


def arguments(path: Path, *args: str) -> list[str]:
    return [
        "--no-pager",
        "-C",
        str(path),
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.hooksPath=" + os.devnull,
        "-c",
        "core.untrackedCache=false",
        "-c",
        "core.quotePath=false",
        *args,
    ]


def _git(path: Path, *args: str, allow_missing: bool = False) -> str:
    result = launch.run(
        fs.program("git"),
        arguments(path, *args),
        15,
        env=environment(),
    )
    if result.truncated:
        raise RefError("git_limit", "Git output exceeded the read limit.", 6)
    if result.exit_code:
        if allow_missing and result.exit_code == 1:
            return ""
        if (
            "permission denied" in result.stderr.lower()
            or "dubious ownership" in result.stderr.lower()
        ):
            raise RefError("git_denied", "Git refused access to the repository.", 4)
        if "not a git repository" in result.stderr.lower():
            raise RefError("outside_repository", "File is outside a Git worktree.", 3)
        raise RefError("git_missing", "Cannot verify the worktree or commit.", 3)
    return result.stdout


def worktree(path: Path) -> Worktree:
    info = _git(path, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    lines = info.splitlines()
    if len(lines) != 2 or not all(Path(p).is_absolute() for p in lines):
        raise RefError("invalid_repository", "Expected a local Git worktree.", 3)
    root, common = (fs.local(Path(p)) for p in lines)
    signature = "|".join(p.model_dump_json(exclude={"resource_id"}) for p in (root, common))
    return Worktree(
        path=root.path,
        common_dir=common.path,
        fingerprint=hashlib.sha256(signature.encode()).hexdigest(),
    )


def resolve(repo: Worktree, revision: str) -> str:
    if (
        not revision
        or len(revision) > 256
        or revision.startswith("-")
        or ":" in revision
        or not revision.isprintable()
        or any(c.isspace() for c in revision)
    ):
        raise RefError("invalid_revision", "Provide a Git commit revision without options.")
    oid = _git(
        Path(repo.path), "rev-parse", "--verify", "--end-of-options", revision + "^{commit}"
    ).strip()
    if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid):
        raise RefError("git_missing", "Expected an unambiguous commit.", 3)
    return oid


def pin(revision: str) -> Commit:
    repo = worktree(fs.cwd())
    return Commit(repo=repo, hash=resolve(repo, revision))


def parse_status(text: str) -> list[dict[str, str]]:
    if not text:
        return []
    if not text.endswith("\0") or "\ufffd" in text:
        raise RefError("git_status", "Incomplete or undecodable Git status.", 6)
    parts = iter(text[:-1].split("\0"))
    entries = []
    for entry in parts:
        if len(entry) < 4 or entry[2] != " " or not re.fullmatch(r"[ MADRCUT?!]{2}", entry[:2]):
            raise RefError("git_status", "Unrecognized Git status entry.", 6)
        row = {"index": entry[0], "worktree": entry[1], "path": entry[3:]}
        if set(entry[:2]) & {"R", "C"}:
            source = next(parts, "")
            if not source:
                raise RefError("git_status", "Missing rename or copy source.", 6)
            row["source"] = source
        entries.append(row)
    return entries


def check_filters(path: Path, *, switching: bool = False) -> None:
    # Git may otherwise run a configured external clean/process filter while refreshing status.
    drivers = _git(
        path,
        "config",
        "--name-only",
        "--get-regexp",
        r"^filter\..*\.(clean|process|smudge)$" if switching else r"^filter\..*\.(clean|process)$",
        allow_missing=True,
    )
    if drivers:
        raise RefError("git_filter", "Status disabled for repositories with external filters.", 5)


def status(
    repo: Worktree, *, include_ignored: bool = False, recursive: bool = False
) -> list[dict[str, str]]:
    path = Path(repo.path)
    check_filters(path)
    return parse_status(
        _git(
            path,
            "status",
            "--porcelain=v1",
            "-z",
            "--ignore-submodules=all",
            "--untracked-files=all" if recursive else "--untracked-files=normal",
            *(["--ignored=matching"] if include_ignored else []),
        )
    )


def inspect(item: Repository | Commit) -> dict[str, object]:
    repo = item.repo
    path = Path(repo.path)
    if worktree(path) != repo:
        raise RefError("stale_reference", "Git worktree identity changed.", 3)
    if isinstance(item, Repository):
        branch = _git(
            path, "symbolic-ref", "--quiet", "--short", "HEAD", allow_missing=True
        ).strip()
        return {"path": repo.path, "branch": branch or None, "changes": status(repo)}
    if resolve(repo, item.hash) != item.hash:
        raise RefError("stale_reference", "Commit identity changed.", 3)
    text = _git(
        path,
        "log",
        "-1",
        "--no-patch",
        "--no-ext-diff",
        "--no-textconv",
        "--format=%cI%x00%s",
        item.hash,
        "--",
    )
    timestamp, sep, subject = text.rstrip("\r\n").partition("\0")
    if not sep:
        raise RefError("git_missing", "Cannot read the commit.", 3)
    return {
        "path": repo.path,
        "hash": item.hash,
        "subject": redact(subject),
        "timestamp": timestamp,
    }


def changed_files(item: Commit) -> list[GitFile]:
    """Diff exactly this commit against its first parent (or the empty tree)."""
    root = Path(item.repo.path)
    if worktree(root) != item.repo or resolve(item.repo, item.hash) != item.hash:
        raise RefError("stale_reference", "The pinned commit changed.", 3)
    return commit_changes(item)


def commit_changes(item: Commit, parents: list[str] | None = None) -> list[GitFile]:
    """Read changes for an already verified commit in a bounded history walk."""
    root = Path(item.repo.path)
    # Read the real parent header so a shallow boundary never masquerades as a root.
    if parents is None:
        header = _git(root, "cat-file", "commit", item.hash).partition("\n\n")[0]
        parents = [s[7:] for s in header.splitlines() if s.startswith("parent ")]
    if parents and not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", parents[0]):
        raise RefError("git_missing", "Could not verify the parent commit.", 3)
    revisions = [parents[0], item.hash] if parents else ["--root", item.hash]
    raw = _git(
        root,
        "diff-tree",
        "-r",
        "-z",
        "--name-status",
        "--no-commit-id",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames",
        "-l200",
        *revisions,
        "--",
    )
    if not raw:
        return []
    if not raw.endswith("\0") or "\ufffd" in raw:
        raise RefError("git_diff", "Incomplete or undecodable commit changes.", 6)
    tokens = iter(raw[:-1].split("\0"))
    changes: list[GitFile] = []
    for code in tokens:
        if len(changes) >= 1000:
            raise RefError("selection_limit", "Commit has more than 1000 changes.", 6)
        old = next(tokens, "") if code.startswith(("C", "R")) else None
        name = next(tokens, "")
        if not name or old == "" or not re.fullmatch(r"[ADMT]|[RC][0-9]{1,3}", code):
            raise RefError("git_diff", "Malformed commit change.", 6)
        changes.append(
            GitFile(repo=item.repo, hash=item.hash, path=name, change=code[0], previous_path=old)
        )
    return changes


@dataclass(frozen=True)
class LogEntry:
    oid: str
    timestamp: datetime
    parents: list[str]
    subject: str


def history_head(repo: Worktree) -> str:
    head = _git(
        Path(repo.path), "rev-parse", "--verify", "--quiet", "HEAD^{commit}", allow_missing=True
    ).strip()
    if head and not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", head):
        raise RefError("git_missing", "Cannot verify HEAD.", 3)
    return head


def shallow(repo: Worktree) -> bool:
    return _git(Path(repo.path), "rev-parse", "--is-shallow-repository").strip() == "true"


def history(
    repo: Worktree, head: str, start: datetime, end: datetime | None, limit: int
) -> tuple[list[LogEntry], bool]:
    """File walks need an unbroken parent chain, even across out-of-order dates."""
    args = [
        "log",
        "--no-patch",
        "--no-show-signature",
        "--no-decorate",
        "--no-color",
        "--no-notes",
        "--no-ext-diff",
        "--no-textconv",
        "--topo-order",
        "--format=%H%x00%cI%x00%P%x00%s",
        f"--max-count={limit}",
    ]
    if end is not None:
        args.append(f"--until=@{int(end.timestamp())}")
    lower = [f"--since-as-filter=@{int(start.timestamp())}"] if end is not None else []
    fallback = False
    try:
        raw = _git(Path(repo.path), *args, *lower, head, "--")
    except RefError as exc:
        if exc.code != "git_missing" or not lower:
            raise
        # Older Git lacks --since-as-filter. Never use --since, which can prune
        # reachable commits with non-monotonic commit dates.
        raw = _git(Path(repo.path), *args, head, "--")
        fallback = True
    entries = []
    for row in raw.rstrip("\r\n").split("\n") if raw else []:
        try:
            oid, stamp, parent_text, subject = row.split("\0", 3)
            parents = parent_text.split()
            if not all(re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", h) for h in [oid, *parents]):
                raise ValueError
            timestamp = datetime.fromisoformat(stamp).astimezone(UTC)
        except (ValueError, OverflowError):
            raise RefError("git_history", "Cannot verify commit history.", 6) from None
        entries.append(
            LogEntry(oid, timestamp, parents, redact(clean_output(subject.strip()))[:160])
        )
    return entries, fallback


def file_metadata(repo: Worktree, paths: set[Path], history: bool) -> dict[Path, dict[str, object]]:
    """One status and index read per worktree. Only tracked paths need history."""
    root = Path(repo.path)
    rows = status(repo, include_ignored=True)
    changes = {Path(r["path"]): r for r in rows}
    ignored = {p for p, row in changes.items() if row["index"] == "!"}
    # Restrict index output to the selected files. Bound argv size on Windows.
    batches: list[list[str]] = [[]]
    length = 0
    for path in sorted(paths):
        name = path.relative_to(root).as_posix()
        width = len(name.encode("utf-8")) + 3
        if length + width > 20000 and batches[-1]:
            batches.append([])
            length = 0
        batches[-1].append(name)
        length += width
    tracked: set[Path] = set()
    for batch in batches:
        indexed = _git(root, "ls-files", "--cached", "-z", "--", *batch)
        if "\ufffd" in indexed:
            raise RefError("git_status", "Cannot decode index paths.", 6)
        tracked.update(Path(name) for name in indexed.split("\0") if name)
    head = ""
    if history:
        head = _git(
            root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", allow_missing=True
        ).strip()
        if head and not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", head):
            raise RefError("git_missing", "Cannot verify HEAD.", 3)
    result: dict[Path, dict[str, object]] = {}
    for path in paths:
        relative = path.relative_to(root)
        row = changes.get(relative, {})
        x, y = row.get("index", " "), row.get("worktree", " ")
        if x == "!" or (relative not in tracked and any(p in ignored for p in relative.parents)):
            state = "ignored"
            x = y = "!"
        elif x == "?" or relative not in tracked:
            state = "untracked"
        else:
            state = "clean" if x == y == " " else "modified"
        status_value = {
            "state": state,
            "index": x,
            "worktree": y,
            "staged": x not in (" ", "?", "!"),
            "unstaged": y not in (" ", "?", "!"),
        }
        last = None
        if history and head and state in ("clean", "modified") and x != "A":
            # A staged rename's current path may not yet exist in the pinned HEAD.
            target = row.get("source", relative.as_posix())
            raw = _git(
                root,
                "log",
                "-1",
                "--no-ext-diff",
                "--no-textconv",
                "--no-patch",
                "--format=%H%x00%cI",
                head,
                "--",
                target,
            ).strip()
            if raw:
                oid, sep, stamp = raw.partition("\0")
                if not sep or not stamp or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", oid):
                    raise RefError("git_history", "Cannot verify file history.", 6)
                last = {"hash": oid, "timestamp": stamp}
        result[path] = {"git.status": status_value, "git.lastCommit": last}
    return result
