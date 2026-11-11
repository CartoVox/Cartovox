import copy
import json

import pytest

from world import lineages
from world.lore_override import apply_lore_overrides, save_lore_overrides


def lore():
    return {'religions': [{'id':'faith_1','name':'Old Ways','kind':'Folk','canon_status':'author_canon'},
                         {'id':'faith_2','name':'New Way','kind':'Sect','parent_ids':['faith_1'],'canon_status':'author_canon'}],
            'cultures': [{'id':'people_1','name':'People'}],
            'realms': [{'id':'realm_1','name':'The Reach','culture_id':'people_1'}]}


def test_recorded_religion_origins_and_language_families_are_distinct_trees():
    tree=lineages.build(lore(), {'languages': {'C1':'vahlen'}})
    faiths=tree['trees']['religions']
    assert faiths[0]['parent_ids']==[] and faiths[1]['parent_ids']==['faith_1']
    languages=tree['trees']['languages']
    assert languages[0]['name']=='Vahlen' and languages[0]['kind']=='Family'
    assert languages[1]['parent_ids']==['family:vahlen']
    assert languages[1]['realm_id']=='realm_1'


def test_an_unanswered_faith_question_is_marked_as_one_in_the_tree():
    source=lore()
    source['religions'].append({'id':'religion_3','name':'Faith question for The Reach',
                                'canon_status':'generated_suggestion'})
    faiths={row['id']:row for row in lineages.build(source)['trees']['religions']}
    assert faiths['religion_3']['question'] and not faiths['faith_1']['question']
    # Once the author writes its doctrine it is a faith like any other.
    source['religions'][-1]['primary_doctrine']='The river remembers.'
    assert not lineages.build(source)['trees']['religions'][-1]['question']


def test_authored_branch_with_two_origins_survives_repeated_apply_and_undo():
    ov={'lineages':{'religions':{'added':[{'id':'author_union','name':'United Faith','kind':'Organized',
                                        'parent_ids':['faith_1','faith_2'], 'description':'A reconciliation.'}]}}}
    first=apply_lore_overrides(lore(), ov)
    branch=next(r for r in first['religions'] if r['id']=='author_union')
    assert branch['canon_status']=='author_canon' and branch['parent_ids']==['faith_1','faith_2']
    second=apply_lore_overrides(first, ov)
    assert sum(r['id']=='author_union' for r in second['religions'])==1
    assert lineages.build(second, overrides=ov['lineages'])['trees']['religions'][-1]['name']=='United Faith'
    # The immutable baseline plus an empty override restores the original tree.
    assert not any(r['id']=='author_union' for r in apply_lore_overrides(lore(), {})['religions'])


@pytest.mark.parametrize('parents', [['faith_2'], ['faith_1']])
def test_cycles_and_self_parenting_are_refused(parents):
    with pytest.raises(ValueError,match='cycle'):
        lineages.build(lore(),overrides={'religions':{'edits':{'faith_1':{'parent_ids':parents}}}},strict=True)


def test_missing_imported_parent_is_disclosed_and_strict_author_save_rejects_it():
    source=lore();source['religions'][1]['parent_ids']=['absent']
    result=lineages.build(source)
    assert result['warnings'] and result['trees']['religions'][1]['parent_ids']==[]
    with pytest.raises(ValueError,match='parent'):
        lineages.build(source,strict=True)


def test_invalid_save_does_not_replace_prior_canon(tmp_path):
    (tmp_path/'world_lore.json').write_text(json.dumps(lore()))
    save_lore_overrides(str(tmp_path),{'notes':{'private':'Keep this'}})
    before=(tmp_path/'lore_overrides.json').read_bytes()
    with pytest.raises(ValueError,match='cycle'):
        save_lore_overrides(str(tmp_path),{'lineages':{'religions':{'edits':{'faith_1':{'parent_ids':['faith_2']}}}}})
    assert (tmp_path/'lore_overrides.json').read_bytes()==before


def test_undo_validates_the_new_document_against_the_immutable_base(tmp_path):
    baseline = lore()
    (tmp_path/'world_lore.generated.json').write_text(json.dumps(baseline))
    ov = {'lineages': {'religions': {'added': [
        {'id': 'author_ancestor', 'name': 'Ancestor Faith', 'kind': 'Faith', 'parent_ids': []}],
        'edits': {'faith_1': {'parent_ids': ['author_ancestor']}}}}}
    current = apply_lore_overrides(baseline, ov)
    (tmp_path/'world_lore.json').write_text(json.dumps(current))
    save_lore_overrides(str(tmp_path), {'lineages': {'religions': {'added': [], 'edits': {}}}})
    assert not json.loads((tmp_path/'lore_overrides.json').read_text())['lineages']['religions']['added']


def test_azgaar_multiple_origins_keep_stable_imported_ids(tmp_path):
    from test_azgaar_geometry import fmg_document
    from world import azgaar_geometry, imported_structure
    document=fmg_document()
    records=[r for r in document['pack']['religions'] if r.get('i')]
    records[1]['origins']=[records[0]['i'],0]
    geometry=azgaar_geometry.read(document)
    (tmp_path/'terrain_import_recipe.json').write_text(json.dumps({'drawn_canvas':{'source':'azgaar','religions':geometry['religions']}}))
    out={'realms':[]}; imported_structure.apply_religions(out,str(tmp_path))
    by_name={r['name']:r for r in out['religions']}
    assert by_name[records[1]['name']]['parent_ids']==[by_name[records[0]['name']]['id']]


def test_language_branch_preserves_name_generation_family_assignments():
    names={'languages':{'C1':'vahlen'}}; original=copy.deepcopy(names)
    result=apply_lore_overrides(lore(),{'lineages':{'languages':{'added':[
        {'id':'author_old','name':'Old Vahlen','kind':'Proto-language','parent_ids':[]},
        {'id':'author_island','name':'Island Speech','kind':'Dialect','parent_ids':['family:vahlen']}]} }},names=names)
    assert names==original
    assert any(r['name']=='Island Speech' for r in result['lineages']['trees']['languages'])


def test_added_faith_names_follow_the_existing_canonical_rename_editor(tmp_path):
    from studio_routes.world_reference_reads import get_lineages
    ov = {'lineages': {'religions': {'added': [
        {'id': 'author_sect', 'name': 'Dawn Sect', 'kind': 'Sect', 'parent_ids': ['faith_1']}]}},
        'renames': {'religions': {'author_sect': 'Harbour Faith'}}}
    out = apply_lore_overrides(lore(), ov)
    branch = next(r for r in out['religions'] if r['id'] == 'author_sect')
    assert branch['name'] == 'Harbour Faith' and branch['field_status']['name'] == 'author'
    (tmp_path/'world_lore.generated.json').write_text(json.dumps(lore()))
    (tmp_path/'world_lore.json').write_text(json.dumps(out))
    save_lore_overrides(str(tmp_path), ov)
    tree = get_lineages('w', str(tmp_path), {}, {}).body
    assert tree['trees']['religions'][-1]['name'] == 'Harbour Faith'
