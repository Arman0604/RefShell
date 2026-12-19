"""Read a small allowlist of project manifests without executing or interpolating them."""

import hashlib
import json
import os
import re
from ipaddress import ip_address
from pathlib import Path
from typing import Any

import yaml

from refshell.adapters import filesystem as fs
from refshell.adapters import process
from refshell.core.models import ComposeService, Local, RefError
from refshell.core.storage import identity_key
from refshell.graph.evidence import Snapshot

_COMPOSE = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
_SERVICE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_LIMIT = 128 * 1024


def _yaml(text: str) -> dict[str, Any]:
    # Reject aliases and explicit tags before constructing objects. BaseLoader
    # preserves Compose names such as "on" and "no" as strings.
    depth = 0
    for i, event in enumerate(yaml.parse(text, Loader=yaml.BaseLoader)):
        if i > 6000 or getattr(event, "anchor", None) or getattr(event, "tag", None):
            raise ValueError
        if isinstance(event, yaml.events.CollectionStartEvent):
            depth += 1
        if isinstance(event, yaml.events.CollectionEndEvent):
            depth -= 1
        if depth > 24:
            raise ValueError

    def decode(node: yaml.Node) -> Any:
        if isinstance(node, yaml.ScalarNode):
            return node.value
        if isinstance(node, yaml.SequenceNode):
            return [decode(child) for child in node.value]
        if isinstance(node, yaml.MappingNode):
            result = {}
            for key, value in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.value in result or key.value == "<<":
                    raise ValueError
                result[key.value] = decode(value)
            return result
        raise ValueError

    root = yaml.compose(text, Loader=yaml.BaseLoader)
    if not isinstance(root, yaml.MappingNode):
        raise ValueError
    result: dict[str, Any] = decode(root)
    return result


def _read(snapshot: Snapshot, name: str) -> tuple[Local, dict[str, Any]] | None:
    path = Path(snapshot.root.path) / name
    try:
        if path.is_symlink() or path.is_junction():
            raise ValueError
        if not path.exists():
            return None
        item = fs.local(path)
        if item.kind != "file" or Path(item.path) != path or path.stat().st_nlink != 1:
            raise ValueError
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            if (stat.st_dev, stat.st_ino) != (item.device, item.inode):
                raise ValueError
            raw = stream.read(_LIMIT + 1)
        fs.properties(item)
        if len(raw) > _LIMIT:
            raise ValueError
        text = raw.decode("utf-8-sig")
        data = _yaml(text) if name in _COMPOSE else json.loads(text)
        if not isinstance(data, dict):
            raise ValueError
        return item, data
    except (ValueError, RecursionError, OSError, RefError, yaml.YAMLError):
        snapshot.warnings.add("skipped_manifest:" + name)
        return None


def endpoint(snapshot: Snapshot, host: object, port: object, protocol: object) -> str | None:
    if not isinstance(host, str) or "%" in host or protocol not in ("tcp", "udp"):
        return None
    if (
        not isinstance(port, (int, str))
        or not re.fullmatch("[0-9]{1,5}", str(port))
        or not 1 <= int(port) <= 65535
    ):
        return None
    try:
        address = ip_address(host)
    except ValueError:
        return None
    host = f"[{address}]" if address.version == 6 else str(address)
    label = f"{protocol}://{host}:{port}"
    return snapshot.add(process.endpoint(label), label)


def _published(s: Snapshot, spec: object) -> str | None:
    # Compose metadata only. This parser never binds a socket.
    unspecified = "0.0.0.0"  # nosec B104
    if isinstance(spec, dict):
        return endpoint(
            s, spec.get("host_ip", unspecified), spec.get("published"), spec.get("protocol", "tcp")
        )
    if isinstance(spec, str):
        match = re.fullmatch(r"(?:(\d[\d.]*):)?(\d{1,5}):(\d{1,5})(?:/(tcp|udp))?", spec)
        if match and 1 <= int(match[3]) <= 65535:
            return endpoint(s, match[1] or unspecified, match[2], match[4] or "tcp")
    return None


def discover(s: Snapshot) -> dict[str, str]:
    root = identity_key(s.root)
    scope = hashlib.sha256(root.encode()).hexdigest()
    manifests = {}
    for name in (*_COMPOSE, "package.json", "config.json"):
        result = _read(s, name)
        if result:
            file, data = result
            key = s.add(file, name)
            s.link(root, key, "contains", "observed", "filesystem", name)
            manifests[name] = (key, data)
    if "config.json" in manifests:
        config, data = manifests["config.json"]
        endpoints = data.get("endpoints", [])
        if isinstance(endpoints, list):
            for entry in endpoints[:64]:
                if isinstance(entry, dict):
                    dest = endpoint(
                        s, entry.get("host"), entry.get("port"), entry.get("protocol", "tcp")
                    )
                    if dest:
                        s.link(
                            config, dest, "contains", "declared", "json", "config.json:endpoints"
                        )
    if "package.json" in manifests:
        package, data = manifests["package.json"]
        entry = data.get("main")
        if isinstance(entry, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}\.[cm]?js", entry):
            path = Path(s.root.path) / entry
            try:
                file = fs.local(path)
                if file.kind == "file" and Path(file.path) == path and not path.is_symlink():
                    s.link(
                        package,
                        s.add(file, entry),
                        "contains",
                        "declared",
                        "npm",
                        "package.json:main",
                    )
            except RefError:
                s.warnings.add("missing_entry_point")
    for name in ("main.py", "app.py", "server.js", "index.js", "index.ts"):
        path = Path(s.root.path) / name
        try:
            if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
                continue
            source = fs.local(path)
            if Path(source.path) == path:
                s.link(root, s.add(source, name), "contains", "observed", "filesystem", name)
        except (OSError, RefError):
            s.warnings.add("missing_entry_point")
    names = [n for n in _COMPOSE if n in manifests]
    if not names:
        return {}
    if len(names) > 1:
        s.warnings.add("ambiguous_compose_files")
        return {}
    name = names[0]
    manifest, data = manifests[name]
    services = data.get("services")
    if not isinstance(services, dict) or len(services) > 128:
        s.warnings.add("invalid_services")
        return {}
    keys = {}
    for service, spec in services.items():
        if not _SERVICE.fullmatch(service) or not isinstance(spec, dict):
            s.warnings.add("invalid_service")
            continue
        item = ComposeService(project=s.root.path, scope=scope, name=service)
        keys[service] = s.add(item, service)
        s.link(manifest, keys[service], "contains", "declared", "compose", name + ":services")
    configs = data.get("configs", {})
    for service, src in keys.items():
        spec = services[service]
        depends = spec.get("depends_on", [])
        if not isinstance(depends, (list, dict)):
            s.warnings.add("invalid_depends_on")
            continue
        for target in depends:
            if not isinstance(target, str) or target not in keys:
                s.warnings.add("missing_service_target")
                continue
            if isinstance(depends, dict):
                opts = depends[target]
                if (
                    not isinstance(opts, dict)
                    or str(opts.get("required", "true")).lower() != "true"
                ):
                    s.warnings.add("optional_or_unresolved_dependency")
                    continue
            s.link(src, keys[target], "depends_on", "declared", "compose", name + ":depends_on")
        ports = spec.get("ports", [])
        if isinstance(ports, list):
            for binding in ports:
                dest = _published(s, binding)
                if dest:
                    s.link(src, dest, "publishes", "declared", "compose", name + ":ports")
                else:
                    s.warnings.add("unresolved_compose_port")
        mounts = spec.get("configs", [])
        if isinstance(configs, dict) and isinstance(mounts, list) and "config.json" in manifests:
            for mount in mounts:
                mounted = mount.get("source") if isinstance(mount, dict) else mount
                definition = configs.get(mounted) if isinstance(mounted, str) else None
                if isinstance(definition, dict) and definition.get("file") in (
                    "config.json",
                    "./config.json",
                ):
                    s.link(
                        src,
                        manifests["config.json"][0],
                        "reads_config",
                        "inferred",
                        "compose",
                        name + ":configs",
                    )
    return keys
