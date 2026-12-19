"""Conservative routing. A failed command is never reinterpreted as prose."""

import re
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
from typing import Literal

from refshell.adapters import filesystem as fs
from refshell.core.models import RefError
from refshell.execution.plans import split_command
from refshell.interactive.dispatch import commands, validate_shape

type Kind = Literal[
    "empty",
    "session_builtin",
    "refshell",
    "native",
    "natural_language",
    "ambiguous",
    "invalid",
    "unsupported",
]
NATIVE = {
    "git",
    "docker",
    "python",
    "python3",
    "py",
    "node",
    "npm",
    "code",
    "ls",
    "mkdir",
    "pytest",
    "go",
    "cargo",
    "java",
    "javac",
    "dotnet",
    "rustc",
    "pip",
    "ruff",
    "pnpm",
    "yarn",
}
BUILTINS = {"help", "clear", "exit", "quit", "pwd", "cd", ":clear-context", ":clear-history"}
PHRASE = re.compile(
    r"(?:(?:show|find|list) #|"
    r"list (?:files|contents|folders|directories|all|my|saved|docker|aws|ec2|s3|rds|pods|"
    r"containers|images|processes|kubernetes|k8s|references|aliases|commands|\w+ and)\b|"
    r"show (?:privacy|tracking|the|saved|plan|project|ref[s]?|metadata|path|status|version|graph|"
    r"all|commands|size|owner|containers|pods|docker|aws|recent|current|log|stdout|stderr)\b|"
    r"find (?:files|items|resources|everything|references|tagged|the|by|my|docker|pods|all)\b|"
    r"forget (?:the |alias |my |reference )|group (?:my|the) |"
    r"track (?:this|changes|files|metadata|here)\b|apply (?:the |saved |merge |plan )|"
    r"follow @[\w-]+ (?:to|through) |enrich @[\w-]+ (?:with|using) |"
    r"restart (?:the |container |of )|tag @[\w-]+ (?:as|with) |"
    r"resolve (?:the|files|errors|failed|locations|diagnostic) |"
    r"(?:run|capture) (?:git status|diagnostics|the doctor|my tests?|tests?)(?: |$)|"
    r"select (?:all|my|docker|containers|pods|files|images|aws) |"
    r"pin .+ as @?[\w-]+$|merge .+ (?:and|with) .+|note (?:for|on|to) |"
    r"show (?:last |plan |how |history|dependency|help)|"
    r"apply (?:the |this )?plan |open (?:file|folder|reference) @|"
    r"inspect (?:live|aws|pod|kubernetes|plan|the) |show (?:live|pod|kubernetes|rds|s3|ec2) |"
    r"inspect\s+@[\w-]+\s+(?:now|please|for me)[.?!]?$|"
    r"open (?:them|the |my |failed |error )|tag (?![@#])|"
    r"show (?:me |my |all |files |changes |dependencies |details |logs |who |the |cpu |what )|"
    r"find (?:all |the |my |what |file )|list downloads .*(?:parallel|same time)|"
    r"run (?:my tests|tests|frontend and backend tests)|show docker containers and git status|"
    r"open (?:it|these|those)\b|summarize yesterday|test (?:open|errors)|"
    r"(?:git status (?:files|summary)|docker containers|python version)$|"
    r"python node versions parallel|docker ps git status parallel|"
    r"git switch [\w./-]+ build parallel|restart .*(?:parallel|simultaneously)|"
    r"pin [a-z0-9_][a-z0-9_-]* [a-z][a-z0-9_-]*$|"
    r"dev-\* containers save |(?:python|node) executable save )",
    re.I,
)


@dataclass(frozen=True)
class RouteDecision:
    kind: Kind
    original: str
    argv: tuple[str, ...] = ()
    reason: str = ""
    candidates: tuple[str, ...] = ()


def route(raw: str) -> RouteDecision:
    text = raw.strip()

    def result(kind: Kind, reason: str = "", args: list[str] | None = None) -> RouteDecision:
        return RouteDecision(kind, raw, tuple(args or []), reason)

    if not text:
        return result("empty")
    if len(text) > 4096 or any(not c.isprintable() and c != "\t" for c in text):
        return result("invalid", "Use one line up to 4096 characters.")
    words = text.split()
    first = words[0]
    if text in BUILTINS or first in {"cd", "help"}:
        return result("session_builtin")
    if first == ":ask":
        return result("natural_language") if len(words) > 1 else result("invalid", "Use :ask TEXT.")
    explicit = first in ("ref", ":native")
    if not explicit and not any(w.startswith("--") for w in words):
        if PHRASE.match(text) and not re.search(r"[;&|<>$" + chr(96) + "]", text):
            return result("natural_language")
        if text.lower() in ("restart", "important", "save", "database", "backend", "2h"):
            return result("ambiguous", "Please specify a target and an operation.")
    known = first in commands().commands or first in NATIVE or first.startswith("@")
    if (
        not explicit
        and not known
        and text.endswith("?")
        and not any(w.startswith("-") for w in words)
    ):
        return result("natural_language")
    try:
        argv = split_command(text)
    except RefError as exc:
        if exc.code == "shell_syntax":
            return result(
                "unsupported",
                "Use the original terminal for shell syntax or ref merge for separate commands.",
            )
        return result("invalid", str(exc))
    if explicit and len(argv) == 1:
        return result("invalid", "Supply a command after " + first + ".")
    if first == ":native":
        return result("native", args=argv[1:])
    if first == "ref" or (
        argv[0] in commands().commands
        and (argv[0] != "ls" or any(x.startswith("-") for x in argv[1:]))
    ):
        if first == "ref":
            argv = argv[1:]
        try:
            validate_shape(argv)
        except RefError as exc:
            return result("invalid", str(exc))
        return result("refshell", args=argv)
    program = argv[0]
    if (
        program in NATIVE
        or program.startswith("@")
        or Path(program).is_absolute()
        or program.startswith(("./", ".\\"))
    ):
        return result("native", args=argv)
    matches = get_close_matches(first, [*NATIVE, *commands().commands], n=1, cutoff=0.78)
    if (first == "gti" or any(x.startswith("-") for x in argv)) and first not in {
        "what",
        "why",
        "how",
    }:
        hint = "git" if first == "gti" else (matches[0] if matches else ":native")
        return result("invalid", f"Unknown command. Did you mean {hint}?")
    # A word like "just" can also be an installed executable. Keep :native explicit.
    if re.search(r"\b(?:inspect|examine|describe)\b", text, re.I) and re.search(
        r"(?<!\w)@[\w-]+", text
    ):
        return result("natural_language")
    if fs.search_path(program) or fs.search_path(program + ".exe"):
        return RouteDecision(
            "ambiguous",
            raw,
            reason="Choose :native or :ask explicitly.",
            candidates=(":native", ":ask"),
        )
    return result("natural_language")
