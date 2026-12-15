"""A small edit must not trade the whole-town plan for another town."""
import pytest

from city_node import run


@pytest.mark.xfail(strict=True, reason='CS-4: the first landmark switches planners')
def test_a_cathedral_does_not_rebuild_the_town():
    row = run("""
const {measure}=await import('./tools/city_edit_locality.mjs');
out((await measure(8000,'none',{only:'add-landmark'}))[0]);
""")
    assert row['same'] >= .90, row
    assert row['anchors'] >= .90 and row['ids'] >= .90
    assert row['after'] <= row['before'] * 1.08
    assert not row['walls'] and row['restored']
