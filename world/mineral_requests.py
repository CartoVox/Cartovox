"""Literal mineral requests shared by described regions and deposit placement."""
from __future__ import annotations

import re


def read_requests(text):
    from .deposits import MINERALS

    text = str(text or '').lower().replace('–', '-').replace('—', '-')
    context = re.search(r'\b(deposits?|ores?|veins?|lodes?|mines?|mining|minerals?|gems?|gemstones?|metals?|rich|geodes?)\b', text)

    def positive(start):
        before = re.split(r'[.;,!?]|\b(?:but|however|instead)\b', text[:start])[-1][-48:]
        before = re.sub(r'\bnot only\b', '', before)
        return not re.search(r'\b(no|not|without|never|avoid|lacking|free of)\b', before)

    minerals, groups, matches = [], [], []
    group_pattern = r'\b(?:(metals?|minerals?|gems?|gemstones?)[ -]rich|rich (?:in|with) (metals?|minerals?|gems?|gemstones?))\b'
    for match in re.finditer(group_pattern, text):
        if not positive(match.start()):
            continue
        word = match.group(1) or match.group(2)
        group = 'gems' if word.startswith('gem') else 'metals' if word.startswith('metal') else 'minerals'
        if group not in groups:
            groups.append(group)
            matches.append({'span': match.span(), 'word': match.group(), 'group': group})
    for spec in MINERALS:
        names = [spec['id'].replace('_', ' '), spec['name'].lower()]
        for name in dict.fromkeys(names):
            for match in re.finditer(r'\b' + re.escape(name) + r'\b', text):
                if not positive(match.start()) or not (context or text.strip() == name):
                    continue
                if spec['id'] not in minerals:
                    minerals.append(spec['id'])
                    matches.append({'span': match.span(), 'word': match.group(), 'mineral': spec['id']})
    rich = any(positive(match.start()) for match in re.finditer(r'\brich\b', text))
    return {'minerals': minerals, 'groups': groups, 'matches': matches, 'rich': rich}
