"""Deep Time starting-crust authoring contracts."""

from __future__ import annotations

import io
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
import pytest

from world.geologic_history import (
    CycleConfig,
    GeologicCycle,
    render_initial_continent_preview,
    with_tectonic_tempo,
)


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run_editor(script: str):
    module = (ROOT / "web" / "deep-time-editor.js").as_posix()
    source = f"""
      const editor = require({json.dumps(module)});
      {script}
    """
    completed = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=30)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return json.loads(completed.stdout)


def test_generated_preview_is_the_exact_deterministic_cycle_mask():
    cfg = CycleConfig(seed=918, width=96, height=48, n_plates=8)
    first = render_initial_continent_preview(cfg)
    second = render_initial_continent_preview(cfg)
    assert first == second
    with Image.open(io.BytesIO(first)) as image:
        assert image.size == (96, 48)
        pixels = np.asarray(image.convert("RGB"))
    shown_mask = pixels[..., 0] >= 128
    np.testing.assert_array_equal(shown_mask, GeologicCycle(cfg).initial_mask)


def test_tectonic_tempo_profiles_change_motion_without_mutating_other_settings():
    cfg = CycleConfig(seed=41, duration_myr=300, width=96, height=48)
    gentle = with_tectonic_tempo(cfg, "gentle")
    measured = with_tectonic_tempo(cfg, "measured")
    restless = with_tectonic_tempo(cfg, "restless")
    assert gentle.plate_speed_max_deg_myr < measured.plate_speed_max_deg_myr
    assert measured.plate_speed_max_deg_myr < restless.plate_speed_max_deg_myr
    assert gentle.motion_reorientation < restless.motion_reorientation
    assert gentle.seed == restless.seed == cfg.seed
    assert gentle.duration_myr == restless.duration_myr == cfg.duration_myr
    with pytest.raises(ValueError, match="tectonic tempo"):
        with_tectonic_tempo(cfg, "catastrophic")


def test_custom_mask_keeps_enough_world_ocean_for_a_plate_cycle():
    cfg = CycleConfig(seed=4, width=48, height=24, n_plates=6)
    with pytest.raises(ValueError, match="connected ocean"):
        GeologicCycle(cfg, np.ones((24, 48), dtype=bool))


@pytest.mark.skipif(NODE is None, reason="node is required for editor geometry")
def test_mask_audit_wraps_landmasses_across_the_map_seam():
    result = _run_editor("""
      const width = 8, height = 5;
      const mask = new Uint8Array(width * height);
      for (const y of [2, 3]) { mask[y * width] = 1; mask[y * width + 7] = 1; }
      process.stdout.write(JSON.stringify(editor.analyseMask(mask, width, height)));
    """)
    assert result["componentCount"] == 1
    assert result["largestComponentShare"] == 1
    assert 0 < result["landFraction"] < 1


@pytest.mark.skipif(NODE is None, reason="node is required for editor geometry")
def test_one_click_fill_accepts_only_a_closed_ocean_region():
    result = _run_editor("""
      const width = 12, height = 9;
      const rgba = new Uint8ClampedArray(width * height * 4);
      for (let i = 0; i < width * height; i++) {
        rgba[i * 4] = 7; rgba[i * 4 + 1] = 17;
        rgba[i * 4 + 2] = 28; rgba[i * 4 + 3] = 255;
      }
      const land = (x, y) => {
        const i = (y * width + x) * 4;
        rgba[i] = rgba[i + 1] = rgba[i + 2] = rgba[i + 3] = 255;
      };
      for (let x = 3; x <= 8; x++) { land(x, 2); land(x, 6); }
      for (let y = 2; y <= 6; y++) { land(3, y); land(8, y); }
      const filled = editor.fillEnclosedRgba(rgba, width, height, 5, 4);
      const outside = editor.fillEnclosedRgba(rgba, width, height, 0, 0);
      const mask = editor.maskFromRgba(rgba, width, height);
      process.stdout.write(JSON.stringify({filled, outside,
        insideIsLand:Boolean(mask[4 * width + 5])}));
    """)
    assert result["filled"]["filled"] is True
    assert result["filled"]["changedPixels"] == 12
    assert result["insideIsLand"] is True
    assert result["outside"]["filled"] is False
    assert result["outside"]["reason"] == "open"


def test_deep_time_markup_exposes_the_large_explicit_authoring_workflow():
    markup = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "geologic-history.js").read_text(
        encoding="utf-8")
    styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    assert 'id="history-mask-canvas" width="1200" height="600"' in markup
    for control in (
        "history-outline", "history-fill", "history-brush-size-value",
        "history-undo", "history-redo", "history-land-share",
        "history-landmasses", "history-tectonic-tempo",
        "btn-open-history-editor", "btn-open-history-editor-stage",
        "btn-close-history-editor",
    ):
        assert f'id="{control}"' in markup
    assert 'id="history-empty" class="history-authoring hidden"' in markup
    assert "const openHistoryEditor" in script
    assert "const closeHistoryEditor" in script
    assert "fillEnclosedRgba" in script
    assert "/api/geologic-history/initial-continent" in script
    assert "history-mask-audit" in styles
