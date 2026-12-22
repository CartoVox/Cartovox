"""Stable name records, alternatives, locks, and reader-confusion audits.

This module wraps the existing NameForge output rather than replacing it.  The
forge remains responsible for canonical map labels; this layer gives those
labels durable identities and an author-facing decision history.
"""

from __future__ import annotations

import json
import os
import functools
import math
import re
import unicodedata
import copy
import hashlib
import pickle
import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .manifest import atomic_write_json, atomic_write_json_if_changed, read_json, content_revision
from .names import (Language, collision_signature,
                    resolve_hearth_display_names)


CHOICES_FILE = "name_choices.json"
REGISTRY_FILE = "name_registry.json"
NAME_BUCKETS = (
    "continents", "oceans", "waters", "ranges", "rivers", "lakes",
    "deserts", "cities", "realms", "powers", "cultures", "built",
    # The summits of the high ranges (names.name_world), local names.
    "peaks",
)


def names_revision(world_dir: str) -> str:
    """Bind a naming editor to its saved choices, canon and generation.

    No new file or migration is needed for legacy worlds. Every writer,
    including lore/vault edits and regeneration, invalidates an older read.
    The HTTP read/check/write paths hold the existing project document lock.
    """
    parts = [content_revision(os.path.join(world_dir, name)) for name in
             (CHOICES_FILE, REGISTRY_FILE, 'lore_overrides.json', 'world_names.generated.json')]
    # Atlas redraws also record revisions: those must not stale a name form.
    # An archive stat binds numbered identities to the current simulation
    # without hashing hundreds of megabytes on every world read.
    try:
        saved = os.stat(os.path.join(world_dir, 'world_data.npz'))
        parts.append((saved.st_ino, saved.st_size, saved.st_mtime_ns, saved.st_ctime_ns))
    except FileNotFoundError:
        parts.append(None)
    return hashlib.sha256(json.dumps(parts).encode('utf-8')).hexdigest()


# The collision checks below compare every new name against every name in
# use, so these string reductions run millions of times in a build. They are
# pure functions of their text, so remembering them costs nothing and saved a
# third of a Quick world's naming stage. The answers are unchanged.
@functools.lru_cache(maxsize=65536)
def _letters(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or "")).encode(
        "ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z]", "", value)


_DOUBLED = re.compile(r"([a-z])\1+")


@functools.lru_cache(maxsize=65536)
def phonetic_key(value: str) -> str:
    """A deliberately explainable approximation for reader confusion."""
    text = _letters(value)
    replacements = (("ph", "f"), ("ck", "k"), ("qu", "k"), ("th", "t"),
                    ("sh", "s"), ("ch", "c"), ("gh", "g"), ("y", "i"))
    for old, new in replacements:
        text = text.replace(old, new)
    text = _DOUBLED.sub(r"\1", text)
    return text


@functools.lru_cache(maxsize=4096)
def _letter_bits(text: str):
    """Positions of each letter for the exact bit-vector distance scan."""
    bits = {}
    for index, char in enumerate(text):
        bits[char] = bits.get(char, 0) | (1 << index)
    return bits


def _levenshtein(a: str, b: str, cutoff: Optional[int] = None) -> int:
    """Exact unit-cost edit distance, with a bounded answer when requested.

    The dynamic-programming row's adjacent differences are -1, 0 or 1.
    Two integer bit sets carry those differences through each letter, so
    Python need not visit every cell of the row for every name candidate.
    No spelling, phonetic key, candidate order or similarity threshold changes.
    """
    if len(a) < len(b):
        a, b = b, a
    if cutoff is not None and len(a) - len(b) > cutoff:
        return cutoff + 1
    if not b:
        return len(a)
    bits = _letter_bits(b)
    score = len(b)
    top = 1 << (score - 1)
    mask = (top << 1) - 1
    positive, negative = mask, 0
    for index, char in enumerate(a, 1):
        equal = bits.get(char, 0)
        vertical = equal | negative
        horizontal = (((equal & positive) + positive) ^ positive) | equal
        plus = negative | ~(horizontal | positive)
        minus = positive & horizontal
        score += bool(plus & top) - bool(minus & top)
        plus = ((plus << 1) | 1) & mask
        minus = (minus << 1) & mask
        positive = (minus | ~(vertical | plus)) & mask
        negative = plus & vertical
        # Even a perfect remaining suffix cannot get back inside the budget.
        if cutoff is not None and score - (len(a) - index) > cutoff:
            return cutoff + 1
    return min(score, cutoff + 1) if cutoff is not None else score


def edit_distance(a: str, b: str) -> int:
    return _levenshtein(phonetic_key(a), phonetic_key(b))


def similarity(a: str, b: str) -> float:
    pa, pb = phonetic_key(a), phonetic_key(b)
    return 1.0 - edit_distance(pa, pb) / max(len(pa), len(pb), 1)


def similar_at_least(a: str, b: str, threshold: float) -> bool:
    """``similarity(a, b) >= threshold`` without finishing hopeless scans.

    The same keys, the same distance, the same comparison; only the scan
    stops early once the distance is already too large to pass.
    """
    pa, pb = phonetic_key(a), phonetic_key(b)
    length = max(len(pa), len(pb), 1)
    # similarity >= t  <=>  distance <= (1 - t) * length, with the float
    # comparison made exactly as ``similarity`` would make it.
    ka, kb = phonetic_key(pa), phonetic_key(pb)
    budget = int(math.floor((1.0 - threshold) * length + 1e-9)) + 1
    distance = _levenshtein(ka, kb, cutoff=budget)
    if distance > budget:
        return False
    return 1.0 - distance / length >= threshold


@functools.lru_cache(maxsize=65536)
def _screen_key(value: str):
    """The lengths and letter counts ``similar_at_least`` would compare."""
    import numpy as np
    pa = phonetic_key(value)
    ka = phonetic_key(pa)
    counts = np.zeros(26, dtype=np.int32)
    if ka:
        counts += np.bincount(np.frombuffer(ka.encode("ascii"), dtype=np.uint8) - 97, minlength=26)[:26]
    return len(pa), counts


class _SimilarityScreen:
    """``any(similar_at_least(name, old, t) for old in names)``, faster.

    Edit distance is never less than the letters one word has that the other
    lacks, counted both ways; when that bound already exceeds the distance a
    pair may have and still pass, the pair cannot pass, so it is skipped
    before the dynamic-programming scan. Every pair that could pass is still
    decided by ``similar_at_least`` itself, so the answer is unchanged.
    """

    def __init__(self, names: Iterable[str] = ()) -> None:
        import numpy as np
        self._np = np
        self.names: List[str] = []
        self._lengths = np.zeros(64, dtype=np.int32)
        self._counts = np.zeros((64, 26), dtype=np.int32)
        for name in names:
            self.add(name)

    def add(self, name: str) -> None:
        np = self._np
        n = len(self.names)
        if n == len(self._lengths):
            self._lengths = np.concatenate([self._lengths, np.zeros_like(self._lengths)])
            self._counts = np.concatenate([self._counts, np.zeros_like(self._counts)])
        length, counts = _screen_key(name)
        self._lengths[n] = length
        self._counts[n] = counts
        self.names.append(name)

    def candidates(self, name: str, threshold: float, start: int = 0):
        """Indices from ``start`` on that could pass, in order."""
        np = self._np
        n = len(self.names)
        if start >= n:
            return []
        length, counts = _screen_key(name)
        # The same bound compiled (world/name_kernel.py), when it is built.
        from .name_kernel import screen
        found = screen(self._lengths, self._counts, start, n, length, counts, threshold)
        if found is not None:
            return found
        longest = np.maximum(np.maximum(self._lengths[start:n], length), 1)
        budget = np.floor((1.0 - threshold) * longest + 1e-9).astype(np.int64) + 1
        diff = counts[None, :] - self._counts[start:n]
        bound = np.maximum(np.clip(diff, 0, None).sum(axis=1), np.clip(-diff, 0, None).sum(axis=1))
        return (np.flatnonzero(bound <= budget) + start).tolist()

    def any_similar(self, name: str, threshold: float) -> bool:
        return any(similar_at_least(name, self.names[index], threshold)
                   for index in self.candidates(name, threshold))

    def truncate(self, count: int) -> None:
        """Forget every name after the first ``count``."""
        del self.names[count:]


def _stem_letters(value: str) -> str:
    """The letters a reader compares, without a leading article: ``The
    Hautai`` and ``Hautai`` are both ``hautai``. Callers pass stems."""
    text = re.sub(r"^(the|of the|of)\s+", "", str(value or "").strip(), flags=re.I)
    return _letters(text)


class LookAlikes:
    """Names a reader could take for one another, as the Naming studio flags
    them, kept for the name forge to draw clear of.

    ``high`` is the studio's own high-priority test: a phonetic similarity of
    0.82 or more, or the same first five letters. ``strict`` adds what makes
    a map's important names blur on a page: the same first letter with a
    similar shape (similarity 0.72), or with the same three-letter ending at
    nearly the same length (``Taipakihi`` beside ``Tanbokihi``).
    """

    def __init__(self) -> None:
        self.screen = _SimilarityScreen()
        self._openings: set = set()
        self._shapes: set = set()
        self._starts: Dict[str, List[str]] = {}

    def add(self, name: str) -> None:
        word = _stem_letters(name)
        if not word:
            return
        self.screen.add(word)
        if len(word) >= 5:
            self._openings.add(word[:5])
        if len(word) >= 4:
            self._shapes.add((word[0], word[-3:], len(word)))
        self._starts.setdefault(word[0], []).append(word)

    def high(self, name: str) -> bool:
        word = _stem_letters(name)
        if not word:
            return False
        if len(word) >= 5 and word[:5] in self._openings:
            return True
        return self.screen.any_similar(word, 0.82)

    def strict(self, name: str) -> bool:
        if self.high(name):
            return True
        word = _stem_letters(name)
        if len(word) < 4:
            return False
        if any((word[0], word[-3:], len(word) + step) in self._shapes
               for step in (-1, 0, 1)):
            return True
        return any(similar_at_least(word, other, 0.72)
                   for other in self._starts.get(word[0], ()))


class _Taken:
    """The names a list of alternatives must differ from: exactly, and by
    the similarity screen.

    A registry asks for the alternatives of every name in turn, each kept
    clear of all the names before it, and used to build both afresh for
    each, sorting and screening every earlier name again: on a world of
    seven hundred names, a quarter of a million screen entries. Held for the
    whole registry instead, it grows by one name a record, and the
    alternatives drawn for one record are let go before the next
    (:meth:`mark`, :meth:`release`). Whether a name is taken or similar to
    a taken one does not depend on the order they were added in, so the
    answers are the ones the fresh set and screen gave.
    """

    def __init__(self, names: Iterable[str] = ()) -> None:
        self.used: set = set()
        self.screen = _SimilarityScreen()
        self._added: List[str] = []
        for name in sorted({str(item) for item in names}):
            self.add(name)

    def add(self, name: str) -> None:
        if name not in self.used:
            self.used.add(name)
            self.screen.add(name)
            self._added.append(name)

    def mark(self) -> int:
        return len(self._added)

    def release(self, mark: int) -> None:
        """Let go of every name added since ``mark``."""
        for name in self._added[mark:]:
            self.used.discard(name)
        del self._added[mark:]
        self.screen.truncate(mark)


def _collision_types(left: str, right: str) -> List[str]:
    a = collision_signature(left)
    b = collision_signature(right)
    labels = ("exact", "skeleton", "opening")
    return [label for label, first, second in zip(labels, a, b)
            if first and first == second]


def reconcile_culture_names(cultures: List[Dict[str, Any]],
                            locked_ids: Iterable[str]) -> Dict[str, Any]:
    """Preserve author locks while moving generated names out of their way.

    Two locked names are never rewritten: their conflict is returned for the
    author to resolve.  An unlocked culture that conflicts with a locked name
    receives a deterministic hearth/word qualifier.  With no conflict this is
    a no-op, which keeps ordinary generated lore byte-identical.
    """
    locked = {str(value) for value in locked_ids}
    conflicts = []
    adjustments = []
    used_exact, used_skeletons, used_openings = set(), set(), set()

    locked_rows = [culture for culture in cultures
                   if str(culture.get("id") or "") in locked]
    for index, left in enumerate(locked_rows):
        for right in locked_rows[index + 1:]:
            types = _collision_types(left.get("name", ""), right.get("name", ""))
            if not types:
                continue
            conflicts.append({
                "left_id": left.get("id"), "left_name": left.get("name"),
                "right_id": right.get("id"), "right_name": right.get("name"),
                "types": types, "locked_conflict": True,
                "resolution": "author_action_required",
            })
    for culture in locked_rows:
        exact, skeleton, opening = collision_signature(culture.get("name", ""))
        if exact:
            used_exact.add(exact)
            used_skeletons.add(skeleton)
            used_openings.add(opening)

    qualifiers = (
        "Amber", "Beryl", "Cedar", "Doran", "Elder", "Flint", "Garnet",
        "Hazel", "Ivory", "Juniper", "Kestrel", "Laurel", "Morrow",
        "North", "Opal", "Pellar", "Quartz", "Rowan", "Sable", "Thorn",
        "Umber", "Vesper", "Willow", "Xanthic", "Yarrow", "Zephyr",
    )
    for culture in cultures:
        identity = str(culture.get("id") or "")
        if identity in locked:
            continue
        original = str(culture.get("name") or "").strip()
        demonym = str(culture.get("demonym") or original.removeprefix("The ")).strip()
        hearth = str(culture.get("primary_hearth") or "").strip()
        candidates = [original]
        if hearth:
            candidates.extend((f"The {hearth} {demonym}",
                               f"The {hearth} People"))
        candidates.extend(f"The {qualifier} {demonym}" for qualifier in qualifiers)
        chosen = None
        for candidate in candidates:
            exact, skeleton, opening = collision_signature(candidate)
            if (not exact or exact in used_exact or skeleton in used_skeletons
                    or opening in used_openings):
                continue
            chosen = candidate
            used_exact.add(exact)
            used_skeletons.add(skeleton)
            used_openings.add(opening)
            break
        if chosen is None:
            conflicts.append({
                "left_id": identity, "left_name": original,
                "right_id": None, "right_name": None,
                "types": ["unresolved"], "locked_conflict": False,
                "resolution": "author_action_required",
            })
            continue
        if chosen != original:
            culture["name"] = chosen
            adjustments.append({
                "culture_id": identity, "from": original, "to": chosen,
                "reason": "generated_name_moved_for_author_lock",
            })

    return {"conflicts": conflicts, "adjustments": adjustments}


def load_name_choices(world_dir: str) -> Dict[str, Any]:
    data = read_json(os.path.join(world_dir, CHOICES_FILE), {}) or {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("entities", {})
    data.setdefault("banned", [])
    return data


def save_name_choices(world_dir: str, choices: Dict[str, Any]) -> None:
    choices = dict(choices or {})
    choices.setdefault("entities", {})
    choices.setdefault("banned", [])
    atomic_write_json(os.path.join(world_dir, CHOICES_FILE), choices)


def choose_names(world_dir: str, selections: Iterable[Dict[str, Any]],
                 locked: bool = True) -> Dict[str, Any]:
    """Atomically accept several stable-name alternatives."""
    choices = load_name_choices(world_dir)
    current = _current_names(world_dir)
    applied = []
    for selection in selections or []:
        entity_id = str(selection.get("entity_id") or "")
        selected = str(selection.get("selected") or "").strip()
        if ":" not in entity_id or not selected:
            raise ValueError("Every batch name needs an entity_id and selected value")
        entry = choices["entities"].setdefault(entity_id, {})
        previous = entry.get("selected")
        entry.update({"selected": selected, "locked": bool(locked)})
        if selection.get("respelled_generated"):
            entry["respelled_generated"] = True
        else:
            entry.pop("respelled_generated", None)
        if selected != previous:
            entry.pop("language", None)
        _record_meaning(world_dir, entity_id, entry, previous, selection.get("meaning"))
        _record_replaced(entry, current.get(entity_id))
        _record_since(entry, previous, KEEP_SINCE)
        applied.append({"entity_id": entity_id, "selected": selected})
    if not applied:
        raise ValueError("Choose at least one name")
    save_name_choices(world_dir, choices)
    return {"applied": applied, "choices": choices}


def _alternative_records(entity_id: str, etymology: Dict[str, Any], seed: int,
                         existing: Iterable[str], count: int = 8, *,
                         taken: Optional[_Taken] = None,
                         tried: Optional[List[list]] = None) -> List[Dict[str, Any]]:
    """Alternatives clear of ``existing``, or of ``taken`` when a registry
    holds those names for every record (:class:`_Taken`). ``tried`` takes
    each draft and whether it was kept (:class:`AlternativesMemo`)."""
    taken = _Taken(existing) if taken is None else taken
    mark = taken.mark()
    try:
        return _draw_alternatives(entity_id, etymology, seed, count, taken, tried)
    finally:
        taken.release(mark)


def _draw_alternatives(entity_id: str, etymology: Dict[str, Any], seed: int,
                       count: int, taken: _Taken,
                       tried: Optional[List[list]] = None) -> List[Dict[str, Any]]:
    language = etymology.get("lang") or "khorash"
    kind = etymology.get("kind") or "continent"
    used, screen = taken.used, taken.screen
    output = []
    # Stable integer independent of Python's randomized hash implementation.
    identity_seed = sum((i + 1) * ord(char) for i, char in enumerate(entity_id))
    try:
        generator = Language(language, int(seed) + identity_seed + 900_001)
    except KeyError:
        generator = Language("khorash", int(seed) + identity_seed + 900_001)
    for index in range(count * 4):
        import numpy as np
        rng = np.random.default_rng(int(seed) + identity_seed + index * 7919)
        # Drafted, and recorded in full only when it is kept.
        draft = generator.draft(rng, kind)
        name = draft[0] or ""
        if not name or name in used or screen.any_similar(name, 0.78):
            if tried is not None:
                tried.append([name, False])
            continue
        if tried is not None:
            tried.append([name, True])
        candidate = generator.record(kind, draft)
        taken.add(name)
        output.append({
            "name": name,
            "stem": candidate.get("stem"),
            "language": candidate.get("lang", language),
            "gloss": " + ".join(root.get("meaning", "")
                                for root in candidate.get("roots", []) if root.get("meaning")),
            "pronunciation": candidate.get("pronunciation") or candidate.get("ipa"),
            **({"meaning_scope": "invented"} if candidate.get("meaning_scope") == "invented" else {}),
        })
        if len(output) >= count:
            break
    return output


def _culture_alternative_records(entity_id: str, language: str, seed: int,
                                 existing: Iterable[str],
                                 count: int = 8, *,
                                 taken: Optional[_Taken] = None,
                                 tried: Optional[List[list]] = None) -> List[Dict[str, Any]]:
    """Generate people-name alternatives instead of unrelated place labels."""
    taken = _Taken(existing) if taken is None else taken
    mark = taken.mark()
    try:
        return _draw_culture_alternatives(entity_id, language, seed, count, taken, tried)
    finally:
        taken.release(mark)


def _draw_culture_alternatives(entity_id: str, language: str, seed: int,
                               count: int, taken: _Taken,
                               tried: Optional[List[list]] = None) -> List[Dict[str, Any]]:
    import numpy as np
    used, screen = taken.used, taken.screen
    output = []
    identity_seed = sum((i + 1) * ord(char) for i, char in enumerate(entity_id))
    try:
        generator = Language(language, int(seed) + identity_seed + 910_001)
    except KeyError:
        generator = Language("khorash", int(seed) + identity_seed + 910_001)
    for index in range(count * 6):
        rng = np.random.default_rng(int(seed) + identity_seed + index * 7919)
        city = generator.compose(rng, "city")
        name = f"The {generator.demonym(city.get('name'))}"
        if (not name or name in used or screen.any_similar(name, 0.78)):
            if tried is not None:
                tried.append([name, False])
            continue
        if tried is not None:
            tried.append([name, True])
        taken.add(name)
        output.append({
            "name": name,
            "stem": name.removeprefix("The "),
            "language": city.get("lang", language),
            "gloss": " + ".join(root.get("meaning", "")
                                for root in city.get("roots", [])
                                if root.get("meaning")),
            "pronunciation": city.get("pronunciation") or city.get("ipa"),
            **({"meaning_scope": "invented"} if city.get("meaning_scope") == "invented" else {}),
        })
        if len(output) >= count:
            break
    return output


def _own_people(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    """A people named from its own hearth city or realm (``Motuta``, ``The
    Motuta``): one name in two forms, as Rome and the Romans, not two names
    a reader could mix up."""
    pair = {left["type"], right["type"]}
    return (left["feature_id"] == right["feature_id"] and "cultures" in pair
            and bool(pair & {"cities", "realms"}))


#: The alternatives a registry drew, beside the world's checkpoints
#: (world/stage_checkpoint.py), for the next registry to take back.
ALTERNATIVES_MEMO = "name-alternatives.json"
ALTERNATIVES_MEMO_SCHEMA = 1


class AlternativesMemo:
    """Alternatives an earlier registry drew, given back without drawing them.

    A record's alternatives are drafted from its own seed (its id, language,
    kind and count), and each draft is kept or turned down by one test: is
    it a name already taken, or as like one as 0.78 (``_draw_alternatives``)?
    The names taken are this record's and every record's before it, and the
    alternatives kept before it in the same draw. With the same seed and
    the same answers, the drafts and the alternatives are the same.

    Where the names before a record are the earlier registry's, every answer
    is. Where a rebuild renamed, added or lost a place before it, each saved
    draft is tested against only the names that came or went: a kept draft
    stays kept unless a name that came is it or is like it; a turned-down
    draft stays turned down unless a name that went is it or is like it, and
    then it is tested again against every name. All the same, the saved
    alternatives are the alternatives; one different, they are drawn again.
    """

    def __init__(self, identity: str, saved: Optional[Dict[str, Any]] = None):
        self.identity = identity
        held = saved if isinstance(saved, dict) and saved.get("identity") == identity else {}
        self.order_before = list(held.get("order") or [])
        self.held = held.get("entities") if isinstance(held.get("entities"), dict) else {}
        self.entities: Dict[str, Any] = {}
        self.order: List[str] = []
        self.recalled = 0

    @classmethod
    def read(cls, path: str, identity: str) -> "AlternativesMemo":
        try:
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, ValueError):
            saved = None
        return cls(identity, saved)

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_json(path, {"identity": self.identity, "order": self.order,
                                 "entities": self.entities}, compact=True)

    def draw(self, entity_id: str, key: list, taken: "_Taken", draw):
        """The alternatives of ``entity_id``; ``draw(tried)`` draws them,
        noting each draft and whether it was kept in ``tried``."""
        mark = taken.mark()
        held = self.held.get(entity_id)
        if (isinstance(held, dict) and held.get("key") == key
                and self._same_answers(held, taken, mark)):
            output = copy.deepcopy(held["output"])
            self.entities[entity_id] = dict(held, at=mark)
            self.recalled += 1
            return output
        tried: List[list] = []
        output = draw(tried)
        self.entities[entity_id] = {"key": key, "at": mark, "tried": tried,
                                    "output": copy.deepcopy(output)}
        return output

    def _same_answers(self, held: Mapping[str, Any], taken: "_Taken", mark: int) -> bool:
        try:
            at = int(held["at"])
            tried = [(str(name), bool(kept)) for name, kept in held["tried"]]
        except (KeyError, TypeError, ValueError):
            return False
        now = taken._added[:mark]
        if at == mark and self.order_before[:at] == now:
            return True
        before, after = set(self.order_before[:at]), set(now)
        came, went = after - before, before - after
        kept_now: List[str] = []

        def like_any(name: str, others) -> bool:
            return any(similar_at_least(name, other, 0.78) for other in others)

        for name, kept in tried:
            if kept:
                if name in came or like_any(name, came):
                    return False
                kept_now.append(name)
            elif name in went or like_any(name, went):
                # Its refusal may have been a name that went: asked again.
                if not (not name or name in taken.used or name in kept_now
                        or taken.screen.any_similar(name, 0.78) or like_any(name, kept_now)):
                    return False
        return True


def _alternatives_memo_path(world_dir: str) -> str:
    from .stage_checkpoint import cache_dir
    return os.path.join(cache_dir(world_dir), ALTERNATIVES_MEMO)


def _alternatives_memo(world_dir: str, seed: int, specs: Any) -> Optional[AlternativesMemo]:
    """The alternatives the world's last registry drew, for this one to take
    back (:class:`AlternativesMemo`): drawn with the same code, seed and
    tongues, or not taken at all."""
    try:
        from .stage_checkpoint import _code_fingerprint
        identity = json.dumps([ALTERNATIVES_MEMO_SCHEMA, _code_fingerprint(), int(seed), specs],
                              sort_keys=True, default=str)
    except (TypeError, ValueError):
        return None
    return AlternativesMemo.read(_alternatives_memo_path(world_dir), identity)


def build_name_registry(named: Dict[str, Any], seed: int,
                        choices: Optional[Dict[str, Any]] = None, *,
                        memo: Optional[AlternativesMemo] = None) -> Dict[str, Any]:
    """Create stable records and flag confusing pairs among important names.

    ``memo`` gives back the alternatives an earlier registry drew where
    every answer they rest on is the same (:class:`AlternativesMemo`)."""
    choices = choices or {"entities": {}, "banned": []}
    etymologies = named.get("etymology") or {}
    records: List[Dict[str, Any]] = []
    renames: List[bool] = []
    all_primary: List[str] = []
    taken = _Taken()
    for bucket in NAME_BUCKETS:
        values = named.get(bucket) or {}
        if not isinstance(values, dict):
            continue
        for key, generated_name in values.items():
            entity_id = f"{bucket}:{key}"
            major = (bucket != "cities" or str(key).startswith("C")) and bucket != "peaks"
            choice = (choices.get("entities") or {}).get(entity_id, {})
            canonical = choice.get("selected") or generated_name
            etymology = (etymologies.get(bucket) or {}).get(key, {})
            root_gloss = " + ".join(root.get("meaning", "")
                                    for root in etymology.get("roots", []) if root.get("meaning"))
            generated_meaning = (etymology.get("gloss") or root_gloss
                                 if choice.get("respelled_generated") else root_gloss)
            meaning, meaning_source = effective_meaning(
                choice, etymology, canonical, generated_meaning)
            record = {
                "id": entity_id,
                "type": bucket,
                "feature_id": key,
                "generated": generated_name,
                "canonical": canonical,
                "status": "locked" if choice.get("locked") else (
                    "accepted" if choice.get("selected") else "generated"),
                "scope": "major" if major else "local",
                "language": etymology.get("lang"),
                "stem": etymology.get("stem"),
                "gloss": meaning,
                # "author", "suggested", "generated", or "unrecorded" for a
                # chosen name nobody has said the meaning of yet.
                "meaning_source": meaning_source,
                **({"meaning_scope": "invented"} if etymology.get("meaning_scope") == "invented" else {}),
                "generated_gloss": root_gloss,
                # The sound is the generated word's: a chosen name is not said so.
                "pronunciation": None if etymology.get("renamed")
                else etymology.get("pronunciation") or etymology.get("ipa"),
                "phonetic_key": phonetic_key(canonical),
                "alternatives": [],
                "conflicts": [],
                # Choosing a canonical alternative is the author's review.
                # Keep the warning only while the generated form is still the
                # undecided canonical value.
                "review_warnings": (list(etymology.get("review_warnings") or [])
                                    if not choice.get("selected") else []),
                # The in-world year the place took this name, when the
                # author dated it in the Naming studio.
                **({"since_year": choice["since_year"]}
                   if type(choice.get("since_year")) is int else {}),
                # The name this one replaced, kept from the Naming studio.
                **({"replaced": str(choice["replaced"])}
                   if choice.get("replaced") and choice["replaced"] != canonical else {}),
            }
            # Clear of this name and every name before it.
            taken.add(str(canonical))
            if bucket == "cultures":
                language = (named.get("languages") or {}).get(key, "khorash")
                memo_key = ["people", language, 8]

                def draw(tried, entity_id=entity_id, language=language):
                    return _culture_alternative_records(
                        entity_id, language, seed, (), count=8, taken=taken, tried=tried)
            else:
                count = 8 if major else 2
                memo_key = ["place", etymology.get("lang") or "khorash",
                            etymology.get("kind") or "continent", count]

                def draw(tried, entity_id=entity_id, etymology=etymology, count=count):
                    return _alternative_records(
                        entity_id, etymology, seed, (), count=count, taken=taken, tried=tried)
            record["alternatives"] = (draw(None) if memo is None
                                      else memo.draw(entity_id, memo_key, taken, draw))
            records.append(record)
            renames.append(bool(etymology.get("renamed")))
            all_primary.append(canonical)

    if memo is not None:
        memo.order = list(taken._added)
    locked_conflicts = []
    # Compare the invented word, not generic map scaffolding. "The Sea of X"
    # and "The Sea of Y" do not confuse a reader; X and Y might.
    # A people has no stem: "The Dainuese" and "The Daiwakoa" share their
    # article, not their first five letters.
    # A renamed place's stem is of the name it had, and nothing on the map is
    # called that any more.
    words = [(record.get("stem") if not renamed else None)
             or re.sub(r"^the\s+", "", record["canonical"], flags=re.I)
             for record, renamed in zip(records, renames)]
    screen = _SimilarityScreen(words)
    openings: Dict[str, List[int]] = {}
    for index, word in enumerate(words):
        letters = _letters(word)
        if len(letters) >= 5:
            openings.setdefault(letters[:5], []).append(index)
    for i, left in enumerate(records):
        # Only pairs that could pass the similarity test, or share a
        # five-letter opening, are examined -- in the same order as before.
        partners = set(screen.candidates(words[i], 0.72, start=i + 1))
        partners.update(j for j in openings.get(_letters(words[i])[:5], ()) if j > i)
        for j in sorted(partners):
            right = records[j]
            if _own_people(left, right):
                continue
            left_word = words[i]
            right_word = words[j]
            same_opening = _letters(left_word)[:5] == _letters(right_word)[:5]
            # Preserve exact scores for every retained conflict, including the
            # same-opening rule. Reject only mathematically impossible matches.
            if not (same_opening and len(_letters(left_word)) >= 5):
                if not similar_at_least(left_word, right_word, 0.72):
                    continue
            score = similarity(left_word, right_word)
            if score >= 0.72 or (same_opening and len(_letters(left_word)) >= 5):
                severity = "high" if score >= 0.82 or same_opening else "medium"
                left["conflicts"].append({"with": right["id"], "name": right["canonical"],
                                          "similarity": round(score, 3), "severity": severity})
                right["conflicts"].append({"with": left["id"], "name": left["canonical"],
                                           "similarity": round(score, 3), "severity": severity})
                locked_types = _collision_types(
                    left["canonical"], right["canonical"])
                if (left["status"] == right["status"] == "locked"
                        and locked_types):
                    locked_conflicts.append({
                        "left_id": left["id"], "left_name": left["canonical"],
                        "right_id": right["id"], "right_name": right["canonical"],
                        "types": locked_types,
                        "resolution": "author_action_required",
                    })

    major_records = [item for item in records if item["scope"] == "major"]
    conflict_groups = {}
    for scope in ("major", "local"):
        for severity in ("high", "medium"):
            conflict_groups[f"{scope}_{severity}"] = sum(
                1 for item in records
                if item["scope"] == scope
                and any(conflict["severity"] == severity
                        for conflict in item["conflicts"])
            )
    return {
        "schema_version": 2,
        "seed": int(seed),
        "world": named.get("world"),
        "records": records,
        "audit": {
            "total": len(records),
            "exact_collisions": len(all_primary) - len(set(all_primary)),
            "high_conflicts": sum(1 for item in major_records
                                  if any(c["severity"] == "high" for c in item["conflicts"])),
            "local_high_conflicts": sum(1 for item in records
                                        if item["scope"] == "local" and
                                        any(c["severity"] == "high" for c in item["conflicts"])),
            "locked": sum(1 for item in records if item["status"] == "locked"),
            "locked_conflicts": len(locked_conflicts),
            "review_required": sum(
                1 for item in records if item.get("review_warnings")),
            "conflict_groups": conflict_groups,
        },
        "locked_conflicts": locked_conflicts,
        "banned": list(choices.get("banned") or []),
    }


def write_name_registry(world_dir: str, named: Dict[str, Any], seed: int, *,
                        canonical_names: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    choices = load_name_choices(world_dir)
    if canonical_names is not None:
        # A reviewed rename can exist without a name-choice record. Build the
        # displayed registry from final labels while retaining raw provenance;
        # these effective choices are not new persisted author locks.
        choices = copy.deepcopy(choices)
        entities = choices.setdefault('entities', {})
        for bucket in NAME_BUCKETS:
            values = canonical_names.get(bucket) or {}
            if not isinstance(values, dict): continue
            for key, value in values.items():
                entity_id = f'{bucket}:{key}'
                if value != (named.get(bucket) or {}).get(key) or entity_id in entities:
                    entities.setdefault(entity_id, {})['selected'] = value
    specs = specs_from_world_dir(world_dir)
    key = _registry_key(world_dir, named, seed, choices, specs)
    path = os.path.join(world_dir, REGISTRY_FILE)
    with _REGISTRIES_LOCK:
        held = _REGISTRIES.get(os.path.abspath(world_dir))
    if key is not None and held is not None and held[0] == key:
        registry = pickle.loads(held[1])
        atomic_write_json_if_changed(path, registry)
        return registry
    memo = _alternatives_memo(world_dir, seed, specs)
    with installed_tongues(specs):
        registry = build_name_registry(named, seed, choices, memo=memo)
    if memo is not None:
        try:
            memo.save(_alternatives_memo_path(world_dir))
        except OSError:
            pass  # a cache must never cost a save
    offer_past_names(world_dir, registry)
    atomic_write_json(path, registry)
    if key is not None:
        with _REGISTRIES_LOCK:
            _REGISTRIES.pop(os.path.abspath(world_dir), None)
            _REGISTRIES[os.path.abspath(world_dir)] = (key, pickle.dumps(registry, protocol=5))
            while len(_REGISTRIES) > 4:
                _REGISTRIES.pop(next(iter(_REGISTRIES)))
    return registry


#: The registry each world last drew (``write_name_registry``), by a digest of
#: all it was drawn from. Drawing one compares every pair of major names,
#: a tenth of a lore save, though a description or a note changes no name.
_REGISTRIES: Dict[str, Tuple[str, bytes]] = {}
_REGISTRIES_LOCK = threading.Lock()


def _registry_key(world_dir: str, named: Dict[str, Any], seed: int,
                  choices: Dict[str, Any], specs: Any) -> Optional[str]:
    """What a registry is drawn from: the names, seed, choices and tongues.
    None for a world built from a Deep Time era, whose registry also reads
    its history's names off the map (``offer_past_names``)."""
    if os.path.lexists(os.path.join(world_dir, FOUNDATION_FILE)):
        return None
    try:
        return hashlib.blake2b(pickle.dumps((named, int(seed), choices, specs), protocol=5),
                               digest_size=24).hexdigest()
    except (pickle.PicklingError, TypeError, AttributeError, ValueError):
        return None


#: Where a world built from a Deep Time era keeps what its history held
#: before that era (world/geologic_history_eras.py past_geography).
FOUNDATION_FILE = "geologic_foundation.json"


def _past_geography(world_dir: str) -> Dict[str, Any]:
    foundation = read_json(os.path.join(world_dir, FOUNDATION_FILE), {}) or {}
    past = foundation.get("past_geography") if isinstance(foundation, dict) else None
    return past if isinstance(past, dict) else {}


def past_supercontinents(world_dir: str) -> List[Dict[str, Any]]:
    """The supercontinents the world's Deep Time history held before the
    era it was built from, oldest first; none for any other world."""
    rows = _past_geography(world_dir).get("supercontinents")
    return [row for row in rows or [] if isinstance(row, dict) and str(row.get("name") or "").strip()]


def past_landmass_names(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """The name the Deep Time history gave each of the world's continents,
    by continent key (``L1``...): the kept era's landmasses
    (world/geologic_history_eras.py past_geography) are this world's own,
    so each is found under the point the history placed it at.

    The world turns its map to put the seam in open ocean (world/frame.py),
    so the history's longitudes are turned with it; a point that falls just
    off the world's coast takes the nearest land within a few degrees. The
    largest past landmass chooses first, and a continent is named once.
    """
    rows = [row for row in _past_geography(world_dir).get("landmasses") or []
            if isinstance(row, dict) and str(row.get("name") or "").strip()
            and isinstance(row.get("lat"), (int, float)) and isinstance(row.get("lon"), (int, float))]
    if not rows:
        return {}
    import numpy as np
    from .continents import number_labels
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    try:
        with np.load(os.path.join(world_dir, "world_data.npz")) as data:
            if "landmass_id" not in data.files:
                return {}
            labels = np.asarray(data["landmass_id"])
    except (OSError, ValueError):
        return {}
    height, width = labels.shape
    frame = summary.get("frame") or {}
    shift_deg = (float(frame.get("seam_shift_cells") or 0) * 360.0
                 / float(frame.get("grid_width") or width))
    number_of = {label: number for number, label in
                 number_labels(summary.get("landmasses") or []).items()}
    reach = max(2, width // 60)
    found: Dict[str, Dict[str, Any]] = {}
    for row in sorted(rows, key=lambda item: -float(item.get("share_of_land") or 0.0)):
        lon = (float(row["lon"]) + shift_deg + 180.0) % 360.0 - 180.0
        at_row = int(np.clip((90.0 - float(row["lat"])) / 180.0 * height, 0, height - 1))
        at_col = int((lon + 180.0) / 360.0 * width) % width
        rows_near = np.clip(np.arange(at_row - reach, at_row + reach + 1), 0, height - 1)
        cols_near = np.arange(at_col - reach, at_col + reach + 1) % width
        window = labels[np.ix_(rows_near, cols_near)]
        land = np.argwhere(window > 0)
        if not len(land):
            continue
        nearest = land[np.argmin(np.abs(land - reach).sum(axis=1))]
        number = number_of.get(int(window[nearest[0], nearest[1]]))
        key = f"L{number}" if number is not None else None
        if key and key not in found:
            found[key] = row
    return found


#: How far a world's ocean label may lie from the point the history placed
#: an ocean at and still be that ocean, in degrees of arc: ocean labels
#: stand 4,200 km apart (worldbook.py), so a nearer one is the same water.
PAST_OCEAN_REACH_DEG = 50.0


def past_ocean_names(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """The name the Deep Time history gave each of the world's oceans, by
    ocean key (``O1``...): the kept era's oceans are this world's own, so
    each names the world's ocean label nearest the point the history placed
    it at (turned with the world's seam shift, as the continents are),
    within :data:`PAST_OCEAN_REACH_DEG`. The largest past ocean chooses
    first, and an ocean is named once."""
    rows = [row for row in _past_geography(world_dir).get("oceans") or []
            if isinstance(row, dict) and str(row.get("name") or "").strip()
            and isinstance(row.get("lat"), (int, float)) and isinstance(row.get("lon"), (int, float))]
    if not rows:
        return {}
    import numpy as np
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    sites = [site for site in (summary.get("names") or {}).get("ocean_sites") or []
             if isinstance(site, dict) and isinstance(site.get("row"), (int, float))
             and isinstance(site.get("col"), (int, float))]
    if not sites:
        return {}
    try:
        with np.load(os.path.join(world_dir, "world_data.npz")) as data:
            if "landmass_id" not in data.files:
                return {}
            height, width = data["landmass_id"].shape
    except (OSError, ValueError):
        return {}
    frame = summary.get("frame") or {}
    shift_deg = (float(frame.get("seam_shift_cells") or 0) * 360.0
                 / float(frame.get("grid_width") or width))

    def unit(lat, lon):
        lat, lon = np.radians(lat), np.radians(lon)
        return np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])

    labels = [unit(90.0 - (float(site["row"]) + 0.5) / height * 180.0,
                   (float(site["col"]) + 0.5) / width * 360.0 - 180.0) for site in sites]
    found: Dict[str, Dict[str, Any]] = {}
    for row in sorted(rows, key=lambda item: -float(item.get("share_of_planet") or 0.0)):
        at = unit(float(row["lat"]), float(row["lon"]) + shift_deg)
        free = [(float(np.degrees(np.arccos(np.clip(at @ label, -1.0, 1.0)))), index)
                for index, label in enumerate(labels) if f"O{index + 1}" not in found]
        if not free:
            break
        arc, index = min(free)
        if arc <= PAST_OCEAN_REACH_DEG:
            found[f"O{index + 1}"] = row
    return found


def _offer(name: str, gloss: str) -> Dict[str, Any]:
    return {"name": name, "stem": name, "language": None, "gloss": gloss, "source": "deep_time"}


def offer_past_names(world_dir: str, registry: Dict[str, Any]) -> None:
    """Offer each continent of a world built from a Deep Time era the name
    its history gave that very landmass (``past_landmass_names``) and the
    names of the supercontinents the history held, first among its
    alternatives; and each ocean the name the history gave that water
    (``past_ocean_names``) and the names of the world oceans that lay round
    those supercontinents.

    They are offered, never given: each is marked ``source: "deep_time"``,
    so the batch that clears confusing names passes over them, and one the
    world already uses is not offered again. Choosing one takes its gloss
    as the name's meaning, as any suggestion's does.
    """
    past = past_supercontinents(world_dir)
    own = {"continents": past_landmass_names(world_dir), "oceans": past_ocean_names(world_dir)}
    if not past and not any(own.values()):
        return
    used = {str(record.get("canonical") or "").casefold() for record in registry.get("records") or []}
    offered: Dict[str, List[Dict[str, Any]]] = {"continents": [], "oceans": []}
    for row in past:
        ago = row.get("assembled_before_present_myr")
        before = isinstance(ago, (int, float)) and ago > 0
        name = str(row["name"]).strip()
        if name.casefold() not in used:
            offered["continents"].append(_offer(name, (
                f"the supercontinent of {float(ago):,.0f} million years before" if before
                else "the supercontinent this world was built from")))
        ocean = str(row.get("ocean") or "").strip()
        if ocean and ocean.casefold() not in used:
            offered["oceans"].append(_offer(ocean, (
                f"the world ocean round {name}, {float(ago):,.0f} million years before" if before
                else f"the world ocean round {name}, the supercontinent this world was built from")))
    own_gloss = {"continents": "this land's own name in its Deep Time history",
                 "oceans": "this ocean's own name in its Deep Time history"}
    for record in registry.get("records") or []:
        kind = record.get("type")
        if kind not in offered:
            continue
        # The feature's own name in its history comes first, then the
        # supercontinents (or the oceans round them) it was once part of.
        mine = own[kind].get(str(record.get("feature_id")))
        mine_name = str((mine or {}).get("name") or "").strip()
        first = ([_offer(mine_name, own_gloss[kind])]
                 if mine_name and mine_name.casefold() not in used else [])
        held = {str(row.get("name") or "").casefold() for row in record.get("alternatives") or []}
        fresh, seen = [], set()
        for row in first + offered[kind]:
            if row["name"].casefold() not in held | seen:
                fresh.append(row)
                seen.add(row["name"].casefold())
        record["alternatives"] = [*fresh, *(record.get("alternatives") or [])]


def apply_name_choices(named: Dict[str, Any], choices: Dict[str, Any]) -> Dict[str, Any]:
    """Apply accepted names by stable ID before maps and prose are rendered."""
    out = copy.deepcopy(named or {})
    entities = (choices or {}).get("entities") or {}
    old_to_new: Dict[str, str] = {}
    for entity_id, choice in entities.items():
        if ":" not in entity_id or not choice.get("selected"):
            continue
        bucket, key = entity_id.split(":", 1)
        values = out.get(bucket)
        if isinstance(values, dict) and key in values:
            old = values[key]
            values[key] = str(choice["selected"])
            old_to_new[str(old)] = str(choice["selected"])
            if bucket == "cultures":
                demonym = re.sub(
                    r"^the\s+", "", str(choice["selected"]), flags=re.I).strip()
                if demonym and isinstance(out.get("demonyms"), dict):
                    out["demonyms"][key] = demonym
                if demonym and isinstance(out.get("peoples"), dict):
                    out["peoples"][key] = f"the {demonym}"

    for site_bucket in ("ocean_sites", "water_sites", "lake_sites"):
        for site in out.get(site_bucket, []) or []:
            if site.get("name") in old_to_new:
                site["name"] = old_to_new[site["name"]]
    # A summit's site carries its own id, so it follows by id, not by text.
    for site in out.get("peak_sites", []) or []:
        if isinstance(site, dict) and site.get("id") in (out.get("peaks") or {}):
            site["name"] = out["peaks"][site["id"]]

    # The IDs are stable provenance; the parallel display snapshot must follow
    # an author-selected city name rather than preserving the generated label.
    for meta in (out.get("tongues") or {}).values():
        if isinstance(meta, dict) and meta.get("hearth_ids") is not None:
            meta["hearth_names"] = resolve_hearth_display_names(out, meta)
    return out


def choose_name(world_dir: str, entity_id: str, selected: str,
                locked: bool = True, meaning: Optional[str] = None,
                since_year: Any = None, language: Optional[str] = None) -> Dict[str, Any]:
    """Lock a name, with what it means and since when it has been used.

    ``meaning`` is the author's own (an empty string says "no meaning
    recorded"). Left out, a suggested alternative brings the meaning it was
    offered with, and any other new name has none rather than keeping the
    old name's: a tester renamed a town and it went on "meaning" what the
    generated name had meant.

    ``since_year`` is the in-world year the place took this name, dated the
    way a Chronicle event's ``renames`` are, so a book's later-name check
    reads it (world/manuscript/links.py). None leaves the date as it is
    (and a new name drops the old name's date); :data:`NO_SINCE` clears it.

    ``language`` is the tongue it was built in when that is not the place's
    own; the same name saved again keeps it, and any other name drops it."""
    selected = str(selected or "").strip()
    if not selected:
        raise ValueError("A chosen name cannot be empty")
    choices = load_name_choices(world_dir)
    entry = choices["entities"].setdefault(entity_id, {})
    previous = entry.get("selected")
    replaced = _current_names(world_dir).get(entity_id)
    entry.update({"selected": selected, "locked": bool(locked)})
    entry.pop("respelled_generated", None)
    if language:
        entry["language"] = str(language)
    elif selected != previous:
        entry.pop("language", None)
    _record_meaning(world_dir, entity_id, entry, previous, meaning)
    _record_replaced(entry, replaced)
    _record_since(entry, previous, KEEP_SINCE if since_year is None else since_year)
    save_name_choices(world_dir, choices)
    return entry


#: ``since_year`` values for :func:`choose_name`: keep the date, or clear it.
KEEP_SINCE = object()
NO_SINCE = object()
#: The years a name may be dated, as wide as any Chronicle's.
SINCE_YEAR_LIMIT = 1_000_000


def clean_since_year(value: Any) -> Any:
    """An author's "called this since" year: a whole number, or NO_SINCE for blank."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return NO_SINCE
    if isinstance(value, bool):
        raise ValueError("The year must be a whole number.")
    try:
        year = int(str(value).strip()) if isinstance(value, str) else value
    except ValueError:
        raise ValueError("The year must be a whole number.") from None
    if type(year) is not int or abs(year) > SINCE_YEAR_LIMIT:
        raise ValueError("The year must be a whole number.")
    return year


def _current_names(world_dir: str) -> Dict[str, str]:
    """Each record's name as the registry has it now, before a choice changes it."""
    registry = read_json(os.path.join(world_dir, REGISTRY_FILE), {}) or {}
    records = registry.get("records") if isinstance(registry, dict) else None
    return {str(record.get("id")): str(record.get("canonical") or "")
            for record in records or [] if isinstance(record, dict)}


def _record_replaced(entry: Dict[str, Any], replaced: Optional[str]) -> None:
    """Remember the name a new name replaced, the "from" of its dated rename."""
    if replaced and replaced != entry.get("selected"):
        entry["replaced"] = replaced


def _record_since(entry: Dict[str, Any], previous: Optional[str], since_year: Any) -> None:
    """Keep a name choice's date in step with its name: a date belongs to the
    name it was given for, so another name starts undated."""
    if since_year is NO_SINCE:
        entry.pop("since_year", None)
    elif since_year is not KEEP_SINCE:
        entry["since_year"] = since_year
    elif previous != entry.get("selected"):
        entry.pop("since_year", None)


#: A meaning is a phrase, not a page.
MAX_MEANING_CHARS = 200


def clean_meaning(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_MEANING_CHARS]


def _record_meaning(world_dir: str, entity_id: str, entry: Dict[str, Any],
                    previous: Optional[str], meaning: Any) -> None:
    """Keep a name choice's meaning in step with its name."""
    if meaning is not None:
        entry["meaning"] = clean_meaning(meaning)
        entry.pop("meaning_from", None)
        return
    if previous == entry.get("selected"):
        return
    offered = _offered_meaning(world_dir, entity_id, entry.get("selected") or "")
    if offered is not None:
        entry["meaning"] = offered
        entry["meaning_from"] = "suggestion"
    else:
        entry.pop("meaning", None)
        entry.pop("meaning_from", None)


def _offered_meaning(world_dir: str, entity_id: str, selected: str) -> Optional[str]:
    """The gloss a suggested alternative was offered with, if `selected` is
    one of this name's suggestions."""
    registry = read_json(os.path.join(world_dir, REGISTRY_FILE), {}) or {}
    for record in registry.get("records") or []:
        if not isinstance(record, dict) or record.get("id") != entity_id:
            continue
        for alternative in record.get("alternatives") or []:
            if isinstance(alternative, dict) and alternative.get("name") == selected:
                return clean_meaning(alternative.get("gloss"))
    return None


def effective_meaning(choice: Optional[Dict[str, Any]], etymology: Optional[Dict[str, Any]],
                      current_name: Optional[str], generated: Optional[str]) -> tuple:
    """What a name means now, and whose word that is.

    Returns ``(meaning, source)``: the author's meaning ("author"), the
    meaning a chosen suggestion was offered with ("suggested"), the
    generated gloss while the name is still the generated one ("generated"),
    or "" for a name the author chose without saying ("unrecorded")."""
    choice = choice or {}
    if "meaning" in choice:
        source = "suggested" if choice.get("meaning_from") == "suggestion" else "author"
        return clean_meaning(choice.get("meaning")), source
    if choice.get("respelled_generated"):
        return str(generated or ""), "generated"
    if is_renamed(choice, etymology, current_name):
        return "", "unrecorded"
    return str(generated or ""), "generated"


def is_renamed(choice: Optional[Dict[str, Any]], etymology: Optional[Dict[str, Any]],
               current_name: Optional[str]) -> bool:
    """Whether a name is no longer the word its etymology describes."""
    if (choice or {}).get("respelled_generated"):
        return False
    selected = (choice or {}).get("selected")
    generated_name = (etymology or {}).get("name")
    if selected and selected != generated_name:
        return True
    return bool(current_name and generated_name and current_name != generated_name)


def _legacy_gloss(parts: List[Dict[str, Any]]) -> str:
    """The gloss generators before the relation fix wrote for these roots:
    every compound read "head of the modifier", so a head that was already a
    relation doubled ("throne of of the underground")."""
    from .names import _first_sense, _strip_grammar
    senses = [_strip_grammar(_first_sense(p["meaning"])) for p in parts]
    senses = [s for s in senses if s and s != "the"]
    if len(senses) < 2:
        return senses[0] if senses else "the unnamed"
    head, mod = senses[-1], senses[0]
    return head if head == mod else f"{head} of the {mod}"


def follow_root_meanings(record: Dict[str, Any], gloss: Optional[str],
                         meanings: Optional[Dict[str, str]] = None) -> Optional[str]:
    """A generated gloss read again from the record's roots, in place.

    The gloss is written once, when the name is built. Two things leave it
    behind: a generator that has since learnt to read the roots better (a
    world saved before the relation fix still says "throne of of the
    underground"), and an author who gave a root a new meaning in the
    Lexicon, so ``Wic`` means "harbour" now but every name built on it still
    meant "trading place". ``meanings`` is the record's tongue's re-glossed
    roots, keyed by the lowercase spelling (``lexicon.root_meanings``).

    Each root's meaning becomes the Lexicon's, with the generator's kept as
    ``generated_meaning`` so this can be applied again, and undone, safely.
    The gloss is re-read only when it is demonstrably the one composed from
    those roots; any other gloss (a meaning someone wrote) is returned as it
    was. Returns the gloss the record should carry."""
    from .names import _compose_gloss, _legacy_compose_gloss, kept_noun
    roots = [r for r in (record.get("roots") or []) if isinstance(r, dict) and r.get("form")]
    if not roots:
        return gloss
    meanings = meanings or {}

    if not any("generated_meaning" in root or meanings.get(str(root["form"]).lower())
               for root in roots):
        # With no root edits the original, previous and restored readings
        # coincide. Older generated glosses still receive their correction.
        if gloss is None:
            return None
        parts = [{"meaning": str(root.get("meaning") or "")} for root in roots]
        current = _compose_gloss(parts)
        if gloss == current or str(gloss) in (_legacy_compose_gloss(parts), _legacy_gloss(parts)):
            return current
        return gloss

    def read(rows):
        # Each root as the gloss reads it: a re-glossed noun stays a noun.
        parts = []
        for r in rows:
            meaning = str(r.get("meaning") or "")
            part = {"meaning": meaning}
            if "generated_meaning" in r and kept_noun(str(r.get("generated_meaning") or ""), meaning):
                part["as"] = "noun"
            parts.append(part)
        return parts

    base = [{"meaning": str(r.get("generated_meaning", r.get("meaning")) or "")} for r in roots]
    before = [{"meaning": str(r.get("meaning") or "")} for r in roots]
    composed = {_compose_gloss(base), _legacy_compose_gloss(base), _legacy_gloss(base),
                _compose_gloss(before), _legacy_compose_gloss(before), _legacy_gloss(before),
                _compose_gloss(read(roots))}
    for root, original in zip(roots, base):
        meaning = meanings.get(str(root["form"]).lower())
        if meaning and meaning != original["meaning"]:
            root["generated_meaning"] = original["meaning"]
            root["meaning"] = meaning
        elif "generated_meaning" in root:
            root["meaning"] = root.pop("generated_meaning")
    if gloss is None or str(gloss) not in composed:
        return gloss
    return _compose_gloss(read(roots))


def apply_name_meanings(names: Dict[str, Any], choices: Optional[Dict[str, Any]],
                        root_meanings: Optional[Dict[str, Dict[str, str]]] = None) -> Dict[str, Any]:
    """Make every etymology record say what its name means now, in place.

    The Compendium, gazetteer, handbooks and exports all read a name's meaning
    from ``names["etymology"]``, which is written once from the generated
    name. A rename left it there. The generated gloss is kept beside it as
    ``generated_gloss`` so this can be applied again, and undone, safely.

    ``root_meanings`` is the world's Lexicon re-glossings by tongue
    (``lexicon.root_meanings``): a generated name built on a root the author
    gave a new meaning means what its roots mean now
    (:func:`follow_root_meanings`)."""
    entities = (choices or {}).get("entities") or {}
    etymologies = (names or {}).get("etymology") or {}
    for bucket, records in etymologies.items():
        if not isinstance(records, dict):
            continue
        current_bucket = names.get(bucket)
        for key, record in records.items():
            if not isinstance(record, dict):
                continue
            if bucket == "world":
                current = names.get("world") if isinstance(names.get("world"), str) else None
                entity_id = "world:world"
            else:
                current = current_bucket.get(key) if isinstance(current_bucket, dict) else None
                entity_id = f"{bucket}:{key}"
            generated = follow_root_meanings(
                record, record.get("generated_gloss", record.get("gloss")),
                (root_meanings or {}).get(str(record.get("generated_lang") or record.get("lang") or "")))
            choice = entities.get(entity_id)
            meaning, source = effective_meaning(choice, record, current, generated)
            # The roots and the sound describe the generated word; a renamed
            # place shows them as what it was once called, not as its own.
            if is_renamed(choice, record, current):
                record["renamed"] = True
            else:
                record.pop("renamed", None)
            # A name the author built in another of the world's tongues is in
            # that tongue; undone, the place speaks its own again.
            chosen_tongue = (choice or {}).get("language") if record.get("renamed") else None
            if chosen_tongue:
                record.setdefault("generated_lang", record.get("lang"))
                record["lang"] = chosen_tongue
            elif "generated_lang" in record:
                record["lang"] = record.pop("generated_lang")
            if source == "generated":
                record.pop("generated_gloss", None)
                record.pop("meaning_source", None)
                if generated is not None:
                    record["gloss"] = generated
                continue
            record["generated_gloss"] = generated or ""
            record["gloss"] = meaning
            record["meaning_source"] = source
    return names
