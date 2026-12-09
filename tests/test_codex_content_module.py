"""Behavior-preserving Codex content and author-action extraction."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_canon_page_has_readable_titles_preserves_authored_markdown_and_scopes_return_link():
    result = _run(r"""
      const state = {activeWorldId:'world-a', canonPlace:{worldId:'world-a',
        subject:'Old Well'}};
      const controller = content.create({document:{}, state});
      const lore = {author_notes:{
        'q-internal-1':'The guild maintains the cisterns.',
        'why-here-internal':'# Pilgrimage ground\n\n## Rules\nNobody owns the water.\n\n```md\n# Literal example\n```',
      }, author_questions:[{question:'Who controls the water?',realm_name:'Vale',
        override_target:{note_slug:'q-internal-1'}}]};
      const page = controller.notes(lore);
      state.activeWorldId = 'world-b';
      return {page, other:controller.notes(lore), empty:controller.notes({})};
    """)
    assert "## Vale: Who controls the water?" in result["page"]
    assert "## Pilgrimage ground\n\n### Rules" in result["page"]
    assert "```md\n# Literal example\n```" in result["page"]
    assert "q-internal-1" not in result["page"]
    assert "#atlas-canon-place" in result["page"]
    assert "#atlas-canon-place" not in result["other"]
    assert "Choose a question to answer" in result["empty"]


def _run(script):
    module = (WEB / "codex-content.js").as_posix()
    source = textwrap.dedent(f"""
        const content = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_religions_is_a_linked_page_and_cultures_no_longer_hold_creatures():
    result = _run(r"""
      const controller = content.create({document:{}, state:{activeWorldId:'w'},
        authoredLore: () => ({entries:[{id:'lore1', title:'Fen hound',
          category:'creature', category_label:'Creature or species',
          scope:{kind:'world'}}]})});
      return {
        religions: controller.religions({religions:[{id:'faith_tide',
          name:'Tidekeepers', description:'They keep the tides hours.'}]}),
        cultures: controller.cultures({cultures:[]}),
      };
    """)
    assert result["religions"].lstrip().startswith("# Religions")
    assert "## [[Tidekeepers]]" in result["religions"]
    assert "They keep the tides hours" in result["religions"]
    assert "The faiths of this world" in result["religions"]
    assert "Fen hound" not in result["cultures"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_realms_page_reads_authored_government_choices_and_escapes_origin_text():
    result = _run(r"""
      const controller = content.create({document:{}});
      const realm = {id:'realm_1',name:'Refuge',capital:'Haven',culture_name:'Islanders',
        government_type:'Fishing Guild Council',government:{origin:'custom'},
        government_design:{display_rows:[{label:'Origin story',value:'Exiles <img src=x onerror=alert(1)>\nA new home.'},
          {label:'Values',value:'Openness, Collective duty'}]}};
      return controller.realms({realms:[realm]}, {});
    """)
    assert "Government design" in result and "Openness, Collective duty" in result
    assert "&lt;img src=x onerror=alert(1)&gt;<br>A new home." in result
    assert "<img src=x" not in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_codex_content_lifecycle_is_idempotent_and_explicit():
    result = _run("""
      const controller = content.create({document:{}});
      const before = controller.isInitialized();
      const first = controller.init(), second = controller.init();
      const during = controller.isInitialized();
      controller.dispose(); controller.dispose();
      return {before, during, after:controller.isInitialized(),
        same:first === controller && second === controller,
        lifecycle:['init','render','dispose'].every(
          name => typeof controller[name] === 'function')};
    """)
    assert result == {
        "before": False, "during": True, "after": False,
        "same": True, "lifecycle": True,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_sparse_fields_stay_unset_and_trade_page_uses_an_author_prompt():
    result = _run("""
      const controller = content.create({document:{}});
      const record = {currency_system:'Not generated — author decides',
        field_status:{currency_system:'unset'}};
      return {
        value:controller.loreFieldValue(record, 'currency_system'),
        page:controller.trade({trade:record}),
      };
    """)
    assert result["value"] is None
    assert "Author prompt" in result["page"]
    assert "Not generated" not in result["page"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_author_question_map_handoff_uses_saved_focus_and_feature_identity():
    result = _run("""
      const calls = [];
      const state = {activeWorldData:{lore:{author_questions:[{
        id:'question_1', map_focus:{lat:12.5, lon:-7.25,
          feature_id:'feature_9'},
      }]}}, loreMapData:{features:[{id:'feature_9'}]}};
      const controller = content.create({document:{}, state,
        async loadWorldExploration(){calls.push('load');},
        setLoreOverlayEnabled(value){calls.push(['overlay', value]);},
        focusWorldMapCoordinate(lat, lon, view, open){
          calls.push(['focus', lat, lon, view, open]);
        },
        openLoreFeature(id){calls.push(['feature', id]);},
        requestAnimationFrame(callback){calls.push('frame'); callback();},
      });
      return controller.showQuestionOnMap('question_1').then(() => calls);
    """)
    assert result == [
        "load", ["overlay", True], ["focus", 12.5, -7.25, "relief", False],
        "frame", ["feature", "feature_9"],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lock_name_persists_stable_identity_then_refreshes_both_surfaces():
    result = _run("""
      const calls = [], state = {activeWorldId:'world one',
        activeWorldData:{name:'World', names_revision:'read-1'}};
      const controller = content.create({document:{}, state,
        async fetch(url, options) {
          calls.push(['request', url, options.method, JSON.parse(options.body)]);
          return {ok:true, async json(){return {};}};
        },
        async refreshWorldData(){calls.push('refresh');},
        renderActiveCodexView(){calls.push('codex');},
        renderWorldDashboard(world){calls.push(['dashboard', world.name]);},
      });
      return controller.lockName('realm_7', 'The Copper Crown').then(() => ({
        calls, view:state.activeCodexView,
      }));
    """)
    assert result == {
        "calls": [
            ["request", "/api/worlds/world%20one/names", "PATCH", {
                "entity_id": "realm_7", "selected": "The Copper Crown",
                "locked": True, "revision": "read-1",
            }],
            "refresh", "codex", ["dashboard", "World"],
        ],
        "view": "names",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_naming_page_escapes_choices_and_builds_only_unlocked_high_batch():
    result = _run("""
      const state = {nameBatchSuggestions:[]};
      const controller = content.create({document:{}, state,
        escapeHtml:value => String(value).replaceAll('<', '&lt;')});
      const document = controller.namesDocument({summary:{name_registry:{records:[{
        id:'realm_1', type:'realms', scope:'major', feature_id:'C1',
        canonical:'Unsafe <name>', status:'generated', gloss:'A & B',
        conflicts:[{severity:'high', name:'Other'}],
        alternatives:[{name:'Safe <choice>', gloss:'Clear'}],
      }], audit:{total:1, high_conflicts:1}}}});
      return {document, batch:state.nameBatchSuggestions};
    """)
    markdown = result["document"]["markdown"]
    actions = result["document"]["actions"]
    assert "Unsafe &lt;name>" in markdown
    assert "Safe &lt;choice>" in markdown
    assert "Unsafe <name>" not in markdown
    assert 'href="#atlas-action-' in markdown
    assert "data-ui-action" not in markdown
    assert "data-name-suggestion" not in markdown
    assert "\n    <details" not in markdown
    assert {
        "uiAction": "preview-name", "entityId": "realm_1",
        "nameSuggestion": "Safe <choice>",
    } in actions
    assert {"uiAction": "apply-name-batch"} in actions
    assert result["batch"] == [{
        "entity_id": "realm_1", "selected": "Safe <choice>",
        "current": "Unsafe <name>", "scope": "major",
    }]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('compendium-content', 'codexContentDomain', [
        ('setupCodexContent', 'init', []),
        ('showAuthorQuestionOnMap', 'showQuestionOnMap', ['sample-questionId']),
        ('openAuthorQuestionEditor', 'openQuestionEditor', ['sample-questionId']),
        ('applySuggestedNameBatch', 'applySuggestedNameBatch', []),
        ('lockName', 'lockName', ['sample-entityId', 'sample-suggested']),
    ])


def test_codex_content_owns_name_routes_and_no_browser_listener():
    source = (WEB / "codex-content.js").read_text(encoding="utf-8")
    assert "'names/batch'" in source
    assert "'names'" in source
    assert "async function saveNames(" in source
    assert "const request = context.fetch" in source
    assert ".addEventListener(" not in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_stale_name_keeps_the_draft_and_requires_an_explicit_retry():
    result = _run("""
      return (async () => {
        const state = {activeWorldId:'a',activeWorldData:{names_revision:'read-1'}};
        const sent=[], forms=[], notices=[], refreshes=[];
        const controller=content.create({document:{},state,
          requestTextInput:async options=>{forms.push(options);return {value:'My Haven',second:'my meaning'};},
          fetch:async (url,options)=>{sent.push(JSON.parse(options.body));return sent.length===1
            ? {ok:false,status:409,json:async()=>({error:'Names changed'})}
            : {ok:true,json:async()=>({revision:'saved-3'})};},
          refreshWorldData:async options=>{refreshes.push(options ?? null);
            state.activeWorldData.names_revision='read-2';},
          announceInteraction:(...args)=>notices.push(args)});
        const first=await controller.lockName('cities:C1');
        const held=JSON.parse(JSON.stringify(state.nameEditDrafts));
        const count=sent.length;
        await controller.lockName('cities:C1');
        return {first,held,count,sent,forms,remaining:state.nameEditDrafts,notices,refreshes};
      })();
    """)
    assert result['first'] is None and result['count'] == 1
    assert list(result['held'].values()) == [{'selected':'My Haven','meaning':'my meaning'}]
    assert [row['revision'] for row in result['sent']] == ['read-1','read-2']
    assert result['forms'][1]['initial'] == 'My Haven'
    assert result['forms'][1]['second']['initial'] == 'my meaning'
    assert result['remaining'] == {}
    # The refused save reads the newer names; the window that saved them
    # redraws the atlas lettering, not this one.
    assert result['refreshes'][0] == {'redrawLabels': False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_open_name_dialog_stays_bound_to_its_world_and_revision():
    result = _run("""
      return (async()=>{
        const state={activeWorldId:'a',activeWorldData:{names_revision:'a1'}};
        let requests=0;
        const controller=content.create({document:{},state,
          requestTextInput:async()=>{state.activeWorldId='b';state.activeWorldData={names_revision:'b1'};return 'Draft for A';},
          fetch:async()=>{requests++;return {ok:true,json:async()=>({})};}});
        await controller.lockName('cities:C1');
        return {requests,drafts:state.nameEditDrafts};
      })();
    """)
    assert result['requests'] == 0
    assert result['drafts'] == {'["a","cities:C1"]':{'selected':'Draft for A','meaning':''}}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_meaning_edit_uses_revision_from_before_the_dialog_and_keeps_a_failed_draft():
    result = _run("""
      return (async()=>{
        const record={id:'cities:C1',canonical:'Old Haven',status:'locked',gloss:'old meaning'};
        const state={activeWorldId:'a',activeWorldData:{names_revision:'old',name_registry:{records:[record]}}};
        const sent=[];
        const controller=content.create({document:{},state,
          requestTextInput:async()=>{state.activeWorldData.names_revision='new';return 'my draft meaning';},
          fetch:async(url,options)=>{sent.push(JSON.parse(options.body));return {ok:false,status:409,json:async()=>({error:'Names changed'})};}});
        await controller.editNameMeaning('cities:C1');
        return {sent,drafts:state.nameMeaningDrafts};
      })();
    """)
    assert result['sent'][0]['revision'] == 'old'
    assert result['sent'][0]['selected'] == 'Old Haven'
    assert result['drafts'] == {'["a","cities:C1"]':'my draft meaning'}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_overview_previews_three_different_kinds_of_question():
    result = _run("""
      const controller = content.create({document:{}});
      const lore = {world_name:'W', realms:[{id:'a',name:'A'},{id:'b',name:'B'},{id:'c',name:'C'},{id:'d',name:'D'}]};
      const q = (realm, kind) => ({id:`decision_${realm}_${kind}`, realm_id:realm, realm_name:realm.toUpperCase(),
        question:`${kind} of ${realm}?`, why_now:'', dimensions:[], measured_evidence:[], map_focus:{}, related_entities:[]});
      const questions = [q('a','water'), q('b','water'), q('c','water'), q('a','frontier'), q('b','exchange'), q('d','water'), q('c','power')];
      const preview = controller.previewQuestions(questions, lore).map(row => row.id);
      // With one realm only, the preview still fills to three with what there is.
      const single = controller.previewQuestions([q('a','water'), q('a','frontier'), q('a','power')], lore).map(row => row.id);
      return {preview, single};
    """)
    assert result["preview"] == ["decision_a_water", "decision_b_exchange", "decision_c_power"]
    assert result["single"] == ["decision_a_water"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_inline_answer_awaits_save_keeps_failed_draft_and_can_retry():
    result = _run("""
      return (async () => {
        const input = {value:'The water wardens answer to the pilgrims.'};
        const status = {textContent:''};
        const form = {dataset:{answerBase:''}, setAttribute(){}, removeAttribute(){},
          querySelector:s => s === '[data-author-answer-text]' ? input : status,
          querySelectorAll:()=>[]};
        let answered = false, finish, calls = 0;
        const card = {querySelector:()=>form, classList:{add(){answered=true;}}};
        const document = {querySelector:()=>({closest:()=>({closest:()=>card})})};
        const state = {activeWorldData:{lore:{author_questions:[{id:'water'}]}}};
        const controller = content.create({document,state,
          saveNote:()=>{calls++; return new Promise(resolve=>{finish=resolve;});}});
        const saving = controller.handleInlineAnswer('save','water');
        await controller.handleInlineAnswer('save','water');
        const pending = {message:status.textContent, answered, calls, readOnly:input.readOnly};
        finish({ok:false,error:'Disk write failed'}); await saving;
        const failed = {message:status.textContent, answered, text:input.value, readOnly:input.readOnly};
        const retry = controller.handleInlineAnswer('save','water');
        finish({ok:true}); await retry;
        return {pending, failed, saved:status.textContent, answered};
      })();
    """)
    assert result["pending"] == {"message": "Saving…", "answered": False, "calls": 1, "readOnly": True}
    assert result["failed"]["answered"] is False
    assert result["failed"]["readOnly"] is False
    assert "Not saved." in result["failed"]["message"]
    assert "Disk write failed" in result["failed"]["message"]
    assert result["failed"]["text"] == "The water wardens answer to the pilgrims."
    assert result["answered"] is True and result["saved"].startswith("Saved with the world")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_answered_question_waits_for_its_saved_answer_then_opens_on_it():
    """After a reload the saved answers arrive after the page: until then
    the action waits and opens nothing, then says Edit answer and opens the
    saved text, and its save names that text as the one it replaces."""
    result = _run("""
      return (async () => {
        const question = {id:'water', question:'Who keeps the well?',
          override_target:{note_slug:'q-water'}};
        const state = {activeWorldId:'one', activeWorldData:{lore:{author_questions:[question]}}};
        const textarea = {value:'', focus(){}, setSelectionRange(){}};
        const status = {textContent:''};
        const made = [];
        const link = {attrs:{href:'#atlas-question-edit-water'}, textContent:'',
          getAttribute(name){ return this.attrs[name]; },
          setAttribute(name, value){ this.attrs[name] = value; },
          removeAttribute(name){ delete this.attrs[name]; },
          closest:selector => selector === '.author-question-actions' ? actions : card};
        const card = {classes:new Set(), form:null,
          querySelector:() => card.form,
          classList:{toggle(name, on){ on ? card.classes.add(name) : card.classes.delete(name); },
                     add(name){ card.classes.add(name); }}};
        const actions = {closest:() => card,
          insertAdjacentElement(_where, element){ card.form = element; element.isConnected = true; }};
        const host = {querySelectorAll:() => [link]};
        const document = {querySelector:() => link, getElementById:() => host,
          createElement:() => {
            const form = {dataset:{}, isConnected:false, set innerHTML(_v){},
              setAttribute(){}, removeAttribute(){}, scrollIntoView(){},
              querySelector:s => s === '[data-author-answer-text]' ? textarea : status,
              querySelectorAll:() => [],
              remove(){ card.form = null; form.isConnected = false; }};
            made.push(form);
            return form;
          }};
        const saves = [];
        const controller = content.create({document, state, requestAnimationFrame:() => {},
          saveNote:async (slug, text, options) => { saves.push([slug, text, options]); return {ok:true}; }});
        const page = controller.questions(state.activeWorldData.lore);
        controller.syncAnswerActions();
        const waiting = {label:link.textContent, disabled:link.attrs['aria-disabled'] || null,
          waitingInPage:page.includes('Reading saved answers')};
        controller.openQuestionEditor('water');
        const formsWhileWaiting = made.length;
        state.loreSaved = {world:'one', revision:'r1',
          overrides:{notes:{'q-water':'The wardens keep the well.'}}};
        controller.syncAnswerActions();
        const loaded = {label:link.textContent, disabled:link.attrs['aria-disabled'] || null,
          answered:card.classes.has('is-answered'),
          inPage:controller.questions(state.activeWorldData.lore).includes('Edit answer')};
        controller.openQuestionEditor('water');
        const opened = {text:textarea.value, base:made[0]?.dataset.answerBase};
        // A redraw of the page drops the open form; the next sync puts it back.
        card.form = null; made[0].isConnected = false;
        controller.syncAnswerActions();
        const kept = card.form === made[0];
        textarea.value = 'The pilgrims elect the wardens.';
        await controller.handleInlineAnswer('save', 'water');
        return {waiting, formsWhileWaiting, loaded, opened, kept, saves,
          base:made[0].dataset.answerBase};
      })();
    """)
    assert result["waiting"] == {"label": "Reading saved answers…", "disabled": "true",
                                 "waitingInPage": True}
    assert result["formsWhileWaiting"] == 0
    assert result["loaded"] == {"label": "Edit answer", "disabled": None, "answered": True,
                                "inPage": True}
    assert result["opened"] == {"text": "The wardens keep the well.",
                                "base": "The wardens keep the well."}
    assert result["kept"] is True
    assert result["saves"] == [["q-water", "The pilgrims elect the wardens.",
                                {"replaces": "The wardens keep the well."}]]
    assert result["base"] == "The pilgrims elect the wardens."


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_released_names_offer_one_click_targets_and_confirm_a_replacement():
    result = _run("""
      const calls = [], state = {activeWorldId:'w', nameBatchSuggestions:[]};
      const world = {summary:{names:{cities:{C1:'Ashford', t4:'Millbrook', t9:'Millbrook'}},
        name_registry:{records:[
          {id:'cities:C1', type:'cities', scope:'major', feature_id:'C1', canonical:'Ashford', status:'locked'},
          {id:'cities:t4', type:'cities', scope:'local', feature_id:'t4', canonical:'Millbrook', status:'generated'}],
          audit:{total:2}}},
        released_names:[
          {name:'Eldmere', released_from:'t4', released_from_name:'Millbrook',
           released_from_authored:false, held_by:null, held_by_name:'',
           nearby:[{id:'C1', name:'Ashford', km:1234, authored:true}]},
          {name:'Kestrel', released_from:'t9', released_from_name:'Millbrook',
           held_by:'C1', held_by_name:'Ashford', nearby:[]}]};
      state.activeWorldData = world;
      const confirmations = [];
      const controller = content.create({document:{}, state,
        async fetch(url, options) { calls.push(JSON.parse(options.body)); return {ok:true, async json(){return {};}}; },
        async requestConfirmation(options) { confirmations.push(options.title); return false; },
        async requestTextInput() { return 'millbrook'; },
        announceInteraction(kind, title, detail) { calls.push(['announce', detail]); },
      });
      const doc = controller.namesDocument(world);
      return (async () => {
        await controller.restoreReleasedName('Eldmere', 'cities:t4');
        await controller.restoreReleasedName('Eldmere', 'cities:C1');
        await controller.restoreReleasedName('Eldmere');
        return {markdown: doc.markdown, actions: doc.actions, calls, confirmations};
      })();
    """)
    markdown = result["markdown"]
    assert "1 of your names has no place" in markdown
    assert "Give back to Millbrook" in markdown
    assert "Give to Ashford" in markdown and "1\u00a0234 km away" in markdown
    assert "Given back: Ashford carries this name now." in markdown
    assert {"uiAction": "restore-name", "entityId": "cities:t4",
            "nameSuggestion": "Eldmere"} in result["actions"]
    assert {"uiAction": "restore-name", "entityId": "cities:", "nameSuggestion": "Eldmere"} in result["actions"]
    # Back to where it came from: an ordinary locked name choice.
    assert result["calls"][0] == {"entity_id": "cities:t4", "selected": "Eldmere",
                                  "locked": True}
    # Onto a name the author chose: asked first, and declining changes nothing.
    assert result["confirmations"] == ["Replace Ashford?"]
    # Typed target that two settlements share: refused, with the reason.
    assert result["calls"][-1][0] == "announce"
    assert "2 settlements are called millbrook" in result["calls"][-1][1]
    assert len([call for call in result["calls"] if isinstance(call, dict)]) == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_rebuild_release_names_the_kind_and_offers_notes_to_another_place():
    result = _run("""
      const calls = [], state = {activeWorldId:'w', nameBatchSuggestions:[]};
      const world = {summary:{names:{cities:{C1:'Ashford', t4:'Millbrook'}, lakes:{K1:'Stillwater'}},
        name_registry:{records:[
          {id:'cities:C1', type:'cities', scope:'major', feature_id:'C1', canonical:'Ashford', status:'generated'}],
          audit:{total:1}}},
        released_names:[
          {name:'Mere', bucket:'lakes', released_from:'K3', released_from_name:'', released_by:'rebuild',
           released_from_authored:false, held_by:null, held_by_name:'',
           nearby:[{id:'K1', name:'Stillwater', km:210, authored:false}]}],
        released_entries:[
          {index:0, section:'settlements', bucket:'cities', released_from:'t7', released_from_name:'Kurahara',
           owner:'', fields:['history'], words:9, entry:{history:'Founded by the river folk.'}, held_by:null},
          {index:1, section:'campaign', bucket:'cities', released_from:'t7', released_from_name:'Kurahara',
           owner:'The Ride', fields:[], words:0, entry:null, held_by:null}]};
      state.activeWorldData = world;
      const controller = content.create({document:{}, state,
        async fetch(url, options) {
          calls.push([url, options ? JSON.parse(options.body) : null]);
          return {ok:true, async json(){return {overrides:{settlements:{'cities:t4':{description:'kept'}}}};}};
        },
        async requestTextInput(options) { return /lake/.test(options.title) ? 'stillwater' : 'ashford'; },
        announceInteraction(kind, title, detail) { calls.push(['announce', detail]); },
      });
      const doc = controller.namesDocument(world);
      return (async () => {
        await controller.restoreReleasedEntry('0');
        await controller.restoreReleasedName('Mere', 'lakes:');
        return {markdown: doc.markdown, actions: doc.actions, calls};
      })();
    """)
    markdown = result["markdown"]
    assert "released lake name" in markdown and "No lake carries this name" in markdown
    assert "Give to Stillwater" in markdown and "Give to another lake" in markdown
    assert "1 of your notes has no place" in markdown and "history · 9 words" in markdown
    assert "The campaign The Ride had revealed it; the reveal was removed." in markdown
    assert {"uiAction": "restore-name", "entityId": "lakes:K1", "nameSuggestion": "Mere"} in result["actions"]
    assert {"uiAction": "restore-entry", "entityId": "0"} in result["actions"]
    # The note is written under the settlement the author named, beside what was there.
    read, patch, lock = result["calls"][:3]
    assert read[0].endswith("/lore_overrides") and read[1] is None
    assert patch[1] == {"overrides": {"settlements": {
        "cities:t4": {"description": "kept"}, "cities:C1": {"history": "Founded by the river folk."}}}}
    # A lake name typed by lake name locks on that lake.
    assert lock[1] == {"entity_id": "lakes:K1", "selected": "Mere", "locked": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_review_can_reveal_a_local_name_beyond_the_regular_group_limit():
    result = _run('''
      const state={activeWorldId:'one'}, controller=content.create({state});
      const records=Array.from({length:80},(_,i)=>({id:'cities:'+i,feature_id:String(i),
        canonical:'Town '+i,type:'cities',scope:'local',conflicts:[{name:'Clash',severity:'high'}]}));
      const world={summary:{name_registry:{records}}};
      controller.reviewName('one','cities:79');
      const selected=controller.namesDocument(world);
      state.activeWorldId='two';
      return {selected:selected.markdown,other:controller.namesDocument(world).markdown,
        target:selected.actions.some(row=>row.entityId==='cities:79')};
    ''')
    assert 'From Project review' in result['selected']
    assert 'Town 79' in result['selected']
    assert result['target']
    assert 'From Project review' not in result['other']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_trade_distinguishes_mapped_connections_suggested_goods_and_authored_choices():
    result = _run("""
      const controller = content.create({document:{}});
      const trade = {transport_evidence_version:1,
        resources:[{name:'grain',category:'Staple',location:'Ash',use:'Food'}],
        routes:[{name:'Ash–Birch road',origin:'Ash',destination:'Birch',goods_traded:null,major_hazard:null}]};
      const generated=controller.trade({trade});
      trade.resource_evidence_version=1;
      const modelled=controller.trade({trade});
      trade.field_status={routes:'author',resources:'author'};
      trade.routes[0].goods_traded='moon dust';
      return {generated,modelled,authored:controller.trade({trade})};
    """)
    assert "Suggested produce" in result["generated"]
    assert "Transport connections" in result["generated"]
    assert "Not recorded" in result["generated"] and "Not assessed" in result["generated"]
    assert "null" not in result["generated"]
    assert "Market goods potential" in result["modelled"]
    assert "actual shipments are not measured" in result["modelled"]
    assert "Authored resources" in result["authored"] and "Authored trade routes" in result["authored"]
    assert "moon dust" in result["authored"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_era_without_a_summary_shows_no_undefined_line():
    page = _run("""
      const state = {activeWorldId:'w', historicalMapData:{worldId:'w', eras:[
        {title:'I. Before the hearths', summary:'The plates, the rain.', events:[]},
        {title:'II. Unwritten', events:[{year:12, title:'A ford is found.'}]},
        {events:[]}]}};
      const controller = content.create({document:{}, state});
      return controller.timeline();
    """)
    assert "undefined" not in page
    assert "*The plates, the rain.*" in page
    assert "## II. Unwritten\n\n- **12** — A ford is found." in page
    assert "## Untitled era" in page


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_realm_arms_caption_follows_the_reader_language_and_handles_old_summaries():
    result = _run("""
      require('./web/interface-language.js');
      let language = 'fr';
      globalThis.__atlasInterfaceLanguage = {
        language: () => language,
        t: (key, values) => key.replace(/\u007b(\\w+)\u007d/g, (_, k) => values[k]),
      };
      const controller = content.create({document:{}});
      const realm = {id:'realm_1', name:'Refuge'};
      const arms = {id:realm.id, path:'arms/realm_1.svg', blazon:'Azure.', blazons:{fr:'D’azur.'}};
      const caption = () => controller.realms({realms:[realm]}, {id:'w', summary:{arms:[arms]}}).figures[0].caption;
      const french = caption();
      language = 'en';
      const english = caption();
      language = 'fr'; delete arms.blazons;
      return [french, english, caption()];
    """)
    assert result == ["Arms of Refuge: D’azur.", "Arms of Refuge: Azure.", "Arms of Refuge: Azure."]
