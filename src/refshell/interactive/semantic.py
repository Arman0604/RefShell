"""Keyless read-intent retrieval with bundled, quantized MiniLM word vectors."""

import base64
import math
import re
from functools import cache
from pathlib import Path
from struct import unpack

from refshell.interactive.catalog import Question, Response, single
from refshell.interactive.tools import MENTION, Context

# Compare short semantic prototypes, not complete sentences. No model output is
# executable text. Direction and reference identities are resolved separately.
EXAMPLES = {
    "inspect": (
        "describe",
        "explain",
        "information",
        "details",
        "summary",
        "overview",
        "tell more",
        "know about",
        "show",
        "look up",
        "walk through",
        "check",
        "examine",
        "what",
        "breakdown",
        "profile",
        "review",
        "outline",
        "pull up",
        "display",
        "where",
        "look",
        "meaning",
    ),
    "list": (
        "list",
        "inventory",
        "references",
        "saved",
        "resources",
        "pins",
        "pinned",
        "items",
        "saved items",
        "everything",
        "saved resources",
        "everything saved",
        "pinned files",
    ),
    "graph": (
        "relationship graph",
        "connections",
        "relationships",
        "network diagram",
        "project map",
        "connected resources",
    ),
    "logs": ("log", "logs", "container output", "log messages"),
    "dependency": ("needs", "requires", "relies", "depends", "dependent", "prerequisites"),
}
FILLER = frozenset(
    "a an the this that those these some please now just quickly kindly briefly simply "  # noqa: SIM905
    "would will could can should shall you your i we my our us me for give get want like "
    "it its is are was were be do does did on of in with to and so here there really hey "
    "about right go ahead currently all resource reference ref item have has been".split()
)
NEGATIVE = frozenset(
    "not never no dont without except instead change alter update rename overwrite "  # noqa: SIM905
    "share send move copy upload download publish run execute install launch start "
    "shutdown stop restart destroy use edit write reset undo erase delete".split()
)
type Vector = tuple[float, ...]


@cache
def _vocabulary() -> dict[str, str]:
    with Path(__file__).with_name("english.vec").open(encoding="ascii") as stream:
        return dict(line.split() for line in stream)


def _vector(terms: tuple[str, ...]) -> Vector:
    vocabulary = _vocabulary()
    rows = [unpack("96b", base64.b64decode(vocabulary[t])) for t in terms if t in vocabulary]
    values = [sum(col) for col in zip(*rows, strict=True)]
    norm = math.hypot(*values)
    return tuple(x / norm for x in values) if norm else ()


@cache
def _examples() -> dict[str, list[Vector]]:
    return {
        op: [v for s in samples if (v := _vector(tuple(s.split())))]
        for op, samples in EXAMPLES.items()
    }


def rank(terms: tuple[str, ...]) -> list[tuple[float, str]]:
    query = _vector(terms)
    if not query:
        return []
    return sorted(
        ((max(math.sumprod(query, v) for v in vectors), op) for op, vectors in _examples().items()),
        reverse=True,
    )


def predict(text: str, ctx: Context) -> Response | None:
    """Abstain on unsupported, ambiguous or weakly matched requests."""
    if len(text) > 512 or re.search(r"[\\/=:]|n['\u2019]t\b", text, re.I):
        return None
    prose = MENTION.sub(" target ", text.casefold())
    words = re.findall("[a-z]+", prose)
    if not words or NEGATIVE.intersection(words):
        return None
    aliases = ctx.candidates(text)
    for alias in aliases:
        prose = re.sub(
            r"(?<![\w-])" + re.escape(alias[1:].casefold()) + r"(?![\w-])", " target ", prose
        )
    words = re.findall("[a-z]+", prose)
    if "target" in words:
        words = [
            w
            for w in words
            if w not in {"saved", "pinned", "resources", "things", "services", "files"}
        ]
    # Normalize common developer terms missing from the encoder's single-word vocabulary.
    normalize = {
        "aliases": "references",
        "refs": "references",
        "bookmarks": "references",
        "summarize": "summary",
        "summarise": "summary",
        "recap": "summary",
        "prerequisites": "needs",
    }
    terms = tuple(normalize.get(t, t) for t in words if t not in FILLER and t != "target")
    if len(terms) > 12 or not terms:
        return None
    content = tuple(t for t in terms if t not in {"what", "which", "show", "display", "tell"})
    if content:
        terms = content
    if len(terms) > 1 and "saved" in terms and "target" not in words:
        terms = tuple(t for t in terms if t != "saved")
    if not aliases and "it" not in words and set(terms) <= {"what", "where", "show", "display"}:
        return None
    scores = rank(terms)
    if not scores or scores[0][0] < 0.54 or scores[0][0] - scores[1][0] < 0.09:
        return None
    op = scores[0][1]
    if op in {"list", "graph"}:
        return single(op) if not aliases else None
    if op == "dependency":
        if "target" not in words:
            return Question(message="Which reference should I check for dependencies?")
        before = words[: words.index("target")]
        op = "dependents" if "on" in before or "needs" in before else "dependencies"
    alias_or_question = ctx.pick(text, op)
    if isinstance(alias_or_question, Question):
        return alias_or_question
    return single(op, target=alias_or_question)


# Match a paraphrased verb separately from its slots. The result must still fit
# a complete local request pattern. No aliases, commands or flags come from vectors.
_VERBS = {
    "show": ("show", "list", "display", "retrieve", "view", "see", "read"),
    "find": ("search", "find", "locate"),
    "check": ("check", "verify", "inspect", "review"),
    "create": ("make", "create", "build", "construct"),
    "save": ("save", "store", "keep", "remember"),
    "label": ("label", "mark", "tag", "classify", "flag"),
    "add": ("add", "attach", "append", "assign"),
    "open": ("open", "launch"),
    "update": ("refresh", "update"),
    "track": ("track", "monitor", "watch"),
    "merge": ("merge", "combine", "join"),
}


@cache
def _verbs() -> dict[str, list[Vector]]:
    return {op: [v for w in samples if (v := _vector((w,)))] for op, samples in _VERBS.items()}


def paraphrase(body: str) -> str | None:
    verb, _, rest = body.partition(" ")
    word = verb.lower()
    if (
        not rest
        or not word.isalpha()
        or word in NEGATIVE
        or word in FILLER
        or word in {"what", "who", "how", "which", "when", "why", "where"}
    ):
        return None
    query = _vector((word,))
    if not query:
        return None
    scores = sorted(
        ((max(math.sumprod(query, v) for v in samples), op) for op, samples in _verbs().items()),
        reverse=True,
    )
    score, op = scores[0]
    if op == word or score < 0.58 or score - scores[1][0] < 0.12:
        return None
    return op + " " + rest
