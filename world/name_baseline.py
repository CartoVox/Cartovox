"""Generation-time naming provenance, distinct from editable name registries.

The receipt is published last. Missing, interrupted or changed files never count
as verified evidence. Verification binds saved inputs, not every prose occurrence
or physical settlement identity.
"""
import hashlib
import json
from pathlib import Path

from .manifest import atomic_write_json

FILE = "world_naming_baseline.json"
NAMES = "world_names.generated.json"
LORE = "world_lore.generated.json"
LIMIT = 64 * 1024 * 1024


def remove_before_rewrite(directory):
    """Retire persisted receipts only when replacing their generated inputs."""
    from .name_reconciliation import FILE as reconciliation_file
    (Path(directory) / FILE).unlink(missing_ok=True)
    (Path(directory) / reconciliation_file).unlink(missing_ok=True)


def _read(directory, filename):
    path = Path(directory) / filename
    if path.is_symlink():
        raise ValueError("linked baseline file")
    with path.open("rb") as handle:
        raw = handle.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("baseline exceeds the evidence limit")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("baseline must be an object")
    return value, hashlib.sha256(raw).hexdigest()


def publish(directory, generated_names, names_used):
    """Bind the raw labels and generated prose to its actual naming input."""
    generated, names_hash = _read(directory, NAMES)
    _, lore_hash = _read(directory, LORE)
    if generated != generated_names or not isinstance(names_used, dict):
        raise ValueError("Generated naming inputs changed before lore was saved")
    atomic_write_json(str(Path(directory) / FILE), {
        "version": 1, "generated_names_sha256": names_hash,
        "generated_lore_sha256": lore_hash, "lore_names": names_used,
    })


#: The last verdicts, by the three files' stamps: directory -> (stamps,
#: pickled verdict). Every lore save inspected the baseline, reading and
#: hashing its three files (2.5 MB on a Sketch world) though none changed.
_VERDICTS = {}


def inspect(directory):
    """Read-only evidence; legacy snapshots must not be certified by guessing.

    Kept by the three files' stamps (size, modification and change times,
    inode): writing any of them, or replacing it, changes its change time,
    so a kept verdict is never one for other bytes."""
    import pickle
    from .freshness import stat_stamp
    root = str(Path(directory).absolute())
    stamps = tuple(stat_stamp(Path(root) / name) for name in (FILE, NAMES, LORE))
    stamps += tuple(Path(root, name).is_symlink() for name in (FILE, NAMES, LORE))
    held = _VERDICTS.get(root)
    if held is not None and held[0] == stamps:
        return pickle.loads(held[1])
    verdict = _inspect(directory)
    _VERDICTS.pop(root, None)
    _VERDICTS[root] = (stamps, pickle.dumps(verdict, protocol=5))
    while len(_VERDICTS) > 8:
        _VERDICTS.pop(next(iter(_VERDICTS)))
    return verdict


def _inspect(directory):
    if not (Path(directory) / FILE).exists() and not (Path(directory) / FILE).is_symlink():
        return {"status": "missing", "message":
                "No generation baseline was captured. Registry fallbacks are unverified; build a new comparison to capture fresh evidence."}
    try:
        receipt, receipt_hash = _read(directory, FILE)
        if receipt.get("version") != 1 or not isinstance(receipt.get("lore_names"), dict):
            raise ValueError("unsupported baseline")
        generated, names_hash = _read(directory, NAMES)
        _, lore_hash = _read(directory, LORE)
        if (receipt.get("generated_names_sha256") != names_hash
                or receipt.get("generated_lore_sha256") != lore_hash):
            raise ValueError("baseline files changed")
        return {"status": "verified", "message":
                "Verified generation baseline: saved generated labels and lore match their captured files. Lore input names include choices made before generation; this does not verify every prose occurrence or rendered label.",
                "files": {FILE: receipt_hash, NAMES: names_hash, LORE: lore_hash},
                "generated_names": generated, "lore_names": receipt["lore_names"]}
    except (OSError, ValueError, RecursionError):
        return {"status": "invalid", "message":
                "Generation baseline is incomplete, changed or unreadable. Its fallback labels cannot be trusted; build a new comparison."}
