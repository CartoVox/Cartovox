"""Literal mineral requests shared by described regions and deposit placement."""
from __future__ import annotations

import re

#: Words that make a mineral's name a request for a deposit when they stand
#: next to it: "silver veins", "deposits of salt", "hills rich in gold".
#: Anywhere else in the sentence they do not: "a rich kingdom of salt
#: traders" asks for no salt.
CONTEXT_NOUNS = (r"deposits?|ores?|veins?|lodes?|mines?|mining|minerals?|gems?|gemstones?"
                 r"|metals?|geodes?")


def _request_spans(text, names):
    """Spans of the mineral names a context noun stands next to.

    A list counts as a whole: "amethyst, tin and silver deposits" and
    "deposits of tin and silver" ask for every mineral they name.
    """
    name = "|".join(re.escape(value) for value in sorted(names, key=len, reverse=True))
    listed = rf"(?:{name})(?:\s*(?:,|\band\b|\bor\b|&)\s*(?:{name}))*"
    spans = []
    for pattern in (rf"\b({listed})[\s-]+(?:{CONTEXT_NOUNS})\b",
                    rf"\b(?:{CONTEXT_NOUNS}|rich)\s+(?:of|in|with)\s+({listed})\b"):
        spans.extend(match.span(1) for match in re.finditer(pattern, text))
    return spans


def read_requests(text):
    from .deposits import MINERALS

    text = str(text or '').lower().replace('–', '-').replace('—', '-')

    def positive(start):
        before = re.split(r'[.;,!?]|\b(?:but|however|instead)\b', text[:start])[-1][-48:]
        before = re.sub(r'\bnot only\b', '', before)
        return not re.search(r'\b(no|not|without|never|avoid|lacking|free of)\b', before)

    minerals, groups, matches = [], [], []
    group_pattern = (r'\b(?:(metals?|minerals?|gems?|gemstones?)[ -]rich'
                     r'|rich (?:in|with) (metals?|minerals?|gems?|gemstones?))\b')
    for match in re.finditer(group_pattern, text):
        if not positive(match.start()):
            continue
        word = match.group(1) or match.group(2)
        group = 'gems' if word.startswith('gem') else 'metals' if word.startswith('metal') else 'minerals'
        if group not in groups:
            groups.append(group)
            matches.append({'span': match.span(), 'word': match.group(), 'group': group})
    names = {spec['id']: list(dict.fromkeys([spec['id'].replace('_', ' '), spec['name'].lower()]))
             for spec in MINERALS}
    spans = _request_spans(text, [value for values in names.values() for value in values])
    for spec in MINERALS:
        for name in names[spec['id']]:
            for match in re.finditer(r'\b' + re.escape(name) + r'\b', text):
                requested = text.strip() == name or any(
                    start <= match.start() and match.end() <= end for start, end in spans)
                if not requested or not positive(match.start()):
                    continue
                if spec['id'] not in minerals:
                    minerals.append(spec['id'])
                    matches.append({'span': match.span(), 'word': match.group(), 'mineral': spec['id']})
    rich = any(positive(match.start()) for match in re.finditer(r'\brich\b', text))
    return {'minerals': minerals, 'groups': groups, 'matches': matches, 'rich': rich}
