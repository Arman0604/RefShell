"""Fail closed on unexpected package contents. Read archives without extracting."""

import hashlib
import re
import sys
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
PACKAGE = f"refshell-{VERSION}"
PRIVATE = re.compile(
    rb"(?i)(?:gsk_[a-z0-9]{32,}|sk-(?:proj-)?[a-z0-9_-]{36,}|"
    rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|"
    rb"[\w]+://[^\s/:]+:[^\s/@]+@|[a-z]:[\\/]Users[\\/][^\\/\s]+[\\/]|"
    rb"/(?:home|Users)/[a-z0-9_.-]+/)"
)
# Deliberately invalid credentials exercise URL rejection. Match only the
# exact fixture and source file, including when scanning this checker itself.
FIXTURE_URLS = {
    "tests/test_ai.py": (b"https://" + b"user:{SECRET}@database", b"https://" + b"user:pw@redis"),
    "tests/test_references.py": (b"https://" + b"a:b@example.org",),
}
COMMON = {
    "LICENSE",
    "PKG-INFO",
    "pyproject.toml",
    "setup.cfg",
    "MANIFEST.in",
    "README.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "constraints-dev.txt",
    "constraints-ai.txt",
}
META = {
    "PKG-INFO",
    "SOURCES.txt",
    "dependency_links.txt",
    "entry_points.txt",
    "requires.txt",
    "top_level.txt",
}
INFO = {"METADATA", "RECORD", "WHEEL", "entry_points.txt", "top_level.txt", "licenses/LICENSE"}
PATTERNS = (
    "docs/commands.md",
    "docs/development.md",
    "docs/shell.md",
    "docs/release.md",
    "docs/demo.gif",
    "docs/architecture.md",
    "examples/resolve_demo/*.py",
    "examples/graph_demo/*.yaml",
    "examples/graph_demo/*.js",
    "examples/graph_demo/*.json",
    "examples/merge_demo/*.cjs",
    "examples/merge_demo/*.yaml",
    "examples/merge_demo/*.json",
    "examples/demo-project/*.py",
    "examples/demo-project/*.md",
    "examples/demo-project/source/*.py",
    "examples/demo-project/source/*.yaml",
    "tests/*.py",
    "tests/fixtures/intent_cases.json",
    "benchmarks/*.py",
    "tools/*.py",
)


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def files(archive):
    if archive.suffix == ".whl":
        with zipfile.ZipFile(archive) as bundle:
            for file in bundle.infolist():
                require((file.external_attr >> 16) & 0o170000 in (0, 0o100000), file.filename)
                require(file.file_size <= 4_000_000, file.filename)
                yield file.filename, bundle.read(file)
    else:
        with tarfile.open(archive, "r:gz") as source:
            for member in source:
                require(
                    member.name.split("/")[0] == PACKAGE and ".." not in member.name.split("/"),
                    member.name,
                )
                if member.isdir():
                    continue
                require(member.isfile() and member.size <= 4_000_000, member.name)
                stream = source.extractfile(member)
                require(stream is not None, member.name)
                yield member.name.removeprefix(PACKAGE + "/"), stream.read()


def inspect(archive):
    wheel = archive.suffix == ".whl"
    prefix = PACKAGE + ".dist-info/" if wheel else "src/refshell.egg-info/"
    expected = {prefix + f for f in (INFO if wheel else META)}
    if not wheel:
        expected.update(COMMON)
        expected.update(
            file.relative_to(ROOT).as_posix() for pattern in PATTERNS for file in ROOT.glob(pattern)
        )
    modules = {
        file.relative_to(ROOT / "src").as_posix(): file
        for pattern in (
            "**/*.py",
            "migrations/*.sql",
            "interactive/english.vec",
            "interactive/MINILM-LICENSE.txt",
        )
        for file in (ROOT / "src/refshell").glob(pattern)
    }
    expected.update(("" if wheel else "src/") + name for name in modules)
    seen = set()
    for name, content in files(archive):
        require(
            name in expected and name not in seen and PurePosixPath(name).as_posix() == name, name
        )
        seen.add(name)
        if name.endswith(".gif"):
            require(content.startswith(b"GIF8"), name)
        else:
            scan = content
            for fixture in FIXTURE_URLS.get(name, ()):
                scan = scan.replace(fixture, b"<fixture>")
            require(
                b"\0" not in content and not PRIVATE.search(scan),
                f"Review sensitive or binary content in {name}",
            )
        path = name.removeprefix("src/")
        if path in modules:
            require(
                content.replace(b"\r\n", b"\n")
                == modules[path].read_bytes().replace(b"\r\n", b"\n"),
                name,
            )
        if name in ("PKG-INFO", prefix + "METADATA"):
            meta = BytesParser().parsebytes(content)
            require(meta["Name"] == "refshell" and meta["Version"] == VERSION, name)
            require(set(meta.get_all("Provides-Extra", [])) == {"track", "ai", "dev", "aws"}, name)
        if name == prefix + "entry_points.txt":
            require(b"ref = refshell.cli:main" in content, name)
    require(not expected - seen, sorted(expected - seen))
    print(f"Checked {len(seen)} files in {archive.name}")


def main(folder):
    artifacts = [folder / (PACKAGE + tail) for tail in (".tar.gz", "-py3-none-any.whl")]
    require(
        set(folder.iterdir()) == set(artifacts),
        "Use a fresh distribution directory with exactly two archives.",
    )
    for archive in artifacts:
        inspect(archive)
    checksums = "".join(
        f"{hashlib.sha256(a.read_bytes()).hexdigest()}  {a.name}\n" for a in artifacts
    )
    print(checksums, end="")
    (folder.parent / "SHA256SUMS").write_bytes(checksums.encode("ascii"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
