"""Names under neighbouring tabletop tokens keep clear of one another
(web/tabletop-marks.js spreadLabels)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web" / "tabletop-marks.js"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_two_party_names_side_by_side_do_not_run_together():
    # A label is 40 px wide and 14 tall, centred under (or over) its token;
    # a second row moves it a row further. Mir and Bram stand 20 px apart,
    # Cael alone far away; Dun stands on Mir.
    script = f"""
      global.window = {{}};
      require({json.dumps(str(MODULE))});
      function label(x, y) {{
        const classes = new Set();
        return {{
          x, y, dataset: {{}},
          classList: {{
            add: name => classes.add(name), remove: (...names) => names.forEach(name => classes.delete(name)),
            toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)), contains: name => classes.has(name),
          }},
          getBoundingClientRect() {{
            if (classes.has('is-tucked')) return {{left: 0, right: 0, top: 0, bottom: 0, width: 0}};
            const row = this.dataset.row === '2' ? 16 : 0;
            const top = classes.has('is-above') ? this.y - 24 - row : this.y + 10 + row;
            return {{left: this.x - 20, right: this.x + 20, top, bottom: top + 14, width: 40}};
          }},
        }};
      }}
      const rows = [label(100, 100), label(120, 100), label(400, 100), label(100, 100), label(100, 100), label(110, 100)];
      const layer = {{querySelectorAll: () => rows}};
      window.CartoVoxTokenMarks.spreadLabels(layer);
      process.stdout.write(JSON.stringify(rows.map(row => [
        row.classList.contains('is-above') ? 'above' : row.classList.contains('is-tucked') ? 'tucked' : 'below',
        row.dataset.row || '1'])));
    """
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [
        ["below", "1"], ["above", "1"], ["below", "1"], ["below", "2"], ["above", "2"], ["tucked", "1"]]
