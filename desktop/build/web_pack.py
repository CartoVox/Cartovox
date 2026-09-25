"""Seal the interface into ``web.pack`` for an installed build.

Every file under ``web/`` goes into one zip archive -- scripts, styles and
pages comment-stripped by :mod:`desktop.build.web_minify` -- and the archive
is sealed with :func:`world.web_assets.seal`. Two things stay out of it:
``web/vendor/`` (third-party libraries and fonts; the server also reads the
fonts from disk and their licences travel with them) and the repository's own
notes on the interface (``ARCHITECTURE.md``).
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Dict

from desktop.build.web_minify import minify_asset
from world.web_assets import seal

#: Loose beside the pack in every installed build.
UNPACKED_PREFIXES = ("vendor/",)
#: Never shipped at all.
EXCLUDED = frozenset({"ARCHITECTURE.md"})
_FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def packed_names(web_dir: Path) -> list:
    names = []
    for path in sorted(Path(web_dir).rglob("*")):
        if not path.is_file() or path.name == ".DS_Store":
            continue
        relative = path.relative_to(web_dir).as_posix()
        if relative in EXCLUDED or relative.startswith(UNPACKED_PREFIXES):
            continue
        names.append(relative)
    return names


def build_pack(web_dir: Path, out_path: Path) -> Dict[str, object]:
    """Write the sealed pack; what went in, and what it saved."""
    web_dir = Path(web_dir)
    buffer = io.BytesIO()
    before = after = 0
    digests = {}
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=9) as archive:
        for relative in packed_names(web_dir):
            raw = (web_dir / relative).read_bytes()
            body = minify_asset(relative, raw)
            before += len(raw)
            after += len(body)
            info = zipfile.ZipInfo(relative, date_time=_FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, body)
            digests[relative] = hashlib.sha256(body).hexdigest()
    sealed = seal(buffer.getvalue())
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(sealed)
    return {"files": len(digests), "source_bytes": before, "stripped_bytes": after,
            "pack_bytes": len(sealed), "digests": digests}
