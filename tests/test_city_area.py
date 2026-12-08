"""An optional urban area on a city recipe, and the pre-area plans it must preserve."""
import hashlib
import json
import subprocess

from city_node import NODE, ROOT


def test_ordinary_plans_and_encoded_districts_keep_their_pre_area_fingerprints():
    # Captured on f3f3af883, before the area path existed. The parity fixture
    # fingerprints the entire plan (except elapsed time) and every district's CVD1 bytes.
    old = {
        'village-150': '163c388a184c8709cfc8af42ae7858537b605afe8bae5fc49a76f13d64f8e8af',
        'city-60000-river': '8f24cf2e60b5b262d7afdf60cb7c62aefbcf9ff3eacec30ff048ef9d5f9dbc0a',
    }
    result = subprocess.run([NODE, 'tests/fixtures/city-engines/parity.mjs', *old],
                            cwd=ROOT, check=True, capture_output=True, text=True)
    for name, output in json.loads(result.stdout).items():
        assert hashlib.sha256(json.dumps(output, sort_keys=True).encode()).hexdigest() == old[name]
