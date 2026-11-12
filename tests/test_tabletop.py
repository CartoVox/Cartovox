"""Table sessions preserve authored scenes and expose only shared table data."""
import base64
import io
import json
import zipfile
import pytest

from world import map_documents as docs, scene_projects as scenes, tabletop as table
from test_scene_fog import house, room_points, inside, edit


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def act(identifier, action, **kwargs):
    current = table.read(identifier, kwargs.pop('document', 'composition'))
    return table.save(identifier, {k: current[k] for k in ('revision', 'document', 'map_revision', 'floor')} | dict(action=action, **kwargs))


def test_table_survives_reload_without_changing_scene_or_legacy_fog(library):
    identifier = scenes.create('Arena')['id']
    saved = docs.read_document(scenes.resolve(identifier), 'composition')
    result = act(identifier, 'token', token=dict(name='Secret guard', label='Guard', notes='Is the assassin', hp=9, initiative=17, x=51, y=49))
    row = result['state']['tokens'][0]
    assert row['x'] != 51  # Centre snapping is authoritative, even without JS.
    act(identifier, 'fog', op='all')
    act(identifier, 'turn')
    result = table.read(identifier)
    assert result['state']['active'] == row['id'] and result['state']['round'] == 1
    assert docs.read_document(scenes.resolve(identifier), 'composition') == saved
    assert not (scenes.resolve(identifier) / 'fog.json').exists()


def test_players_see_no_hidden_tokens_private_rolls_or_gm_fields(library):
    identifier = scenes.create('Arena')['id']
    act(identifier, 'options', snap=False)
    for name, visible, x in [('Assassin', False, 15), ('Guard', True, 25), ('Hidden by fog', True, 75)]:
        act(identifier, 'token', token=dict(name=name, label='Stranger', visible=visible, x=x, y=25, notes='secret', hp=5, initiative=20, source='characters:secret'))
    act(identifier, 'fog', op='reveal', points=[[0, 0], [50, 0], [50, 50], [0, 50]])
    act(identifier, 'roll', expression='2d6+3', public=False)
    act(identifier, 'roll', expression='d20', public=True)
    player = table.read(identifier, player=True)
    assert len(player['state']['tokens']) == 1
    assert player['state']['tokens'][0]['label'] == 'Stranger'
    assert len(player['state']['log']) == 1
    for forbidden in ('Assassin', 'Guard', 'Hidden by fog', 'secret', 'source', 'hp', 'initiative', 'doors', 'notes'):
        assert forbidden not in json.dumps(player)


def test_live_sight_obeys_doors_range_and_never_changes_authored_state(library):
    identifier = house(); west, middle, east = room_points(identifier)
    original = docs.read_document(scenes.resolve(identifier), 'composition')
    act(identifier, 'options', snap=False, visibility='party')
    act(identifier, 'token', token=dict(name='Hero', label='Hero', kind='party', visible=True, vision=100, x=middle[0], y=middle[1]))
    before = table.read(identifier, player=True)['vision'][0]
    assert inside(middle, before) and not inside(west, before) and not inside(east, before)
    for door in table.read(identifier)['doors']:
        if door['name'] == 'Inner door': act(identifier, 'door', id=door['id'], state='open')
    after = table.read(identifier, player=True)['vision'][0]
    assert inside(west, after) and inside(east, after)
    assert docs.read_document(scenes.resolve(identifier), 'composition') == original
    row = table.read(identifier)['state']['tokens'][0]
    act(identifier, 'token', token=row | dict(vision=1))
    short = table.read(identifier, player=True)['vision'][0]
    assert inside(middle, short) and not inside(west, short)


def test_the_foundry_export_shows_each_door_as_the_table_left_it(library):
    from world.vtt_export import FOUNDRY_DOORS, foundry_scene, scene_features
    identifier = house()
    appearance = docs.read_document(scenes.resolve(identifier), 'composition')['settings']['appearance']
    doors = table.read(identifier)['doors']
    assert doors and table.table_doors(identifier, appearance) is appearance  # nothing changed at the table
    act(identifier, 'door', id=doors[0]['id'], state='locked')
    if len(doors) > 1:
        act(identifier, 'door', id=doors[1]['id'], state='secret')
    played = table.table_doors(identifier, appearance)
    states = {row['id']: row['door_state'] for row in played['objects'] if row.get('kind') == 'door'}
    assert states[doors[0]['id']] == 'locked'
    # The author's scene is never changed.
    assert all(row.get('door_state', 'closed') != 'locked' for row in appearance['objects'] if row.get('kind') == 'door')
    geojson, extent, grid, _lights = scene_features(played)
    walls = [(wall['door'], wall['ds']) for wall in foundry_scene(geojson, grid=grid, extent=extent)['walls'] if wall['door']]
    assert FOUNDRY_DOORS['locked'] in walls
    if len(doors) > 1:
        assert FOUNDRY_DOORS['secret'] in walls


def test_universal_vtt_and_atlas_carry_doors_as_played_or_as_drawn(library):
    from studio_routes.actions import post_vtt_export
    from PIL import Image
    identifier = house()
    door = table.read(identifier)['doors'][0]
    act(identifier, 'door', id=door['id'], state='locked')

    def exported(kind, **extra):
        result = post_vtt_export(dict(format=kind, scene_id=identifier, **extra), {}, {})
        assert result.status == 200, result.body
        return base64.b64decode(result.body['data_url'].split(',', 1)[1])

    def states(document):
        return sorted(portal['state'] for portal in document['portals'])

    played = json.loads(exported('dd2vtt'))
    assert 'locked' in states(played)
    assert 'locked' not in states(json.loads(exported('dd2vtt', doors='drawn')))
    # Every floor in a ZIP: the shown floor's table doors too (pictures stubbed).
    import world.render_studio as studio

    def preview(_folder, target, **_options):
        Image.new('RGB', (64, 64), '#808080').save(target, 'PNG')
    original, studio.preview = studio.preview, preview
    try:
        with zipfile.ZipFile(io.BytesIO(exported('dd2vtt', every_floor=True))) as archive:
            floor = json.loads(archive.read(archive.namelist()[0]))
    finally:
        studio.preview = original
    assert 'locked' in states(floor)
    picture = io.BytesIO()
    Image.new('RGB', (64, 64), '#808080').save(picture, 'PNG')
    image = 'data:image/png;base64,' + base64.b64encode(picture.getvalue()).decode()

    def atlas_locks(**extra):
        with zipfile.ZipFile(io.BytesIO(exported('atlas', image_data_url=image, **extra))) as archive:
            scene = json.loads(next(archive.read(name) for name in archive.namelist() if name.endswith('.atlasmap')))
        return [wall.get('locked') for wall in scene['state']['objects']['walls'].values() if wall['type'] == 'door']
    assert True in atlas_locks() and True not in atlas_locks(doors='drawn')
    bad = post_vtt_export(dict(format='dd2vtt', scene_id=identifier, doors='ajar'), {}, {})
    assert bad.status == 400


def test_floors_documents_undo_and_stale_window_protection(library):
    identifier = scenes.create('Tower')['id']
    initial = table.read(identifier)
    act(identifier, 'fog', op='all'); act(identifier, 'fog', op='reset')
    act(identifier, 'fog', op='undo')
    assert len(table.read(identifier)['state']['fog']) == 1
    with pytest.raises(docs.DocumentConflict):
        table.save(identifier, {k: initial[k] for k in ('revision', 'document', 'map_revision', 'floor')} | dict(action='options', notes='stale'))
    current = table.read(identifier)
    edit(identifier, lambda appearance: appearance['scene'].update(level=1))
    assert table.read(identifier)['state']['fog'] == []
    with pytest.raises(docs.DocumentConflict, match='map or floor'):
        table.save(identifier, {k: current[k] for k in ('revision', 'document', 'map_revision', 'floor')} | dict(action='fog', op='all'))
    act(identifier, 'token', token=dict(name='Upstairs', label='Upstairs'))
    edit(identifier, lambda appearance: appearance['scene'].update(level=0))
    assert table.read(identifier)['state']['tokens'] == []
    assert len(table.read(identifier)['state']['fog']) == 1


def test_initiative_order_and_removal_does_not_break_turns(library):
    identifier = scenes.create('Arena')['id']
    for name, initiative in [('Slow', 3), ('Fast', 18), ('Middle', 10)]:
        act(identifier, 'token', token=dict(name=name, label=name, initiative=initiative))
    seen = []
    for _ in range(4):
        state = act(identifier, 'turn')['state']
        seen.append(next(t['name'] for t in state['tokens'] if t['id'] == state['active']))
    assert seen == ['Fast', 'Middle', 'Slow', 'Fast'] and state['round'] == 2
    act(identifier, 'remove', id=state['active'])
    assert table.read(identifier)['state']['active'] is None
    assert act(identifier, 'turn')['state']['active'] is not None


def test_rolling_for_the_rest_when_everyone_has_rolled_is_not_a_second_recap_line(library):
    identifier = scenes.create('Arena')['id']
    act(identifier, 'token', token=dict(name='Mira', label='Mira', kind='party'))
    act(identifier, 'initiative', scope='all')
    events = act(identifier, 'initiative', scope='rest')['state']['events']
    assert [row['kind'] for row in events].count('initiative') == 1


def test_table_can_choose_a_floor_without_editing_the_map(library):
    identifier = scenes.create('Tower')['id']
    original = docs.read_document(scenes.resolve(identifier), 'composition')
    upstairs = table.read(identifier, floor=2)
    table.save(identifier, {k: upstairs[k] for k in ('revision', 'document', 'floor', 'map_revision')} | dict(action='token', token=dict(name='Upstairs')))
    assert len(table.read(identifier, floor=2)['state']['tokens']) == 1
    assert table.read(identifier, floor=0)['state']['tokens'] == []
    assert docs.read_document(scenes.resolve(identifier), 'composition') == original


@pytest.mark.parametrize('expression', ['__import__("os")', 'd1', '51d20', 'd1001', '2d6+Infinity', '2d6;exit', 3, '2d20kh3', '2d20kh0'])
def test_rolls_accept_only_bounded_dice_not_code(library, expression):
    identifier = scenes.create('Dice')['id']
    with pytest.raises(ValueError): act(identifier, 'roll', expression=expression)
    assert table.read(identifier)['revision'] == 0


def test_dice_results_and_limits_are_validated(library, monkeypatch):
    monkeypatch.setattr(table.secrets, 'randbelow', lambda sides: sides - 1)
    identifier = scenes.create('Dice')['id']
    result = act(identifier, 'roll', expression='2d6-3', public=True)
    assert result['state']['log'][0]['total'] == 9
    damaged = result['state']
    damaged['log'][0]['total'] = 99
    with pytest.raises(ValueError): act(identifier, 'restore', state=damaged)
    assert table.read(identifier)['state']['log'][0]['total'] == 9
    with pytest.raises(ValueError): act(identifier, 'token', token=dict(x=float('nan')))
    path = scenes.resolve(identifier) / table.FILENAME
    target = library / 'elsewhere'; target.write_text('{}'); path.unlink(); path.symlink_to(target)
    with pytest.raises(ValueError, match='symbolic'): table.read(identifier)


def test_scene_backup_and_trash_recover_table_state(library):
    identifier = scenes.create('Campaign scene')['id']
    act(identifier, 'options', notes='GM session notes')
    # A saved campaign reference travels locally but is detached in a copy.
    value = table.read_folder(scenes.resolve(identifier))
    value['maps']['composition@0'].update(campaign='campaign_abc', campaign_world={'id': 'old_world', 'created_at': 1})
    table._write(scenes.resolve(identifier), value)
    act(identifier, 'token', token=dict(name='Hero', source='characters:Mira', label='Hero'))
    act(identifier, 'fog', op='all')
    backup = scenes.export_backup(identifier)
    with zipfile.ZipFile(io.BytesIO(backup)) as archive: assert table.FILENAME in archive.namelist()
    copied = scenes.import_backup(base64.b64encode(backup).decode())
    state = table.read(copied['id'])['state']
    assert state['notes'] == 'GM session notes' and state['fog']
    assert state['campaign'] == '' and state['tokens'][0]['source'] == ''
    scenes.move(identifier); scenes.move(identifier, restore=True)
    assert table.read(identifier)['state']['campaign'] == 'campaign_abc'


def test_tabletop_routes_filter_and_conflict(library):
    from studio_routes.scenes import dispatch_scene_route as dispatch
    identifier = scenes.create('Table')['id']; path = f'/api/scenes/{identifier}/tabletop'
    initial = dispatch('GET', path).body
    payload = {k: initial[k] for k in ('revision', 'document', 'floor', 'map_revision')} | dict(action='token', token=dict(name='Private'))
    assert dispatch('POST', path, body=payload).status == 200
    assert dispatch('POST', path, body=payload).status == 409
    assert dispatch('GET', path + '/player').body['state']['tokens'] == []
    assert dispatch('GET', path + '/context').body['scene']['name'] == 'Table'


def test_clear_history_keeps_current_fog_and_frees_capacity(library):
    identifier = scenes.create('Dungeon')['id']
    act(identifier, 'fog', op='all'); act(identifier, 'fog', op='reset'); act(identifier, 'fog', op='all')
    before = table.read(identifier)['state']['fog']
    assert len(table.read(identifier)['state']['fog_undo']) == 3
    state = act(identifier, 'fog', op='clear-history')['state']
    assert state['fog'] == before and state['fog_undo'] == []


def test_imported_atlas_notes_are_available_only_in_gm_context(library):
    from test_atlas_vtt import native_bundle, encoded
    from world import atlas_vtt_import
    raw = native_bundle(); report = atlas_vtt_import.inspect(encoded(raw))
    identifier = atlas_vtt_import.import_scene(encoded(raw), report['scenes'][0]['path'])['id']
    assert table.context(identifier)['imported_notes']
    assert 'imported_notes' not in table.read(identifier, player=True)


def test_unknown_campaign_and_invalid_source_identity_never_bind(library):
    identifier = scenes.create('Independent table')['id']
    with pytest.raises(ValueError, match='linked world'):
        act(identifier, 'options', campaign='campaign_from_another_world')
    with pytest.raises(ValueError):
        act(identifier, 'token', token=dict(source_world={'id': '../outside', 'created_at': 3}))
    assert table.read(identifier)['revision'] == 0


def test_player_token_filter_matches_nonzero_canvas_cover_fill(library):
    identifier = scenes.create('Exploration')['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'token', token=dict(name='Covered scout', label='Scout', visible=True, x=25, y=25))
    act(identifier, 'fog', op='all')
    rectangle = [[10, 10], [40, 10], [40, 40], [10, 40]]
    act(identifier, 'fog', op='cover', points=rectangle + rectangle)
    assert table.read(identifier, player=True)['state']['tokens'] == []


def test_turn_tracker_skips_the_defeated_goes_back_and_rolls_only_the_rest(library, monkeypatch):
    identifier = scenes.create('Arena')['id']
    for name, initiative, kind in [('Hero', 15, 'party'), ('Goblin', None, 'npc'), ('Ogre', 8, 'npc')]:
        act(identifier, 'token', token=dict(name=name, label=name, kind=kind, initiative=initiative,
                                            initiative_bonus=3 if name == 'Goblin' else 0, hp=7, max_hp=7))
    monkeypatch.setattr(table.secrets, 'randbelow', lambda sides: 9)  # every d20 shows 10
    state = act(identifier, 'initiative', scope='rest')['state']
    by_name = {row['name']: row for row in state['tokens']}
    # The typed rolls stay; only the goblin is rolled, with its bonus.
    assert [by_name[n]['initiative'] for n in ('Hero', 'Goblin', 'Ogre')] == [15, 13, 8]
    goblin = by_name['Goblin']['id']
    state = act(identifier, 'hp', id=goblin, delta=-9)['state']
    row = next(r for r in state['tokens'] if r['id'] == goblin)
    assert row['hp'] == -2 and row['defeated'] is True
    seen = []
    for _ in range(3):
        state = act(identifier, 'turn')['state']
        seen.append(next(t['name'] for t in state['tokens'] if t['id'] == state['active']))
    assert seen == ['Hero', 'Ogre', 'Hero'] and state['round'] == 2
    state = act(identifier, 'turn', step=-1)['state']
    assert next(t['name'] for t in state['tokens'] if t['id'] == state['active']) == 'Ogre'
    assert state['round'] == 1
    act(identifier, 'turn', step=-1)
    with pytest.raises(ValueError, match='first turn'):
        act(identifier, 'turn', step=-1)
    # Healing stands the goblin up again and stops at its maximum.
    row = next(r for r in act(identifier, 'hp', id=goblin, delta=50)['state']['tokens'] if r['id'] == goblin)
    assert row['hp'] == 7 and row['defeated'] is False
    # A party member at zero is down, not skipped.
    hero = by_name['Hero']['id']
    row = next(r for r in act(identifier, 'hp', id=hero, delta=-7)['state']['tokens'] if r['id'] == hero)
    assert row['hp'] == 0 and row['defeated'] is False
    act(identifier, 'fog', op='all')
    act(identifier, 'token', token={**row, 'visible': True, 'defeated': True})
    player = table.read(identifier, player=True)['state']['tokens'][0]
    assert player['defeated'] is True and 'hp' not in player


def test_areas_are_placed_shown_to_players_and_removed(library):
    identifier = scenes.create('Arena')['id']
    cone = act(identifier, 'template', template=dict(shape='cone', x=20, y=20, to_x=40, to_y=30))['state']['templates'][0]
    act(identifier, 'template', template=dict(shape='circle', x=50, y=50, to_x=55, to_y=50))
    assert [row['shape'] for row in table.read(identifier, player=True)['state']['templates']] == ['cone', 'circle']
    for bad in (dict(shape='star', x=1, y=1, to_x=2, to_y=2), dict(shape='line', x=1, y=1, to_x=200, to_y=2),
                dict(shape='line', x=1, y=1, to_x=2, to_y=2, colour='#fff')):
        with pytest.raises(ValueError):
            act(identifier, 'template', template=bad)
    assert [row['shape'] for row in act(identifier, 'template-remove', id=cone['id'])['state']['templates']] == ['circle']
    assert act(identifier, 'template-clear')['state']['templates'] == []
    # A table saved before areas existed still opens.
    folder = scenes.resolve(identifier)
    saved = json.loads((folder / table.FILENAME).read_text())
    for state in saved['maps'].values():
        del state['templates']
    (folder / table.FILENAME).write_text(json.dumps(saved))
    assert table.read(identifier)['state']['templates'] == []


def test_advantage_keeps_the_higher_die_and_disadvantage_the_lower(library, monkeypatch):
    faces = iter([3, 16, 3, 16])  # randbelow answers: the dice show 4 and 17
    monkeypatch.setattr(table.secrets, 'randbelow', lambda sides: next(faces))
    identifier = scenes.create('Dice')['id']
    high = act(identifier, 'roll', expression='2d20kh1+2')['state']['log'][-1]
    low = act(identifier, 'roll', expression='2d20KL1')['state']['log'][-1]
    assert (high['values'], high['total']) == ([4, 17], 19)
    assert (low['values'], low['total']) == ([4, 17], 4)
    state = table.read(identifier)['state']
    state['log'][-1]['total'] = 21  # the sum of both dice is not a kept total
    with pytest.raises(ValueError): act(identifier, 'restore', state=state)


def test_conditions_count_down_temp_hp_soaks_harm_and_groups_share_a_turn(library, monkeypatch):
    identifier = scenes.create('Arena')['id']
    monkeypatch.setattr(table.secrets, 'randbelow', lambda sides: 9)  # every d20 shows 10
    act(identifier, 'token', token=dict(name='Hero', label='Hero', kind='party', initiative_bonus=5,
                                        hp=10, max_hp=10, conditions='Blessed 2, Prone'))
    for name, bonus in [('Goblin A', 2), ('Goblin B', 0)]:
        act(identifier, 'token', token=dict(name=name, label='Goblin', group='Goblins', initiative_bonus=bonus))
    state = act(identifier, 'initiative')['state']
    by_name = {row['name']: row for row in state['tokens']}
    assert by_name['Hero']['conditions'] == [dict(name='Blessed', rounds=2), dict(name='Prone', rounds=None)]
    # The pack rolls once and shares one turn.
    assert by_name['Goblin A']['initiative'] == by_name['Goblin B']['initiative'] == 12
    names = []
    for _ in range(4):
        state = act(identifier, 'turn')['state']
        names.append(next(t['label'] for t in state['tokens'] if t['id'] == state['active']))
    assert names == ['Hero', 'Goblin', 'Hero', 'Goblin'] and state['round'] == 2
    hero = next(t for t in state['tokens'] if t['name'] == 'Hero')
    # Two of the hero's turns have begun: Blessed has run out, Prone stays.
    assert hero['conditions'] == [dict(name='Prone', rounds=None)]
    act(identifier, 'hp', id=hero['id'], temp_hp=5)
    row = next(t for t in act(identifier, 'hp', id=hero['id'], delta=-7)['state']['tokens'] if t['id'] == hero['id'])
    assert (row['hp'], row['temp_hp']) == (8, None)
    state = act(identifier, 'conditions', id=hero['id'], conditions=[])['state']
    assert next(t for t in state['tokens'] if t['id'] == hero['id'])['conditions'] == []
    with pytest.raises(ValueError):
        act(identifier, 'conditions', id=hero['id'], conditions=[dict(name='Stunned', rounds=0)])


def test_an_area_moves_turns_and_takes_a_colour(library):
    identifier = scenes.create('Arena')['id']
    area = act(identifier, 'template', template=dict(shape='cone', x=20, y=20, to_x=40, to_y=30))['state']['templates'][0]
    assert area['color'] == table.TEMPLATE_COLOUR
    moved = {**area, 'x': 30, 'y': 30, 'to_x': 30, 'to_y': 50, 'color': '#3366cc'}
    assert act(identifier, 'template-update', template=moved)['state']['templates'] == [moved]
    with pytest.raises(ValueError, match='no longer'):
        act(identifier, 'template-update', template={**moved, 'id': 'gone'})
    with pytest.raises(ValueError):
        act(identifier, 'template-update', template={**moved, 'color': 'red'})
