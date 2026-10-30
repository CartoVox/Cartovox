"""Cross-platform safeguards for text files read and written by the app."""

from __future__ import annotations

import ast
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: Directories under `desktop/` that hold something other than our source.
#:
#: `dist` is where a freeze lands, and a frozen bundle contains every
#: dependency's Python as well as ours -- cv2 alone reads a config file
#: without an encoding. Scanning it made this test fail for anyone who had
#: built the app, and pass for everyone who had not, while saying nothing
#: either way about the code that ships. Whether a vendored library declares
#: its encodings is not ours to assert here; what we ship is.
_NOT_OUR_SOURCE = {".build", "dist", "__pycache__"}

RUNTIME_SOURCES = (
    *PROJECT_ROOT.glob("*.py"),
    *(PROJECT_ROOT / "world").rglob("*.py"),
    *(PROJECT_ROOT / "studio_routes").rglob("*.py"),
    *(
        path
        for path in (PROJECT_ROOT / "desktop").rglob("*.py")
        if not _NOT_OUR_SOURCE.intersection(path.parts)
    ),
)


def _literal_mode(call: ast.Call, position: int, default: str | None) -> str | None:
    for keyword in call.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value if isinstance(keyword.value.value, str) else None
    if len(call.args) > position and isinstance(call.args[position], ast.Constant):
        value = call.args[position].value
        return value if isinstance(value, str) else None
    return default


def _looks_like_mode(value: str) -> bool:
    """A file mode is a short run of mode letters, not a path."""
    return bool(value) and len(value) <= 3 and set(value) <= set("rwxab+t")


def _has_keyword(call: ast.Call, name: str) -> bool:
    return any(keyword.arg == name for keyword in call.keywords)


def _implicit_text_accesses(path: Path, root: Path = PROJECT_ROOT) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    failures: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        label: str | None = None
        mode: str | None = None
        if isinstance(node.func, ast.Name) and node.func.id == "open":
            label = "open"
            mode = _literal_mode(node, 1, "r")
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "open"
            and (node.args or any(keyword.arg == "mode" for keyword in node.keywords))
        ):
            # Path.open has its mode in position zero.  Restrict this check to
            # literal modes so Image.open and webbrowser.open are not mistaken
            # for filesystem text access -- and to strings that are actually
            # modes, because ZipFile.open takes a *member name* there and
            # always returns bytes, so reading "word/document.xml" as a mode
            # reported a binary read as an undeclared text one.
            mode = _literal_mode(node, 0, None)
            if mode is not None and not _looks_like_mode(mode):
                mode = None
            # ZipFile.open(info, mode="w") names its member first; Path.open
            # never takes anything but a mode there, so a non-literal first
            # argument is a binary archive member, not a text file.
            if (node.args and not isinstance(node.args[0], ast.Constant)
                    and not (isinstance(node.func.value, ast.Name)
                             and node.func.value.id == "io")):
                mode = None
            if mode is not None:
                label = "Path.open"
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "write_text":
            if not _has_keyword(node, "encoding"):
                failures.append(f"{path.relative_to(root)}:{node.lineno} write_text")
            continue
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "read_text":
            # Path.read_text(encoding) may name it in position zero; with
            # neither, Windows decodes our UTF-8 JSON as cp1252 and a name
            # like "Alfheim's gate" written with accents and a curly quote
            # raises UnicodeDecodeError or comes back garbled.
            if not node.args and not _has_keyword(node, "encoding"):
                failures.append(f"{path.relative_to(root)}:{node.lineno} read_text")
            continue
        elif (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "os"
            and node.func.attr == "fdopen"
        ):
            label = "os.fdopen"
            mode = _literal_mode(node, 1, "r")

        if label and mode and "b" not in mode and not _has_keyword(node, "encoding"):
            failures.append(f"{path.relative_to(root)}:{node.lineno} {label}({mode!r})")
    return failures


def test_runtime_text_file_accesses_declare_their_encoding():
    """Prevent Windows locale codecs from corrupting or rejecting app text."""
    failures = [
        failure
        for path in RUNTIME_SOURCES
        for failure in _implicit_text_accesses(path)
    ]
    assert not failures, "Text access must declare an encoding:\n" + "\n".join(failures)



def test_the_gate_sees_an_undeclared_read_text(tmp_path):
    """The Delta V3 scene files read their UTF-8 JSON with a bare
    ``read_text()``; the gate must name that shape and pass the declared and
    binary ones."""
    sample = tmp_path / "probe.py"
    sample.write_text(
        "from pathlib import Path\n"
        "p = Path('views.json')\n"
        "p.read_text()\n"
        "p.read_text(errors='replace')\n"
        "p.read_text(encoding='utf-8')\n"
        "p.read_text('utf-8')\n"
        "p.read_bytes()\n"
        "open(p, 'rb')\n",
        encoding="utf-8",
    )
    found = _implicit_text_accesses(sample, root=tmp_path)
    assert found == ["probe.py:3 read_text", "probe.py:4 read_text"]
