"""Behavior-preserving frontend Campaign domain extraction."""

from functools import partial
from node_helpers import run_commonjs
import json
import shutil
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_campaign_responses_are_bound_to_requested_world_and_latest_request():
    result = _run_campaign("""
        return (async () => {
          const state = {activeWorldId: 'world_a'};
          const pending = [];
          const controller = campaign.create({state, document: {}, fetch: (url, options) =>
            new Promise(resolve => pending.push({url, options, resolve}))});
          const answer = value => ({ok: true, json: async () => value});
          const first = controller.command({action: 'place_military_token'}, {render: false}).catch(e => e.message);
          state.activeWorldId = 'world_b';
          const second = controller.command({action: 'create'}, {render: false});
          pending[1].resolve(answer({active_id: 'b', campaigns: []}));
          await second;
          pending[0].resolve(answer({active_id: 'a', campaigns: []}));
          const oldError = await first;
          const afterWorldSwitch = {...state.campaignData};
          const third = controller.command({action: 'update'}, {render: false}).catch(e => e.message);
          const fourth = controller.command({action: 'update'}, {render: false});
          pending[3].resolve(answer({active_id: 'newer', campaigns: []})); await fourth;
          pending[2].resolve(answer({active_id: 'older', campaigns: []}));
          return {urls: pending.map(row => row.url), oldError, afterWorldSwitch,
                  overlapError: await third, final: state.campaignData};
        })();
    """)
    assert result['urls'][:2] == ['/api/worlds/world_a/campaigns', '/api/worlds/world_b/campaigns']
    assert 'earlier view' in result['oldError']
    # Overlapping commands in one view are both saved: the earlier answer is
    # returned (so its caller keeps, say, a fog undo step) without replacing
    # the later answer already shown.
    assert result['overlapError'] == {'active_id': 'older', 'campaigns': [], 'worldId': 'world_b'}
    assert result['afterWorldSwitch']['worldId'] == 'world_b' and result['afterWorldSwitch']['active_id'] == 'b'
    assert result['final']['active_id'] == 'newer' and result['final']['worldId'] == 'world_b'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('failed', [False, True])
def test_stale_campaign_load_does_not_clear_or_publish_over_newer_command(failed):
    result = _run_campaign("""
        return (async () => {
          const status = {textContent: '', classList: {toggle() {}}};
          const document = {getElementById: id => id === 'tab-campaign' ? {} : id === 'campaign-status' ? status : null};
          const state = {activeWorldId: 'world_a'};
          const pending = [];
          const controller = campaign.create({state, document, fetch: url =>
            new Promise(resolve => pending.push({url, resolve}))});
          const old = controller.load({force: true});
          const fresh = controller.command({action: 'create'}, {render: false});
          pending[1].resolve({ok: true, json: async () => ({active_id: 'fresh', campaigns: []})});
          await fresh;
          pending[0].resolve({ok: FAILED ? false : true, json: async () => ({error: 'old failure', active_id: 'old', campaigns: []})});
          await old;
          return {data: state.campaignData, status: status.textContent};
        })();
    """.replace('FAILED', 'true' if failed else 'false'))
    assert result['data']['active_id'] == 'fresh' and result['data']['worldId'] == 'world_a'
    assert result['status'] != 'old failure'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('operation', ['command', 'load'])
def test_disposed_campaign_controller_cannot_publish_pending_response(operation):
    result = _run_campaign("""
        return (async () => {
          const document = {getElementById: id => id === 'tab-campaign' ? {} : null};
          const original = {worldId: 'world_a', active_id: 'original', campaigns: []};
          const state = {activeWorldId: 'world_a', campaignData: original};
          let resolve;
          const controller = campaign.create({state, document, fetch: () => new Promise(r => resolve = r)});
          const pending = OPERATION === 'command'
            ? controller.command({action: 'update'}, {render: false}).catch(e => e.message)
            : controller.load({force: true});
          controller.dispose();
          resolve({ok: true, json: async () => ({active_id: 'late', campaigns: []})});
          await pending;
          return {unchanged: state.campaignData === original, data: state.campaignData};
        })();
    """.replace('OPERATION', json.dumps(operation)))
    assert result['unchanged'] and result['data']['active_id'] == 'original'


_run_campaign = partial(run_commonjs, WEB / "campaign.js", binding='campaign')


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_campaign_lifecycle_registers_once_and_disposes_every_owned_listener():
    result = _run_campaign("""
        const changes = [];
        const controls = new Map();
        const control = id => {
          if (!controls.has(id)) controls.set(id, {
            addEventListener(type, handler) {
              changes.push(['add', id, type]);
            },
            removeEventListener(type, handler) {
              changes.push(['remove', id, type]);
            },
          });
          return controls.get(id);
        };
        const document = {
          getElementById: control,
          addEventListener(type, handler) {
            changes.push(['add', 'document', type]);
          },
          removeEventListener(type, handler) {
            changes.push(['remove', 'document', type]);
          },
        };
        const state = {};
        const controller = campaign.create({document, state});
        const first = controller.init();
        const second = controller.init();
        const added = changes.slice();
        controller.dispose();
        controller.dispose();
        return {
          same: first === controller && second === controller,
          lifecycle: ['init', 'render', 'dispose'].every(
            name => typeof controller[name] === 'function'),
          added,
          removed: changes.slice(added.length),
          drag: state.campaignTrackDrag,
        };
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    # 22 with the player handout's download button, 23 with the player vault's.
    # 23, plus the Templates panel's save button and list.
    # The export disclosure also closes on clicks outside it.
    # Three invitation controls share the controller's owned lifecycle,
    # plus Copy link and the invitation menu redrawing as it opens.
    # The overview's folded "+N" place names open by click and by key.
    # The empty state's starter campaigns start by click.
    # Below 1100 px the desk is a drawer: the header's toggle and its close.
    # Both player menus re-align as they open, so a wrapped one stays whole.
    # Player exports opens the Props Studio.
    # Includes Prepare / Play / Share navigation and the Scene and Tabletop handoffs.
    # Also inspect the player handout before starting an invitation.
    assert len(result["added"]) == 49
    assert result["removed"] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]
    assert result["drag"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_campaign_identity_visibility_and_pointer_helpers_remain_deterministic():
    result = _run_campaign("""
        const controller = campaign.create({
          state: {activeWorldId: 'world_7'}, document: {},
        });
        const revealed = {visible_lore_categories: ['wonders'],
                          revealed_feature_ids: ['feature_1']};
        const svg = {getBoundingClientRect: () => ({
          left: 100, top: 50, width: 400, height: 200,
        })};
        return {
          key: controller.draftKey({id: 'campaign_3'}),
          revealed: controller.featureIsVisible(
            {id: 'feature_1', category: 'wonders'}, revealed),
          secret: controller.featureIsVisible(
            {id: 'feature_2', category: 'wonders'}, revealed),
          ordinary: controller.featureIsVisible(
            {id: 'capital_1', category: 'capitals'},
            {visible_lore_categories: ['capitals']}),
          battles: [
            {category: 'battlefields', show_players: true, campaign_id: 'c1'},
            {category: 'battlefields', show_players: false, campaign_id: 'c1'},
            {category: 'battlefields', show_players: true, campaign_id: 'c2'},
            {category: 'battlefields', show_players: true},
          ].map(feature => controller.featureIsVisible(feature,
            {id: 'c1', visible_lore_categories: ['battlefields']})),
          centre: controller.pointerCoordinate(
            {clientX: 300, clientY: 150}, svg),
          clamped: controller.pointerCoordinate(
            {clientX: -100, clientY: 500}, svg),
        };
    """)
    assert result == {
        "key": "cartovox.campaignDraft.world_7.campaign_3",
        "revealed": True,
        "secret": False,
        "ordinary": True,
        # Its own shown battle and the Chronicle's war; never a battle the
        # game master keeps, nor another campaign's.
        "battles": [True, False, False, True],
        "centre": [0, 0],
        "clamped": [-180, -90],
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('campaign', 'campaignDomain', [
        ('activeCampaign', 'active', []),
        ('loadCampaigns', 'load', [{'force': True, 'persist': False}]),
        ('renderCampaignLinks', 'renderLinks', ['sample-campaign']),
        ('setCampaignPlayerMode', 'setPlayerMode', [True, {'force': True, 'persist': False}]),
        ('restorePlayerMode', 'restorePlayerMode', []),
        ('saveTravelRouteToCampaign', 'saveTravelRoute', []),
        ('saveActiveRegionToCampaign', 'saveActiveRegion', []),
        ('setupCampaignStudio', 'init', []),
    ])


def test_campaign_module_owns_persistence_routes_and_fail_safe_player_mode():
    source = (WEB / "campaign.js").read_text(encoding="utf-8")
    assert "cartovox.campaignDraft." in source
    assert "cartovox.playerMode" in source
    assert "/campaigns" in source
    assert "/campaigns/snapshot-diff" in source
    assert "saved.worldId !== state.activeWorldId" in source
    assert "setCampaignPlayerUnavailable(" in source
    assert "if (state.campaignPlayerMode) return;" in source


@pytest.mark.skipif(not NODE, reason='node required')
@pytest.mark.parametrize('change', ['world', 'route'])
def test_saving_a_journey_refuses_a_world_or_route_change_during_the_title_prompt(change):
    result = _run_campaign("""
      const state = { activeWorldId: 'w1', campaignData: { active_id: 'c1', campaigns: [{id:'c1'}] },
        travelResult: { route: {coordinates:[[0,0],[1,1]]}, start:{name:'A'}, end:{name:'B'} } };
      let finish;
      const requests = [];
      const controller = campaign.create({ state, document: {getElementById:()=>null},
        requestTextInput: () => new Promise(resolve => finish = resolve),
        fetch: async (...args) => { requests.push(args); throw Error('must not write'); } });
      return (async () => {
        const pending = controller.saveTravelRoute();
        await Promise.resolve();
    """ + ("state.activeWorldId = 'w2';" if change == 'world' else "state.travelResult = {...state.travelResult};") + """
        finish('Trip'); await pending;
        return requests;
      })();
    """)
    assert result == []


@pytest.mark.skipif(not NODE, reason='node required')
@pytest.mark.parametrize('order', ['older_first', 'newer_first', 'older_failed'])
def test_pending_invite_cannot_survive_dispose_or_clobber_new_invitation(order):
    result = _run_campaign("""
      return (async () => {
        const nodes = new Map(), pending = [], closes = [];
        const node = id => {
          if (!nodes.has(id)) nodes.set(id, {
            value: id === 'campaign-invite-connection' ? 'lan' : '',
            handlers: {}, addEventListener(type, fn) {this.handlers[type] = fn;},
            removeEventListener(type) {delete this.handlers[type];},
          });
          return nodes.get(id);
        };
        const state = {activeWorldId: 'world_a', campaignData: {
          active_id: 'campaign_a', campaigns: [{id: 'campaign_a'}]}};
        const controller = campaign.create({state, document: {getElementById: node},
          fetch: (url, options) => {
            const body = JSON.parse(options.body);
            if (body.action === 'close') {
              closes.push({url, ...body});
              return Promise.resolve({ok: true, json: async () => ({})});
            }
            return new Promise(resolve => pending.push(resolve));
          }});
        const answer = url => ({ok: true, json: async () => ({open: true, url, players: []})});
        controller.init();
        const old = node('campaign-invite-start').handlers.click();
        controller.dispose(); controller.init();
        const fresh = node('campaign-invite-start').handlers.click();
        const started = pending.length;
        if (started !== 2) return {started};
        if (ORDER === 'older_first') {pending[0](answer('old')); await old;}
        pending[1](answer('new')); await fresh;
        if (ORDER === 'newer_first') {pending[0](answer('old')); await old;}
        if (ORDER === 'older_failed') {
          pending[0]({ok: false, json: async () => ({error: 'obsolete failure'})}); await old;
        }
        const result = {started, link: node('campaign-invite-link').value,
          status: node('campaign-invite-status').textContent, closes: closes.slice()};
        controller.dispose();
        return result;
      })();
    """.replace('ORDER', json.dumps(order)))
    assert result['started'] == 2
    assert result['link'] == 'new' and result['status'] == ''
    assert [item['url'] for item in result['closes']] == (
        [] if order == 'older_failed' else ['old'])
    assert all(item['campaign'] == 'campaign_a' for item in result['closes'])


@pytest.mark.skipif(not NODE, reason='node required')
def test_a_starter_cards_picture_frames_its_places_on_the_world_maps_tiles():
    """Item 41: a template card shows the world's relief round where it
    starts (and where it is bound), from the World map's 512 px tiles."""
    result = _run_campaign("""
        return {
          lone: campaign.starterArtFrame({lat: 10, lon: 20}),
          voyage: campaign.starterArtFrame({lat: 10, lon: 175}, {lat: 14, lon: -170}),
          pole: campaign.starterArtFrame({lat: 89, lon: 0}),
          missing: campaign.starterArtFrame({name: 'nowhere'}),
        };
    """)
    lone = result['lone']
    # A lone town: one start mark across the middle, in the frame's top part
    # clear of the caption along its foot; a few tiles cover the frame.
    assert lone['marks'] == [{'kind': 'start', 'x': pytest.approx(50), 'y': pytest.approx(36)}]
    assert 1 <= len(lone['tiles']) <= 6
    assert min(tile['left'] for tile in lone['tiles']) <= 0
    assert max(tile['left'] + tile['width'] for tile in lone['tiles']) >= 100
    assert min(tile['top'] for tile in lone['tiles']) <= 0
    assert max(tile['top'] + tile['height'] for tile in lone['tiles']) >= 100
    # A voyage across the dateline is framed the short way round, both
    # places inside the frame, and its tiles wrap to the world's columns.
    voyage = result['voyage']
    assert [mark['kind'] for mark in voyage['marks']] == ['start', 'destination']
    assert all(0 < mark['x'] < 100 and 0 < mark['y'] < 72 for mark in voyage['marks'])
    columns = 2 ** (voyage['level'] + 1)
    assert all(0 <= tile['x'] < columns for tile in voyage['tiles'])
    # Near the pole the frame stays on the sheet.
    assert min(tile['top'] for tile in result['pole']['tiles']) == pytest.approx(0)
    assert result['missing'] is None


@pytest.mark.skipif(not NODE, reason='node required')
def test_each_template_card_frames_its_start_at_its_own_scale():
    """Round 3: two starts close together were two near-identical coastal
    crops. The intrigue is framed close on its capital, the one-shot on its
    place, the hexcrawl wide over the wilds round its town."""
    result = _run_campaign("""
        const at = {lat: 10, lon: 20};
        return Object.fromEntries(['intrigue', 'oneshot', 'quest', 'hexcrawl'].map(id =>
          [id, campaign.starterArtFrame(at, null, 8, 720, id).level]));
    """)
    assert result['intrigue'] > result['oneshot'] > result['quest'] > result['hexcrawl']


@pytest.mark.skipif(not NODE, reason='node required')
def test_a_starter_card_on_a_world_without_relief_tiles_cuts_its_own_sheet():
    """Item 42: a flat sheet, a region or a planet without relief tiles
    shows the sheet it has, cut round the start, never a plain band."""
    result = _run_campaign("""
        return {
          // A 2:1 flat sheet, a town a quarter of the way across.
          lone: campaign.starterSheetFrame(0.5, [{kind: 'start', x: 0.25, y: 0.5}]),
          // Two places far apart on a squarer region sheet.
          pair: campaign.starterSheetFrame(0.8, [{kind: 'start', x: 0.1, y: 0.2},
                                                  {kind: 'destination', x: 0.9, y: 0.7}]),
          // A town on the sheet's edge, and a sheet whose places are unknown.
          edge: campaign.starterSheetFrame(0.5, [{kind: 'start', x: 0.01, y: 0.99}]),
          unknown: campaign.starterSheetFrame(0, []),
        };
    """)
    # The picture always covers the card's frame, 0 to 100 both ways.
    for frame in result.values():
        sheet = frame['sheet']
        assert sheet['left'] <= 1e-9 and sheet['top'] <= 1e-9
        assert sheet['left'] + sheet['width'] >= 100 - 1e-9
        assert sheet['top'] + sheet['height'] >= 100 - 1e-9
    lone = result['lone']
    # Enlarged no further than 40 % of the sheet's width.
    assert lone['sheet']['width'] == pytest.approx(250)
    assert lone['marks'] == [{'kind': 'start', 'x': pytest.approx(50), 'y': pytest.approx(36)}]
    pair = result['pair']
    assert [mark['kind'] for mark in pair['marks']] == ['start', 'destination']
    # Too far apart for the caption's room: both still inside the cut.
    assert all(0 <= mark['x'] <= 100 and 0 <= mark['y'] <= 100 for mark in pair['marks'])
    edge = result['edge']['marks'][0]
    assert 0 <= edge['x'] < 10 and 90 < edge['y'] <= 100
    assert result['unknown']['marks'] == []


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_player_frame_reads_the_initial_hexcrawl_circle_without_expanding_fog():
    fog_path = json.dumps(str(WEB / "campaign-fog.js"))
    result = _run_campaign("""
        const fog = require(""" + fog_path + """);
        const project = (lon, lat) => ({x: (lon + 180) / .36, y: (90 - lat) / .36});
        const start = {id: 't340', name: 'Kaikupe', lon: -15.125, lat: -4.625};
        const reveal = {op: 'reveal', kind: 'circle', points: [[start.lon, start.lat]], radius_km: 60};
        const campaignData = {starting_place: start, fog: {enabled: true, steps: [reveal]}};
        const planet = {radius_km: 6100};
        const frame = campaign.startingFrame(campaignData, project, fog, {}, planet);
        const centre = project(start.lon, start.lat);
        const ring = fog.circleRing(reveal.points[0], 60, 6100).map(point => project(...point));
        const height = Math.max(...ring.map(point => point.y)) - Math.min(...ring.map(point => point.y));
        campaignData.fog.steps.push({...reveal, op: 'cover'});
        return {frame, centre, ratio: height / frame.height,
          afterCover: campaign.startingFrame(campaignData, project, fog, {}, planet),
          knownAfterCover: fog.visible(campaignData.fog, start.lon, start.lat, 6100)};
    """)
    frame = result["frame"]
    centre = result["centre"]
    assert frame["x"] + frame["width"] / 2 == pytest.approx(centre["x"], abs=.5)
    assert frame["y"] + frame["height"] / 2 == pytest.approx(centre["y"], abs=.5)
    assert 0.4 < result["ratio"] < 0.8
    # Nothing known any more, and no token: the starting place, not the world.
    after = result["afterCover"]
    assert after["width"] < 100
    assert after["x"] + after["width"] / 2 == pytest.approx(centre["x"], abs=1)
    assert not result["knownAfterCover"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_present_frames_the_known_ground_never_the_whole_world():
    """QA116S round 7: on a world-scale map the players' view was almost all fog."""
    fog_path = json.dumps(str(WEB / "campaign-fog.js"))
    result = _run_campaign("""
        const fog = require(""" + fog_path + """);
        const project = (lon, lat) => ({x: (lon + 180) / .36, y: (90 - lat) / .36});
        const planet = {radius_km: 6100};
        const march = {op: 'reveal', kind: 'path', points: [[10, 5], [14, 6], [18, 9]], radius_km: 60};
        const party = {id: 'p', name: 'The party', lon: 18, lat: 9, reveal_km: 60, player_visible: true};
        const explored = {tokens: [party], fog: {enabled: true, steps: [
          {op: 'reveal', kind: 'circle', points: [[10, 5]], radius_km: 60}, march]}};
        const covered = {tokens: [party], fog: {enabled: true, steps: [
          march, {op: 'cover', kind: 'area', points: [[0, -10], [30, -10], [30, 20], [0, 20]]}]}};
        const off = {tokens: [party], fog: {enabled: false, steps: [march]}};
        // A region's sheet in the middle of the plate, the party at its west edge.
        const sheet = {left: 0.55, top: 0, width: 0.4, height: 1};
        const region = campaign.startingFrame({tokens: [], fog: {enabled: true, steps: [
          {op: 'reveal', kind: 'circle', points: [[18, 9]], radius_km: 60}]}}, project, fog, {}, planet, {sheet, least: 220});
        const beside = fog.svg(explored.fog, project, {sheet});
        const alone = fog.svg(explored.fog, project, {});
        return {explored: campaign.startingFrame(explored, project, fog, {}, planet),
          covered: campaign.startingFrame(covered, project, fog, {}, planet),
          off: campaign.startingFrame(off, project, fog, {}, planet),
          region, beside, alone, from: project(10, 5), to: project(18, 9), party: project(18, 9)};
    """)
    frame = result["explored"]
    assert frame is not None and frame["width"] < 100            # a few hundred km, not the world
    inside = lambda point, f: f["x"] <= point["x"] <= f["x"] + f["width"] and f["y"] <= point["y"] <= f["y"] + f["height"]
    assert inside(result["from"], frame) and inside(result["to"], frame)
    region = result["region"]                                    # on its sheet, not beside it
    assert region["width"] == 220 and region["x"] == pytest.approx(550) and region["height"] == 110
    assert "M550.0 0.0h400.0v500.0h-400.0z" in result["beside"] and "evenodd" not in result["alone"]
    covered = result["covered"]                                  # nothing known: the party token
    assert covered["width"] < 40 and inside(result["party"], covered)
    assert covered["x"] + covered["width"] / 2 == pytest.approx(result["party"]["x"], abs=1)
    assert result["off"] is None                                 # no fog: the whole map is known
