"""Read a dungeon sentence without losing unrecognised words or excess rooms."""
import re

DUNGEON_WORDS = [
    (re.compile(r"\b(crypts?|tombs?|catacombs?|ossuar(y|ies)|graves?|mausoleums?|barrows?)\b"), 'crypt'),
    (re.compile(r"\b(shrines?|temples?|chapels?|altars?|sanctums?|sanctuar(y|ies)|monaster(y|ies))\b"), 'shrine'),
    (re.compile(r"\b(librar(y|ies)|archives?|studies|study|scriptorium|wizard'?s?|mage'?s?|towers?)\b"), 'library'),
    (re.compile(r"\b(barracks|guard ?rooms?|guards?|garrisons?|armou?r(y|ies)|forts?|fortress(es)?|outposts?)\b"), 'guardroom'),
    (re.compile(r"\b(thrones?|throne ?rooms?|courts?|palaces?|castles?|keeps?|lords?|kings?|queens?)\b"), 'throne'),
    (re.compile(r"\b(kitchens?|larders?|pantr(y|ies))\b"), 'kitchen'),
    (re.compile(r"\b(store ?rooms?|stores|cellars?|vaults?|warehouses?|smugglers?'?|treasur(y|ies)|hoards?)\b"), 'storeroom'),
    (re.compile(r"\b(taverns?|inns?|halls?|mead ?halls?)\b"), 'tavern'),
    (re.compile(r"\b(bed ?rooms?|dormitor(y|ies)|quarters|cells?|prisons?|dungeon cells?)\b"), 'bedroom'),
    (re.compile(r"\b(forges?|smith(y|ies)|smithing|foundr(y|ies)|anvils?|workshops?)\b"), 'forge'),
    (re.compile(r"\b(mines?|mine ?shafts?|quarr(y|ies)|delvings?|diggings?|lodes?)\b"), 'mine'),
]

ROOM_NOUNS = [
    (re.compile(r"^(bed ?rooms?|cells?|dormitor(y|ies)|bunk ?rooms?|prison cells?|quarters)$"), 'bedroom'),
    (re.compile(r"^(kitchens?|larders?|pantr(y|ies)|sculler(y|ies))$"), 'kitchen'),
    (re.compile(r"^(store ?rooms?|cellars?|vaults?|treasur(y|ies)|warehouses?)$"), 'storeroom'),
    (re.compile(r"^(crypts?|tombs?|ossuar(y|ies)|catacombs?|burial chambers?)$"), 'crypt'),
    (re.compile(r"^(shrines?|chapels?|temples?|sanctums?|sanctuar(y|ies))$"), 'shrine'),
    (re.compile(r"^(librar(y|ies)|stud(y|ies)|archives?|scriptori(a|um))$"), 'library'),
    (re.compile(r"^(guard ?rooms?|barracks|armou?r(y|ies)|garrisons?)$"), 'guardroom'),
    (re.compile(r"^(throne ?rooms?|audience chambers?)$"), 'throne'),
    (re.compile(r"^(halls?|great halls?|mead ?halls?|dining halls?|taverns?|taprooms?|common rooms?)$"), 'tavern'),
    (re.compile(r"^(forges?|smith(y|ies)|foundr(y|ies)|workshops?)$"), 'forge'),
    (re.compile(r"^(mines?|mine ?shafts?|shafts?|galler(y|ies)|quarr(y|ies)|tunnels?)$"), 'mine'),
]

MIX = {
    'crypt': 'crypt shrine crypt storeroom crypt guardroom crypt library'.split(),
    'shrine': 'library bedroom storeroom kitchen shrine crypt'.split(),
    'library': 'bedroom storeroom library shrine kitchen'.split(),
    'guardroom': 'bedroom storeroom kitchen guardroom throne crypt'.split(),
    'throne': 'guardroom tavern kitchen bedroom storeroom shrine library'.split(),
    'kitchen': 'storeroom tavern bedroom'.split(),
    'storeroom': 'guardroom storeroom crypt kitchen'.split(),
    'tavern': 'kitchen bedroom bedroom storeroom'.split(),
    'bedroom': 'bedroom guardroom storeroom kitchen'.split(),
    'forge': 'storeroom guardroom bedroom kitchen mine'.split(),
    'mine': 'mine storeroom guardroom mine bedroom forge kitchen'.split(),
    'dungeon': 'guardroom storeroom crypt shrine library throne bedroom kitchen'.split(),
}
COUNT_STOPS = set(', and or of with the in on at to but where under beneath below above'.split())
PLAIN_WORDS = set('a an the some its their his her my our your is are has have that this there which who full filled half partly pair room rooms chamber chambers dungeon dungeons level levels floor floors place one for by from into through beside near behind'.split())
NUMBERS = {word: i+1 for i, word in enumerate(
    'one two three four five six seven eight nine ten eleven twelve'.split())}
NUMBERS.update(couple=2, few=3, several=5, many=8)
FLOODED = re.compile(r'\b(flooded|sunken|drowned|wet|waterlogged|submerged|underwater|sewers?|cistern)\b')
RUINED = re.compile(r'\b(ruined|ruins?|collapsed|crumbling|abandoned|derelict|ancient|old|broken)\b')
SMALL = re.compile(r'\b(small|little|tiny)\b')
LARGE = re.compile(r'\b(large|big|huge|vast|sprawling|great)\b')


def _counted(tokens, nouns):
    def count(i):
        word = tokens[i]
        if word in (',', 'and') and i+1 in nouns:
            return 1, i+1
        if word == 'a' and tokens[i+1:i+3] in (['couple', 'of'], ['pair', 'of']):
            return 2, i+3
        if word in ('a', 'an'):
            return 1, i+1
        if re.fullmatch('[0-9]{1,2}', word):
            return int(word), i+1
        if word in NUMBERS and NUMBERS[word] <= 12 and word not in ('couple', 'few', 'several', 'many'):
            return NUMBERS[word], i+1

    uses = []
    skip = 0
    for i in range(len(tokens)):
        if i < skip or not (found := count(i)):
            continue
        number, start = found
        for j in range(start, min(len(tokens), start+4)):
            if tokens[j] in COUNT_STOPS or count(j):
                break
            if j in nouns:
                use, size = nouns[j]
                uses.extend([use]*number)
                skip = j+size
                break
    return uses


def read(text):
    words = text.lower()
    number = r'[0-9]{1,2}|' + '|'.join(NUMBERS)
    stated = re.search(r'\b('+number+r')(?:[\s-]+\w+){0,2}?[\s-]+(?:rooms?|chambers?)\b', words)
    if not stated:
        stated = re.search(r'\b(?:of|with)\s+('+number+r'|a few)\b(?![\s-]+[a-z]+)', words)
    value = stated[1].replace('a few', 'few') if stated else '0'
    total = int(value) if value.isdigit() else NUMBERS[value]
    matches = list(re.finditer(r"[a-z0-9'-]+|,", words))
    tokens = [m[0] for m in matches]
    known = set()
    nouns = {}
    for i in range(len(tokens)):
        for length in (2, 1):
            noun = ' '.join(tokens[i:i+length])
            use = next((key for pattern, key in ROOM_NOUNS if pattern.fullmatch(noun)), None)
            if use:
                nouns[i] = use, length
                known.update(m.start() for m in matches[i:i+length])
                break
    named = []
    for pattern, key in DUNGEON_WORDS:
        if match := pattern.search(words):
            named.append((match.start(), key))
    named.sort(key=lambda pair: pair[0])
    theme = named[0][1] if named else 'dungeon'
    counted = _counted(tokens, nouns)
    uses = counted if len(counted) > 1 else []
    for _, use in named:
        if use not in uses:
            uses.append(use)
    if len(counted) > 1:
        total = max(total, len(uses))
    rooms = min(12, total or (3 if SMALL.search(words) else 9 if LARGE.search(words) else 5))
    mix = MIX[theme]
    uses.extend(mix[i % len(mix)] for i in range(rooms-len(uses)))
    for pattern in [p for p, _ in DUNGEON_WORDS] + [FLOODED, RUINED, SMALL, LARGE]:
        for match in pattern.finditer(words):
            known.update(range(*match.span()))
    unread = []
    for match in matches:
        word = match[0].strip("'")
        if word == ',' or match.start() in known or word in unread:
            continue
        if any(part and not part.isdigit() and part not in PLAIN_WORDS | COUNT_STOPS
               and part not in NUMBERS for part in word.split('-')):
            unread.append(word)
    return dict(rooms=rooms, theme=theme, uses=uses[:rooms], left=uses[rooms:], unread=unread,
                flooded=bool(FLOODED.search(words)), ruined=bool(RUINED.search(words)))
