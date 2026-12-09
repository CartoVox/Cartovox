"""Library JavaScript policy: raw source and runtime decoded bytes are distinct.

The source inventory counts each src tag (conservatively including duplicates),
not compression, inline code, dynamic requests, or native packaged bytes.
"""
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

#: Raised from 2,200,000 for 1.0.2 (25 Nov 2026): the World map's central
#: meridian lives in map-projection.js, which the Library already loads, and
#: the update card's decision in first-run-tour.js; together about 5 KB that
#: cannot load later without patching the projection after first paint. New
#: features still load with their workspace.
#: Raised to 2,280,000 later the same round (26 Nov): the workspace focus
#: orders the tabs before first paint, and the Create start list and the
#: workspace loader's one retry are read by the shell itself; together about
#: 6 KB. The focus switch and the start cards load after the Library paints.
#: Raised to 2,340,000 for 1.1.4 (6 Dec): Tools shown and Customise apply
#: before first paint, so the surface registry and its customise model are
#: read by the shell (about 26 KB); the title screen lists profiles
#: (workspace-profiles.js, about 17 KB); and Settings › Performance gained
#: its build, undo and system-profile scripts (about 17 KB).
#: Back to 2,280,000 for 1.1.5 (7 Dec, RD7): App settings' own scripts are
#: the `settings` workspace group, asked for with the dialog's markup the
#: first time it opens -- the dialog's behaviour (app-settings-surface.js,
#: split from the preferences, about 55 KB), system-profile, memory-allowance
#: and build-resources (about 22 KB) -- and the release notes (about 6 KB)
#: load with Settings or the update card. What first paint reads stays: the
#: preferences, the surface registry and customise model, the title screen's
#: profile list and undo-depth, which the editors read.
#: 1.1.6 keeps 2,280,000: the Dymaxion editor, the shared map annotations and
#: Measure's controller and store load with the World workspace (annotations
#: also with the Chronicle), none of them read before a map opens.
#: 9 Dec (RD39): the hover-tip engine (ui-hints.js, grown by the control
#: explanations) reads the page only when someone hovers or focuses, so it is
#: now the `hints` group, fetched in the idle moment after first paint with
#: the focus switch; the budget itself is unchanged.
LIBRARY_SCRIPT_BUDGET_BYTES = 2_280_000
WORKSPACE_SCRIPT_TYPE = "application/x-cartovox-workspace"
EXECUTABLE_SCRIPT_TYPES = frozenset(("", "module", "text/javascript", "application/javascript"))


@dataclass(frozen=True)
class ScriptAsset:
    src: str
    deferred_workspace: bool
    raw_bytes: int


class _Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        attributes = dict(attrs)
        if "src" not in attributes:
            return
        if len(attributes) != len(attrs):
            raise ValueError("Duplicate script attributes make loading ambiguous")
        source = attributes["src"]
        loading_type = attributes.get("type") or ""
        if loading_type not in EXECUTABLE_SCRIPT_TYPES and loading_type != WORKSPACE_SCRIPT_TYPE:
            raise ValueError(f"Unknown src script loading type {loading_type!r}: {source}")
        self.scripts.append((source, loading_type == WORKSPACE_SCRIPT_TYPE))


def source_inventory(index: Path, asset_root: Path | None = None) -> tuple[ScriptAsset, ...]:
    index = Path(index)
    root = (Path(asset_root) if asset_root else index.parent).resolve()
    parser = _Scripts()
    parser.feed(index.read_text(encoding="utf-8"))
    parser.close()
    rows = []
    for src, deferred in parser.scripts:
        if not src:
            raise ValueError("Empty script src")
        parsed = urlsplit(src)
        if parsed.scheme or parsed.netloc:
            raise ValueError(f"Nonlocal script cannot be measured from source: {src}")
        path = (root / unquote(parsed.path).lstrip("/")).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Script escapes asset root: {src}")
        if not path.is_file():
            raise ValueError(f"Missing script asset: {src}")
        rows.append(ScriptAsset(src, deferred, path.stat().st_size))
    return tuple(rows)


def eager_source_bytes(inventory: tuple[ScriptAsset, ...]) -> int:
    return sum(row.raw_bytes for row in inventory if not row.deferred_workspace)


def assert_library_budget(byte_count: int, measurement: str) -> None:
    if byte_count < 0 or byte_count >= LIBRARY_SCRIPT_BUDGET_BYTES:
        raise AssertionError(f"Library {measurement} JavaScript bytes {byte_count:,} must be below "
                             f"{LIBRARY_SCRIPT_BUDGET_BYTES:,}")
