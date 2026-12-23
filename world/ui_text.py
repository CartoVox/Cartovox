"""Interface text the server writes, said again in the reader's language.

The interface language is the reader's choice, held in the browser
(web/interface-language.js); the server writes English. A sentence it
writes for the interface -- a battle's account, a health check, a board's
first lanes -- is a ``Text``: the English as an ordinary string, which is
what every export, saved file and test reads, that also remembers its
message (a key in tools/localisation/messages.tsv) and the values that
fill it. ``messages()`` lifts those into a JSON sidecar beside the English,
and the client's ``say()`` renders the sidecar in the reader's language,
falling back to the English it sits beside.

Values that are themselves ``Text`` are translated too; author data (a
side's name, a place's name) is passed through as it is. A number is
written in the reader's language: a ``Figure`` keeps the English an
f-string wrote ("2,000") beside the number, and a plain number gets the
reader's decimal mark.
"""
from __future__ import annotations

import errno
import json
import os
import re
import threading
import zipfile
import zlib
from contextvars import ContextVar
from typing import Any, Dict, Iterable, Mapping, Optional, Union

from . import paths

#: The folder of the world the request being answered names (studio.py).
REQUESTED_WORLD: ContextVar[Optional[str]] = ContextVar("requested_world", default=None)

_TOKEN = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")
# A key may end in its context, "Plates|tectonic": one English word that
# means two things has a message for each meaning, and its English is the
# word without its context (web/interface-language.js has the same rule).
_CONTEXT = re.compile(r"\|[a-z][a-z0-9-]*$")


def plain(key: str) -> str:
    """A message key's English: the key without its ``|context``."""
    return _CONTEXT.sub("", key)


# A message holds no markup, so English with a sign in it ("Very low
# (<5%)") is filed under {lt} and {gt}, which its message says back as the
# signs (web/interface-language.js has the same rule).
_SIGNS = {"lt": "<", "gt": ">"}


def filed(key: str) -> str:
    """The catalogue key ``key`` is filed under: its < and > as {lt} and {gt}."""
    return key.replace("<", "{lt}").replace(">", "{gt}")


class Text(str):
    """English interface text that remembers its message and values."""

    key: str
    values: Dict[str, Any]

    def __new__(cls, key: str, /, **values: Any) -> "Text":
        english = _TOKEN.sub(lambda match: str(values[match.group(1)]) if match.group(1) in values
                             else match.group(0), plain(key))
        text = super().__new__(cls, english)
        text.key, text.values = key, values
        return text

    def message(self) -> Dict[str, Any]:
        """The JSON the client says it from: ``{"key", "values"}``."""
        return {"key": self.key, "values": {name: message(value) for name, value in self.values.items()}}


def disc_hub_text(distance: Any, bearing: Any, face: Optional[str] = None) -> Text:
    """A place on a disc: km from the hub and a bearing."""
    values = dict(distance=distance, bearing=bearing)
    if face == "back":
        return Text("{distance} km from the hub on the back, bearing {bearing}°", **values)
    return Text("{distance} km from the hub, bearing {bearing}°", **values)


def sheet_middle_text(east_km: float, north_km: float, east: Any, north: Any) -> Text:
    """A place on a flat sheet: km east or west and north or south of the middle."""
    values = dict(east=east, north=north)
    if float(east_km) >= 0:
        return (Text("{east} km east and {north} km north of the middle", **values)
                if float(north_km) >= 0 else
                Text("{east} km east and {north} km south of the middle", **values))
    return (Text("{east} km west and {north} km north of the middle", **values)
            if float(north_km) >= 0 else
            Text("{east} km west and {north} km south of the middle", **values))


class Joined(str):
    """Several pieces said in turn: ``separator.join``, each piece translated."""

    parts: tuple
    separator: str

    def __new__(cls, parts: Iterable[Any], separator: str = " ") -> "Joined":
        parts = tuple(parts)
        text = super().__new__(cls, separator.join(str(part) for part in parts))
        text.parts, text.separator = parts, separator
        return text

    def message(self) -> Dict[str, Any]:
        return {"join": [message(part) for part in self.parts], "separator": self.separator}

    def __getnewargs__(self):
        # A copy or a pickle builds it from its pieces, not from its English
        # (which __new__ would split into characters).
        return self.parts, self.separator


#: An English figure Figure can say again: digits, comma groups, a point.
_FIGURE = re.compile(r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?|-?\d+(?:\.\d+)?")


class Figure(str):
    """A number as English prose writes it ("2,000", "13.3"), remembering
    the number, so another language writes it with its own decimal mark and
    groups ("2 000", "13,3").

    The English is exactly ``format(value, spec)``, the f-string it replaces
    (f"{km:,.0f}" becomes ``Figure(km, ",.0f")``). The message carries the
    number as shown, its decimals and whether it is grouped; the client
    writes it with web/formatting.js, so a figure follows the same rules as
    the numbers the page writes itself.
    """

    number: Optional[float]
    digits: int
    grouping: bool

    def __new__(cls, value: Any, spec: str = "", *, text: Optional[str] = None) -> "Figure":
        english = format(value, spec) if text is None else str(text)
        figure = super().__new__(cls, english)
        shown = _FIGURE.fullmatch(english)
        figure.number = float(english.replace(",", "")) if shown else None
        figure.digits = len(english.partition(".")[2]) if shown else 0
        figure.grouping = "," in spec if text is None else "," in english
        return figure

    def message(self) -> Any:
        """``{"number", "digits", "grouping", "text"}``; the English alone when
        it is not a plain figure (an exponent, a nan)."""
        if self.number is None:
            return str(self)
        return {"number": self.number, "digits": self.digits, "grouping": self.grouping, "text": str(self)}

    def said(self, code: str) -> str:
        """The figure in interface language ``code``: every interface
        language but English writes a decimal comma, and groups with the
        no-break space web/formatting.js uses."""
        if language(code) == "en" or self.number is None:
            return str(self)
        return str(self).replace(",", "\u00a0").replace(".", ",")

    def __getnewargs_ex__(self):
        # A copy or a pickle keeps the English it was written as.
        return (self.number,), {"text": str(self)}


def message(value: Any) -> Any:
    """``value`` as the client says it: a message for Text, else as it is."""
    if isinstance(value, (Text, Joined, Figure)):
        return value.message()
    return value


def messages(record: Mapping[str, Any], fields: Iterable[str]) -> Optional[Dict[str, Any]]:
    """The sidecar for ``record``'s translatable fields, or None if none is."""
    found = {field: record[field].message() for field in fields
             if isinstance(record.get(field), (Text, Joined))}
    return found or None


def sidecars(value: Any) -> Any:
    """A copy of a JSON tree with every record's ``Text`` fields in its sidecar.

    For a whole answer -- a dossier, a table, a card -- whose sentences sit
    at any depth: each mapping that holds a ``Text`` (or a list holding
    some, such as a section's paragraphs) gets an ``i18n`` mapping beside
    them, ``{field: message}`` or ``{field: [message or None, ...]}``. The
    English fields are left as they are; the client's ``sayAll()`` reads
    the copy back in the reader's language. A sidecar the record already
    carries is kept.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        found = dict(value["i18n"]) if isinstance(value.get("i18n"), Mapping) else {}
        for name, item in value.items():
            if name == "i18n":
                continue
            if isinstance(item, (Text, Joined)):
                found[name] = item.message()
            elif isinstance(item, (list, tuple)) and any(isinstance(part, (Text, Joined)) for part in item):
                found[name] = [message(part) if isinstance(part, (Text, Joined)) else None for part in item]
            out[name] = sidecars(item)
        if found:
            out["i18n"] = found
        return out
    if isinstance(value, (list, tuple)):
        return [sidecars(item) for item in value]
    return value


def signed_figure(value: float, digits: int = 0) -> str:
    """A change as prose writes it, with its sign: +1.2, -0.4. A change that
    rounds to nothing is 0.0, neither +0.0 nor -0.0 (web/formatting.js has the
    same rule). A plain figure needs no helper: the ``z`` format option
    (f"{x:z.1f}") already writes a rounded zero without its sign."""
    shown = format(float(value), f"z.{int(digits)}f")
    return shown if shown.startswith("-") or not shown.strip("0.") else f"+{shown}"


def and_list(names: Iterable[Union[str, Text]]) -> Union[str, Text]:
    """"A", "A and B", "A and B and C": names joined the way the battle says them."""
    names = list(names)
    if not names:
        return ""
    joined: Union[str, Text] = names[0]
    for name in names[1:]:
        joined = Text("{first} and {second}", first=joined, second=name)
    return joined


def unavailable_note(error: BaseException) -> Dict[str, Any]:
    """An answer's ``note`` for a reading it cannot give, from ``error``: the
    English, with the message beside it in ``i18n`` when ``error`` was
    raised with a ``Text``, so the client says it in the reader's language."""
    said = error.args[0] if error.args and isinstance(error.args[0], (Text, Joined)) else None
    return {"note": str(error), **({"i18n": {"note": said.message()}} if said is not None else {})}


def write_refusal(error: BaseException) -> Optional[Text]:
    """What a refused write or a damaged world means to the author, or None
    for any other error.

    The disk is full, or the folder does not take changes. The system's own
    words for it name a temporary file nobody has heard of."""
    if not isinstance(error, OSError):
        return damaged_file(error)
    if error.errno in (errno.ENOSPC, errno.EDQUOT):
        return Text("The disk is full. Free some space and save again.")
    # 32 and 33: another program has the file open, and that passes.
    if (error.errno not in (errno.EACCES, errno.EPERM, errno.EROFS) or not error.filename
            or getattr(error, "winerror", None) in (32, 33)):
        return None
    folder = os.path.dirname(os.path.abspath(os.fsdecode(error.filename)))
    root = str(paths.worlds_root())
    if folder.startswith(root + os.sep):
        # A world's own folder, not the cache inside it that was refused.
        folder = os.path.join(root, folder[len(root) + 1:].split(os.sep, 1)[0])
    return Text("CartoVox was not allowed to change the folder {folder}. "
                "Make sure it is not locked or read-only, then try again.", folder=folder)


def damaged_file(error: BaseException) -> Optional[Text]:
    """What an archive that is cut short means to the author, or None.

    A world's fields are one zip archive (world_data.npz). A copy that stopped
    half way, or a disk fault, leaves it unreadable, and Python's words for
    that ("File is not a zip file") say neither what is lost nor what to do.
    An upload that is not a zip is not a world's file: only the file of the
    world being asked for (:data:`REQUESTED_WORLD`) is spoken of, and only when
    it will not open."""
    world_dir = REQUESTED_WORLD.get()
    if not isinstance(error, (zipfile.BadZipFile, zlib.error, EOFError)) or not world_dir:
        return None
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is None:
                return None
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError):
        pass
    return Text("This world's map file ({file}) is damaged, so its maps cannot be drawn. Your names, notes and "
                "chapters are in other files. To make the maps again, rebuild the world from its card in the "
                "Library, or bring back a project backup.", file="world_data.npz")


def error_body(error: Union[BaseException, Text, Joined], english: Optional[str] = None) -> Dict[str, Any]:
    """A route's error answer: ``english``, with the message ``error`` was
    raised with beside it when it was raised with a ``Text``.

    A route's own error is a ``Text`` passed directly, and says itself:
    ``error_body(Text("World not found"))``.
    """
    if isinstance(error, (Text, Joined)):
        said: Optional[Union[Text, Joined]] = error
        english = str(error) if english is None else english
    else:
        said = error.args[0] if error.args and isinstance(error.args[0], (Text, Joined)) else None
        refusal = write_refusal(error) if said is None and english in (None, str(error)) else None
        if refusal is not None:
            said, english = refusal, str(refusal)
        english = str(error) if english is None else english
    return {"error": english, **({"i18n": {"error": said.message()}} if said is not None else {})}


def english(value: Any) -> str:
    """The English a message says (its key filled in), as the client's fallback."""
    if isinstance(value, Mapping) and isinstance(value.get("join"), list):
        separator = value.get("separator") if isinstance(value.get("separator"), str) else " "
        return separator.join(english(part) for part in value["join"])
    if isinstance(value, Mapping) and isinstance(value.get("key"), str):
        values = value.get("values") if isinstance(value.get("values"), Mapping) else {}
        return _TOKEN.sub(lambda match: english(values[match.group(1)]) if match.group(1) in values
                          else match.group(0), plain(value["key"]))
    if _is_figure(value):
        return value["text"]
    return "" if value is None else str(value)


def _is_figure(value: Any) -> bool:
    return (isinstance(value, Mapping) and isinstance(value.get("text"), str)
            and isinstance(value.get("number"), (int, float)) and not isinstance(value.get("number"), bool))


#: The interface languages (web/interface-language.js), English first.
LANGUAGES = ("en", "de", "fr", "es", "pt", "pl")
_CATALOGS: Dict[str, Dict[str, str]] = {}
_CATALOGS_LOCK = threading.Lock()


def language(value: Any) -> str:
    """``value`` as one of :data:`LANGUAGES`, English when it is none."""
    code = str(value or "").strip().lower()[:2]
    return code if code in LANGUAGES else "en"


def catalog(code: str) -> Dict[str, str]:
    """One interface language's messages, as the client reads them
    (web/locales/<code>.json, built from tools/localisation/messages.tsv);
    empty for English or a catalogue that cannot be read."""
    code = language(code)
    if code == "en":
        return {}
    with _CATALOGS_LOCK:
        if code not in _CATALOGS:
            from .web_assets import WebAssets
            asset = WebAssets.default().read(f"locales/{code}.json")
            try:
                found = json.loads(asset[0].decode("utf-8")).get("messages") if asset else None
            except (ValueError, AttributeError):
                found = None
            _CATALOGS[code] = dict(found) if isinstance(found, Mapping) else {}
        return _CATALOGS[code]


# A translation may choose a word by a number's plural category:
# "{count|one:szczyt|few:szczyty|many:szczytów|other:szczytu}" (the client's
# web/interface-language.js reads it with Intl.PluralRules; these are the
# same CLDR rules for the six interface languages).
_PLURAL = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\|([^{}]*)\}")


def _counted(value: Any) -> Optional[float]:
    """A value as the number it says: 3, "1 234" or "1,234" (grouped), "2,5"."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    number = getattr(value, "number", None)
    if isinstance(number, (int, float)):
        return float(number)
    text = re.sub(r"[\s\u00a0\u2009\u202f]", "", str(value))
    if re.fullmatch(r"[+-]?\d{1,3}([.,'’]\d{3})+", text):
        text = re.sub(r"[.,'’]", "", text)
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def plural_category(number: float, code: str) -> str:
    """The CLDR plural category of ``number`` in interface language ``code``."""
    whole = float(number).is_integer()
    i = int(abs(number)) if whole else None
    lang = language(code)
    if lang == "pl":
        if not whole:
            return "other"
        if i == 1:
            return "one"
        if i % 10 in (2, 3, 4) and i % 100 not in (12, 13, 14):
            return "few"
        return "many"
    if lang in ("fr", "pt"):
        if int(abs(number)) in (0, 1):
            return "one"
        return "many" if whole and i and i % 1000000 == 0 else "other"
    if lang == "es":
        if number == 1:
            return "one"
        return "many" if whole and i and i % 1000000 == 0 else "other"
    return "one" if whole and i == 1 else "other"


def plural(pattern: str, values: Mapping[str, Any], code: str) -> str:
    """``pattern`` with each plural choice made for its value's number."""
    def choose(match: "re.Match[str]") -> str:
        name, forms = match.group(1), match.group(2)
        if name not in values:
            return match.group(0)
        table = dict(form.split(":", 1) for form in forms.split("|") if ":" in form)
        number = _counted(values[name])
        category = plural_category(number, code) if number is not None else "other"
        return table.get(category, table.get("other", ""))
    return _PLURAL.sub(choose, pattern) if "|" in pattern else pattern


def say(value: Any, code: str) -> str:
    """``value`` in interface language ``code``, as the client's say()
    renders it: a message the catalogue lacks stays English, and author
    data and numbers pass through as they are. For text the server draws
    itself, such as a picture's caption."""
    messages_in = catalog(code)

    def said(item: Any) -> str:
        if isinstance(item, Figure):
            return item.said(code)
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            # A number sent as it is: str() writes it with a point.
            shown = str(item)
            return shown.replace(".", ",") if language(code) != "en" and "e" not in shown else shown
        if isinstance(item, Joined):
            return item.separator.join(said(part) for part in item.parts)
        if isinstance(item, Text):
            values = {name: said(part) for name, part in item.values.items()}
            pattern = messages_in.get(filed(item.key))
            if pattern:
                pattern = plural(pattern, item.values, code)
            if pattern and filed(item.key) != item.key:
                values = {**values, **_SIGNS}
            pattern = pattern or plain(item.key)
            return _TOKEN.sub(lambda match: values[match.group(1)] if match.group(1) in values
                              else match.group(0), pattern)
        return "" if item is None else str(item)
    return said(value)


def revive(value: Any, fallback: Any = None) -> Any:
    """A saved message (``{"key", "values"}`` or ``{"join", "separator"}``)
    as the ``Text`` it was written from, so text read back from a file says
    itself again; ``fallback`` when ``value`` is not a message."""
    if isinstance(value, Mapping) and isinstance(value.get("join"), list):
        separator = value.get("separator") if isinstance(value.get("separator"), str) else " "
        return Joined([revive(part, part) for part in value["join"]], separator)
    if isinstance(value, Mapping) and isinstance(value.get("key"), str):
        values = value.get("values") if isinstance(value.get("values"), Mapping) else {}
        return Text(value["key"], **{str(name): revive(item, item) for name, item in values.items()})
    if _is_figure(value):
        return Figure(value["number"], text=value["text"])
    return fallback


def kept(record: Mapping[str, Any], fields: Iterable[str]) -> Optional[Dict[str, Any]]:
    """A saved record's sidecar, for the fields that still say what it says.

    A field the author has since rewritten keeps their words, untranslated.
    """
    sidecar = record.get("i18n") if isinstance(record.get("i18n"), Mapping) else {}
    found = {field: sidecar[field] for field in fields
             if field in sidecar and english(sidecar[field]) == str(record.get(field) or "")}
    return found or None


def keys(value: Any) -> set:
    """Every message key in a sidecar (for the catalog test)."""
    found: set = set()
    if isinstance(value, Mapping):
        if isinstance(value.get("key"), str) and isinstance(value.get("values"), Mapping):
            found.add(value["key"])
        for item in value.values():
            found |= keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            found |= keys(item)
    return found
