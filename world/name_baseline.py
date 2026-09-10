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


def invalidate(directory):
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


def inspect(directory):
    """Read-only evidence; legacy snapshots must not be certified by guessing."""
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
