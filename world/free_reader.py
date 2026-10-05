"""Bundle the free local reader without a server, key or third-party runtime."""
from __future__ import annotations
import hashlib
import base64
from .web_assets import WebAssets

FILENAME = 'CartoVox-Reader.html'


def build() -> bytes:
    assets = WebAssets.default()
    html = assets.read('free-reader.html')
    script = assets.read('free-reader.js')
    if html is None or script is None:
        raise ValueError('The standalone reader assets are unavailable')
    code = script[0].decode('utf-8')
    if '</script' in code.lower():
        raise ValueError('Reader script cannot contain an HTML script terminator')
    digest = base64.b64encode(hashlib.sha256(code.encode('utf-8')).digest()).decode('ascii')
    source = html[0].decode('utf-8')
    placeholder = '<script src="free-reader.js" defer></script>'
    if source.count(placeholder) != 1:
        raise ValueError('Reader script placeholder is unavailable')
    page = source.replace(placeholder, '<script>'+code+'</script>')
    # A hash replaces the author's server/static-page script policy.
    page = page.replace("script-src 'self' 'unsafe-inline'", "script-src 'sha256-"+digest+"'")
    return page.encode('utf-8')
