"""Every built-in choice survives storage and agrees with first paint."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_all_builtin_palettes_survive_storage_and_first_paint():
    source = (ROOT / "web/index.html").read_text()
    bootstrap = re.search(
        r"<script data-atlas-theme-bootstrap>(.*?)</script>", source, re.S)[1]
    script = """
      const settings = require('./web/app-settings.js'), vm = require('node:vm');
      const bootstrap = BOOTSTRAP;
      const rows = [];
      for (const theme of settings.THEMES) {
        for (const prefersDark of [true, false]) {
          let saved;
          const storage = {setItem: (_, value) => saved = value, getItem: () => saved};
          settings.write(storage, {appearance: {theme}});
          const read = settings.read(storage), attrs = {}, meta = {};
          const root = {setAttribute: (key, value) => attrs[key] = value, style: {}};
          vm.runInNewContext(bootstrap, {
            document: {documentElement: root, querySelector: () => ({
              setAttribute: (key, value) => meta[key] = value})},
            window: {localStorage: storage, matchMedia: query => ({
              matches: query === '(prefers-color-scheme: light)' && !prefersDark})}
          });
          rows.push({theme, stored: read.appearance.theme, attrs,
            expected: settings.rootAttributes(read, {prefersDark}),
            scheme: root.style.colorScheme,
            expectedScheme: settings.colorScheme(attrs['data-app-theme']),
            color: meta.content, expectedColor: settings.themeColor(attrs['data-app-theme'])});
        }
      }
      process.stdout.write(JSON.stringify(rows));
    """.replace("BOOTSTRAP", json.dumps(bootstrap))
    result = subprocess.run(["node", "-e", script], cwd=ROOT,
                            capture_output=True, text=True, check=True)
    for row in json.loads(result.stdout):
        assert row["stored"] == row["theme"]
        assert row["attrs"] == row["expected"]
        assert row["scheme"] == row["expectedScheme"]
        assert row["color"] == row["expectedColor"]
