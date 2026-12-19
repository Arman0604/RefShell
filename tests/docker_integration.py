"""Explicit local-only check. Requires a provisioned, disposable Linux Docker engine."""

import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from refshell.adapters.docker import Session
from refshell.core.config import load_settings
from refshell.core.models import RefError
from refshell.core.operations import restart
from refshell.core.references import References


def main() -> None:
    if not __debug__:
        raise SystemExit("Run without Python optimization so verification is enabled.")
    if sys.argv[1:] != ["--disposable-engine"]:
        raise SystemExit("Specify --disposable-engine on an isolated test engine.")
    session = Session.connect()
    name = "refshell-test-" + uuid4().hex
    label = "refshell.fixture=" + name
    owned: set[str] = set()

    def command(*args: str) -> str:
        if Session.connect().scope != session.scope:
            raise RuntimeError("Context changed. Stopping without acting on another engine.")
        result = session.call(*args, timeout=60)
        if result.exit_code or result.truncated:
            raise RuntimeError("Docker fixture command failed. Check the engine and local image.")
        return result.stdout.strip()

    def create() -> str:
        oid = command(
            "run",
            "--pull=never",
            "--detach",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--name",
            name,
            "--label",
            label,
            "busybox:1.37",
            "sleep",
            "180",
        )
        if not re.fullmatch("[a-f0-9]{64}", oid):
            raise RuntimeError("Cannot verify fixture ID.")
        owned.add(oid)
        return oid

    def cleanup(oid: str) -> None:
        if (
            oid not in owned
            or command(
                "container",
                "inspect",
                "--format",
                '{{index .Config.Labels "refshell.fixture"}}',
                oid,
            )
            != name
        ):
            raise RuntimeError("Refusing to remove an unverified fixture.")
        command("rm", "-f", oid)
        owned.remove(oid)

    with TemporaryDirectory(prefix="refshell-docker-") as tmp:
        os.environ["REFSHELL_HOME"] = str(Path(tmp).resolve())
        service = References(load_settings())
        try:
            first = create()
            pinned = service.pin("container:" + name, "test", False)
            assert pinned["id"] == first
            restart(service, "@test", False, lambda rows: len(rows) == 1 and rows[0]["id"] == first)
            assert service.show("@test")["id"] == first
            cleanup(first)
            second = create()
            assert second != first
            try:
                service.show("@test")
            except RefError as exc:
                assert exc.status == 3
            else:
                raise AssertionError("Recreated container accepted")
        finally:
            for oid in tuple(owned):
                cleanup(oid)


if __name__ == "__main__":
    main()
