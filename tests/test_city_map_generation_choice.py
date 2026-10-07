"""City drawing is an output choice, separate from world simulation."""
from unittest.mock import patch

from test_studio_job_routes import _dispatch
from world.config import CONFIG
from world.world_recipe import normalise_recipe


def test_generate_launch_and_recipe_keep_city_map_choice(tmp_path):
    body = {'seed': 3, 'preset': 'balanced', 'tier': 'full', 'atlas': False,
            'atlas_options': {'city_maps': False}}
    response, launcher = _dispatch(tmp_path, '/api/generate', body)
    assert response.status == 200
    with patch('world.job_runners.run_generation') as run:
        launcher.launches[0].runner('handle')
    assert run.call_args.args[1].atlas_options['city_maps'] is False
    recipe = normalise_recipe({'kind': 'cartovox-world-recipe', 'schema_version': 1, **body})
    assert not recipe['problems']
    assert recipe['recipe']['atlas_options']['city_maps'] is False
    assert CONFIG.generate_city_maps is True


def test_invalid_city_flag_does_not_start_a_world(tmp_path):
    response, launcher = _dispatch(tmp_path, '/api/generate', {'atlas': False, 'atlas_options': {'city_maps': 'false'}})
    assert response.status == 400 and not launcher.launches
