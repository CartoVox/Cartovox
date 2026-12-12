"""CB2: a city's growth as lore the Compendium reads (world/city_world.py growth_lore,
world/gazetteer.py), its quarters named in the town's own tongue, nothing invented."""
from world.city_world import growth_lore
from world import gazetteer as gz


def _header(districts=3):
    entries = [
        {'kind': 'began', 'stage': 0, 'year': 812, 'nucleus': 'ford', 'planned': False, 'district': 'd1'},
        {'kind': 'stage', 'stage': 1, 'year': 930, 'name': 'Market town', 'district': 'd1'},
        {'kind': 'walls', 'stage': 1, 'year': 930},
        {'kind': 'burnt', 'stage': 2, 'year': 1250, 'title': 'Sacked: by raiders', 'district': 'd2'},
        {'kind': 'stage', 'stage': 2, 'year': None, 'name': 'Faubourgs', 'district': 'd3'},
        {'kind': 'invented', 'stage': 3, 'year': 1300},
    ]
    quarters = [{'id': f'd{k + 1}', 'type': 'residential'} for k in range(districts)]
    return {'plan': {'districts': [{'id': 'arterials', 'type': 'network'}, *quarters], 'growth': {'entries': entries}}}


def test_the_growth_is_read_with_its_quarters_named_and_nothing_added():
    names = {'d1': 'Wicoscaer', 'd2': 'Jarnabrimoy'}
    rows = growth_lore(_header(), names)
    assert [r['kind'] for r in rows] == ['began', 'stage', 'walls', 'burnt', 'stage']
    assert rows[0]['quarter'] == 'Wicoscaer' and rows[3]['quarter'] == 'Jarnabrimoy'
    # A quarter the author has not named stays unnamed; an undated stage stays undated.
    assert rows[4]['quarter'] is None and rows[4]['year'] is None
    # A town planned whole is one quarter: its entries name none.
    assert all(r['quarter'] is None for r in growth_lore(_header(districts=1), names))


def test_the_dossier_says_each_entry_dated_and_translatable():
    items = gz._city_growth_items(growth_lore(_header(), {'d1': 'Wicoscaer', 'd2': 'Jarnabrimoy'}))
    said = [str(item) for item in items]
    assert said[0] == '812: It began as a hamlet where its road crossed the river.'
    assert said[1] == '930: Market town: built mostly in Wicoscaer.'
    assert said[2] == '930: Its first walls stood.'
    assert said[3] == '1250: Sacked: by raiders: Jarnabrimoy burnt, and was rebuilt.'
    assert said[4] == 'Faubourgs.'
    # Each is a message the reader's language says, its stage name a message too.
    assert items[1].message()['values']['what']['values']['stage']['key'] == 'Market town'
