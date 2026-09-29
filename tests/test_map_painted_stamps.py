"""The painted stamp set (C-34): reproducible per seed, following the map look,
inside the drawn stamps' reach so tiles agree, and reachable from the
Illustrated recipe, the painting brushes, the settlements layer and the
artwork library. The drawn style is untouched by all of it."""
import hashlib

import numpy as np
import pytest
from PIL import Image

from world import artwork_library as lib
from world import cartography as cart
from world import map_illustration as ill
from world import map_painted_stamps as mps
from world import map_painting as painting
from world import render_studio as rs
from test_render_studio import world  # shared small saved-world fixture
from test_map_illustration import _tile_pixels


def _digest(sprite):
    image, ax, ay = sprite
    return hashlib.sha256(image.tobytes() + bytes(f"{image.size}{ax},{ay}", "ascii")).hexdigest()


def _every_subject(art, size=64):
    yield "mountain", art.mountain(2, size, 2, False)
    yield "hill", art.hill(1, size, False)
    yield "volcano", art.volcano(3, size, False)
    yield "dune", art.dune(4, size, False)
    for kind, name in enumerate(mps.TREE_KINDS):
        yield name, art.tree(kind, 5, size // 2, False)
    for kind in mps.PLACE_KINDS:
        yield kind, art.place(kind, 0, size, False)


def test_each_painted_stamp_is_reproducible_from_its_seed():
    first = {name: _digest(sprite) for name, sprite in _every_subject(mps.PaintedStamps(7))}
    again = {name: _digest(sprite) for name, sprite in _every_subject(mps.PaintedStamps(7))}
    other = {name: _digest(sprite) for name, sprite in _every_subject(mps.PaintedStamps(8))}
    assert first == again
    # Another seed paints every subject differently.
    assert all(first[name] != other[name] for name in first)


def test_variants_differ_and_mirrors_share_one_painting():
    art = mps.PaintedStamps(3)
    shapes = {_digest(art.mountain(v, 80, 1, False)) for v in range(mps.VARIANTS)}
    assert len(shapes) == mps.VARIANTS
    trees = {_digest(art.tree(1, v, 40, False)) for v in range(mps.VARIANTS)}
    assert len(trees) == mps.VARIANTS
    image, ax, ay = art.tree(1, 2, 40, False)
    flipped, fx, fy = art.tree(1, 2, 40, True)
    assert np.array_equal(np.asarray(flipped), np.asarray(image)[:, ::-1]) and fx == image.width - 1 - ax and fy == ay


def test_sizes_are_painted_once_per_octave_and_keep_their_proportions():
    art = mps.PaintedStamps(5)
    for width in (20, 33, 70, 130, 260):
        image, ax, ay = art.mountain(0, width, 0, False)
        snapped = mps._snap(width)
        assert abs(image.width - snapped * 1.24) <= 2 and abs(ax - snapped * 0.62) <= 2
    # Five sizes, at most one painting per octave.
    assert len(art.masters) <= 5


@pytest.mark.parametrize("look", ["dusk", "parchment", "blueprint"])
def test_painted_stamps_follow_the_map_look(look):
    plan = {"map_style": look, "appearance": {}}
    colours = mps.painted_colours(plan)
    moved = ill.look_colours(plan)
    move = ill.look_mover(plan)
    # The Illustrated artwork's colours exactly as the drawn stamps get them,
    # and the painted set's own carried by the same move.
    assert colours["rock_lit"] == moved["rock_lit"] and colours["trees"] == moved["trees"]
    for name, native in mps._NATIVE.items():
        assert colours[name] == move(native, "land")
    native = mps.PaintedStamps(11)
    looked = mps.PaintedStamps(11, colours)
    for (name, a), (_, b) in zip(_every_subject(native), _every_subject(looked)):
        pa, pb = np.asarray(a[0]).astype(int), np.asarray(b[0]).astype(int)
        assert np.array_equal(pa[..., 3], pb[..., 3]), name   # the same picture...
        assert np.abs(pa[..., :3] - pb[..., :3]).mean() > 1, name  # ...in the look's colours
    # Under the Illustrated look itself nothing moves.
    assert mps.painted_colours({"map_style": "illustrated", "appearance": {}})["roof"] == mps._NATIVE["roof"]


def test_painted_sprites_stay_inside_the_layers_reach():
    """``_draw_placed`` visits a stamp from every tile within its reach; a
    sprite reaching further would be cut at a tile edge."""
    art = mps.PaintedStamps(2)
    for size in (12, 40, 90):
        for kind in range(len(mps.TREE_KINDS)):
            image, ax, ay = art.tree(kind, 1, size, False)
            reach = size * 1.6 + 2
            assert max(ax, image.width - ax, ay, image.height - ay) <= reach
        for sprite, factor in ((art.mountain(0, size, 3, False), 1.3), (art.hill(0, size, False), 1.3),
                               (art.dune(0, size, False), 1.3), (art.volcano(0, size, False), 1.8)):
            image, ax, ay = sprite
            assert max(ax, image.width - ax, ay, image.height - ay) <= size * factor + 2


def test_nothing_is_cut_off_at_a_sprites_edge():
    art = mps.PaintedStamps(4)
    for _, (image, _, _) in _every_subject(art, 300):
        alpha = np.asarray(image)[..., 3]
        # Zero, but for a count or two of the reduction's ringing.
        assert max(alpha[0].max(), alpha[-1].max(), alpha[:, 0].max(), alpha[:, -1].max()) <= 3


def test_stamp_style_is_a_checked_appearance_option():
    assert cart.clean_appearance({}, rs.LAYER_IDS)["stamp_style"] == "drawn"
    assert cart.clean_appearance({"stamp_style": "painted"}, rs.LAYER_IDS)["stamp_style"] == "painted"
    with pytest.raises(ValueError):
        cart.clean_appearance({"stamp_style": "oil"}, rs.LAYER_IDS)


@pytest.mark.parametrize("layer", ["mountains", "forests", "settlements"])
def test_painted_layers_agree_across_tiles(world, layer):
    plan = rs.plan(world, resolution=512, layers=[layer], appearance={"stamp_style": "painted"}, detail=0.5)
    source = rs.Source(world)
    noise = rs.detail_field(source.seed, (source.rows * 4, source.columns * 4))
    whole = _tile_pixels(source, plan, layer, 512, noise)
    tiled = _tile_pixels(source, plan, layer, 128, noise)
    assert np.array_equal(whole, tiled)
    assert whole[..., 3].max() > 0
    drawn = _tile_pixels(source, rs.plan(world, resolution=512, layers=[layer], detail=0.5), layer, 512, noise)
    assert not np.array_equal(whole, drawn)


def test_the_drawn_style_is_the_default_and_unchanged(world):
    """Saying "drawn" is the same as saying nothing: the same placements and
    the same pixels as before the painted set existed."""
    source = rs.Source(world)
    noise = rs.detail_field(source.seed, (source.rows * 4, source.columns * 4))
    for layer in ("mountains", "forests", "settlements"):
        silent = rs.plan(world, resolution=512, layers=[layer], detail=0.5)
        said = rs.plan(world, resolution=512, layers=[layer], appearance={"stamp_style": "drawn"}, detail=0.5)
        assert np.array_equal(_tile_pixels(source, silent, layer, 512, noise), _tile_pixels(source, said, layer, 512, noise))
    trees = ill.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"]), {})
    assert set(np.unique(trees["kind"])) <= set(range(len(ill.TREE_KINDS)))
    assert trees["variant"].max() < ill.VARIANTS


def test_painted_placements_add_swamp_trees_tufts_and_dunes_only_when_asked(world):
    source = rs.Source(world)
    drawn = ill.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"]), {})
    painted = ill.tree_placements(source, rs.plan(world, resolution=1024, layers=["forests"],
                                                  appearance={"stamp_style": "painted"}), {})
    assert len(painted["x"]) >= len(drawn["x"])
    assert painted["variant"].max() < mps.VARIANTS


class _Window:
    def __init__(self, plan, origin, size):
        self.plan, self.origin, self.size = plan, origin, size


def _stamp(kind, **extra):
    return {"id": f"s-{kind}", "layer": "base", "tool": "stamp", "stamp": kind, "points": [[20, 40, 1], [70, 45, 1]],
            "size": 3, "opacity": 1, "pressure": "none", "seed": 5, "spacing": .8, "jitter": .3,
            "scale_jitter": .2, "snow": 1, **extra}


def _paint(strokes, **appearance):
    appearance = cart.clean_appearance({"painting": strokes, **appearance}, rs.LAYER_IDS)
    plan = {"appearance": appearance, "resolution": {"width": 600, "height": 300}, "layer_ids": ["objects"]}
    return np.asarray(painting.draw_layer(Image.new("RGBA", (600, 300)), _Window(plan, (0, 0), (600, 300)), "base", {}))


def test_the_painting_brushes_follow_the_sheets_stamp_style():
    range_drawn = _paint([_stamp("range")])
    range_painted = _paint([_stamp("range")], stamp_style="painted")
    assert range_drawn[..., 3].any() and range_painted[..., 3].any()
    assert not np.array_equal(range_drawn, range_painted)
    assert isinstance(painting.stamp_art({"appearance": {"stamp_style": "painted"}}), mps.PaintedStamps)


@pytest.mark.parametrize("kind", painting.PAINTED_STAMPS)
def test_painted_only_subjects_scatter_on_any_sheet(kind):
    assert _paint([_stamp(kind)])[..., 3].any()
    assert _paint([_stamp(kind)], stamp_style="painted")[..., 3].any()


def test_the_editors_stamp_sheet_is_drawn_in_the_chosen_style():
    drawn = painting.stamp_sheet("illustrated")
    painted = painting.stamp_sheet("illustrated", None, "painted")
    assert painted["stamp_style"] == "painted" and drawn["stamp_style"] == "drawn"
    assert painted["sprites"]["pine"][0]["src"] != drawn["sprites"]["pine"][0]["src"]
    for kind in painting.PAINTED_STAMPS:
        assert len(drawn["sprites"][kind]) == 4 and drawn["sprites"][kind] == painted["sprites"][kind]
    from studio_routes.registry import dispatch_exact_route
    reply = dispatch_exact_route("GET", "/api/render-studio",
                                 query={"painting_look": ["illustrated"], "stamp_style": ["painted"]})
    assert reply.status == 200 and reply.body["painting"]["sprites"] == painted["sprites"]
    assert dispatch_exact_route("GET", "/api/render-studio",
                                query={"painting_look": ["illustrated"], "stamp_style": ["oil"]}).status == 400


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(lib, "data_root", lambda: tmp_path)
    return tmp_path


def test_the_painted_set_goes_into_the_artwork_library_once(library, monkeypatch):
    from studio_routes.registry import dispatch_exact_route
    monkeypatch.setattr(mps, "LIBRARY_SIDE", 640)  # still an original (over 512), quicker to paint
    reply = dispatch_exact_route("POST", "/api/artwork-library", body={"action": "painted"})
    assert reply.status == 200
    added = reply.body["added"]
    assert len(added) == len(mps.LIBRARY_SET) and not reply.body["skipped"]
    assert all(entry["pack"] == mps.LIBRARY_PACK for entry in added)
    saved = lib.read(added[0]["id"])["artwork"]
    assert saved["original"]["side"] == 640
    assert lib.originals_of(added[0]["id"])  # the print-size original travels with it
    again = dispatch_exact_route("POST", "/api/artwork-library", body={"action": "painted"})
    assert not again.body["added"] and len(again.body["skipped"]) == len(mps.LIBRARY_SET)
    # In another look they are other pictures, named for it.
    dusk = dispatch_exact_route("POST", "/api/artwork-library", body={"action": "painted", "look": "dusk"})
    assert len(dusk.body["added"]) == len(mps.LIBRARY_SET) and dusk.body["added"][0]["name"].endswith("(dusk)")
    assert dispatch_exact_route("POST", "/api/artwork-library", body={"action": "painted", "look": "nope"}).status == 400


def test_a_huge_stamp_is_enlarged_from_a_capped_painting():
    """A 4096-pixel castle was painted at 4096 (6.9 GB); the painting stops
    at MASTER_MAX and larger stamps are enlarged from it."""
    art = mps.PaintedStamps(1)
    painted = []

    def builder(size):
        painted.append(size)
        return Image.new("RGBA", (size + size // 5, size), (10, 20, 30, 255)), size // 2, size

    image, ax, ay = art._get(("probe",), 4096, False, builder)
    assert painted == [mps.MASTER_MAX]
    assert abs(image.width - 4096 * 1.2) <= 2 and image.height == 4096 and (ax, ay) == (2048, 4096)
    # Below the cap each octave is still painted at its own top, and the
    # octave at the cap is the same painting.
    art._get(("probe",), 1500, False, builder)
    art._get(("probe",), 300, False, builder)
    assert mps.MASTER_MAX == 2048 and painted == [2048, 512]


def test_a_huge_painted_place_keeps_its_proportions(monkeypatch):
    monkeypatch.setattr(mps, "MASTER_MAX", 64)
    art = mps.PaintedStamps(2)
    image, ax, ay = art.place("castle", 0, 300, False)
    size = mps._snap(300)
    assert abs(image.width - size * 1.2) <= 2 and abs(image.height - size) <= 2
    assert abs(ax - size * 0.6) <= 2 and abs(ay - size * 0.8) <= 2
    assert [key[1] for key in art.masters] == [64]
