"""A compound name's meaning reads the way the name says it (world/names.py)."""

from world.names import _compose_gloss


def test_the_head_morpheme_holds_the_modifier():
    assert _compose_gloss([{"meaning": "stone-born"}, {"meaning": "excavated hall"}]) \
        == "excavated hall of the stone-born"


def test_a_head_that_is_already_a_relation_is_not_doubled():
    # The Compendium said Ankhiyy meant "way of of the life".
    assert _compose_gloss([{"meaning": "life"}, {"meaning": "the way of"}]) == "way of the life"
    assert _compose_gloss([{"meaning": "gold"}, {"meaning": "throne of"}]) == "throne of the gold"
