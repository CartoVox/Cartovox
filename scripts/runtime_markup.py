"""Compose the entrypoint with local fragments for semantic surface inventories.

This is a test/reporting view of reachable markup, never an initial-payload view.
"""
from pathlib import Path


def workspace_markup(root: Path) -> str:
    web = root / 'web'
    source = (web / 'index.html').read_text(encoding='utf-8')
    host = '    <div id="app-settings-host" data-settings-fragment="app-settings.html"></div>'
    if host in source:
        source = source.replace(host, (web / 'app-settings.html').read_text(encoding='utf-8'))
    return source
