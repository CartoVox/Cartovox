"""Behavior-preserving frontend Campaign domain extraction."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_campaign(script):
    module = (WEB / "campaign.js").as_posix()
    source = textwrap.dedent(f"""
        const campaign = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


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
    assert len(result["added"]) == 28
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
        "centre": [0, 0],
        "clamped": [-180, -90],
    }


def test_campaign_loads_after_travel_and_before_app_with_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert index.index('src="travel.js"') < index.index('src="campaign.js"')
    assert index.index('src="campaign.js"') < index.index('src="app.js"')
    assert "const campaignDomain = window.AtlasCampaign.create({" in app
    for name, owner in (
        ("activeCampaign", "active"),
        ("loadCampaigns", "load"),
        ("renderCampaignLinks", "renderLinks"),
        ("setCampaignPlayerMode", "setPlayerMode"),
        ("restorePlayerMode", "restorePlayerMode"),
        ("saveTravelRouteToCampaign", "saveTravelRoute"),
        ("saveActiveRegionToCampaign", "saveActiveRegion"),
        ("setupCampaignStudio", "init"),
    ):
        assert f"function {name}" in app
        assert f"campaignDomain.{owner}" in app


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
