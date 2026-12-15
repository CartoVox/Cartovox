"""Only a requested address is populated. City saves contain the author's edits."""
from copy import deepcopy

from world.city_occupants import occupants


def test_occupants_follow_a_stable_address_in_its_language_and_preserve_kept_edits():
    row = {'at': [22, 13], 'use': 'house', 'people': 5, 'trade': 'baker'}
    city = {'seed': 1, 'id': 'Saltmere', 'author': {'buildings': {'0123abcd': row}}}
    world = {'seed': 91, 'tongue': 'vahlen', 'faith': 'Small Hours'}
    family = occupants(city, '0123abcd', world=world)['household']
    assert len(family) == len({p['name'] for p in family}) == 5
    assert all(p['faith'] == 'Small Hours' and p['age'] >= 0 for p in family)
    assert family[0]['trade'] == 'baker' and family[0]['key'] in family[-1]['kin']
    assert occupants(city, 0x123abcd, world=world)['household'] == family
    assert occupants(city, 0x123abcd, world=dict(world, seed=92))['household'] != family
    row['occupants'] = {family[1]['key']: {'keep': True, 'name': 'Lea', 'edits': {'age': 48}}}
    before = deepcopy(row)
    kept = occupants(city, 0x123abcd, world=world)['household']
    assert kept[1]['name'] == 'Lea' and kept[1]['age'] == 48 and kept[1]['keep']
    assert kept[0] == family[0] and before == row


def test_the_building_calls_for_its_own_people():
    city = {'seed': 10, 'id': 'Oak', 'premises': {'people': 4}}
    def roster(use):
        city['premises']['use'] = use
        return occupants(city, 123)
    assert [p['role'] for p in roster('workshop')['staff']][:3] == ['master', 'journeyman', 'apprentice']
    assert {p['role'] for p in roster('inn')['staff']} >= {'keeper', 'regular'}
    assert {p['role'] for p in roster('temple')['members']} >= {'priest'}
    assert len(roster('barracks')['garrison']) >= 2
    assert 'members' in roster('guildhall')
    assert not roster('ruin')
