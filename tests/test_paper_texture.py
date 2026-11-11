"""Render Studio's paper textures: procedural, tile-true and sized to the sheet."""
from __future__ import annotations

import numpy as np
import pytest

from world import paper_texture, render_studio as rs
from test_render_studio import world  # shared small saved-world fixture


@pytest.mark.parametrize("design", paper_texture.DESIGNS)
def test_a_tiled_sheet_draws_the_same_paper_as_a_whole_one(world, design):
    """Each pixel's paper is worked out on its own, so a 16K sheet tiled at
    2,048 pixels has no join in its parchment."""
    plan = rs.plan(world, resolution=512, layers=["paper"],
                   appearance={"layer_styles": {"paper": {"design": design}}})
    whole = rs.render_tile(rs.Source(world), plan, "paper",
                           {"x": 0, "y": 0, "width": 512, "height": 256})
    for x, y in ((0, 0), (128, 0), (256, 128), (384, 128)):
        part = rs.render_tile(rs.Source(world), plan, "paper",
                              {"x": x, "y": y, "width": 128, "height": 128})
        assert np.array_equal(part, whole[y:y + 128, x:x + 128])
    assert whole[..., 3].min() == 255
    assert whole[..., :3].std() > 1, "the paper is not a flat colour"


def test_the_stain_colour_tints_the_paper_rather_than_flooding_it(world):
    plan = rs.plan(world, resolution=512, layers=["paper"],
                   appearance={"layer_styles": {"paper": {"color": "#204080"}}})
    pixels = rs.render_tile(rs.Source(world), plan, "paper",
                            {"x": 0, "y": 0, "width": 512, "height": 256})
    # Light paper stays light; only the stains lean towards the chosen ink.
    assert pixels[..., :3].mean() > 180
    assert pixels[..., 2].mean() > pixels[..., 0].mean()


def test_the_paper_multiplies_by_default_and_the_antique_recipe_uses_it(world, tmp_path):
    manifest = rs.render(world, str(tmp_path / "paper"), plan=rs.plan(
        world, resolution=256, layers=["ocean", "paper"]))
    assert manifest["layers"][1]["blend"] == "multiply"
    from world import cartography
    antique = next(recipe for recipe in cartography.RECIPES if recipe["id"] == "antique")
    assert "paper" in antique["layers"]


def test_an_unknown_paper_is_refused(world):
    with pytest.raises(ValueError, match="paper texture"):
        rs.plan(world, resolution=512, layers=["paper"],
                appearance={"layer_styles": {"paper": {"design": "papyrus"}}})
