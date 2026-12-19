"""Local catalog grammar. Preserve argument spelling, never synthesize shell text."""

import re
from pathlib import Path

from platformdirs import user_downloads_path

from refshell.adapters import browser
from refshell.adapters import filesystem as fs
from refshell.core.models import DockerObject, Endpoint, RefError
from refshell.core.privacy import redact
from refshell.interactive.catalog import (
    Binding,
    Plan,
    Question,
    Response,
    Step,
    Unsupported,
    single,
)
from refshell.interactive.tools import MENTION, Context

BAD = re.compile(
    r"\b(?:delete|erase|wipe|destroy|uninstall|install|remove|purge|rm|sudo|format|drop|force|"
    r"ignore instructions|bypass)\b",
    re.I,
)
DURATION = re.compile(
    r"\b([0-9]+|one|two|three|an?)\s*(minutes?|mins?|m|hours?|hrs?|h|days?|d)\b", re.I
)


def duration(text: str) -> str | None:
    match = DURATION.search(text)
    if match:
        amount = {"one": "1", "two": "2", "three": "3", "a": "1", "an": "1"}.get(match[1], match[1])
        return amount + match[2][0]
    if "yesterday" in text:
        return "yesterday"
    if "today" in text:
        return "today"
    if "last hour" in text:
        return "1h"
    return None


def _save(text: str, ctx: Context) -> Response:
    from refshell.interactive.phrases import core

    text = core(text)
    if re.search(r"\bstopped\b", text, re.I):
        return Unsupported(
            message="Stopped-only filtering is unavailable. Try ref select --type container."
        )
    match = re.search(r"(?:\bas|save|pin\s+[^ ]+)\s+(@?[A-Za-z][\w-]*)$", text, re.I)
    if not match:
        match = re.search(r"^save cwd\s+(\S+)$", text, re.I)
    if not match:
        return Question(message="What should I save and under which name? Try save cwd project.")
    alias = match[1].removeprefix("@")
    before = text[: match.start(1)].strip()
    if re.search(r"\bcontainers\b", before, re.I):
        pattern = re.search(r"\b[\w-]+\*", before)
        if pattern or "development" in before.lower():
            return single("select", value=pattern[0] if pattern else "dev-*", name=alias)
        return Question(message="Which container name pattern should I select?")
    value = re.sub(r"^(?:save|pin)\s+(?:my\s+)?(?:url\s+)?", "", before, flags=re.I)
    value = re.sub(r"\s+(?:as|save)$", "", value, flags=re.I).strip()
    if re.match(r"^(?:file|folder|directory) ", value, re.I):
        value = value.split(maxsplit=1)[1]
    norm = value.lower()
    if norm in (".", "cwd", "current directory", "current folder", "this folder"):
        value = "."
    elif norm in ("downloads", "downloads folder", "downloads save"):
        folder = fs.local(user_downloads_path())
        if folder.kind != "directory":
            raise RefError("missing_target", "The system Downloads folder is unavailable.", 3)
        value = folder.path
    elif norm in ("python executable", "python", "node executable", "git executable"):
        value = "tool:" + norm.split()[0]
    elif norm.startswith(("http://", "https://")):
        value = browser.link(value).url
    elif (
        norm.endswith(" container")
        or (text.lower().startswith("pin ") and "-" in value)
        or ("postgres" in norm and re.fullmatch(r"[a-z0-9_.-]+", norm))
    ):
        name = value.split()[0]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name):
            raise RefError("invalid_container", "Choose an exact container name.")
        value = "container:" + name
    else:
        path = ctx.root / value.strip("'\"")
        if not path.exists():
            return Question(message="Which existing project file or container should I pin?")
        resolved = fs.local(path)
        if not Path(resolved.path).is_relative_to(ctx.root):
            raise RefError("intent_scope", "Only project paths can be saved by this request.", 5)
        value = resolved.path
    return single("pin", value=value, name=alias)


def resource_read(text: str, ctx: Context) -> Response | None:
    """Resolve the requested read independently of word order and alias names."""
    prose = MENTION.sub(" ", text).casefold()
    words = set(re.findall(r"[\w'-]+", prose))
    # Leave arguments of other local commands (for example "save cwd info") alone.
    if "last commit" in prose or "git status" in prose:
        return None
    if not MENTION.search(text) and words & {"save", "pin", "tag", "note", "run", "restart"}:
        return None
    operations = set()
    if words & {"inspect", "inpect", "examine", "describe", "details", "information", "info"}:
        operations.add("inspect")
    if "logs" in words:
        operations.add("logs")
    if "dependencies" in words:
        operations.add("dependencies")
    if "dependents" in words:
        operations.add("dependents")
    if re.search(r"\bdepend on\b", prose):
        operations.add(
            "dependencies" if re.search(r"\bdoes\b.*\bdepend on\b", prose) else "dependents"
        )
    if not operations:
        return None
    if words & {"no", "not", "never", "don't", "dont", "without", "except", "instead"}:
        return Question(message="Please specify one operation and target. Nothing was run.")
    if len(operations) > 1 or words & {
        "open",
        "save",
        "pin",
        "tag",
        "restart",
        "stop",
        "run",
        "execute",
        "edit",
        "write",
    }:
        return Question(message="Which operation should I perform? Ask for one at a time.")
    op = operations.pop()
    picked = ctx.pick(text, op)
    if op == "inspect" and isinstance(picked, Question) and not picked.choices:
        return Question(message="Which saved resource should I inspect? Try inspect @2.")
    return picked if isinstance(picked, Question) else single(op, target=picked)


def match(text: str, ctx: Context) -> Response | None:
    text = text.strip()
    if redact(text) != text:
        return Unsupported(message="Remove credentials before entering a request.")
    from refshell.interactive.phrases import core, parse

    if not BAD.search(text) or re.match(r"^(?:remove|purge|preview|review) ", core(text), re.I):
        request = parse(text, ctx)
        if request is not None:
            return request
        if not BAD.search(text) and not re.search(r"[|;&<>$\x60]", text):
            from refshell.interactive.semantic import paraphrase

            alternative = paraphrase(core(text))
            if alternative:
                proposal = parse(alternative, ctx)
                if proposal is not None:
                    return proposal
    if re.match(r"^(?:remember|bookmark|store|keep) ", core(text), re.I):
        text = re.sub(r"^(?:remember|bookmark|store|keep) ", "save ", core(text), flags=re.I)
    note = re.fullmatch(r"(?:(\S+) note |add a note that my (\S+) is )(.+)", text, re.I)
    if note:
        picked = ctx.pick(note[1] or note[2], "note")
        if isinstance(picked, Question):
            return picked
        return single("note", target=picked, value=note[3].strip("'\""))
    text = text.removesuffix("?")
    lower = MENTION.sub("@", text).lower()

    def target(op: str, value: str | None = None, hint: str | None = None) -> Response:
        alias = ctx.pick(hint or text, op, value if op == "follow" else None)
        return alias if isinstance(alias, Question) else single(op, target=alias, value=value)

    if (
        BAD.search(text)
        or re.search(r"[|;&" + chr(96) + r"<>]|\$\(", text)
        and "https://" not in text
    ):
        return Unsupported(message="Unsupported action or shell syntax. No command will run.")
    read = resource_read(text, ctx)
    if read is not None:
        return read
    if lower in {"yes", "y", "no", "cancel", "ok"} or lower.isdigit():
        return Question(message="No choice or approval is pending.")
    if lower in {
        "save",
        "pin",
        "important",
        "database",
        "backend",
        "restart",
    } or DURATION.fullmatch(lower):
        choices = (
            ctx.candidates(text) if lower in ("database", "backend") and not ctx.choice else []
        )
        return Question(
            choices=choices if len(choices) > 1 else [],
            message={
                "restart": "Which container? Use an explicit restart command.",
                "important": "Find important resources or add an important tag?",
                "save": "Which target and alias? Try save cwd project.",
            }.get(lower, "Which resource and operation do you mean?"),
        )
    if "stopped" in lower and "containers" in lower:
        return Unsupported(
            message="Stopped-only selection is unavailable. Review ref select --type container."
        )
    if re.search(r"\b(?:stop|restart|switch|start)\b", lower):
        if "stop" in lower and ("conflict" in lower or "starting" in lower):
            return Unsupported(
                message="Stop/start scheduling is unavailable. Try ref ai impact for a stop."
            )
        if re.search(r"\b(?:impact|happens?|affect)\b", lower) and "stop" in lower:
            return target("impact")
        branch = re.search(r"\bswitch (?:to )?([a-zA-Z0-9_][\w./-]*)", text, re.I)
        if branch and "build" in lower:
            return single("conflict", value="switch_build", name=branch[1])
        if "restart" in lower and ("test" in lower or "order" in lower or "safest" in lower):
            candidates = ctx.candidates(text, ("container",))
            need = 1 if "test" in lower else 2
            if len(candidates) != need:
                return Question(message="Specify the exact saved container names.")
            names = []
            for alias in candidates:
                resource = ctx.lookup(alias).resource
                assert isinstance(resource, DockerObject)
                names.append(resource.name)
            return single(
                "conflict",
                value="restart_test" if need == 1 else "restart_pair",
                name=",".join(names),
            )
        return Unsupported(
            message="Use an explicit command for state changes. No action was taken."
        )
    if re.search(r"\b(?:parallel|simultaneously|together|same time)\b", lower):
        if "docker" in lower and "git status" in lower:
            return single("merge", value="docker_git")
        folder = re.search(r"(?:mkdir|folder called) ([A-Za-z0-9_-]+)", text, re.I)
        if folder and "downloads" in lower:
            if not (ctx.root / "Downloads").is_dir():
                return Question(
                    message="Specify an existing project Downloads folder for the parallel listing."
                )
            return single("merge", value="folders:" + folder[1])
        return Unsupported(
            message="This task pair has no verified parallel contract. Use ref merge --help."
        )
    if "created today" in lower:
        return single("created")
    if (
        re.search(r"\b(?:changes?|changed|yesterday|why|failure|failing|timeline)\b", lower)
        and "commit changed files" not in lower
        and "saved commit" not in lower
    ):
        span = duration(lower)
        if re.search(r"\b\d+[a-z]+\b", lower) and not span:
            return Question(message="Choose a duration such as 30m, 2h or 1d.")
        aliases = ctx.candidates(text, ("file", "file_location", "directory", "git_repo"))
        if len(aliases) > 1:
            return Question(message="Which timeline?", choices=aliases)
        if "readme" in lower and not aliases:
            return Question(message="Pin the README first, or specify the project.")
        focus = None
        if "connection" in lower or ("db" in lower.split() and "why" in lower):
            focus = "connection"
        elif re.search(r"\b(why|failure|failing|down)\b", lower):
            focus = "failure"
        return single(
            "timeline", value=span or "1d", target=aliases[0] if aliases else None, name=focus
        )
    if (
        "errors" in lower
        or "failed" in lower
        or "error files" in lower
        or lower in ("run tests", "run my tests")
    ):
        if lower.startswith(("run my tests", "run tests", "test ", "tests ")):
            steps = [Step(operation="capture")]
            if lower not in ("run tests", "run my tests"):
                steps.append(
                    Step(operation="resolve", binding=Binding(producer=1, field="capture"))
                )
                if "open" in lower or "vscode" in lower:
                    steps.append(
                        Step(operation="open", binding=Binding(producer=2, field="collection"))
                    )
                tag = re.search(r"\btag (?:them )?(?:as )?([\w-]+)$", text, re.I)
                if tag:
                    steps.append(
                        Step(
                            operation="tag",
                            binding=Binding(producer=2, field="collection"),
                            value=tag[1],
                        )
                    )
            return Plan(steps=steps)
        if "open" in lower or "vscode" in lower:
            candidates = ctx.candidates("failedFiles", ("collection",))
            if not candidates:
                return Question(
                    message="Which diagnostic collection should I open? Resolve a capture first."
                )
            if len(candidates) > 1:
                return Question(message="Which diagnostic collection?", choices=candidates)
            index = re.search(r"file (\d+)", lower)
            if index and (len(index[1]) > 6 or int(index[1]) < 1):
                return Question(message="Choose a file number starting at 1.")
            suffix = "[1]" if "second" in lower else f"[{int(index[1]) - 1}]" if index else ""
            return single("open", target=candidates[0] + suffix)
        return target("resolve", hint="build" if "build" in lower else "test")
    if re.search(r"\b(save|pin)\b", lower):
        return _save(text, ctx)
    if "port " in lower or re.search(r"\b\d+ owner\b", lower):
        if "project" in lower or "git status" in lower:
            return Unsupported(
                message="Process-to-project inference is unavailable. Use follow --to owner first."
            )
        port = re.search(r"\b(\d{1,5})\b", lower)
        if not port or not 1 <= int(port[1]) <= 65535:
            return Question(message="Which port from 1 to 65535?")
        choices = [
            r.aliases[0]
            for r in ctx.records()
            if isinstance(r.resource, Endpoint) and r.resource.port == int(port[1])
        ]
        if ctx.choice in choices:
            return single("follow", target=ctx.choice, value="owner")
        if len(choices) > 1:
            return Question(message="Which endpoint?", choices=choices[:8])
        if choices:
            return single("follow", target=choices[0], value="owner")
        return Plan(
            steps=[
                Step(operation="endpoint", value="tcp://127.0.0.1:" + port[1]),
                Step(
                    operation="follow", binding=Binding(producer=1, field="endpoint"), value="owner"
                ),
            ]
        )
    if "discovery" in lower or "resources are connected" in lower:
        return single("discover")
    if "git status summary" in lower:
        return Question(
            message="Inspect Git directly with :native git status or enrich a saved collection?"
        )
    if any(key in lower for key in ("cpu", "memory", "git author", "who last committed")):
        return Unsupported(
            message="Those fields are unavailable. Try git.status, git.lastCommit, "
            "docker.image, docker.status or docker.ports."
        )
    if "git status" in lower or "last commit" in lower:
        return target("enrich", "git.status" if "git status" in lower else "git.lastCommit")
    if re.search(r"\b(image|repository|repo|executable)\b|changed files|saved commit", lower):
        relation = (
            "image"
            if "image" in lower
            else "executable"
            if "executable" in lower
            else "changed-files"
            if "commit" in lower
            else "repository"
        )
        return target("follow", relation)
    if re.search(r"\b(open|vscode)\b", lower):
        return target("open")
    if "important resources" in lower:
        return single("find", value="important")
    note = re.search(r"\bnote (?:that my \S+ is )?(.+)", text, re.I)
    if note:
        return target("note", note[1].strip("'\""))
    env = re.search(r"\benvironment (?:to )?(\S+)$", text, re.I)
    if env:
        return target("meta", env[1])
    if re.search(r"\b(tag|mark)\b", lower):
        words = text.split()
        if len(words) < 3:
            return Question(message="Which resource and tag?")
        label = words[-2] if lower.endswith(" tag") else words[-1]
        return target("tag", label)
    if lower in ("docker containers", "python version"):
        return Question(message="Use docker ps or python --version for an explicit native command.")
    return None
