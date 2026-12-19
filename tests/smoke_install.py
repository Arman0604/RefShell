"""Run with an installed interpreter, independent of pytest or the source tree."""

import json
import os
import subprocess
import sys
import sysconfig
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory


def smoke() -> None:
    executable = Path(sysconfig.get_path("scripts")) / ("ref.exe" if os.name == "nt" else "ref")
    with TemporaryDirectory(prefix="ref smoke ") as folder:
        cwd = Path(folder)
        home = cwd / "user data"
        env = dict(os.environ, REFSHELL_HOME=str(home), PATH=str(cwd / "no-tools"))
        env.pop("PYTHONPATH", None)

        def run(*args: str, module: bool = False, directory: Path = cwd) -> str:
            command = [sys.executable, "-I", "-m", "refshell"] if module else [str(executable)]
            result = subprocess.run(
                [*command, *args],
                cwd=directory,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            assert not result.stderr, result.stderr
            assert "\x1b" not in result.stdout
            return result.stdout.strip()

        help_text = run("--help")
        assert "doctor" in help_text and help_text == run("--help", module=True)
        assert run("--version") == run("--version", module=True) == version("refshell")
        assert "Docker" in run("doctor")
        assert "ref>" in run("shell", "--help")
        assert "ref list" in run("ask", "saved refs", "--dry-run")
        for module in (False, True):
            response = json.loads(run("--json", "doctor", module=module))
            assert response["ok"]
            checks = {c["name"]: c["status"] for c in response["data"]["checks"]}
            assert checks["Git"] == checks["Docker"] == "missing"
            assert checks["openai"] == checks["langgraph"] == checks["watchdog"] == "missing"
        assert not home.exists()

        project = cwd / "sample project"
        project.mkdir()
        other = cwd / "other"
        other.mkdir()
        (project / "file.txt").write_text("example")
        saved = json.loads(run("--json", "pin", "sample project", "--as", "Project"))
        assert saved["data"]["aliases"] == ["@1", "@Project"]
        interpreted = json.loads(run("--json", "ask", "Give me an explanation of @1", "--dry-run"))
        assert interpreted["data"]["steps"][0]["operation"] == "inspect"
        show = json.loads(run("--json", "show", "@project.path", module=True, directory=other))
        assert Path(show["data"]["value"]) == project.resolve()
        run("ls", "@1", "--save", "files", directory=other)
        run("pin", "tool:" + sys.executable, "--as", "py")
        child = json.loads(
            run(
                "--json",
                "run",
                "--",
                "@py.path",
                "-c",
                "import sys; print(sys.argv[1])",
                "@files[0].name",
                directory=other,
            )
        )
        assert child["data"]["stdout"].strip() == "file.txt"
        assert child["data"]["exit_code"] == 0
        # Every call is a fresh process. Use two working directories and both entry points.
        run("tag", "@files[0]", "Review")
        run("note", "@files[0]", "Read before editing")
        run("meta", "set", "@files[0]", "owner", "team-a")
        snapshot = json.loads(
            run(
                "--json",
                "select",
                "--type",
                "file",
                "--name",
                "*.txt",
                "--save",
                "selected",
                directory=other,
            )
        )
        item = snapshot["data"]["items"][0]
        assert item["tags"] == ["Review"] and item["metadata"] == {"owner": "team-a"}
        assert item["note"] == "Read before editing"
        run("group", "create", "reviewFiles", "--from", "@selected")
        by_number = json.loads(
            run("--json", "show", item["aliases"][0], module=True, directory=other)
        )
        assert by_number["data"] == item
        result = json.loads(run("--json", "inspect", "#review", module=True))
        assert result["data"]["items"] == [item]
        run("untag", "@files[0]", "review")
        assert json.loads(run("--json", "find", "--tag", "review"))["data"]["items"] == []
        check = json.loads(run("--json", "inspect", "@reviewFiles", directory=other))["data"]
        assert check["member_ids"] == [item["resource_id"]]
        assert check["items"][0]["tags"] == []
        assert (project / "file.txt").read_text() == "example"
        captured = json.loads(
            run("--json", "capture", "@saved", "--", "@py.path", "--version", directory=other)
        )
        assert captured["data"]["exit_code"] == 0
        stored = json.loads(run("--json", "inspect", "@saved", module=True))["data"]
        assert "Python" in stored["stdout"] and Path(stored["cwd"]) == other.resolve()
        assert (home / "store" / "refshell.sqlite3").is_file()
        assert not list(other.iterdir())
        print(f"Installed CLI passed on Python {sys.version.split()[0]} ({Path(sys.prefix).name})")


if __name__ == "__main__":
    smoke()
