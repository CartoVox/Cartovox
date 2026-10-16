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
side's name, a place's name) and numbers are passed through as they are.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Mapping, Optional, Union

_TOKEN = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")


class Text(str):
    """English interface text that remembers its message and values."""

    key: str
    values: Dict[str, Any]

    def __new__(cls, key: str, **values: Any) -> "Text":
        english = _TOKEN.sub(lambda match: str(values[match.group(1)]) if match.group(1) in values
                             else match.group(0), key)
        text = super().__new__(cls, english)
        text.key, text.values = key, values
        return text

    def message(self) -> Dict[str, Any]:
        """The JSON the client says it from: ``{"key", "values"}``."""
        return {"key": self.key, "values": {name: message(value) for name, value in self.values.items()}}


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


def message(value: Any) -> Any:
    """``value`` as the client says it: a message for Text, else as it is."""
    if isinstance(value, (Text, Joined)):
        return value.message()
    return value


def messages(record: Mapping[str, Any], fields: Iterable[str]) -> Optional[Dict[str, Any]]:
    """The sidecar for ``record``'s translatable fields, or None if none is."""
    found = {field: record[field].message() for field in fields
             if isinstance(record.get(field), (Text, Joined))}
    return found or None


def and_list(names: Iterable[Union[str, Text]]) -> Union[str, Text]:
    """"A", "A and B", "A and B and C": names joined the way the battle says them."""
    names = list(names)
    if not names:
        return ""
    joined: Union[str, Text] = names[0]
    for name in names[1:]:
        joined = Text("{first} and {second}", first=joined, second=name)
    return joined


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
                          else match.group(0), value["key"])
    return "" if value is None else str(value)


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
