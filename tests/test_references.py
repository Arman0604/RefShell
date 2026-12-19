import os
import socket
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from refshell import cli
from refshell.adapters import browser, launch


def test_pin_and_replace(ref, tmp_path, monkeypatch):
    folder = tmp_path / "demo café 你好"
    folder.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(tmp_path)
    first = ref("pin", folder.name, "--as", "Project")
    assert first["aliases"] == ["@1", "@Project"]
    assert first["kind"] == "directory"
    ref("pin", "@1", "--as", "backup")
    monkeypatch.chdir(other)
    assert ref("show", "@PROJECT.path") == {"value": str(folder.resolve())}
    assert ref("pin", other, "--as", "project", status=2) == "duplicate_alias"
    new = ref("pin", other, "--as", "project", "--replace")
    assert new["aliases"] == ["@2", "@project"]
    assert ref("show", "@backup")["resource_id"] == first["resource_id"]
    assert ref("show", "@1")["path"] == str(folder.resolve())
    assert ref("show", "@Project") == new
    assert len(ref("list")["items"]) == 2
    assert ref("list", "--offset", 1, "--limit", 1)["items"] == [new]
    ref("forget", "@project")
    assert ref("show", "@project", status=3) == "missing_reference"
    assert ref("show", "@2")["aliases"] == ["@2"]
    ref("forget", "@2")
    assert other.is_dir()
    assert ref("pin", other)["aliases"] == ["@3"]


def test_live_metadata_and_stale_identity(tmp_path, ref):
    path = tmp_path / "demo's file.txt"
    assert ref("pin", path, status=3) == "missing_target"
    path.write_bytes(b"1")
    ref("pin", path, "--as", "doc")
    path.write_bytes(b"new content")
    assert ref("show", "@doc.size") == {"value": 11}
    assert "modified_at" in ref("inspect", "@doc")["properties"]
    assert ref("show", "@doc.__class__", status=2) == "invalid_reference"
    assert ref("show", "@doc.inode", status=2) == "unknown_property"
    path.rename(tmp_path / "original")
    path.write_bytes(b"new content")
    for command in ("show", "inspect", "open"):
        assert ref(command, "@doc", status=3) == "stale_reference"
    assert ref("list")["items"][0]["status"] == "stale"
    assert ref("pin", path, "--as", "doc", "--replace")["aliases"] == ["@2", "@doc"]
    path.unlink()
    assert ref("show", "@doc", status=3) == "stale_reference"
    ref("forget", "@doc")


@pytest.mark.parametrize(
    "token",
    [
        "abc",
        "@",
        "@0",
        "@01",
        "@9a",
        "@a[01]",
        "@a[-1]",
        "@a.x.y",
        "@a;whoami",
        "@x[2][1]",
        "@a' OR 1=1 --",
        "@" + "a" * 65,
    ],
)
def test_grammar(ref, token):
    assert ref("show", token, status=2) == "invalid_reference"


@pytest.mark.parametrize("alias", ["2", "-demo", "@@alias", "a.b", "a'b", "name with spaces"])
def test_bad_alias(ref, alias, tmp_path):
    assert ref("pin", tmp_path, "--as", alias, status=2) == "invalid_alias"
    assert ref("list")["items"] == []


@pytest.mark.parametrize(
    "url",
    [
        "ftp://test.org",
        "file:///x",
        "https://a:b@example.org",
        "https://@example.org",
        "http:///path",
        "http://bad host",
        "https://example.org:99999",
        "https://example.org\\@example.org",
        "https://%65xample.org",
        "http://[invalid",
    ],
)
def test_bad_url(ref, url, isolated_home):
    assert ref("pin", url, status=2) == "invalid_url"
    assert not isolated_home.exists()


def test_pin_url_offline_and_open(ref, monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("unexpected network"))
    mock = Mock(return_value=True)
    monkeypatch.setattr(browser.webbrowser, "open", mock)
    url = "https://example.org/some?q=1&test=2"
    ref("pin", url, "--as", "docs")
    assert ref("show", "@docs.host") == {"value": "example.org"}
    assert ref("inspect", "@docs")["url"] == url
    mock.assert_not_called()
    assert "request" in ref("open", "@docs")["status"]
    mock.assert_called_once_with(url)
    mock.return_value = False
    assert ref("open", "@docs", status=4) == "browser_unavailable"


@pytest.mark.parametrize(
    "command", ["pin", "list", "show", "inspect", "open", "ls", "forget", "run"]
)
def test_command_help(command, ref, isolated_home):
    assert f"ref {command}" in ref(command, "--help")["help"]
    assert not isolated_home.exists()


def test_plain_and_rich_listing(tmp_path, capsys, monkeypatch):
    def text(*args):
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        assert cli.main() == 0
        return capsys.readouterr().out

    assert "No items" in text("list")
    assert "@demo" in text("pin", str(tmp_path), "--as", "demo")
    assert text("show", "@demo.path").strip() == str(tmp_path.resolve())
    assert "@demo" in text("list")
    assert "count" in text("ls", str(tmp_path), "--save", "contents")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("COLUMNS", "140")
    assert "Aliases" in text("list")


def test_pin_number_and_forget_keep_other_names(ref, tmp_path):
    ref("pin", tmp_path, "--as", "Demo")
    ref("pin", "@1", "--as", "Mirror")
    ref("forget", "@1")
    assert ref("show", "@Demo")["aliases"] == ["@Demo", "@Mirror"]
    assert ref("pin", "@Mirror", "--as", "Third")["aliases"] == ["@2", "@Demo", "@Mirror", "@Third"]
    assert ref("show", "@1", status=3) == "missing_reference"


def test_refuse_relative_editor(ref, tmp_path, isolated_home):
    ref("pin", tmp_path, "--as", "demo")
    (isolated_home / "config.toml").write_text("editor = './fake'")
    assert ref("open", "@demo", status=5) == "unsafe_launcher"


def test_snapshot(ref, tmp_path):
    folder = tmp_path / "src"
    folder.mkdir()
    (folder / "z").mkdir()
    (folder / "alpha").touch()
    ref("pin", folder, "--as", "src")
    assert len(ref("ls", "@src")["items"]) == 2
    assert len(ref("list")["items"]) == 1
    listing = ref("ls", "@src", "--save", "@files")
    assert listing["collection"]["count"] == 2
    assert [r["name"] for r in listing["items"]] == ["alpha", "z"]
    (folder / "aaa").touch()
    assert ref("show", "@files[0]") == listing["items"][0]
    assert ref("show", "@files[1].name") == {"value": "z"}
    assert ref("show", "@files[2]", status=3) == "missing_member"
    assert ref("show", "@files.count") == {"value": 2}
    assert ref("inspect", "@files")["member_ids"] == [r["resource_id"] for r in listing["items"]]
    assert ref("forget", "@files[0]", status=2) == "invalid_alias"
    assert ref("open", "@files", status=2) == "unsupported_open"
    assert ref("ls", folder, "--save", "files", status=2) == "duplicate_alias"
    ref("ls", folder, "--save", "files", "--replace")
    assert ref("show", "@files.count") == {"value": 3}
    assert ref("show", "@2.count") == {"value": 2}


def test_editor_argv(ref, tmp_path, isolated_home, monkeypatch):
    folder = tmp_path / "demo project"
    folder.mkdir()
    ref("pin", folder, "--as", "project")
    (isolated_home / "config.toml").write_text(f"editor = '{sys.executable}'", encoding="utf-8")
    popen = Mock()
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    assert "request" in ref("open", "@project")["status"]
    argv = popen.call_args.args[0]
    assert Path(argv[0]).samefile(sys.executable)
    assert argv[1:] == [str(folder.resolve())]
    assert popen.call_args.kwargs["shell"] is False


def test_windows_launchers(ref, tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("Windows shims")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    (bin_dir / "code.cmd").touch()
    (bin_dir / "npm.cmd").touch()
    ref("pin", tmp_path, "--as", "project")
    assert ref("open", "@project", status=5) == "unsafe_launcher"
    assert ref("run", "--", "npm", "--version", status=5) == "unsafe_launcher"
    assert ref("pin", "tool:" + str(bin_dir / "code.cmd"), status=5) == "unsafe_launcher"
    native = tmp_path / "Code.exe"
    native.touch()
    popen = Mock()
    monkeypatch.setattr(launch.subprocess, "Popen", popen)
    ref("open", "@project")
    assert popen.call_args.args[0] == [
        str(native.resolve()),
        "--reuse-window",
        str(tmp_path.resolve()),
    ]
    (bin_dir / "node.exe").touch()
    script = bin_dir / "node_modules/npm/bin/npm-cli.js"
    script.parent.mkdir(parents=True)
    script.touch()
    launcher, args = launch.command("npm")
    assert Path(launcher.path) == bin_dir / "node.exe"
    assert args == [str(script)]


@pytest.mark.parametrize("width", [46, 128])
def test_pin_confirmation(tmp_path, monkeypatch, capsys, width):
    from rich.console import Console
    from rich.text import Text

    from refshell import console

    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(
        console, "Console", lambda **kw: Console(width=width, legacy_windows=False, **kw)
    )

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["ref", *args])
        assert cli.main() == 0
        return Text.from_ansi(capsys.readouterr().out).plain

    path = tmp_path / "[red]totals.py"
    path.write_bytes(b"x" * 42)
    result = run("pin", str(path), "--as", "totals")
    assert max(map(len, result.splitlines())) <= width
    assert "Resource Saved" in result and "42 B" in result and "Available" in result
    assert "Not collected" in result and "git.lastCommit" not in result
    assert "open @totals" in result and "enrich @totals --with git.status" in result
    compact = result.translate(str.maketrans("", "", " \n|\u2502"))
    assert "[red]totals.py" in compact
    assert "Resource Saved" not in run("show", "@totals")
    again = run("pin", "@totals", "--as", "@backup")
    assert "inspect @backup" in again and "@totals" in again
    folder = run("pin", str(tmp_path))
    assert "ls @2" in folder and "enrich @" not in folder


def test_pin_saved_observations(monkeypatch, capsys, ref, tmp_path):
    from rich.text import Text

    from refshell.console import Output

    path = tmp_path / "totals.py"
    path.touch()
    view = ref("pin", path, "--as", "totals")
    view["tags"] = ["review"]
    view["enrichments"] = {
        "git.status": {"value": {"state": "untracked"}},
        "git.lastCommit": {"value": None},
    }
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    Output().pinned(view, "totals")
    output = Text.from_ansi(capsys.readouterr().out).plain
    assert (
        "review" in output
        and "git.status: untracked" in output
        and "git.lastCommit: none" in output
    )
    Output(plain=True).pinned(view, "totals")
    assert "Resource Saved" not in capsys.readouterr().out
