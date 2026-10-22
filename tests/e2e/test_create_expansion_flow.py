"""New controls survive real UI handoffs and use production search/build code."""
import json
from pathlib import Path

import pytest

from e2e.test_neighbour_variations_flow import _build_sketch, _sharp_candidate

pytestmark = pytest.mark.e2e


def _describe(atlas_page):
    atlas_page.open_workspace('create','explorer')
    page = atlas_page.page
    first = page.get_by_role('button',name='Generate a new world')
    if first.is_visible():
        first.click()
        page.get_by_role('button',name='Writing and world building').click()
    page.locator('#brief-tab-story').wait_for(state='visible')
    return page


@pytest.mark.parametrize('theme',['dark','light'])
def test_weighted_requirements_and_authored_areas_survive_reopening(atlas_page,theme,tmp_path):
    page = _describe(atlas_page)
    atlas_page.set_theme(theme)
    page.locator('#brief-tab-limits').click()
    page.locator('#brief-limit-add-range').wait_for(state='visible')
    page.locator('#brief-limit-metric').select_option('island_count')
    page.locator('#brief-limit-min').fill('20'); page.locator('#brief-limit-max').fill('40')
    page.locator('#brief-limit-range-weight').select_option('5')
    page.locator('#brief-limit-add-range').click()
    page.wait_for_function("state.activeBrief.prefer.some(r=>r.metric==='island_count' && r.weight===5)")
    row = page.locator('.brief-limit-row').filter(has_text='Mapped islands')
    row.locator('[data-limit-mode]').select_option('avoid')
    page.wait_for_function("state.activeBrief.avoid.some(r=>r.metric==='island_count')")
    row.locator('[data-limit-mode]').select_option('prefer')
    page.screenshot(path=str(tmp_path/'weighted-requirements.png'),full_page=True)
    page.locator('#brief-tab-story').click()
    details = page.locator('#brief-placed-features .thesis-places')
    if details.get_attribute('open') is None: details.locator('summary').click()
    page.get_by_role('button',name='Add circular area',exact=True).click()
    area = page.locator('.thesis-place-row').first
    area.locator('[data-place-field="name"]').fill('Ember')
    area.locator('[data-place-field="lat"]').fill('10')
    area.locator('[data-place-field="lon"]').fill('179')
    page.get_by_role('button',name='Add rectangular area',exact=True).click()
    area = page.locator('.thesis-place-row').nth(1)
    area.locator('[data-place-field="name"]').fill('Frost')
    area.locator('[data-place-field="enabled"]').uncheck()
    page.locator('#brief-thesis').fill('forests 500 km east of Ember')
    page.get_by_role('button',name='Apply area',exact=True).click()
    page.wait_for_function("state.activeBrief.region_briefs.length===3")
    saved = page.evaluate('structuredClone(state.activeBrief)')
    page.screenshot(path=str(tmp_path/'authored-areas.png'),full_page=True)
    assert any(row['shape']=='rect' and not row['enabled'] for row in saved['region_briefs'])
    atlas_page.reload(); page = _describe(atlas_page)
    page.wait_for_function("state.activeBrief.region_briefs.length===3")
    assert page.evaluate('state.activeBrief.region_briefs')==saved['region_briefs']
    assert any(row.get('weight')==5 for row in page.evaluate('state.activeBrief.prefer'))
    assert page.evaluate("document.scrollingElement.scrollWidth<=innerWidth+1")


@pytest.mark.viewports('desktop',reason='Exact numeric Apply uses the same controls at every viewport.')
def test_numeric_prose_applies_exact_values_only_after_review(atlas_page):
    page = _describe(atlas_page)
    page.locator('#brief-thesis').fill('day length 30 hours, soil depth 3 m')
    day = page.locator('[data-thesis-apply="settings.day_length_hours"]')
    day.wait_for(state='visible')
    assert page.evaluate('Number(state.settingsValues.day_length_hours)') != 30
    day.click()
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30')
    page.locator('[data-thesis-apply="settings.soil_profile_depth_m"]').click()
    page.wait_for_function('Number(state.settingsValues.soil_profile_depth_m)===3')
    atlas_page.reload();_describe(atlas_page)
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30 && Number(state.settingsValues.soil_profile_depth_m)===3')


@pytest.mark.viewports('desktop',reason='Dynamic translations and control preservation share one interface-language runtime.')
def test_new_controls_translate_without_replacing_their_inputs(atlas_page):
    page = _describe(atlas_page)
    messages = json.loads((Path(__file__).parents[2]/'web/locales/de.json').read_text())['messages']
    page.locator('[data-app-settings-launcher]:visible').click()
    page.locator('#interface-language').select_option('de')
    page.wait_for_function('document.documentElement.lang==="de"')
    page.locator('[data-app-settings-close]').click()
    page.locator('#brief-tab-limits').click()
    page.locator('#brief-limit-add-feature').click()
    page.wait_for_function("state.activeBrief.prefer.some(r=>r.rule==='many islands')")
    mode = page.locator('[data-limit-mode]').first
    for value,key in [('must_have','Must have'),('prefer','Prefer'),('avoid','Avoid')]:
        assert mode.locator(f'option[value="{value}"]').inner_text()==messages[key]
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-options > summary').click()
    page.locator('#candidate-result-count').select_option('6')
    assert page.locator('#candidate-search-label').inner_text()==messages['Find {count} strong matches'].replace('{count}','6')
    assert page.locator('#candidate-result-count').input_value()=='6'
    assert page.locator('#candidate-variation-coasts').is_checked()
    assert page.locator('[data-variation-axis]').count()==16


@pytest.mark.viewports('desktop', reason='One real generated world verifies replay; layout/persistence runs at every viewport above.')
def test_configurable_search_and_variations_reach_a_real_saved_world(atlas_page,tmp_path):
    from world.search import controlled_variations, search_candidates, wire_result
    page = _describe(atlas_page)
    page.locator('#brief-thesis').fill('tides off, disable city maps, global annual rainfall 40 inches/year, land rainfall recycling 65%, ice albedo cooling 10.8 °F, freshwater settlement weight 0.3, maximum road link distance 2000 miles, groundwater drainage rate 1.2 per year, treeline latitude falloff 200 feet per degree, minimum reef temperature 77 °F, foundation guidance strength 70%, terrain noise octaves 6, atlas coast stroke width 1.5 px, automatic foundation waterline off, foundation land heights guide, minimum plate motion rate 0.8 degrees/Myr, abyssal floor elevation -6 km, atlas palette parchment, atlas titles off, story generation seed 42, name apostrophe policy forbid, magic system cost moderate, atlas depth contours off, climate samples per year 8, degree day snowmelt rate 0.4 cm/°C/day, background rainout rate 0.008')
    page.locator('#brief-suggestion-search').fill('climate samples')
    page.locator('[data-thesis-apply-matching]').click()
    page.wait_for_function('Number(state.settingsValues.climate_samples_per_year)===8')
    page.locator('[data-review-filter-reset]').click()
    page.locator('[data-thesis-apply-all]').click()
    page.wait_for_function('state.settingsValues.tides_enabled===false && !document.getElementById("header-city-maps").checked && Number(state.settingsValues.global_mean_precip_mm)===1016')
    page.locator('#brief-tab-planet').click()
    day=page.locator('[data-celestial-setting="day_length_hours"]');day.fill('30');day.press('Tab')
    moon=page.locator('[data-celestial-setting="moon_distance_km"]');moon.fill('450000');moon.press('Tab')
    page.wait_for_function('Number(state.settingsValues.day_length_hours)===30 && Number(state.settingsValues.moon_distance_km)===450000')
    page.locator('#brief-tab-story').click()
    areas=page.locator('#brief-placed-features .thesis-places')
    if areas.get_attribute('open') is None: areas.locator('> summary').click()
    page.get_by_role('button',name='Add circular area',exact=True).click()
    area=page.locator('.thesis-place-row').first
    area.locator('.thesis-place-tuning > summary').click()
    area.locator('[data-place-field="terrain_strength"]').fill('60')
    area.locator('[data-place-field="terrain_amount_m"]').fill('700')
    area.locator('[data-place-field="terrain_hardness"]').fill('25')
    area.locator('[data-place-field="name"]').click()
    page.wait_for_function('state.activeBrief.region_briefs[0].terrain_hardness===.25')
    area.locator('.thesis-place-effects > summary').click()
    for field,value in [('terrain','hills'),('climate','wet'),('vegetation','forest'),
            ('wetland','none'),('hydrology','none'),('surface','quartz'),('fantasy','none'),('delta','none')]:
        area.locator(f'[data-area-effect-field="{field}"]').select_option(value)
    area.locator('[data-place-field="name"]').fill('Ember')
    area.locator('[data-place-field="lat"]').fill('0')
    area.locator('[data-place-field="lon"]').fill('179')
    page.get_by_role('button',name='Add rectangular area',exact=True).click()
    positioned=page.locator('.thesis-place-row').nth(1)
    positioned.locator('[data-place-field="name"]').fill('Frost')
    positioned.locator('.thesis-place-position > summary').click()
    positioned.locator('[data-position-field="distance"]').fill('300')
    positioned.locator('[data-position-field="unit"]').select_option('miles')
    positioned.get_by_role('button',name='Calculate position',exact=True).click()
    positioned.locator('[data-position-status]').filter(has_text='Calculated position:').wait_for()
    positioned.get_by_role('button',name='Apply position',exact=True).click()
    from world.brief_placement import resolve
    expected=resolve(dict(origin=dict(lat=0,lon=179),distance=300,unit='miles',bearing=90),6100)
    page.wait_for_function('lon=>state.activeBrief.region_briefs[1].lon===lon',arg=expected['lon'])
    for row in (area,positioned):
        row.locator('.thesis-place-sizing > summary').click()
    area.locator('[data-sizing-field="measure"]').select_option('diameter')
    area.locator('[data-sizing-field="distance"]').fill('600')
    area.locator('[data-sizing-field="unit"]').select_option('miles')
    area.locator('[data-sizing-calculate]').click()
    area.locator('[data-sizing-status]').filter(has_text='Calculated radius:').wait_for()
    area.locator('[data-sizing-apply]').click()
    page.wait_for_function('Math.abs(state.activeBrief.region_briefs[0].radius_km-482.8032)<1e-9')
    positioned.locator('[data-sizing-field="height"]').fill('400')
    positioned.locator('[data-sizing-field="width"]').fill('800')
    positioned.locator('[data-sizing-calculate]').click()
    positioned.locator('[data-sizing-status]').filter(has_text='Calculated height:').wait_for()
    positioned.locator('[data-sizing-apply]').click()
    page.wait_for_function('state.activeBrief.region_briefs[1].lat_span_deg<4')
    positioned.locator('[data-position-field="origin"]').select_option('current')
    positioned.locator('[data-position-field="bearing"]').fill('0')
    positioned.locator('[data-position-field="preserve"]').check()
    before_move=page.evaluate('structuredClone(state.activeBrief.region_briefs[1])')
    positioned.locator('[data-position-calculate]').click()
    positioned.locator('[data-position-status]').filter(has_text='Rectangle height:').wait_for()
    assert page.evaluate('state.activeBrief.region_briefs[1]')==before_move
    positioned.locator('[data-position-apply]').click()
    expected=resolve(dict(origin=before_move,distance=300,unit='miles',bearing=0,
        preserve_distances=True,region=before_move),6100)
    page.wait_for_function('lat=>state.activeBrief.region_briefs[1].lat===lat',arg=expected['lat'])
    for row in (area,positioned): row.locator('[data-sizing-field="mode"]').select_option('area')
    area.locator('[data-sizing-field="areaUnit"]').select_option('planet_percent')
    area.locator('[data-sizing-field="area"]').fill('0.2')
    positioned.locator('[data-sizing-field="area"]').fill('500000')
    positioned.locator('[data-sizing-field="aspect"]').fill('2')
    for row in (area,positioned):
        row.locator('[data-sizing-calculate]').click()
        row.locator('[data-sizing-status]').filter(has_text='Surface area:').wait_for()
        row.locator('[data-sizing-apply]').click()
    page.wait_for_function('state.activeBrief.region_briefs[0].radius_km>500')
    authored=page.evaluate('structuredClone(state.activeBrief.region_briefs)')
    requests,answers = {},{}
    def search(route):
        body = route.request.post_data_json; requests['search']=body
        answer = search_candidates(body['brief'],count=body['count'],budget=6,width=60,height=30,
            seed_plan=body.get('seed_plan'),search_seed=body.get('search_seed',60613),
            expert_overrides=body.get('overrides'),planet_profile=body.get('planet_profile'),
            tectonic_intent=body.get('tectonic_intent'),diversity_weight=body['diversity_weight'])
        answer=wire_result(answer);answer.update(status='completed',completed=answer['budget'])
        answers['search']=answer
        route.fulfill(status=200,content_type='application/json',body=json.dumps(answer))
    def vary(route):
        body=route.request.post_data_json;requests['variations']=body
        answer=controlled_variations(body['parent_seed'],body['brief'],count=body['count'],width=60,height=30,
            expert_overrides=body.get('overrides'),planet_profile=body.get('planet_profile'),
            tectonic_intent=body.get('tectonic_intent'),variation_options=body['variation_options'])
        answer=wire_result(answer);answer.update(status='completed',completed=answer['budget'])
        answers['variations']=answer
        route.fulfill(status=200,content_type='application/json',body=json.dumps(answer))
    page.route('**/api/search',search);page.route('**/api/variations',vary)
    page.locator('#create-step-candidates').click()
    page.locator('#candidate-search-options > summary').click()
    page.locator('#candidate-result-count').select_option('6')
    page.locator('#candidate-search-diversity').select_option('0')
    page.locator('#candidate-search-depth').select_option('256')
    page.locator('#candidate-seed-options > summary').click()
    page.locator('#candidate-seed-source').select_option('sequential')
    page.locator('#candidate-seed-start').fill('0')
    page.locator('#candidate-seed-step').fill('7')
    page.locator('#btn-roll-batch').click()
    page.locator('#seed-grid .candidate-pick').nth(5).wait_for(state='visible',timeout=60_000)
    assert requests['search']['budget']==256 and requests['search']['count']==6
    assert requests['search']['diversity_weight']==0
    assert requests['search']['seed_plan']=={'mode':'sequential','start':0,'step':7}
    assert {row['seed'] for row in answers['search']['results']}==set(range(0,42,7))
    page.locator('#seed-grid .candidate-pick').first.click()
    page.locator('#candidate-variation-options > summary').click()
    for input in page.locator('[data-variation-axis]').all(): input.uncheck()
    page.locator('[data-variation-axis="mountains"]').check()
    page.locator('#candidate-terrain-dimensions > summary').click()
    page.locator('[data-variation-axis="rift_relief"]').check()
    page.locator('#candidate-variation-count').select_option('6')
    page.locator('#candidate-variation-strength').select_option('2')
    page.locator('#candidate-dimension-options > summary').click()
    page.locator('#candidate-dimension-mountains-strength').select_option('0.5')
    page.locator('#candidate-dimension-mountains-direction').select_option('increase')
    page.locator('#candidate-extra-dimension-options > summary').click()
    page.locator('#candidate-dimension-rift_relief-strength').select_option('0.5')
    page.locator('#candidate-dimension-rift_relief-direction').select_option('increase')
    page.locator('#candidate-variation-amount-options > summary').click()
    page.locator('#candidate-variation-amount-mode').select_option('relative')
    page.locator('#candidate-variation-relative-percent').fill('10')
    page.locator('#candidate-variation-ranking').select_option('fit')
    page.locator('#candidate-variation-sampling > summary').click()
    page.locator('#candidate-variation-trials').select_option('48')
    page.locator('#candidate-variation-sequence-source').select_option('custom')
    page.locator('#candidate-variation-sequence-seed').fill('0')
    page.locator('#candidate-saved-setups > summary').click()
    page.locator('#candidate-setup-name').fill('Mountain and rift study')
    page.locator('#candidate-setup-save').click()
    page.wait_for_function('state.candidateVariationSetups?.length===1')
    page.locator('#candidate-variation-strength').select_option('0.25')
    page.locator('#candidate-variation-sequence-seed').fill('99')
    page.locator('#candidate-setup-transfer > summary').click()
    with page.expect_download() as downloading:page.locator('#candidate-setup-export-selected').click()
    setup_file=tmp_path/'mountain-rift-setups.json';downloading.value.save_as(setup_file)
    page.locator('#candidate-setup-delete').click()
    page.locator('#candidate-setup-file').set_input_files(str(setup_file))
    page.wait_for_function("document.getElementById('candidate-setup-import').disabled===false")
    page.locator('#candidate-setup-import-details').check()
    assert page.locator('#candidate-setup-import-preview').is_visible()
    assert 'Mountain and rift study' in page.locator('#candidate-setup-import-preview').inner_text()
    assert 'Global strength: 2×' in page.locator('#candidate-setup-import-preview').inner_text()
    page.locator('#candidate-setup-import').click()
    assert page.locator('#candidate-variation-strength').input_value()=='0.25'
    imported=page.evaluate('state.candidateVariationSetups[0].id')
    page.locator('#candidate-setup-select').select_option(imported)
    page.locator('#candidate-setup-load-parts > summary').click()
    page.locator('#candidate-setup-parts-clear').click()
    page.locator('#candidate-setup-part-amount').check();page.locator('#candidate-setup-part-sampling').check()
    page.locator('#candidate-setup-load').click()
    assert page.locator('#candidate-variation-strength').input_value()=='2'
    assert page.locator('#candidate-variation-sequence-seed').input_value()=='0'
    assert page.locator('#candidate-setup-undo-load').is_enabled()
    page.locator('#candidate-setup-undo-load').click()
    assert page.locator('#candidate-variation-strength').input_value()=='0.25'
    assert page.locator('#candidate-variation-sequence-seed').input_value()=='99'
    page.locator('#candidate-setup-load').click()
    assert page.locator('#candidate-variation-strength').input_value()=='2'
    assert page.locator('#candidate-variation-sequence-seed').input_value()=='0'
    page.locator('#btn-roll-similar').click()
    page.wait_for_function("state.candidateView==='variations' && state.candidateVariations.length===6",timeout=60_000)
    assert requests['variations']['variation_options']['axes']==['mountains','rift_relief']
    assert 'variationLoadUndo' not in requests['variations']['variation_options']
    assert 'candidateVariationLoadUndo' not in requests['variations']['variation_options']
    assert requests['variations']['variation_options']['strength']==2
    assert requests['variations']['variation_options']['amount_mode']=='relative'
    assert requests['variations']['variation_options']['relative_percent']==10
    assert requests['variations']['variation_options']['trial_budget']==48
    assert requests['variations']['variation_options']['sequence_seed']==0
    assert requests['variations']['variation_options']['dimensions']['mountains']=={'strength':.5,'direction':'increase'}
    assert all(set(row['variation_overrides'])=={'max_orogeny_m','dissection_m','rift_shoulder_m','rift_floor_m'} for row in answers['variations']['results'])
    page.locator('#seed-grid .candidate-pick').first.click()
    chosen=page.evaluate('structuredClone(state.candidateVariations.find(r=>r.choice_id===state.candidateSelected))')
    page.locator('#btn-create-to-choose').click();_sharp_candidate(page)
    body,world = _build_sketch(atlas_page)
    assert body['candidate']['variation_sampling']=={'trial_budget':48,'sequence_seed':0}
    assert json.loads((world/'candidate_promise.json').read_text())['variation_sampling']==body['candidate']['variation_sampling']
    for field,value in chosen['variation_overrides'].items(): assert body['overrides'][field]==value
    config=json.loads((world/'world_config.json').read_text(encoding='utf-8'))
    for field,value in chosen['variation_overrides'].items(): assert config[field]==value
    assert config['tides_enabled'] is False and config['generate_city_maps'] is False
    assert config['global_mean_precip_mm']==1016
    assert config['w_water']==.3 and config['road_max_link_km']==pytest.approx(3218.688)
    assert config['groundwater_recession_per_year']==1.2
    assert config['treeline_fall_m_per_deg']==pytest.approx(60.96) and config['reef_min_temp_c']==pytest.approx(25)
    assert config['terrain_guide_strength']==pytest.approx(.7) and config['noise_octaves']==6
    assert config['atlas_coast_weight_px']==1.5
    assert config['terrain_sea_level_auto'] is False and config['terrain_land_heights']=='guide'
    assert config['plate_speed_min']==pytest.approx(.8) and config['abyssal_floor_m']==-6000
    assert config['palette']=='parchment' and config['draw_titles'] is False
    assert config['climate_samples_per_year']==8 and config['snowmelt_factor_mm_c_day']==pytest.approx(4)
    assert config['rainout_base']==pytest.approx(.008)
    assert config['day_length_hours']==30 and config['moon_distance_km']==450000
    assert config['story_seed']==42 and config['name_apostrophe_policy']=='forbid'
    assert config['magic_cost']=='moderate' and config['atlas_depth_contours'] is False
    assert config['land_recycle']==.65 and config['ice_albedo_cooling_c']==pytest.approx(6)
    assert chosen['variation_overrides']['rift_floor_m'] <= answers['variations']['compiled_overrides'].get('rift_floor_m',-1500)
    assert json.loads((world/'world_brief.json').read_text())['region_briefs']==authored
    from world.override import get_world_overrides
    stored=get_world_overrides(str(world))['region_briefs'][0]
    for field in ['terrain_strength','terrain_amount_m','terrain_hardness']:
        assert stored[field]==authored[0][field]
    assert stored['effects']==authored[0]['effects']
    stored_position=get_world_overrides(str(world))['region_briefs'][1]
    assert (stored_position['lat'],stored_position['lon'])==(expected['lat'],expected['lon'])
    from world.brief_sizing import resolve as size_area
    circle_dimensions=size_area(dict(region=authored[0],mode='area',area=.2,area_unit='planet_percent'),6100)['sizes']
    assert stored['radius_km']==pytest.approx(circle_dimensions['radius_km'])
    dimensions=size_area(dict(region=authored[1],mode='area',area=500000,aspect_ratio=2),6100)['sizes']
    assert {key:stored_position[key] for key in dimensions}==pytest.approx(dimensions)
    atlas_page.open_workspace('create','explorer')
    page.locator('#create-step-describe').click()
    page.wait_for_function("state.candidateVariationOptions?.dimensions?.mountains?.direction==='increase'")
    atlas_page.reload();_describe(atlas_page)
    assert page.evaluate('state.candidateVariationOptions.dimensions.mountains')=={'strength':.5,'direction':'increase'}
    assert page.locator('#candidate-dimension-mountains-direction').input_value()=='increase'
    assert page.locator('#candidate-dimension-mountains-strength').input_value()=='0.5'
    assert page.locator('#candidate-variation-amount-mode').input_value()=='relative'
    assert page.locator('#candidate-variation-relative-percent').input_value()=='10'
    assert page.evaluate('state.candidateVariationSetups[0].name')=='Mountain and rift study'
    assert page.evaluate('state.candidateVariationLoadUndo.strength')==.25
    assert page.evaluate('state.candidateVariationLoadUndo.sampling_inputs.seed')=='99'
    assert page.evaluate('state.candidateVariationLoadParts')==['amount','sampling']
    assert page.evaluate('state.candidateSetupImportDetails') is True
