"""The live Brief preview keeps its terrain inputs when the picture grows."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_hidden_brief_waits_then_draws_the_current_picture_size():
    module = json.dumps(str(ROOT / "web" / "brief-live-preview.js"))
    probe = """
      const api = require(MODULE);
      const calls = [];
      let timer, reveal, dpr = 2;
      Object.defineProperty(globalThis, 'devicePixelRatio', {get: () => dpr});
      const image = {clientWidth: 0, getClientRects() { return this.clientWidth ? [{}] : []; }};
      const document = {getElementById: id => id === 'brief-reading-land-img' ? image : null};
      const preview = api.create({
        document, seed: () => 22, preset: () => 'archipelago',
        inputs: () => ({brief: {thesis: 'Cold volcanic archipelago'}}),
        fetch: async (_url, options) => { calls.push(JSON.parse(options.body));
          return {ok: false, json: async () => ({})}; },
        setTimeout: callback => { timer = callback; },
        IntersectionObserver: class {
          constructor(callback) { reveal = callback; }
          observe() {}
          disconnect() {}
        },
      });
      preview.init();
      preview.schedule();
      timer();
      if (calls.length !== 0) throw new Error('hidden Brief requested a picture');
      image.clientWidth = 530;
      reveal([{isIntersecting: true}]);
      setImmediate(() => {
        dpr = 1;
        image.clientWidth = 220;
        preview.schedule();
        timer();
        process.stdout.write(JSON.stringify(calls));
      });
    """.replace("MODULE", module)
    response = subprocess.run([NODE, "-e", probe], check=True, capture_output=True, text=True)
    base = {"seed": 22, "preset": "archipelago", "width": 240, "height": 120,
            "brief": {"thesis": "Cold volcanic archipelago"}}
    assert json.loads(response.stdout) == [dict(base, picture_width=1060), base]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_live_note_is_said_again_after_a_language_change():
    """The note is a live saying (web/interface-language.js resay), so a
    language switch writes it again instead of leaving the English."""
    module = json.dumps(str(ROOT / "web" / "brief-live-preview.js"))
    probe = """
      const api = require(MODULE);
      let timer, line = null;
      const holder = {insertAdjacentElement: (_where, element) => { line = element; }};
      const image = {clientWidth: 200, dataset: {}, getClientRects: () => [{}], setAttribute() {},
        closest: selector => selector === '.brief-reading-pictures' ? holder : null};
      const document = {
        getElementById: id => id === 'brief-reading-land-img' ? image
          : (id === 'brief-reading-live-note' ? line : null),
        createElement: () => ({attributes: {}, dataset: {},
          setAttribute(name, value) { this.attributes[name] = value; }}),
      };
      const preview = api.create({
        document, seed: () => 22, inputs: () => ({}),
        fetch: async () => ({ok: true, json: async () => ({thumbnail: 'data:image/png;base64,AA'})}),
        setTimeout: callback => { timer = callback; },
      });
      preview.init();
      preview.schedule();
      timer();
      setTimeout(() => process.stdout.write(JSON.stringify([line.textContent, line.attributes])), 20);
    """.replace("MODULE", module)
    response = subprocess.run([NODE, "-e", probe], check=True, capture_output=True, text=True)
    text, attributes = json.loads(response.stdout)
    assert text == "Seed 22, drawn from your brief as it stands."
    assert attributes == {"role": "status", "data-i18n-live": ""}
