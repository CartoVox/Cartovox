"""The table's play aids: pen strokes, pinned notes, a pointer, shared health,
the players' turn order and the session recap's record of what happened."""
import json

import pytest

from world import scene_projects as scenes, tabletop as table
from test_tabletop import act


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def everything_revealed(name='Arena'):
    identifier = scenes.create(name)['id']
    act(identifier, 'options', snap=False)
    act(identifier, 'fog', op='all')
    return identifier


def test_strokes_are_drawn_erased_and_cleared_and_players_see_them(library):
    identifier = everything_revealed()
    result = act(identifier, 'draw', drawing=dict(points=[[10, 10], [20, 25.12345], [30, 30]], color='#ff0000', width=3))
    stroke = result['state']['drawings'][0]
    assert stroke['points'][1] == [20, 25.123] and stroke['width'] == 3
    act(identifier, 'draw', drawing=dict(points=[[50, 50]], color='#00ff00', width=1))
    assert len(table.read(identifier, player=True)['state']['drawings']) == 2
    act(identifier, 'draw-remove', id=stroke['id'])
    assert [row['color'] for row in table.read(identifier)['state']['drawings']] == ['#00ff00']
    act(identifier, 'draw-clear')
    assert table.read(identifier)['state']['drawings'] == []
    for bad in (dict(points=[], color='#ff0000', width=3), dict(points=[[0, 0]], color='red', width=3),
                dict(points=[[0, 0]], color='#ff0000', width=40), dict(points=[[0, 101]], color='#ff0000', width=2),
                dict(points=[[0, 0]] * (table.MAX_STROKE_POINTS + 1), color='#ff0000', width=2)):
        with pytest.raises(ValueError):
            act(identifier, 'draw', drawing=bad)


def test_pinned_notes_reach_players_only_once_shown(library):
    identifier = everything_revealed()
    result = act(identifier, 'pin', pin=dict(title='Carved warning', text='Turn back, the well is cursed', x=40, y=60))
    note = result['state']['pins'][0]
    assert not note['shown']
    assert table.read(identifier, player=True)['state']['pins'] == []
    assert 'cursed' not in json.dumps(table.read(identifier, player=True))
    act(identifier, 'pin', pin=note | dict(shown=True))
    shown = table.read(identifier, player=True)['state']['pins']
    assert shown == [dict(id=note['id'], x=40, y=60, title='Carved warning', text='Turn back, the well is cursed')]
    act(identifier, 'pin-remove', id=note['id'])
    assert table.read(identifier, player=True)['state']['pins'] == []
    with pytest.raises(ValueError):
        act(identifier, 'pin', pin=dict(title='  '))


def test_pointer_shows_on_the_player_view_without_saving_the_table(library, monkeypatch):
    identifier = everything_revealed()
    before = table.read(identifier)
    marked = table.save(identifier, dict(action='point', document='composition', x=25, y=75))
    assert marked['pointer']['x'] == 25
    after = table.read(identifier)
    assert after['revision'] == before['revision']
    assert [(row['x'], row['y']) for row in table.read(identifier, player=True)['pointer']] == [(25, 75)]
    now = table.time.time()
    monkeypatch.setattr(table.time, 'time', lambda: now + table.POINTER_SECONDS + 1)
    assert table.read(identifier, player=True)['pointer'] == []
    with pytest.raises(ValueError):
        table.save(identifier, dict(action='point', x=120, y=10))


def test_shared_health_is_a_share_never_the_hit_points(library):
    identifier = everything_revealed()
    act(identifier, 'token', token=dict(name='Ogre', label='Ogre', visible=True, hp=30, max_hp=40, x=20, y=20))
    act(identifier, 'token', token=dict(name='Hag', label='Old woman', visible=True, hp=12, max_hp=12, x=60, y=20))
    tokens = table.read(identifier, player=True)['state']['tokens']
    assert all('health' not in row for row in tokens)
    ogre = next(row for row in table.read(identifier)['state']['tokens'] if row['name'] == 'Ogre')
    act(identifier, 'token', token=ogre | dict(show_health=True))
    act(identifier, 'hp', id=ogre['id'], delta=-19)
    tokens = {row['label']: row for row in table.read(identifier, player=True)['state']['tokens']}
    assert tokens['Ogre']['health'] == 28 and 'health' not in tokens['Old woman']
    dumped = json.dumps(table.read(identifier, player=True))
    for forbidden in ('"hp"', 'max_hp', 'show_health', '"11"'):
        assert forbidden not in dumped


def test_players_turn_order_lists_only_what_they_can_see_without_numbers(library):
    identifier = everything_revealed()
    for name, visible, initiative, group in [('Rogue', True, 18, ''), ('Assassin', False, 15, ''),
                                             ('Goblin 1', True, 12, 'Goblins'), ('Goblin 2', True, 12, 'Goblins'),
                                             ('Cleric', True, 5, '')]:
        act(identifier, 'token', token=dict(name=name, label=name, visible=visible, initiative=initiative, group=group, x=30, y=30))
    gm = {row['name']: row['id'] for row in table.read(identifier)['state']['tokens']}
    order = table.read(identifier, player=True)['state']['order']
    assert [set(slot) for slot in order] == [{gm['Rogue']}, {gm['Goblin 1'], gm['Goblin 2']}, {gm['Cleric']}]
    assert 'initiative' not in json.dumps(table.read(identifier, player=True))


def test_the_recap_record_follows_the_fight(library):
    identifier = everything_revealed()
    act(identifier, 'token', token=dict(name='Ogre', label='Ogre', hp=10, max_hp=10, initiative=10, x=20, y=20))
    act(identifier, 'token', token=dict(name='Hero', label='Hero', kind='party', visible=True, hp=8, max_hp=12, initiative=15, x=40, y=20))
    ogre, hero = table.read(identifier)['state']['tokens']
    act(identifier, 'turn')
    act(identifier, 'hp', id=ogre['id'], delta=-12)
    act(identifier, 'hp', id=hero['id'], delta=7)
    act(identifier, 'conditions', id=hero['id'], conditions='Blessed 3')
    act(identifier, 'token', token=table.read(identifier)['state']['tokens'][0] | dict(visible=True))
    act(identifier, 'pin', pin=dict(title='Map of the mine', shown=True))
    act(identifier, 'end-combat')
    events = table.read(identifier)['state']['events']
    assert [(row['kind'], row['name'], row['value']) for row in events] == [
        ('reveal', '', 'all'), ('shown', 'Hero', None), ('round', '', 1), ('turn', 'Hero', None),
        ('harm', 'Ogre', 12), ('defeated', 'Ogre', None), ('heal', 'Hero', 4), ('conditions', 'Hero', 'Blessed'),
        ('shown', 'Ogre', None), ('pin', 'Map of the mine', None), ('end', '', 1)]
    assert 'events' not in table.read(identifier, player=True)['state']
    act(identifier, 'events-clear')
    assert table.read(identifier)['state']['events'] == []


def test_a_table_saved_before_the_play_aids_still_opens(library):
    identifier = everything_revealed()
    folder = scenes.resolve(identifier)
    saved = json.loads((folder / table.FILENAME).read_text())
    for state in saved['maps'].values():
        for key in ('drawings', 'pins', 'events'):
            state.pop(key)
    (folder / table.FILENAME).write_text(json.dumps(saved))
    assert table.read(identifier)['state']['drawings'] == []


def test_an_area_carries_its_mark_to_the_players_foundry_and_the_recap(library):
    identifier = everything_revealed()
    act(identifier, 'template', template=dict(shape='circle', x=40, y=40, to_x=45, to_y=40, label='  Difficult terrain '))
    area = table.read(identifier, player=True)['state']['templates'][0]
    assert area['label'] == 'Difficult terrain'
    last = table.read(identifier)['state']['events'][-1]
    assert (last['kind'], last['name'], last['value']) == ('area', 'Difficult terrain', 'circle')
    templates = table.foundry_pieces(identifier, 1000, 1000, 50, 5)['templates']
    assert templates[0]['flags'] == {'cartovox': {'label': 'Difficult terrain'}}
    with pytest.raises(ValueError):
        act(identifier, 'template', template=dict(shape='line', x=1, y=1, to_x=9, to_y=9, label='x' * 41))


def test_the_game_master_shows_the_players_a_place_and_holds_their_screen(library):
    import base64
    import io
    from PIL import Image
    identifier = everything_revealed()
    before = table.read(identifier)
    result = act(identifier, 'show-here', x=30, y=40, span=25)
    view = result['display']['view']
    assert (view['x'], view['y'], view['span']) == (30, 40, 25)
    # Neither moving the players' view nor holding their screen saves the table.
    assert table.read(identifier)['revision'] == before['revision']
    assert table.read(identifier, player=True)['display']['view'] == view
    picture = io.BytesIO()
    Image.new('RGB', (8, 8), '#336699').save(picture, 'PNG')
    url = 'data:image/png;base64,' + base64.b64encode(picture.getvalue()).decode()
    held = act(identifier, 'hold', caption='Back in five minutes', picture=url)['display']['hold']
    assert held['caption'] == 'Back in five minutes' and len(held['picture']) == 16
    assert table.hold_picture(identifier, 'composition', None) == (picture.getvalue(), 'image/png')
    assert table.read(identifier, player=True)['display']['hold'] == held
    for bad in ('data:text/html;base64,PGI+', 'data:image/png;base64,' + base64.b64encode(b'not a png').decode()):
        with pytest.raises(ValueError):
            act(identifier, 'hold', picture=bad)
    act(identifier, 'release')
    assert table.read(identifier, player=True)['display']['hold'] is None
    assert table.hold_picture(identifier, 'composition', None) is None


def test_a_held_screen_and_the_shown_place_survive_a_restart(library, monkeypatch):
    import base64
    import io
    from PIL import Image
    identifier = everything_revealed()
    view = act(identifier, 'show-here', x=30, y=40, span=25)['display']['view']
    picture = io.BytesIO()
    Image.new('RGB', (8, 8), '#336699').save(picture, 'PNG')
    url = 'data:image/png;base64,' + base64.b64encode(picture.getvalue()).decode()
    held = act(identifier, 'hold', caption='Back in five minutes', picture=url)['display']['hold']
    revision = table.read(identifier)['revision']
    # The picture is a file of its own beside the display file, which names it.
    folder = scenes.resolve(identifier)
    saved = json.loads((folder / table.DISPLAY_FILENAME).read_text())
    [row] = saved['maps'].values()
    assert 'picture' not in row and row['picture_type'] == 'image/png'
    assert (folder / table.HOLD_FOLDER / row['picture_file']).read_bytes() == picture.getvalue()
    # A restarted app has nothing in memory; the folder's display file has it.
    monkeypatch.setattr(table, '_DISPLAY', {})
    monkeypatch.setattr(table, '_HOLD_PICTURES', {})
    monkeypatch.setattr(table, '_DISPLAY_READ', set())
    assert table.read(identifier, player=True)['display'] == dict(view=view, hold=held, ambience=None)
    assert table.hold_picture(identifier, 'composition', None) == (picture.getvalue(), 'image/png')
    # It is kept beside the table, never as a table edit.
    assert table.read(identifier)['revision'] == revision
    act(identifier, 'release')
    # A released screen leaves no picture behind.
    assert not (folder / table.HOLD_FOLDER).exists()
    monkeypatch.setattr(table, '_DISPLAY', {})
    monkeypatch.setattr(table, '_DISPLAY_READ', set())
    assert table.read(identifier, player=True)['display'] == dict(view=view, hold=None, ambience=None)


def test_a_picture_kept_inline_in_the_display_file_moves_beside_it(library, monkeypatch):
    import base64
    import io
    from PIL import Image
    identifier = everything_revealed()
    folder = scenes.resolve(identifier)
    key = 'composition@' + str(table.read(identifier)['floor'])
    picture = io.BytesIO()
    Image.new('RGB', (8, 8), '#663399').save(picture, 'PNG')
    (folder / table.DISPLAY_FILENAME).write_text(json.dumps(dict(version=1, maps={key: dict(
        hold=dict(caption='Intermission', picture='x'), picture_type='image/png',
        picture=base64.b64encode(picture.getvalue()).decode())})))
    monkeypatch.setattr(table, '_DISPLAY', {})
    monkeypatch.setattr(table, '_HOLD_PICTURES', {})
    monkeypatch.setattr(table, '_DISPLAY_READ', set())
    held = table.read(identifier, player=True)['display']['hold']
    assert held['caption'] == 'Intermission' and len(held['picture']) == 16
    assert table.hold_picture(identifier, 'composition', None) == (picture.getvalue(), 'image/png')
    [row] = json.loads((folder / table.DISPLAY_FILENAME).read_text())['maps'].values()
    assert 'picture' not in row
    assert (folder / table.HOLD_FOLDER / row['picture_file']).read_bytes() == picture.getvalue()


def test_auras_elevation_and_facing_reach_the_players_and_foundry(library):
    identifier = everything_revealed()
    act(identifier, 'token', token=dict(name='Sir Brannoc', label='Brannoc', kind='party', visible=True, x=50, y=50,
                                        aura=10, aura_color='#ffcc00', elevation=30, facing=90))
    act(identifier, 'token', token=dict(name='Rat', label='Rat', visible=True, x=20, y=20))
    brannoc, rat = table.read(identifier, player=True)['state']['tokens']
    assert (brannoc['aura'], brannoc['aura_color'], brannoc['elevation'], brannoc['facing']) == (10, '#ffcc00', 30, 90)
    assert not {'aura', 'elevation', 'facing'} & set(rat)
    tokens = table.foundry_pieces(identifier, 1000, 1000, 50, 5)['tokens']
    assert (tokens[0]['elevation'], tokens[0]['rotation']) == (30, 90)
    assert tokens[0]['flags']['cartovox']['aura'] == {'radius': 10, 'color': '#ffcc00', 'distance': 10}
    assert (tokens[1]['elevation'], tokens[1]['rotation']) == (0, 0) and 'aura' not in tokens[1]['flags']['cartovox']
    # The aura is not a light (a light would light the ground in a dark
    # scene): its flags carry the radius in Foundry's units as well (a 5 ft
    # square here, Foundry's square 5 units), for the module to draw a ring.
    assert tokens[0]['flags']['cartovox']['aura']['distance'] == 10
    assert 'light' not in tokens[0] and 'light' not in tokens[1]
    metric = table.foundry_pieces(identifier, 1000, 1000, 50, 1.524)['tokens'][0]['flags']['cartovox']['aura']
    assert metric['distance'] == round(10 / 5 * 1.524, 2)
    for bad in (dict(aura=-1), dict(aura_color='gold'), dict(facing=360), dict(elevation='high')):
        with pytest.raises(ValueError):
            act(identifier, 'token', token=dict(name='Bad', label='Bad', **bad))


def test_table_drawings_and_notes_reach_universal_vtt_and_atlas(library):
    import base64
    import io
    import zipfile
    from PIL import Image
    from studio_routes.actions import post_vtt_export
    identifier = everything_revealed()
    act(identifier, 'draw', drawing=dict(points=[[10, 50], [90, 50]], color='#ff0000', width=6))
    act(identifier, 'pin', pin=dict(title='Carved warning', text='Turn back', x=25, y=75, shown=True))
    act(identifier, 'pin', pin=dict(title='Trap', text='Pit under the rug', x=50, y=50))

    # The picture is the scene drawn on the server (CS-1), here at 20 pixels a square.
    def export(kind, **extra):
        result = post_vtt_export(dict(format=kind, scene_id=identifier, pixels_per_grid=20, **extra), {}, {})
        assert result.status == 200, result.body
        return result.body

    def decoded(url):
        return base64.b64decode(url.split(',', 1)[1])

    plain = export('dd2vtt')
    assert 'extra' not in plain
    with Image.open(io.BytesIO(base64.b64decode(json.loads(decoded(plain['data_url']))['image']))) as untouched:
        middle = (untouched.width // 2, untouched.height // 2)
        red, green, blue = untouched.convert('RGB').getpixel(middle)
        assert not (red > 200 and green < 60 and blue < 60)
    marked = export('dd2vtt', table_drawings=True, table_notes=True)
    uvtt = json.loads(decoded(marked['data_url']))
    # The stroke is in the picture, red across the middle, as the players saw it.
    with Image.open(io.BytesIO(base64.b64decode(uvtt['image']))) as drawn:
        red, green, blue = drawn.convert('RGB').getpixel(middle)
        assert red > 200 and green < 60 and blue < 60
    [beside] = marked['extra']
    assert beside['name'] == marked['name'].removesuffix('.dd2vtt') + '.notes.json'
    sidecar = json.loads(decoded(beside['data_url']))
    size = uvtt['resolution']['map_size']
    assert sidecar['format'] == 'cartovox-table-notes' and sidecar['map_size'] == size
    warning = next(row for row in sidecar['notes'] if row['title'] == 'Carved warning')
    assert warning['shown'] and warning['text'] == 'Turn back'
    assert warning['position'] == dict(x=round(size['x'] * .25, 4), y=round(size['y'] * .75, 4))
    assert not next(row for row in sidecar['notes'] if row['title'] == 'Trap')['shown']

    with zipfile.ZipFile(io.BytesIO(decoded(export('atlas', table_drawings=True, table_notes=True)['data_url']))) as archive:
        names = archive.namelist()
        scene = json.loads(next(archive.read(name) for name in names if name.endswith('.atlasmap')))['state']
        texts = [archive.read(name).decode() for name in names if '/notes/note-' in name]
        [picture] = [name for name in names if name.endswith('.png')]
        with Image.open(io.BytesIO(archive.read(picture))) as sheet:
            width, height = sheet.size
    [stroke] = [row for row in scene['objects']['drawings'].values() if row['id'].startswith('table-drawing-')]
    assert stroke['kind'] == 'drawing' and stroke['color'] == '#ff0000' and stroke['width'] == round(6 * width / 400)
    assert stroke['points'] == [dict(x=pytest.approx(width / 10), y=pytest.approx(height / 2)),
                                dict(x=pytest.approx(width * .9), y=pytest.approx(height / 2))]
    pins = {row['label']: row for row in scene['objects']['pins'].values()}
    assert pins['Carved warning']['gmOnly'] is False and pins['Trap']['gmOnly'] is True
    assert any('Pit under the rug' in text for text in texts)
    with zipfile.ZipFile(io.BytesIO(decoded(export('atlas')['data_url']))) as archive:
        scene = json.loads(next(archive.read(name) for name in archive.namelist() if name.endswith('.atlasmap')))['state']
    assert not scene['objects']['drawings'] and not scene['objects']['pins']


def test_the_foundry_module_carries_table_drawings_and_notes_only_when_asked(library):
    import base64
    import io
    import zipfile
    from PIL import Image
    from studio_routes.actions import post_vtt_export
    identifier = everything_revealed()
    act(identifier, 'draw', drawing=dict(points=[[10, 50], [90, 50]], color='#ff0000', width=6))
    act(identifier, 'pin', pin=dict(title='Trap', text='Pit under the rug', x=50, y=50))
    act(identifier, 'token', token=dict(name='Brannoc', label='Brannoc', kind='party', visible=True, x=50, y=50,
                                        aura=10, aura_color='#ffcc00'))
    picture = io.BytesIO()
    Image.new('RGB', (200, 200), '#808080').save(picture, 'PNG')
    image = 'data:image/png;base64,' + base64.b64encode(picture.getvalue()).decode()

    def scene(**boxes):
        result = post_vtt_export(dict(format='foundry', scene_id=identifier, image_data_url=image, **boxes), {}, {})
        assert result.status == 200, result.body
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(result.body['data_url'].split(',', 1)[1]))) as archive:
            module = archive.namelist()[0].split('/', 1)[0]
            return (json.loads(archive.read(f'{module}/content.json'))['scenes'][0]['document'],
                    archive.read(f'{module}/importer.js').decode(), archive.read(f'{module}/README.txt').decode())

    def table_notes(document):
        return [note for note in document['notes'] if note['key'].startswith('hotspot:table-note-')]

    bare, importer, readme = scene()
    assert not bare['drawings'] and not table_notes(bare)
    # The tokens go whatever the boxes say; an aura is a ring the module draws, not a light.
    [token] = bare['tokens']
    assert 'light' not in token and token['flags']['cartovox']['aura']['distance'] > 0
    assert "Hooks.on('refreshToken', drawAura)" in importer and 'lights nothing' in readme
    drawings_only, _, _ = scene(table_drawings=True)
    assert len(drawings_only['drawings']) == 1 and not table_notes(drawings_only)
    both, _, _ = scene(table_drawings=True, table_notes=True)
    assert len(both['drawings']) == 1 and [note['text'] for note in table_notes(both)] == ['Trap']
