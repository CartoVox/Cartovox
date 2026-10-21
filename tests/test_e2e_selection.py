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
