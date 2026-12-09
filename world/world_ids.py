"""A world's folder name: readable, and still an identity.

A world used to be saved as ``world_<12 hex>``, which said nothing to an
author looking in the app's folder. A world's id -- its folder name -- is
now its name made safe for every file system, with a short random suffix:
``ashen-reach-1a2b3c4d``. The suffix keeps two worlds with the same name
apart, keeps a name that is a Windows device name (``con``, ``nul``) from
being one, and keeps two names that differ only in case from meeting on a
case-insensitive disk.

An id stays plain ASCII ``[A-Za-z0-9_-]``: the routes capture it without
decoding and the client sends it ``encodeURIComponent``-ed, so anything
else would arrive differently from how it left. Old ``world_<hex>`` ids are
ids too, and keep loading as they are.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from typing import Optional

#: Every world id, old or new: what a route, a link or a saved reference may
#: hold. Eighty characters is the narrowest bound any reader of ids applies.
WORLD_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")

#: The longest name part of a new id, in characters.
SLUG_MAX = 40

#: Hex digits in the random part of a new id.
SUFFIX_LEN = 8

#: The name part of a world that has no name yet, or none in Latin letters.
FALLBACK_SLUG = "world"

# Letters NFKD does not take apart, folded the way the atlas index files them.
_FOLDS = str.maketrans({
    "ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe",
    "ß": "ss", "þ": "th", "Þ": "Th", "ð": "d", "Ð": "D", "ł": "l",
    "Ł": "L", "đ": "d", "Đ": "D", "ı": "i",
})
# An apostrophe joins a name ("Dul'Gund" is one word), it does not split it.
_JOINERS = re.compile(r"['’‘`ʼ]")
_SUFFIX = re.compile(r"-([0-9a-f]{%d})$" % SUFFIX_LEN)
_LEGACY = re.compile(r"world_([0-9a-f]{12,32})")


def is_world_id(value: object) -> bool:
    """True for a string that can be a world's folder name."""
    return isinstance(value, str) and bool(WORLD_ID_RE.fullmatch(value))


def world_slug(name: object) -> str:
    """A world's name as the readable part of its folder name.

    Accents are folded (``Ærendal`` is ``aerendal``), everything that is not
    a letter or digit becomes one hyphen, and a long name is cut at a word
    boundary to :data:`SLUG_MAX` characters. A name with nothing left (no
    name yet, or one written wholly in another script) is ``world``.
    """
    text = unicodedata.normalize("NFKD", str(name or "").translate(_FOLDS))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = _JOINERS.sub("", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    if len(slug) > SLUG_MAX:
        cut = slug[:SLUG_MAX + 1]
        slug = cut.rsplit("-", 1)[0] if "-" in cut[:SLUG_MAX] else slug[:SLUG_MAX]
        slug = slug.strip("-")
    return slug or FALLBACK_SLUG


def new_suffix() -> str:
    return uuid.uuid4().hex[:SUFFIX_LEN]


def new_world_id(name: object = "") -> str:
    """A fresh id for a world called ``name``: ``<slug>-<8 hex>``."""
    return f"{world_slug(name)}-{new_suffix()}"


def id_suffix(world_id: object) -> Optional[str]:
    """The random part of an id, kept when its folder follows a new name.

    A new id's last eight hex digits; an old ``world_<hex>`` id's first
    eight, so a renamed old world still shows where it came from. None for
    an id with neither (a hand-made folder name).
    """
    if not isinstance(world_id, str):
        return None
    match = _SUFFIX.search(world_id)
    if match:
        return match.group(1)
    legacy = _LEGACY.fullmatch(world_id)
    if legacy:
        return legacy.group(1)[:SUFFIX_LEN]
    return None


def named_world_id(world_id: str, name: object) -> str:
    """The id ``world_id`` should have once its world is called ``name``.

    The same random part with the new name in front, so a world keeps one
    recognisable identity however often it is renamed; an id with no random
    part gets a fresh one.
    """
    suffix = id_suffix(world_id) or new_suffix()
    return f"{world_slug(name)}-{suffix}"


def matches_name(world_id: str, name: object) -> bool:
    """Whether a folder is already named for ``name``."""
    return named_world_id(world_id, name) == world_id


def export_stem(world_dir: str) -> str:
    """What a file exported from a world is called: its name, made safe.

    ``ashen-reach_project.cartovox`` rather than the folder's id; the id
    when the name has no Latin letters to make a stem of (``world`` would
    say nothing about which world). For a ring sheet inside a ring system,
    combines the system stem and the ring's display name so per-ring exports
    stay distinct on disk.
    """
    import os
    from .manifest import load_manifest
    norm = os.path.normpath(world_dir)
    if os.path.basename(os.path.dirname(norm)) == "rings":
        from .ring_system import system_for_ring_dir
        ctx = system_for_ring_dir(norm)
        if ctx is not None:
            system_root, system, ring = ctx
            sys_name = str((load_manifest(system_root) or {}).get("name")
                           or system.get("name") or "").strip()
            sys_slug = world_slug(sys_name)
            if sys_slug == FALLBACK_SLUG and sys_name.lower() != FALLBACK_SLUG:
                sys_slug = os.path.basename(os.path.normpath(system_root))
            ring_name = str(ring.get("name") or "").strip()
            ring_slug = world_slug(ring_name)
            if ring_slug == FALLBACK_SLUG and ring_name.lower() != FALLBACK_SLUG:
                ring_slug = str(ring.get("id") or os.path.basename(norm))
            return f"{sys_slug}_{ring_slug}"
    name = str((load_manifest(world_dir) or {}).get("name") or "").strip()
    slug = world_slug(name)
    if slug == FALLBACK_SLUG and name.lower() != FALLBACK_SLUG:
        return os.path.basename(norm)
    return slug
