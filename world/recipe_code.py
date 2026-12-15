"""Bounded, offline sharing codes for procedural world recipes.

This is a transport for the existing recipe schema, not another generation
contract. Foundation maps and Deep Time histories continue to travel in files.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import zlib
from collections.abc import Mapping
from typing import Any

from .build_stamp import current_stamp
from .world_recipe import RECIPE_SCHEMA_VERSION, normalise_recipe

CODE_SCHEMA_VERSION = 1
CODE_PREFIX = "CVX1"
MAX_CODE_CHARS = 16384
MAX_RECIPE_JSON_BYTES = 65536
_TOKEN = re.compile(r"^CVX1\.([A-Za-z0-9_-]+)\.([0-9a-f]{16})$")


def _procedural(raw: Any) -> None:
    if not isinstance(raw, Mapping):
        raise ValueError("A sharing code needs a world recipe object.")
    if raw.get("terrain_import") or raw.get("geologic_history_id"):
        raise ValueError("Sharing codes carry procedural recipes. Use a recipe file for an imported or drawn foundation, or a project backup for Deep Time history.")
    if raw.get("notes"):
        raise ValueError("This recipe records inputs it cannot carry. Share its recipe file or project backup so those notes stay with it.")
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != RECIPE_SCHEMA_VERSION:
        raise ValueError("This sharing code uses an unsupported world recipe schema. Use a compatible CartoVox build.")


def _validated(raw: Any) -> dict[str, Any]:
    _procedural(raw)
    try:
        result = normalise_recipe(_recipe_inputs(raw))
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError("This recipe contains invalid values. Review its seed and settings before sharing.") from exc
    if not result["recipe"]:
        raise ValueError(result["problems"][0])
    if result["recipe"]["seed"] is None:
        raise ValueError("Set a seed before creating a sharing code.")
    return result


def _recipe_inputs(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Do not turn a bearing computed by the validator into authored motion."""
    recipe = dict(raw)
    intent = recipe.get("tectonic_intent")
    if isinstance(intent, Mapping) and not recipe.get("candidate_shape"):
        intent = dict(intent)
        plates = []
        raw_plates = intent.get("plates")
        for row in raw_plates if isinstance(raw_plates, (list, tuple)) else []:
            if isinstance(row, Mapping):
                row = dict(row)
                if row.get("bearing_from_margins") and row.get("bearing_is_authored") is False:
                    row.pop("drift_bearing_deg", None)
            plates.append(row)
        intent["plates"] = plates
        intent.pop("margin_report", None)
        recipe["tectonic_intent"] = intent
    return recipe


def encode(raw: Any) -> dict[str, Any]:
    """Validate first, then pack every portable generation input."""
    result = _validated(raw)
    if result["notes"]:
        raise ValueError("Review this recipe before sharing: " + " ".join(result["notes"]))
    recipe = _recipe_inputs(result["recipe"])
    # Source identity is a library reference, never a generation input.
    recipe.pop("source_world", None)
    generator = current_stamp()
    envelope = {"schema_version": CODE_SCHEMA_VERSION,
                "generator": generator, "recipe": recipe}
    try:
        payload = json.dumps(envelope, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("This recipe contains values a sharing code cannot carry. Use a recipe file.") from exc
    if len(payload) > MAX_RECIPE_JSON_BYTES:
        raise ValueError("This authored recipe is too large for a sharing code. Export a recipe file instead.")
    packed = zlib.compress(payload, level=9)
    token = base64.urlsafe_b64encode(packed).rstrip(b"=").decode("ascii")
    checksum = hashlib.sha256(packed).hexdigest()[:16]
    code = f"{CODE_PREFIX}.{token}.{checksum}"
    if len(code) > MAX_CODE_CHARS:
        raise ValueError("This authored recipe is too large for a sharing code. Export a recipe file instead.")
    return {"code": code, "generator": generator,
            "notes": result["notes"], "summary": result["summary"]}


def decode(code: Any) -> dict[str, Any]:
    """Check corruption and decompression bounds, then reuse recipe validation."""
    if not isinstance(code, str) or len(code) > MAX_CODE_CHARS:
        raise ValueError(f"A sharing code must be text of at most {MAX_CODE_CHARS} characters.")
    code = code.strip()
    if code.startswith("CVX") and not code.startswith(CODE_PREFIX + "."):
        raise ValueError("This sharing code version is unsupported. Use a compatible CartoVox build.")
    match = _TOKEN.fullmatch(code)
    if match is None:
        raise ValueError("That is not a complete CartoVox sharing code. Paste the whole code beginning CVX1.")
    token, expected = match.groups()
    try:
        packed = base64.b64decode(token + "=" * (-len(token) % 4),
                                  altchars=b"-_", validate=True)
        actual = hashlib.sha256(packed).hexdigest()[:16]
        if not hmac.compare_digest(actual, expected):
            raise ValueError("The sharing code is damaged or incomplete. Copy it again.")
        reader = zlib.decompressobj()
        payload = reader.decompress(packed, MAX_RECIPE_JSON_BYTES + 1)
        if len(payload) > MAX_RECIPE_JSON_BYTES or reader.unconsumed_tail:
            raise ValueError("The sharing code expands beyond its size limit. Use a recipe file.")
        if not reader.eof or reader.unused_data:
            raise ValueError("The sharing code is damaged or incomplete. Copy it again.")
        envelope = json.loads(payload)
    except (binascii.Error, zlib.error, UnicodeError, RecursionError,
            json.JSONDecodeError) as exc:
        raise ValueError("The sharing code could not be read. Copy it again.") from exc
    if (not isinstance(envelope, dict)
            or type(envelope.get("schema_version")) is not int
            or envelope["schema_version"] != CODE_SCHEMA_VERSION):
        raise ValueError("This sharing code schema is unsupported. Use a compatible CartoVox build.")
    generator = envelope.get("generator")
    if (not isinstance(generator, dict)
            or type(generator.get("generator_epoch")) is not int
            or generator["generator_epoch"] < 1
            or not isinstance(generator.get("app_version"), str)
            or len(generator["app_version"]) > 80):
        raise ValueError("The sharing code has no valid generator version.")
    result = _validated(envelope.get("recipe"))
    result["generator"] = generator
    current = current_stamp()
    if generator["generator_epoch"] != current["generator_epoch"]:
        result["notes"].insert(0,
            f"This code was made with CartoVox {generator['app_version']} "
            f"(generator {generator['generator_epoch']}); this build uses generator "
            f"{current['generator_epoch']}. The same inputs can produce different terrain, climate or ecology.")
    return result
