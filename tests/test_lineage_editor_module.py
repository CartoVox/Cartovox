"""Compact tree layout keeps ancestors above children and siblings apart."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which('node')


@pytest.mark.skipif(not NODE, reason='node is required for the layout module')
@pytest.mark.parametrize('columns', [1, 2])
def test_vertical_layout_has_room_for_every_branch_and_multiple_origins(columns):
    rows = [
        {'id': 'old', 'parent_ids': []}, {'id': 'other', 'parent_ids': []},
        {'id': 'third', 'parent_ids': []},
        {'id': 'union', 'parent_ids': ['old', 'other']},
        {'id': 'island', 'parent_ids': ['third']},
        {'id': 'late', 'parent_ids': ['union', 'island']},
    ]
    module = Path(__file__).resolve().parents[1] / 'web/lineage-editor.js'
    script = f"""
      const {{layout}} = require({json.dumps(str(module))});
      const result = layout({json.dumps(rows)}, {{vertical:true,columns:{columns}}});
      process.stdout.write(JSON.stringify({{...result,positions:Object.fromEntries(result.positions)}}));
    """
    result = subprocess.run([NODE, '-e', script], capture_output=True, text=True, check=True)
    value = json.loads(result.stdout)
    positions = value['positions']
    for row in rows:
        point = positions[row['id']]
        assert 0 <= point['x'] <= value['width'] - 200
        assert 0 <= point['y'] <= value['height'] - 54
        for parent in row['parent_ids']:
            assert positions[parent]['y'] + 54 < point['y']
    points = list(positions.values())
    for index, point in enumerate(points):
        for other in points[index + 1:]:
            assert abs(point['x'] - other['x']) >= 200 or abs(point['y'] - other['y']) >= 54
