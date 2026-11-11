"""How one name was built: its tongue and dialect, each root and where that
root came from, and how the roots were put together.

A name in CartoVox is made, not drawn from a list (world/names.py): a speech
community of a tongue picks roots for what the place is, joins them, and the
map wraps the word in the scaffolding its kind prints ("The Cove of ...").
A root may be the tongue's own, a loanword the dialect took from the
neighbours it lives beside, or -- in a daughter tongue -- its parent's word
worn by the author's sound changes (world/sound_changes.py). This says each
step in plain sentences, each a message (world/ui_text.py), so a writer can
see why the place is called what it is and build more names the same way.

It reads the saved record and the tongue as the generator spells it now; it
writes nothing and changes no name.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Dict, List, Mapping, Optional

from . import sound_changes
from .ui_text import Text

_BANKS = ("prefixes", "stems", "suffixes")


def _plain(text: Any) -> str:
    """A form as compared: lower case, without marks."""
    return "".join(ch for ch in unicodedata.normalize("NFD", str(text or "").lower())
                   if not unicodedata.combining(ch))


def _morpheme(spec: Mapping[str, Any], form: str) -> Optional[Mapping[str, Any]]:
    """The tongue's root spelled ``form``, if it has one."""
    wanted = _plain(form)
    for bank in _BANKS:
        for morpheme in spec.get(bank) or []:
            if _plain(morpheme.get("form")) == wanted:
                return morpheme
    return None


def _label(specs: Mapping[str, Mapping[str, Any]], key: str) -> str:
    spec = specs.get(key) or {}
    return str(spec.get("label") or str(key).split(":")[-1].replace("-", " ").title())


def changes_made(was: str, rules: List[Mapping[str, Any]], vowels: List[str]) -> List[str]:
    """The rules that changed ``was``, in the order they ran, as written."""
    out: List[str] = []
    word = str(was)
    for rule in rules:
        after = sound_changes.apply(word, [rule], vowels)
        if after != word:
            out.append(sound_changes.write(rule))
            word = after
    return out


def explain(record: Mapping[str, Any], spec: Optional[Mapping[str, Any]],
            specs: Mapping[str, Mapping[str, Any]],
            dialect: Optional[Mapping[str, Any]] = None) -> List[Text]:
    """The steps that made the name ``record`` (an etymology record), each
    a sentence. ``dialect`` is the speech community nearest the place:
    ``{"hearth": its name, "loan_from": the tongue it borrows from}``.
    Empty for a name the author chose or one with no roots on record."""
    roots = [row for row in record.get("roots") or [] if isinstance(row, Mapping) and row.get("form")]
    if record.get("renamed") or not roots:
        return []
    key = str(record.get("lang") or "")
    tongue = _label(specs, key)
    steps: List[Text] = []
    hearth = (dialect or {}).get("hearth")
    lender = (dialect or {}).get("loan_from")
    if hearth:
        steps.append(Text("In {tongue}, as it is spoken around {hearth}.", tongue=tongue, hearth=hearth))
    else:
        steps.append(Text("In {tongue}.", tongue=tongue))
    if hearth and lender:
        steps.append(Text("That dialect borrows words from {lender}.", lender=_label(specs, lender)))
    spec = spec or {}
    rules = [dict(rule) for rule in spec.get("changes") or []]
    vowels = list((spec.get("sounds") or {}).get("vowels") or sound_changes.DEFAULT_VOWELS)
    parent = _label(specs, spec["parent"]) if spec.get("parent") else ""
    for row in roots:
        form, meaning = str(row["form"]), str(row.get("meaning") or "")
        own = _morpheme(spec, form)
        made = changes_made(str(own["was"]), rules, vowels) if own is not None and own.get("was") else []
        if made and parent:
            steps.append(Text("{form} “{meaning}” is {parent}’s {was}, changed by {changes}.",
                              form=form, meaning=meaning, parent=parent, was=own["was"],
                              changes="; ".join(made)))
        elif own is not None:
            steps.append(Text("{form} “{meaning}” is a root of {tongue}.",
                              form=form, meaning=meaning, tongue=tongue))
        elif lender and _morpheme(specs.get(lender) or {}, form) is not None:
            steps.append(Text("{form} “{meaning}” is a loanword from {lender}.",
                              form=form, meaning=meaning, lender=_label(specs, lender)))
        else:
            steps.append(Text("{form} “{meaning}”.", form=form, meaning=meaning))
    stem = str(record.get("stem") or "")
    joined = "".join(str(row["form"]) for row in roots)
    if stem and len(roots) > 1:
        steps.append(Text("Put together: {parts} make {stem}.",
                          parts=" + ".join(str(row["form"]) for row in roots), stem=stem))
    elif stem and _plain(stem) != _plain(joined):
        steps.append(Text("{root} is written {stem}.", root=joined, stem=stem))
    name = str(record.get("name") or "")
    if name and stem and name != stem:
        steps.append(Text("On the map: {name}.", name=name))
    return steps


def dialect_near(assignments: Any, positions: Mapping[str, tuple], lang: str,
                 lat: Optional[float], lon: Optional[float], distance) -> Optional[Dict[str, Any]]:
    """The hearth of tongue ``lang`` nearest (lat, lon), from the saved
    hearth assignments, as ``{"hearth_id", "loan_from"}``; ``distance`` is
    the world's own great-circle measure."""
    if lat is None or lon is None or not isinstance(assignments, list):
        return None
    best: Optional[Dict[str, Any]] = None
    best_km = None
    for row in assignments:
        if not isinstance(row, Mapping) or row.get("family") != lang:
            continue
        spot = positions.get(str(row.get("hearth_id")))
        if not spot:
            continue
        km = distance(lat, lon, spot[0], spot[1])
        if best_km is None or km < best_km:
            best_km = km
            best = {"hearth_id": str(row["hearth_id"]), "loan_from": row.get("loan_from")}
    return best
