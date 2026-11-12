"""The rebuild log's realm lines pair realms by name, not by place in the list."""

from world.diff import diff_stats


def _summary(*realms):
    return {"lore": {"realms": [{"id": f"realm_{index + 1}", "name": name, "territory_share_pct": share}
                                for index, (name, share) in enumerate(realms)]}}


def test_a_realm_replaced_in_its_slot_reads_as_gone_and_new():
    # A sculpt rebuild ended Skiroblodrik (4.3%) and founded the Sultanate in
    # its place in the list; the log said the Sultanate's frontier collapsed.
    old = _summary(("Haj-Istan", 2.0), ("Skiroblodrik", 4.3))
    new = _summary(("Haj-Istan", 2.0), ("Sultanate of Ixamaat", 0.1))
    lines = diff_stats(old, new)
    assert "realm Sultanate of Ixamaat: new, territory 0.1%" in lines
    assert "realm Skiroblodrik: gone, territory was 4.3%" in lines
    assert not any("4.3% → 0.1%" in line for line in lines)


def test_a_realm_that_moved_in_the_list_keeps_its_own_change():
    old = _summary(("Haj-Istan", 2.0), ("Blodrik", 3.0))
    new = _summary(("Blodrik", 3.5), ("Haj-Istan", 2.0))
    assert [line for line in diff_stats(old, new) if line.startswith("realm")] == [
        "realm Blodrik: territory 3.0% → 3.5%"]
