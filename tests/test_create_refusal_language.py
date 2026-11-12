"""Create's refusals of an area's size or position, or of a seed list, reach
authors in their own language: the route sends the message beside the English."""
import json
import re
from pathlib import Path

import pytest

from studio_routes.actions import post_search
from studio_routes.create import post_brief_placement, post_brief_sizing
from world.ui_text import english, keys

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ('de', 'fr', 'es', 'pt', 'pl')


def said(message, catalogue):
    """The message in a catalogue's language, as web/interface-language.js says it.
    A figure ({number, digits, grouping, text}) is not a message: the client writes
    its number in the reader's own marks, so here it stands as its English text."""
    if 'text' in message and 'number' in message:
        return message['text']
    values = {name: said(value, catalogue) if isinstance(value, dict) else str(value)
              for name, value in message['values'].items()}
    return re.sub(r'\{(\w+)\}', lambda match: values.get(match.group(1), match.group(0)),
                  catalogue[message['key']])


@pytest.mark.parametrize('answer', [
    lambda: post_brief_sizing({'sizing': dict(region=dict(shape='circle', lat=25, lon=179, radius_km=500),
                                              distance=2501)}),
    lambda: post_brief_sizing({'sizing': dict(region=dict(shape='rect', lat=89), height=400, width=800)}),
    lambda: post_brief_sizing({'sizing': dict(region={'shape': 'polygon'})}),
    lambda: post_brief_placement({'placement': dict(origin=dict(lat=10, lon=20), mode='offset',
                                                    distance=50000)}),
    lambda: post_brief_placement({'placement': dict(origin=dict(lat=100, lon=20), mode='at')}),
    lambda: post_search({'seed_plan': {'mode': 'list', 'seeds': '1 -2'}}, {}, {}),
    lambda: post_search({'seed_plan': {'mode': 'list', 'seeds': [2 ** 31]}}, {}, {}),
])
def test_a_refusal_is_sent_as_a_translatable_message(answer):
    result = answer()
    assert result.status == 400
    message = result.body['i18n']['error']
    assert english(message) == result.body['error']
    for language in LANGUAGES:
        catalogue = json.loads((ROOT / f'web/locales/{language}.json').read_text(encoding='utf-8'))['messages']
        assert keys(message) <= catalogue.keys()
        assert said(message, catalogue) != result.body['error']


def test_a_refused_size_names_its_bound_in_words():
    result = post_brief_sizing({'sizing': dict(region=dict(shape='circle', lat=25, lon=179, radius_km=500),
                                               distance=2501)})
    assert result.body['error'] == 'Radius in km must be a finite number from 10 to 2500.'
    german = json.loads((ROOT / 'web/locales/de.json').read_text(encoding='utf-8'))['messages']
    assert said(result.body['i18n']['error'], german) == 'Radius in km muss eine endliche Zahl von 10 bis 2500 sein.'
