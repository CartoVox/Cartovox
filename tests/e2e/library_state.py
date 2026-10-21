"""Reset only the disposable library owned by this browser harness."""
from pathlib import Path
import shutil

OWNER = '.e2e-owned-library'


def reset_library(root):
    root = Path(root)
    if (root / OWNER).read_text() != str(root.resolve()):
        raise ValueError('Refusing to reset a library not owned by the E2E harness')
    for entry in root.iterdir():
        if entry.name == OWNER:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
