import pytest

from world.thesis_places import read_places
from world.brief import read_thesis, DEFAULT_BRIEF
from world.region_briefs import terrain_operations, read_description


def test_cardinals_are_bounded_existing_engine_records():
    result = read_thesis('mountains in the northwest, a desert to the east, forests in the south')
    places = result['places']['proposals']
    assert [(p['region']['lat'], p['region']['lon']) for p in places] == [(45, -90), (0, 90), (-45, 0)]
    assert all(p['region']['radius_km'] == 1000 for p in places)
    assert terrain_operations([places[0]['region']])
    assert read_description(places[1]['region']['text'])['climate'] == 'desert'
    assert read_description(places[2]['region']['text'])['vegetation'] == 'forest'
    assert DEFAULT_BRIEF['climate_zones'] == []
    assert not any(c['field'].startswith(('climate.', 'geology.')) for c in result['cues'])


def test_negative_scope_does_not_swallow_following_positive_clause():
    result = read_places('no mountains in the north, forests in the south')
    assert [p['feature'] for p in result['proposals']] == ['forests']
    assert 'Negative' in result['leftovers'][0]['reason']


def test_uncertainty_relative_places_and_missing_places_are_visible():
    for text in ['maybe mountains in the north', 'forests in the north or south',
                 'mountains in the north of Aldmark', 'deserts near the city',
                 'mountains and forests in the north']:
        result = read_places(text)
        assert result['leftovers'], text
        assert not result['proposals'], text


def test_defaults_and_legacy_climate_reading_are_unchanged():
    assert read_thesis('')['places']['proposals'] == []
    result = read_thesis('a large desert in the center of the continent')
    assert not result['places']['proposals']
    assert any(c['field'] == 'climate_zones.desert.centre' for c in result['cues'])


def test_unread_tail_size_and_limit():
    result = read_places('large mountains in the north with flying castles')
    assert result['proposals'][0]['region']['radius_km'] == 1600
    assert result['leftovers'][0]['text'] == 'with flying castles'
    from world.thesis_places import MAX_PLACES
    result = read_places(', '.join(['forests in the south'] * (MAX_PLACES+2)))
    assert len(result['proposals']) == MAX_PLACES
    assert len(result['leftovers']) == 2


def test_accepted_records_reach_creation_and_preserve_saved_edits(tmp_path):
    from world.thesis_places import materialise_places
    from world.override import get_world_overrides, save_world_overrides
    from world.brief import normalize_brief
    regions = [p['region'] for p in read_places('mountains in the northwest')['proposals']]
    brief = normalize_brief({'region_briefs': regions})
    materialise_places(str(tmp_path), brief)
    assert get_world_overrides(str(tmp_path))['region_briefs'][0]['id'] == regions[0]['id']
    assert get_world_overrides(str(tmp_path))['region_briefs'][0]['text'] == 'mountains'
    saved = get_world_overrides(str(tmp_path))
    saved['region_briefs'][0]['text'] = 'hills'
    save_world_overrides(str(tmp_path), saved)
    materialise_places(str(tmp_path), brief)
    assert get_world_overrides(str(tmp_path))['region_briefs'][0]['text'] == 'hills'


def test_region_bounds_and_defaults_are_unchanged():
    from world.brief import normalize_brief, brief_overrides
    from world.thesis_places import normalise_places
    import copy
    region = read_places('forests in the south')['proposals'][0]['region']
    for key, value in [('lat', 91), ('lon', 181), ('radius_km', float('inf')), ('radius_km', 2501)]:
        bad = dict(region, **{key: value})
        assert not normalise_places([bad])
    assert brief_overrides({}) == brief_overrides({'region_briefs': []})
    before = copy.deepcopy(DEFAULT_BRIEF)
    read_thesis('mountains in the north', before)
    assert before == DEFAULT_BRIEF


def test_preview_applies_production_terrain_and_climate_functions():
    import numpy as np
    from dataclasses import replace
    from world.config import CONFIG
    from world.sphere import Grid
    from world.thesis_places import preview_places
    cfg = replace(CONFIG, width=72, height=36, seed=991, moisture_iterations=8, current_iterations=4)
    grid = Grid(72, 36, cfg.radius_km)
    elev = np.full((36, 72), 500.0)
    regions = [p['region'] for p in read_places('mountains in the northwest, desert to the east, forests in the south')['proposals']]
    modified, land, tint, report = preview_places(cfg, grid, elev, elev > 0, regions)
    mountain_mask = __import__('world.region_briefs', fromlist=['region_mask']).region_mask(grid, regions[0])
    assert modified[mountain_mask].mean() > elev[mountain_mask].mean()
    far_mask = __import__('world.region_briefs', fromlist=['region_mask']).region_mask(grid, dict(regions[0], radius_km=2000))
    assert np.array_equal(modified[~far_mask], elev[~far_mask])
    assert report[1]['climate_compatible_cells'] > 0
    assert tint is not None


def test_generation_pipeline_reads_accepted_author_regions(tmp_path):
    from unittest.mock import patch
    from dataclasses import replace
    from world.config import CONFIG
    from world.override import generate_world
    from world.thesis_places import materialise_places
    regions = [p['region'] for p in read_places('mountains in the northwest')['proposals']]
    materialise_places(str(tmp_path), {'region_briefs': regions})
    cfg = replace(CONFIG, seed=991, width=72, height=36, out_dir=str(tmp_path))
    captured = []
    with patch('world.override._simulate_world', lambda ctx: captured.append(ctx) or object()), patch('world.override._publish_world', lambda ctx, simulation: {}):
        generate_world(cfg, log_callback=lambda message: None)
    assert captured[0].overrides_data['region_briefs'][0]['text'] == 'mountains'
    assert captured[0].overrides_data['region_briefs'][0]['id'] == regions[0]['id']


def test_empty_regions_preserve_preview_science():
    from world.preview import generate_preview
    first = generate_preview(991, width=72, height=36, include_image=False)
    second = generate_preview(991, width=72, height=36, include_image=False, region_briefs=[])
    first.pop('elapsed_ms'); second.pop('elapsed_ms')
    assert first == second


def test_reading_api_is_review_only_and_reports_scoped_leftovers():
    import copy
    from studio_routes.create import post_brief_reading
    brief = copy.deepcopy(DEFAULT_BRIEF)
    source = 'no mountains in the north, forests in the south, perhaps desert to the east'
    response = post_brief_reading({'thesis': source, 'brief': brief})
    assert response.status == 200
    assert brief == DEFAULT_BRIEF
    assert brief['region_briefs'] == []
    assert [p['feature'] for p in response.body['places']['proposals']] == ['forests']
    assert len(response.body['places']['leftovers']) == 2
    assert post_brief_reading({'thesis': 'x' * 4001}).status == 400


def test_a_placed_climate_is_not_offered_through_another_channel():
    for text in ['desert in the east or west', 'desert in the east, maybe forests in the south']:
        result = read_thesis(text)
        zones = [c['field'] for c in result['cues'] if c['field'].startswith('climate_zones.')]
        assert zones == ['climate_zones.desert.east'], text
        assert not result['places']['proposals'], text


# What V8 placed for each sentence, before the place reader: words elsewhere
# in a sentence ("few rivers", "no oases", "or the east", a second direction)
# never dropped its zone back to a planet-wide arid setting.
PLACED_CLIMATES = [
    ("A desert in the north and a desert in the south.", ["desert.north", "desert.south"]),
    ("A vast desert in the south with few rivers.", ["desert.south"]),
    ("The south is a desert with less rain than the north.", ["desert.south"]),
    ("A desert in the south.", ["desert.south"]),
    ("Mountains in the north and a desert in the south.", ["desert.south"]),
    ("A great desert lies in the south where no rivers run.", ["desert.south"]),
    ("Deserts in the south or the east.", ["desert.south"]),
    ("A large desert in the center of the continent.", ["desert.centre"]),
    ("A vast desert in the south and jungles in the north.", ["desert.south", "wet.north"]),
    ("The western desert has no oases.", ["desert.west"]),
    ("A desert in the south, then forests to the north.", ["desert.south"]),
    ("Jungles in the east and tundra in the north.", ["wet.east", "cold.north"]),
]


@pytest.mark.parametrize("text,zones", PLACED_CLIMATES)
def test_words_elsewhere_in_the_sentence_keep_the_placed_climate(text, zones):
    cues = read_thesis(text)['cues']
    placed = [c['field'] for c in cues if c['field'].startswith('climate_zones.')]
    assert placed == ['climate_zones.' + zone for zone in zones]
    assert not any(c['field'] == 'climate.wetness' for c in cues)


@pytest.mark.parametrize("text", ["No desert in the south.", "There is not a desert in the south.",
                                  "Few deserts in the north.", "A world without jungles in the east."])
def test_a_negated_feature_places_no_climate(text):
    cues = read_thesis(text)['cues']
    assert not any(c['field'].startswith('climate_zones.') for c in cues)


def test_distinct_feature_intents_at_same_offset_have_distinct_ids():
    forest = read_places('forest in the south')['proposals'][0]
    mountain = read_places('mountain in the south')['proposals'][0]
    assert forest['id'] != mountain['id']
    assert forest['id'] == read_places('forest in the south')['proposals'][0]['id']


def test_disabled_regions_do_not_tint_or_report_as_applied():
    import numpy as np
    from dataclasses import replace
    from world.config import CONFIG
    from world.sphere import Grid
    from world.thesis_places import preview_places
    cfg = replace(CONFIG, seed=991, width=72, height=36)
    grid = Grid(72,36,cfg.radius_km)
    region = read_places('forest in the south')['proposals'][0]['region']
    region['enabled'] = False
    elevation = np.full((36,72), 500.)
    modified, land, tint, report = preview_places(cfg, grid, elevation, elevation > 0, [region])
    assert np.array_equal(modified, elevation)
    assert tint is None and report == []


def test_exported_recipe_retains_current_edits_and_deletions(tmp_path):
    from world.manifest import ensure_manifest, save_world_brief
    from world.thesis_places import materialise_places
    from world.override import get_world_overrides, save_world_overrides
    from world.world_recipe import build_recipe, normalise_recipe
    regions = [p['region'] for p in read_places('mountains in the northwest, forests in the south')['proposals']]
    brief = {'thesis': 'mountains in the northwest, forests in the south', 'region_briefs': regions}
    ensure_manifest(str(tmp_path), world_id='test', seed=991, preset='balanced')
    save_world_brief(str(tmp_path), brief)
    materialise_places(str(tmp_path), brief)
    saved = get_world_overrides(str(tmp_path))
    saved['region_briefs'] = [dict(saved['region_briefs'][0], text='hills', lon=-70)]
    save_world_overrides(str(tmp_path), saved)
    recipe = build_recipe(str(tmp_path))
    assert recipe['brief']['thesis'] == brief['thesis']
    assert len(recipe['brief']['region_briefs']) == 1
    assert recipe['brief']['region_briefs'][0]['text'] == 'hills'
    assert recipe['brief']['region_briefs'][0]['lon'] == -70
    loaded = normalise_recipe(recipe)
    assert loaded['recipe']['brief']['region_briefs'] == recipe['brief']['region_briefs']


def test_features_joined_by_and_are_placed_separately():
    result = read_places('Mountains in the northwest and forests in the south')
    assert [(p['feature'], p['where']) for p in result['proposals']] == [('mountains', 'northwest'), ('forests', 'south')]
    assert not result['leftovers']
    # One feature with two places, or two features with one, is still the author's.
    assert not read_places('mountains and forests in the north')['proposals']


@pytest.mark.parametrize('text,where', [('Northern mountains', 'north'), ('Vast south-eastern forests', 'southeast'),
                                        ('Central highlands', 'centre')])
def test_a_direction_written_before_the_feature_places_it(text, where):
    proposal, = read_places(text)['proposals']
    assert proposal['where'] == where


@pytest.mark.parametrize('feature', ['mountains', 'mountain range', 'mountain ranges', 'highlands', 'hills',
                                     'forests', 'woodlands', 'deserts', 'rainforest', 'rainforests', 'jungles',
                                     'steppes', 'tundra', 'volcanoes', 'swamps', 'marshes', 'wetlands', 'plains'])
def test_every_proposed_feature_is_one_the_area_reader_acts_on(feature):
    proposal, = read_places(f'{feature} to the south')['proposals']
    reading = read_description(proposal['region']['text'])
    assert not reading['unread']
    assert any(reading.get(key) for key in ('terrain', 'climate', 'vegetation', 'wetland'))


def test_placed_features_alone_reach_every_card_and_variation():
    """The build and Choose apply the areas; the twelve and the 24 must too."""
    from unittest.mock import patch
    from tests.test_neighbour_variations import fake_preview
    from world.search import search_candidates, controlled_variations
    regions = [p['region'] for p in read_places('mountains in the north')['proposals']]
    brief = {'thesis': 'mountains in the north', 'region_briefs': regions}
    calls = []

    def preview(*args, **kwargs):
        calls.append(kwargs.get('zones'))
        return fake_preview(*args, **kwargs)
    with patch('world.search._cached_preview', side_effect=preview):
        search_candidates(brief, count=1, budget=2, search_seed=7)
        controlled_variations(60613, brief, count=2)
    assert calls and all(zones and zones['region_briefs'] == regions for zones in calls)


def test_an_area_keeps_its_id_when_earlier_prose_changes():
    first = read_places('Mountains in the north.')['proposals'][0]['id']
    edited = read_places('An old world, worn low. Mountains in the north.')['proposals'][0]['id']
    assert first == edited
    twice = [p['id'] for p in read_places('Hills in the north, hills in the north')['proposals']]
    assert len(set(twice)) == 2


def test_continental_brief_places_climates_and_reports_unbuilt_geography():
    text = ("Two large continents split by a narrow stormy strait. "
            "The southern one is a hot desert empire with one great river; "
            "the north is cold forest and fjords. Many small volcanic islands in the east.")
    result = read_thesis(text)
    proposals = result["places"]["proposals"]
    assert [(row["where"], row["region"]["lat"]) for row in proposals] == [
        ("south", -45), ("north", 45),
    ]
    south, north = [read_description(row["region"]["text"]) for row in proposals]
    assert south["climate"] == "desert"
    assert north["climate"] == "cold" and north["vegetation"] == "forest"
    assert [cue["field"] for cue in result["cues"]] == ["must_have.continent_count"]
    assert not [echo for echo in result["echoes"] if not echo["same"]]
    unsupported = [item["note"] for row in result["ledger"]["rows"]
                   for item in row["items"] if item["state"] == "unsupported"]
    assert any("a strait of the requested width" in note for note in unsupported)
    assert any("continent lies north or south" in note for note in unsupported)
    assert any("groups of islands" in note for note in unsupported)


def test_opposite_temperatures_only_clash_within_their_own_scope():
    cross_scope = read_thesis("A warm world. The north is cold forest. Hot desert in the east.")
    assert [(row["feature"], row["where"]) for row in cross_scope["places"]["proposals"]] == [
        ("cold forest", "north"), ("hot desert", "east"),
    ]
    assert [cue["evidence"] for cue in cross_scope["cues"] if cue["field"] == "climate.temperature"] == ["warm"]
    assert not [echo for echo in cross_scope["echoes"] if not echo["same"]]

    same_scope = read_thesis("The north is a hot desert and the north is a cold forest.")
    assert [row["feature"] for row in same_scope["places"]["proposals"]] == ["hot desert"]
    assert [echo["field"] for echo in same_scope["echoes"] if not echo["same"]] == [
        "region_briefs.temperature.north",
    ]

    world_scope = read_thesis("A warm world. A cold world.")
    assert [echo["field"] for echo in world_scope["echoes"] if not echo["same"]] == ["climate.temperature"]


def test_monsoon_for_a_peninsula_leaves_global_climate_alone():
    result = read_thesis("Only the western peninsula has a monsoon. Make the world warm.")
    assert {cue["field"] for cue in result["cues"]} == {"climate.temperature"}
    assert result["ledger"]["rows"][0]["items"][0]["state"] == "unsupported"
    assert "cannot set a monsoon for just one area" in result["unsupported"][0]
    global_fields = {cue["field"] for cue in read_thesis("A monsoon world.")["cues"]}
    assert "climate.wetness" in global_fields
    assert any(field.startswith("settings.itcz_") for field in global_fields)


@pytest.mark.parametrize("direction", ["northwest", "north-west", "north west"])
def test_rainforest_at_diagonal_keeps_both_map_directions(direction):
    result = read_thesis(f"A dry planet. A rainforest covers its {direction} peninsula.")
    assert {cue["field"] for cue in result["cues"]} == {"climate.wetness"}
    place, = result["places"]["proposals"]
    assert (place["feature"], place["where"]) == ("rainforest", "northwest")
    assert (place["region"]["lat"], place["region"]["lon"]) == (45, -90)
    cardinal = read_thesis("A rainforest covers the northern half of the continent.")
    assert any(cue["field"] == "climate_zones.wet.north" for cue in cardinal["cues"])



def test_archipelago_beside_a_mainland_does_not_choose_whole_world_shape():
    result = read_thesis("Put an archipelago to the east of the main continent.")
    assert not any(cue["field"] == "topology.archetype" for cue in result["cues"])
    assert result["ledger"]["rows"][0]["items"][0]["state"] == "unsupported"
    assert "cannot place groups of islands" in result["unsupported"][0]
    world = read_thesis("A world of archipelagos.")
    assert any(cue["field"] == "topology.archetype" for cue in world["cues"])


@pytest.mark.parametrize("thesis", [
    "A tropical east with a dry west.",
    "A cold north and a humid south.",
    "The coast is Mediterranean; the inland plateau is tundra.",
    "A long winter on the northeastern shore.",
    "A river mouths into the strait, with marshes only on its east bank.",
])
def test_local_climate_phrases_leave_independent_world_request_intact(thesis):
    result = read_thesis(thesis + " A warm world.")
    offers = {(cue["field"], cue["evidence"]) for cue in result["cues"]}
    assert ("climate.temperature", "warm") in offers
    assert not any(field.startswith(("climate.", "topology.archetype")) and evidence != "warm"
                   for field, evidence in offers)
    assert not any("wetland_cover" in field for field, _ in offers)
    local = [
        row["text"] for row in result["ledger"]["rows"]
        if any(item["state"] == "unsupported" for item in row["items"])
    ]
    assert local
    assert all("warm world" not in row for row in local)
    if thesis.startswith("The coast"):
        assert local == ["The coast is Mediterranean", "the inland plateau is tundra"]


def test_global_coast_and_climate_words_keep_existing_controls():
    result = read_thesis("A Mediterranean. A humid world with a long winter.")
    fields = {cue["field"] for cue in result["cues"]}
    assert fields >= {"topology.archetype", "climate.wetness", "climate.seasonality"}


@pytest.mark.parametrize(("thesis", "wire_field"), [
    ("The western continent has a ragged coastline.", "geology.coasts"),
    ("A ragged coastline on the western continent.", "geology.coasts"),
    ("A ragged coastline on Alderreach.", "geology.coasts"),
    ("Alderreach has a ragged coastline.", "geology.coasts"),
    ("The northern chain has six volcanic islands.", "settings.hotspot_chain_length+n_hotspots"),
    ("A northern chain of six volcanic islands.", "settings.hotspot_chain_length+n_hotspots"),
    ("Six volcanic islands in the north.", "settings.hotspot_chain_length+n_hotspots"),
])
def test_local_geology_stays_in_the_report_and_offers_a_separate_world_option(thesis, wire_field):
    result = read_thesis(thesis)
    assert result["cues"] == []
    assert result["places"]["proposals"] == []
    assert [offer["field"] for offer in result["optional_proxies"]] == [wire_field]
    row, = result["account"]["unresolved"]
    assert row["clause"] == thesis.rstrip(".")
    assert row["state"] == "unsupported"
    assert row["local_detail"] is True
    assert result["account"]["used"] == []


def test_unscoped_geology_still_uses_ordinary_world_suggestions():
    result = read_thesis("A world of ragged coasts and volcanic islands.")
    assert {cue["field"] for cue in result["cues"]} >= {
        "geology.coasts", "geology.age", "settings.hotspot_chain_length+n_hotspots",
    }
    assert result["optional_proxies"] == []
    with_local = read_thesis("The western continent has a ragged coastline. Smooth coasts worldwide.")
    assert [cue["value"] for cue in with_local["cues"] if cue["field"] == "geology.coasts"] == ["smooth"]
    assert with_local["optional_proxies"] == []
