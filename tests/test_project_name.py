"""A Library rename is canonical, durable and distinct from generated copy labels."""
from pathlib import Path
import pytest
from world import manager
from world.manifest import atomic_write_json, ensure_manifest, load_manifest, read_json, UnreadableProjectFile
from world.lore_override import save_generated_names, save_generated_lore, save_lore_overrides, get_lore_overrides, reapply_to_world
from world.project_name import preserve_manifest_name
from world.precommit_hold import PreCommitHold
from studio_routes.world_mutations import dispatch_world_mutation_route


@pytest.fixture
def project(tmp_path,monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR',str(tmp_path))
    root=Path(manager.worlds_dir());world=root/'world_title';world.mkdir(parents=True)
    names={'world':'Generated','cities':{}}
    lore={'world_name':'Generated','realms':[],'cultures':[], 'story_hooks':[]}
    save_generated_names(str(world),names)
    save_generated_lore(str(world),lore,generated_names=names,names_used=names)
    atomic_write_json(str(world/'world_lore.json'),lore)
    atomic_write_json(str(world/'world_summary.json'),{'names':names,'lore':lore,'atlas_plates':[{'variant':'named'}]})
    ensure_manifest(str(world),seed=7,name='Generated',project_status='completed')
    (world/'WORLDBOOK.md').write_text('Welcome to Generated.')
    (world/'vectors').mkdir();(world/'vectors/world_map.svg').write_text('<svg><text>Generated</text></svg>')
    # Unit fixtures have no simulation arrays. A real rebuild test below covers
    # the complete generator and canonical outputs without these test doubles.
    monkeypatch.setattr('world.codex.build_codex_vault',lambda *a,**k:None)
    monkeypatch.setattr('world.handbook.build_handbooks',lambda *a,**k:None)
    return world


def patch_world(world,body):
    return dispatch_world_mutation_route('PATCH',f'/api/worlds/{world.name}',body=body,worlds_root=str(world.parent))


def followed(world,result):
    """Where the world is after a rename: its folder follows its name
    (world/world_move.py), and the response says where it went."""
    folder=(result.body or {}).get('folder') or {}
    return world.parent/folder['world_id'] if folder.get('moved_from') else world


def test_metadata_rename_updates_canon_text_exports_manifest_and_revision(project):
    save_lore_overrides(str(project),{'notes':{'my-note':'Keep my note.'},'renames':{'cities':{'C1':'Keep city'}}})
    before=get_lore_overrides(str(project))
    baseline={f:(project/f).read_bytes() for f in ('world_lore.generated.json','world_names.generated.json','world_naming_baseline.json')}
    for name in ('The Silver Sea','The Silver Sea II'):
        result=patch_world(project,{'name':f'  {name}  ','tags':['mine']})
        assert result.status==200 and result.body['name']==name
        project=followed(project,result)
        assert project.name.startswith('the-silver-sea')
        ov=get_lore_overrides(str(project));assert ov['renames']['world']==name
        assert ov['notes']==before['notes'] and ov['renames']['cities']==before['renames']['cities']
        assert read_json(str(project/'world_summary.json'))['names']['world']==name
        assert read_json(str(project/'world_lore.json'))['world_name']==name
        assert (project/'WORLDBOOK.md').read_text()==f'Welcome to {name}.'
        assert name in (project/'vectors/world_map.svg').read_text()
        m=load_manifest(str(project));assert m['name']==name and m['tags']==['mine']
        assert m['revisions'][-1]['kind']=='canon_edit' and m['health']['maps_stale']
        reapply_to_world(str(project))
        assert load_manifest(str(project))['name']==name
    assert all((project/f).read_bytes()==data for f,data in baseline.items())


@pytest.mark.parametrize('value',[None,17,True,[],{},'', ' \n ', 'x'*121])
def test_invalid_rename_does_not_partially_apply_metadata(project,value):
    original=(project/'world.json').read_bytes()
    response=patch_world(project,{'name':value,'notes':'Must not land'})
    assert response.status==400
    assert (project/'world.json').read_bytes()==original
    assert not (project/'lore_overrides.json').exists()


def test_unreadable_canon_prevents_rename_and_preserves_bytes(project):
    (project/'lore_overrides.json').write_text('{broken')
    original=(project/'world.json').read_bytes()
    response=patch_world(project,{'name':'New'})
    assert response.status==409
    assert (project/'world.json').read_bytes()==original
    assert (project/'lore_overrides.json').read_text()=='{broken'


def test_incomplete_refresh_is_reported_but_canonical_name_remains_saved(project,monkeypatch):
    def fail(*a,**k):raise RuntimeError('derived writer failed')
    monkeypatch.setattr('world.lore_override.reapply_to_world',fail)
    result=patch_world(project,{'name':'Durable'})
    assert result.status==200 and result.headers['X-CartoVox-Incomplete']=='1'
    assert 'derived writer failed' in result.body['incomplete'][0]
    project=followed(project,result)
    assert get_lore_overrides(str(project))['renames']['world']=='Durable'
    assert load_manifest(str(project))['name']=='Durable'


def test_non_name_metadata_does_not_reapply_or_lock_generated_name(project,monkeypatch):
    def fail(*a,**k):raise AssertionError('Unexpected rename')
    monkeypatch.setattr('world.lore_override.reapply_to_world',fail)
    assert patch_world(project,{'is_favorite':True}).body['is_favorite']
    assert not (project/'lore_overrides.json').exists()


def test_manifest_only_title_is_adopted_and_cancellation_restores_it(project):
    from world.manifest import update_manifest
    update_manifest(str(project),{'name':'Chosen before fix'})
    hold=PreCommitHold(str(project))
    assert preserve_manifest_name(str(project),hold=hold)
    assert get_lore_overrides(str(project))['renames']['world']=='Chosen before fix'
    assert preserve_manifest_name(str(project)) is False
    hold.restore()
    assert not (project/'lore_overrides.json').exists()
    assert load_manifest(str(project))['name']=='Chosen before fix'


def test_cancellation_does_not_erase_later_author_change(project):
    from world.manifest import update_manifest
    update_manifest(str(project),{'name':'Legacy'})
    hold=PreCommitHold(str(project));preserve_manifest_name(str(project),hold=hold)
    save_lore_overrides(str(project),{'renames':{'world':'Newer edit'}})
    hold.restore()
    assert get_lore_overrides(str(project))['renames']['world']=='Newer edit'


@pytest.mark.parametrize('name,metadata',[
    ('Generated',None),('World 7',None),('Untitled World',None),
    ('Generated - Full simulation',('resolution_upgrade.json',{'target_tier':'full'})),
    ('Generated — rebuilt copy',('rebuild_origin.json',{'source_world_id':'source'})),
])
def test_generated_names_placeholders_and_copy_labels_are_not_adopted(project,name,metadata):
    from world.manifest import update_manifest
    update_manifest(str(project),{'name':name})
    if metadata:atomic_write_json(str(project/metadata[0]),metadata[1])
    assert preserve_manifest_name(str(project)) is False
    assert not (project/'lore_overrides.json').exists()


def test_existing_canonical_name_wins_over_conflicting_manifest(project):
    from world.manifest import update_manifest
    update_manifest(str(project),{'name':'Stale Library value'})
    save_lore_overrides(str(project),{'renames':{'world':'Canonical'}})
    assert preserve_manifest_name(str(project)) is False
    assert get_lore_overrides(str(project))['renames']['world']=='Canonical'


def test_legacy_title_is_not_truncated_by_new_request_limit(project):
    from world.manifest import update_manifest
    title='An older long title '+('x'*125)
    update_manifest(str(project),{'name':title})
    assert preserve_manifest_name(str(project))
    assert get_lore_overrides(str(project))['renames']['world']==title


def test_unbuilt_project_stores_name_without_fabricating_generated_lore(project):
    for f in ('world_lore.json','world_lore.generated.json','world_names.generated.json','world_summary.json','world_naming_baseline.json'):
        (project/f).unlink()
    result=patch_world(project,{'name':'First name'})
    assert result.status==200
    project=followed(project,result)
    assert not (project/'world_lore.generated.json').exists()
    assert get_lore_overrides(str(project))['renames']['world']=='First name'


def test_a_lore_save_keeps_a_copys_own_library_name(project):
    """Renaming a town in "Generated (Delta V14)", the version an update kept,
    renamed the copy "Generated" in the Library and moved its folder. So did
    any lore saved in a duplicate."""
    from world.lore_override import lore_overrides_revision
    from world.manifest import load_manifest, update_manifest
    from studio_routes.world_mutations import patch_lore_overrides

    # A first save writes the world's text; the copy then has a name of its own.
    def save(overrides):
        answer = patch_lore_overrides(project.name, str(project), {
            'overrides': overrides, 'revision': lore_overrides_revision(str(project))}, {})
        assert answer.status == 200, answer.body
        return answer.body

    save({'notes': {}})
    update_manifest(str(project), {'name': 'Generated (Delta V14)'})
    body = save({'notes': {'weir': {'text': 'The weir is failing.'}}})
    assert load_manifest(str(project))['name'] == 'Generated (Delta V14)'
    assert 'folder' not in body
    # Renaming the whole world still renames it.
    save({'renames': {'world': 'Saltholm'}})
    assert [load_manifest(str(path))['name'] for path in project.parent.iterdir()
            if (path / 'world.json').is_file()] == ['Saltholm']
