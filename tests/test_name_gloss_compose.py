"""A compound name's meaning reads the way the name says it (world/names.py)."""

from world.names import _compose_gloss


def test_the_head_morpheme_holds_the_modifier():
    assert _compose_gloss([{"meaning": "stone-born"}, {"meaning": "excavated hall"}]) \
        == "excavated hall of the stone-born"


def test_a_head_that_is_already_a_relation_is_not_doubled():
    # The Compendium said Ankhiyy meant "way of of the life".
    assert _compose_gloss([{"meaning": "life"}, {"meaning": "the way of"}]) == "way of the life"
    assert _compose_gloss([{"meaning": "gold"}, {"meaning": "throne of"}]) == "throne of the gold"


def test_a_describing_first_root_reads_before_its_head():
    # A qualifying adjective is English order, not "lake of the cold".
    assert _compose_gloss([{"meaning": "cold"}, {"meaning": "lake"}]) == "cold lake"


def test_every_root_survives_in_a_three_root_meaning():
    gloss = _compose_gloss([
        {"meaning": "still water"},
        {"meaning": "a holy mere"},
        {"meaning": "ever-flowing"},
    ])
    for phrase in ("still water", "holy mere", "ever-flowing"):
        assert phrase in gloss, gloss


def test_a_verb_root_reads_as_a_place_clause():
    gloss = _compose_gloss([
        {"meaning": "trading place"},
        {"meaning": "that which dreams wetly"},
    ])
    assert "dreams wetly" in gloss and "of the trading place" not in gloss, gloss
    assert gloss.startswith("trading place where"), gloss
