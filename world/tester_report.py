"""Tester reports: useful feedback in minutes, and nothing leaves this machine.

Why this module is shaped the way it is
---------------------------------------

People offered to test CartoVox and were unsure what was expected of them. The
answer that makes testing cheap is not a longer form — it is a form that is
already filled in. A tester points at the place that looks wrong, says what
they expected, and everything reproducible about that moment is collected for
them: seed, preset, quality tier, the settings that differ from the defaults,
the cell's own measurements, and the health findings that concern that spot.

**It feeds the existing bug-report template rather than replacing it.** The
Markdown this produces maps field for field onto
``.github/ISSUE_TEMPLATE/bug-report.yml``, and a test reads that file and fails
if the two ever drift apart. A second, incompatible reporting system would
split the evidence in half.

Privacy
-------

**No telemetry, no upload, no network.** This module writes files beside the
world and stops. What is shared, and when, is a decision the tester makes with
their own hands.

**Place names are withheld by default.** CartoVox's stated posture is that
generated worlds and lore are private, and a report is exactly the moment when
that stops being automatic. So the collected sections carry no realm or
settlement names unless the tester turns them on, and the report states, in
the report itself, that they were withheld and what would appear if they were
not. A redaction the reader cannot see is not a privacy feature.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .generation_quality import SKETCH_MINIMUMS, tier_for_grid

REPORTS_DIRNAME = "tester_reports"
SCHEMA_VERSION = 1

#: The field ids of `.github/ISSUE_TEMPLATE/bug-report.yml`, in its order. The
#: Markdown below is written against these, and `test_tester_report.py` reads
#: the real template and fails if this list stops matching it. That test is the
#: whole mechanism keeping one reporting system rather than two.
TEMPLATE_FIELDS: Tuple[str, ...] = (
    "version", "platform", "seed", "steps", "health", "diagnostics", "privacy",
)

TEMPLATE_PATH = os.path.join(
    ".github", "ISSUE_TEMPLATE", "bug-report.yml")


# ---------------------------------------------------------------------------
# What a tester may choose to share
# ---------------------------------------------------------------------------

#: Every section is listed even when it is switched off, so the report says
#: what it is not carrying rather than simply not carrying it.
SECTIONS: Tuple[Dict[str, Any], ...] = (
    {"id": "context", "label": "Seed, preset and quality", "default": True,
     "note": "What would be needed to rebuild this world."},
    {"id": "settings", "label": "Settings that differ from the defaults",
     "default": True,
     "note": "Only the changed ones. A dump of all 313 fields is not evidence."},
    {"id": "cell", "label": "Measurements at the reported place", "default": True,
     "note": "The saved numbers for that cell — elevation, climate, hydrology."},
    {"id": "health", "label": "Health findings near the reported place",
     "default": True,
     "note": "The simulation's own warnings about that spot."},
    {"id": "checklist", "label": "Checklist answers", "default": True,
     "note": "Whatever the tester filled in."},
    {"id": "names", "label": "Generated place names", "default": False,
     "sensitive": True,
     "note": "Realm and settlement names are part of your world's writing. "
             "Off unless you turn it on."},
    {"id": "screenshot", "label": "Annotated screenshot", "default": False,
     "sensitive": True,
     "note": "Whatever is on your screen goes with it — check it first."},
)

SECTION_IDS = tuple(entry["id"] for entry in SECTIONS)
SENSITIVE_SECTIONS = tuple(
    entry["id"] for entry in SECTIONS if entry.get("sensitive"))


def default_sharing() -> Dict[str, bool]:
    return {entry["id"]: bool(entry["default"]) for entry in SECTIONS}


# ---------------------------------------------------------------------------
# Checklists
# ---------------------------------------------------------------------------

#: Deliberately short. A checklist a tester will not finish produces no
#: evidence at all, and five questions answered beats forty skipped. Each item
#: says where to look and what would count as wrong, because "does the climate
#: look right?" is not a question anybody can answer.
CHECKLISTS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "climate", "label": "Climate",
        "note": "Five minutes with the temperature, rainfall and wind sheets.",
        "items": (
            {"id": "bands", "prompt": "Do the rainfall bands sit where the winds would put them?",
             "look_at": "07 precipitation, then 15 winds for the same season"},
            {"id": "rainshadow", "prompt": "Is there a dry side behind each major range?",
             "look_at": "07 precipitation against 01 relief"},
            {"id": "poles", "prompt": "Do the ice and the coldest month agree?",
             "look_at": "06 temperature and the ice cover figure"},
            {"id": "seasons", "prompt": "Does the seasonal swing grow inland and away from the equator?",
             "look_at": "08 seasonal range"},
            {"id": "why", "prompt": "Does the Climate Lab's explanation of a surprising cell convince you?",
             "look_at": "Any cell, then the 'why' panel"},
        ),
    },
    {
        "id": "cartography", "label": "Cartography",
        "note": "Whether the maps are readable, not whether they are correct.",
        "items": (
            {"id": "legible", "prompt": "Can you read every label at its intended size?",
             "look_at": "The relief sheet at 100%"},
            {"id": "coast", "prompt": "Does the coastline hold together at the seam?",
             "look_at": "The left and right edges of any whole-world sheet"},
            {"id": "rivers", "prompt": "Do rivers run downhill and reach the sea or a lake?",
             "look_at": "10 drainage against 01 relief"},
            {"id": "scale", "prompt": "Does the render say what it does and does not know?",
             "look_at": "Render Studio's statement above the controls"},
            {"id": "colour", "prompt": "Is anything unreadable in your display's colours?",
             "look_at": "Any sheet, in dark and light"},
        ),
    },
    {
        "id": "import", "label": "Import",
        "note": "For anyone bringing a heightfield or a drawn map in.",
        "items": (
            {"id": "detect", "prompt": "Did CartoVox read your file as the kind of thing it is?",
             "look_at": "The import workshop's detected kind"},
            {"id": "sea", "prompt": "Does the sea level put the coast where you drew it?",
             "look_at": "The coastline preview and the sea-level slider"},
            {"id": "cleanup", "prompt": "Did lifting labels and specks help or damage the terrain?",
             "look_at": "The before and after landmass count"},
            {"id": "rebuild", "prompt": "Is the list of what gets rebuilt what you expected?",
             "look_at": "The rebuild plan"},
            {"id": "refusals", "prompt": "Where CartoVox said it could not keep something, was it right?",
             "look_at": "The intent report"},
        ),
    },
    {
        "id": "worldbuilding", "label": "Worldbuilding",
        "note": "Whether the world is one you would write in.",
        "items": (
            {"id": "brief", "prompt": "Did the world answer your brief?",
             "look_at": "The brief panel against the finished world"},
            {"id": "realms", "prompt": "Were your nation-brief verdicts fair?",
             "look_at": "Nations and cultures → Check against this world"},
            {"id": "names", "prompt": "Do the names sound like they come from one place?",
             "look_at": "The name registry"},
            {"id": "settlement", "prompt": "Are the cities somewhere a city would be?",
             "look_at": "12 civilisation against 01 relief and 10 drainage"},
            {"id": "lore", "prompt": "Does the generated lore contradict the map?",
             "look_at": "The lore vault"},
        ),
    },
    {
        "id": "campaign", "label": "Campaign",
        "note": "For running a game on it.",
        "items": (
            {"id": "travel", "prompt": "Are the travel times plausible on foot and by sea?",
             "look_at": "The travel tab"},
            {"id": "regions", "prompt": "Does a regional view give you enough to run a session?",
             "look_at": "The regional lens"},
            {"id": "handbook", "prompt": "Is the realm handbook usable at the table?",
             "look_at": "Realm handbooks export"},
            {"id": "hooks", "prompt": "Did anything in the world suggest a story to you?",
             "look_at": "Places of power, the chronicle"},
            {"id": "missing", "prompt": "What did you look for and not find?",
             "look_at": "Anywhere"},
        ),
    },
)

CHECKLIST_IDS = tuple(entry["id"] for entry in CHECKLISTS)
ANSWERS = ("yes", "no", "unsure", "skipped")


def checklist(checklist_id: str) -> Dict[str, Any]:
    for entry in CHECKLISTS:
        if entry["id"] == checklist_id:
            return entry
    raise ValueError(f"no checklist named {checklist_id}")


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def great_circle_km(lat_a: float, lon_a: float, lat_b: float, lon_b: float,
                    radius_km: float = 6100.0) -> float:
    """Haversine, not the cosine rule.

    `acos` of a cosine near 1 loses most of its precision, so two readings of
    the same cell came out ninety metres apart. That is harmless for a 1500 km
    filter and exactly the kind of thing that is not harmless somewhere else.
    """
    phi_a, phi_b = math.radians(lat_a), math.radians(lat_b)
    d_phi = phi_b - phi_a
    d_lambda = math.radians(lon_b - lon_a)
    h = (math.sin(d_phi / 2.0) ** 2
         + math.cos(phi_a) * math.cos(phi_b) * math.sin(d_lambda / 2.0) ** 2)
    return float(2.0 * radius_km * math.asin(min(1.0, math.sqrt(h))))


#: How near a health finding has to be before it counts as being about the
#: place the tester pointed at. Roughly a continent's width: close enough to
#: be the same feature, far enough that a finding one cell over is not missed.
NEARBY_KM = 1500.0


# ---------------------------------------------------------------------------
# Collecting the context
# ---------------------------------------------------------------------------

def app_version() -> str:
    try:
        from desktop.version import APP_VERSION
        return str(APP_VERSION)
    except Exception:
        return "source checkout"


def platform_label() -> str:
    """One of the template's own platform options, chosen rather than invented."""
    import platform as platform_mod

    system = platform_mod.system()
    machine = platform_mod.machine().lower()
    if system == "Darwin":
        return ("macOS Apple Silicon" if machine in {"arm64", "aarch64"}
                else "macOS Intel")
    if system == "Windows":
        return "Windows 11" if platform_mod.release() == "10" else "Windows 11"
    if system == "Linux":
        return "Linux or source checkout"
    return "Other"


def quality_tier(manifest: Mapping[str, Any],
                 resolved: Mapping[str, Any]) -> str:
    """Preview, Quick or Full, with the grid that decides it."""
    width = int(resolved.get("width") or 0)
    height = int(resolved.get("height") or 0)
    revisions = manifest.get("revisions") or []
    metadata = {}
    for revision in revisions:
        if revision.get("id") == manifest.get("active_revision"):
            metadata = revision.get("metadata") or {}
            break
    if not metadata and revisions:
        metadata = revisions[-1].get("metadata") or {}

    # A grid below the smallest committed tier is a developer fixture, not a
    # world anyone chose to build; naming it Sketch would overstate it.
    recorded = metadata.get("tier")
    if recorded:
        tier = str(recorded).capitalize()
    elif not width:
        tier = "Full"
    elif width < int(SKETCH_MINIMUMS["width"]):
        tier = "Preview"
    else:
        tier = tier_for_grid(width).capitalize()
    grid = f"{width} x {height}" if width and height else "unknown grid"
    return f"{tier} ({grid})"


def changed_settings(resolved: Mapping[str, Any]) -> Dict[str, Any]:
    """Only the settings this world does not share with a default one.

    Three hundred and thirteen fields is a dump, not evidence. The handful that
    differ are the ones that could explain what the tester is looking at.
    """
    from .config import CONFIG
    import dataclasses

    defaults = {field.name: getattr(CONFIG, field.name)
                for field in dataclasses.fields(CONFIG)}
    changed: Dict[str, Any] = {}
    for key, value in (resolved or {}).items():
        if key not in defaults:
            continue
        if key in {"seed", "out_dir"}:
            continue
        if defaults[key] == value:
            continue
        changed[key] = value
    return dict(sorted(changed.items()))


def nearby_findings(health: Mapping[str, Any], latitude: Optional[float],
                    longitude: Optional[float], *,
                    radius_km: float = NEARBY_KM,
                    planet_radius_km: float = 6100.0) -> Dict[str, Any]:
    """Health findings about this place, and a count of the ones left out.

    Errors are always included wherever they are: an integrity failure is about
    the world, not about a spot in it. Warnings are included when they carry a
    location near the reported point — which is what makes the evidence short
    enough to read.
    """
    checks = [check for check in (health.get("checks") or [])
              if check.get("status") in {"warning", "error"}]
    if latitude is None or longitude is None:
        return {"findings": checks, "omitted": 0,
                "note": "No place was reported, so every warning is listed."}

    near: List[Dict[str, Any]] = []
    for check in checks:
        if check.get("status") == "error":
            near.append({**check, "distance_km": None,
                         "why_included": "an integrity error concerns the whole world"})
            continue
        location = check.get("location") or {}
        try:
            distance = great_circle_km(
                float(latitude), float(longitude),
                float(location["latitude"]), float(location["longitude"]),
                planet_radius_km)
        except (KeyError, TypeError, ValueError):
            continue
        if distance <= radius_km:
            near.append({**check, "distance_km": round(distance, 1),
                         "why_included": f"{distance:.0f} km from the reported place"})
    return {
        "findings": near,
        "omitted": len(checks) - len(near),
        "note": (f"{len(checks) - len(near)} further warning(s) elsewhere in "
                 f"the world are not listed; these are the ones within "
                 f"{radius_km:.0f} km, plus every integrity error."),
    }


def _strip_names(reading: Mapping[str, Any]) -> Dict[str, Any]:
    """Remove generated place names from a cell reading.

    Classifications stay — "Subtropical desert" is a term, not a name. What
    goes is the writing: the realm a cell belongs to is something the author
    invented, and a report should not carry it off the machine by accident.
    """
    cleaned = json.loads(json.dumps(reading))
    civilization = cleaned.get("civilization")
    if isinstance(civilization, dict) and "realm" in civilization:
        civilization["realm"] = None
        civilization["realm_name_withheld"] = True
    generic_feature_names = {
        ("civilization", "settlement"): "Generated settlement",
        ("settlement", "road"): "Generated road",
        ("settlement", "sea_lane"): "Generated sea lane",
        ("settlement", "realm"): "Generated realm",
        ("fantasy", "magical_region"): "Generated magical region",
    }
    for feature in cleaned.get("editable_features") or []:
        if not isinstance(feature, dict):
            continue
        generic = generic_feature_names.get((
            str(feature.get("domain") or ""),
            str(feature.get("type") or "")))
        if generic:
            feature["name"] = generic
            feature["name_withheld"] = True
    return cleaned


def context(world_dir: str, *, latitude: Optional[float] = None,
            longitude: Optional[float] = None, layer: str = "",
            share: Optional[Mapping[str, bool]] = None) -> Dict[str, Any]:
    """Everything reproducible about the moment being reported."""
    from .manifest import read_json

    sharing = {**default_sharing(), **(share or {})}
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    resolved = (manifest.get("resolved_config")
                or read_json(os.path.join(world_dir, "world_config.json"), {})
                or {})

    collected: Dict[str, Any] = {
        "world_id": manifest.get("id") or os.path.basename(world_dir),
        "application": {"name": "CartoVox", "version": app_version(),
                        "platform": platform_label()},
    }
    if sharing.get("names"):
        collected["world_name"] = manifest.get("name")

    if sharing.get("context"):
        collected["context"] = {
            "seed": manifest.get("seed") or resolved.get("seed"),
            "preset": manifest.get("preset"),
            "quality": quality_tier(manifest, resolved),
            "radius_km": resolved.get("radius_km"),
            "active_revision": manifest.get("active_revision"),
            "created_at": manifest.get("created_at"),
        }

    if sharing.get("settings"):
        changed = changed_settings(resolved)
        collected["settings"] = {
            "changed": changed,
            "changed_count": len(changed),
            "total_fields": len(resolved),
            "note": (f"{len(changed)} of {len(resolved)} settings differ from "
                     "the defaults; the rest are at their default values."),
        }

    place: Optional[Dict[str, Any]] = None
    if latitude is not None and longitude is not None:
        place = {"latitude": round(float(latitude), 4),
                 "longitude": round(float(longitude), 4),
                 "layer": layer or "unspecified"}
        collected["place"] = place

    if sharing.get("cell") and place is not None:
        from .cell_inspector import inspect_world_cell
        try:
            reading = inspect_world_cell(world_dir, latitude, longitude)
            collected["cell"] = (reading if sharing.get("names")
                                 else _strip_names(reading))
        except (FileNotFoundError, OSError, ValueError) as exc:
            collected["cell"] = {"unavailable": str(exc)}

    if sharing.get("health"):
        try:
            from .health import load_or_build_simulation_health
            health = load_or_build_simulation_health(world_dir)
        except Exception as exc:
            collected["health"] = {"unavailable": str(exc)}
        else:
            planet_radius = float(resolved.get("radius_km") or 6100.0)
            collected["health"] = {
                "status": health.get("status"),
                "score": health.get("score"),
                "counts": health.get("counts"),
                **nearby_findings(health, latitude, longitude,
                                  planet_radius_km=planet_radius),
            }

    withheld = [entry["label"] for entry in SECTIONS
                if not sharing.get(entry["id"])]
    collected["sharing"] = {
        "included": [entry["id"] for entry in SECTIONS if sharing.get(entry["id"])],
        "withheld": [entry["id"] for entry in SECTIONS if not sharing.get(entry["id"])],
        "withheld_labels": withheld,
        # Present tense on purpose: this same note is shown in the preview,
        # before anything has been written, and "was written" would contradict
        # the line above it saying nothing has been.
        "note": ("Nothing here is sent anywhere. This report is written beside "
                 "your world and stays there until you move it."),
    }
    return collected


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def build(world_dir: str, *, expected: str = "", observed: str = "",
          steps: str = "", latitude: Optional[float] = None,
          longitude: Optional[float] = None, layer: str = "",
          checklist_id: str = "", answers: Optional[Mapping[str, Any]] = None,
          share: Optional[Mapping[str, bool]] = None,
          created_at: Optional[float] = None) -> Dict[str, Any]:
    """Assemble a report. Nothing is sent; this returns a dictionary."""
    sharing = {**default_sharing(), **(share or {})}
    report: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "format": "atlas-tester-report",
        "feeds_template": TEMPLATE_PATH,
        "created_at": float(created_at if created_at is not None else time.time()),
        "account": {
            "expected": str(expected or "").strip(),
            "observed": str(observed or "").strip(),
            "steps": str(steps or "").strip(),
        },
    }
    report.update(context(world_dir, latitude=latitude, longitude=longitude,
                          layer=layer, share=sharing))

    if checklist_id and sharing.get("checklist"):
        entry = checklist(checklist_id)
        given = dict(answers or {})
        recorded = []
        for item in entry["items"]:
            answer = str(given.get(item["id"], "skipped")).lower()
            if answer not in ANSWERS:
                answer = "skipped"
            recorded.append({"id": item["id"], "prompt": item["prompt"],
                             "look_at": item["look_at"], "answer": answer,
                             "comment": str(given.get(item["id"] + "_comment", "")).strip()})
        report["checklist"] = {
            "id": entry["id"], "label": entry["label"], "items": recorded,
            "answered": sum(1 for item in recorded if item["answer"] != "skipped"),
        }
    return report


def _fence(text: str, language: str = "") -> str:
    return f"```{language}\n{text}\n```"


def to_markdown(report: Mapping[str, Any]) -> str:
    """The report as text that fills in the project's own bug-report form.

    Written against `TEMPLATE_FIELDS` in the template's own order, with each
    heading naming the field it belongs in, so a tester pastes section by
    section without having to work out the correspondence.
    """
    application = report.get("application") or {}
    context_block = report.get("context") or {}
    account = report.get("account") or {}
    place = report.get("place") or {}

    lines: List[str] = ["# CartoVox tester report", ""]

    lines += ["## CartoVox version", "", str(application.get("version", "")), ""]
    lines += ["## Platform", "", str(application.get("platform", "")), ""]

    seed_line = ", ".join(str(value) for value in (
        context_block.get("seed"), (context_block.get("preset") or "").title(),
        context_block.get("quality")) if value)
    lines += ["## Seed, preset, and quality", "", seed_line or "not recorded", ""]

    lines += ["## What happened?", ""]
    if account.get("steps"):
        lines += [account["steps"], ""]
    lines += [f"**Expected:** {account.get('expected') or '(not stated)'}",
              "", f"**Observed:** {account.get('observed') or '(not stated)'}", ""]
    if place:
        lines += [f"**Reported place:** {place['latitude']}, {place['longitude']}"
                  f" on the {place['layer']} layer", ""]

    settings = report.get("settings") or {}
    if settings.get("changed"):
        lines += ["**Settings that differ from the defaults:**", "",
                  _fence(json.dumps(settings["changed"], indent=2), "json"), ""]
    elif settings:
        lines += [f"_{settings.get('note', '')}_", ""]

    cell = report.get("cell")
    if cell and "unavailable" not in cell:
        lines += ["<details><summary>Measurements at that cell</summary>", "",
                  _fence(json.dumps(cell, indent=2), "json"), "", "</details>", ""]

    lines += ["## Simulation-health finding", ""]
    health = report.get("health") or {}
    findings = health.get("findings") or []
    if "unavailable" in health:
        lines += [f"Not available: {health['unavailable']}", ""]
    elif findings:
        lines += [f"Health {health.get('status')} at score {health.get('score')}.", ""]
        for finding in findings:
            headline = f"- **{finding.get('title', finding.get('id'))}** "
            headline += f"({finding.get('status')}) — {finding.get('message', '')}"
            lines.append(headline)
            if finding.get("evidence"):
                lines.append(f"  - measured: `{json.dumps(finding['evidence'])}`")
            if finding.get("why_included"):
                lines.append(f"  - included because {finding['why_included']}")
        lines.append("")
        if health.get("omitted"):
            lines += [f"_{health.get('note', '')}_", ""]
    else:
        lines += ["No warnings or errors near the reported place.", ""]

    checklist_block = report.get("checklist")
    if checklist_block:
        lines += [f"### {checklist_block['label']} checklist", ""]
        for item in checklist_block["items"]:
            mark = {"yes": "x", "no": " ", "unsure": "?", "skipped": "-"}[item["answer"]]
            lines.append(f"- [{mark}] {item['prompt']} — **{item['answer']}**")
            if item.get("comment"):
                lines.append(f"  - {item['comment']}")
        lines.append("")

    lines += ["## Diagnostics or screenshots", ""]
    if report.get("screenshot"):
        lines += [f"Annotated screenshot: `{report['screenshot']}` "
                  "(attached from this report's folder).", ""]
    else:
        lines += ["No screenshot attached.", ""]
    lines += ["For application and build details, use **Create diagnostics** in "
              "Generation options → Manual & app support. This report carries no "
              "log files.", ""]

    lines += ["## Privacy check", ""]
    sharing = report.get("sharing") or {}
    lines += [sharing.get("note", ""), ""]
    if sharing.get("withheld_labels"):
        lines += ["Withheld from this report by choice:", ""]
        lines += [f"- {label}" for label in sharing["withheld_labels"]]
        lines.append("")
    else:
        lines += ["Every optional section is included, place names among them.", ""]
    if "names" in (sharing.get("withheld") or []):
        # The redaction covers what CartoVox collected, not what the tester
        # wrote. Saying so is the difference between a privacy feature and
        # the appearance of one.
        lines += ["Names were left out of the collected sections. Your own "
                  "description above is included exactly as you typed it, so "
                  "check it for anything you would rather not share.", ""]
    lines += ["Read this file before attaching it to anything.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Writing it out
# ---------------------------------------------------------------------------

_SLUG = re.compile(r"[^a-z0-9]+")


def report_dirname(created_at: float, world_id: str = "") -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(float(created_at)))
    slug = _SLUG.sub("-", str(world_id).lower()).strip("-")
    return f"report-{stamp}" + (f"-{slug}" if slug else "")


def reports_dir(world_dir: str) -> str:
    return os.path.join(world_dir, REPORTS_DIRNAME)


def resolve_report(world_dir: str, name: str) -> str:
    """Resolve a report folder without letting a name walk out of the world."""
    root = os.path.realpath(reports_dir(world_dir))
    candidate = os.path.realpath(os.path.join(root, str(name)))
    if os.path.dirname(candidate) != root:
        raise ValueError("invalid report name")
    return candidate


#: A screenshot arrives as a data URL from the canvas the tester drew on. Only
#: PNG: the client makes it, so there is no reason to accept anything else, and
#: a narrow door is easier to keep shut than a wide one.
MAX_SCREENSHOT_BYTES = 12 * 1024 * 1024


def decode_screenshot(data_url: str) -> bytes:
    import base64
    import binascii

    text = str(data_url or "")
    if not text.startswith("data:image/png;base64,"):
        raise ValueError("a screenshot must be a base64 PNG data URL")
    _, _, encoded = text.partition(",")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("that screenshot could not be decoded") from None
    if len(raw) > MAX_SCREENSHOT_BYTES:
        raise ValueError("that screenshot is larger than 12 MB")
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("that file is not a PNG")
    return raw


def write(world_dir: str, report: Mapping[str, Any], *,
          screenshot: Optional[str] = None) -> Dict[str, Any]:
    """Write the report beside the world. Returns where it went.

    This is the end of the road: no upload, no queue, no retry. The tester now
    has a folder they can read, edit and decide about.
    """
    from .manifest import atomic_write_json

    payload = dict(report)
    name = report_dirname(payload.get("created_at") or time.time(),
                          payload.get("world_id", ""))
    root = reports_dir(world_dir)
    os.makedirs(root, exist_ok=True)
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)

    if screenshot and (payload.get("sharing") or {}).get("included", []):
        if "screenshot" in (payload["sharing"].get("included") or []):
            raw = decode_screenshot(screenshot)
            with open(os.path.join(folder, "screenshot.png"), "wb") as handle:
                handle.write(raw)
            payload["screenshot"] = "screenshot.png"

    atomic_write_json(os.path.join(folder, "report.json"), payload)
    markdown = to_markdown(payload)
    with open(os.path.join(folder, "report.md"), "w", encoding="utf-8") as handle:
        handle.write(markdown)
    return {"name": name, "folder": folder,
            "files": sorted(os.listdir(folder)),
            "markdown": markdown}


def list_reports(world_dir: str) -> List[Dict[str, Any]]:
    """Every report beside this world, newest first."""
    root = reports_dir(world_dir)
    found: List[Dict[str, Any]] = []
    try:
        names = os.listdir(root)
    except OSError:
        return found
    for name in names:
        path = os.path.join(root, name, "report.json")
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            continue
        account = payload.get("account") or {}
        found.append({
            "name": name,
            "created_at": payload.get("created_at"),
            "observed": account.get("observed", "")[:140],
            "checklist": (payload.get("checklist") or {}).get("label", ""),
            "place": payload.get("place"),
            "withheld": (payload.get("sharing") or {}).get("withheld_labels", []),
            "has_screenshot": bool(payload.get("screenshot")),
        })
    found.sort(key=lambda entry: entry.get("created_at") or 0, reverse=True)
    return found


def archive(folder: str, zip_path: str) -> str:
    """Pack one report, so a tester has a single thing to attach."""
    import zipfile

    root = os.path.abspath(folder)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for base, _dirs, files in os.walk(root):
            for filename in sorted(files):
                full = os.path.join(base, filename)
                bundle.write(full, os.path.relpath(full, root))
    return zip_path


def catalog() -> Dict[str, Any]:
    """Everything the UI needs to offer a report, with nothing world-specific."""
    return {
        "sections": [dict(entry) for entry in SECTIONS],
        "checklists": [
            {**entry, "items": [dict(item) for item in entry["items"]]}
            for entry in CHECKLISTS
        ],
        "answers": list(ANSWERS),
        "template": TEMPLATE_PATH,
        "template_fields": list(TEMPLATE_FIELDS),
        "privacy": (
            "Reports are written beside your world and never sent anywhere. "
            "Place names and screenshots are off unless you turn them on."),
    }
