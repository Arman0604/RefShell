"""Extract structural signals locally. Never copy source text or resource labels into requests."""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

from refshell.adapters import filesystem as fs
from refshell.ai.contracts import Signal
from refshell.core.models import Local, RefError
from refshell.core.storage import Store, _record
from refshell.graph import evidence
from refshell.graph.evidence import Graph

_SOURCE = re.compile(r"[A-Za-z0-9_-]{1,100}\.(?:[cm]?js|ts|py)")
_SECRET = re.compile(r"secret|credential|token|password|private|auth|key|\.env", re.I)
_CONFIG = re.compile(r"""\b(require|open)\(\s*(['"])(?:\./)?config\.json\2\s*[,)]""")
_REQUEST = re.compile(
    r"""\b(?:fetch|requests\.(?:get|post)|axios\.(?:get|post))\(\s*(['"])"""
    r"""https?://([A-Za-z0-9][A-Za-z0-9_.-]{0,127})(?::[0-9]{1,5})?(?:/[^'"\s]*)?\1"""
)
_SKIP = re.compile(
    r"""//[^\n]*|\#[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|"""
    r"""(?P<quote>'''|\"\"\"|['"\x60])(?:\\[\s\S]|(?!(?P=quote))[^\\])*(?:(?P=quote)|\Z)|"""
    r"""\b(?P<call>require|open|fetch|requests|axios)\b"""
)
MAX_SIGNALS = 24
MAX_BYTES = 32 * 1024


@dataclass
class Inventory:
    source: list[Signal] = field(default_factory=list)
    runtime: list[Signal] = field(default_factory=list)
    # Remaining metadata is strictly local.
    fingerprints: dict[str, bytes] = field(default_factory=dict)
    expires: dict[str, str] = field(default_factory=dict)
    warnings: set[str] = field(default_factory=set)

    def add(self, signal: Signal, expiry: str) -> None:
        if len(self.expires) >= MAX_SIGNALS:
            raise RefError("ai_budget", "Too many signals. Narrow the project scope.", 6)
        self.expires[str(signal.evidence_id)] = expiry
        (self.runtime if signal.line is None else self.source).append(signal)


def _scan(
    inv: Inventory,
    graph: Graph,
    src: str,
    text: str,
    config: str | None,
    services: dict[str, str],
    expiry: str,
) -> None:
    def signal(
        kind: Literal["require_config", "open_config", "http_request"], dst: str, line: int
    ) -> None:
        key = uuid5(UUID(graph.run_id), f"{src}/{dst}/{kind}/{line}")
        if str(key) not in inv.expires:
            inv.add(
                Signal(evidence_id=key, src_id=UUID(src), dst_id=UUID(dst), line=line, kind=kind),
                expiry,
            )

    # Ignore matches that start inside quoted text or comments. This is a
    # conservative lexical filter, not a parser for arbitrary source.
    starts = {match.start() for match in _SKIP.finditer(text) if match["call"]}
    offset = 0
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        base = offset
        offset += len(line)
        if len(line) > 1024:
            continue
        if config:
            for match in _CONFIG.finditer(line):
                if base + match.start() in starts:
                    signal(
                        "require_config" if match[1] == "require" else "open_config", config, number
                    )
        for match in _REQUEST.finditer(line):
            if base + match.start() in starts and match[2] in services:
                signal("http_request", services[match[2]], number)


def inventory(store: Store, root: Local, graph: Graph, runtime: bool) -> Inventory:
    fs.properties(root)
    inv = Inventory()
    expiry = (datetime.fromisoformat(graph.observed_at) + timedelta(hours=24)).isoformat()
    if expiry <= evidence.now().isoformat():
        raise RefError("stale_graph", "Graph expired. Review the project and use --refresh.", 3)
    services = {n["label"]: k for k, n in graph.nodes.items() if n["kind"] == "compose_service"}
    files = {
        n["label"]: k
        for k, n in graph.nodes.items()
        if n["kind"] == "file"
        and (n["label"] == "config.json" or _SOURCE.fullmatch(n["label"]))
        and not _SECRET.search(n["label"])
    }
    if len(files) > 8:
        raise RefError("ai_budget", "More than eight eligible files.", 6)
    with store.connect() as db:
        resources = {name: _record(db, k).resource for name, k in files.items()}
    sources = {}
    for name, item in resources.items():
        try:
            if not isinstance(item, Local):
                raise ValueError
            raw = fs.read_member(Path(root.path), item, name, MAX_BYTES)
            inv.fingerprints[files[name]] = hashlib.sha256(raw).digest()
            if name != "config.json":
                sources[files[name]] = raw.decode("utf-8-sig")
        except (ValueError, OSError, RefError):
            inv.warnings.add("source_skipped")
    config = files.get("config.json")
    for src, text in sources.items():
        _scan(
            inv, graph, src, text, config if config in inv.fingerprints else None, services, expiry
        )
    if runtime:
        if any(e["status"] == "stale" and e["original_status"] == "observed" for e in graph.edges):
            inv.warnings.add("runtime_expired")
        peers = {
            e["dst_id"]
            for e in graph.edges
            if e["status"] == "observed" and e["relation"] == "connects_to"
        }
        publishers = {
            e["dst_id"]
            for e in graph.edges
            if e["status"] == "observed" and e["relation"] == "publishes"
        }
        shared = peers & publishers
        for edge in graph.edges:
            if edge["status"] != "observed":
                continue
            src, dst = edge["src_id"], edge["dst_id"]
            if dst not in shared or graph.nodes[dst]["kind"] != "endpoint":
                continue
            for proof in edge["evidence"]:
                match (
                    graph.nodes[src]["kind"],
                    edge["relation"],
                    proof["source"],
                    proof["locator"],
                ):
                    case ("process", "connects_to", "psutil", "socket_peer"):
                        kind: Literal["socket_peer", "published_ports"] = "socket_peer"
                    case ("container", "publishes", "docker", "published_ports"):
                        kind = "published_ports"
                    case _:
                        continue
                inv.add(
                    Signal(
                        evidence_id=UUID(proof["evidence_id"]),
                        src_id=UUID(src),
                        dst_id=UUID(dst),
                        kind=kind,
                    ),
                    edge["expires_at"],
                )
    return inv
