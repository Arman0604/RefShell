"""Bounded workers and one atomic journal write after the tasks finish."""

import asyncio
import contextlib
import os
import signal
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import psutil

from refshell.adapters import docker, git, launch
from refshell.adapters import filesystem as fs
from refshell.adapters.launch import MAX_BYTES
from refshell.core.models import CommandResult, MergeInfo, RefError
from refshell.core.privacy import clean_output, redact
from refshell.core.references import References, View, describe
from refshell.execution.plans import CommandSpec, ExecutionPlan, validate

type Emit = Callable[[int, str, str], None]
type Journal = tuple[CommandResult, str, str]


class Buffer:
    def __init__(self, number: int, channel: str, emit: Emit | None):
        self.number, self.channel, self.emit = number, channel, emit
        self.data = bytearray()
        self.offset = 0
        self.truncated = False

    def add(self, chunk: bytes) -> None:
        room = MAX_BYTES - len(self.data)
        self.truncated |= len(chunk) > room
        self.data.extend(chunk[:room])
        if self.emit and room and b"\n" in chunk:
            self.flush(self.data.rfind(b"\n", self.offset) + 1)

    def flush(self, end: int) -> None:
        if self.emit and end > self.offset:
            text = self.data[self.offset : end].decode("utf-8", "replace")
            self.emit(self.number, self.channel, redact(clean_output(text)))
            self.offset = end

    def finish(self) -> str:
        self.flush(len(self.data))
        return redact(clean_output(self.data.decode("utf-8", "replace")))


async def _read(pipe: asyncio.StreamReader, buf: Buffer) -> None:
    while chunk := await pipe.read(16384):
        buf.add(chunk)


async def _terminate(child: asyncio.subprocess.Process) -> None:
    if child.returncode is None:
        if sys.platform == "win32":
            try:
                for proc in reversed(psutil.Process(child.pid).children(recursive=True)):
                    with contextlib.suppress(psutil.Error):
                        proc.kill()
            except psutil.Error:
                pass
        else:
            with contextlib.suppress(OSError):
                os.killpg(child.pid, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError):
            child.kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(child.wait(), 2)


async def _external(spec: CommandSpec, out: Buffer, err: Buffer) -> int:
    if spec.operation == "docker.health":
        assert spec.container
        while True:
            session = await asyncio.to_thread(docker.Session.connect)
            await asyncio.to_thread(session.validate, spec.container)
            status = await asyncio.to_thread(docker.health, session, spec.container.id)
            if status == "healthy":
                out.add(b"Docker healthcheck passed.\n")
                return 0
            if status == "none":
                raise RefError("no_healthcheck", "Docker healthcheck unavailable.", 5)
            await asyncio.sleep(1)
    # Shield creation so cancellation cannot orphan a process before we receive its handle.
    start = asyncio.create_task(
        asyncio.create_subprocess_exec(
            *spec.argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=spec.cwd,
            start_new_session=os.name != "nt",
            env=launch.child_env(
                git.environment()
                if spec.repo
                else (
                    {
                        k: v
                        for k, v in os.environ.items()
                        if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG"}
                    }
                    if spec.operation in ("npm.test", "npm.build")
                    else None
                )
            ),
        )
    )
    try:
        child = await asyncio.shield(start)
    except asyncio.CancelledError:
        await _terminate(await start)
        raise
    assert child.stdout and child.stderr
    readers = [
        asyncio.create_task(_read(child.stdout, out)),
        asyncio.create_task(_read(child.stderr, err)),
    ]
    try:
        code = await child.wait()
        await asyncio.gather(*readers)
        return code
    finally:
        if child.returncode is None or any(not t.done() for t in readers):
            await _terminate(child)
            _, pending = await asyncio.wait(readers, timeout=1)
            for task in pending:
                task.cancel()
            await asyncio.gather(*readers, return_exceptions=True)


def _builtin(spec: CommandSpec) -> bytes:
    path = Path(spec.argv[1])
    if spec.operation == "mkdir":
        path.mkdir()
        return (str(path) + "\n").encode()
    directory = fs.local(path)
    return "".join(Path(m.path).name + "\n" for m in fs.directory_items(directory)).encode()


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Run:
    def __init__(self, refs: References, plan: ExecutionPlan, emit: Emit | None):
        self.refs, self.plan, self.emit = refs, plan, emit
        self.started = _now()
        self.start = time.monotonic_ns()
        self.plan_id = plan.digest
        self.jobs: list[Journal | None] = [None] * len(plan.tasks)
        self.interrupted = False
        self.alias_guard: tuple[str | None] | None = None
        self.before_step: Callable[[CommandSpec], None] | None = None

    def elapsed(self) -> int:
        return (time.monotonic_ns() - self.start) // 1_000_000

    def record(
        self,
        label: str,
        started: str,
        begin: int,
        code: int | None,
        state: str,
        truncated: bool = False,
        *,
        parent: bool = False,
    ) -> CommandResult:
        end = self.elapsed()
        return CommandResult(
            cwd=self.plan.cwd_identity.path,
            started_at=started,
            ended_at=_now(),
            duration_ms=end - begin,
            exit_code=code,
            truncated=truncated,
            operation="merge" if parent else "merge_task",
            timed_out=state == "timeout",
            merge=MergeInfo(
                plan_id=self.plan_id,
                mode=self.plan.mode,
                label=label,
                status=state,
                start_ms=begin,
                end_ms=end,
                output_saved=self.plan.save_output,
            ),
        )

    async def worker(self, i: int) -> bool:
        spec = self.plan.tasks[i]
        started, begin = _now(), self.elapsed()
        out = Buffer(i + 1, "stdout", self.emit)
        err = Buffer(i + 1, "stderr", self.emit)
        code: int | None = None
        state = "failed"
        try:
            async with asyncio.timeout(spec.timeout):
                await asyncio.to_thread(validate, self.refs, spec, self.plan.cwd_identity)
                if self.before_step:
                    await asyncio.to_thread(self.before_step, spec)
                if (
                    self.plan.approval or self.before_step
                ) and time.monotonic() >= self.plan.expires:
                    raise RefError("approval_expired", "Plan approval expired.", 5)
                if spec.operation in ("ls", "mkdir"):
                    out.add(await asyncio.to_thread(_builtin, spec))
                    code = 0
                else:
                    code = await _external(spec, out, err)
                if code == 0:
                    state = "succeeded"
        except TimeoutError:
            state = "timeout"
            err.add(b"Task timed out.\n")
        except asyncio.CancelledError:
            state = "interrupted"
            raise
        except RefError as exc:
            err.add(f"{exc.code}: {exc}\n".encode())
        except (OSError, ValueError) as exc:
            err.add(f"Task failed ({type(exc).__name__}).\n".encode())
        finally:
            self.jobs[i] = (
                self.record(
                    spec.operation, started, begin, code, state, out.truncated or err.truncated
                ),
                out.finish(),
                err.finish(),
            )
        return state == "succeeded"

    async def schedule(self) -> None:
        limit = asyncio.Semaphore(self.plan.workers)

        async def limited(i: int) -> None:
            async with limit:
                await self.worker(i)

        try:
            if self.plan.mode == "sequential":
                for i in range(len(self.jobs)):
                    if not await self.worker(i):
                        break
            else:
                await asyncio.gather(*(limited(i) for i in range(len(self.jobs))))
        except asyncio.CancelledError:
            self.interrupted = True

    def persist(self) -> tuple[int, View]:
        children = [
            job
            or (
                self.record(self.plan.tasks[i].operation, _now(), self.elapsed(), None, "skipped"),
                "",
                "",
            )
            for i, job in enumerate(self.jobs)
        ]
        failed = any(item.exit_code != 0 for item, _, _ in children)
        code = 130 if self.interrupted else 6 if failed else 0
        parent = self.record(
            "merge",
            self.started,
            0,
            code,
            "interrupted" if self.interrupted else "failed" if failed else "succeeded",
            any(item.truncated for item, _, _ in children),
            parent=True,
        )
        store = self.refs.store
        journal = children if self.plan.save_output else [(r, "", "") for r, _, _ in children]
        try:
            saved = store.save(
                parent,
                self.plan.save,
                self.plan.replace,
                output=("", ""),
                children=journal,
                alias_guard=self.alias_guard,
            )
        except RefError as exc:
            if exc.code != "duplicate_alias":
                raise
            saved = store.save(parent, None, output=("", ""), children=journal)
            code = code or 6
        records = store.capture_output(parent)[2]
        data = describe(saved)
        data["items"] = [
            {**describe(record), "stdout": job[1], "stderr": job[2]}
            for record, job in zip(records, children, strict=True)
        ]
        if self.plan.save and len(saved.aliases) < 2:
            data["warning"] = "Name claimed during execution. Saved by number only."
        return code, data


def execute(
    refs: References,
    plan: ExecutionPlan,
    confirm: Callable[[ExecutionPlan], bool],
    emit: Emit | None,
) -> tuple[int, View]:
    if plan.blocked:
        raise RefError("merge_conflict", "Parallel tasks conflict. Review --dry-run.", 5)
    digest = plan.digest
    if plan.approval:
        if not confirm(plan):
            raise RefError("approval_refused", "Execution requires interactive approval.", 5)
        if plan.digest != digest or time.monotonic() >= plan.expires:
            raise RefError("approval_expired", "The plan changed or expired.", 5)
    run = Run(refs, plan, emit)
    try:
        asyncio.run(run.schedule())
    except KeyboardInterrupt:
        run.interrupted = True
    return run.persist()
