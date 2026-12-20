"""Project review projects existing evidence, including gaps, without mutation."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node is required')


def run(body):
    script = 'const assert=require("assert/strict");const model=require(' + json.dumps(str(ROOT / 'web/project-review-model.js')) + ');\n' + body
    result = subprocess.run([NODE, '-e', script], text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_sheet_variants_keep_unknown_separate_from_stale_and_missing():
    run('''
      const data={atlas_freshness_by_lettering:{named:{plates:[
        {file:'world.png',status:'older'}, {file:'region.png',status:'current'}]},
        unlabelled:{plates:[{file:'world-unlabelled.png',status:'unknown'},
        {file:'region-unlabelled.png',status:'not_drawn'}]}}};
      const before=JSON.stringify(data), report=model.atlas(data);
      assert.deepEqual(report.items.map(row=>row.label),['Needs refresh','Unverified','Optional sheet']);
      assert.equal(report.items[0].title,'world.png · Labelled');
      assert.equal(report.items[1].title,'world-unlabelled.png · No labels');
      assert.equal(report.items[1].target.variant,'unlabelled');
      assert.equal(report.items[2].target.missing,true);
      assert.deepEqual(report.items.filter(row => row.optional), [report.items[2]]);
      assert.equal(JSON.stringify(data),before);
      assert.throws(()=>model.atlas({}),/could not be read/);
    ''')


def test_symmetric_name_conflicts_are_one_decision_and_locks_are_retained():
    run('''
      const report=model.naming({registry:{records:[
        {id:'a',canonical:'Vale',status:'locked',conflicts:[{with:'b',name:'Vail',severity:'high'}]},
        {id:'b',canonical:'Vail',conflicts:[{with:'a',name:'Vale',severity:'high'}],review_warnings:[{message:'Famous match'}]}]}});
      assert.equal(report.items.length,2);assert.match(report.items[0].detail,/author-locked/);
      assert.equal(report.items[0].optional,false);
      assert.equal(report.items[1].label,'Author decision');
      const pairs=model.naming({registry:{records:[
        {id:'a',canonical:'Vale',status:'generated',conflicts:[{with:'b',name:'Vail'},{with:'c',name:'Vala'}]},
        {id:'b',canonical:'Vail',status:'generated'}, {id:'c',canonical:'Vala',status:'accepted'}]}});
      assert.deepEqual(pairs.items.map(row=>row.optional),[true,false]);
      assert.throws(()=>model.naming({registry:{}}),/unavailable/);
    ''')


def test_only_saved_answers_count_and_heading_only_is_still_open():
    run('''
      const report=model.questions({lore:{author_questions:[
        {id:'one',question:'Who rules?',override_target:{note_slug:'answer-one'}},
        {id:'two',question:'Who pays?'},{id:'three',question:'Who leaves?'}],
        author_notes:{'answer-one':'A council.',two:'## Who pays?\\n\\n'}},
        lore_overrides:{notes:{three:'The ferryman.'}}});
      assert.equal(report.items.length,1);assert.equal(report.items[0].target.id,'two');assert.equal(report.items[0].optional,true);
      assert.match(report.note,/2 answered/);
    ''')


def test_partial_and_stale_continuity_never_become_clear_and_accepted_stays_settled():
    run('''
      const report=model.continuity({book:'Book',title:'A book',fresh:false,
        coverage:{complete:false,checks:[{label:'Journeys',status:'unavailable',reason:'No geography'}]},
        chapters:[{file:'Chapter',title:'First',scene_issues:[{id:'f1',label:'A scene',confidence:'low',scene_index:2}],
          unresolved_links:[{target:'Lost map',kind:'figure'}],accepted:[{id:'f2'}],settled:[{id:'f3'}]}]});
      assert.equal(report.items.length,3);assert.equal(report.partial,true);
      assert.equal(report.items[0].label,'Out of date');assert.equal(report.items[1].label,'Low confidence');
      assert.equal(report.items[1].target.scene,2);assert.equal(report.items[2].label,'Missing map');
      assert.ok(!JSON.stringify(report).includes('f2'));
    ''')


def test_plausibility_keeps_notes_optional_and_errors_as_blockers():
    run('''
      const report=model.plausibility({checks:[
        {id:'climate.ice', title:'Ice where it is warm', status:'error', summary:'Warm ice'},
        {id:'climate.note', title:'Rain without a source', status:'note', summary:'Check the coast'},
        {id:'climate.ok', title:'Seasons in order', status:'pass', summary:'Fine'}]});
      assert.equal(report.items.length,2);
      assert.equal(report.items[0].blocker,true);
      assert.equal(report.items[0].optional,false);
      assert.equal(report.items[1].optional,true);
      assert.equal(report.note,'3 climate checks examined. 1 need a look.');
      assert.throws(()=>model.plausibility({}),/unavailable/);
    ''')
