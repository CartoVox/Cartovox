"""Names that mean what the author asks, in the place's own tongue.

An author who knows what a place should be called in plain words ("the black
harbour", "iron ford") and not in the world's tongue asks for it here. Each
word is looked up in the dictionary of the tongue the place is named in (its
roots and what they mean, the same dictionary the world's names are built
from), and the roots are joined the way that tongue joins them. A word the
tongue has no root for is not invented: the nearest root by sense is used and
said to be the nearest, and a word with nothing near it is reported unread.

Every candidate says which root carries which word, how it is said, whether
the world already uses the name or one that sounds like it, and keeps the
map's wording for the kind of place ("The Reach of …"). Nothing is saved:
choosing one is the ordinary locked name choice, with its meaning.
"""
from __future__ import annotations

import itertools
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

MAX_WORDS = 3
MAX_CANDIDATES = 12
MAX_MEANING_CHARS = 120

#: Words that carry grammar, not meaning.
STOP_WORDS = frozenset((
    "a", "an", "and", "at", "by", "for", "from", "in", "into", "is", "it",
    "its", "of", "on", "or", "our", "that", "the", "their", "to", "under",
    "upon", "where", "which", "who", "with",
))

#: What a word is about, in the tag vocabulary every root in every family
#: is labelled with (world/names.py). Used only when the tongue has no root
#: that means the word itself.
CONCEPTS: Dict[str, Tuple[str, ...]] = {}
for _tags, _words in (
    (("land",), "land country field plain meadow home homeland earth ground place stead valley vale dale hill island isle shore coast"),
    (("water",), "water river stream brook lake sea ocean harbour harbor port bay cove inlet ford spring well pool mere marsh fen tide wave rain"),
    (("sky",), "sky heaven heavens star stars moon cloud clouds high height"),
    (("sun",), "sun sunlight dawn day bright light gold golden summer noon"),
    (("night",), "night dusk evening twilight"),
    (("dark",), "dark darkness shadow shade black gloom grey gray"),
    (("ice",), "ice snow frost winter cold glacier rime"),
    (("white",), "white pale silver bright pearl"),
    (("fire",), "fire flame burning burnt ash ember embers smoke forge red"),
    (("stone",), "stone rock mountain mountains peak crag cliff hill ridge tower wall fort fortress hold keep iron"),
    (("sand",), "sand desert dune dunes waste wastes"),
    (("dry",), "dry thirst barren dust drought"),
    (("depths",), "deep depths abyss below under underground cave hollow pit"),
    (("plant",), "tree trees wood woods forest grove oak ash green leaf garden vine flower thorn root"),
    (("air",), "wind storm breath air gale song voice"),
    (("sacred",), "holy sacred god gods temple spirit shrine blessed prayer saint priest"),
    (("void",), "void empty nothing lost silence silent hidden"),
    (("death",), "death dead grave tomb bone bones barrow ghost end"),
    (("blood",), "blood kin family clan wolf red heart"),
    (("war",), "war battle sword spear shield guard watch soldier victory fight host"),
    (("craft",), "craft smith forge iron hammer mill work maker bridge road"),
    (("trade",), "trade market merchant coin gold harbour harbor port salt wealth fair"),
    (("power",), "king queen lord lady crown throne power ruler realm empire mighty great"),
    (("time",), "old ancient elder age ages first last long eternal new time"),
    (("land", "blood"), "people folk tribe nation"),
    (("power", "land"), "kingdom dominion duchy county"),
    (("land", "craft"), "hall house city town village"),
    (("water", "land"), "fjord firth estuary delta"),
    (("war", "stone"), "teeth tooth fang fangs claw claws horn horns"),
    (("sky", "death"), "raven crow eagle hawk"),
    (("land", "blood"), "bear boar stag deer horse"),
    (("fire", "void"), "dragon wyrm serpent snake"),
    (("war", "craft"), "gate door"),
):
    for _word in _words.split():
        CONCEPTS[_word] = tuple(dict.fromkeys(CONCEPTS.get(_word, ()) + _tags))

#: The word a map prints a place of each saved kind as, when the world's
#: own record does not say.
BUCKET_KINDS = {
    "cities": "city", "realms": "realm", "rivers": "river", "lakes": "lake",
    "ranges": "range", "deserts": "desert", "continents": "continent",
    "oceans": "sea", "waters": "sea", "powers": "city", "cultures": "city",
}


def meaning_words(meaning: str) -> Tuple[List[str], List[str]]:
    """The content words of a meaning, in order, and the ones past the limit."""
    words = [word for word in re.findall(r"[a-z]+", str(meaning or "").lower()[:MAX_MEANING_CHARS])
             if word not in STOP_WORDS]
    words = list(dict.fromkeys(words))
    return words[:MAX_WORDS], words[MAX_WORDS:]


def _singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("ches", "shes", "sses", "xes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _senses(meaning: str) -> List[Tuple[str, List[str]]]:
    """A root's senses and their words: 'yard, hold' -> [('yard', ['yard']), ('hold', ['hold'])]."""
    out = []
    for chunk in re.split(r"[,;/]", str(meaning or "")):
        words = [_singular(word) for word in re.findall(r"[a-z]+", chunk.lower())
                 if word not in STOP_WORDS]
        if words:
            out.append((chunk.strip(), words))
    return out


def _roots(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for bank in ("prefixes", "stems", "suffixes"):
        for morpheme in spec.get(bank) or []:
            rows.append({**morpheme, "bank": bank, "senses": _senses(morpheme.get("meaning"))})
    return rows


def roots_for(word: str, roots: Sequence[Dict[str, Any]], limit: int = 4) -> List[Dict[str, Any]]:
    """The roots that mean `word`, best first; else the nearest by sense.

    Exact: a sense that is the word ("iron"), then a sense that holds it
    ("ice-born", "black milk"), first senses before later ones. Nearest: a
    root labelled with what the word is about (harbour is water and trade).
    """
    target = _singular(word)
    scored = []
    for index, root in enumerate(roots):
        best = None
        for position, (text, sense) in enumerate(root["senses"]):
            if sense == [target]:
                score = 0 + position
            elif target in sense:
                score = 10 + position + len(sense)
            else:
                continue
            if best is None or score < best[0]:
                best = (score, text)
        if best is not None:
            scored.append((best[0], index, root, best[1]))
    if scored:
        scored.sort(key=lambda row: (row[0], row[1]))
        return [{**row[2], "match": "exact", "sense": row[3]} for row in scored[:limit]]
    tags = CONCEPTS.get(target) or CONCEPTS.get(word) or ()
    if not tags:
        return []
    near = [(-sum(1 for tag in root.get("tags") or () if tag in tags), len(root.get("tags") or ()), index, root)
            for index, root in enumerate(roots)
            if any(tag in tags for tag in root.get("tags") or ())]
    near.sort(key=lambda row: row[:3])
    return [{**row[3], "match": "near", "sense": _first(row[3].get("meaning"))} for row in near[:limit]]


def _order_fit(chosen: Sequence[Dict[str, Any]]) -> int:
    """How far a run of roots strays from how the tongue builds a word:
    prefixes lead and suffixes close."""
    cost = 0
    last = len(chosen) - 1
    for position, root in enumerate(chosen):
        if root["bank"] == "prefixes" and position != 0:
            cost += 2
        if root["bank"] == "suffixes" and position != last:
            cost += 2
    return cost


def _wrapper(record: Dict[str, Any]) -> str:
    """How the map prints this place around its bare name ("The Reach of {}")."""
    stem = str(record.get("stem") or "")
    printed = str(record.get("generated") or "")
    if stem and printed and printed != stem:
        match = re.search(rf"(?<![\w']){re.escape(stem)}(?![\w'])", printed)
        if match:
            return printed[:match.start()] + "{}" + printed[match.end():]
    return "{}"


def _record(world_dir: str, entity_id: str) -> Dict[str, Any]:
    from .manifest import read_json
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    for row in registry.get("records") or []:
        if isinstance(row, dict) and row.get("id") == entity_id:
            return {"record": row, "registry": registry}
    if entity_id.startswith("regions:"):
        key = entity_id.partition(":")[2]
        report = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
        names = (read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}).get("names") or {}
        etymology = ((names.get("etymology") or {}).get("physiography") or {}).get(key) or {}
        for region in report.get("regions") or []:
            if str(region.get("id")) == key:
                row = {"id": entity_id, "type": "regions", "canonical": region.get("name") or region.get("label"),
                       "language": etymology.get("lang"), "stem": etymology.get("stem"),
                       "generated": etymology.get("name"), "kind": region.get("naming_kind", "continent")}
                return {"record": row, "registry": {"records": list(registry.get("records") or []) + [
                    {"canonical": r.get("name")} for r in report.get("regions") or []]}}
    raise KeyError(f"{entity_id} is not a name in this world")


def _language_and_kind(world_dir: str, record: Dict[str, Any]) -> Tuple[Optional[str], str]:
    from .manifest import read_json
    bucket, _, key = str(record.get("id") or "").partition(":")
    kind = str(record.get("kind") or BUCKET_KINDS.get(bucket, "city"))
    language = record.get("language")
    names = (read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}).get("names") or {}
    etymology = ((names.get("etymology") or {}).get(bucket) or {}).get(key) or {}
    kind = str(etymology.get("kind") or kind)
    if bucket == "cultures":
        language = language or (names.get("languages") or {}).get(key)
    language = language or etymology.get("lang")
    return (str(language) if language else None), kind


def _suggestion_record(world_dir: str, entity_id: str, draft: Optional[Dict[str, str]],
                       tongue: str = "") -> Dict[str, Any]:
    """Draft suggestions have no saved identity or implied language assignment.
    A saved place is named in its own tongue, or in the ``tongue`` asked for."""
    if draft is None:
        found = _record(world_dir, entity_id)
        from .names import family_catalog, family_specs, installed_tongues
        from .tongues import specs_from_world_dir
        with installed_tongues(specs_from_world_dir(world_dir)):
            if tongue and tongue not in family_specs():
                raise ValueError("Choose an available language family")
            languages = family_catalog()
        record = {**found["record"], "language": tongue} if tongue else found["record"]
        return {**found, "record": record, "languages": languages}
    from .manifest import read_json
    from .names import family_catalog, family_specs, installed_tongues
    from .tongues import specs_from_world_dir
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    regions = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    registry = {"records": list(registry.get("records") or []) + [
        {"canonical": row.get("name")} for row in list(lore.get("religions") or []) + list(regions.get("regions") or [])
    ] + [{"canonical": lore.get("world_name")}]}
    kind = draft.get("kind", "city")
    if kind not in {"city", "realm", "continent", "sea", "river", "lake", "range", "desert", "forest", "bay", "gulf", "bog", "marsh", "swamp"}:
        raise ValueError("Choose a supported kind of name")
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = family_specs()
        language = draft.get("language") or next((row.get("language") for row in registry.get("records") or []
            if row.get("language") in specs), next(iter(specs)))
        if language not in specs:
            raise ValueError("Choose an available language family")
        return {"record": {"id": entity_id, "canonical": str(draft.get("name") or "your draft")[:120],
            "language": language, "kind": kind}, "registry": registry, "languages": family_catalog()}


def _preferences(style: str, starts: str) -> str:
    if style not in ("balanced", "short"):
        raise ValueError("Choose balanced or short names")
    starts = str(starts or "").strip()
    if len(starts) > 12 or any(not (char.isalpha() or char in "'-") for char in starts):
        raise ValueError("Starting sounds should be up to 12 letters, apostrophes or hyphens")
    return starts.casefold()


def _fits_preferences(stem: str, style: str, starts: str) -> bool:
    return (not starts or stem.casefold().startswith(starts)) and (
        style != "short" or len(re.sub(r"[^\w]", "", stem)) <= 9)


def generated_suggestions(world_dir: str, entity_id: str, seed: int = 0,
                          style: str = "balanced", count: int = MAX_CANDIDATES, starts: str = "",
                          draft: Optional[Dict[str, str]] = None, tongue: str = "") -> Dict[str, Any]:
    """Fresh, deterministic suggestions; never alter the registry or choices.

    Screen the entire world, including local names, rather than only the
    names encountered earlier while the registry was written.
    """
    import numpy as np
    from .manifest import read_json
    from .names import Language, _is_ugly, _stable_hash, family_label, family_specs, installed_tongues
    from .naming import _SimilarityScreen
    from .tongues import specs_from_world_dir

    starts = _preferences(style, starts)
    seed = int(seed)
    if not 0 <= seed <= 2 ** 31 - 1:
        raise ValueError("The suggestion seed is out of range")
    count = max(1, min(MAX_CANDIDATES, int(count)))
    found = _suggestion_record(world_dir, entity_id, draft, tongue)
    record, registry = found["record"], found["registry"]
    language_key, kind = _language_and_kind(world_dir, record)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    choices = read_json(os.path.join(world_dir, "name_choices.json"), {}) or {}
    others = [str(row.get("canonical") or "") for row in registry.get("records") or []
              if isinstance(row, dict)]
    # Keep bare forms as well: map scaffolding must not hide a collision.
    others += [str(row.get("stem") or "") for row in registry.get("records") or []
               if isinstance(row, dict)]
    others += [str(name) for name in choices.get("banned") or []]
    screen = _SimilarityScreen([name for name in others if name])
    taken = {name.casefold() for name in others}
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = family_specs()
        if language_key not in specs:
            raise ValueError(f"{record.get('canonical')} has no tongue recorded. You can still type your own name.")
        spec = specs[language_key]
        language = Language(language_key, _stable_hash(("suggestions", entity_id, summary.get("seed", 0))) % (2 ** 31))
        result = {"entity_id": entity_id, "name": record.get("canonical"), "tongue": family_label(language_key),
                  "language": language_key, "kind": kind, "mode": "generated", "candidates": [],
                  "languages": found.get("languages", [])}
        wrapper = _wrapper(record)
        rng = np.random.default_rng(_stable_hash(("suggestions", entity_id, summary.get("seed", 0), seed, style)) % (2 ** 31))
        for _ in range(count * (200 if starts else 40)):
            candidate = language.compose(rng, kind)
            stem = candidate["stem"]
            if (candidate.get("review_warnings") or _is_ugly(stem, spec)
                    or not _fits_preferences(stem, style, starts)):
                continue
            said = language.demonym(stem) if record.get("type") == "cultures" else stem
            if style == "short" and len(re.sub(r"[^\w]", "", said)) > 9:
                continue
            name = f"The {said}" if record.get("type") == "cultures" else wrapper.replace("{}", stem)
            if screen.any_similar(said, 0.78) or name.casefold() in taken:
                continue
            readable, ipa = language.say(said)
            result["candidates"].append({"name": name, "stem": said, "say": readable, "ipa": ipa,
                "meaning": " + ".join(root["meaning"] for root in candidate["roots"]),
                "roots": candidate["roots"], "taken": "", "like": ""})
            screen.add(said)
            if len(result["candidates"]) >= count:
                break
        return result


def suggest(world_dir: str, entity_id: str, meaning: str,
            count: int = MAX_CANDIDATES, style: str = "balanced", starts: str = "",
            draft: Optional[Dict[str, str]] = None, tongue: str = "") -> Dict[str, Any]:
    """Names for one place that mean `meaning`, in the tongue it is named in
    or the one asked for."""
    import numpy as np
    from .names import (Language, _glue, _is_ugly, _preferred_pool, _stable_hash, _tidy,
                        _title, family_label, family_specs, installed_tongues)
    from .naming import _SimilarityScreen, similar_at_least
    from .tongues import specs_from_world_dir

    starts = _preferences(style, starts)
    found = _suggestion_record(world_dir, str(entity_id or ""), draft, tongue)
    record, registry = found["record"], found["registry"]
    words, dropped = meaning_words(meaning)
    if not words:
        raise ValueError("Say what the name should mean, in a word or a few")
    language_key, kind = _language_and_kind(world_dir, record)
    bucket = str(record.get("type") or "")
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = family_specs()
        if language_key not in specs:
            raise ValueError(f"{record.get('canonical')} has no tongue recorded, so there is no dictionary to read")
        spec = specs[language_key]
        tongue = family_label(language_key)
        language = Language(language_key, _stable_hash(("by-meaning", entity_id)) % (2 ** 31))
        roots = _roots(spec)
        read, unread = [], []
        for word in words:
            matches = [{**match, "word": word} for match in roots_for(word, roots)]
            (read if matches else unread).append((word, matches))
        result = {"entity_id": entity_id, "name": record.get("canonical"), "tongue": tongue,
                  "language": language_key, "kind": kind, "words": words, "languages": found.get("languages", []),
                  "read": [{"word": word, "match": matches[0]["match"],
                            "roots": [{"form": _title(m["form"]), "meaning": m["sense"]} for m in matches]}
                           for word, matches in read],
                  "unread": [word for word, _ in unread], "dropped": dropped, "candidates": []}
        if not read:
            return result
        # A single word is a name on its own, or the head of one: joined to a
        # root that says what kind of place it is, which the candidate names.
        heads: List[Dict[str, Any]] = []
        if len(read) == 1:
            pool = _preferred_pool(spec.get("suffixes") or [], kind) + _preferred_pool(spec.get("stems") or [], kind)
            chosen_forms = {m["form"] for m in read[0][1]}
            for root in pool:
                if root["form"] not in chosen_forms and root["form"] not in {h["form"] for h in heads}:
                    heads.append({**root, "bank": "suffixes" if root in (spec.get("suffixes") or []) else "stems",
                                  "match": "added", "sense": _first(root.get("meaning"))})
                if len(heads) >= 6:
                    break
        runs: List[Tuple[int, List[Dict[str, Any]]]] = []
        # A root that means the whole of it ("river crossing") says it alone.
        whole = [_singular(word) for word in words]
        if len(whole) > 1:
            runs.extend((-10 + index, [{**root, "word": " ".join(words), "match": "exact", "sense": text}])
                        for index, (root, text) in enumerate(
                            (root, text) for root in roots for text, sense in root["senses"] if sense == whole))
        options = [matches[:3] for _, matches in read]
        for combo in itertools.product(*options):
            combo = list(combo)
            if len({root["form"] for root in combo}) < len(combo):
                continue
            cost = sum(options[i].index(root) for i, root in enumerate(combo)) * 3 + _order_fit(combo)
            cost += sum(4 for root in combo if root["match"] == "near")
            runs.append((cost, combo))
            if len(read) == 1:
                runs.extend((cost + 5 + position, combo + [head]) for position, head in enumerate(heads))
        runs.sort(key=lambda row: row[0])

        taken = {str(row.get("canonical") or "").lower(): row.get("canonical")
                 for row in registry.get("records") or [] if isinstance(row, dict) and row.get("id") != entity_id}
        others = [str(row.get("stem") or row.get("canonical") or "") for row in registry.get("records") or []
                  if isinstance(row, dict) and row.get("id") != entity_id]
        screen = _SimilarityScreen(others)
        loose = {**spec, "min_len": 4, "max_len": max(int(spec.get("max_len", 12)), 16)}
        wrapper = _wrapper(record)
        seen, named = set(), set()
        for _, combo in runs:
            rng = np.random.default_rng(_stable_hash(("glue", entity_id, tuple(r["form"] for r in combo))) % (2 ** 31))
            raw = _glue(rng, [root["form"] for root in combo], spec)
            raw = raw.strip("'-") if spec.get("sounds") else _tidy(raw)
            stem = _title(raw)
            if not stem or stem.lower() in seen or _is_ugly(stem, loose):
                continue
            seen.add(stem.lower())
            # A people is called by its demonym, which is cut from the word.
            said = language.demonym(stem) if bucket == "cultures" else stem
            if not _fits_preferences(said, style, starts):
                continue
            name = f"The {said}" if bucket == "cultures" else wrapper.replace("{}", stem)
            if name.lower() in named:
                continue
            named.add(name.lower())
            readable, ipa = language.say(said)
            like = ""
            for index in screen.candidates(stem, 0.78):
                if similar_at_least(stem, screen.names[index], 0.78):
                    like = screen.names[index]
                    break
            result["candidates"].append({
                "name": name, "stem": stem, "say": readable, "ipa": ipa,
                "meaning": " + ".join(root["sense"] for root in combo),
                "roots": [{"form": _title(root["form"]), "meaning": root["sense"], "word": root.get("word", ""),
                           "match": root["match"]} for root in combo],
                "taken": taken.get(name.lower()) or "",
                "like": like,
            })
            if len(result["candidates"]) >= count:
                break
    return result


def _first(meaning: Any) -> str:
    from .names import _first_sense
    return _first_sense(meaning or "")
