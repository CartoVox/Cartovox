"""Excluded viewports cannot start expensive or stateful fixtures."""
import pytest

pytest_plugins = ['pytester']


def test_viewport_skip_happens_before_browser_setup(pytester):
    from e2e.selection import __file__ as source
    pytester.makeconftest(f'''
import importlib.util
import pytest
spec = importlib.util.spec_from_file_location('selection_probe', {source!r})
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
pytest_collection_modifyitems = module.select_viewports
@pytest.fixture(params=[{{'name':name}} for name in ['desktop', 'laptop', 'compact']])
def viewport(request): return request.param
@pytest.fixture(autouse=True)
def costly_browser(viewport):
    assert viewport['name'] == 'desktop', 'excluded layout ran browser setup'
''')
    pytester.makeini('[pytest]\nmarkers = viewports(*names, reason): allowed layouts\n')
    pytester.makepyfile('''
import pytest
@pytest.mark.viewports('desktop', reason='one real simulation')
def test_generation(viewport): assert viewport['name'] == 'desktop'
''')
    pytester.runpytest('-q').assert_outcomes(passed=1, skipped=2)


@pytest.mark.parametrize('marker', ["'desktpo'", "", "'desktop', 'unknown'"])
def test_mistyped_layout_cannot_silently_remove_coverage(pytester, marker):
    from e2e.selection import __file__ as source
    pytester.makeconftest(f'''
import importlib.util
spec = importlib.util.spec_from_file_location('selection_probe', {source!r})
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
pytest_collection_modifyitems = module.select_viewports
''')
    pytester.makeini('[pytest]\nmarkers = viewports(*names, reason): allowed layouts\n')
    pytester.makepyfile(f'''import pytest
@pytest.mark.viewports({marker})
def test_generation(): pass
''')
    result = pytester.runpytest('-q')
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(['*viewports must name layouts*'])


def test_the_2560_layout_runs_only_where_a_journey_names_it(pytester):
    """The wide (2560 x 1440) viewport is in every journey's parameters, but
    an undeclared journey keeps its three layouts; a declared one gets it."""
    from e2e.selection import __file__ as source
    pytester._monkeypatch.setenv('CVX_PHONE', '1')
    pytester.makeconftest(f'''
import importlib.util
import pytest
spec = importlib.util.spec_from_file_location('selection_probe', {source!r})
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
pytest_collection_modifyitems = module.select_viewports
@pytest.fixture(params=[{{'name':name}} for name in ['desktop', 'laptop', 'compact', 'wide']])
def viewport(request): return request.param
''')
    pytester.makeini('[pytest]\nmarkers = viewports(*names, reason): allowed layouts\n')
    pytester.makepyfile('''
import pytest
def test_plain(viewport): pass
@pytest.mark.viewports('desktop', 'wide', reason='a large screen')
def test_wide(viewport): pass
''')
    pytester.runpytest('-q').assert_outcomes(passed=5, skipped=3)


ROTATION_CONFTEST = '''
import importlib.util
import pytest
spec = importlib.util.spec_from_file_location('selection_probe', {source!r})
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
def pytest_collection_modifyitems(config, items):
    module.select_viewports(items)
    dropped = module.rotate_viewports(items, module.rotation_seed(),
                                      lambda nodeid: 'reads_the_window' in nodeid)
    config.hook.pytest_deselected(items=dropped)
    gone = set(map(id, dropped))
    items[:] = [item for item in items if id(item) not in gone]
@pytest.fixture(params=[{{'name':name}} for name in ['desktop', 'laptop', 'compact']],
                ids=lambda value: value['name'])
def viewport(request): return request.param
@pytest.fixture(params=['de', 'fr'])
def language(request): return request.param
'''
ROTATION_TESTS = '''
import pytest
def test_logic(viewport): pass
def test_layout_reads_the_window(viewport): pass
def test_logic_in_two_languages(viewport, language): pass
@pytest.mark.viewports('desktop', 'compact', reason='two layouts')
def test_logic_declared(viewport): pass
def test_no_layout(): pass
'''


def _rotated(pytester, seed):
    """The test names a rotation keeps (None: no rotation)."""
    from e2e.selection import __file__ as source
    pytester.makeconftest(ROTATION_CONFTEST.format(source=source))
    pytester.makeini('[pytest]\nmarkers = viewports(*names, reason): allowed layouts\n')
    pytester.makepyfile(ROTATION_TESTS)
    pytester._monkeypatch.setenv('CVX_PHONE', '1')
    if seed is None:
        pytester._monkeypatch.delenv('ATLAS_E2E_VIEWPORT_ROTATION', raising=False)
    else:
        pytester._monkeypatch.setenv('ATLAS_E2E_VIEWPORT_ROTATION', str(seed))
    result = pytester.runpytest('-q', '--collect-only')
    return sorted(line.strip().split('::', 1)[1] for line in result.outlines
                  if '::' in line)


def test_without_a_rotation_every_layout_runs(pytester):
    collected = _rotated(pytester, None)
    assert len([name for name in collected if name.startswith('test_logic[')]) == 3
    assert len([name for name in collected
                if name.startswith('test_logic_in_two_languages')]) == 6


def test_a_rotation_keeps_one_layout_of_each_logic_journey(pytester):
    collected = _rotated(pytester, 0)
    assert len([name for name in collected if name.startswith('test_logic[')]) == 1
    # Each language is its own journey and keeps one layout of its own.
    languages = [name for name in collected
                 if name.startswith('test_logic_in_two_languages')]
    assert len(languages) == 2
    assert {name.rsplit('-', 1)[-1] for name in languages} == {'de]', 'fr]'}
    # A layout journey keeps all three; a journey without layouts is untouched.
    assert len([name for name in collected if name.startswith('test_layout_reads')]) == 3
    assert 'test_no_layout' in collected


def test_consecutive_rotations_cover_every_layout_of_every_journey(pytester):
    seen = {}
    for seed in (40, 41, 42):
        for name in _rotated(pytester, seed):
            seen.setdefault(name.split('[')[0], set()).add(name)
    assert len(seen['test_logic']) == 3
    assert len(seen['test_logic_in_two_languages']) == 6


def test_a_rotation_chooses_only_among_the_declared_layouts(pytester):
    """A `viewports` declaration has already skipped laptop; the rotation
    picks desktop or compact, and two runs in a row give both."""
    chosen = set()
    for seed in (7, 8):
        kept = [name for name in _rotated(pytester, seed)
                if name.startswith('test_logic_declared')]
        # The skipped laptop item stays collected (and skips); one runner remains.
        runners = [name for name in kept if 'laptop' not in name]
        assert len(runners) == 1, kept
        chosen.update(runners)
    assert chosen == {'test_logic_declared[desktop]', 'test_logic_declared[compact]'}


def test_compact_runs_only_with_the_phone_setting(pytester):
    from e2e.selection import __file__ as source
    pytester.makeconftest(f'''
import importlib.util
import pytest
spec = importlib.util.spec_from_file_location('selection_probe', {source!r})
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
pytest_collection_modifyitems = module.select_viewports
@pytest.fixture(params=[{{'name':name}} for name in ['desktop', 'laptop', 'compact']])
def viewport(request): return request.param
''')
    pytester.makeini('[pytest]\nmarkers = viewports(*names): allowed layouts\n')
    pytester.makepyfile('def test_plain(viewport): pass')
    pytester._monkeypatch.delenv('CVX_PHONE', raising=False)
    pytester.runpytest('-q').assert_outcomes(passed=2, skipped=1)
    pytester._monkeypatch.setenv('CVX_PHONE', '1')
    pytester.runpytest('-q').assert_outcomes(passed=3, skipped=0)


def test_a_rotation_that_is_not_a_number_is_refused():
    from e2e.selection import rotation_seed
    assert rotation_seed({}) is None
    assert rotation_seed({'ATLAS_E2E_VIEWPORT_ROTATION': 'all'}) is None
    assert rotation_seed({'ATLAS_E2E_VIEWPORT_ROTATION': '12'}) == 12
    with pytest.raises(pytest.UsageError):
        rotation_seed({'ATLAS_E2E_VIEWPORT_ROTATION': 'monday'})
