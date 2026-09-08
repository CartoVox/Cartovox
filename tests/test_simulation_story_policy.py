"""Generation and re-simulation share the saved story and painted-class policy."""
from dataclasses import replace
from types import SimpleNamespace
import numpy as np
import pytest
from world.config import CONFIG
from world.generation_policy import story_config
from world import map_intent


@pytest.mark.parametrize('story,expected', [(-1, 41), (0, 0), (73, 73)])
def test_story_seed_resolves_without_changing_the_physical_config(story, expected):
    cfg = replace(CONFIG, seed=41, story_seed=story)
    resolved = story_config(cfg)
    assert resolved.seed == expected
    assert cfg.seed == 41
    assert replace(resolved, seed=cfg.seed) == cfg


@pytest.mark.parametrize('strength', [0.0, 0.5, 1.0, 3.0])
def test_configured_class_steer_uses_the_authors_strength(monkeypatch, strength):
    seen = {}
    climate, land = object(), np.array([[True, False]])
    tec = SimpleNamespace(map_moisture_intent=object(), map_moisture_confidence=object(),
                          map_temperature_intent=object(), map_temperature_confidence=object())
    def apply(c, intent, mask, **kwargs):
        assert c is climate and mask is land
        assert intent['moisture'] is tec.map_moisture_intent
        seen.update(kwargs)
        return {'applied': strength > 0}
    monkeypatch.setattr(map_intent, 'apply_climate_intent', apply)
    report = map_intent.apply_configured_climate_intent(
        climate, tec, land, replace(CONFIG, terrain_class_steer=strength))
    assert seen == dict(precip_steer=min(.95, .6 * strength), temp_steer=min(.95, .5 * strength))
    assert report['class_steer'] == strength
