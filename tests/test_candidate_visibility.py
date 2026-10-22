"""Candidate counts shown in Create must match the cards an author receives."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.test_candidate_results_module import _run
from tests.test_neighbour_variations import fake_preview
from world.search import controlled_variations

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node exercises the browser modules")


def _variation_search(remembered):
    return _run(f"""
      const state={{candidateWorlds:[{{seed:101,label:'World A'}}],candidateCuration:{{}},
        compareSeeds:new Set(),candidateFilter:'all',candidateSort:'score',candidateSelected:101,
        candidateVariationOptions:{json.dumps(remembered)}}};
      const sent=[];
      const controller=candidateResults.create({{document,state,elements,generationSeedValue:()=>101,
        fetch:async(url,options)=>{{const body=JSON.parse(options.body);sent.push({{url,count:body.count,
            options:body.variation_options}});
          return {{ok:true,json:async()=>({{status:'completed',budget:body.count*2,pass_count:body.count,
            parent_seed:101,variation_kind:'neighbour',
            results:Array.from({{length:body.count}},(_,i)=>({{seed:101,choice_id:2147483648+i}}))}})}};}}}});
      controller.init();
      controller.search(24,101).then(()=>process.stdout.write(JSON.stringify({{sent,
        shown:state.candidateVariations.length,status:elements.scanStatusText.textContent}})));
    """)


@needs_node
def test_find_variations_asks_for_the_remembered_count_and_shows_every_card():
    chosen = {'axes': ['mountains'], 'strength': 2, 'ranking': 'fit', 'keep_disabled': True, 'count': 6}
    result = _variation_search(chosen)
    assert result['sent'] == [{'url': '/api/variations', 'count': 6,
                               'options': {key: value for key, value in chosen.items() if key != 'count'}}]
    assert result['shown'] == 6 and result['status'] == 'Exploring 6 variations of this world…'


@needs_node
def test_with_nothing_chosen_the_server_defaults_return_all_24_cards():
    result = _variation_search(None)
    assert result['sent'] == [{'url': '/api/variations', 'count': 24, 'options': {}}]
    assert result['shown'] == 24
    with patch('world.search._cached_preview', side_effect=fake_preview):
        answer = controlled_variations(7, {}, variation_options={})
    assert answer['result_count'] == 24 and len(answer['results']) == 24


@needs_node
@pytest.mark.parametrize('passed,shown,expected', [
    (12, 12, '12 of 36 passed required checks'),
    (11, 12, '11 of 36 passed required checks · 1 near miss'),
    (9, 12, '9 of 36 passed required checks · 3 near misses')])
def test_the_summary_distinguishes_checked_passed_and_shown(passed, shown, expected):
    source = textwrap.dedent(f"""
      const workspace=require({json.dumps(str(ROOT / 'web' / 'candidate-workspace.js'))});
      const values=new Map();
      const storage={{getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value),
        removeItem:key=>values.delete(key)}};
      const domain=workspace.create({{document:{{getElementById:()=>null}},state:{{}},storage}});
      process.stdout.write(JSON.stringify(domain.searchSummary({{budget:36,pass_count:{passed},
        results:Array.from({{length:{shown}}},(_,i)=>({{seed:i}}))}})));
    """)
    result = subprocess.run([NODE, '-e', source], capture_output=True, text=True, timeout=60, check=True)
    assert json.loads(result.stdout) == expected


def test_the_variations_route_asks_for_all_24_cards_by_default():
    from studio_routes.actions import post_variations
    with patch("world.search.controlled_variations",
               return_value={"results": [], "budget": 48}) as run:
        assert post_variations({"parent_seed": 7}, {}, {}).status == 200
    assert (run.call_args.kwargs["count"], run.call_args.kwargs["budget"]) == (24, 48)
