"""Authored government design, independent of geography and language.

These choices are narrative canon, not measured social predictions. The
existing military scenario and visual readers may interpret the resulting
government label; no placement or physical simulation inputs are changed.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .ui_text import Text

SCHEMA_VERSION = 1
LIMITS = {"values": 4, "pillars": 3, "origin_story": 800}


def _options(rows):
    return {key: {"id": key, "label": label, "description": description}
            for key, label, description in rows}


ORIGINS = _options([
    ("exile_clans", "Exile clans", "Exiled clans founded a shared refuge while keeping their house traditions."),
    ("persecuted_refuge", "Sealed refuge after persecution", "Survivors of persecution founded a refuge and closed its borders to protect it."),
    ("wandering_god_islanders", "Wandering-god islanders", "The founders tell of following a wandering god to their island home."),
    ("free_settlers", "Free settlers", "Independent settlers negotiated a founding compact."),
    ("liberation", "Liberation", "The realm was founded after its people cast off an earlier ruling power."),
    ("custom", "Author's origin", "The author supplies the founding story in their own words."),
])
VALUES = _options([
    ("trade", "Trade", "Exchange and negotiated obligations are public ideals."),
    ("faith", "Faith", "Shared sacred obligations guide public decisions."),
    ("openness", "Openness", "Hospitality, contact and the exchange of ideas are valued."),
    ("self_reliance", "Self reliance", "Local initiative and the ability to sustain oneself are valued."),
    ("collective", "Collective duty", "The common good carries weight alongside individual claims."),
    ("hive", "Shared mind", "A shared or hive consciousness is part of the author's society."),
    ("stewardship", "Stewardship", "Care for future generations and the living world is a public obligation."),
])
PILLARS = _options([
    ("clan_houses", "Clan houses", "House assemblies maintain kinship obligations and customary law."),
    ("clergy", "Clergy", "Religious offices hold a defined place in public institutions."),
    ("fishing_guilds", "Fishing guilds", "Fishing guilds organize their members and speak in civic affairs."),
    ("merchant_guilds", "Merchant guilds", "Merchant guilds regulate their members and hold civic influence."),
    ("labor_councils", "Labor councils", "Workers' councils organize representation and shared work."),
    ("coercive_labor", "Coercive labor institutions", "Compulsory labor is an authored institution; its terms and resistance remain the author's to define."),
    ("mage_orders", "Mage orders", "Orders of practitioners have recognized public duties and privileges."),
    ("monastic_orders", "Monastic orders", "Monastic communities maintain civic offices and shared services."),
])
AUTHORITIES = _options([
    ("hereditary", "Hereditary sovereign", "A sovereign inherits the principal office."),
    ("elected", "Elected office", "An elected office exercises authority under the realm's charter."),
    ("council", "Council", "A council shares the principal decision-making authority."),
    ("priesthood", "Sacred office", "A sacred office holds the principal authority."),
    ("collective", "Collective authority", "The collective itself holds authority, with a voice that communicates decisions."),
    ("decentralized", "Local compact", "Local bodies retain authority and coordinate through a compact."),
    ("autocrat", "Appointed autocrat", "An appointed ruler exercises concentrated authority."),
])


def catalog() -> dict:
    """Stable UI contract; callers cannot mutate the shared definitions."""
    return deepcopy({"schema_version": SCHEMA_VERSION,
                     "origins": list(ORIGINS.values()), "values": list(VALUES.values()),
                     "pillars": list(PILLARS.values()), "authorities": list(AUTHORITIES.values()),
                     "limits": LIMITS, "basis": "authored_narrative", "measured": False})


def normalise(value: Any) -> dict | None:
    """Reject unreadable authored choices rather than inventing replacements."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("Government design must be an object.")
    unknown = set(value) - {"schema_version", "origin", "origin_story", "values", "pillars", "authority"}
    if unknown:
        raise ValueError("Unknown government design fields: " + ", ".join(sorted(map(str, unknown))))
    version = value.get("schema_version", SCHEMA_VERSION)
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError("Government design schema_version must be 1.")

    def choice(field, options):
        raw = value.get(field, "")
        if raw is None:
            return ""
        if not isinstance(raw, str) or (raw and raw not in options):
            raise ValueError(f"Choose a listed government {field}.")
        return raw

    def choices(field, options):
        raw = value.get(field, [])
        if not isinstance(raw, list) or len(raw) > LIMITS[field]:
            raise ValueError(f"Government {field} must be a list of at most {LIMITS[field]} choices.")
        if any(not isinstance(key, str) or key not in options for key in raw):
            raise ValueError(f"Choose listed government {field}.")
        if len(set(raw)) != len(raw):
            raise ValueError(f"Government {field} choices must be distinct.")
        # Set-like selections have one stable saved representation.
        return [key for key in options if key in raw]

    story = value.get("origin_story", "")
    if not isinstance(story, str) or len(story) > LIMITS["origin_story"]:
        raise ValueError("Government origin_story must be text of at most 800 characters.")
    if any(ord(character) < 32 and character not in "\n\r\t" for character in story):
        raise ValueError("Government origin_story contains unreadable control characters.")
    story = story.strip()
    result = {"schema_version": SCHEMA_VERSION, "origin": choice("origin", ORIGINS),
              "origin_story": story, "values": choices("values", VALUES),
              "pillars": choices("pillars", PILLARS), "authority": choice("authority", AUTHORITIES)}
    if not any(result[key] for key in ("origin", "origin_story", "values", "pillars", "authority")):
        return None
    return result


#: Each pillar's word in a government's name ("Clan and Temple Council"):
#: a message whose English is the word, so each language can place and
#: inflect it as its own grammar wants ("Rat der Clans und des Tempels").
_INSTITUTIONS = {"clan_houses": Text("Clan|government-of"), "clergy": Text("Temple|government-of"),
                 "fishing_guilds": Text("Fishing Guild|government-of"),
                 "merchant_guilds": Text("Merchant Guild|government-of"),
                 "labor_councils": Text("Workers'|government-of"),
                 "coercive_labor": Text("Compulsory Service|government-of"),
                 "mage_orders": Text("Mage Order|government-of"),
                 "monastic_orders": Text("Monastic|government-of")}
#: The word a design with no pillars takes from its values instead.
_VALUE_WORDS = {"hive": Text("Shared Mind|government-of"), "trade": Text("Trading|government-of"),
                "faith": Text("Sacred|government-of"), "collective": Text("Common|government-of")}
#: Each authority's form of government and its ruler's title; a design
#: names the form after its institutions ("Temple Council").
FORMS = {"hereditary": ("Crown", "Sovereign"), "elected": ("Republic", "First Delegate"),
         "council": ("Council", "Council Speaker"), "priesthood": ("Sacred Stewardship", "Sacred Steward"),
         "collective": ("Collective", "Collective Voice"), "decentralized": ("Confederacy", "Compact Convener"),
         "autocrat": ("Directorate", "First Director")}


def design(value: Any) -> dict | None:
    """A reproducible reading of authored choices; consumes no random draws."""
    inputs = normalise(value)
    if inputs is None:
        return None
    authority = inputs["authority"]
    explicit = bool(authority)
    authority_basis = "authority"
    if not authority:
        if "hive" in inputs["values"]:
            authority, authority_basis = "collective", "values:hive"
        elif "clergy" in inputs["pillars"]:
            authority, authority_basis = "priesthood", "pillars:clergy"
        elif "clan_houses" in inputs["pillars"]:
            authority, authority_basis = "decentralized", "pillars:clan_houses"
        elif inputs["pillars"]:
            authority, authority_basis = "council", "pillars"
        elif inputs["values"]:
            authority, authority_basis = "elected", "values"
        else:
            authority = {"exile_clans": "decentralized", "wandering_god_islanders": "priesthood",
                         "persecuted_refuge": "council", "free_settlers": "elected",
                         "liberation": "elected"}.get(inputs["origin"], "elected")
            authority_basis = "origin" if inputs["origin"] in ORIGINS and inputs["origin"] != "custom" else "authored_design_default"
    form, title = FORMS[authority]
    prefix = None
    for key in inputs["pillars"]:
        word = _INSTITUTIONS[key]
        prefix = word if prefix is None else Text("{first} and {second}|government", first=prefix, second=word)
    if prefix is None:
        prefix = (_VALUE_WORDS["hive"] if "hive" in inputs["values"] else
                  _VALUE_WORDS["trade"] if "trade" in inputs["values"] else
                  _VALUE_WORDS["faith"] if "faith" in inputs["values"] and authority != "priesthood" else
                  _VALUE_WORDS["collective"] if "collective" in inputs["values"] else None)
    # The name is a message composed of its parts (world/ui_text.py), so the
    # reader's language can order them; its English is "Temple Council".
    label = (Text("{institutions} {form}|government", institutions=prefix, form=Text(form))
             if prefix is not None else Text(form))
    sentences = []
    if inputs["origin"] and inputs["origin"] != "custom":
        sentences.append(ORIGINS[inputs["origin"]]["description"])
    if inputs["origin_story"]:
        sentences.append(inputs["origin_story"])
    if inputs["values"]:
        sentences.append("Its stated values are " + ", ".join(VALUES[key]["label"].lower() for key in inputs["values"]) + ".")
    sentences.extend(PILLARS[key]["description"] for key in inputs["pillars"])
    sentences.append(AUTHORITIES[authority]["description"])
    warnings = []
    if inputs["origin"] == "persecuted_refuge" and "openness" in inputs["values"]:
        warnings.append("A sealed refuge and openness are both selected; define who may enter and how its borders changed.")
    if "hive" in inputs["values"] and authority == "elected":
        warnings.append("Shared mind and elected office are both selected; define how individual votes and collective decisions coexist.")
    if inputs["origin"] == "custom" and not inputs["origin_story"]:
        warnings.append("An author's origin is selected but its founding story is still unwritten.")
    return {"schema_version": SCHEMA_VERSION, "government_type": label,
            "government_desc": " ".join(sentences), "ruler_title": title,
            "effective_authority": authority, "authority_source": "chosen" if explicit else "inferred_from_authored_choices",
            "authority_basis": authority_basis,
            "warnings": warnings,
            "display_rows": [{"label": label, "value": text} for label, text in describe_rows(inputs)],
            "provenance": {"source": "author_roster", "basis": "authored_narrative", "measured": False,
                           "classification_version": SCHEMA_VERSION}}


def design_label(realm: Any) -> Any:
    """A realm's authored-design government as the message it was composed
    from, or None: when the realm has no design, or its government's name
    is no longer the one the design gives it (the author renamed it)."""
    if not isinstance(realm, Mapping) or not isinstance(realm.get("government"), Mapping):
        return None
    try:
        derived = design(realm["government"])
    except (TypeError, ValueError):
        return None
    label = derived["government_type"] if derived else None
    return label if label and label == str(realm.get("government_type") or "") else None


def describe_rows(value: Any) -> list[tuple[str, str]]:
    """Plain-text labeled choices for exports, with no geographical claims."""
    inputs = normalise(value)
    if inputs is None:
        return []
    rows = []
    if inputs["origin"]:
        rows.append(("Origin", ORIGINS[inputs["origin"]]["label"]))
    if inputs["origin_story"]:
        rows.append(("Origin story", inputs["origin_story"]))
    for field, label, options in (("values", "Values", VALUES), ("pillars", "Societal pillars", PILLARS)):
        if inputs[field]:
            rows.append((label, ", ".join(options[key]["label"] for key in inputs[field])))
    if inputs["authority"]:
        rows.append(("Authority", AUTHORITIES[inputs["authority"]]["label"]))
    return rows


def apply_design(realm: dict, value: Any, *, roster_realm_id=None, named_government=None,
                 source="author_roster") -> None:
    """Apply one authored design to lore without touching the physical model."""
    inputs = normalise(value)
    if inputs is None:
        realm.pop("government", None)
        realm.pop("government_design", None)
        if isinstance(realm.get("field_status"), dict):
            realm["field_status"].pop("government", None)
            realm["field_status"].pop("government_design", None)
        return
    from .lore_status import field_status, mark_author_fields
    derived = design(inputs)
    derived["provenance"]["source"] = source
    if roster_realm_id is not None:
        derived["provenance"]["roster_realm_id"] = str(roster_realm_id)
    if named_government is not None and named_government[0] != derived["government_type"]:
        derived["warnings"].append(
            f"The realm name suggests {named_government[0]}, while its authored design specifies "
            f"{derived['government_type']}. The authored design is used; the name is kept.")
    ruler = realm.get("ruler")
    if not isinstance(ruler, dict):
        ruler = {}
        realm["ruler"] = ruler
    old_title = ruler.get("title")
    old_name = ruler.get("name")
    if (isinstance(old_name, str) and old_title and old_name.startswith(str(old_title) + " ")
            and field_status(ruler, "name") != "author"):
        ruler["name"] = derived["ruler_title"] + old_name[len(str(old_title)):]
    ruler["title"] = derived["ruler_title"]
    mark_author_fields(ruler, ["title"])
    realm["government"] = inputs
    realm["government_design"] = derived
    realm["government_type"] = derived["government_type"]
    realm["government_desc"] = derived["government_desc"]
    mark_author_fields(realm, ["government", "government_design", "government_type", "government_desc"])
