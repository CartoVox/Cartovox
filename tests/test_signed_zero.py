"""A figure that rounds to nothing is written without a minus sign.

(-0.04).toFixed(1) is "-0.0". Scripts that write signed figures for readers
keep the one-line unsignedZero() helper (web/formatting.js has the same) and
tools/signed_zero.py names every raw toFixed() left in them; the ones that
were there when the guard began, never negative or for machines, sit in its
baseline (tests/fixtures/signed_zero.tsv), which may only shrink.
"""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')


def scanner():
    spec = importlib.util.spec_from_file_location('signed_zero', ROOT / 'tools/signed_zero.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def found(source):
    return [expression for _path, expression, _line in scanner().scan_source(source)]


@pytest.mark.skipif(not NODE, reason='node is required')
def test_the_helpers_drop_only_the_sign_of_a_rounded_zero():
    script = r"""
      const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
      const signedChange = text => {
        const shown = unsignedZero(text);
        return shown.startsWith('-') || /^[0.]+$/.test(shown) ? shown : `+${shown}`;
      };
      const values = [-0.04, -0.05, 0.04, 0, -0, -1.25, 12.5, -1234.5];
      console.log(JSON.stringify({
        plain: values.map(v => unsignedZero(v.toFixed(1))),
        change: values.map(v => signedChange(v.toFixed(1))),
        locale: [-0.0001, -0.4, -1234.5].map(v => v.toLocaleString('en-US',
          { maximumFractionDigits: 1, signDisplay: 'negative' })),
        localeChange: [-0.0001, 0.0001, 2.5, -2.5].map(v => v.toLocaleString('en-US',
          { maximumFractionDigits: 1, signDisplay: 'exceptZero' })),
      }));
    """
    result = subprocess.run([NODE, '-e', script], capture_output=True, text=True, check=True)
    shown = json.loads(result.stdout)
    assert shown['plain'] == ['0.0', '-0.1', '0.0', '0.0', '0.0', '-1.3', '12.5', '-1234.5']
    assert shown['change'] == ['0.0', '-0.1', '0.0', '0.0', '0.0', '-1.3', '+12.5', '-1234.5']
    assert shown['locale'] == ['0', '-0.4', '-1,234.5']
    assert shown['localeChange'] == ['0', '0', '+2.5', '-2.5']


@pytest.mark.skipif(not NODE, reason='node is required')
def test_a_unit_change_that_rounds_to_nothing_has_no_plus():
    script = r"""
      const f = require('./web/formatting.js');
      globalThis.AtlasFormatting = f;
      const u = require('./web/units.js');
      console.log(JSON.stringify([0.2, -0.2, 3, -3].map(v =>
        u.format('temperature-delta-c', v, { sign: true, digits: 0 }))));
    """
    result = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True, text=True, check=True)
    shown = json.loads(result.stdout)
    assert [text.split(' ')[0] for text in shown] == ['0', '0', '+3', '-3']


def test_server_prose_writes_a_rounded_zero_without_a_sign():
    from world import gazetteer, map_key
    from world.ui_text import signed_figure

    assert [signed_figure(value, 1) for value in (-0.04, 0.04, 0, 1.25, -1.25, 12)] == [
        '0.0', '0.0', '0.0', '+1.2', '-1.2', '+12.0']
    assert signed_figure(-0.4) == '0' and signed_figure(3) == '+3'
    assert gazetteer._c(-0.04) == '0.0 °C' and gazetteer._c(-3.25) == '-3.2 °C'
    assert gazetteer._m(-0.4) == '0 m' and gazetteer._m(-1234.4) == '-1,234 m'
    assert map_key._number(-0.001) == '0' and map_key._number(-0.25) == '-0.25'


def test_a_server_figure_keeps_its_signless_zero_in_every_language():
    # A figure is said in the reader's decimal mark after its English was
    # written, so a rounded zero has already lost its sign.
    from world.ui_text import LANGUAGES, Figure, Text, say

    for code in LANGUAGES:
        mark = '.' if code == 'en' else ','
        assert say(Text('{value} °C', value=Figure(-0.04, 'z.1f')), code) == f'0{mark}0 °C'
        assert say(Text('{value} °C', value=Figure(-1.25, 'z.1f')), code) == f'-1{mark}2 °C'
        assert say(Text('{value} m', value=Figure(-1234.4, ',.0f')), code) == (
            '-1,234 m' if code == 'en' else '-1\u00a0234 m')
