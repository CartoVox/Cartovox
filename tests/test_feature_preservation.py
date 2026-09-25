"""The v0.7.6 public surface may grow, but cannot silently shrink."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.build_feature_surface import (BASELINE_PATH,
                                           RETIRED_SINCE_BASELINE,
                                           SURFACE_SCHEMA_VERSION,
                                           build_feature_surface)


ROOT = Path(__file__).resolve().parents[1]


def _identities(rows, key="id"):
    return {row[key] for row in rows}


#: Surface identities that were deliberately renamed since the baseline
#: release. A rename is recorded here, old to new, and the new identity
#: must exist; anything else that goes missing is still a regression.
RENAMED = {
    # v0.9.2 live sculpting: the Sculptor paints its terrain in the browser as
    # the brush moves. "Carve strait" and "Deep water" were single round
    # brushes; painting sea through the land (or lowering only the sea
    # floor) is what they were for, so the painted brushes inherit them.
    "data:button:data-tool=valley": "data:button:data-tool=paint-sea",
    "data:button:data-tool=ocean": "data:button:data-tool=lower",
    # The server-rendered preview pair became the live view switch: the
    # change over the map, the terrain itself, or the map alone (which is
    # what unticking "Show footprints and terrain preview" gave).
    "id:sculpt-preview-current": "id:sculpt-view-change",
    "id:sculpt-preview-result": "id:sculpt-view-terrain",
    "id:sculpt-preview-toggle": "id:sculpt-view-off",
    # v0.8.0: the panel now also holds the author's tongues, and the empty
    # count tells first-time authors this is where their empires go.
    "label:summary:Nations and cultures none described":
        "label:summary:Nations, cultures and tongues none yet — describe your empires here",
    # v0.8.0: the Library's Generate card also answers the route's first
    # question, so it is not asked again on arrival.
    "data:button:data-open-tab=explorer|occurrence:3":
        "data:button:data-create-choice=generate;data-open-tab=explorer",
    # v0.8.4: a third simulation tier arrived below Quick, and a checkbox
    # cannot hold three answers. The Quick switch became a radio group and
    # the settings mirror became a select; the choice itself is unchanged
    # and still reachable from both places.
    "id:header-quick": "id:header-tier-quick",
    "name:input:gen-quick": "name:select:gen-tier",
    # v0.8.4: beta support is the Discord server and nothing else. The manual's
    # bug link keeps its job and changes its destination; GitHub Issues is no
    # longer read, so pointing testers at it was pointing them at silence.
    "label:a:Report a bug or suggest a feature on GitHub":
        "label:a:the CartoVox Discord",
    # v0.8.5: a realm's ceiling was a number of travel-cost units, which is a
    # different distance on every grid and was about a hundred thousand
    # kilometres on the default one -- so it never bound, and a dozen floods
    # divided the planet into continent-sized empires. The same control now
    # states how far a capital's writ runs, in kilometres.
    "realm_max_cost": "realm_reach_km",
    # v0.8.5: the Create sheet's route bar carried a link that jumped to the
    # settings sheet to reveal the existing-map door. The door itself lives
    # on the Create sheet now, one Import/Draw segment away, so the link that
    # pointed at it is the door.
    "data:button:data-capability-task=import_map": "id:terrain-heightfield-file",
    # v0.8.5: the Updates row no longer polls a release feed. Its one action
    # keeps the same job -- find out whether a newer build exists -- and
    # changes where it looks, from a dead GitHub repository to the Discord
    # server that now announces and distributes every build.
    "id:btn-desktop-check-update": "id:btn-desktop-updates-discord",
}


#: Identities deliberately retired rather than replaced, each with its recorded
#: reason. The list lives beside the surface builder so the release gate's
#: counts and this guard cannot disagree about what left on purpose.
RETIRED = {identity for group in RETIRED_SINCE_BASELINE.values()
           for identity in group}


def _assert_preserved(label, baseline, current):
    current = set(current)
    missing = sorted(identity for identity in set(baseline) - current - RETIRED
                     if RENAMED.get(identity) not in current)
    assert not missing, f"{label} disappeared from the public surface: {missing}"


def _baseline():
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def test_feature_surface_builder_is_deterministic():
    assert build_feature_surface() == build_feature_surface()


def test_baseline_fixture_is_self_describing():
    baseline = _baseline()
    assert baseline["schema_version"] == SURFACE_SCHEMA_VERSION
    assert baseline["contract"] == "atlas-feature-surface"
    assert baseline["baseline_release"] == "v0.7.6"
    assert baseline["baseline_commit"].startswith("6ebab8e")
    assert baseline["summary"] == {
        "api_routes": len(baseline["api_routes"]),
        "cli_flags": len(baseline["cli_flags"]),
        "config_fields": len(baseline["config"]["fields"]),
        "contextual_tabs": len(baseline["html"]["contextual_tabs"]),
        "controls": len(baseline["html"]["controls"]),
        "desktop_bridge_methods": len(baseline["desktop_bridge_methods"]),
        "map_static_views": len(baseline["maps"]["static_views"]),
        "storage_keys": len(baseline["storage_keys"]),
        "workflow_paths": len(baseline["workflows"]["paths"]),
        "workflow_purposes": len(baseline["workflows"]["purposes"]),
    }


def test_workspaces_workflows_and_controls_are_additive():
    baseline, current = _baseline(), build_feature_surface()
    for key in ("html_tabs", "primary_workspaces", "contextual_tabs"):
        _assert_preserved(
            f"HTML {key}", baseline["html"][key], current["html"][key])
    _assert_preserved(
        "source-defined controls",
        _identities(baseline["html"]["controls"], "identity"),
        _identities(current["html"]["controls"], "identity"),
    )
    _assert_preserved(
        "workflow tabs", baseline["workflows"]["tabs"],
        current["workflows"]["tabs"])
    for key in ("paths", "purposes", "capability_tour", "map_view_routes",
                "runtime_map_families"):
        _assert_preserved(
            f"workflow {key}",
            _identities(baseline["workflows"][key]),
            _identities(current["workflows"][key]),
        )
    assert all(row["map_policy"] == "complete_catalog"
               for row in current["workflows"]["purposes"])


def test_existing_exposed_settings_cannot_be_hidden():
    baseline, current = _baseline(), build_feature_surface()
    current_fields = {row["name"]: row for row in current["config"]["fields"]}
    # Explicitly retired in schema 14: numerical solver controls, not planet
    # properties. In schema 20: the hydrology model version (one model before
    # 1.0) and five controls only the retired pre-graph lake and salt-pan
    # solver read. Other historical fields must still be preserved.
    retired_solver_fields = {"current_relaxation", "wind_drift_gain",
                             "hydrology_model_version", "lake_shore_depth_m",
                             "lake_min_drainage_km2", "saltpan_min_depth_m",
                             "saltpan_min_drainage_km2",
                             "saltpan_evaporative_threshold"}
    assert retired_solver_fields.isdisjoint(current_fields)
    _assert_preserved(
        "PlanetConfig fields",
        _identities(baseline["config"]["fields"], "name") - retired_solver_fields,
        current_fields,
    )
    # A renamed control is the same control: look it up under the name it
    # carries now, or the rename reads here as the field vanishing.
    hidden = sorted(
        row["name"] for row in baseline["config"]["fields"]
        if row["name"] not in retired_solver_fields and row["exposed"]
        and not current_fields[RENAMED.get(row["name"], row["name"])]["exposed"]
    )
    assert not hidden, f"existing Studio settings became unreachable: {hidden}"
    _assert_preserved(
        "settings groups",
        _identities(baseline["config"]["groups"]),
        _identities(current["config"]["groups"]),
    )


def test_existing_maps_styles_and_runtime_families_remain_catalogued():
    baseline, current = _baseline(), build_feature_surface()
    for key in ("groups", "static_views", "styles"):
        _assert_preserved(
            f"map {key}", _identities(baseline["maps"][key]),
            _identities(current["maps"][key]))
    _assert_preserved(
        "runtime map families", baseline["maps"]["runtime_families"],
        current["maps"]["runtime_families"])
    _assert_preserved(
        "canonical atlas files", baseline["maps"]["canonical_atlas_files"],
        current["maps"]["canonical_atlas_files"])


def test_routes_storage_bridge_cli_and_persistence_contracts_are_preserved():
    baseline, current = _baseline(), build_feature_surface()
    for label, before, after in (
        ("API routes", _identities(baseline["api_routes"], "identity"),
         _identities(current["api_routes"], "identity")),
        ("storage keys", baseline["storage_keys"], current["storage_keys"]),
        ("desktop bridge methods", baseline["desktop_bridge_methods"],
         current["desktop_bridge_methods"]),
        ("CLI flags", _identities(baseline["cli_flags"], "identity"),
         _identities(current["cli_flags"], "identity")),
        ("authoritative files", baseline["persistence"]["authoritative_files"],
         current["persistence"]["authoritative_files"]),
        ("scientific metadata", baseline["persistence"]["scientific_metadata_files"],
         current["persistence"]["scientific_metadata_files"]),
        ("canonical files", baseline["persistence"]["canonical_files"],
         current["persistence"]["canonical_files"]),
        ("export routes", baseline["persistence"]["export_routes"],
         current["persistence"]["export_routes"]),
        ("schema constants",
         _identities(baseline["persistence"]["schema_constants"], "identity"),
         _identities(current["persistence"]["schema_constants"], "identity")),
    ):
        _assert_preserved(label, before, after)


def test_every_retirement_is_recorded_against_a_baseline_identity_and_a_reason():
    """The retirement list must not become somewhere regressions go to hide.

    An entry only earns its place if the identity really was in the baseline,
    really is gone now, and says why. A stale entry would silently excuse a
    future removal that happens to reuse the name.
    """
    baseline, current = _baseline(), build_feature_surface()
    known = {
        "controls": (_identities(baseline["html"]["controls"], "identity"),
                     _identities(current["html"]["controls"], "identity")),
        "storage_keys": (set(baseline["storage_keys"]),
                         set(current["storage_keys"])),
        "desktop_bridge_methods": (set(baseline["desktop_bridge_methods"]),
                                   set(current["desktop_bridge_methods"])),
    }
    assert set(RETIRED_SINCE_BASELINE) <= set(known)
    for collection, retirements in RETIRED_SINCE_BASELINE.items():
        before, after = known[collection]
        for identity, reason in retirements.items():
            assert identity in before, (
                f"{identity} was never in the {collection} baseline")
            assert identity not in after, (
                f"{identity} is recorded as retired but is still exposed")
            assert reason.strip(), f"{identity} was retired without a reason"


def test_every_manifest_identity_is_unique():
    current = build_feature_surface()
    collections = (
        ("controls", current["html"]["controls"], "identity"),
        ("routes", current["api_routes"], "identity"),
        ("config fields", current["config"]["fields"], "name"),
        ("maps", current["maps"]["static_views"], "id"),
        ("CLI flags", current["cli_flags"], "identity"),
        ("schema constants", current["persistence"]["schema_constants"],
         "identity"),
    )
    for label, rows, key in collections:
        values = [row[key] for row in rows]
        assert len(values) == len(set(values)), f"duplicate {label} identities"
