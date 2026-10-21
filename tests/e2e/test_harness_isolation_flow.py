"""These cases also pass in reverse order in the same server process."""
import pytest
from professionalization_world import build_professionalization_world

pytestmark = [pytest.mark.e2e, pytest.mark.viewports('desktop')]


@pytest.mark.parametrize('leftover', ['first-journey', 'second-journey'])
def test_each_journey_starts_from_only_its_baseline(atlas_page, leftover):
    root = atlas_page.server.data_root
    worlds = atlas_page.page.request.get(atlas_page.server.url + 'api/worlds').json()['worlds']
    assert [world['id'] for world in worlds] == ['world_professionalization']
    assert not (root / 'unknown-journal').exists()
    build_professionalization_world(root / 'worlds', world_id=leftover)
    (root / 'unknown-journal').write_text('Previous journey state')
