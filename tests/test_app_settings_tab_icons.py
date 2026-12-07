"""Every App settings tab wears an icon.

The tab's icon is a mask from `--settings-tab-icon` (web/app-settings.css).
A tab added without its rule draws a solid grey square in the icon's place,
as Customise did in the 1.1.4 release gate.
"""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def test_every_settings_tab_has_an_icon():
    html = (WEB / "app-settings.html").read_text(encoding="utf-8")
    css = (WEB / "app-settings.css").read_text(encoding="utf-8")
    tabs = re.findall(r'class="app-settings-tab[^"]*"\s+data-settings-section="([\w-]+)"', html)
    assert len(tabs) >= 8
    iconed = set(re.findall(
        r'\.app-settings-tab\[data-settings-section="([\w-]+)"\]\s*\{\s*--settings-tab-icon:', css))
    assert [tab for tab in tabs if tab not in iconed] == []
