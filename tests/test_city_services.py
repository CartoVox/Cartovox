"""CB1 services count real premises. Client signs and server cards agree on the address."""
import json

import pytest

from city_node import run
from studio_routes.cities import dispatch_city_route
from world import city_document


@pytest.mark.parametrize('world', [False, True])
def test_service_sheet_and_named_buildings_agree_in_both_directions(tmp_path, monkeypatch, world):
    roster = {'inns': [{'name': 'Three Stars'}], 'smithies': ['Iron Gate'],
              'notables': [{'name': 'Spring', 'trade': 'innkeeper'}],
              'services': [{'kind': 'inns', 'count': 2}, {'kind': 'smiths', 'count': 1},
                           {'kind': 'temples', 'count': 1, 'names': ['Moon Temple']}]}
    data = run('const roster=' + json.dumps(roster if world else None) + """;
const recipe=recipeFor(8000);
if(roster)recipe.worldContext={version:1,design:{forest_fraction:0,farm_fraction:0},town_roster:roster};
const made=await city.generateCity({version:1,recipe});
const {boundServices}=await import('./web/city-services.js');
const links=boundServices(made);
made.names={version:1,names:links.names};
out({body:await doc.packForSave(made),names:links.names,ids:[...links.byFeature.keys()]});
""")
    monkeypatch.setattr(city_document, 'blank_root', lambda: tmp_path)
    header = city_document.create(data['body'])
    path = f"/api/cities/{header['id']}/services"
    response = dispatch_city_route('GET', path)
    assert response.status == 200
    sheet = response.body
    counts = {row['kind']: row['count'] for row in sheet['services']}
    assert counts['inns'] == len(sheet['inns']) == (2 if world else 9)
    assert counts['smiths'] == len(sheet['smithies']) == (1 if world else 5)
    assert counts['temples'] == len(sheet['temples']) == 1
    if world:
        assert sheet['inns'][0]['keeper'] == 'Spring'
        for group, name in [('inns', 'Three Stars'), ('smithies', 'Iron Gate'), ('temples', 'Moon Temple')]:
            row = sheet[group][0]
            assert row['name'] == name
            assert row['feature'] in data['ids']
            assert row['building'].startswith(header['id'] + ':')
            assert data['names'][row['feature'] + (':sign' if group == 'inns' else '')] == name
    assert dispatch_city_route('GET', path).body == sheet
    inn = sheet['inns'][0]
    key = inn['building'].split(':')[-1]
    url = f"/api/cities/{header['id']}/buildings/{key}/occupants"
    roster = dispatch_city_route('GET', url, query={'district': [inn['feature'].split(':')[0]]})
    assert roster.status == 200 and roster.body == dispatch_city_route('GET', url).body
    if world:
        assert roster.body['staff'][0]['name'] == 'Spring'
