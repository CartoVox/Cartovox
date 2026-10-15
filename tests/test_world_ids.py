"""A world's folder is named for the world (world/world_ids.py).

A tester could not tell which ``world_1a2b3c4d5e6f`` folder held which
world. New ids read ``<name>-<8 hex>``; these tests pin the slug, the
suffix that keeps an identity across renames, and that old ids stay ids.
"""

from __future__ import annotations

import os
import re

import pytest

from world import world_ids as ids


@pytest.mark.parametrize("name, slug", [
    ("Ashen Reach", "ashen-reach"),
    ("Ærendal", "aerendal"),
    ("Dul'Gund", "dulgund"),
    ("Þórsmörk Ísland", "thorsmork-island"),
    ("Œuvre-du-Nord", "oeuvre-du-nord"),
    ("  --  ", "world"),
    ("", "world"),
    (None, "world"),
    ("東京", "world"),
    ("CON", "con"),
])
def test_a_name_becomes_a_safe_folder_name(name, slug):
    assert ids.world_slug(name) == slug


def test_a_long_name_is_cut_at_a_word():
    slug = ids.world_slug("The Very Long Name Of A World That Goes On And On Forever")
    assert len(slug) <= ids.SLUG_MAX
    assert not slug.endswith("-")
    assert slug == "the-very-long-name-of-a-world-that-goes"


def test_a_new_id_is_the_name_and_a_random_suffix():
    world_id = ids.new_world_id("Ashen Reach")
    assert re.fullmatch(r"ashen-reach-[0-9a-f]{8}", world_id)
    assert ids.is_world_id(world_id)
    assert ids.new_world_id("Ashen Reach") != world_id
    # Two names differing only in case meet on a case-insensitive disk;
    # every new id is lowercase, and the suffix keeps them apart anyway.
    assert ids.new_world_id("ASHEN reach").startswith("ashen-reach-")


def test_old_ids_are_still_ids():
    assert ids.is_world_id("world_1a2b3c4d5e6f")
    assert not ids.is_world_id("../etc")
    assert not ids.is_world_id("a" * 81)
    assert not ids.is_world_id("ashen reach")
    assert not ids.is_world_id(None)


def test_a_renamed_world_keeps_its_suffix():
    assert ids.named_world_id("ashen-reach-1a2b3c4d", "Ember Coast") == "ember-coast-1a2b3c4d"
    assert ids.named_world_id("world-1a2b3c4d", "Dhurrond") == "dhurrond-1a2b3c4d"
    # An old world's first eight hex digits travel with it.
    assert ids.named_world_id("world_1a2b3c4d5e6f", "Dhurrond") == "dhurrond-1a2b3c4d"
    assert ids.matches_name("dhurrond-1a2b3c4d", "Dhurrond")
    assert not ids.matches_name("world-1a2b3c4d", "Dhurrond")
    # A hand-made folder name has no suffix to keep: it gets a fresh one.
    assert re.fullmatch(r"dhurrond-[0-9a-f]{8}", ids.named_world_id("my-world", "Dhurrond"))


def test_every_id_fits_the_narrowest_reader():
    """read.py and the campaign roster accept at most 80 characters."""
    world_id = ids.new_world_id("x" * 500)
    assert len(world_id) <= 80 and ids.is_world_id(world_id)


def test_create_world_identity_names_the_folder(tmp_path):
    from world.manager import create_world_identity
    world_id = create_world_identity(str(tmp_path), "Ashen Reach")
    assert world_id.startswith("ashen-reach-")
    assert not os.path.exists(tmp_path / world_id)
    assert create_world_identity(str(tmp_path)).startswith("world-")
