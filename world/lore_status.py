"""Field provenance and presentation rules for structured lore.

Lore has two different kinds of silence: a field the generator deliberately
left for the author, and a field that is absent because an old or damaged file
never contained it.  A printable placeholder cannot preserve that distinction.
This module keeps provenance beside the value and provides one compatibility
reader for pre-v3 worlds that still contain the old placeholder strings.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping


FIELD_STATUS_KEY = "field_status"
FIELD_STATUS_SCHEMA_VERSION = 1
LORE_SCHEMA_VERSION = 3

UNSET_STATUS = "unset"
MISSING_STATUS = "missing"
AUTHOR_STATUS = "author"


_EXACT_UNSET_TEXT = {
    "",
    "—",
    "-",
    "unspecified",
    "unresolved",
    "unresolved by author",
}
_UNSET_PREFIXES = (
    "not generated —",
    "not generated -",
    "unspecified —",
    "unspecified -",
    "unresolved —",
    "unresolved -",
)


def is_unset_lore_value(value: Any) -> bool:
    """Recognise intentional silence in both v3 and legacy lore."""
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    normalized = " ".join(value.strip().lower().split())
    return normalized in _EXACT_UNSET_TEXT or normalized.startswith(_UNSET_PREFIXES)


def field_status(record: Mapping[str, Any] | None, field: str) -> str:
    """Return explicit provenance, or a conservative legacy inference."""
    if not isinstance(record, Mapping):
        return MISSING_STATUS
    statuses = record.get(FIELD_STATUS_KEY)
    if isinstance(statuses, Mapping) and statuses.get(field):
        return str(statuses[field])
    if field not in record:
        return MISSING_STATUS
    return UNSET_STATUS if is_unset_lore_value(record.get(field)) else "legacy"


def lore_value(record: Mapping[str, Any] | None, field: str,
               default: Any = None) -> Any:
    """Return a presentable value without leaking a placeholder as canon."""
    status = field_status(record, field)
    value = record.get(field) if isinstance(record, Mapping) else None
    if status in {UNSET_STATUS, MISSING_STATUS} or is_unset_lore_value(value):
        return default
    return value


def set_field_status(record: Dict[str, Any], field: str, status: str) -> None:
    statuses = record.setdefault(FIELD_STATUS_KEY, {})
    if not isinstance(statuses, dict):
        statuses = {}
        record[FIELD_STATUS_KEY] = statuses
    statuses[field] = status


def mark_author_fields(record: Dict[str, Any], fields: Iterable[str]) -> None:
    for field in fields:
        set_field_status(record, str(field), AUTHOR_STATUS)


def trade_section(trade: Mapping[str, Any], field: str) -> tuple[str, str]:
    """Consistent headings and evidence limits for written trade views."""
    if field_status(trade, field) == AUTHOR_STATUS:
        return ("Authored resources" if field == "resources" else "Authored trade routes",
                "Recorded by the author; these choices may extend beyond the mapped evidence.")
    if field == "resources":
        if trade.get("resource_evidence_version") == 1:
            return ("Market goods potential", "Each row lists the goods a market collects: its seat's own, its towns' and the crafts made from them; the seat itself makes only those the row names as its own. Quantities, demand and actual shipments are not measured.")
        return ("Suggested produce", "Settlement types suggest these goods; they are not measured production. Markets use a separate local production model.")
    if trade.get("transport_evidence_version") == 1:
        return ("Transport connections", "Mapped paths establish connections. Cargo, traffic and hazards need separate evidence or author decisions.")
    return ("Saved route descriptions", "Mapped connection evidence was not recorded with these descriptions; treat them as unverified until checked or authored.")


_CULTURE_FIELDS = {
    "name": "generated",
    "demonym": "generated",
    "environment": "measured",
    "archetype": "generated_suggestion",
    "philosophy": "generated_suggestion",
    "architecture": UNSET_STATUS,
    "attire": UNSET_STATUS,
    "diet": UNSET_STATUS,
    "taboos": UNSET_STATUS,
    "military": UNSET_STATUS,
    "burial": UNSET_STATUS,
    "primary_hearth": "generated",
}
_REALM_FIELDS = {
    "name": "generated",
    "capital": "generated",
    "culture_name": "generated",
    "government_type": "generated_suggestion",
    "government_desc": "generated_suggestion",
    "motto": UNSET_STATUS,
    "territory_share_pct": "measured",
    "strategic_strength": "generated_suggestion",
    "strategic_vulnerability": "generated_suggestion",
    "neighbours": "measured",
    "border_evidence": "measured",
    "allies": "generated_suggestion",
    "rivals": "generated_suggestion",
    "disputes": "generated_suggestion",
    "presentation_tier": "generated",
    "promotion_sources": "generated",
    "government_alternatives": "generated_suggestion",
    "government_alternative_dimensions": "measured",
}
_RULER_FIELDS = {
    "name": "generated",
    "title": "generated_suggestion",
    "personality": UNSET_STATUS,
    "secret_motive": UNSET_STATUS,
}
_RELIGION_FIELDS = {
    "name": "generated_suggestion",
    "domain": "generated_suggestion",
    "holy_symbol": UNSET_STATUS,
    "clergy_title": "generated_suggestion",
    "primary_doctrine": "generated_suggestion",
    "commandment": UNSET_STATUS,
    "sacred_site": "generated",
    "author_question": "generated_suggestion",
    "focus_suggestion": "generated_suggestion",
    "symbol_suggestions": "generated_suggestion",
    "measured_basis": "measured",
    "magic_frame": "author_intent",
    "canon_status": "generated_suggestion",
}
_TRADE_FIELDS = {
    "resources": "generated_suggestion",
    "routes": "generated_suggestion",
    "currency_system": UNSET_STATUS,
}
_PLACE_FIELDS = {
    "name": "generated",
    "kind": "measured",
    "lat": "measured",
    "lon": "measured",
    "location": "measured",
    "extent_km2": "measured",
    "origin_legend": "generated_suggestion",
    "supernatural_phenomenon": "generated_suggestion",
    "rumored_relic": UNSET_STATUS,
}
_PLACE_SYSTEM_FIELDS = {
    "source": "generated_suggestion",
    "cost": "generated_suggestion",
    "constraint": "generated_suggestion",
    "failure_mode": UNSET_STATUS,
    "physical_consequence": "measured",
}
_HOOK_FIELDS = {
    "title": "generated_suggestion",
    "category": "generated_suggestion",
    "synopsis": "generated_suggestion",
    "factions_involved": "generated_suggestion",
    "key_location": "generated_suggestion",
    "causal_chain": "measured",
    "author_question": "generated_suggestion",
    "canon_status": "generated_suggestion",
}
_AUTHOR_QUESTION_FIELDS = {
    "realm_id": "generated",
    "realm_name": "generated",
    "question": "generated_suggestion",
    "why_now": "generated_suggestion",
    "dimensions": "measured",
    "measured_evidence": "measured",
    "map_focus": "measured",
    "override_target": "generated",
    "related_entities": "measured",
}
_ERA_FIELDS = {
    "era": "generated",
    "summary": "generated_suggestion",
    "events": "generated_suggestion",
}
_EVENT_FIELDS = {
    "year": "generated_suggestion",
    "event": "generated_suggestion",
    "participants": "generated_suggestion",
    "location": "measured",
    "cause": "measured",
    "result": "generated_suggestion",
    "persistent_consequence": "generated_suggestion",
    "author_question": "generated_suggestion",
    "measured_evidence": "measured",
    "canon_status": "generated",
}


def _ensure_record(record: Any, fields: Mapping[str, str], *,
                   generated: bool) -> None:
    if not isinstance(record, dict):
        return
    statuses = record.get(FIELD_STATUS_KEY)
    if not isinstance(statuses, dict):
        statuses = {}
        record[FIELD_STATUS_KEY] = statuses
    for field, generated_status in fields.items():
        if statuses.get(field):
            continue
        if field not in record:
            statuses[field] = MISSING_STATUS
        elif is_unset_lore_value(record.get(field)):
            statuses[field] = UNSET_STATUS
        else:
            statuses[field] = generated_status if generated else "legacy"


def ensure_lore_field_status(lore: Dict[str, Any] | None, *,
                             generated: bool = False) -> Dict[str, Any]:
    """Add compatible field provenance without changing authored values."""
    if not isinstance(lore, dict):
        lore = {}
    try:
        saved_schema_version = int(lore.get("schema_version") or 0)
    except (TypeError, ValueError):
        saved_schema_version = 0
    lore["schema_version"] = max(LORE_SCHEMA_VERSION, saved_schema_version)
    lore["field_status_schema_version"] = FIELD_STATUS_SCHEMA_VERSION
    _ensure_record(lore, {"world_name": "generated"}, generated=generated)
    for culture in lore.get("cultures") or []:
        _ensure_record(culture, _CULTURE_FIELDS, generated=generated)
    for realm in lore.get("realms") or []:
        _ensure_record(realm, _REALM_FIELDS, generated=generated)
        _ensure_record(realm.get("ruler"), _RULER_FIELDS, generated=generated)
    for religion in lore.get("religions") or []:
        _ensure_record(religion, _RELIGION_FIELDS, generated=generated)
    _ensure_record(lore.get("trade"), _TRADE_FIELDS, generated=generated)
    for place in lore.get("places_of_power") or []:
        _ensure_record(place, _PLACE_FIELDS, generated=generated)
        _ensure_record(place.get("system"), _PLACE_SYSTEM_FIELDS,
                       generated=generated)
    for hook in lore.get("story_hooks") or []:
        _ensure_record(hook, _HOOK_FIELDS, generated=generated)
    for question in lore.get("author_questions") or []:
        _ensure_record(question, _AUTHOR_QUESTION_FIELDS,
                       generated=generated)
    for era in lore.get("timeline") or []:
        _ensure_record(era, _ERA_FIELDS, generated=generated)
        for event in era.get("events") or []:
            _ensure_record(event, _EVENT_FIELDS, generated=generated)
            if generated and event.get("canon_status") == "measured_foundation":
                statuses = event.get(FIELD_STATUS_KEY) or {}
                for field in (
                        "event", "location", "cause", "result",
                        "persistent_consequence", "measured_evidence"):
                    if statuses.get(field) != AUTHOR_STATUS:
                        statuses[field] = "measured"
    return lore
