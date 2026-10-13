"""Shared saved-government reading for the Compendium and portable pages."""

from collections.abc import Mapping


def reading_rows(realm: Mapping) -> list[tuple[str, str]]:
    """An empty legacy realm adds nothing; unreadable new choices stay explicit."""
    value = realm.get("government")
    if value is None:
        return []
    from .government import describe_rows

    try:
        return describe_rows(value)
    except (TypeError, ValueError):
        return [("Government design", "Saved choices are unreadable; review the realm roster.")]


def markdown_lines(realm: Mapping) -> list[str]:
    rows = reading_rows(realm)
    if not rows:
        return []
    return ["", "## Government design", "",
            "> Your chosen origin, values and institutions.", "",
            *[f"- **{label}**: {value.replace(chr(10), chr(10) + '  ')}"
              for label, value in rows]]
