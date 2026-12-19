import sys
from pathlib import Path

import pytest

from refshell.adapters import filesystem as fs
from refshell.core.config import load_settings
from refshell.core.models import RefError
from refshell.core.references import References
from refshell.interactive.dispatch import dispatch
from refshell.interactive.session import State


def test_offline_inspection(tmp_path, monkeypatch, capsys):
    refs = References(load_settings())
    state = State(fs.local(tmp_path))
    (tmp_path / "second.txt").touch()
    monkeypatch.setattr("refshell.ai.intent.interpret", lambda *a, **kw: pytest.fail("cloud"))
    assert dispatch("pin . --as first", state, refs) == 0
    assert dispatch("pin second.txt --as repo", state, refs) == 0
    capsys.readouterr()
    for phrase in (
        "inspect @2",
        "please inspect @2",
        "just inspect @2 now",
        "inspect @2 now",
        "When you get a chance, examine @2 for me.",
        "About @repo, what information is available?",
        "Could you describe (@repo) briefly?",
        "Please inspect it for me",
        "Please inspect @repo, it matters.",
        "please inpect @2",
        "you have to inspect @2",
        "You need to inspect @repo.",
        "can you inspect @repo?",
        "Could you please inspect '@2'?",
    ):
        assert dispatch(phrase, state, refs) == 0
        assert "second.txt" in capsys.readouterr().out
    assert dispatch("please inspect", state, refs) == 0
    assert "Which saved resource" in capsys.readouterr().out
    for phrase in ("please do not inspect @2", "inspect @2 and open it", "inspect @1 or @2"):
        assert dispatch(":ask " + phrase, state, refs) == 0
        assert "second.txt" not in capsys.readouterr().out
    with pytest.raises(RefError):
        dispatch("please inspect @999", state, refs)


def test_dispatch(tmp_path, monkeypatch, capsys):
    root = tmp_path / "two words"
    root.mkdir()
    refs = References(load_settings())
    state = State(fs.local(root))
    before = Path.cwd()
    monkeypatch.setenv("GROQ_API_KEY", "SENTINEL")

    def call(line):
        return dispatch(line, state, refs)

    assert call("pin . --as project") == 0
    assert refs.expand("@project.path") == str(root)
    assert call("ref show @1.path") == 0
    assert call('mkdir "café folder"') == 0 and (root / "café folder").is_dir()
    assert call("ls") == 0
    assert call("ref ls . --save files") == 0
    assert refs.expand("@files[0]") == str(root / "café folder")
    refs.pin("tool:" + sys.executable, "py", False)
    assert (
        call(
            """@py -c "import os,sys;print(os.getcwd(),sys.argv[1:],os.getenv('GROQ_API_KEY'))" """
            "@project.path @@name a@b --"
        )
        == 0
    )
    out = capsys.readouterr().out
    assert str(root) in out and "'@name', 'a@b', '--'" in out and "SENTINEL" not in out
    assert call("""@py -c "import sys;sys.exit(4)" """) == 4
    assert call("list") == 0 and Path.cwd() == before
    assert call("help pin") == 0
    with pytest.raises(RefError, match="help COMMAND"):
        call("help run -- @py --version")
    for s in (
        "ref shell",
        "pin . --az bad",
        "@py @missing",
        "@py @files",
        "@py @project.bad",
        "@py -i",
        "git status && python",
    ):
        with pytest.raises(RefError):
            call(s)
    assert fs.session_directory.get() is None
