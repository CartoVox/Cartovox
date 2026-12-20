"""Build the shipped tongues' data files from their public-domain sources.

    python3 tools/build_shipped_tongues.py            # write assets/tongues/*.json
    python3 tools/build_shipped_tongues.py --check    # exit 1 if a file is stale

Each shipped tongue (world/shipped_tongues.py) has a source text beside its
data file: ``assets/tongues/<id>-source.txt``. This reads the source, gathers
every word with Dee's English for it, decides a part of speech only where
the text makes it plain, and learns the tongue's sound flavour (letters,
clusters, lengths, endings) from the words themselves. Nothing here is
copied from a compiled dictionary; see the source file's header for the
editions used.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from world.lexicon import _DESCRIBING, _tags_for  # noqa: E402

TONGUES = {
    "enochian": {
        "name": "Enochian",
        "blurb": ("The angelic language John Dee and Edward Kelley recorded in 1583-1585: "
                  "the words of the Angelic Keys with Dee's own English, the thirty Aethyrs "
                  "and their governors, the letters and the angels of the diaries."),
        "source": {
            "short": "Dee and Kelley's Angelic Keys (1584), as printed by Casaubon (1659)",
            "editions": [
                "Meric Casaubon, A True & Faithful Relation of What Passed for Many Yeers "
                "Between Dr. John Dee ... and Some Spirits (London, 1659)",
                "John Dee, 48 Claves Angelicae (British Library Sloane MS 3191, 1584)",
                "John Dee, Liber Scientiae, Auxilii et Victoriae Terrestris (Sloane MS 3191, 1585)",
                "John Dee, Liber Loagaeth (Sloane MS 3189, 1583)",
                "John Dee, De Heptarchia Mystica (Sloane MS 3191) and the spiritual diaries "
                "of 1582-1587",
                "Aleister Crowley, Liber LXXXIV vel Chanokh, The Equinox I.7-8 (London, 1912), "
                "for word order only",
            ],
            "licence": "Public domain: every source was printed or written before 1913.",
            "file": "assets/tongues/enochian-source.txt",
        },
    },
}

CLOSED = {
    "conjunction": {"and", "or", "but", "for", "as", "for why", "because", "wherefore", "therefore",
                    "nor", "until", "neither", "even as", "to the intent that"},
    "preposition": {"of", "upon", "unto", "under", "above", "amongst", "among", "before",
                    "with", "in", "according to", "within", "on", "into"},
    "pronoun": {"i", "you", "they", "it", "these", "those", "whose", "which", "whom", "this",
                "thee", "her", "o you", "o thou"},
}
NUMBER_WORDS = {"one", "two", "five", "six", "eight", "nine", "twelve", "a thousand"}
FUNCTION_PARTS = {"conjunction", "preposition", "pronoun", "numeral", "interjection", "verb"}
#: A gloss that opens with one of these says what a word does, not what it
#: names, so no place name is built on it.
NOT_A_NAME = frozenset("""
i you they he she it we are is was be been have hath has had shall may let can not which that
whose whom to unto and or but as how there these those his her their your my our thy thee
make making giving gave come sing appear move arise open visit behold over another vomit
bind gather bring cast add destroy weave burn roar remain sleep fall sink run lift apply
them herein always all continually successively also him us me wherein moreover saith
sayeth hast laid cried greater wherefore therefore whereas
""".split())
_LEAD = re.compile(r"^(?:(?:of|in|with|unto|to|from|on|upon|for|amongst|than|like unto|into)\s+)?"
                   r"(?:(?:the|a|an|his|her|their|your|my|our|thy|its|own)\s+)*", re.I)


def _name_gloss(gloss: str) -> str:
    """A gloss as a name part means it: "of the seas" is "seas" once it is
    glued to another root (the root keeps Dee's whole English in the
    dictionary)."""
    return _LEAD.sub("", gloss).strip() or gloss


def _names_a_thing(gloss: str) -> bool:
    words = gloss.lower().split()
    if not words or words[0] in NOT_A_NAME:
        return False
    head = _name_gloss(gloss).lower().split()
    if not head or head[-1] == "of" or head[0] in ("at", "of", "beside", "toward", "own", "to",
                                                    "in", "on", "from", "by", "the"):
        return False
    return not head[0].endswith(("ing", "est", "eth")) \
        and not head[-1].endswith("ed") and head[0] not in NOT_A_NAME


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _part_of(gloss: str) -> str:
    low = gloss.lower().strip()
    if re.fullmatch(r"\d+", low) or low in NUMBER_WORDS:
        return "numeral"
    for part, words in CLOSED.items():
        if low in words:
            return part
    if re.fullmatch(r"[a-z]+eth", low):
        return "verb"
    words = low.split()
    if words and words[0] in ("the", "a", "an") and len(words) >= 2 \
            and words[-1] not in _DESCRIBING and words[-1] not in ("mighty", "half"):
        return "noun"
    return ""


def parse_source(text: str) -> Dict[str, Dict[str, Any]]:
    """Every word of the source: its glosses in order, parts and citations."""
    words: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()

    def add(form: str, gloss: str, cite: str, part: str = "") -> None:
        form = form.strip().lower()
        gloss = " ".join(gloss.split())
        if not form or not gloss:
            raise ValueError(f"empty word or gloss: {form!r} = {gloss!r}")
        row = words.setdefault(form, {"glosses": [], "parts": [], "cites": []})
        if gloss.lower() not in [g.lower() for g in row["glosses"]]:
            row["glosses"].append(gloss)
        row["parts"].append(part or _part_of(gloss))
        if cite not in row["cites"]:
            row["cites"].append(cite)

    section, key = "", ""
    aethyrs: Dict[str, int] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            head = line[1:].split()
            section = head[0]
            key = head[1] if len(head) > 1 else ""
            continue
        if section == "key":
            match = re.fullmatch(r"([a-z]+)\s*=\s*(.+?)(?:\s+\[([a-z]+)\])?", line)
            if not match:
                raise ValueError(f"key {key}: cannot read {line!r}")
            cite = "Call of the Aethyrs" if key == "19" else f"Key {key}"
            add(match.group(1), match.group(2), cite, match.group(3) or "")
        elif section == "aethyrs":
            number, name = line.split()
            aethyrs[name] = int(number)
            add(name, f"the {_ordinal(int(number))} Aethyr", "Liber Scientiae", "noun")
        elif section == "governors":
            aethyr, names = line.split(":", 1)
            number = aethyrs[aethyr.strip()]
            for name in names.split():
                add(name, f"a governor of the {_ordinal(number)} Aethyr ({aethyr.strip()})",
                    "Liber Scientiae", "noun")
        elif section == "letters":
            name, letter = [part.strip() for part in line.split("=", 1)]
            add(name, f"the letter {letter}", "Liber Loagaeth", "noun")
        elif section == "names":
            name, said = [part.strip() for part in line.split("=", 1)]
            cite = "De Heptarchia Mystica" if "Heptarchic" in said else "Dee's diaries"
            add(name, said, cite, "noun")
        else:
            raise ValueError(f"line outside a section: {line!r}")
    return words


def _cite_text(cites: List[str]) -> str:
    keys = [c.split()[1] for c in cites if c.startswith("Key ")]
    rest = [c for c in cites if not c.startswith("Key ")]
    out = []
    if keys:
        out.append(("Key " if len(keys) == 1 else "Keys ") + ", ".join(keys))
    return "; ".join(out + rest)


def roots_from(words: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for form, row in words.items():
        parts = {p for p in row["parts"]}
        part = parts.pop() if len(parts) == 1 else ""
        out.append({"form": form, "meaning": " / ".join(row["glosses"][:6]), "part": part,
                    "cite": _cite_text(row["cites"])})
    return sorted(out, key=lambda r: r["form"])


def _runs(form: str) -> int:
    letters = re.sub(r"ch|sh|th|ph", "C", form)
    return max((len(m) for m in re.findall(r"[^aeiouy]+", letters)), default=0)


def flavour_from(tongue_id: str, roots: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The sound flavour, learned from the words: which vowels fill, how
    long and how clustered its roots are, which endings it favours."""
    called = [r for r in roots if r["cite"].startswith(("Key", "Call"))]
    content = []
    for r in called:
        gloss = r["meaning"].split(" / ")[0]
        if r["part"] in FUNCTION_PARTS or not re.search(r"[aeiouy]", r["form"]) \
                or re.search(r"\d", gloss) or gloss.lower().startswith(("o you", "o thou")) \
                or not 3 <= len(r["form"]) <= 9 or _runs(r["form"]) > 2 \
                or not _names_a_thing(gloss):
            continue
        content.append({"form": r["form"], "gloss": _name_gloss(gloss), "tags": _tags_for(gloss)})
    letters = Counter(ch for r in called for ch in r["form"])
    vowels = [v for v, _n in sorted(((v, letters[v]) for v in "aeiou"), key=lambda kv: -kv[1])]
    lengths = sorted(len(r["form"]) for r in content)
    pct = lambda q: lengths[min(len(lengths) - 1, int(q * len(lengths)))]
    endings = Counter(r["form"][-2:] for r in content)
    common = [e for e, _n in endings.most_common(10)]
    runs = Counter(_runs(r["form"]) for r in called)
    aethyrs = [{"form": r["form"], "gloss": r["meaning"], "tags": ["sky", "sacred"]}
               for r in roots if r["cite"] == "Liber Scientiae" and len(r["form"]) == 3
               and re.search(r"[aeiouy]", r["form"])]
    row = lambda m: [m["form"], m["gloss"], m["tags"]]
    prefixes = [row(m) for m in content if 3 <= len(m["form"]) <= 6]
    stems = [row(m) for m in content if 4 <= len(m["form"]) <= 8]
    suffixes = [row(m) for m in content if len(m["form"]) <= 4 and m["form"][-2:] in common]
    suffixes += [row(m) for m in aethyrs]
    return {
        "label": TONGUES[tongue_id]["name"],
        "blurb": "Dee's angelic tongue: z, q and v among open a and o vowels, as in Zacar, "
                 "Madriax and Babalon.",
        "stress": "penultimate", "apostrophe": 0.0, "joiners": ["", ""],
        "max_cluster": 2, "hard_cluster": 3,
        "fill_vowels": vowels[:3],
        "min_len": max(4, pct(0.25) + 1), "max_len": min(14, pct(0.9) * 2),
        "patterns": [["prefix", "stem"], ["stem", "suffix"], ["prefix", "suffix"],
                     ["stem", "stem"], ["prefix", "stem", "suffix"]],
        "generic": {"range": ["Mountains", "Heights"], "river": ["River", "Water"],
                    "sea": ["Sea", "Waters"], "gulf": ["Gulf", "Bay"], "bay": ["Bay", "Cove"],
                    "strait": ["Strait", "Narrows"], "forest": ["Forest", "Wood"],
                    "desert": ["Desert", "Waste"], "lake": ["Lake", "Mere"],
                    "realm": ["Realm", "Kingdom"]},
        "prefixes": prefixes, "stems": stems, "suffixes": suffixes,
        "profile": {"vowels": {v: letters[v] for v in vowels},
                    "consonant_runs": dict(sorted(runs.items())),
                    "endings": common, "root_lengths": {"p25": pct(0.25), "p90": pct(0.9)}},
    }


def build(tongue_id: str) -> Dict[str, Any]:
    meta = TONGUES[tongue_id]
    with open(os.path.join(ROOT, meta["source"]["file"]), "r", encoding="utf-8") as handle:
        words = parse_source(handle.read())
    roots = roots_from(words)
    return {"schema_version": 1, "id": tongue_id, "name": meta["name"], "blurb": meta["blurb"],
            "source": meta["source"], "flavour": flavour_from(tongue_id, roots), "roots": roots}


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if a data file is stale")
    args = parser.parse_args(argv)
    stale = 0
    for tongue_id in TONGUES:
        path = os.path.join(ROOT, "assets", "tongues", f"{tongue_id}.json")
        text = json.dumps(build(tongue_id), ensure_ascii=False, indent=1) + "\n"
        current = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        if args.check:
            if current != text:
                print(f"{path} is stale; run tools/build_shipped_tongues.py")
                stale += 1
            continue
        if current != text:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        data = json.loads(text)
        flavour = data["flavour"]
        print(f"{tongue_id}: {len(data['roots'])} roots; flavour banks "
              f"{len(flavour['prefixes'])}/{len(flavour['stems'])}/{len(flavour['suffixes'])}")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
