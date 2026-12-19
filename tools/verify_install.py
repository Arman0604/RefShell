"""Install both distributions into fresh environments outside the checkout."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = """
import importlib.util
import importlib.metadata as metadata
import sys
from pathlib import Path
import refshell
assert Path(refshell.__file__).is_relative_to(sys.prefix)
assert metadata.version('refshell')==sys.argv[2]
for name,group in [('openai','ai'),('langgraph','ai'),('watchdog','track'),('boto3','aws')]:
    assert name not in sys.modules
    assert (importlib.util.find_spec(name) is not None)==(group in sys.argv[1])
from refshell.core.storage import MIGRATIONS
assert all((Path(refshell.__file__).parent/'migrations'/name).is_file() for name in MIGRATIONS)
"""


def verify(folder, offline):
    (wheel,) = folder.glob("*.whl")
    (source,) = folder.glob("*.tar.gz")
    version = wheel.name.split("-")[1]
    matrix = [
        (wheel, ""),
        (source, ""),
        (wheel, "ai"),
        (wheel, "track"),
        (wheel, "ai,track"),
        (wheel, "aws"),
        (wheel, "ai,track,aws"),
    ]
    for artifact, extra in matrix:
        with tempfile.TemporaryDirectory(prefix="ref install ") as scratch:
            root = Path(scratch)
            env = root / "venv"
            py = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

            def run(*args, cwd=root):
                subprocess.run(list(args), cwd=cwd, check=True, timeout=240)

            options = ["-c", ROOT / "constraints-dev.txt"]
            if "ai" in extra:
                options += ["-c", ROOT / "constraints-ai.txt"]
            spec = str(artifact) + (f"[{extra}]" if extra else "")
            if offline:
                uv = ["uv", "--cache-dir", ROOT / ".cache/uv", "--offline"]
                run(*uv, "venv", "--python", sys.executable, env)
                install = [*uv, "pip", "install", "--link-mode", "copy", "--python", py]
                if artifact == source:
                    run(*install, *options, "setuptools", "wheel")
                    options += ["--no-build-isolation"]
                run(*install, *options, spec)
                run(*uv, "pip", "check", "--python", py)
            else:
                run(sys.executable, "-m", "venv", env)
                run(py, "-m", "pip", "install", "--upgrade", "pip>=26.2")
                run(py, "-m", "pip", "install", *options, spec)
                run(py, "-m", "pip", "check")
            run(py, "-I", "-c", CHECK, extra, version)
            if not extra:
                run(py, "-I", ROOT / "tests/smoke_install.py")
            else:
                replay = [py, "-I", ROOT / "examples/demo-project/replay.py"]
                if "ai" in extra:
                    replay.append("--simulated")
                run(*replay)
            print("Verified", artifact.name, extra or "core", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--offline", action="store_true", help="Use a populated local uv cache")
    args = parser.parse_args()
    verify(args.folder.resolve(), args.offline)
