"""Restricted operation vocabulary shared by local matching, proposals and rendering."""

import re
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, model_validator

from refshell.ai.contracts import Contract
from refshell.core.metadata import checked_text, metadata_key, tag_name
from refshell.core.models import Reference, alias_name
from refshell.core.selectors import FIELDS, RELATIONS
from refshell.timeline.events import window


@dataclass(frozen=True)
class Spec:
    description: str
    args: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ()
    effect: str = "read"
    output: str = "report"
    example: str = ""

    @property
    def approval(self) -> bool:
        return self.effect != "read"


T = ("target",)
TV = ("target", "value")
CATALOG = {
    "doctor": Spec("Check installation and tools", example="check my installation"),
    "help": Spec("Show command help", example="how do I use RefShell"),
    "version": Spec("Read the RefShell version", example="which RefShell version"),
    "show": Spec("Show a saved resource or field", T, example="show the path of @file"),
    "forget": Spec(
        "Forget one named alias", T, effect="forget alias only", example="forget the alias @draft"
    ),
    "ls_save": Spec(
        "Save folder listing",
        ("name",),
        ("directory",),
        "save collection",
        example="list files here as docs",
    ),
    "ls": Spec("List a directory", kinds=("directory",), example="list files here"),
    "mkdir": Spec(
        "Create a project folder",
        ("value",),
        effect="create directory",
        example="make a folder called build",
    ),
    "pin_remote": Spec(
        "Save a remote resource",
        ("value", "name"),
        effect="query provider and save alias",
        example="save pod web in dev as api",
    ),
    "inspect_aws": Spec(
        "Query saved AWS resource",
        T,
        ("ec2", "rds", "s3"),
        "read AWS",
        example="inspect AWS resource @server",
    ),
    "inspect_pod": Spec(
        "Query saved pod", T, ("pod",), "read Kubernetes", example="inspect pod @api"
    ),
    "scan_aws": Spec(
        "Map AWS relationships",
        T,
        ("ec2", "s3", "rds"),
        "read AWS and save graph",
        example="scan AWS relationships for @server",
    ),
    "scan_pod": Spec(
        "Map pod relationships",
        T,
        ("pod",),
        "read Kubernetes and save graph",
        example="scan pod relationships for @api",
    ),
    "browse": Spec(
        "Select by type", ("value",), effect="query resource provider", example="list Docker images"
    ),
    "group": Spec(
        "Copy a saved collection",
        ("target", "name"),
        ("collection",),
        "save group",
        example="create group docs from @files",
    ),
    "untag": Spec("Detach a tag", TV, effect="remove tag", example="untag @file review"),
    "meta_get": Spec("Read a custom field", TV, example="get owner of @project"),
    "meta_set": Spec(
        "Set a custom field",
        ("target", "value", "name"),
        effect="write metadata",
        example="set owner of @project to Sam",
    ),
    "meta_unset": Spec(
        "Unset a custom field",
        TV,
        effect="remove metadata field",
        example="unset owner on @project",
    ),
    "scan": Spec(
        "Discover static relationships", effect="save graph", example="scan project relationships"
    ),
    "ai_preview": Spec(
        "Preview AI discovery offline", effect="load or save graph", example="preview AI discovery"
    ),
    "track": Spec(
        "Watch metadata in foreground",
        effect="start metadata tracking",
        example="start tracking here",
    ),
    "track_status": Spec("Read tracker coverage", example="check tracking status"),
    "privacy": Spec("Inspect tracking privacy", example="show privacy report"),
    "purge_preview": Spec("Preview history cleanup", example="preview tracking purge"),
    "plan_show": Spec("View a saved execution plan", ("value",), example="review plan ID"),
    "apply": Spec(
        "Open exact plan approval",
        ("value",),
        effect="review saved plan for approval",
        example="apply plan ID",
    ),
    "restart_preview": Spec(
        "Preview Docker restart", T, ("container",), example="preview restart of @web"
    ),
    "run_check": Spec("Run verified Git status", effect="run Git status", example="run git status"),
    "capture_check": Spec(
        "Save verified Git status",
        effect="run and capture Git status",
        example="capture git status",
    ),
    "list_pair": Spec(
        "List two project folders",
        ("value", "name"),
        effect="execute and save MERGE",
        example="list src and tests in parallel",
    ),
    "folder_conflict": Spec(
        "Check folder ordering",
        ("value",),
        effect="save conflict plan only",
        example="check conflict listing and creating build",
    ),
    "list": Spec("List saved references", example="saved refs"),
    "inspect": Spec("Show reference details", T, example="database details"),
    "logs": Spec("Read container logs", T, ("container",), example="db logs"),
    "pin": Spec(
        "Save a named reference",
        ("value", "name"),
        (),
        "save alias",
        "resource",
        "save cwd project",
    ),
    "endpoint": Spec(
        "Pin a local endpoint by number",
        ("value",),
        (),
        "save reference",
        "endpoint",
        "port 8080 owner",
    ),
    "select": Spec(
        "Save matching containers",
        ("value", "name"),
        (),
        "save collection",
        "collection",
        "dev-* containers save dev",
    ),
    "open": Spec(
        "Request editor or URL launch",
        T,
        ("file", "directory", "file_location", "url", "collection"),
        "open",
        "report",
        "open them",
    ),
    "capture": Spec(
        "Capture a verified test",
        (),
        (),
        "run verified tests and save output",
        "capture",
        "run tests",
    ),
    "resolve": Spec(
        "Resolve diagnostics",
        T,
        ("command_result",),
        "save locations",
        "collection",
        "last test errors files",
    ),
    "follow": Spec(
        "Follow a typed relation",
        TV,
        tuple(RELATIONS) + ("collection",),
        "register references",
        "report",
        "backend image",
    ),
    "enrich": Spec(
        "Refresh saved metadata",
        TV,
        tuple(FIELDS) + ("collection",),
        "write metadata",
        "report",
        "files git status",
    ),
    "tag": Spec("Add tag", TV, (), "write tag", "report", "db tag important"),
    "find": Spec("Search tags", ("value",), example="important resources"),
    "note": Spec("Save note", TV, (), "write note", "report", "db note for testing"),
    "meta": Spec(
        "Set environment field", TV, (), "write metadata", "report", "db environment development"
    ),
    "graph": Spec("Read saved graph", example="project graph"),
    "discover": Spec(
        "Discover relationships",
        (),
        (),
        "review and save graph evidence",
        "report",
        "project dependency discovery",
    ),
    "dependencies": Spec("Show dependencies", T, example="backend dependencies"),
    "dependents": Spec("Show dependents", T, example="database dependents"),
    "impact": Spec("Analyze a hypothetical stop", T, ("container",), example="db stop impact"),
    "merge": Spec(
        "Run approved parallel operations",
        ("value",),
        (),
        "execute and save MERGE",
        "report",
        "docker ps git status parallel",
    ),
    "conflict": Spec(
        "Propose an ordering only",
        ("value", "name"),
        (),
        "save review only",
        "report",
        "db restart npm test parallel",
    ),
    "timeline": Spec(
        "Summarize recorded history",
        ("value",),
        (),
        "index dated events",
        "report",
        "last 2h changes",
    ),
    "created": Spec(
        "List recorded additions today",
        (),
        (),
        "index history and filter recorded additions only",
        "report",
        "files created today",
    ),
}


class Binding(Contract):
    producer: int = Field(ge=1, le=8)
    field: Literal["capture", "collection", "endpoint"]


class Step(Contract):
    operation: str
    target: str | None = None
    value: str | None = None
    name: str | None = None
    binding: Binding | None = None

    @model_validator(mode="after")
    def check(self) -> "Step":
        op = self.operation
        if op not in CATALOG:
            raise ValueError("unregistered operation")
        supplied = {k for k in ("target", "value", "name") if getattr(self, k) is not None}
        if self.binding:
            if self.target:
                raise ValueError("duplicate target")
            supplied.add("target")
        if op in {"show", "logs"}:
            supplied.discard("value")
        if op in {"ls", "ls_save"}:
            supplied.discard("target")
        if op in {"follow", "resolve", "capture_check", "capture", "browse"}:
            supplied.discard("name")
        if op == "timeline":
            supplied.discard("target")
            if self.name in ("failure", "connection"):
                supplied.discard("name")
        if supplied != set(CATALOG[op].args):
            raise ValueError("unexpected or missing argument")
        for value in (self.value, self.target, self.name):
            if value is not None and (
                not value or len(value) > 1024 or not value.isprintable() or value.startswith("-")
            ):
                raise ValueError("unsafe argument")
        if self.target and Reference.parse(self.target).field:
            raise ValueError("expected resource")
        if op == "forget" and not re.fullmatch(r"@[a-zA-Z][\w-]*", self.target or ""):
            raise ValueError("forget accepts only a named alias")
        if op in {"plan_show", "apply"} and not re.fullmatch("[0-9a-f]{12,64}", self.value or ""):
            raise ValueError("expected a saved plan ID")
        if op in {"mkdir", "list_pair", "folder_conflict"}:
            for folder in (self.value, self.name) if op == "list_pair" else (self.value,):
                if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,90}", folder or "") or (
                    folder or ""
                ).endswith("."):
                    raise ValueError("expected a project subfolder")
        if op == "show" and self.value:
            Reference.parse(f"@1.{self.value}")
        if op == "logs" and self.value and not re.fullmatch(r"[1-9][0-9]{0,2}|1000", self.value):
            raise ValueError("invalid log count")
        if op.startswith("meta_"):
            metadata_key(self.value or "")
            if op == "meta_set":
                checked_text(self.name or "")
        if op == "pin_remote":
            alias_name(self.name or "")
            if not re.fullmatch(
                r"(?:aws:(?:ec2|rds|s3):[a-z0-9][a-z0-9.-]{0,62}:[a-z0-9-]{3,40}|"
                r"k8s:pod:[a-z0-9][a-z0-9-]{0,62}/[a-z0-9][a-z0-9.-]{0,252})",
                self.value or "",
            ):
                raise ValueError("expected resource and provider scope")
        if op == "browse":
            from refshell.core.selectors import Selector

            Selector.build(self.value, "*", None)
            if self.name and (
                self.value not in ("pod", "ec2", "s3", "rds")
                or not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", self.name)
            ):
                raise ValueError("invalid region or namespace")
        if op in {"follow", "resolve", "capture_check", "capture", "ls_save"} and self.name:
            alias_name(self.name)
        if op in ("pin", "select", "group"):
            alias_name(self.name or "")
        if op in ("tag", "untag", "find"):
            for label in (self.value or "").split(",") if op == "tag" else (self.value or "",):
                tag_name(label)
        if op in ("note", "meta"):
            checked_text(self.value or "", note=op == "note")
        if op == "follow" and not any(self.value in values for values in RELATIONS.values()):
            raise ValueError("unknown relation")
        if op == "enrich" and not any(
            set((self.value or "").split(",")) <= set(values) for values in FIELDS.values()
        ):
            raise ValueError("unknown field")
        if op == "timeline" and self.value not in ("today", "yesterday"):
            window(self.value, None, None)
        if (
            op == "merge"
            and self.value != "docker_git"
            and not re.fullmatch(r"folders:[a-zA-Z0-9_-]+", self.value or "")
        ):
            raise ValueError("unknown parallel actions")
        if op == "conflict" and (
            self.value not in ("restart_test", "switch_build", "restart_pair")
            or not re.fullmatch(
                r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,99}(?:,[A-Za-z0-9_.-]+)?", self.name or ""
            )
        ):
            raise ValueError("unknown conflict")
        return self


class Plan(Contract):
    kind: Literal["plan"] = "plan"
    steps: list[Step] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def links(self) -> "Plan":
        for i, s in enumerate(self.steps):
            b = s.binding
            if b and (
                b.producer > i
                or CATALOG[self.steps[b.producer - 1].operation].output != b.field
                or s.operation
                not in {
                    "capture": {"resolve"},
                    "collection": {"open", "tag", "enrich"},
                    "endpoint": {"follow"},
                }[b.field]
            ):
                raise ValueError("invalid output binding")
        return self


class Question(Contract):
    kind: Literal["clarification"] = "clarification"
    message: str
    choices: list[str] = Field(default_factory=list, max_length=8)


class Unsupported(Contract):
    kind: Literal["unsupported"] = "unsupported"
    message: str


type Response = Annotated[Plan | Question | Unsupported, Field(discriminator="kind")]


def single(
    op: str, *, target: str | None = None, value: str | None = None, name: str | None = None
) -> Plan:
    return Plan(steps=[Step(operation=op, target=target, value=value, name=name)])
