"""Critical public-control contracts exercised by the browser smoke layer."""

from __future__ import annotations

from dataclasses import dataclass


ACTION_CLASSES = frozenset({
    "navigation", "view_state", "safe_compute", "persistence",
    "presentation", "export", "destructive",
})


@dataclass(frozen=True)
class ControlContract:
    selector: str
    surface: str
    accessible_name: str
    action_class: str
    prerequisite: str
    effect: str
    persistence: str
    destructive: bool = False


# This first manifest covers the controls on the journeys CartoVox treats as its
# release smoke test.  It is intentionally data, rather than assertions buried
# in a test, so adding a public journey requires declaring its semantics first.
CRITICAL_CONTROLS = (
    ControlContract(
        '.workspace-btn[data-workspace="home"]', "library", "Library",
        "navigation", "none", "opens saved and recoverable projects",
        "none"),
    ControlContract(
        '#archive-grid [aria-label="Open Meridian Test World"]', "library",
        "Open Meridian Test World", "navigation", "committed world",
        "opens the fixture as the active world", "active world id"),
    ControlContract(
        '#world-task-rail button[data-world-task="maps"]', "map", "Map layers", "view_state",
        "active world", "shows or hides generated map choices",
        "per-panel layout"),
    ControlContract(
        "#btn-focus-map", "map", "Focus map", "view_state",
        "active world", "temporarily hides panels and restores their state",
        "session only"),
    ControlContract(
        "#btn-open-voxels", "map", "3D terrain", "presentation",
        "committed world with saved terrain", "opens interactive voxel terrain",
        "session only"),
    ControlContract(
        "#btn-zoom-out", "map", "Zoom out", "view_state", "active map",
        "reduces map scale", "session only"),
    ControlContract(
        "#btn-zoom-reset", "map", "Actual size", "view_state", "active map",
        "resets map scale and pan", "session only"),
    ControlContract(
        "#btn-zoom-in", "map", "Zoom in", "view_state", "active map",
        "increases map scale", "session only"),
    ControlContract(
        '#map-viewport > .map-hud .map-fullscreen-toggle', "map",
        "fullscreen", "presentation", "active map",
        "enters or exits a focused map surface", "session only"),
    ControlContract(
        "#travel-solve", "travel", "Calculate journey", "safe_compute",
        "two places and a supported mode", "calculates a route analysis",
        "none"),
    ControlContract(
        "#campaign-save", "campaign", "Save campaign profile", "persistence",
        "active campaign", "saves the player-safe campaign profile",
        "campaigns.json"),
    ControlContract(
        "#campaign-present", "campaign", "Present player view", "presentation",
        "at least one player-visible map", "hides author-only material",
        "local presentation state"),
    ControlContract(
        "#campaign-handout", "campaign", "Download player handout", "export",
        "at least one player-visible map", "downloads an offline page with only what players see",
        "none"),
    ControlContract(
        "#campaign-vault", "campaign", "Download player vault", "export",
        "an active campaign", "downloads an Obsidian vault with only what players may know",
        "none"),
    ControlContract(
        "#chronicle-save-era", "chronicle-edit", "Save era", "persistence",
        "active historical era", "saves authored era metadata",
        "historical_map.json"),
    ControlContract(
        '.tab-btn[data-tab="dossier"]', "codex", "Compendium", "navigation",
        "active world", "opens the world writing workspace", "none"),
)
