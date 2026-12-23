"""The room key: a dungeon scene's numbered rooms, edited and numbered on the map."""
import json

import pytest
from playwright.sync_api import expect

from conftest import reveal
from test_art_capacity_flow import open_scene
from test_map_objects import item
from browser_helpers import wait_for_answer

pytestmark = pytest.mark.e2e


def _floor(room, left, top, columns, rows, height=500.0):
    cell = 1000 / 20
    w, h = columns * cell, rows * cell
    return item(id=f'roomfloor-{room}_0', kind='rectangle', name='Room floor', x=(left * cell + w / 2) / 10,
                y=(top * cell + h / 2) / height * 100, size=h / 10, aspect=w / h)


def test_the_room_key_numbers_rooms_keeps_an_edit_and_puts_numbers_on_the_map(atlas_page, tmp_path):
    page = open_scene(atlas_page)
    objects = [_floor('a', 1, 1, 4, 4), _floor('b', 10, 1, 4, 3),
               item(id='s1', kind='sarcophagus', name='Sarcophagus', x=12.5, y=25, size=1),
               item(id='al', kind='altar', name='Altar', x=57.5, y=25, size=1)]
    recipe = tmp_path / 'crypt.json'
    recipe.write_text(json.dumps(dict(format='atlas-cartography-recipe', version=1, name='Crypt', settings=dict(
        base='full', layers=['scene', 'objects', 'captions'], appearance=dict(objects=objects, scene=dict(
            space='local', canvas='wide', columns=20, cell_size=5, unit='ft'))))))
    page.locator('#render-import-recipe').set_input_files(recipe)
    page.locator('#render-recipe-status').get_by_text('Recipe loaded.', exact=False).wait_for()
    reveal(page, '#scene-room-key')
    page.locator('#scene-room-key').evaluate('el => el.open = true')
    rooms = page.locator('#scene-room-key-rooms li')
    expect(rooms).to_have_count(2, timeout=30000)
    expect(rooms.nth(0).locator('[data-field="title"]')).to_have_value('Crypt')
    expect(rooms.nth(1).locator('[data-field="title"]')).to_have_value('Shrine')
    expect(page.locator('#scene-room-key-status')).to_contain_text('2 rooms')
    rooms.nth(0).locator('[data-field="title"]').fill('Tomb of the Ash King')
    rooms.nth(0).locator('[data-room-save]').click()
    expect(rooms.nth(0).locator('[data-room-revert]')).to_be_visible()
    expect(rooms.nth(0).locator('[data-field="title"]')).to_have_value('Tomb of the Ash King')
    page.locator('#scene-room-key-numbers').check()
    expect(page.locator('#scene-room-key-numbers')).to_be_checked()
    scene = page.evaluate("async () => (await (await fetch('/api/scenes')).json()).scenes[0].id")
    wait_for_answer(page, """async id => {
      const key = await (await fetch('/api/scenes/' + id + '/room-key')).json();
      return key.numbers_shown && key.rooms[0].title === 'Tomb of the Ash King';
    }""", scene, timeout=30)
    with page.expect_download() as event:
        page.locator('#scene-room-key-players').click()
    text = open(event.value.path(), encoding='utf-8').read()
    assert '## 1. Tomb of the Ash King' in text and '*GM:*' not in text
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
