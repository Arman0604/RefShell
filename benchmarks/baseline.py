"""Reproducible local loads. Timed calls exclude fixture preparation and tracing."""

import asyncio
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path

from refshell.core.config import load_settings
from refshell.core.models import CommandResult, Reference
from refshell.core.references import References
from refshell.core.storage import _execution, _register
from refshell.execution import plans, runner
from refshell.graph.evidence import Graph
from refshell.graph.queries import paths
from refshell.timeline.events import Coverage, Timeline, Window
from refshell.timeline.service import _executions

N = 10_000


def measure(label, fn, reps):
    fn()
    samples = []
    for _ in range(reps):
        start = time.perf_counter()
        fn()
        samples.append(1000 * (time.perf_counter() - start))
    tracemalloc.start()
    fn()
    peak = tracemalloc.get_traced_memory()[1] / 1048576
    tracemalloc.stop()
    print(
        f"| {label} | {reps} | {statistics.median(samples):.2f} | "
        f"{sorted(samples)[math.ceil(0.95 * reps) - 1]:.2f} | {peak:.2f} |",
        flush=True,
    )


def main(root):
    os.environ["REFSHELL_HOME"] = str(root / "home")
    refs = References(load_settings())
    store = refs.store
    end = datetime(2026, 1, 1, tzinfo=UTC)
    with store.connect(write=True) as db:
        for i in range(N):
            stamp = (end - timedelta(seconds=i)).isoformat()
            item = CommandResult(
                cwd=str(root),
                started_at=stamp,
                ended_at=stamp,
                duration_ms=0,
                exit_code=0,
                truncated=False,
                operation="capture",
            )
            _register(db, item, stamp)
            _execution(db, item, "", "")
    print(
        f"{platform.system()} {platform.release()}, {platform.machine()}, "
        f"{platform.processor()}, {os.cpu_count()} logical CPUs, "
        f"Python {platform.python_version()}\n"
    )
    print(
        "| Scenario | Runs | Median ms | p95 ms | Peak Python MiB |\n"
        "| --- | ---: | ---: | ---: | ---: |"
    )
    measure("Lookup @9999", lambda: store.lookup(Reference.parse("@9999")), 100)
    measure("List 50 at offset 5000", lambda: store.records(50, 5000), 20)

    def startup():
        subprocess.run(
            [sys.executable, "-I", "-m", "refshell", "--version"],
            cwd=root,
            check=True,
            timeout=30,
            stdout=subprocess.DEVNULL,
        )

    measure("CLI version in new process", startup, 7)

    def window():
        report = Timeline(
            window=Window(start=end - timedelta(seconds=59), end=end),
            coverage=Coverage(target=str(root)),
        )
        _executions(store, report)
        assert len(report.events) == 60

    measure("Execution window of 60 seconds", window, 20)

    graph = Graph(
        "fixture",
        "demo",
        end.isoformat(),
        {
            str(i): dict(resource_id=str(i), kind="compose_service", label=f"s{i}", aliases=[])
            for i in range(N)
        },
        [
            dict(
                src_id=str(i),
                dst_id=str((i * 3 + j) % N),
                status="declared",
                operational=True,
                relation="depends_on",
                edge_id=f"{i}-{j}",
                evidence=[],
                original_status="declared",
                observed_at=end.isoformat(),
                expires_at=end.isoformat(),
            )
            for i in range(N)
            for j in (1, 2, 3)
        ],
        [],
    )

    def traverse():
        assert paths(graph, "0", reverse=False, depth=10)["count"] == N - 1

    measure("Graph traversal", traverse, 7)
    # Only fixed fixture children. This does not grant unknown scripts a parallel CLI policy.
    rows = [[sys.executable, "-I", "-c", "import time;time.sleep(0.20)"] for _ in range(2)]

    def run(mode):
        plan = plans.plan(refs, rows, "sequential", 1, 10, root, False, None, False, False)
        if mode == "parallel":
            plan = plan.model_copy(update={"mode": "parallel", "workers": 2})
        job = runner.Run(refs, plan, None)
        asyncio.run(job.schedule())
        code, data = job.persist()
        assert code == 0
        a, b = data["items"]
        overlap = max(a["start_ms"], b["start_ms"]) < min(a["end_ms"], b["end_ms"])
        assert overlap == (mode == "parallel")

    for mode in ("sequential", "parallel"):
        measure("Two 200 ms children, " + mode, lambda m=mode: run(m), 7)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="refshell-bench-") as folder:
        main(Path(folder))
