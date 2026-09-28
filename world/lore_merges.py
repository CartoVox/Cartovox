"""Imported notes merged with the world's own places, peoples and characters.

An imported page about "Ashford" and the realm the world generated as
Ashford are the same thing. Once the author says so, the realm's dossier
carries the page, a pinned note needs no pin of its own to sit on the map,
and search finds one Ashford. A merge is only ever the author's choice: the
world suggests pages by name (the page's title or an alias against an entry's
name), and nothing is merged until the author picks one.

Merges live in ``lore_merges.json``: an imported page (``<batch>:<page>``)
to a gazetteer entry id (``realms:C1``). The imported page and the generated
entry both stay as they are; undoing a merge removes the line and nothing else.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Optional

FILE = "lore_merges.json"
SCHEMA_VERSION = 1
MAX_MERGES = 5000
MAX_SUGGESTIONS = 6

#: The world's kinds a record of each type may be (any, for a plain note).
COMPATIBLE = {
    "place": {"cities", "lands", "lakes", "rivers", "ranges", "deserts", "waters", "continents", "oceans",
              "powers", "extremes"},
    "faction": {"realms", "cultures"},
    "character": {"characters"},
    "faith": {"religions"},
}


def _read(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, FILE), {}) or {}
    merges = data.get("merges") if isinstance(data, dict) else None
    return {"schema_version": SCHEMA_VERSION,
            "merges": {str(key): value for key, value in (merges or {}).items()
                       if isinstance(value, dict) and value.get("entity")}}


def _write(world_dir: str, data: Dict[str, Any]) -> None:
    from .manifest import atomic_write_json
    atomic_write_json(os.path.join(world_dir, FILE), data)


def key(batch_id: str, page_id: str) -> str:
    return f"{batch_id}:{page_id}"


def _norm(text: Any) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip().casefold()
    return re.sub(r"^the ", "", text)


def _imported_page(world_dir: str, batch_id: str, page_id: str) -> Dict[str, Any]:
    from .lore_import import batch_folder, report_at
    report = report_at(batch_folder(world_dir, batch_id))
    page = next((row for row in report["pages"] if row.get("id") == str(page_id)), None)
    if page is None or page["id"] not in report.get("selected", []):
        raise KeyError("That page is not part of the imported lore")
    return {"report": report, "page": page}


def suggestions(world_dir: str, batch_id: str, page_id: str) -> Dict[str, Any]:
    """The world's entries whose name the page's title or aliases give."""
    from .gazetteer import build_gazetteer_index
    found = _imported_page(world_dir, batch_id, page_id)
    page = found["page"]
    names = [_norm(page.get("title"))] + [_norm(alias) for alias in page.get("aliases") or []]
    names = [name for name in names if name]
    allowed = COMPATIBLE.get(str(page.get("entity_type") or "note"))
    exact, within = [], []
    for entry in build_gazetteer_index(world_dir).get("entries") or []:
        if allowed is not None and entry.get("kind") not in allowed:
            continue
        name = _norm(entry.get("name"))
        if not name:
            continue
        row = {key_: entry.get(key_) for key_ in ("id", "kind", "kind_label", "name", "subtitle")}
        if name in names:
            exact.append(row)
        elif len(name) >= 4 and any(re.search(rf"\b{re.escape(name)}\b", title) for title in names):
            within.append(row)             # "Kingdom of Ashford" names Ashford
    current = _read(world_dir)["merges"].get(key(batch_id, page_id))
    return {"page_id": str(page_id), "merged": current,
            "suggestions": (exact + within)[:MAX_SUGGESTIONS]}


def merge(world_dir: str, batch_id: str, page_id: str, entity_id: Optional[str]) -> Dict[str, Any]:
    """Merge a page with an entry, or undo its merge when ``entity_id`` is None."""
    from .gazetteer import build_gazetteer_index
    found = _imported_page(world_dir, batch_id, page_id)
    data = _read(world_dir)
    name = key(batch_id, page_id)
    if entity_id is None:
        data["merges"].pop(name, None)
    else:
        entry = next((row for row in build_gazetteer_index(world_dir).get("entries") or []
                      if row.get("id") == str(entity_id)), None)
        if entry is None:
            raise KeyError("That place or person is not in this world")
        allowed = COMPATIBLE.get(str(found["page"].get("entity_type") or "note"))
        if allowed is not None and entry.get("kind") not in allowed:
            raise ValueError(f"A {found['page'].get('entity_type')} record cannot be merged with a {entry.get('kind_label')}")
        if name not in data["merges"] and len(data["merges"]) >= MAX_MERGES:
            raise ValueError("This world already holds the most merges it can")
        data["merges"][name] = {"entity": entry["id"], "name": entry.get("name"), "kind": entry.get("kind"),
                                "kind_label": entry.get("kind_label"), "at": int(time.time())}
    _write(world_dir, data)
    return {"page_id": str(page_id), "merged": data["merges"].get(name)}


def for_batch(world_dir: str, batch_id: str) -> Dict[str, Any]:
    """This batch's merges, by page id."""
    prefix = f"{batch_id}:"
    return {name[len(prefix):]: value for name, value in _read(world_dir)["merges"].items()
            if name.startswith(prefix)}


def pages_for(world_dir: str, entity_id: str) -> List[Dict[str, Any]]:
    """The imported pages merged with one entry, with the page's own words."""
    from .lore_import import ACTIVE, batch_folder, report_at
    rows = []
    for name, value in _read(world_dir)["merges"].items():
        if value.get("entity") != entity_id or ":" not in name:
            continue
        batch_id, page_id = name.split(":", 1)
        try:
            folder = batch_folder(world_dir, batch_id)
            report = report_at(folder)
        except (OSError, ValueError, KeyError):
            continue                        # a trashed or missing batch merges nothing
        page = next((row for row in report["pages"] if row.get("id") == page_id), None)
        if page is None or page_id not in report.get("selected", []):
            continue
        try:
            text = (folder / page["file"]).read_text("utf-8")
        except OSError:
            text = ""
        typed = page.get("entity_type", "note") != "note"
        rows.append({"batch_id": batch_id, "page_id": page_id, "title": page.get("title") or "Untitled page",
                     "path": f"{ACTIVE}/{batch_id}/{page['file']}", "text": text,
                     # A typed record's names and fields travel with it.
                     "aliases": list(page.get("aliases") or []) if typed else [],
                     "fields": dict(page.get("fields") or {}) if typed else {}})
    return rows


# ---------------------------------------------------------------------------
# Every exact match at once
# ---------------------------------------------------------------------------

def bulk_preview(world_dir: str, batch_id: str) -> Dict[str, Any]:
    """The pages of a batch whose title or an alias is the name of exactly one
    entry of the world they may be, for the author to review before merging.

    Only exact names are offered (a leading "the" aside); a page that names
    more than one entry, or is merged already, is listed as left alone.
    """
    import hashlib
    import json
    from .gazetteer import build_gazetteer_index
    from .lore_import import batch_folder, report_at
    report = report_at(batch_folder(world_dir, batch_id))
    current = _read(world_dir)["merges"]
    by_name: Dict[str, List[dict]] = {}
    for entry in build_gazetteer_index(world_dir).get("entries") or []:
        name = _norm(entry.get("name"))
        if name:
            by_name.setdefault(name, []).append(entry)
    rows, skipped = [], []
    for page in report["pages"]:
        if page.get("id") not in report.get("selected", []) or page.get("error") or page.get("merged_into"):
            continue
        title = str(page.get("title") or "Untitled page")
        merged = current.get(key(batch_id, page["id"]))
        if merged:
            skipped.append({"page_id": page["id"], "title": title,
                            "reason": f"Already merged with {merged.get('name')}"})
            continue
        allowed = COMPATIBLE.get(str(page.get("entity_type") or "note"))
        found: Dict[str, dict] = {}
        for name in [_norm(title)] + [_norm(alias) for alias in page.get("aliases") or []]:
            for entry in by_name.get(name, []):
                if allowed is None or entry.get("kind") in allowed:
                    found.setdefault(entry["id"], entry)
        if len(found) == 1:
            entry = next(iter(found.values()))
            rows.append({"page_id": page["id"], "title": title,
                         "entity": {key_: entry.get(key_) for key_ in ("id", "kind", "kind_label", "name")}})
        elif found:
            names = ", ".join(f"{entry.get('name')} ({entry.get('kind_label')})" for entry in list(found.values())[:4])
            skipped.append({"page_id": page["id"], "title": title, "reason": f"Names more than one: {names}"})
    token = hashlib.sha256(json.dumps([batch_id, rows], sort_keys=True).encode("utf-8")).hexdigest()[:32]
    return {"rows": rows, "skipped": skipped, "token": token}


def bulk_merge(world_dir: str, batch_id: str, token: Any, page_ids: Any) -> str:
    """Merge the reviewed pages with their entries in one step; returns the
    step's id, which :func:`unmerge_bulk` takes back."""
    from .lore_import import Conflict
    preview = bulk_preview(world_dir, batch_id)
    if token != preview["token"]:
        raise Conflict("The world or the batch changed since the review. Review the matches again.")
    offered = {row["page_id"]: row for row in preview["rows"]}
    if not isinstance(page_ids, list) or not page_ids or not set(page_ids) <= set(offered) \
            or len(set(page_ids)) != len(page_ids):
        raise ValueError("Choose pages from the reviewed matches")
    data = _read(world_dir)
    if len(data["merges"]) + len(page_ids) > MAX_MERGES:
        raise ValueError("This world already holds the most merges it can")
    stamp = int(time.time())
    group = f"bulk-{stamp}-{preview['token'][:8]}"
    for page_id in page_ids:
        entry = offered[page_id]["entity"]
        data["merges"][key(batch_id, page_id)] = {"entity": entry["id"], "name": entry.get("name"),
                                                  "kind": entry.get("kind"), "kind_label": entry.get("kind_label"),
                                                  "at": stamp, "bulk": group}
    _write(world_dir, data)
    return group


def unmerge_bulk(world_dir: str, batch_id: str, group: Any) -> int:
    """Take back one "merge every exact match" step; returns how many merges."""
    data = _read(world_dir)
    prefix = f"{batch_id}:"
    names = [name for name, value in data["merges"].items()
             if name.startswith(prefix) and group and value.get("bulk") == group]
    if not names:
        raise ValueError("Those merges are already undone")
    for name in names:
        data["merges"].pop(name)
    _write(world_dir, data)
    return len(names)
