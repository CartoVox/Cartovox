"""The Campaign overview's "+N" marks never sit on a written place name."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web" / "campaign-labels.js"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_pin_under_a_long_name_folds_into_that_name():
    script = f"""
      const labels = require({json.dumps(str(MODULE))});
      const items = [
        {{id: 'long', x: 100, y: 100, label: 'The Marrow Reach Hold', priority: 2, radius: 4.8}},
        {{id: 'under', x: 160, y: 101, label: 'Brin', priority: 0, radius: 4.8}},
        {{id: 'far', x: 400, y: 300, label: 'Ost', priority: 0, radius: 4.8}},
      ];
      process.stdout.write(JSON.stringify(labels.thin(items, {{unit: 1, offset: 9}}).clusters));
    """
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    # Farther from the long name's pin than a cluster reaches, but under its
    # letters: it joins that name instead of drawing its own mark there.
    assert json.loads(result.stdout) == [{"id": "long", "x": 100, "y": 100, "members": ["under"]}]
