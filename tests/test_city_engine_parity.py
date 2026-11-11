"""The same city seed plans the same city in Chromium and in the desktop app's WebKit
(Delta V16). The planner's trigonometry, exponentials and distances go through
web/cartovox-settlement-math.js, written with only the arithmetic JavaScript pins down,
so the two engines' different Math libraries can no longer move a building."""
import json
import math
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
NODE = shutil.which('node')
JSC = '/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc'
PARITY = 'tests/fixtures/city-engines/parity.mjs'

#: Where planning starts: the city engine, its district fill and edits, and the settlement
#: and castle planners. Their imports are planning too.
ENTRIES = ['cartovox-city.js', 'cartovox-city-plan.js', 'cartovox-city-fill.js', 'cartovox-city-commands.js',
           'cartovox-settlement.js', 'cartovox-settlement-growth.js', 'cartovox-settlement-reroute.js',
           'cartovox-settlement-edit.js']
#: The city builder's own castle and water-supply planners; they import its drawing code,
#: which is not planning, so only they themselves are read.
PAGE_PLANNERS = ['city-castle.js', 'city-supply.js']
#: The Math functions each engine computes its own way. (+, -, *, / and Math.sqrt are
#: correctly rounded by the language, so they are the same everywhere.)
ENGINE_MATH = re.compile(r'\bMath\.(sin|cos|tan|atan|atan2|asin|acos|exp|expm1|log|log1p|log2|log10|pow|hypot|cbrt|'
                         r'sinh|cosh|tanh|asinh|acosh|atanh)\b')
#: A power that is not a whole square: `**` is Math.pow.
FRACTIONAL_POWER = re.compile(r'\*\*\s*(?!2\b)[\w.(]')


def planner_modules():
    """Every module the planning entry points import, transitively."""
    seen, todo = set(), list(ENTRIES)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        text = (WEB / name).read_text()
        todo += re.findall(r"(?:from|import\()\s*'\./([^']+\.js)'", text)
    return sorted((seen | set(PAGE_PLANNERS)) - {'cartovox-settlement-math.js'})


def code(text):
    """The text without its comments, so prose about `**` or Math.sin is not read as code."""
    return re.sub(r'/\*.*?\*/|(?<![:\'"])//[^\n]*', '', text, flags=re.S)


def test_no_planner_module_asks_the_engine_for_its_own_trigonometry():
    modules = planner_modules()
    assert len(modules) > 30
    found = {}
    for name in modules:
        text = code((WEB / name).read_text())
        hits = ENGINE_MATH.findall(text) + FRACTIONAL_POWER.findall(text)
        if hits:
            found[name] = sorted(set(hits))
    assert found == {}, f'Use Det from cartovox-settlement-math.js instead: {found}'


def run_node(code_text):
    if not NODE:
        pytest.skip('Node is required for the city engine tests')
    proc = subprocess.run([NODE, '--input-type=module', '-e', code_text], cwd=ROOT, text=True,
                          capture_output=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_the_shared_functions_are_within_an_ulp_or_two_and_exact_where_it_counts():
    xs = [i / 7 - 40 for i in range(561)]
    got = run_node(f"""
const D=await import('./web/cartovox-settlement-math.js');
const xs={json.dumps(xs)};
console.log(JSON.stringify({{sin:xs.map(D.sin),cos:xs.map(D.cos),atan:xs.map(D.atan),atan2:xs.map(x=>D.atan2(x,1.5-x/9)),
 exp:xs.map(x=>D.exp(x/4)),log:xs.map(x=>D.log(Math.abs(x)+1e-3)),pow:xs.map(x=>D.pow(Math.abs(x)+.5,1.2)),
 hypot:xs.map(x=>D.hypot(x,x/3+1)),log2:[1,2,8,1024,1/4].map(D.log2),log10:[1,10,1000,1e6].map(D.log10),
 square:D.pow(1.1,2),zero:[D.sin(0),D.atan2(0,1),D.atan2(0,-1)]}}));
""")

    def ulps(a, b):
        return abs(a - b) / (math.ulp(b) or 5e-324)

    reference = {
        'sin': [math.sin(x) for x in xs], 'cos': [math.cos(x) for x in xs], 'atan': [math.atan(x) for x in xs],
        'atan2': [math.atan2(x, 1.5 - x / 9) for x in xs], 'exp': [math.exp(x / 4) for x in xs],
        'log': [math.log(abs(x) + 1e-3) for x in xs], 'pow': [(abs(x) + .5) ** 1.2 for x in xs],
        'hypot': [math.hypot(x, x / 3 + 1) for x in xs],
    }
    for name, values in reference.items():
        worst = max(ulps(a, b) for a, b in zip(got[name], values))
        assert worst <= (16 if name == 'pow' else 2), (name, worst)
    # Floors of these hold: a power of two's log2 is its exponent, not a hair under it.
    assert got['log2'] == [0, 1, 3, 10, -2] and got['log10'] == [0, 1, 3, 6]
    assert got['square'] == 1.1 * 1.1 and got['zero'] == [0, 0, math.pi]


@pytest.mark.skipif(not Path(JSC).exists(), reason='the macOS JavaScriptCore shell plans as the desktop app does')
def test_chromium_and_the_desktop_webkit_plan_the_same_cities_building_for_building():
    if not NODE:
        pytest.skip('Node is required for the city engine tests')
    node = subprocess.run([NODE, PARITY], cwd=ROOT, text=True, capture_output=True, timeout=300)
    assert node.returncode == 0, node.stderr
    webkit = subprocess.run([JSC, '-m', PARITY], cwd=ROOT, text=True, capture_output=True, timeout=300)
    assert webkit.returncode == 0 and webkit.stdout.strip(), webkit.stdout + webkit.stderr
    chromium, desktop = json.loads(node.stdout), json.loads(webkit.stdout)
    assert set(chromium) == {'village-150', 'town-4000-river', 'town-9000-hilltop', 'town-12000-coast',
                             'city-60000-river', 'castle-concentric', 'settlement-2500'}
    assert len(chromium['city-60000-river']['districts']) > 10
    assert chromium == desktop
