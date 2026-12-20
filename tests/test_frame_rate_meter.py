"""The frame meter's figures (web/frame-rate.js, F8 and Settings › Performance).

Since 1.3.1 it shows the work a frame costs, not only the frame interval,
which requestAnimationFrame caps at the display's refresh."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="Node loads frame-rate.js")
def test_the_meter_reads_work_per_frame_and_warns_on_stalls_or_an_over_budget_average():
    script = """
      globalThis.addEventListener = () => {};
      require('./web/frame-rate.js');
      const F = globalThis.AtlasFrameRate;
      const at60 = [16.6, 16.7, 16.7, 16.8, 16.7];
      const at120 = [8.3, 8.4, 8.3, 8.4, 8.3];
      const idle = F.summarise({ frames: 60, seconds: 1, works: [3, 4.5, 9], slowestInterval: 17, intervals: at60 });
      const busy120 = F.summarise({ frames: 120, seconds: 1, works: [9, 10, 11], slowestInterval: 9, intervals: at120 });
      const stall = F.summarise({ frames: 50, seconds: 1, works: [2], slowestInterval: 80, intervals: at60 });
      const longTask = F.summarise({ frames: 60, seconds: 1, works: [2, 3], slowestInterval: 17, longestTask: 72, intervals: at60 });
      const none = F.summarise({ frames: 60, seconds: 1, works: [], slowestInterval: 17, intervals: at60 });
      const light = F.summarise({ frames: 60, seconds: 1, works: [0.3, 0.4, 0.6], slowestInterval: 17, intervals: at60 });
      process.stdout.write(JSON.stringify({ idle, busy120, stall, longTask, none,
        idleLabel: F.label(idle), noneLabel: F.label(none), lightLabel: F.label(light) }));
    """
    result = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["idle"]["fps"] == 60 and out["idle"]["avg"] == pytest.approx(5.5)
    assert out["idle"]["worst"] == 9 and out["idle"]["budget"] == pytest.approx(16.7)
    assert out["idle"]["slow"] is False
    # One decimal for milliseconds, two below one.
    assert out["idleLabel"] == "60 fps · work 5.5 ms avg · 9.0 ms worst"
    assert out["lightLabel"] == "60 fps · work 0.43 ms avg · 0.60 ms worst"
    # 10 ms of work a frame fits 60 Hz but not a 120 Hz display's 8.3 ms.
    assert out["busy120"]["slow"] is True and out["busy120"]["budget"] == pytest.approx(8.3)
    # A frame interval over 50 ms warns whatever the work.
    assert out["stall"]["slow"] is True
    # A long task between frames (Chromium reports them) is the worst.
    assert out["longTask"]["worst"] == 72 and out["longTask"]["slow"] is False
    # Nothing measured yet: the frame rate alone.
    assert out["noneLabel"] == "60 fps"
