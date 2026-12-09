"""Executable search, rendering, and lifecycle contracts for candidates."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "candidate-results.js").as_posix()
    source = textwrap.dedent(f"""
        const candidateResults = require({json.dumps(module)});
        function node(id) {{
          const classes=new Set();
          return {{id,value:'',innerHTML:'',textContent:'',dataset:{{}},attributes:{{}},
            setAttribute(name,value){{this.attributes[name]=String(value);}},
            getAttribute(name){{return this.attributes[name]??null;}},
            removeAttribute(name){{delete this.attributes[name];}},
            focusCount:0,scrollCount:0,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              toggle(name,on){{if(on)classes.add(name);else classes.delete(name);}},
              contains:name=>classes.has(name)}},
            focus(){{this.focusCount+=1;}},
            scrollIntoView(){{this.scrollCount+=1;}},
            querySelector(){{return this.first||null;}},
          }};
        }}
        const ids=['brief-budget','candidate-search-summary','candidate-search-seed','brief-messages',
          'compare-grid','candidate-filter'];
        const controls=Object.fromEntries(ids.map(id=>[id,node(id)]));
        controls['brief-budget'].value='24';
        const first=node('first-result');
        const elements={{headerSeedInput:node('seed'),seedScanStatus:node('scan'),
          scanStatusText:node('scan-text'),seedGrid:node('grid'),
          compareCount:node('compare-count')}};
        elements.seedGrid.first=first;
        const document={{getElementById:id=>controls[id]||null}};
        function escapeHtml(value) {{return String(value).replaceAll('&','&amp;')
          .replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');}}
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_first_use_guidance_initializes_once_and_keeps_failed_search_recovery():
    result = _run(f"""
      const states=require({json.dumps((WEB / 'interaction-state.js').as_posix())});
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set()}};
      let renders=0;
      const controller=candidateResults.create({{document,state,elements,escapeHtml,
        fetch:()=>{{throw Error('Opening Candidates must not start a search');}},
        renderProductState:(host,model)=>{{renders++;host.innerHTML=states.markup(model);}}}});
      controller.init(); controller.init();
      const initialMarkup=elements.seedGrid.innerHTML;
      state.searchResult={{search_contract:{{conflicts:['Conflicting coast requirements']}}}};
      controller.render();
      process.stdout.write(JSON.stringify({{renders,first:initialMarkup,recovery:elements.seedGrid.innerHTML}}));
    """)
    assert result['renders'] == 2  # one init and one explicit result update
    assert 'Ready to search' in result['first']
    assert 'Nothing here yet' not in result['first'] and '<button' not in result['first']
    assert 'Review the brief' in result['recovery']
    assert 'Conflicting coast requirements' in result['recovery']


def _candidate(seed, score, *, hostile=False):
    suffix = '\"><script>bad()</script>' if hostile else ''
    return {
        "seed": seed,
        "preset": f"balanced{suffix}",
        "thumbnail": f"data:image/png;base64,{seed}{suffix}",
        "stats": {"continent_count": 2, "land_fraction_pct": 31},
        "metrics": {
            "largest_land_share": 0.42,
            "island_count": 7,
            "inland_sea_area_mkm2": 1.5,
            "major_continent_count": 2,
            "coast_complexity": 3.2,
        },
        "contract": {
            "score": score,
            "passed": True,
            "status": f"pass{suffix}",
            "checks": [{
                "scored": True,
                "passed": True,
                "label": f"Land{suffix}",
                "target": f"30%{suffix}",
            }],
        },
        "quality_score": score,
        "story_affordances": [f"A coast{suffix}"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cards_curation_and_comparison_share_one_render_owner():
    rows = [_candidate(22, 80, hostile=True), _candidate(11, 95)]
    result = _run(f"""
      const state={{candidateWorlds:{json.dumps(rows)},candidateCuration:{{}},
        compareSeeds:new Set(),candidateFilter:'all',candidateSort:'score',
        isScanning:false}};
      const calls={{saved:0,taste:0,product:[],disabled:[]}};
      const notes=['  Remember the western coast  ','Too fragmented'];
      const controller=candidateResults.create({{document,state,elements,
        escapeHtml,renderProductState:(host,model)=>calls.product.push(model),
        saveWorkspace:()=>{{calls.saved+=1;}},renderTaste:()=>{{calls.taste+=1;}},
        requestTextInput:async()=>notes.shift(),
        figure:(label,value)=>`<b>${{escapeHtml(label)}}:${{escapeHtml(value)}}</b>`,
        value:(number,suffix='')=>`${{number ?? '—'}}${{suffix}}`,
        rounded:number=>String(number),displayUnit:()=> '1.5 million km²',
        generationAction:()=>({{label:'Generate full world'}}),
        interactionState:{{setDisabled:(control,disabled,reason)=>
          calls.disabled.push([disabled,reason])}}}});
      controller.init();
      const visible=controller.render(state.candidateWorlds);
      controller.toggleCompare(11);
      controller.toggleCompare(22);
      Promise.resolve(controller.curate(11,'favorite')).then(async()=>{{
        await controller.curate(11,'note');
        await controller.curate(22,'reject');
        const selected=controller.renderCompare();
        process.stdout.write(JSON.stringify({{
          visible:visible.map(row=>row.seed),curation:state.candidateCuration,
          compare:Array.from(state.compareSeeds),selected:selected.map(row=>row.seed),
          grid:elements.seedGrid.innerHTML,comparison:controls['compare-grid'].innerHTML,
          names:state.candidateWorlds.map(row=>row.label||null),
          compareCount:elements.compareCount.textContent,calls}}));
      }});
    """)
    assert result["visible"] == [11, 22]
    assert result["curation"]["11"]["favorite"] is True
    assert result["curation"]["11"]["note"] == "Remember the western coast"
    assert result["curation"]["22"]["rejected"] is True
    assert result["curation"]["22"]["reason"] == "Too fragmented"
    assert result["compare"] == [11]
    assert result["selected"] == [11]
    assert result["compareCount"] == 1
    assert "<script>bad()" not in result["grid"]
    assert "<script>bad()" not in result["comparison"]
    assert "&lt;script&gt;bad()&lt;/script&gt;" in result["grid"]
    assert "Remember the western coast" in result["comparison"]
    assert result["calls"]["saved"] == 5
    assert result["calls"]["taste"] == 3
    # A card is a radio of one choice: a short name, no seed, and nothing
    # that builds -- building is step 4's.
    assert result["grid"].count('role="radio"') == 2
    assert 'class="candidate-pick"' in result["grid"]
    assert "candidate-generate" not in result["grid"]
    assert "#22" not in result["grid"] and "#11" not in result["grid"]
    assert "1 of 1 active checks passed" not in result["grid"]
    assert result["grid"].count('class="candidate-signature"') == 2
    assert "31% land coverage" in result["grid"]
    # The comparison is facts in rows, one column a candidate.
    assert "<table" in result["comparison"]
    assert result["comparison"].count('<th scope="col">') == 1
    assert "Major continents" in result["comparison"]
    assert "candidate-generate" not in result["comparison"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_search_uses_the_exact_contract_and_focuses_the_measured_answer():
    rows = [_candidate(101, 91)]
    result = _run(f"""
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',isScanning:false}};
      const calls={{requests:[],saved:0,announced:[],contract:0}};
      async function fetch(url,options){{calls.requests.push([url,JSON.parse(options.body)]);
        return {{ok:true,status:200,async json(){{return {{results:{json.dumps(rows)},
          budget:18,pass_count:7,messages:[{{level:'note',message:'Measured'}}]}};}}}};}}
      const controller=candidateResults.create({{document,state,elements,fetch,
        escapeHtml,generationInputs:()=>({{brief:{{thesis:'A measured world'}},
          overrides:{{rain:2,orbit:3}},planet_profile:'greenhouse',
          tectonic_intent:{{plates:[{{id:'p1',lat:1,lon:2}}]}}}}),
        generationSeedValue:()=>60613,renderCreateContract:()=>calls.contract+=1,
        buildTasteProfile:()=>({{influence:'balanced',liked:[],rejected:[]}}),
        saveWorkspace:()=>calls.saved+=1,renderTaste:()=>{{}},
        searchSummary:data=>`${{data.pass_count}} of ${{data.budget}} structures`,
        announce:(...args)=>calls.announced.push(args),
        renderProductState:()=>{{}},figure:()=>'',value:String,rounded:String,
        displayUnit:String,generationAction:()=>({{label:'Generate'}})}});
      controller.init();controller.search().then(data=>process.stdout.write(JSON.stringify({{
        data,calls,isScanning:state.isScanning,candidates:state.candidateWorlds.length,
        names:state.candidateWorlds.map(row=>row.label),view:state.candidateView,
        summary:controls['candidate-search-summary'].textContent,
        messages:controls['brief-messages'].innerHTML,
        scanHidden:elements.seedScanStatus.classList.contains('hidden'),
        scroll:elements.seedGrid.scrollCount,focus:first.focusCount}})));
    """)
    # The build's own structural inputs, as generationInputs gives them.
    assert result["calls"]["requests"] == [["/api/search", {
        "brief": {"thesis": "A measured world"},
        "count": 12,
        "budget": 24,
        "search_seed": 60613,
        "diversity_weight": 48,
        "width": 240,
        "height": 120,
        "overrides": {"rain": 2, "orbit": 3},
        "planet_profile": "greenhouse",
        "tectonic_intent": {"plates": [{"id": "p1", "lat": 1, "lon": 2}]},
        "taste_profile": {
            "influence": "balanced", "liked": [], "rejected": []},
        "memory_profile": "standard",
        "progressive": True,
    }]]
    assert result["calls"]["saved"] == 1
    assert result["calls"]["announced"][0][1] == "Your shortlist is ready"
    assert result["isScanning"] is False
    assert result["candidates"] == 1
    assert result["names"] == ["World A"]
    assert result["view"] == "matches"
    assert result["summary"] == "7 of 18 structures"
    assert "Measured" in result["messages"]
    assert result["scanHidden"] is True
    assert result["scroll"] == result["focus"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_progressive_results_keep_an_early_choice_and_names_at_completion():
    a, b, c = _candidate(11, 80), _candidate(22, 90), _candidate(33, 95)
    result = _run(f"""
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',isScanning:false}};
      const replies=[{{job_id:'j',status:'running',completed:1,budget:3,
        pass_count:1,results:[{json.dumps(a)}]}},
        {{job_id:'j',status:'running',completed:2,budget:3,pass_count:2,
          results:[{json.dumps(b)},{json.dumps(a)}]}},
        {{job_id:'j',status:'completed',completed:3,budget:3,pass_count:3,
          results:[{json.dumps(c)},{json.dumps(b)}]}}];
      const snapshots=[];let calls=0;
      const controller=candidateResults.create({{document,state,elements,
        fetch:async()=>({{ok:true,json:async()=>replies[calls++]}}),
        generationSeedValue:()=>7,generationInputs:()=>({{}}),
        pause:async()=>{{snapshots.push({{scanning:state.isScanning,
          seeds:state.candidateWorlds.map(x=>x.seed)}});
          state.candidateSelected=11;state.compareSeeds.add(11);
          state.candidateCuration['11']={{note:'Keep this coast'}};}},
        value:String,rounded:String,displayUnit:String,escapeHtml,
        renderProductState:()=>{{}}}});
      controller.init();controller.search(2).then(data=>
        process.stdout.write(JSON.stringify({{snapshots,calls,data,
          seeds:state.candidateWorlds.map(x=>x.seed),
          names:state.candidateWorlds.map(x=>x.label),selected:state.candidateSelected,
          compare:[...state.compareSeeds],focus:first.focusCount,
          scanning:state.isScanning}})));
    """)
    assert result['snapshots'][0] == {'scanning': True, 'seeds': [11]}
    assert result['snapshots'][1]['seeds'] == [22, 11]
    assert result['seeds'] == [33, 22, 11]
    assert result['names'] == ['World C', 'World B', 'World A']
    assert result['selected'] == 11 and result['compare'] == [11]
    assert result['calls'] == 3 and result['focus'] == 1
    assert result['scanning'] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_disposal_discards_a_late_search_result_and_pending_note():
    result = _run("""
      let resolveFetch;let resolveNote;
      const fetch=()=>new Promise(resolve=>{resolveFetch=resolve;});
      const note=new Promise(resolve=>{resolveNote=resolve;});
      const state={candidateWorlds:[{seed:5,metrics:{land:1}}],
        candidateCuration:{},compareSeeds:new Set(),candidateFilter:'all',
        candidateSort:'score',isScanning:false};
      const controller=candidateResults.create({document,state,elements,fetch,
        generationSeedValue:()=>7,generationInputs:()=>({}),
        requestTextInput:()=>note});
      controller.init();const pendingSearch=controller.search(6);
      const pendingNote=controller.curate(5,'note');controller.dispose();
      resolveFetch({ok:true,status:200,async json(){return {results:[{seed:99}]};}});
      resolveNote('late');
      Promise.all([pendingSearch,pendingNote]).then(values=>
        process.stdout.write(JSON.stringify({values,seeds:state.candidateWorlds.map(x=>x.seed),
          curation:state.candidateCuration,isScanning:state.isScanning,
          hidden:elements.seedScanStatus.classList.contains('hidden')})));
    """)
    assert result == {
        "values": [None, False],
        "seeds": [5],
        "curation": {},
        "isScanning": False,
        "hidden": True,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_waiting_view_recovers_after_failure_and_keeps_prior_results_during_rescan():
    result = _run("""
      const pending=[];
      const state={candidateWorlds:[],candidateCuration:{},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',isScanning:false};
      elements.seedGrid.innerHTML='No worlds yet';
      const controller=candidateResults.create({document,state,elements,escapeHtml,
        fetch:()=>new Promise(resolve=>pending.push(resolve)),
        generationSeedValue:()=>7,generationInputs:()=>({brief:{thesis:'An island world'}}),
        renderProductState:(host,model)=>host.innerHTML=model.title});
      controller.init();
      (async()=>{
        const first=controller.search();
        const waiting={busy:elements.seedGrid.getAttribute('aria-busy'),
          idle:elements.seedGrid.innerHTML.includes('No worlds yet'),
          heading:elements.seedGrid.innerHTML.includes('Finding worlds for your story')};
        pending.shift()({ok:false,status:503});await first;
        const failed={busy:elements.seedGrid.getAttribute('aria-busy'),
          title:elements.seedGrid.innerHTML,scanning:state.isScanning};
        const retry=controller.search();
        pending.shift()({ok:true,json:async()=>({results:[{seed:101,stats:{},metrics:{}}]})});
        await retry;
        const saved=elements.seedGrid.innerHTML;
        const rescan=controller.search();
        const retained=saved===elements.seedGrid.innerHTML;
        controller.dispose();
        pending.shift()({ok:true,json:async()=>({results:[{seed:999}]})});
        await rescan;
        process.stdout.write(JSON.stringify({waiting,failed,retained,
          seeds:state.candidateWorlds.map(row=>row.seed),
          busy:elements.seedGrid.getAttribute('aria-busy')}));
      })();
    """)
    assert result['waiting'] == {'busy': 'true', 'idle': False, 'heading': True}
    assert result['failed'] == {
        'busy': 'false', 'title': 'Candidate search did not finish', 'scanning': False}
    assert result['retained'] is True
    assert result['seeds'] == [101]
    assert result['busy'] == 'false'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_hard_matches_sort_first_and_misses_show_actual_counts_from_the_search_snapshot():
    match, miss = _candidate(11, 20), _candidate(22, 80)
    for row in [match, miss]:
        row['contract']['unapplied_cue_count'] = 0
    miss['contract'].update(passed=False, checks=[{
        'kind': 'count', 'mode': 'must', 'hard': True, 'scored': True,
        'passed': False, 'metric': 'major_continent_count', 'value': 5.0,
        'unit': '', 'label': 'Three continents',
        'target': 'exactly 3 major continents',
    }])
    result = _run(f"""
      const state={{candidateWorlds:{json.dumps([miss, match])},candidateCuration:{{}},
        compareSeeds:new Set(),candidateFilter:'all',candidateSort:'score',
        briefReading:{{conflict_count:7}}}};
      const controller=candidateResults.create({{document,state,elements,escapeHtml,
        figure:()=>'',value:String,rounded:String,displayUnit:String}});
      controller.init();const rows=controller.render(state.candidateWorlds);
      process.stdout.write(JSON.stringify({{seeds:rows.map(row=>row.seed),html:elements.seedGrid.innerHTML}}));
    """)
    assert result['seeds'] == [11, 22]
    # The fit line says it missed; its tip says what, and what was wanted.
    assert ('Must-have missed: Three continents measured 5 major continents; '
            'wanted exactly 3 major continents') in result['html']
    # A match meter in place of the red "1 check missed" stamp.
    assert 'candidate-match is-partial' in result['html'] and 'Near miss' in result['html']
    assert 'check missed' not in result['html']
    assert 'from your description not applied' not in result['html']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_card_uses_search_verdict_even_when_scored_checks_pass_or_are_absent():
    match, miss, unchecked = (_candidate(seed, 90) for seed in (101, 102, 103))
    miss["contract"]["passed"] = False
    unchecked["contract"].update(passed=False, checks=[])
    result = _run(f"""
      const state={{candidateWorlds:{json.dumps([match, miss, unchecked])},
        candidateCuration:{{}},compareSeeds:new Set(),candidateFilter:'all'}};
      const controller=candidateResults.create({{document,state,elements,escapeHtml,
        figure:()=>'',value:String,rounded:String,displayUnit:String}});
      controller.init();
      controller.render(state.candidateWorlds);
      process.stdout.write(JSON.stringify(elements.seedGrid.innerHTML));
    """)
    assert result.count(">Matches your brief</span>") == 1
    assert result.count(">Near miss</span>") == 2
    assert 'aria-label="Near miss: 1 of 1 checks"' in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_card_signatures_use_measured_geography_and_keep_unscored_checks_in_detail():
    rows = [_candidate(index, 100) for index in range(6)]
    rows[0]['metrics']['largest_land_share'] = .85
    rows[1]['metrics']['island_count'] = 40
    rows[2]['metrics'].update(island_count=40, coast_complexity=50)
    rows[3]['metrics']['inland_sea_area_mkm2'] = 4
    rows[4].update(metrics={}, stats={})
    rows[5]['metrics'].update(largest_land_share=None, island_count=None,
                              major_continent_count=None, coast_complexity=None,
                              inland_sea_area_mkm2=None)
    rows[5]['stats'] = {'land_fraction_pct': None}
    rows[1]['contract']['checks'].append({
        'scored': False, 'passed': False, 'label': 'An ancient rivalry'})
    result = _run(f"""
      const state={{candidateWorlds:{json.dumps(rows)},candidateCuration:{{}},compareSeeds:new Set()}};
      const controller=candidateResults.create({{document,state,elements,escapeHtml}});
      const cards=state.candidateWorlds.map(row=>controller.cardMarkup(row));
      process.stdout.write(JSON.stringify({{cards, detail:controller.fitSummary(state.candidateWorlds[1].contract)}}));
    """)
    expected = ['One dominant landmass', 'Many substantial islands', 'Broken coastlines',
                'Extensive inner seas', 'Geography not measured', 'Geography not measured']
    for index, (card, signature) in enumerate(zip(result['cards'], expected)):
        assert f'class="candidate-signature">{signature}</span>' in card
        assert ('candidate-match-judge' in card) is (index == 1)
        assert 'A coast' not in card  # narrative affordances stay in the detail panel
    assert '1 to judge' in result['detail']['text']
    assert 'An ancient rivalry' in result['detail']['detail']


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-brief', 'candidateResultsDomain', [
        ('setupCandidateResults', 'init', []),
        ('revealCandidateResults', 'reveal', []),
    ])
    assert_app_commands('create-candidates', 'candidateResultsDomain', [
        ('candidateCardMarkup', 'cardMarkup', [{'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('renderSeedGrid', 'render', ['sample-worlds']),
        ('toggleCompare', 'toggleCompare', [17]),
        ('curateCandidate', 'curate', [17, 'sample-action']),
        ('renderCompareGrid', 'renderCompare', []),
        ('clearCandidateComparison', 'clearComparison', []),
        ('resetCandidateFilter', 'resetFilter', []),
    ])


CHECKS = [
    {'id': 'range-1', 'kind': 'range', 'mode': 'must', 'hard': True, 'scored': True,
     'passed': True, 'metric': 'tropical_land_share', 'label': 'tropical',
     'target': '≥ 30%', 'low': 30, 'high': None, 'unit': '%', 'value': 34.123},
    {'id': 'range-2', 'kind': 'range', 'mode': 'prefer', 'hard': False, 'scored': True,
     'passed': False, 'metric': 'inland_sea_area_mkm2', 'label': 'inner sea',
     'target': '≥ 0.35M km²', 'low': 0.35, 'high': None, 'unit': 'M km²', 'value': 0.2},
    {'id': 'count-3', 'kind': 'count', 'mode': 'avoid', 'hard': True, 'scored': True,
     'passed': True, 'metric': 'major_continent_count',
     'label': 'exactly 1 major continent', 'target': 'not exactly 1 major continent',
     'low': 1, 'high': 1, 'unit': '', 'value': 1.0, 'gap': 0.0, 'aim': 1},
    {'id': 'unread-4', 'kind': 'unread', 'mode': 'avoid', 'hard': True, 'scored': False,
     'passed': None, 'metric': None, 'label': 'Avoid: dragons',
     'target': 'left to you', 'unit': '', 'value': None},
]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_check_row_says_must_prefer_or_avoid_what_was_measured_and_what_was_wanted():
    result = _run(f"""
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set()}};
      const controller=candidateResults.create({{document,state,elements,escapeHtml,
        value:(number,suffix='')=>`${{number}}${{suffix}}`}});
      const checks={json.dumps(CHECKS)};
      const preferred={{passed:true,status:'miss',score:0,checks:[checks[1],
        Object.assign({{}},checks[1],{{id:'range-5',label:'far apart'}})]}};
      process.stdout.write(JSON.stringify({{rows:checks.map(controller.checkRow),
        missed:controller.fitSummary(preferred)}}));
    """)
    must, prefer, avoid, unread = result['rows']
    # A must is the plain case; the line reads as a sentence, not a form.
    assert '<span>✓</span>tropical: 34.1%' in must and 'check-mode' not in must
    assert '<em>(you asked for ≥ 30%)</em>' in must and 'class="pass"' in must
    assert '<b class="check-mode">If possible:</b> inner sea: 0.2M km²' in prefer
    assert 'class="miss"' in prefer
    assert ': 1 major continent' in avoid and '<b class="check-mode">Avoid:</b>' in avoid
    assert '<em>(you asked for not exactly 1 major continent)</em>' in avoid
    # Unread words keep their own "Avoid:", said once, and are left to you.
    assert '<b class="check-mode">Avoid:</b> dragons' in unread
    assert 'Avoid: dragons' not in unread and 'measured' not in unread
    assert '<em>left to you</em>' in unread and 'class="unscored"' in unread
    assert 'data-check="range-1"' in must
    # Every must-have met but most preferences missed is not a fit.
    assert result['missed']['tone'] == 'review'
    assert result['missed']['text'] == '0 of 2 active checks passed'
    assert 'measured 0.2M km², wanted ≥ 0.35M km²' in result['missed']['detail']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_checks_left_out_for_want_of_an_ocean_are_said_where_the_checks_are_listed():
    """Land coverage "No oceans" or "Inland seas only" leaves out the land
    shape's continent checks (world/metrics.py LEFT_OUT_WITHOUT_OCEAN); the
    row that says so sits under the checks on the candidate and on Choose."""
    result = _run("""
      const state={candidateWorlds:[],candidateCuration:{},compareSeeds:new Set()};
      const controller=candidateResults.create({document,state,elements,escapeHtml,
        value:(number,suffix='')=>`${number}${suffix}`});
      process.stdout.write(JSON.stringify({
        row:controller.leftOutRow({checks:[],left_out:{band:'dry',
          reason:'No world ocean: the land is <one> mass.',
          labels:['Major continent variety (≥ 3 and ≤ 7)','No overwhelming landmass (≤ 82%)']}}),
        none:controller.leftOutRow({checks:[],left_out:null}),
        missing:controller.leftOutRow(undefined)}));
    """)
    row = result['row']
    assert row.startswith('<li class="left-out" data-checks-left-out="dry">')
    assert 'No world ocean: the land is &lt;one&gt; mass.' in row
    assert ('Left out: Major continent variety (≥ 3 and ≤ 7), '
            'No overwhelming landmass (≤ 82%).') in row
    assert result['none'] == '' and result['missing'] == ''


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_polls_carry_only_what_changed_and_keep_each_picture():
    a, b = _candidate(11, 80), _candidate(22, 90)
    a_changed = {key: value for key, value in a.items() if key != 'thumbnail'}
    a_changed['quality_score'] = 85
    replies = [
        {'job_id': 'j', 'status': 'queued', 'completed': 0, 'rev': 1,
         'order': [], 'results': []},
        {'job_id': 'j', 'status': 'running', 'completed': 1, 'rev': 3, 'budget': 3,
         'pass_count': 1, 'order': [11], 'results': [a]},
        {'job_id': 'j', 'status': 'running', 'completed': 2, 'rev': 4,
         'pass_count': 2, 'order': [22, 11], 'results': [b, a_changed]},
        {'job_id': 'j', 'status': 'completed', 'completed': 3, 'rev': 5,
         'pass_count': 2, 'order': [22, 11], 'results': [],
         'messages': [{'level': 'note', 'message': 'Measured'}]},
    ]
    result = _run(f"""
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',isScanning:false}};
      controls['brief-messages'].innerHTML='<p class="brief-message warning">Fell back</p>';
      const replies={json.dumps(replies)};const bodies=[];
      const controller=candidateResults.create({{document,state,elements,escapeHtml,
        fetch:async(url,options)=>{{bodies.push(JSON.parse(options.body));
          return {{ok:true,json:async()=>replies[bodies.length-1]}};}},
        pause:async()=>{{}},generationSeedValue:()=>7,collectBrief:()=>({{}}),
        value:String,rounded:String,displayUnit:String,renderProductState:()=>{{}}}});
      controller.init();controller.search().then(data=>process.stdout.write(JSON.stringify({{
        polls:bodies.slice(1),budget:data.budget,
        worlds:state.candidateWorlds.map(row=>[row.seed,row.thumbnail,row.quality_score]),
        messages:controls['brief-messages'].innerHTML}})));
    """)
    assert result['polls'] == [{'job_id': 'j', 'since': 1}, {'job_id': 'j', 'since': 3},
                               {'job_id': 'j', 'since': 4}]
    assert result['budget'] == 3
    assert result['worlds'] == [[22, b['thumbnail'], 90], [11, a['thumbnail'], 85]]
    # The search's messages join the brief's own; they do not replace them.
    assert 'Fell back' in result['messages'] and 'Measured' in result['messages']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_repeat_search_preserves_the_previous_set_and_failed_search_keeps_its_signature():
    workspace_module = (WEB / 'candidate-workspace.js').as_posix()
    result = _run(f"""
      (async()=>{{
      const workspace=require({json.dumps(workspace_module)});
      const state={{candidateWorlds:[{{seed:1,label:'World A'}}],candidateCuration:{{}},
        compareSeeds:new Set([1]),candidateSelected:1,candidateFilter:'all',candidateSort:'score',
        createCandidateBrief:'first inputs',searchResult:{{budget:24,brief:{{thesis:'Original'}}}}}};
      const history=workspace.create({{document,state}});history.save();
      let signature='second inputs';let failing=false;
      const controller=candidateResults.create({{document,state,elements,history,
        briefSignature:()=>signature,generationSeedValue:()=>60613,
        saveWorkspace:()=>history.save(),
        fetch:async()=>{{if(failing)throw Error('offline');return {{ok:true,json:async()=>({{
          results:[{{seed:2,label:'World B'}}],budget:24,status:'completed'}})}};}}}});
      controller.init();await controller.search();
      const newest=state.candidateSearchId;
      signature='third inputs';failing=true;await controller.search();
      const failed={{id:state.candidateSearchId,signature:state.createCandidateBrief,
        seeds:state.candidateWorlds.map(row=>row.seed),count:state.candidateSearchHistory.length}};
      history.restoreSearch('1');
      process.stdout.write(JSON.stringify({{newest,failed,previous:{{seed:state.candidateWorlds[0].seed,
        selected:state.candidateSelected,compare:[...state.compareSeeds],signature:state.createCandidateBrief}}}}));
      }})().catch(error=>{{process.stderr.write(error.stack);process.exitCode=1;}});
    """)
    assert result['newest'] == '2'
    assert result['failed'] == {'id': '2', 'signature': 'second inputs', 'seeds': [2], 'count': 2}
    assert result['previous'] == {'seed': 1, 'selected': 1, 'compare': [1], 'signature': 'first inputs'}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_progressive_repeat_keeps_the_complete_previous_set():
    workspace_module = (WEB / 'candidate-workspace.js').as_posix()
    result = _run(f"""
      (async()=>{{
        const workspace=require({json.dumps(workspace_module)});
        const state={{candidateWorlds:[{{seed:1}}],candidateCuration:{{}},compareSeeds:new Set([1]),
          candidateSelected:1,candidateFilter:'all',candidateSort:'score',
          createCandidateBrief:'original',searchResult:{{budget:24,status:'completed'}}}};
        const history=workspace.create({{document,state}});history.save();let calls=0;
        const controller=candidateResults.create({{document,state,elements,history,
          generationSeedValue:()=>17,briefSignature:()=> 'changed',pause:async()=>{{}},
          saveWorkspace:()=>history.save(),fetch:async()=>({{ok:true,json:async()=>++calls===1
            ? {{job_id:'repeat',status:'running',completed:1,budget:24,results:[{{seed:2}}]}}
            : {{job_id:'repeat',status:'failed',error:'offline',results:[]}}}})}});
        controller.init();await controller.search();
        const partial={{seed:state.candidateWorlds[0].seed,status:state.searchResult.status}};
        history.restoreSearch('1');
        process.stdout.write(JSON.stringify({{partial,previous:state.candidateWorlds[0].seed,
          selected:state.candidateSelected,signature:state.createCandidateBrief,
          count:state.candidateSearchHistory.length}}));
      }})().catch(error=>{{process.stderr.write(error.stack);process.exitCode=1;}});
    """)
    assert result['partial'] == {'seed': 2, 'status': 'failed'}
    assert result['previous'] == result['selected'] == 1
    assert result['signature'] == 'original' and result['count'] == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_search_again_is_a_new_search_and_a_chosen_card_does_not_steer_the_next():
    """The first search of a brief starts from the seed field, so a brief and
    a seed find the same twelve. Searching that brief again is a new search,
    from a fresh seed kept with its set. The seed field follows a chosen
    card for Build; that never becomes the next search's seed."""
    workspace_module = (WEB / 'candidate-workspace.js').as_posix()
    result = _run(f"""
      (async()=>{{
      const workspace=require({json.dumps(workspace_module)});
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score'}};
      const history=workspace.create({{document,state}});
      let field=60613;let signature='brief A';let fresh=900000;let calls=0;const sent=[];
      const controller=candidateResults.create({{document,state,elements,history,
        briefSignature:()=>signature,generationSeedValue:()=>field,
        freshSeed:()=>++fresh,saveWorkspace:()=>history.save(),
        fetch:async(url,options)=>{{const body=JSON.parse(options.body);
          sent.push(body.search_seed);calls+=1;
          return {{ok:true,json:async()=>({{status:'completed',budget:24,pass_count:2,
            search_seed:body.search_seed,
            results:[{{seed:calls*10+1}},{{seed:calls*10+2}}]}})}};}}}});
      controller.init();
      await controller.search();                       // brief A, seed 60613
      await controller.search();                       // again: fresh
      field=22;state.candidateSelected=22;             // a card chosen
      await controller.search();                       // again: fresh, not 22
      signature='brief B';                             // a new brief, card seed still in the field
      await controller.search();                       // first of B: 60613, not 22
      field=777;state.candidateSelected=null;          // a seed the author typed
      await controller.search();                       // first of (B, 777)
      await controller.search();                       // again: fresh
      process.stdout.write(JSON.stringify({{sent,
        kept:state.candidateSearchHistory.map(row=>[row.searchSeed,
          row.searchResult.search_seed,row.searchResult.field_seed])}}));
      }})().catch(error=>{{process.stderr.write(error.stack);process.exitCode=1;}});
    """)
    assert result['sent'] == [60613, 900001, 900002, 60613, 777, 900003]
    # Each set keeps the seed it was searched with and the seed field it
    # started from, so it can be searched again exactly.
    assert result['kept'] == [[60613, 60613, 60613], [900001, 900001, 60613],
                              [900002, 900002, 60613], [60613, 60613, 60613],
                              [777, 777, 777], [900003, 900003, 777]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shortlist_seed_follows_recorded_results_history_and_variation_kind():
    workspace_module = (WEB / 'candidate-workspace.js').as_posix()
    result = _run(f"""
      const workspace=require({json.dumps(workspace_module)});
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set()}};
      const controller=candidateResults.create({{document,state,elements,escapeHtml}});
      const history=workspace.create({{document,state,renderCandidates:()=>controller.render()}});
      controller.init();const note=controls['candidate-search-seed'];
      const initial={{hidden:note.hidden,text:note.textContent}};
      state.candidateWorlds=[{{seed:99}}];state.searchResult={{search_seed:0,field_seed:777}};
      controller.render();history.checkpoint();const zero=note.textContent;
      history.beginSearch({{kind:'matches'}});
      state.searchResult={{search_seed:1234,field_seed:777}};
      state.candidateSelected=99;elements.headerSeedInput.value='99';
      controller.render();history.checkpoint();const chosen=note.textContent;
      history.restoreSearch('1');const restored=note.textContent;
      state.candidateView='variations';state.candidateVariations=[{{seed:99,choice_id:101}}];
      state.variationResult={{variation_kind:'neighbour',parent_seed:99,search_seed:99}};
      controller.render();const parent={{text:note.textContent,title:note.title}};
      state.candidateVariations=[];controller.render();const emptyVariations=note.textContent;
      state.candidateVariations=[{{seed:99,choice_id:101}}];
      state.variationResult={{search_seed:'42'}};controller.render();const legacyMore=note.textContent;
      state.candidateView='matches';const invalid=[];
      for(const seed of [undefined,null,'',true,[],1.2,'<script>bad()</script>',Infinity]) {{
        state.searchResult={{search_seed:seed,field_seed:123}};controller.render();invalid.push(note.textContent);
      }}
      state.searchResult=null;controller.render();const legacyNoMetadata=note.textContent;
      state.candidateWorlds=[];controller.render();
      process.stdout.write(JSON.stringify({{initial,zero,chosen,restored,parent,emptyVariations,
        legacyNoMetadata,legacyMore,invalid,
        cleared:{{hidden:note.hidden,text:note.textContent}}}}));
    """)
    assert result['initial'] == result['cleared'] == {'hidden': True, 'text': ''}
    assert result['zero'] == result['restored'] == 'Search seed: 0'
    assert result['chosen'] == 'Search seed: 1234'
    assert result['parent'] == {
        'text': 'Parent world seed: 99',
        'title': 'Nearby variations keep this world seed and use their own recorded settings.'}
    # A shortlist without a recorded numeric seed simply shows none.
    assert result['legacyMore'] == ''
    assert result['emptyVariations'] == 'Search seed: 0'
    assert result['legacyNoMetadata'] == ''
    assert result['invalid'] == [''] * 8


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_24_more_start_after_the_last_name_a_progressive_twelve_holds():
    """A progressive search names a match when it first passes, so the final
    twelve can hold World P; 24 more whose parent is not among the cards
    used to start at World M and named a second World P."""
    result = _run("""
      const letters='ABCDEFGHIJKP';
      const twelve=Array.from(letters,(letter,i)=>({seed:100+i,label:`World ${letter}`}));
      const state={candidateWorlds:twelve,candidateCuration:{},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',candidateSelected:101};
      const controller=candidateResults.create({document,state,elements,
        generationSeedValue:()=>101,
        fetch:async()=>({ok:true,json:async()=>({status:'completed',budget:24,pass_count:24,
            parent_seed:999,search_seed:999,variation_kind:'neighbour',
            results:Array.from({length:24},(_,i)=>({seed:999,choice_id:2147483648+i}))})})});
      controller.init();controller.search(24,999).then(()=>process.stdout.write(JSON.stringify({
        labels:state.candidateVariations.map(row=>row.label)})));
    """)
    assert result['labels'][:2] == ['World Q', 'World R']
    assert not {'World P', 'World A'} & set(result['labels'])
    assert len(set(result['labels'])) == 24


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_24_variations_are_named_after_their_card_and_never_repeat_a_name():
    result = _run("""
      const twelve=Array.from({length:12},(_,i)=>({seed:100+i,label:`World ${String.fromCharCode(65+i)}`}));
      twelve[1].name = twelve[1].label = 'Eofordal';
      const state={candidateWorlds:twelve,candidateCuration:{},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score',candidateSelected:101};
      const sent=[];
      const controller=candidateResults.create({document,state,elements,
        generationSeedValue:()=>101,
        fetch:async(url,options)=>{sent.push([url,JSON.parse(options.body).parent_seed]);
          return {ok:true,json:async()=>({status:'completed',budget:24,pass_count:24,
            parent_seed:101,search_seed:101,variation_kind:'neighbour',
            results:Array.from({length:24},(_,i)=>({seed:101,name:'Eofordal',choice_id:2147483648+i}))})};}});
      controller.init();controller.search(24,101).then(()=>process.stdout.write(JSON.stringify({
        sent,labels:state.candidateVariations.map(row=>row.label),view:state.candidateView,
        status:elements.scanStatusText.textContent,record:state.variationResult})));
    """)
    assert result['sent'] == [['/api/variations', 101]]
    assert result['view'] == 'variations'
    assert result['labels'] == [f'Eofordal·{index}' for index in range(1, 25)]
    assert result['status'] == 'Exploring 24 variations of this world…'
    assert result['record']['search_seed'] == 101



@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_card_that_passes_every_measure_still_shows_what_is_left_to_judge():
    row = _candidate(17, 100)
    row['contract'].update(passed=True, fully_evaluated=False, review_required_count=1)
    row['contract']['checks'].append({'scored': False, 'passed': None, 'hard': False,
                                     'label': 'A smooth coast'})
    result = _run(f"""
      const state={{candidateWorlds:[{json.dumps(row)}],candidateCuration:{{}},compareSeeds:new Set()}};
      const controller=candidateResults.create({{document,state,elements,escapeHtml}});
      process.stdout.write(JSON.stringify({{html:controller.cardMarkup(state.candidateWorlds[0])}}));
    """)
    assert 'candidate-match is-full' in result['html'] and '1 to judge' in result['html']
    assert '1 left for you to judge' in result['html'] and 'A smooth coast' in result['html']
    assert 'check missed' not in result['html']


@pytest.mark.skipif(not NODE, reason='node is required to exercise browser modules')
def test_native_comparison_localizes_live_without_changing_authored_names_or_focus():
    result = _run(r"""
      const fs=require('fs');
      const ui=require('./web/interface-language.js');
      const catalogs=Object.fromEntries(ui.LANGUAGES.map(language=>[language,
        ui.catalog(JSON.parse(fs.readFileSync('./web/locales/'+language+'.json','utf8')),language)]));
      let language='en';
      globalThis.AtlasInterfaceLanguage={t:(key,values)=>ui.message(catalogs[language],key,values)};
      const events=new Map();
      document.defaultView={
        addEventListener:(name,handler)=>events.set(name,handler),
        removeEventListener:(name,handler)=>{if(events.get(name)===handler)events.delete(name);}
      };
      const table=controls['compare-grid'];let markup='';let buttons=[];let restores=0;
      Object.defineProperty(table,'innerHTML',{get:()=>markup,set:value=>{
        markup=value;buttons=[];
        for(const match of value.matchAll(/<button[^>]*class="([^"]*)"[^>]*data-seed="([^"]*)"/g)){
          const button=node('button');button.dataset.seed=match[2];
          for(const kind of match[1].split(' '))button.classList.add(kind);
          button.focus=options=>{document.activeElement=button;if(options?.preventScroll)restores++;};
          buttons.push(button);
        }
      }});
      table.contains=element=>buttons.includes(element);
      table.querySelectorAll=selector=>buttons.filter(button=>button.classList.contains(selector.slice(1)));
      const worlds=[{seed:1,label:'Quick',preset:'balanced',thumbnail:'data:image/png;base64,x',
        stats:{continent_count:4},metrics:{major_continent_count:4,largest_land_share:.8},
        contract:{checks:[{scored:true,passed:true}]}},
        {seed:2,label:'Name <author>',preset:'balanced',stats:{continent_count:3},metrics:{major_continent_count:3}}];
      const original=JSON.stringify(worlds);
      const state={candidateWorlds:worlds,candidateCuration:{},compareSeeds:new Set([1,2]),candidateCompareOpen:true};
      const controller=candidateResults.create({document,state,escapeHtml,
        value:(number,unit='')=>number==null?'—':number+unit,
        detailFor:world=>world.seed===1?{metrics:{major_continent_count:2,largest_land_share:.4},
          contract:{checks:[{scored:true,passed:true}]}}:null,
        selectedTier:()=> 'quick'}).init();
      controller.init();controller.renderCompare();
      const focused=table.querySelectorAll('.compare-pick')[0];focused.focus();
      const rows=[];
      for(const chosen of ui.LANGUAGES){
        language=chosen;events.get('atlas:interface-language-changed')();
        const messages=catalogs[chosen],tier=messages.Quick;
        rows.push({language:chosen,markup:table.innerHTML,
          expected:{label:ui.message(messages,'{tier} structural fit',{tier}),
            continents:ui.message(messages,'{tier} major continents',{tier}),
            largest:ui.message(messages,'{tier} largest landmass',{tier}),
            inspect:ui.message(messages,'Inspect at {tier} detail',{tier}),
            unchecked:messages['Not checked'],
            fit:ui.message(messages,'{passed} of {total} active checks passed',{passed:1,total:1}),
            tip:messages['A quick preview at the size you chose; the finished world is checked again once it is built.']},
          focus:document.activeElement?.dataset.seed,
          focusKind:document.activeElement?.classList.contains('compare-pick')});
      }
      const activeEvents=events.size;
      controller.dispose();
      process.stdout.write(JSON.stringify({rows,restores,activeEvents,remainingEvents:events.size,
        unchanged:JSON.stringify(worlds)===original}));
    """)
    assert [row['language'] for row in result['rows']] == ['en', 'de', 'fr', 'es', 'pt', 'pl']
    for row in result['rows']:
        for text in row['expected'].values():
            assert text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;') in row['markup']
        assert '<span>Quick</span>' in row['markup']
        assert '<span>Name &lt;author&gt;</span>' in row['markup']
        assert row['focus'] == '1' and row['focusKind']
    assert result['restores'] >= 5
    assert result['activeEvents'] == 1 and result['remainingEvents'] == 0
    assert result['unchanged']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_starred_worlds_stay_through_a_new_search_of_the_same_brief_only():
    """"Generation limbo": a search again used to drop the world that came
    close. A starred card stays beside the new matches while the brief is
    unchanged; a changed brief would build it differently, so it does not."""
    workspace_module = (WEB / 'candidate-workspace.js').as_posix()
    result = _run(f"""
      (async()=>{{
      const workspace=require({json.dumps(workspace_module)});
      const state={{candidateWorlds:[],candidateCuration:{{}},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score'}};
      const history=workspace.create({{document,state}});
      let signature='brief A';let calls=0;
      const controller=candidateResults.create({{document,state,elements,history,
        briefSignature:()=>signature,generationSeedValue:()=>60613,
        saveWorkspace:()=>history.save(),
        fetch:async()=>{{calls+=1;return {{ok:true,json:async()=>({{status:'completed',budget:24,
          results:[{{seed:calls*10+1}},{{seed:calls*10+2}}]}})}};}}}});
      controller.init();
      await controller.search();
      state.candidateCuration['12']={{favorite:true}};
      state.candidateCuration['11']={{favorite:true,rejected:true}};
      await controller.search();
      const kept=state.candidateWorlds.map(row=>[row.seed,row.label]);
      signature='brief B';
      await controller.search();
      process.stdout.write(JSON.stringify({{kept,changed:state.candidateWorlds.map(row=>row.seed)}}));
      }})().catch(error=>{{process.stderr.write(error.stack);process.exitCode=1;}});
    """)
    # The starred World B stays after the new pair; its name was taken, so
    # it gets a numeral. A rejected card does not come along.
    assert result['kept'] == [[21, 'World A'], [22, 'World B'], [12, 'World B II']]
    assert result['changed'] == [31, 32]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_after_three_searches_the_step_offers_drawing_or_importing_until_not_now():
    result = _run("""
      (async()=>{
      const hint=node('candidate-shape-hint');hint.hidden=true;
      let onHint=null;hint.addEventListener=(type,handler)=>{onHint=handler;};
      controls['candidate-shape-hint']=hint;
      const opened=[];
      globalThis.AtlasCreateWorkspaceController={chooseSegment:path=>opened.push(path)};
      const state={candidateWorlds:[],candidateCuration:{},compareSeeds:new Set(),
        candidateFilter:'all',candidateSort:'score'};
      let calls=0;
      const controller=candidateResults.create({document,state,elements,
        briefSignature:()=>'brief',generationSeedValue:()=>7,
        fetch:async()=>{calls+=1;return {ok:true,json:async()=>({status:'completed',budget:24,
          results:[{seed:calls}]})};}});
      controller.init();
      const shown=[];
      for (let i=0;i<3;i+=1) {await controller.search();shown.push(!hint.hidden);}
      state.candidateCompareOpen=true;controller.syncShapeHint();const inCompare=!hint.hidden;
      state.candidateCompareOpen=false;controller.syncShapeHint();
      const button={dataset:{shapeHint:'draw'}};
      onHint({target:{closest:()=>button}});
      const afterDraw=!hint.hidden;
      await controller.search();
      process.stdout.write(JSON.stringify({shown,inCompare,opened,afterDraw,later:!hint.hidden}));
      })().catch(error=>{process.stderr.write(error.stack);process.exitCode=1;});
    """)
    assert result['shown'] == [False, False, True]
    assert result['inCompare'] is False
    assert result['opened'] == ['draw']
    assert result['afterDraw'] is False and result['later'] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_german_candidate_fit_explains_its_counts_without_translating_the_authors_label():
    result = _run(f"""
      const language = require({json.dumps(str(WEB / 'interface-language.js'))});
      const messages = language.catalog(require({json.dumps(str(WEB / 'locales' / 'de.json'))}), 'de');
      globalThis.AtlasInterfaceLanguage = {{t:(key, values) => language.message(messages, key, values)}};
      const controller = candidateResults.create({{document, state:{{}}, elements, escapeHtml}});
      const check = {{kind:'count', mode:'must', hard:true, scored:true, passed:false,
        label:'My three shores', target:'≥ 3', metric:'major_continent_count', value:2}};
      const contract = {{passed:false, checks:[check], review_required_count:1}};
      process.stdout.write(JSON.stringify({{row:controller.checkRow(check),
        detail:controller.fitSummary(contract).detail}}));
    """)
    assert '2 Großkontinente' in result['row']
    assert 'My three shores' in result['detail']
    assert '2 Großkontinente' in result['detail']
    for fragment in ('Must-have missed', 'measured ', 'wanted ', 'left for you to judge', 'Must:'):
        assert fragment not in result['detail']
