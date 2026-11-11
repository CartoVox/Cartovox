"""The map list's synonyms and related maps name real views and stay small."""

from world.map_catalog import (
    MAP_RELATED_FAMILIES, RELATED_VIEW_LIMIT, STATIC_MAP_VIEWS, STYLE_TITLES,
    related_views, search_terms,
)

KNOWN = ({row["id"] for row in STATIC_MAP_VIEWS}
         | {"style_" + key for key in STYLE_TITLES})


def test_every_related_family_names_real_views():
    for family in MAP_RELATED_FAMILIES:
        assert len(family) == len(set(family)), family
        assert set(family) <= KNOWN, set(family) - KNOWN


def test_related_maps_follow_family_order_and_skip_what_is_missing():
    available = set(KNOWN) - {"isotherms"}
    related = related_views("temperature", available)
    assert related[0] == "seasonal_temperature"
    assert "isotherms" not in related and "temperature" not in related
    assert len(related) <= RELATED_VIEW_LIMIT
    # A view in no family offers nothing rather than a guess.
    assert related_views("globes", available) == []


def test_synonyms_add_only_words_the_view_does_not_say():
    rainfall = next(row for row in STATIC_MAP_VIEWS if row["id"] == "precipitation")
    terms = search_terms(rainfall).split()
    assert "precipitation" in terms
    assert "rainfall" not in terms  # already in the title
    seismic = next(row for row in STATIC_MAP_VIEWS if row["id"] == "seismic_hazard")
    assert "tremor" in search_terms(seismic).split()
    assert "bathymetry" not in search_terms(seismic).split()
    # "terrain" does not make every terrain view a rain view.
    assert "rain" not in search_terms({"title": "Terrain & seabed roughness"}).split()
