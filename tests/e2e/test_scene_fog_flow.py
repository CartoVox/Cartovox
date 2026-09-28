"""Fog of war at the table: the game master reveals, the players' view follows."""
from uuid import uuid4
import pytest
from playwright.sync_api import expect
from test_scene_hotspots_flow import preview
from test_standalone_scene_flow import navigating, open_scene_sections
from world import scene_interiors as interiors, scene_projects as scenes
from conftest import reveal
pytestmark=pytest.mark.e2e


def interior():
    """A house of three rooms in a row, closed doors between, made the way Step inside makes it."""
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from test_scene_interiors import picture, settlement
    town=scenes.create('Ashford',settlement_source=settlement(),image=picture(),request_id=uuid4().hex)
    return interiors.create(town['id'],50,50,storeys=1)['scene']['id']


def fog_at(page,points):
    """Whether the players' fog is opaque at each sheet % point."""
    return page.evaluate('''points=>{const canvas=document.getElementById('player-fog'),context=canvas.getContext('2d');
      return points.map(([x,y])=>context.getImageData(Math.round(x/100*(canvas.width-1)),Math.round(y/100*(canvas.height-1)),1,1).data[3]>128);}''',points)


def test_reveal_by_sight_and_area_reaches_the_players_view(atlas_page,tmp_path):
    from test_scene_fog import room_points
    identifier=interior();west,middle,east=room_points(identifier)
    page=atlas_page.page
    with navigating(atlas_page):page.goto(atlas_page.server.url.rstrip('/')+f'/scene-studio.html?scene={identifier}')
    page.locator('#scene-title').get_by_text('Inside the cottage',exact=True).wait_for()
    open_scene_sections(page)
    page.locator('#fog-status').get_by_text('0% revealed',exact=False).wait_for()
    preview(page)
    reveal(page,'#fog-sight');page.get_by_role('button',name='Reveal what a point sees',exact=True).click()
    image=page.locator('#render-preview-img');box=image.bounding_box()
    image.click(position={'x':box['width']*middle[0]/100,'y':box['height']*middle[1]/100})
    page.locator('#fog-status').get_by_text('Revealed what that point sees.',exact=False).wait_for()
    expect(page.locator('.fog-overlay')).to_be_visible()
    page.locator('.hotspot-stage').scroll_into_view_if_needed();page.screenshot(path=str(tmp_path/'fog-master.png'))
    # The players' view: only the middle room, nothing through the closed doors.
    players=page.context.new_page()
    players.goto(atlas_page.server.url.rstrip('/')+f'/scene-player.html?scene={identifier}&document=composition')
    players.wait_for_function("document.getElementById('player-map').naturalWidth>0&&!document.getElementById('player-sheet').hidden")
    players.wait_for_function('''()=>{const c=document.getElementById('player-fog');return c.width>100}''')
    assert fog_at(players,[west,middle,east])==[True,False,True]
    players.screenshot(path=str(tmp_path/'fog-players.png'))
    # Reveal the west room by hand: the players' view follows within a poll.
    page.get_by_role('button',name='Reveal an area',exact=True).click()
    image.scroll_into_view_if_needed();box=image.bounding_box()
    start=(box['x']+box['width']*(west[0]-3)/100,box['y']+box['height']*(west[1]-3)/100)
    end=(box['x']+box['width']*(west[0]+3)/100,box['y']+box['height']*(west[1]+3)/100)
    page.mouse.move(*start);page.mouse.down();page.mouse.move(*end,steps=4);page.mouse.up()
    page.locator('#fog-status').get_by_text('Area revealed.',exact=False).wait_for()
    players.wait_for_function('''([x,y])=>{const c=document.getElementById('player-fog');
      return c.getContext('2d').getImageData(Math.round(x/100*(c.width-1)),Math.round(y/100*(c.height-1)),1,1).data[3]<128}''',arg=list(west),timeout=10000)
    # Undo takes it back, for the players too.
    page.get_by_role('button',name='Undo fog change',exact=True).click()
    page.locator('#fog-status').get_by_text('Fog change undone.',exact=False).wait_for()
    players.wait_for_function('''([x,y])=>{const c=document.getElementById('player-fog');
      return c.getContext('2d').getImageData(Math.round(x/100*(c.width-1)),Math.round(y/100*(c.height-1)),1,1).data[3]>128}''',arg=list(west),timeout=10000)
    with page.expect_download() as download:page.get_by_role('button',name="Download the players' picture",exact=True).click()
    assert download.value.suggested_filename=='players-view.png'
    players.close()
