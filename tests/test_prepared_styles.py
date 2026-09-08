"""Style geometry reuse preserves pixels and never shares a drawing's RNG."""
from types import SimpleNamespace

import numpy as np
import pytest
from world import styles
from world.sphere import Grid


@pytest.mark.parametrize('seed', [5, 89])
def test_every_style_matches_independent_rendering_across_worlds_and_order(seed):
    rng = np.random.default_rng(seed)
    g = Grid(64, 32, 6371.)
    elev = rng.normal(300, 1800, (32,64))
    land = elev > 0
    hydro = SimpleNamespace(is_river=(rng.random(land.shape) < .06) & land,
                            lake=(rng.random(land.shape) < .03) & land, rivers=[])
    biome = rng.integers(0, 8, land.shape)
    canopy = rng.random(land.shape)
    prepared = styles.PreparedStyleFields()
    names = {'continents': {'L1':'First', 'L2':'Second'}}
    cases = list(styles.STYLE_RENDERERS.items())
    if seed == 89:
        cases.reverse()
    for key, (_label, renderer) in cases:
        options = dict(names=names, width_px=256, biome_id=biome, canopy=canopy)
        expected = renderer(g, elev, land, hydro, **options)
        actual = renderer(g, elev, land, hydro, _prepared=prepared, **options)
        assert actual.mode == expected.mode and actual.size == expected.size
        assert actual.tobytes() == expected.tobytes(), key
    # In-place edits and output-size changes cannot reuse outdated geometry.
    for width in (256, 320):
        elev[4:12, 8:20] += 6000
        land[:] = elev > 0
        hydro.lake[:] = ~hydro.lake
        actual = styles.render_imhof_style(g, elev, land, hydro, width_px=width, _prepared=prepared)
        expected = styles.render_imhof_style(g, elev, land, hydro, width_px=width)
        assert actual.tobytes() == expected.tobytes()
    assert all(not a.flags.writeable for a in prepared.fields.values())
