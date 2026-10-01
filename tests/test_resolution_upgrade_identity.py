"""A renamed place keeps its name on the same ground after a resolution upgrade.

The upgrade rebuilds the saved recipe on a finer grid. It used to reuse the
seam shift as a bare column count, turning the finer world by half of it, and
to rebuild without name continuity, so every name the author gave landed on
whatever now held its number -- in measured Sketch-to-Quick upgrades, none of
37 renamed settlements stayed on its place. This builds a small world, renames
its capitals and some towns, rebuilds it on a grid twice as fine the way the
upgrade does, and asks where each name went.
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import shutil

import pytest

from world.config import CONFIG


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _km(a, b, radius):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))


@pytest.fixture(scope="module")
def upgraded(tmp_path_factory):
    root = tmp_path_factory.mktemp("upgrade-identity")
    previous_env = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from studio_routes.world_mutations import lock_names
        from world.override import resimulate_with_overrides
        from world.resolution_upgrade import _stamp_source_grid
        source = root / "source"
        build_world(dataclasses.replace(
            CONFIG, seed=11, width=96, height=48, out_dir=str(source), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        # A rebuild in place first, so the source is a world as the app saves one.
        resimulate_with_overrides("source", 11, "balanced", {}, output_dir=str(source),
                                  register=False, name_continuity=True)
        sites = _read(source / "name_sites.json")["sites"]["cities"]
        capitals = sorted(key for key in sites if key.startswith("C"))
        towns = sorted((key for key in sites if key.startswith("t")), key=lambda key: int(key[1:]))[::4]
        renamed = {key: f"Zzq {key}" for key in capitals + towns}
        lock_names(str(source), [{"entity_id": f"cities:{key}", "selected": name}
                                 for key, name in renamed.items()])
        source_cfg = _read(source / "world_config.json")

        target = root / "target"
        shutil.copytree(source, target)
        config = _read(target / "world_config.json")
        config.update(width=config["width"] * 2, height=config["height"] * 2)
        (target / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
        _stamp_source_grid(str(target), {"width": source_cfg["width"], "height": source_cfg["height"]})
        resimulate_with_overrides("target", 11, "balanced", {}, output_dir=str(target),
                                  register=False, name_continuity=True)
        yield {"source": source, "target": target, "renamed": renamed, "before": sites,
               "source_cfg": source_cfg, "target_cfg": _read(target / "world_config.json")}
    finally:
        if previous_env is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous_env


def test_the_finer_world_keeps_the_frame(upgraded):
    old = _read(upgraded["source"] / "world_summary.json")["frame"]
    new = _read(upgraded["target"] / "world_summary.json")["frame"]
    assert upgraded["target_cfg"]["width"] == 2 * upgraded["source_cfg"]["width"]
    assert new["grid_width"] == upgraded["target_cfg"]["width"]
    assert (old["seam_shift_cells"] * 360.0 / upgraded["source_cfg"]["width"]
            == new["seam_shift_cells"] * 360.0 / upgraded["target_cfg"]["width"])


def test_every_renamed_place_is_on_its_ground_or_waiting_for_review(upgraded):
    target = upgraded["target"]
    radius = float(upgraded["source_cfg"].get("radius_km") or 6371.0)
    reach = 2 * math.pi * radius / upgraded["source_cfg"]["height"]
    names = _read(target / "world_summary.json")["names"]["cities"]
    after = _read(target / "name_sites.json")["sites"]["cities"]
    reconciliation = target / "world_name_reconciliation.json"
    released = {row.get("name") for row in
                (_read(reconciliation).get("released_names") if reconciliation.is_file() else [])}
    carried, plainly_there = 0, 0
    for old_id, name in upgraded["renamed"].items():
        # A place with a settlement of its own standing almost exactly where
        # it stood must keep its name. (On a grid this small most of the
        # settlement layer is placed afresh, so many places have none.)
        same_kind = [point for new_id, point in after.items()
                     if new_id.startswith("C") == old_id.startswith("C")]
        if min(_km(upgraded["before"][old_id], point, radius) for point in same_kind) <= reach / 4:
            plainly_there += 1
        holders = [new_id for new_id, value in names.items() if value == name]
        assert len(holders) <= 1, (name, holders)
        if not holders:
            assert name in released, f"{name} was neither carried nor released for review"
            continue
        new_id = holders[0]
        carried += 1
        moved = _km(upgraded["before"][old_id], after[new_id], radius)
        assert moved <= reach + 1e-6, f"{name} landed {moved:.0f} km from its place"
        # A capital's name never passes to a town that happens to stand nearby.
        assert new_id.startswith("C") == old_id.startswith("C"), (old_id, new_id)
    assert carried >= max(1, plainly_there), (carried, plainly_there)
