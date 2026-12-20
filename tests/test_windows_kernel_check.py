"""Run the Windows transport DLL check under Wine when the tools are present."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_windows_kernel.py"


@pytest.mark.skipif(
    shutil.which("x86_64-w64-mingw32-gcc") is None or shutil.which("wine") is None,
    reason="needs x86_64-w64-mingw32-gcc and wine on PATH",
)
def test_windows_transport_kernel_matches_linux_under_wine():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
