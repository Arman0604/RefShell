"""Read only projected pod fields through the user's trusted kubectl and kubeconfig."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from refshell.adapters import filesystem as fs
from refshell.adapters import launch
from refshell.core.models import Local, Namespace, Pod, PodImage, PodName, RefError

# Constant templates only. No raw kubeconfig, pod spec, labels or environment on stdout.
_CONFIG = (
    '{{with index .contexts 0}}{"context":{{printf "%q" .name}},'
    '"namespace":{{printf "%q" (or .context.namespace "default")}},'
    '"cluster":{{printf "%q" .context.cluster}},{{end}}'
    '{{with index .clusters 0}}"server":{{printf "%q" .cluster.server}}}{{end}}'
)
_ROW = (
    '{"name":{{printf "%q" .metadata.name}},"uid":{{printf "%q" .metadata.uid}},'
    '"namespace":{{printf "%q" .metadata.namespace}},'
    '"phase":{{printf "%q" (or .status.phase "Unknown")}},'
    '"ready":"{{range .status.conditions}}{{if eq .type "Ready"}}{{.status}}{{end}}{{end}}",'
    '"images":[{{range $i,$c := .spec.containers}}{{if $i}},{{end}}'
    '{{printf "%q" $c.image}}{{end}}],'
    '"init_images":[{{range $i,$c := .spec.initContainers}}{{if $i}},{{end}}'
    '{{printf "%q" $c.image}}{{end}}]}'
)
_LIST = "[{{range $i,$p := .items}}{{if $i}},{{end}}" + _ROW + "{{end}}]"
type Details = dict[str, object]


def _invalid() -> RefError:
    return RefError("kubernetes_response", "Cannot verify the Kubernetes response.", 4)


def _query(tool: Local, args: list[str], template: str) -> str:
    try:
        result = launch.run(tool, [*args, "-o", "go-template=" + template], 12)
    except launch.TimedOut:
        raise RefError("timeout", "Kubernetes query timed out.", 6) from None
    if result.truncated:
        raise RefError("kubernetes_limit", "Kubernetes output exceeded the size limit.", 6)
    if result.exit_code:
        message = result.stderr.lower()
        if args[0] == "config":
            raise RefError("kubernetes_context", "Check your current kubectl context.", 4)
        if "forbidden" in message or "unauthorized" in message:
            raise RefError("kubernetes_denied", "Kubernetes denied pod access.", 4)
        if "(notfound)" in message:
            raise RefError("pod_missing", "Pod was not found in its saved namespace.", 3)
        raise RefError("kubernetes_unavailable", "Check kubectl access and connectivity.", 4)
    return result.stdout.strip()


class Observation(BaseModel):
    pod: Pod
    phase: Literal["Running", "Pending", "Failed", "Succeeded", "Unknown"]
    ready: Literal["True", "False", "Unknown", ""]
    images: list[PodImage] = Field(min_length=1, max_length=128)
    init_images: list[PodImage] = Field(max_length=128)

    def details(self) -> Details:
        return {
            **stored(self.pod),
            "status": self.phase,
            "phase": self.phase,
            "ready": self.ready.lower() or "unknown",
            "images": [image.name for image in self.images],
            "init_images": [image.name for image in self.init_images],
        }


def stored(pod: Pod) -> Details:
    return {**pod.model_dump(exclude={"kind", "scope", "resource_id"}), "status": "stored"}


@dataclass(frozen=True)
class Session:
    tool: Local
    context: str
    namespace: str
    scope: str

    @classmethod
    def connect(cls) -> "Session":
        try:
            tool = fs.program("kubectl")
        except RefError as exc:
            if exc.code == "missing_tool":
                raise RefError("missing_tool", "Install kubectl and check PATH.", 4) from None
            raise
        return cls._config(tool)

    @classmethod
    def _config(cls, tool: Local) -> "Session":
        raw = _query(tool, ["config", "view", "--minify"], _CONFIG)
        try:
            cfg = json.loads(raw)
            context, cluster, server = cfg["context"], cfg["cluster"], cfg["server"]
            namespace = TypeAdapter(Namespace).validate_python(cfg["namespace"])
            if (
                not all(
                    isinstance(s, str) and s.isprintable() and len(s) <= 512
                    for s in (context, cluster, server)
                )
                or context.startswith("-")
                or not server.startswith(("https://", "http://"))
            ):
                raise _invalid()
        except (KeyError, ValueError, TypeError, RecursionError):
            raise _invalid() from None
        scope = hashlib.sha256(f"{context}\0{cluster}\0{server}".encode()).hexdigest()
        return cls(tool, context, namespace, scope)

    def read(self, namespace: str, name: str | None = None) -> list[Observation]:
        args = [
            "--context",
            self.context,
            "--namespace",
            namespace,
            "--request-timeout=8s",
            "get",
            "pods",
        ]
        if name is not None:
            args.append(name)
        raw = _query(self.tool, args, _ROW if name else _LIST)
        if self._config(self.tool) != self:
            raise RefError("stale_context", "Kubernetes context changed during the query.", 3)
        try:
            rows = [json.loads(raw)] if name else json.loads(raw)
            if not isinstance(rows, list):
                raise _invalid()
            if len(rows) > 1000:
                raise RefError("kubernetes_limit", "More than 1000 pods. Pin one by name.", 6)
            observations = []
            names: set[str] = set()
            uids: set[str] = set()
            for row in rows:
                pod = Pod(
                    context=self.context,
                    scope=self.scope,
                    namespace=row["namespace"],
                    name=row["name"],
                    uid=row["uid"],
                )
                if (
                    pod.namespace != namespace
                    or (name and pod.name != name)
                    or pod.name in names
                    or pod.uid in uids
                ):
                    raise _invalid()
                names.add(pod.name)
                uids.add(pod.uid)
                images, init = row["images"], row["init_images"]
                if not isinstance(images, list) or not isinstance(init, list):
                    raise _invalid()
                observations.append(
                    Observation(
                        pod=pod,
                        phase=row["phase"],
                        ready=row["ready"],
                        images=[PodImage(scope=self.scope, name=i) for i in images],
                        init_images=[PodImage(scope=self.scope, name=i) for i in init],
                    )
                )
            return sorted(observations, key=lambda item: item.pod.name)
        except (KeyError, ValueError, TypeError, RecursionError):
            raise _invalid() from None

    def validate(self, pod: Pod) -> Observation:
        if self.scope != pod.scope or self.context != pod.context:
            raise RefError("stale_context", "Switch back to the saved Kubernetes context.", 3)
        result = self.read(pod.namespace, pod.name)[0]
        if result.pod.uid != pod.uid:
            raise RefError(
                "stale_reference", "This pod was replaced. Pin the new pod explicitly.", 3
            )
        return result


def _namespace(value: str | None) -> str | None:
    try:
        return TypeAdapter(Namespace).validate_python(value) if value is not None else None
    except ValidationError:
        raise RefError("invalid_namespace", "Choose one valid Kubernetes namespace.") from None


def pin(value: str) -> Observation:
    namespace, sep, name = value.rpartition("/")
    try:
        TypeAdapter(PodName).validate_python(name)
    except ValidationError:
        raise RefError("invalid_pod", "Use k8s:pod:NAME or k8s:pod:NAMESPACE/NAME.") from None
    ns = _namespace(namespace if sep else None)
    session = Session.connect()
    return session.read(ns or session.namespace, name)[0]


def listing(namespace: str | None) -> list[Observation]:
    ns = _namespace(namespace)
    session = Session.connect()
    return session.read(ns or session.namespace)
