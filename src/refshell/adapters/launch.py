"""Native launchers for explicit user requests and bounded process output."""

import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from typing import BinaryIO

from refshell.adapters import filesystem as fs
from refshell.core.models import Local, RefError
from refshell.core.privacy import clean_output, redact

type Stream = Callable[[str, str], None]

MAX_BYTES = 256 * 1024


def child_env(env: dict[str, str] | None) -> dict[str, str]:
    """Keep provider credentials out of both standalone and interactive children."""
    return {
        k: v
        for k, v in (os.environ if env is None else env).items()
        if k.upper()
        not in {"GROQ_API_KEY", "OPENAI_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_API_KEY"}
    }


@dataclass(frozen=True)
class Result:
    exit_code: int
    stdout: str
    stderr: str
    truncated: bool


class TimedOut(RefError):
    def __init__(self, result: Result):
        super().__init__("timeout", "Command exceeded its timeout.", 6)
        self.result = result


def _drain(pipe: BinaryIO, buffer: bytearray, name: str, emit: Stream | None) -> None:
    # Emit complete lines so UTF-8, terminal escapes and secret masks span read boundaries.
    offset = 0
    with pipe:
        while chunk := os.read(pipe.fileno(), 16384):
            buffer.extend(chunk[: max(0, MAX_BYTES + 1 - len(buffer))])
            if emit is not None and offset < MAX_BYTES:
                end = buffer.rfind(b"\n", offset, MAX_BYTES) + 1 if b"\n" in chunk else 0
                if end > offset:
                    emit(name, redact(clean_output(buffer[offset:end].decode("utf-8", "replace"))))
                    offset = end
        if emit is not None and offset < min(len(buffer), MAX_BYTES):
            emit(name, redact(clean_output(buffer[offset:MAX_BYTES].decode("utf-8", "replace"))))


def run(
    executable: Local,
    args: list[str],
    timeout: int,
    *,
    env: dict[str, str] | None = None,
    stream: Stream | None = None,
) -> Result:
    if executable.kind != "executable":
        raise RefError("invalid_tool", "The first argument must be an executable.")
    fs.properties(executable)
    try:
        child = subprocess.Popen(
            [executable.path, *args],
            env=child_env(env),
            cwd=fs.session_directory.get(),
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except (OSError, ValueError):
        raise RefError("launch_failed", "Unable to start the executable.", 4) from None
    assert child.stdout is not None and child.stderr is not None
    out, err = bytearray(), bytearray()
    readers = [
        Thread(target=_drain, args=(pipe, buf, name, stream), daemon=True)
        for pipe, buf, name in ((child.stdout, out, "stdout"), (child.stderr, err, "stderr"))
    ]
    timed_out = False
    try:
        for reader in readers:
            reader.start()
        code = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        code = 6
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        # A descendant could inherit a pipe and keep it open after the child exits.
        for reader in readers:
            reader.join(timeout=1)
    truncated = max(len(out), len(err)) > MAX_BYTES or any(r.is_alive() for r in readers)
    result = Result(
        code,
        out[:MAX_BYTES].decode("utf-8", "replace"),
        err[:MAX_BYTES].decode("utf-8", "replace"),
        truncated,
    )
    if timed_out:
        raise TimedOut(result)
    return result


def command(name: str) -> tuple[Local, list[str]]:
    """Windows npm ships a batch shim. Execute the adjacent native Node launcher."""
    if os.name == "nt" and name.lower() == "npm":
        shim = fs.search_path("npm.cmd")
        if shim:
            root = shim.parent.resolve(strict=True)
            script = root / "node_modules" / "npm" / "bin" / "npm-cli.js"
            node = root / "node.exe"
            if (
                script.is_file()
                and script.resolve().is_relative_to(root)
                and node.is_file()
                and node.resolve().parent == root
            ):
                return fs.program(str(node)), [str(script)]
            raise RefError("unsafe_launcher", "Cannot verify npm's adjacent Node launcher.", 5)
    return fs.program(name), []


def open_editor(item: Local, editor: str, *, line: int | None = None, column: int = 1) -> None:
    if Path(editor).name != editor and not Path(editor).is_absolute():
        raise RefError("unsafe_launcher", "Configure editor with a name or an absolute path.", 5)
    args = [item.path]
    if os.name == "nt" and editor.lower() == "code":
        shim = fs.search_path("code.cmd")
        if shim and shim.parent.name.lower() == "bin":
            root = shim.parent.parent.resolve(strict=True)
            native = root / "Code.exe"
            if not native.is_file() or native.resolve().parent != root:
                raise RefError(
                    "unsafe_launcher", "Configure editor with an absolute native path.", 5
                )
            editor = str(native)
            args.insert(0, "--reuse-window")
    launcher = fs.program(editor)
    if line is not None:
        if item.kind != "file" or not Path(item.path).is_absolute() or min(line, column) < 1:
            raise RefError("invalid_location", "Choose a file and positive coordinates.")
        args = ["--reuse-window", "--goto", f"{item.path}:{line}:{column}"]
    fs.properties(item)
    try:
        subprocess.Popen(
            [launcher.path, *args],
            cwd=fs.session_directory.get(),
            env=child_env(None),
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, ValueError):
        raise RefError(
            "editor_unavailable", "Check the editor setting and executable.", 4
        ) from None
