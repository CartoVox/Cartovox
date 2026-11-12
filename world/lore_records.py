"""Imported lore records edited in the app, and duplicates merged into one.

An import's report is kept exactly as the review wrote it. What the author
changes about a record afterwards -- its type, its aliases, its custom fields
-- is kept beside it in ``.import/records.json`` and laid over the report
whenever the batch is read (:func:`overlay`), so every reader (the Compendium, the
alias registry, relationships, the web of relations, exports) sees the record
as the author has it now, and the original stays recoverable.

Two records for the same person, place or thing -- the same list imported
twice, a spreadsheet row and a Markdown page -- are merged: the one kept takes
the other's name and aliases as aliases, and the fields it lacks; every
relationship that pointed at the other, in any batch, points at the one kept;
and the other becomes a plain note that says where it went. Unmerge puts all
of it back, provided nothing it touched has changed since.
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, List, Optional

from . import lore_import as li
from .manifest import atomic_write_json
from .map_documents import synchronized

RECORDS = "records.json"
HISTORY = 20
MAX_BYTES = 2 * 1024 * 1024
MAX_ALIASES = 30
MAX_ALIAS = 120


def _path(folder):
    return folder / ".import" / RECORDS


def _empty() -> dict:
    return {"version": 1, "records": {}, "undo": [], "redo": []}


def _clean_record(page_id: str, value: Any) -> dict:
    if not isinstance(value, dict) or set(value) - {"entity_type", "aliases", "fields", "scope", "players",
                                                     "parent", "merged_into", "merge"}:
        raise ValueError("Invalid record edit")
    out = {}
    if "players" in value:
        if value["players"] is not True:
            raise ValueError("Invalid record edit")
        out["players"] = True
    if "parent" in value:
        # The page this one sits under in the page tree (world/lore_scope.py).
        from .lore_scope import clean_parent
        parent = clean_parent(value["parent"])
        if parent:
            out["parent"] = parent
    if "entity_type" in value:
        if value["entity_type"] not in li.ENTITY_TYPES:
            raise ValueError("Unsupported record type")
        out["entity_type"] = value["entity_type"]
    if "aliases" in value:
        out["aliases"] = clean_aliases(value["aliases"])
    if "fields" in value:
        fields, problem = li.clean_fields(value["fields"])
        if problem:
            raise ValueError(problem)
        out["fields"] = fields
    if "scope" in value:
        # None is a choice too: "a point on the map" over an imported scope.
        from .lore_scope import clean_scope
        out["scope"] = clean_scope(value["scope"])
    if "merged_into" in value:
        target = value["merged_into"]
        if not isinstance(target, dict) or set(target) != {"batch", "page", "title"} \
                or not re.fullmatch(r"lore-[a-f0-9]{32}", str(target["batch"])) \
                or not re.fullmatch(r"[1-9][0-9]{0,2}", str(target["page"])):
            raise ValueError("Invalid merged record")
        out["merged_into"] = target
        out["merge"] = value.get("merge") if isinstance(value.get("merge"), dict) else {}
    return out


def clean_aliases(value: Any) -> List[str]:
    if isinstance(value, str):
        value = value.split(";")
    if not isinstance(value, list):
        raise ValueError("Aliases are a list of names")
    out, seen = [], set()
    for alias in value:
        text = " ".join(str(alias or "").split())
        if not text or text.casefold() in seen:
            continue
        if len(text) > MAX_ALIAS or re.search(r"[\x00-\x1f\x7f]", text):
            raise ValueError(f"An alias is at most {MAX_ALIAS} characters of plain text")
        seen.add(text.casefold())
        out.append(text)
    if len(out) > MAX_ALIASES:
        raise ValueError(f"Use at most {MAX_ALIASES} aliases")
    return out


def state_at(folder, report) -> dict:
    """The saved record edits of a batch, checked against its report."""
    path = _path(folder)
    if path.is_symlink():
        raise ValueError("Record edits must not be a symbolic link")
    if not path.exists():
        return _empty()
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Record edits exceed their size limit")
    data = json.loads(path.read_text("utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or set(data) != {"version", "records", "undo", "redo"}:
        raise ValueError("Unsupported record edits")
    selected = set(report.get("selected") or [])
    for records in [data["records"], *data["undo"], *data["redo"]]:
        if not isinstance(records, dict) or not set(records) <= selected:
            raise ValueError("Record edits must belong to this import")
        for page_id, value in records.items():
            _clean_record(page_id, value)
    if len(data["undo"]) + len(data["redo"]) > 2 * HISTORY:
        raise ValueError("Invalid record edit history")
    return data


def apply_records(report: dict, records: Dict[str, dict]) -> dict:
    """The report with the author's record edits laid over its pages."""
    for page in report["pages"]:
        edit = records.get(page.get("id"))
        if not edit:
            continue
        page.setdefault("imported_as", {key: page.get(key) for key in ("entity_type", "aliases", "fields", "scope")})
        for key in ("entity_type", "aliases", "fields"):
            if key in edit:
                page[key] = copy.deepcopy(edit[key])
        if "scope" in edit:
            if edit["scope"]:
                page["scope"] = copy.deepcopy(edit["scope"])
            else:
                page.pop("scope", None)
        if edit.get("parent"):
            page["parent"] = edit["parent"]
        else:
            page.pop("parent", None)
        # Shared with the players (world/player_vault.py); never by the import.
        if edit.get("players"):
            page["players"] = True
        else:
            page.pop("players", None)
        if edit.get("merged_into"):
            # The record lives on in the one it was merged into; this page is a note.
            page["entity_type"] = "note"
            page["merged_into"] = dict(edit["merged_into"])
    return report


def overlay(folder, report: dict) -> dict:
    """Called by ``lore_import.report_at``: the report as the author has it now."""
    if not _path(folder).exists():
        return report
    return apply_records(report, state_at(folder, report)["records"])


def _write(folder, data: dict) -> None:
    size = len(li.encoded(data))
    if size > MAX_BYTES:
        raise ValueError("Record edits exceed their size limit")
    if not data["records"] and not data["undo"] and not data["redo"]:
        if _path(folder).exists():
            _path(folder).unlink()
        return
    atomic_write_json(str(_path(folder)), data)


# ---------------------------------------------------------------------------
# Relationships follow the record
# ---------------------------------------------------------------------------

def _batches(root) -> Dict[str, Any]:
    """Every batch folder, active and trashed, by id."""
    out = {}
    for row in li.list_batches(root)["batches"]:
        if row.get("error"):
            continue
        out[row["id"]] = li.batch_folder(root, row["id"], row["trash"])
    return out


def _link_dict(owner: str, source: str, target_batch: str, target: str, kind: str, details: dict,
               reports: Dict[str, dict], fallback: Optional[dict] = None) -> dict:
    from .lore_relationships import link_id
    foreign = target_batch if target_batch != owner else None
    link = {"id": link_id(source, target, kind, foreign), "source": source, "target": target, "type": kind}
    if foreign:
        report = reports.get(foreign)
        page = next((row for row in (report or {}).get("pages", []) if row.get("id") == target), None)
        link.update(target_batch=foreign,
                    target_name=str(page["title"]) if page else (fallback or {}).get("target_name", ""),
                    target_type=str(page.get("entity_type", "note")) if page else (fallback or {}).get("target_type", ""),
                    target_batch_title=str(report["files"][0]["name"]) if report
                    else (fallback or {}).get("target_batch_title", ""))
    link.update(details)
    return link


def _relinked(states: Dict[str, dict], moves: Dict[tuple, tuple], reports: Dict[str, dict]) -> Dict[str, List[dict]]:
    """Every batch's links with each moved record's ends moved, self links and repeats dropped."""
    from .lore_relationships import DETAILS
    out: Dict[str, List[dict]] = {batch: [] for batch in states}
    seen: Dict[str, set] = {batch: set() for batch in states}
    for owner, state in states.items():
        for link in state["links"]:
            source = moves.get((owner, link["source"]), (owner, link["source"]))
            target = moves.get((link.get("target_batch", owner), link["target"]),
                               (link.get("target_batch", owner), link["target"]))
            if source == target:
                continue
            new_owner = source[0]
            if new_owner not in out:
                continue
            details = {key: link[key] for key in DETAILS if key in link}
            moved = source != (owner, link["source"]) or target != (link.get("target_batch", owner), link["target"])
            row = (_link_dict(new_owner, source[1], target[0], target[1], link["type"], details, reports, link)
                   if moved else link)
            if row["id"] in seen[new_owner]:
                continue
            seen[new_owner].add(row["id"])
            out[new_owner].append(row)
    return out


def _validate(folder, report, state) -> None:
    """Raise when a relationship state would not read back, without writing it."""
    import tempfile
    from pathlib import Path
    from .lore_relationships import read_state
    with tempfile.TemporaryDirectory() as scratch:
        place = Path(scratch) / ".import"
        place.mkdir()
        (place / "relationships.json").write_text(json.dumps(state), encoding="utf-8")
        read_state(Path(scratch), report)


def _describe(link: dict, report: dict) -> str:
    from .lore_relationships import TYPES
    names = {page["id"]: page["title"] for page in report["pages"]}
    target = link.get("target_name") or names.get(link["target"], link["target"])
    return f"{names.get(link['source'], link['source'])} {TYPES[link['type']][0].lower()} {target}"


# ---------------------------------------------------------------------------
# Editing a record
# ---------------------------------------------------------------------------

def _base(folder) -> dict:
    return li.report_at(folder, records=False)


def _typed(report: dict, page_id: Any) -> dict:
    page = next((row for row in report["pages"] if row.get("id") == page_id), None)
    if page is None or page_id not in report.get("selected", []):
        raise ValueError("Choose a saved imported record")
    return page


def _commit_records(root, identifier, folder, data, records, *, history_step=True):
    """Save a batch's record edits after checking every relationship that touches them."""
    from .lore_relationships import read_state, external_endpoints
    base = _base(folder)
    report = apply_records(copy.deepcopy(base), records)
    path = folder / ".import" / "relationships.json"
    writes = {}
    if path.exists():
        state = json.loads(path.read_text("utf-8"))
        try:
            _validate(folder, report, state)
        except ValueError:
            # The current links, alone, decide: a stale undo step of the
            # relationship history cannot hold a record's new type hostage.
            problems = []
            from .lore_relationships import endpoints
            for link in state["links"]:
                try:
                    if "target_batch" in link:
                        external_endpoints(report, {"pages": [{"id": link["target"], "entity_type": link["target_type"]}],
                                                    "selected": [link["target"]]}, link["source"], link["target"], link["type"])
                    else:
                        endpoints(report, link["source"], link["target"], link["type"])
                except ValueError:
                    problems.append(_describe(link, report))
            if problems:
                raise ValueError("Remove these relationships first; they do not fit the new type: "
                                 + "; ".join(problems[:5]) + ("…" if len(problems) > 5 else ""))
            writes[identifier] = (folder, dict(state, undo=[], redo=[]))
    # Links from other batches name this batch's records by type too.
    for batch, other in _batches(root).items():
        if batch == identifier:
            continue
        other_path = other / ".import" / "relationships.json"
        if not other_path.exists():
            continue
        other_report = li.report_at(other)
        other_state = read_state(other, other_report)
        changed = False
        links = []
        for link in other_state["links"]:
            if link.get("target_batch") == identifier:
                page = next((row for row in report["pages"] if row["id"] == link["target"]), None)
                if page is not None and page.get("entity_type") != link.get("target_type"):
                    try:
                        external_endpoints(other_report, {"pages": [{"id": page["id"], "entity_type": page["entity_type"]}],
                                                          "selected": [page["id"]]}, link["source"], link["target"], link["type"])
                    except ValueError as error:
                        raise ValueError("A relationship in another import does not fit the new type: "
                                         + _describe(link, other_report)) from error
                    link = dict(link, target_type=page["entity_type"], target_name=page["title"])
                    changed = True
            links.append(link)
        if changed:
            writes[batch] = (other, dict(other_state, links=links))
    for _batch, (target_folder, state) in writes.items():
        atomic_write_json(str(target_folder / ".import" / "relationships.json"), state)
    data["records"] = records
    _write(folder, data)


def _check_revision(folder, expected):
    if li.revision(folder) != expected:
        raise li.Conflict("This lore batch changed. Reopen it before editing its records.")


_KEEP = object()


@synchronized
def edit_record(root, identifier, expected, *, page_id=None, entity_type=None, aliases=None, fields=None,
                scope=_KEEP, players=None, parent=_KEEP, operation="set"):
    """Change a record's category (type), aliases, custom fields, what it
    applies to or whether the players see it, or undo/redo the last change."""
    folder = li.batch_folder(root, identifier)
    _check_revision(folder, expected)
    base = _base(folder)
    data = state_at(folder, base)
    records = copy.deepcopy(data["records"])
    if operation == "set":
        page = _typed(base, page_id)
        current = apply_records(copy.deepcopy(base), records)
        now = next(row for row in current["pages"] if row["id"] == page_id)
        if now.get("merged_into"):
            raise ValueError("This record was merged into another; use Unmerge before editing it")
        edit = dict(records.get(page_id) or {})
        if entity_type is not None:
            if entity_type not in li.ENTITY_TYPES:
                raise ValueError("Choose a supported record type")
            edit["entity_type"] = entity_type
        if aliases is not None:
            edit["aliases"] = clean_aliases(aliases)
        if fields is not None:
            cleaned, problem = li.clean_fields(fields)
            if problem:
                raise ValueError(problem)
            # A page's tags are its front matter's, edited apart (Your lore
            # shows them as tags, never as fields), so a "tags" field the
            # import kept stays whatever the infobox sends.
            kept = {key: value for key, value in (now.get("fields") or {}).items()
                    if str(key).casefold() in ("tags", "tag") and key not in cleaned}
            edit["fields"] = {**cleaned, **kept}
        if scope is not _KEEP:
            from .lore_scope import checked_scope
            edit["scope"] = checked_scope(str(root), scope)
        if players is not None:
            if not isinstance(players, bool):
                raise ValueError("Choose whether the players see this page")
            if players:
                edit["players"] = True
            else:
                edit.pop("players", None)
        if parent is not _KEEP:
            from .lore_scope import clean_parent
            parent = clean_parent(parent)
            if parent == f"lore:{identifier}:{page_id}":
                raise ValueError("A page cannot sit under itself")
            if parent:
                edit["parent"] = parent
            else:
                edit.pop("parent", None)
        # A value set back to what the import wrote is no edit at all.
        for key in ("entity_type", "aliases", "fields"):
            imported = page.get(key) if key != "entity_type" else page.get("entity_type", "note")
            if key in edit and edit[key] == (imported if imported is not None else ([] if key == "aliases" else {})):
                edit.pop(key)
        if "scope" in edit and edit["scope"] == page.get("scope"):
            edit.pop("scope")
        if edit == (records.get(page_id) or {}):
            return li.read(root, identifier)
        if edit:
            records[page_id] = edit
        else:
            records.pop(page_id, None)
        data["undo"] = (data["undo"] + [data["records"]])[-HISTORY:]
        data["redo"] = []
    elif operation in ("undo", "redo"):
        if not data[operation]:
            raise ValueError("No record edit to " + operation)
        records = data[operation].pop()
        other = "redo" if operation == "undo" else "undo"
        data[other] = (data[other] + [data["records"]])[-HISTORY:]
        # A merge is undone by Unmerge, which puts relationships back too.
        if any(value.get("merged_into") for value in records.values()) != \
                any(value.get("merged_into") for value in data["records"].values()):
            raise ValueError("Use Unmerge to take back a merge")
    else:
        raise ValueError("Unknown record edit operation")
    _commit_records(root, identifier, folder, data, records)
    return li.read(root, identifier)


# ---------------------------------------------------------------------------
# Merging two records for the same thing
# ---------------------------------------------------------------------------

def _digest(value) -> str:
    return li.digest(li.encoded(value))


def _all_states(root, folders, reports):
    from .lore_relationships import read_state
    return {batch: read_state(folder, reports[batch]) for batch, folder in folders.items()}


@synchronized
def merge_record(root, identifier, expected, *, page_id=None, target_batch=None, target_page=None):
    """Merge one record into another record for the same thing, relationships and all."""
    target_batch = target_batch or identifier
    folders = _batches(root)
    if identifier not in folders or target_batch not in folders:
        raise ValueError("Choose two records in imported batches")
    folder, target_folder = folders[identifier], folders[target_batch]
    if "lore-trash" in str(folder) or "lore-trash" in str(target_folder):
        raise ValueError("Restore the batch before merging its records")
    _check_revision(folder, expected)
    reports = {batch: li.report_at(path) for batch, path in folders.items()}
    source = next((row for row in reports[identifier]["pages"] if row["id"] == page_id
                   and page_id in reports[identifier]["selected"]), None)
    target = next((row for row in reports[target_batch]["pages"] if row["id"] == target_page
                   and target_page in reports[target_batch]["selected"]), None)
    if not source or not target or source.get("entity_type", "note") == "note" or target.get("entity_type", "note") == "note":
        raise ValueError("Choose two saved typed records")
    if (identifier, page_id) == (target_batch, target_page):
        raise ValueError("A record cannot be merged into itself")
    if source["entity_type"] != target["entity_type"]:
        raise ValueError(f"{source['title']} is a {source['entity_type']} and {target['title']} a "
                         f"{target['entity_type']}; give them the same type before merging them")
    states = _all_states(root, folders, reports)

    # The record kept takes the other's names and the fields it lacks.
    source_data = state_at(folder, _base(folder))
    target_data = source_data if target_batch == identifier else state_at(target_folder, _base(target_folder))
    target_before = copy.deepcopy(target_data["records"].get(target_page))
    names = [*target.get("aliases", [])]
    for alias in [source["title"], *source.get("aliases", [])]:
        if alias.casefold() != target["title"].casefold() and alias.casefold() not in {n.casefold() for n in names}:
            names.append(alias)
    fields = dict(target.get("fields") or {})
    for key, value in (source.get("fields") or {}).items():
        if key not in fields:
            fields[key] = value
        elif fields[key] != value and len(fields) < li.MAX_FIELDS:
            fields.setdefault(f"{key} ({source['title']})"[:li.MAX_FIELD_NAME], value)
    target_edit = dict(target_data["records"].get(target_page) or {}, aliases=clean_aliases(names[:MAX_ALIASES]))
    if fields != (target.get("fields") or {}):
        target_edit["fields"] = li.clean_fields(fields)[0]

    # Every relationship that named the one merged away names the one kept.
    after_reports = copy.deepcopy(reports)
    apply_records(after_reports[target_batch], {target_page: target_edit})
    apply_records(after_reports[identifier], {page_id: {"merged_into": {"batch": target_batch, "page": target_page,
                                                                         "title": target["title"]}}})
    relinked = _relinked(states, {(identifier, page_id): (target_batch, target_page)}, after_reports)
    changed = {batch: links for batch, links in relinked.items() if links != states[batch]["links"]}
    new_states = {}
    for batch, links in changed.items():
        state = dict(states[batch], links=links, undo=[], redo=[])
        if any("target_batch" in link for link in links):
            state["version"] = 2
        _validate(folders[batch], after_reports[batch], state)
        new_states[batch] = state

    merge = {"relationships": {batch: states[batch]["links"] for batch in changed},
             "after": {batch: _digest(links) for batch, links in changed.items()},
             "target_before": target_before, "target_after": target_edit,
             "entity_type": source["entity_type"]}
    source_edit = dict(source_data["records"].get(page_id) or {},
                       merged_into={"batch": target_batch, "page": target_page, "title": target["title"]},
                       merge=merge)
    # Written together: the records first, then the links that now read them.
    target_data["records"] = {**target_data["records"], target_page: target_edit}
    if target_batch == identifier:
        target_data["records"][page_id] = source_edit
        _write(folder, target_data)
    else:
        _write(target_folder, target_data)
        source_data["records"] = {**source_data["records"], page_id: source_edit}
        _write(folder, source_data)
    for batch, state in new_states.items():
        atomic_write_json(str(folders[batch] / ".import" / "relationships.json"), state)
    return li.read(root, identifier)


@synchronized
def unmerge_record(root, identifier, expected, *, page_id=None):
    """Take a merge back: the record, the kept record's names, and every relationship."""
    folders = _batches(root)
    folder = folders.get(identifier)
    if folder is None:
        raise ValueError("Choose an imported batch")
    _check_revision(folder, expected)
    data = state_at(folder, _base(folder))
    edit = data["records"].get(page_id) or {}
    target = edit.get("merged_into")
    merge = edit.get("merge") or {}
    if not target:
        raise ValueError("This record was not merged")
    target_batch, target_page = target["batch"], target["page"]
    reports = {batch: li.report_at(path) for batch, path in folders.items()}
    states = _all_states(root, folders, reports)
    stale = [batch for batch, digest in (merge.get("after") or {}).items()
             if batch not in states or _digest(states[batch]["links"]) != digest]
    target_folder = folders.get(target_batch)
    target_data = data if target_batch == identifier else (
        state_at(target_folder, _base(target_folder)) if target_folder else None)
    if target_data is None or target_data["records"].get(target_page) != merge.get("target_after"):
        stale.append("the kept record")
    if stale:
        raise li.Conflict("Relationships or the kept record changed since the merge, so it cannot be taken "
                          "back without losing that. Undo those changes first.")
    source_edit = {key: value for key, value in edit.items() if key not in ("merged_into", "merge")}
    records = {**data["records"]}
    if source_edit:
        records[page_id] = source_edit
    else:
        records.pop(page_id)
    if target_batch == identifier:
        if merge.get("target_before"):
            records[target_page] = merge["target_before"]
        else:
            records.pop(target_page, None)
        data["records"] = records
        _write(folder, data)
    else:
        target_records = {**target_data["records"]}
        if merge.get("target_before"):
            target_records[target_page] = merge["target_before"]
        else:
            target_records.pop(target_page, None)
        target_data["records"] = target_records
        _write(target_folder, target_data)
        data["records"] = records
        _write(folder, data)
    for batch, links in (merge.get("relationships") or {}).items():
        state = dict(states[batch], links=links, undo=[], redo=[])
        atomic_write_json(str(folders[batch] / ".import" / "relationships.json"), state)
    return li.read(root, identifier)


def duplicates(root, identifier, page_id) -> List[dict]:
    """Records in any active batch that may be the same thing: same type, a shared name."""
    folders = {batch: path for batch, path in _batches(root).items() if "lore-trash" not in str(path)}
    source_report = li.report_at(folders[identifier]) if identifier in folders else None
    source = next((row for row in (source_report or {}).get("pages", []) if row.get("id") == page_id), None)
    if not source or source.get("entity_type", "note") == "note":
        raise ValueError("Choose a saved typed record")
    names = {name.casefold() for name in [source["title"], *source.get("aliases", [])]}

    def meets(theirs):
        # The same name, or one name inside the other as whole words
        # ("Ada" and "Ada Voss"): a duplicate is often a fuller name.
        if names & theirs:
            return True
        return any(len(short) >= 3 and re.search(rf"(?<!\w){re.escape(short)}(?!\w)", long)
                   for a, b in ((names, theirs), (theirs, names)) for short in a for long in b if short != long)
    rows = []
    for batch, path in folders.items():
        report = li.report_at(path)
        for page in report["pages"]:
            if page["id"] not in report["selected"] or page.get("entity_type", "note") == "note" \
                    or (batch, page["id"]) == (identifier, page_id):
                continue
            theirs = {name.casefold() for name in [page["title"], *page.get("aliases", [])]}
            rows.append({"batch": batch, "batch_title": report["files"][0]["name"], "page": page["id"],
                         "title": page["title"], "entity_type": page["entity_type"],
                         "same_name": meets(theirs),
                         "same_type": page["entity_type"] == source["entity_type"]})
    rows.sort(key=lambda row: (not row["same_name"], not row["same_type"], row["title"].casefold()))
    return rows[:60]
