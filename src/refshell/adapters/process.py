"""Inspect only a requested local PID, with a creation-time identity check."""

import hashlib
import platform
import re
import socket
from ipaddress import ip_address

import psutil

from refshell.core.models import Endpoint, Process, RefError


def _host() -> str:
    return hashlib.sha256(platform.node().encode()).hexdigest()


def _failure(exc: psutil.Error) -> RefError:
    if isinstance(exc, psutil.AccessDenied):
        return RefError("process_denied", "Access to this process was denied.", 4)
    return RefError("stale_reference", "Process exited or its PID changed.", 3)


def pin(value: str) -> Process:
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > 2147483647:
        raise RefError("invalid_pid", "Use a positive numeric PID.")
    try:
        proc = psutil.Process(int(value))
        return Process(host=_host(), pid=proc.pid, create_time=proc.create_time(), name=proc.name())
    except psutil.Error as exc:
        raise _failure(exc) from None


def inspect(item: Process) -> dict[str, object]:
    try:
        proc = psutil.Process(item.pid)
        if item.host != _host() or proc.create_time() != item.create_time or not proc.is_running():
            raise RefError("stale_reference", "The process identity changed.", 3)
        data: dict[str, object] = {
            "pid": item.pid,
            "create_time": item.create_time,
            "name": proc.name(),
        }
        unavailable = []
        for field, read in (("executable", proc.exe), ("cwd", proc.cwd)):
            try:
                data[field] = read() or None
            except (psutil.AccessDenied, NotImplementedError):
                unavailable.append(field)
                data[field] = None
        endpoints: list[dict[str, object]] = []
        try:
            for conn in proc.net_connections(kind="inet"):
                if len(endpoints) == 256:
                    unavailable.append("additional endpoints")
                    break
                endpoints.append(
                    {
                        "protocol": "tcp" if conn.type == socket.SOCK_STREAM else "udp",
                        "host": conn.laddr[0],
                        "port": conn.laddr[1],
                        "state": conn.status,
                        "remote_host": conn.raddr[0] if conn.raddr else None,
                        "remote_port": conn.raddr[1] if conn.raddr else None,
                    }
                )
        except (psutil.AccessDenied, NotImplementedError):
            unavailable.append("endpoints")
        if not proc.is_running():
            raise RefError("stale_reference", "Process changed during inspection.", 3)
        data.update(
            endpoints=endpoints,
            unavailable=unavailable,
            coverage="partial" if unavailable else "observed",
        )
        return data
    except psutil.Error as exc:
        raise _failure(exc) from None


def endpoint(value: str) -> Endpoint:
    match = re.fullmatch(r"(tcp|udp)://(\[[\da-fA-F:]+\]|[0-9.]+):([0-9]{1,5})", value)
    try:
        if not match or not 1 <= int(match[3]) <= 65535:
            raise ValueError
        address = ip_address(match[2].strip("[]"))
    except ValueError:
        raise RefError(
            "invalid_endpoint", "Use endpoint:tcp://127.0.0.1:8000 or a UDP address."
        ) from None
    return Endpoint(
        scope=_host(),
        protocol="tcp" if match[1] == "tcp" else "udp",
        host=str(address),
        port=int(match[3]),
    )


def endpoint_details(item: Endpoint) -> dict[str, object]:
    if item.scope != _host():
        raise RefError("stale_reference", "Endpoint belongs to another host.", 3)
    return {"host": item.host, "protocol": item.protocol, "port": item.port}


def binding_matches(item: Endpoint, host: str) -> bool:
    try:
        target, bound = ip_address(item.host), ip_address(host)
    except ValueError:
        return False
    if target == bound:
        return True
    if target.version != bound.version or not bound.is_unspecified:
        return False
    return target.is_loopback or any(
        addr.address.split("%")[0] == item.host
        for addresses in psutil.net_if_addrs().values()
        for addr in addresses
    )


def owners(item: Endpoint) -> tuple[list[Process], list[str]]:
    endpoint_details(item)
    warnings: set[str] = set()
    candidates: set[int] = set()
    try:
        for conn in psutil.net_connections(kind=item.protocol):
            if not conn.laddr or conn.laddr[1] != item.port:
                continue
            if item.protocol == "tcp" and conn.status != psutil.CONN_LISTEN:
                continue
            if binding_matches(item, conn.laddr[0]):
                if conn.pid:
                    candidates.add(conn.pid)
                else:
                    warnings.add("owner_unavailable")
    except (psutil.AccessDenied, OSError, NotImplementedError):
        warnings.add("socket_scan_incomplete")
    result = []
    for pid in sorted(candidates):
        try:
            proc = pin(str(pid))
            info = inspect(proc)
            endpoints = info["endpoints"]
            assert isinstance(endpoints, list)
            if any(
                e["protocol"] == item.protocol
                and e["port"] == item.port
                and (item.protocol == "udp" or e["state"] == psutil.CONN_LISTEN)
                and binding_matches(item, e["host"])
                for e in endpoints
            ):
                result.append(proc)
            else:
                warnings.add("owner_unverified")
        except RefError as exc:
            warnings.add(exc.code)
    return result, sorted(warnings)
