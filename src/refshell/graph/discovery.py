"""Project discovery. Read selected manifests, scoped process facts and local Docker metadata."""

import os
import time
from pathlib import Path

import psutil

from refshell.adapters import aws, docker, git, kubernetes, process
from refshell.adapters import filesystem as fs
from refshell.core.models import (
    AWSNetwork,
    AWSResource,
    Collection,
    Local,
    Pod,
    Reference,
    RefError,
    Repository,
)
from refshell.core.storage import Store, identity_key
from refshell.graph import manifests, repository
from refshell.graph.evidence import Graph, Snapshot


def project(path: Path) -> Local:
    root = fs.local(path)
    if root.kind != "directory" or Path(root.path).parent == Path(root.path):
        raise RefError("invalid_project", "Choose a project directory below the filesystem root.")
    return root


def _processes(s: Snapshot) -> None:
    root = Path(s.root.path)
    started = time.monotonic()
    for index, candidate in enumerate(psutil.process_iter()):
        if index >= 4096 or time.monotonic() - started > 8:
            s.warnings.add("process_scan_limited")
            break
        if candidate.pid in (0, os.getpid()):
            continue
        try:
            cwd = candidate.cwd()
            if not cwd or not Path(cwd).is_relative_to(root):
                continue
            directory = fs.local(Path(cwd))
            location = Path(directory.path)
            if directory.kind != "directory" or not location.is_relative_to(root):
                continue
            item = process.pin(str(candidate.pid))
            if item.create_time != candidate.create_time():
                s.warnings.add("process_changed")
                continue
            details = process.inspect(item)
            if details.get("cwd") != cwd or candidate.cwd() != cwd:
                s.warnings.add("process_changed")
                continue
        except psutil.NoSuchProcess:
            continue
        except (psutil.Error, OSError, NotImplementedError, RefError):
            s.warnings.add("process_scan_partial")
            continue
        if details["coverage"] == "partial":
            s.warnings.add("process_details_partial")
        exe = details.get("executable")
        label = Path(exe).name if isinstance(exe, str) else item.name
        src = s.add(item, f"{label} (PID {item.pid})")
        folder = s.add(directory, str(location.relative_to(root)))
        if location != root:
            s.link(
                identity_key(s.root), folder, "contains", "observed", "filesystem", "process.cwd"
            )
        s.link(src, folder, "runs_from", "observed", "psutil", "process.cwd")
        sockets = details["endpoints"]
        assert isinstance(sockets, list)
        for sock in sockets:
            protocol = sock["protocol"]
            if sock["state"] == psutil.CONN_LISTEN or (
                protocol == "udp" and not sock["remote_host"]
            ):
                dest = manifests.endpoint(s, sock["host"], sock["port"], protocol)
                if dest:
                    s.link(src, dest, "listens_on", "observed", "psutil", "local_binding")
            if sock["remote_host"] and (
                protocol == "udp" or sock["state"] == psutil.CONN_ESTABLISHED
            ):
                dest = manifests.endpoint(s, sock["remote_host"], sock["remote_port"], protocol)
                if dest:
                    s.link(src, dest, "connects_to", "observed", "psutil", "socket_peer")


def _containers(s: Snapshot, services: dict[str, str]) -> None:
    session = docker.Session.connect()
    started = time.monotonic()
    for oid, name in docker.project_containers(session, s.root.path):
        if time.monotonic() - started > 15:
            s.warnings.add("docker_scan_limited")
            break
        try:
            details = session.details("container", oid)
            if details["id"] != oid or details["status"] != "running":
                s.warnings.add("docker_container_changed")
                continue
            obj = session.object("container", details)
            src = s.add(obj, obj.name)
            s.link(
                identity_key(s.root), src, "contains", "observed", "docker", "compose.working_dir"
            )
            if name in services:
                s.link(services[name], src, "contains", "inferred", "docker", "compose.service")
            ports = details["published_ports"]
            assert isinstance(ports, list)
            for port in ports:
                dest = manifests.endpoint(s, port["host"], port["host_port"], port["protocol"])
                if dest:
                    s.link(src, dest, "publishes", "observed", "docker", "published_ports")
            image = str(details["image_id"])
            data = session.details("image", image)
            if data["id"] == image:
                dest = s.add(session.object("image", data), image[:19])
                s.link(src, dest, "uses_image", "observed", "docker", "container.image_id")
            else:
                s.warnings.add("unverified_image")
        except RefError as exc:
            if exc.code == "graph_limit":
                raise
            s.warnings.add("docker:" + exc.code)
    try:
        verified = docker.Session.connect()
    except RefError:
        raise RefError("stale_context", "Could not recheck the Docker engine.", 3) from None
    if verified.scope != session.scope:
        raise RefError("stale_context", "Docker context changed during discovery.", 3)


def _pods(s: Snapshot, store: Store, tokens: list[str]) -> None:
    selected: dict[str, Pod] = {}
    for token in tokens:
        ref = Reference.parse(token)
        if ref.field:
            raise RefError("expected_pod", "Choose a saved pod or pod collection.")
        row = store.lookup(ref)
        rows = store.members(row.resource) if isinstance(row.resource, Collection) else [row]
        if not rows:
            raise RefError("expected_pod", "Choose at least one saved pod.")
        for member in rows:
            pod = member.resource
            if not isinstance(pod, Pod):
                raise RefError("expected_pod", "Choose only saved Kubernetes pods.")
            selected[identity_key(pod)] = pod
            if len(selected) > 20:
                raise RefError("kubernetes_limit", "Choose up to 20 pods per graph scan.", 6)

    session = kubernetes.Session.connect()
    for pod in selected.values():
        observation = session.validate(pod)
        src = s.add(pod, f"{pod.context}/{pod.namespace}/{pod.name}")
        s.link(identity_key(s.root), src, "includes", "user_confirmed", "cli", "--pod")
        for field, images in (
            ("containers", observation.images),
            ("initContainers", observation.init_images),
        ):
            for index, image in enumerate(images):
                dest = s.add(image, image.name)
                s.link(
                    src,
                    dest,
                    "depends_on",
                    "declared",
                    "kubernetes",
                    f"spec.{field}[{index}].image",
                )


def _aws(s: Snapshot, store: Store, tokens: list[str]) -> None:
    selected: dict[str, AWSResource] = {}
    for token in tokens:
        ref = Reference.parse(token)
        if ref.field:
            raise RefError("expected_aws", "Choose AWS resources without properties.")
        row = store.lookup(ref)
        rows = store.members(row.resource) if isinstance(row.resource, Collection) else [row]
        if not rows:
            raise RefError("expected_aws", "Choose at least one saved AWS resource.")
        for member in rows:
            item = member.resource
            if not isinstance(item, AWSResource):
                raise RefError("expected_aws", "Choose saved EC2, RDS or S3 resources.")
            selected[identity_key(item)] = item
            if len(selected) > 20:
                raise RefError("aws_limit", "Choose up to 20 AWS resources per scan.", 6)

    subnets: dict[str, str] = {}
    for item in selected.values():
        obs = aws.validate(item)
        src = s.add(item, f"{item.region}/{item.kind}/{item.id}")
        s.link(identity_key(s.root), src, "includes", "user_confirmed", "cli", "--aws")
        if not obs.vpc:
            continue
        parent = AWSNetwork(kind="aws_vpc", region=item.region, scope=item.scope, id=obs.vpc)
        vpc = s.add(parent, f"{item.region}/{obs.vpc}")
        if obs.subnet:
            net = AWSNetwork(kind="aws_subnet", region=item.region, scope=item.scope, id=obs.subnet)
            subnet = s.add(net, f"{item.region}/{obs.subnet}")
            if subnets.setdefault(subnet, vpc) != vpc:
                raise RefError("aws_response", "Conflicting subnet declarations.", 4)
            s.link(src, subnet, "depends_on", "declared", "aws", "EC2.SubnetId")
            src = subnet
        field = "EC2.VpcId" if item.kind == "ec2" else "RDS.DBSubnetGroup.VpcId"
        s.link(src, vpc, "depends_on", "declared", "aws", field)


def discover(
    store: Store,
    path: Path,
    *,
    runtime: bool = True,
    pods: list[str] | None = None,
    cloud: list[str] | None = None,
) -> Graph:
    root = project(path)
    s = Snapshot(root)
    folder = Path(root.path)
    root_key = s.add(root, folder.name)
    if (folder / ".git").exists():
        try:
            repo = git.worktree(folder)
            if Path(repo.path) == folder:
                dest = s.add(Repository(repo=repo), "Git worktree")
                s.link(root_key, dest, "contains", "observed", "git", "rev-parse")
        except RefError as exc:
            s.warnings.add("git:" + exc.code)
    services = manifests.discover(s)
    if runtime:
        try:
            _processes(s)
        except (psutil.Error, NotImplementedError, OSError):
            s.warnings.add("process_scan_unavailable")
        try:
            _containers(s, services)
        except RefError as exc:
            if exc.code in ("graph_limit", "stale_context"):
                raise
            s.warnings.add("docker:" + exc.code)
    else:
        s.warnings.add("runtime_skipped")
    if pods:
        _pods(s, store, pods)
    if cloud:
        _aws(s, store, cloud)
    run = repository.save(store, s)
    return repository.load(store, root, run_id=run)
