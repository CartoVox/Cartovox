"""The app asks with its own dialog, not the browser's confirm, alert or prompt."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NATIVE = re.compile(
    r"""(?:window|win|globalThis)\s*\.\s*(?:confirm|alert|prompt)\s*\??\.?\s*\("""
    r"""|(?<![\w.$])(?:confirm|alert|prompt)\s*\(\s*(?:t\(|memoryQuestion|description)"""
)


def test_the_regions_panel_asks_with_the_app_dialog():
    source = (WEB / "regions-panel.js").read_text(encoding="utf-8")
    assert "win.confirm" not in source
    assert "requestConfirmation" in source
    assert "Delete {name}? This cannot be undone." in source


def test_web_has_no_browser_confirm_alert_or_prompt_left():
    leftover = []
    for path in sorted(WEB.rglob("*")):
        if path.suffix not in {".js", ".html"} or "locales" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if NATIVE.search(line):
                leftover.append(f"{path.relative_to(ROOT)}:{number}:{line.strip()}")
    assert leftover == []
