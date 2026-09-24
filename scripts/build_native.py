"""Build the optional native allocator for the interpreter running this script.

`native/atlas_alloc` is normally built by `pip install ./native/atlas_alloc`,
which needs setuptools in the interpreter (and fetches it when absent). The
test interpreter on a development machine often has neither, so the eight
allocator tests were skipped on every local run. This compiles the one C file
directly with the interpreter's own compiler and link line (``sysconfig``),
against the installed NumPy headers, into

    native/atlas_alloc/build/<cache tag>/atlas_alloc<EXT_SUFFIX>

which is ignored by Git. `tests/conftest.py` puts that folder on the import
path, so the tests find it; nothing else does, and the desktop build still
installs the extension its own way.

Nothing is downloaded. Without a compiler, or on Windows (whose link line
sysconfig does not describe), it says so and exits without failing, and the
tests skip exactly as before.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "native" / "atlas_alloc" / "atlas_alloc.c"


def output_path() -> Path:
    """Where this interpreter's build lives."""
    return (ROOT / "native" / "atlas_alloc" / "build" / sys.implementation.cache_tag
            / ("atlas_alloc" + (sysconfig.get_config_var("EXT_SUFFIX") or ".so")))


def build(*, force: bool = False) -> tuple[bool, str]:
    """Compile when the build is missing or older than its source."""
    target = output_path()
    if (not force and target.is_file()
            and target.stat().st_mtime >= SOURCE.stat().st_mtime):
        return True, f"up to date: {target.relative_to(ROOT)}"
    if os.name == "nt":
        return False, ("Windows builds go through pip "
                       "(python -m pip install ./native/atlas_alloc)")
    link = sysconfig.get_config_var("LDSHARED")
    if not link or not shutil.which(shlex.split(link)[0]):
        return False, "no C compiler for this interpreter; the allocator tests skip"
    try:
        import numpy
    except ImportError:
        return False, "NumPy is not installed in this interpreter"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    command = [*shlex.split(link), "-O2", "-fPIC", "-DNDEBUG",
               f"-I{sysconfig.get_paths()['include']}", f"-I{numpy.get_include()}",
               str(SOURCE), "-o", str(temporary)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        if temporary.exists():
            temporary.unlink()
        return False, "compile failed:\n" + (result.stderr.strip() or result.stdout.strip())
    os.replace(temporary, target)
    return True, f"built {target.relative_to(ROOT)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--force", action="store_true", help="rebuild even when up to date")
    args = parser.parse_args(argv)
    built, message = build(force=args.force)
    print(f"[native] atlas_alloc: {message}")
    return 0 if built or "compile failed" not in message else 1


if __name__ == "__main__":
    raise SystemExit(main())
