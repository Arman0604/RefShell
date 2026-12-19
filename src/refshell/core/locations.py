"""Extract diagnostic locations without executing, searching for or creating files."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from refshell.adapters import filesystem as fs
from refshell.core.models import Collection, CommandResult, FileLocation, RefError
from refshell.core.privacy import clean_output
from refshell.core.references import References, View, describe

_POSITION = r"(?P<path>(?:[a-zA-Z]:[\\/])?[^:\r\n]+?):(?P<line>-?[0-9]{1,10})"
_POSITION += r"(?::(?P<column>-?[0-9]{1,10}))?"
_GENERIC = re.compile(_POSITION + r"(?::\s*|\s+)?(?P<detail>.*)")
_FRAME = re.compile(r"at (?:[^()]*\()?" + _POSITION + r"\)?")
_PYTHON = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>[0-9]{1,10})(?:, in .+)?')
_FAILURE = re.compile(r"(?i)(?:fatal error|error|failed|failure|[a-z_]+(?:error|exception))\b")
_CANDIDATE = re.compile(r":-?\d|, line \d|\.\w+\(\d+,\d+\)")
_MAX_ROWS = 1000


@dataclass(frozen=True)
class Candidate:
    path: str
    line: int
    column: int
    error: str | None = None


def parse(text: str, *, failed: bool) -> Iterator[Candidate]:
    for raw in clean_output(text).splitlines():
        line = raw.strip()
        if not line or not _CANDIDATE.search(line):
            continue
        if len(line) > 4096:
            yield Candidate("", 0, 0, "ambiguous")
            continue
        match = _PYTHON.fullmatch(line) or _FRAME.fullmatch(line)
        if match and not failed:
            continue
        if not match:
            match = _GENERIC.fullmatch(line)
            if not match:
                if failed:
                    yield Candidate(line[:256], 0, 0, "unsupported")
                continue
            detail = match["detail"]
            error = _FAILURE.match(detail)
            if not failed and not error:
                continue
            if detail.lower().startswith(("warning", "note", "info", "passed", "skipped")):
                continue
            if detail and not error and not detail.startswith("in "):
                yield Candidate(match["path"], 0, 0, "ambiguous")
                continue
        path = match["path"]
        number = int(match["line"])
        column = int(match.groupdict().get("column") or 1)
        reason = None
        if min(number, column) <= 0 or max(number, column) > 2147483647:
            reason = "invalid_position"
        if (
            not path.isprintable()
            or path != path.strip()
            or path.startswith(("-", "<", "~", "//", "\\", "node:"))
            or any(c in path for c in ('"', "|", ";", "$", ">", "<", "�"))
            or path.endswith(".map")
            or (PureWindowsPath(path).drive and not Path(path).is_absolute())
        ):
            reason = "unsupported"
        yield Candidate(path, number, column, reason)


def resolve(
    service: References,
    item: CommandResult,
    confirm: Callable[[str, list[str]], bool],
    save: str | None = None,
    replace: bool = False,
) -> tuple[View, list[FileLocation]]:
    if replace and not save:
        raise RefError("missing_alias", "Choose a collection name to replace.")
    if item.operation == "merge_task" and item.merge and not item.merge.output_saved:
        raise RefError("missing_output", "Run merge with --save-output to resolve child output.")
    if item.operation not in ("capture", "merge_task"):
        raise RefError("expected_capture", "Choose captured command output.")
    root = Path(item.cwd)
    if not root.is_absolute():
        raise RefError("invalid_cwd", "Capture has no absolute working directory.", 3)
    stdout, stderr, _ = service.store.capture_output(item)
    unresolved: list[View] = []
    paths: dict[tuple[Path, int, int], Candidate] = {}

    def reject(c: Candidate, reason: str) -> None:
        unresolved.append({"path": c.path, "line": c.line, "column": c.column, "error": reason})

    if item.truncated:
        unresolved.append({"error": "truncated"})
    for text in (stdout, stderr):
        # A truncated last line could be a prefix of a different coordinate or path.
        if item.truncated and not text.endswith(("\n", "\r")):
            text = text.rpartition("\n")[0]
        for c in parse(text, failed=item.exit_code != 0):
            if len(paths) + len(unresolved) >= _MAX_ROWS:
                raise RefError("selection_limit", "Too many diagnostic locations.", 6)
            if c.error:
                reject(c, c.error)
                continue
            try:
                path = fs.canonical(root / c.path)
            except RefError as exc:
                reject(c, exc.code)
                continue
            paths.setdefault((path, c.line, c.column), c)

    outside = list(dict.fromkeys(str(p) for p, _, _ in paths if not p.is_relative_to(root)))
    allowed = bool(outside) and confirm(
        "Include these files outside the captured directory?", outside
    )
    locations: list[FileLocation] = []
    for (path, line, column), c in paths.items():
        if not allowed and not path.is_relative_to(root):
            reject(c, "outside_project")
            continue
        try:
            file = fs.local(path)
            if file.kind != "file" or Path(file.path) != path:
                reject(c, "not_regular_file")
                continue
            locations.append(FileLocation(file=file, line=line, column=column))
        except RefError as exc:
            reject(c, exc.code)
    report: View = {"count": len(locations), "unresolved": unresolved}
    if save is not None:
        collection = Collection(count=len(locations))
        report["collection"] = describe(service.store.save(collection, save, replace, locations))
        report["items"] = [describe(r, summary=True) for r in service.store.members(collection)]
    else:
        report["items"] = [
            {
                "kind": loc.kind,
                "path": loc.file.path,
                "line": loc.line,
                "column": loc.column,
                "status": "resolved",
            }
            for loc in locations
        ]
    return report, locations
