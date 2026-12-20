"""Hearing a name: a tongue's pronunciation as a plan a speech synthesiser says.

The gazetteer already writes how every name is said -- its syllables, the
one its tongue stresses, and the IPA (world/names.py pronounce). This turns
that same reading into sounds with lengths: each vowel with its formants
(the resonances that make an "a" an "a"), each consonant as the noise,
burst, hum or glide it is, and a pitch line that rises on the stressed
syllable and falls at the end of the line. web/tongue-voice.js synthesises
the plan in the browser (a small formant synthesiser in the manner of
Klatt's), so nothing is recorded, downloaded or sent anywhere.

The plan is drawn from the name and the tongue alone: the same name in the
same tongue always sounds the same, and each tongue has a voice of its own
(a little higher or lower, a little quicker or slower), seeded by its key.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ui_text import Text

#: The longest line said at once, as Say it in takes.
MAX_CHARS = 280
MAX_WORDS = 40

#: Vowel formants F1, F2, F3 in Hz (an adult speaker, after Peterson and
#: Barney and the IPA chart's cardinal vowels).
VOWELS: Dict[str, Tuple[int, int, int]] = {
    "i": (280, 2250, 2890), "ɪ": (400, 1920, 2560), "e": (400, 2050, 2650),
    "ɛ": (550, 1770, 2490), "æ": (690, 1660, 2490), "a": (760, 1400, 2500),
    "ɑ": (720, 1100, 2450), "ɒ": (650, 950, 2450), "ɔ": (590, 880, 2540),
    "o": (450, 800, 2620), "ʊ": (450, 1030, 2380), "u": (310, 870, 2250),
    "ə": (500, 1500, 2500), "ʌ": (640, 1190, 2390), "y": (280, 1800, 2200),
    "ø": (400, 1600, 2300), "œ": (550, 1500, 2400), "ɨ": (320, 1500, 2400),
    "ɯ": (330, 1300, 2400),
}

#: Letters an author's own sounds may use that the IPA reading passes
#: through as written, said as the nearest sound.
LETTERS: Dict[str, str] = {
    "ä": "ɛ", "ö": "ø", "ü": "y", "å": "ɔ", "ë": "ə", "ï": "i", "ÿ": "i",
    "â": "ɑ", "ê": "e", "î": "i", "ô": "o", "û": "u",
    "à": "a", "è": "ɛ", "ì": "i", "ò": "ɔ", "ù": "u",
    "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ý": "i",
    "ã": "a", "õ": "o", "ĩ": "i", "ũ": "u", "ẽ": "e",
    "ă": "ə", "ĕ": "ɛ", "ĭ": "ɪ", "ŏ": "ɔ", "ŭ": "ʊ",
    "ñ": "ɲ", "ç": "s", "ł": "w", "ß": "s", "ř": "r", "ś": "ʃ", "ć": "tʃ",
    "ź": "ʒ", "ż": "ʒ", "đ": "d", "ħ": "h", "ğ": "ɣ", "ş": "ʃ", "ţ": "ts",
    "ĥ": "x", "ĝ": "dʒ", "ĵ": "ʒ", "ŝ": "ʃ", "c": "k", "q": "ʔ",
}

#: Where in the mouth a consonant is made, as the second formant it bends
#: a neighbouring vowel towards (its locus) with the first and third.
_PLACE = {
    "lab": (300, 900, 2200), "den": (320, 1500, 2600), "alv": (300, 1750, 2650),
    "pal": (280, 2150, 2900), "vel": (300, 1950, 2400), "glot": (500, 1500, 2500),
}

#: Every consonant: its manner, whether it is voiced, where it is made and,
#: for a noise, the band the noise sits in (centre and width, Hz) and how
#: loud it is.
CONSONANTS: Dict[str, Dict[str, Any]] = {
    "p": dict(kind="stop", voiced=False, place="lab", ff=900, fb=1600, burst=.5),
    "b": dict(kind="stop", voiced=True, place="lab", ff=900, fb=1600, burst=.35),
    "t": dict(kind="stop", voiced=False, place="alv", ff=4200, fb=2200, burst=.8),
    "d": dict(kind="stop", voiced=True, place="alv", ff=3600, fb=2000, burst=.55),
    "k": dict(kind="stop", voiced=False, place="vel", ff=2200, fb=1100, burst=.8),
    "g": dict(kind="stop", voiced=True, place="vel", ff=2000, fb=1000, burst=.55),
    "ʔ": dict(kind="stop", voiced=False, place="glot", ff=1500, fb=3000, burst=0),
    "f": dict(kind="fric", voiced=False, place="lab", ff=7000, fb=5000, fric=.3),
    "v": dict(kind="fric", voiced=True, place="lab", ff=7000, fb=5000, fric=.18),
    "θ": dict(kind="fric", voiced=False, place="den", ff=6500, fb=5000, fric=.25),
    "ð": dict(kind="fric", voiced=True, place="den", ff=6000, fb=5000, fric=.15),
    "s": dict(kind="fric", voiced=False, place="alv", ff=5600, fb=2400, fric=1.0),
    "z": dict(kind="fric", voiced=True, place="alv", ff=5400, fb=2400, fric=.6),
    "ʃ": dict(kind="fric", voiced=False, place="pal", ff=2900, fb=1600, fric=.9),
    "ʒ": dict(kind="fric", voiced=True, place="pal", ff=2800, fb=1600, fric=.55),
    "x": dict(kind="fric", voiced=False, place="vel", ff=1700, fb=900, fric=.55),
    "ɣ": dict(kind="fric", voiced=True, place="vel", ff=1600, fb=900, fric=.35),
    "h": dict(kind="aspirate", voiced=False, place="glot"),
    "tʃ": dict(kind="affricate", voiced=False, place="pal", ff=2900, fb=1600, fric=.9),
    "dʒ": dict(kind="affricate", voiced=True, place="pal", ff=2800, fb=1600, fric=.55),
    "ts": dict(kind="affricate", voiced=False, place="alv", ff=5600, fb=2400, fric=1.0),
    "dz": dict(kind="affricate", voiced=True, place="alv", ff=5400, fb=2400, fric=.6),
    "m": dict(kind="nasal", voiced=True, place="lab", f=(280, 1000, 2200)),
    "n": dict(kind="nasal", voiced=True, place="alv", f=(280, 1700, 2600)),
    "ɲ": dict(kind="nasal", voiced=True, place="pal", f=(280, 2100, 2800)),
    "ŋ": dict(kind="nasal", voiced=True, place="vel", f=(280, 2000, 2700)),
    "l": dict(kind="liquid", voiced=True, place="alv", f=(360, 1250, 2750)),
    "r": dict(kind="liquid", voiced=True, place="alv", f=(450, 1300, 1800), trill=True),
    "j": dict(kind="glide", voiced=True, place="pal", f=(280, 2200, 3000)),
    "w": dict(kind="glide", voiced=True, place="lab", f=(300, 650, 2200)),
}

#: Two IPA letters said as one sound, read before either alone.
_PAIRS = ("tʃ", "dʒ", "ts", "dz")
_STRESS_MARK = "ˈ"
_LONG = "ː"

#: Lengths in milliseconds at an even pace.
VOWEL_MS = 90
PAUSE_WORD_MS = 70
PAUSE_COMMA_MS = 220
PAUSE_STOP_MS = 380


def _seed(*parts: Any) -> int:
    raw = "\x1f".join(str(part) for part in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:4], "big")


def voice_of(tongue: Optional[str]) -> Dict[str, Any]:
    """The tongue's speaker: base pitch (Hz), pace and breathiness, the same
    for every name it says."""
    value = _seed("voice", tongue or "")
    return {
        "f0": 96 + value % 48,
        "rate": round(.92 + (value >> 8) % 17 / 100, 2),
        "breath": round(.04 + (value >> 16) % 12 / 100, 2),
    }


# ---------------------------------------------------------------------------
# Reading a word
# ---------------------------------------------------------------------------

def _fold(word: str) -> str:
    """A word in plain letters for the generic syllable reading, which reads
    a to z only: Ölund is read Olund, not lund."""
    from .names import MARKED_LETTERS
    out = []
    for ch in unicodedata.normalize("NFC", word):
        if ch.lower() in MARKED_LETTERS:
            out.append(ch)
            continue
        bare = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        out.append(bare if bare.isascii() else ch)
    return "".join(out)


def word_syllables(word: str, spec: Optional[Mapping[str, Any]]) -> List[str]:
    """The word's syllables as the tongue reads them (names.Language.syllables)."""
    from .names import _syllables, _unaccent
    sounds = (spec or {}).get("sounds")
    if sounds:
        from .tongue_sounds import split_syllables
        parts: List[str] = []
        for chunk in re.split(r"[\s\-']+", _unaccent(word)):
            if chunk:
                parts.extend(split_syllables(chunk, sounds))
        return parts or [word.lower()]
    return _syllables(_fold(word))


def read_word(word: str, spec: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """How one word is said in the tongue: its readable form, its IPA (the
    gazetteer's own, world/names.py pronounce) and which syllable is stressed."""
    from .names import pronounce, stress_index
    from .shipped_tongues import reading
    reader = reading(spec)
    if reader:
        # A shipped tongue's own reading (world/shipped_tongues.py).
        say, ipa = reader[0](word)
        parts = [part for part in ipa.strip("/").split(".") if part]
        stressed = next((i for i, part in enumerate(parts) if part.startswith("ˈ")), 0)
        return {"text": word, "say": say, "ipa": ipa, "syllables": reader[1](word),
                "stressed": stressed}
    stress = str((spec or {}).get("stress") or "penultimate")
    syllables = word_syllables(word, spec)
    say, ipa = pronounce(word, stress, syllables=syllables)
    return {"text": word, "say": say, "ipa": ipa, "syllables": syllables,
            "stressed": stress_index(syllables, stress)}


def _phones(syllable_ipa: str) -> List[Tuple[str, bool]]:
    """One syllable's IPA as sounds: (symbol, long). A letter the reading
    passed through is said as its nearest sound; anything else is silent."""
    text = unicodedata.normalize("NFC", syllable_ipa.replace(_STRESS_MARK, "").lower())
    out: List[Tuple[str, bool]] = []
    i = 0
    while i < len(text):
        two = text[i:i + 2]
        if two in _PAIRS:
            out.append((two, False))
            i += 2
            continue
        ch = text[i]
        i += 1
        if ch == _LONG or ch == ":":
            if out:
                out[-1] = (out[-1][0], True)
            continue
        if ch in LETTERS and ch not in VOWELS and ch not in CONSONANTS:
            out.append((LETTERS[ch], False))
            continue
        if ch in VOWELS or ch in CONSONANTS:
            # A doubled consonant is one long one.
            if out and out[-1][0] == ch and ch in CONSONANTS:
                out[-1] = (ch, True)
                continue
            out.append((ch, False))
    return out


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def _vowel_segment(symbol: str, glide_to: Optional[str], long: bool, stressed: bool,
                   final: bool) -> Dict[str, Any]:
    ms = VOWEL_MS * (1.5 if stressed else 1.0)
    if long or glide_to:
        ms *= 1.55
    if final:
        ms *= 1.3
    segment = {"p": symbol + (glide_to or "") + (_LONG if long else ""), "kind": "vowel",
               "ms": ms, "voice": 1.0, "f": list(VOWELS[symbol])}
    if glide_to:
        segment["to"] = list(VOWELS[glide_to])
    return segment


def _consonant_segment(symbol: str, long: bool, before_vowel: bool, stressed: bool) -> Dict[str, Any]:
    spec = CONSONANTS[symbol]
    kind = spec["kind"]
    voiced = bool(spec["voiced"])
    locus = list(spec.get("f") or _PLACE[spec["place"]])
    segment: Dict[str, Any] = {"p": symbol, "kind": kind, "voice": 0.0, "f": locus}
    if kind == "stop":
        closure = 45 if voiced else 55
        vot = (50 if stressed else 35) if (before_vowel and not voiced and symbol != "ʔ") else 8
        segment.update(closure=closure * (1.6 if long else 1.0), burst=spec["burst"], vot=vot,
                       ff=spec["ff"], fb=spec["fb"], voice=.22 if voiced else 0.0)
        segment["ms"] = segment["closure"] + 12 + vot
    elif kind == "affricate":
        segment.update(closure=45, burst=.4, ff=spec["ff"], fb=spec["fb"], fric=spec["fric"],
                       voice=.3 if voiced else 0.0)
        segment["ms"] = 45 + 75
    elif kind == "fric":
        segment.update(ff=spec["ff"], fb=spec["fb"], fric=spec["fric"], voice=.45 if voiced else 0.0)
        segment["ms"] = (95 if symbol in ("s", "ʃ", "z", "ʒ") else 85) * (.85 if voiced else 1.0)
    elif kind == "aspirate":
        segment.update(asp=.7)
        segment["ms"] = 60
    elif kind == "nasal":
        segment.update(voice=.62, nasal=True)
        segment["ms"] = 65
    elif kind == "liquid":
        segment.update(voice=.8)
        if spec.get("trill"):
            segment["trill"] = True
        segment["ms"] = 60 if spec.get("trill") else 55
    else:  # glide
        segment.update(voice=.85)
        segment["ms"] = 50
    if long:
        segment["ms"] *= 1.6
    if stressed:
        segment["ms"] *= 1.1
    return segment


def _word_segments(word: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The word's sounds in order, each marked with its syllable's stress."""
    ipa = str(word["ipa"]).strip("/")
    syllables = [part for part in ipa.split(".") if part]
    out: List[Dict[str, Any]] = []
    for index, syllable in enumerate(syllables):
        stressed = syllable.startswith(_STRESS_MARK) or (len(syllables) == 1)
        final = index == len(syllables) - 1
        phones = _phones(syllable)
        # A syllable's first two vowels are one gliding vowel, as the
        # reading's diphthongs (ai, au, ei, oi) are; a third starts again.
        k = 0
        while k < len(phones):
            symbol, long = phones[k]
            if symbol in VOWELS:
                glide = None
                if (not long and k + 1 < len(phones) and phones[k + 1][0] in VOWELS):
                    glide = phones[k + 1][0]
                    long = phones[k + 1][1]
                    k += 1
                segment = _vowel_segment(symbol, glide, long, stressed, final)
            else:
                ahead = phones[k + 1][0] if k + 1 < len(phones) else None
                if ahead is None and index + 1 < len(syllables):
                    following = _phones(syllables[index + 1])
                    ahead = following[0][0] if following else None
                segment = _consonant_segment(symbol, long, ahead in VOWELS, stressed)
            segment["stress"] = stressed
            segment["syllable"] = index
            out.append(segment)
            k += 1
    return out


def _pause(ms: float, mark: str = "") -> Dict[str, Any]:
    return {"p": mark or " ", "kind": "pause", "ms": ms, "voice": 0.0, "f": [500, 1500, 2500]}


def _ipa_words(ipa: str, text: str) -> List[Dict[str, Any]]:
    """Words written already in IPA (a dossier's "/ˈvɑ.lɛn/"), each with
    its stressed syllable, said exactly as written."""
    out = []
    for chunk in re.findall(r"[^\s/]+", ipa):
        syllables = [part for part in chunk.split(".") if part]
        if not syllables:
            continue
        stressed = next((i for i, part in enumerate(syllables) if part.startswith(_STRESS_MARK)), 0)
        out.append({"text": text, "say": "", "ipa": f"/{chunk}/", "stressed": stressed})
    return out


def plan(text: Any, spec: Optional[Mapping[str, Any]] = None, tongue: Optional[str] = None,
         ipa: Any = None) -> Dict[str, Any]:
    """The words of ``text`` as the tongue says them, and the sounds to
    synthesise: every segment's kind, length (ms), formants and pitch.
    ``ipa``, when given, is the pronunciation already written (a dossier's)
    and is said as it is; ``text`` is then only its name.

    ValueError for empty text, or text longer than :data:`MAX_CHARS`.
    """
    line = " ".join(str(text or "").split())
    written = " ".join(str(ipa or "").split())
    if written and len(written) <= MAX_CHARS:
        return _planned(_ipa_words(written, line), [], line or written, spec, tongue)
    if not line:
        raise ValueError(Text("Give a name or a line to say."))
    if len(line) > MAX_CHARS:
        raise ValueError(Text("A line to say is at most {count} characters.", count=MAX_CHARS))
    tokens = re.findall(r"[^\W\d_](?:[^\W\d_]|['’-](?=[^\W\d_]))*|[.!?;:,]", line)
    return _planned([], tokens, line, spec, tongue)


def _planned(given: List[Dict[str, Any]], tokens: Sequence[str], line: str,
             spec: Optional[Mapping[str, Any]], tongue: Optional[str]) -> Dict[str, Any]:
    """The plan for words already read (``given``) or for ``tokens`` to read."""
    voice = voice_of(tongue)
    words: List[Dict[str, Any]] = []
    segments: List[Dict[str, Any]] = []
    question = line.rstrip().endswith("?")
    for word in given:
        said = _word_segments(word)
        if not said:
            continue
        if segments:
            segments.append(_pause(PAUSE_WORD_MS))
        for segment in said:
            segment["word"] = len(words)
        words.append(word)
        segments.extend(said)
    for token in tokens:
        if not token[0].isalpha():
            if segments and segments[-1]["kind"] == "pause":
                segments.pop()
            segments.append(_pause(PAUSE_COMMA_MS if token in ",;:" else PAUSE_STOP_MS, token))
            continue
        if len(words) >= MAX_WORDS:
            break
        word = read_word(token.replace("’", "'"), spec)
        said = _word_segments(word)
        if not said:
            continue
        if segments and segments[-1]["kind"] != "pause":
            segments.append(_pause(PAUSE_WORD_MS))
        for segment in said:
            segment["word"] = len(words)
        words.append({key: word[key] for key in ("text", "say", "ipa", "stressed")})
        segments.extend(said)
    while segments and segments[-1]["kind"] == "pause":
        segments.pop()
    if not words:
        raise ValueError(Text("Give a name or a line with letters to say."))
    _prosody(segments, voice, question)
    total = sum(segment["ms"] for segment in segments)
    stress = str((spec or {}).get("stress") or "penultimate")
    return {
        "tongue": tongue, "stress": stress, "text": line,
        "ipa": " ".join(word["ipa"] for word in words),
        "say": " ".join(word["say"] for word in words if word["say"]),
        "words": words, "voice": voice, "segments": segments,
        "duration_ms": round(total),
    }


def _prosody(segments: List[Dict[str, Any]], voice: Mapping[str, Any], question: bool) -> None:
    """Pace, pitch and loudness over the line: the pitch drifts down as a
    speaker's breath runs out, lifts on each stressed syllable, and falls at
    the end of a statement (rises at the end of a question)."""
    rate = float(voice["rate"])
    for segment in segments:
        segment["ms"] = round(segment["ms"] / rate, 1)
    total = sum(segment["ms"] for segment in segments) or 1.0
    last_vowel = max((i for i, s in enumerate(segments) if s["kind"] == "vowel"), default=-1)
    at = 0.0
    for index, segment in enumerate(segments):
        middle = (at + segment["ms"] / 2) / total
        at += segment["ms"]
        pitch = float(voice["f0"]) * (1.06 - .12 * middle)
        if segment.get("stress") and segment["kind"] != "pause":
            pitch *= 1.15
        gain = 1.0 if segment.get("stress") else .74
        if index == last_vowel:
            pitch *= 1.22 if question else .88
        segment["f0"] = round(pitch, 1)
        segment["gain"] = gain
        segment["breath"] = voice["breath"]


# ---------------------------------------------------------------------------
# A saved world's tongues
# ---------------------------------------------------------------------------

def _realm_tongue(names: Mapping[str, Any], wanted: str) -> Optional[str]:
    """The tongue the realm called ``wanted`` speaks."""
    languages = names.get("languages") or {}
    for fid, name in (names.get("realms") or {}).items():
        label = name.get("name") if isinstance(name, Mapping) else name
        if wanted in {str(fid).casefold(), str(label or "").casefold()} and languages.get(fid):
            return str(languages[fid])
    return None


def resolve_tongue(names: Mapping[str, Any], specs: Mapping[str, Any],
                   candidates: Sequence[Any]) -> Optional[str]:
    """The first of ``candidates`` that names a tongue: its key, its label,
    or a realm that speaks it. None when none does."""
    spoken = names.get("tongues") if isinstance(names.get("tongues"), Mapping) else {}
    for raw in candidates:
        wanted = str(raw or "").strip()
        if not wanted:
            continue
        if wanted in spoken or wanted in specs:
            return wanted
        folded = wanted.casefold()
        for key, meta in spoken.items():
            label = meta.get("label") if isinstance(meta, Mapping) else None
            if folded in {str(key).casefold(), str(label or "").casefold(),
                          str(key).split(":")[-1].replace("-", " ").casefold()}:
                return str(key)
        for key in specs:
            if folded == str(key).casefold():
                return str(key)
        realm = _realm_tongue(names, folded)
        if realm:
            return realm
    return None


def world_plan(world_dir: str, text: Any, candidates: Sequence[Any] = (), ipa: Any = None) -> Dict[str, Any]:
    """:func:`plan` for a saved world: ``text`` said in the first tongue the
    ``candidates`` name (a key, a label or a realm), with that tongue's
    stress and syllables, or its voice saying ``ipa`` as written; in the
    plain reading when no tongue is named or found."""
    import os
    from .manifest import read_json
    from .names import family_specs, installed_tongues
    from .tongues import specs_from_world_dir
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary.get("names"), Mapping) else {}
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = family_specs()
    key = resolve_tongue(names, specs, candidates)
    spec = specs.get(key) if key else None
    out = plan(text, spec, key, ipa)
    meta = (names.get("tongues") or {}).get(key) if key else None
    out["label"] = (str(meta.get("label")) if isinstance(meta, Mapping) and meta.get("label")
                    else (str(key).split(":")[-1].replace("-", " ").title() if key else None))
    return out
