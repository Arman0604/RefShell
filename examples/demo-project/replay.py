"""Run the README demonstration with isolated data, no network and no editor."""

import argparse
import asyncio
import json
import os
import shlex
import shutil
import subprocess
import sysconfig
import tempfile
import time
from pathlib import Path

STEPS = [
    "pin totals.py --as totals",
    "show '@totals.name'",
    "capture '@test' -- python -B check.py",
    "resolve '@test' --type file --save failedFiles",
    "follow '@totals' --to repository --save repo",
    "enrich '@totals' --with git.status,git.lastCommit",
    "tag '@totals' review",
    "find --tag review",
    "merge 'ls src' 'ls tests' --parallel --save listings",
    "graph discover --project . --no-runtime",
    "dependencies service:backend --project .",
    "ai impact 'docker compose stop database' --project .",
    "merge 'ls generated' 'mkdir generated' --parallel --ai --dry-run",
    "timeline . --last 1h --all",
    "ask 'totals details' --dry-run",
    "ask 'open them' --dry-run",
    "ask 'delete project' --dry-run",
]


def demo(root):
    project = root / "project"
    shutil.copytree(
        Path(__file__).parent / "source", project, ignore=shutil.ignore_patterns("__pycache__")
    )
    for folder in ("src", "tests"):
        (project / folder).mkdir()
    shutil.copy(project / "totals.py", project / "src")
    shutil.copy(project / "check.py", project / "tests")
    scripts = Path(sysconfig.get_path("scripts"))
    exe = scripts / ("ref.exe" if os.name == "nt" else "ref")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("GIT_", "REFSHELL_", "OPENAI_", "GROQ_", "LANGSMITH_", "LANGCHAIN_", "PYTHON")
        )
    }
    env.update(
        REFSHELL_HOME=str(root / "data"),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        PYTHONUTF8="1",
        PATH=str(scripts) + os.pathsep + os.environ["PATH"],
    )

    def run(argv):
        return subprocess.run(
            argv,
            cwd=project,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=45,
        )

    git = shutil.which("git")
    if not git or not exe.is_file():
        raise SystemExit("Install Git and run with the Python environment containing RefShell.")
    for command in [["init", "-q"], ["add", "."], ["commit", "-qm", "Add totals demo"]]:
        run(
            [
                git,
                "-c",
                "user.name=Demo",
                "-c",
                "user.email=demo@example.org",
                "-c",
                "core.hooksPath=" + os.devnull,
                *command,
            ]
        ).check_returncode()
    frames = []
    for step in STEPS:
        start = time.monotonic()
        result = run([str(exe), *shlex.split(step)])
        elapsed = time.monotonic() - start
        text = result.stdout.replace(str(project), "<project>").replace(str(root), "<demo>")
        text = text.replace(str(project).replace("\\", "/"), "<project>")
        text = text.replace(str(scripts), "<scripts>")
        if str(Path.home()).casefold() in text.casefold():
            raise RuntimeError("Unmasked personal path in demonstration")
        print("$ ref " + step, flush=True)
        print(text, flush=True)
        expected = 1 if step.startswith("capture") else 2 if "delete project" in step else 0
        if result.returncode != expected:
            raise RuntimeError(f"Unexpected status {result.returncode} for {step}")
        frames.append(dict(command="ref " + step, output=text, seconds=elapsed, code=expected))
    if (project / "generated").exists() or not (project / "totals.py").is_file():
        raise RuntimeError("Preview had unexpected effects")
    return frames


async def simulated():
    from refshell.ai.contracts import IntentChoice
    from refshell.ai.intent import classify

    class Recorded:
        async def ask(self, schema, payload):
            assert schema is IntentChoice and json.loads(payload)["resources"] == {"R1": "file"}
            return {"operation": "inspect", "resource_id": "R1"}

    choice = await classify(
        Recorded(), json.dumps({"request": "Tell me about R1", "resources": {"R1": "file"}})
    )
    print("Simulated provider, no network", choice.model_dump_json())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", type=Path)
    parser.add_argument("--simulated", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ref-demo-") as temp:
        frames = demo(Path(temp))
    if options.simulated:
        asyncio.run(simulated())
    if options.record:
        options.record.write_text(json.dumps(frames, indent=2), encoding="utf-8")
