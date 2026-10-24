"""Bounded, immutable settlement interchange; no generator code or world mutation."""
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET

MAX_BYTES = 48 * 1024 * 1024
FORMAT = 'cartovox-settlement-source'
SVG_TAGS = set('svg g path defs use circle rect line polyline polygon ellipse text tspan title desc style clipPath mask linearGradient radialGradient stop pattern symbol metadata textPath'.split())


def clean(value):
    if not isinstance(value, dict) or set(value) != {'format', 'version', 'svg', 'geojson'} or value.get('format') != FORMAT or type(value.get('version')) is not int or value['version'] != 1:
        raise ValueError('Unsupported settlement source package')
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
    if len(encoded) > MAX_BYTES:
        raise ValueError('Settlement SVG and GeoJSON together must fit within 48 MiB')
    svg = value['svg']
    if not isinstance(svg, str) or re.search(r'<!DOCTYPE|<!ENTITY|<\?', svg, re.I):
        # An ordinary XML declaration is harmless; all processing instructions are
        # excluded so the saved document never carries an external stylesheet.
        raise ValueError('Use a standalone SVG without XML processing instructions or entities')
    try:
        tree = ET.fromstring(svg)
    except ET.ParseError as error:
        raise ValueError('The settlement SVG is incomplete') from error
    if tree.tag != '{http://www.w3.org/2000/svg}svg':
        raise ValueError('The settlement drawing must be an SVG')
    try:
        bounds = [float(v) for v in tree.attrib['viewBox'].replace(',', ' ').split()]
        assert len(bounds) == 4 and all(math.isfinite(v) and abs(v) <= 1e9 for v in bounds) and min(bounds[2:]) > 0
    except (KeyError, ValueError, AssertionError) as error:
        raise ValueError('The SVG needs a finite, positive viewBox') from error
    for element in tree.iter():
        if element.tag.removeprefix('{http://www.w3.org/2000/svg}') not in SVG_TAGS:
            raise ValueError('Unsupported active or embedded SVG content')
        for key, text in element.attrib.items():
            name = key.split('}')[-1].lower()
            if name.startswith('on') or (name == 'href' and not re.fullmatch(r'#[A-Za-z_][\w:.-]*', text)):
                raise ValueError('SVG events and external resources are not supported')
        # Disallow CSS escapes and imports; only local fragment URL references.
        styles = [element.attrib.get('style', '')]
        if element.tag.endswith('}style'): styles.append(element.text or '')
        styles += [v for k, v in element.attrib.items() if k in ('fill', 'stroke', 'filter', 'clip-path', 'mask')]
        for text in styles:
            if '\\' in text or '@' in text or re.search(r'url\s*\((?!\s*[\'\"]?#[\w:.-]+[\'\"]?\s*\))', text, re.I):
                raise ValueError('SVG styles must use local resources only')
    data = value['geojson']
    if not isinstance(data, dict) or data.get('type') != 'FeatureCollection' or not isinstance(data.get('features'), list) or len(data['features']) > 50000:
        raise ValueError('Use a GeoJSON FeatureCollection with at most 50,000 features')
    meta = data.get('metadata')
    if (not isinstance(meta, dict) or meta.get('schema_version') != 1
            or not isinstance(meta.get('generator'), dict)
            or meta['generator'].get('id') != 'cartovox-native'
            or not isinstance(meta['generator'].get('version'), str)
            or meta.get('coordinate_system') != 'local_metres_y_down'):
        raise ValueError('Use CartoVox native settlement geometry version 1')
    for feature in data['features']:
        if not isinstance(feature, dict) or feature.get('type') != 'Feature' or not isinstance(feature.get('geometry'), dict) or not isinstance(feature.get('properties'), dict):
            raise ValueError('The settlement contains a malformed GeoJSON feature')
    return json.loads(encoded)


def sheet_metres(source):
    """Metres across the square the settlement picture is drawn in.

    The scene's picture is the SVG fitted inside a square (``preserveAspectRatio``
    meet), and the viewBox is in the GeoJSON's metres, so the square is the
    viewBox's longer side. Read from the root tag alone: ``clean`` has already
    proved the whole document, and parsing 48 MiB twice buys nothing.
    """
    found = re.search(r"""<svg\b[^>]*?\bviewBox\s*=\s*(["'])([^"']+)\1""", source['svg'])
    if not found:
        raise ValueError('The SVG needs a finite, positive viewBox')
    bounds = [float(v) for v in found.group(2).replace(',', ' ').split()]
    return max(bounds[2:])


def read(folder):
    path = folder / 'settlement-source.json'
    if not path.exists() and not path.is_symlink(): return None
    if path.is_symlink() or path.stat().st_size > MAX_BYTES:
        raise ValueError('Invalid saved settlement source')
    return clean(json.loads(path.read_text(encoding='utf-8')))


def fingerprint(name, source, image):
    return hashlib.sha256(json.dumps([name, source, image], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
