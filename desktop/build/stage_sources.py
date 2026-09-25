"""Copy the application's Python into a staging tree with the docstrings removed.

PyInstaller compiles what it is given into bytecode, and bytecode keeps every
docstring as a plain string -- in this codebase, the reasoning behind almost
every function. The installed build is compiled from this staging copy
instead of the checkout.

Each docstring is replaced in place by an empty string and padded with the
line breaks it spanned, so every other byte of the file is unchanged and
every line number in a traceback still points at the right line. The result
is checked, not trusted: its syntax tree must equal the original's with
only those strings emptied.
"""
from __future__ import annotations

import ast
import shutil
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

#: What the installed app runs, relative to the checkout.
PACKAGES = ("world", "studio_routes", "desktop")
#: Top-level modules the application imports (generate and world.override
#: write the worldbook). A module missing here is missing from the build:
#: PyInstaller only finds what is on the staging path.
SCRIPTS = ("studio.py", "generate.py", "worldbook.py")
#: Owner tools and build machinery never ship.
EXCLUDED = ("desktop/build", "desktop/installer", "desktop/.build", "desktop/dist",
            "desktop/legal", "desktop/delta_access/issuer.py")


def _docstring_nodes(tree: ast.AST) -> List[ast.Constant]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                found.append(body[0].value)
    return found


def strip_docstrings(source: str) -> str:
    """``source`` with every docstring emptied and its line count kept."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    # ast offsets are UTF-8 byte columns: edit the lines as bytes.
    encoded = [line.encode("utf-8") for line in lines]
    for node in sorted(_docstring_nodes(tree), key=lambda n: (n.lineno, n.col_offset), reverse=True):
        start_line, end_line = node.lineno - 1, node.end_lineno - 1
        head = encoded[start_line][:node.col_offset]
        tail = encoded[end_line][node.end_col_offset:]
        spanned = end_line - start_line
        replacement = head + b"''" + b"\n" * spanned + tail
        encoded[start_line:end_line + 1] = [replacement]
    return b"".join(encoded).decode("utf-8")


def _emptied(tree: ast.AST) -> str:
    for node in _docstring_nodes(tree):
        node.value = ""
    return ast.dump(tree)


def verify_stripped(original: str, stripped: str) -> None:
    after = ast.parse(stripped)
    if any(node.value for node in _docstring_nodes(after)):
        raise RuntimeError("A docstring survived")
    if _emptied(ast.parse(original)) != _emptied(after):
        raise RuntimeError("Removing docstrings changed more than the docstrings")
    if original.count("\n") != stripped.count("\n"):
        raise RuntimeError("Removing docstrings moved line numbers")


def _files(root: Path) -> Iterable[Tuple[Path, str]]:
    for package in PACKAGES:
        for path in sorted((root / package).rglob("*")):
            relative = path.relative_to(root).as_posix()
            if (not path.is_file() or "__pycache__" in path.parts
                    or any(relative == item or relative.startswith(item + "/") for item in EXCLUDED)
                    or path.name == ".DS_Store"):
                continue
            yield path, relative
    for script in SCRIPTS:
        yield root / script, script


def stage(root: Path, destination: Path) -> Dict[str, int]:
    """Build the staging tree; counts of what was copied and stripped."""
    root, destination = Path(root), Path(destination)
    if destination.exists():
        shutil.rmtree(destination)
    counts = {"python_files": 0, "docstrings_removed": 0, "other_files": 0}
    for path, relative in _files(root):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".py":
            source = path.read_text(encoding="utf-8")
            stripped = strip_docstrings(source)
            verify_stripped(source, stripped)
            target.write_text(stripped, encoding="utf-8")
            counts["python_files"] += 1
            counts["docstrings_removed"] += len(_docstring_nodes(ast.parse(source)))
        else:
            shutil.copy2(path, target)
            counts["other_files"] += 1
    return counts
