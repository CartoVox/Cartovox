"""An open ocean is not named a bay, a gulf or a strait: the ocean sites
drew "The Straits of Samahr" a thousand kilometres from any shore (world
sweep, 2026-12-11). Enclosed waters keep their own kind's words."""
import numpy as np

from world import names


def test_no_tongue_names_an_open_ocean_after_a_coast_shape():
    for key in names.FAMILIES:
        language = names.Language(key, 123)
        for draw in range(60):
            name = language.compose(np.random.default_rng(draw), "sea")["name"]
            words = set(name.replace("'", " ").split())
            assert not words & names.COAST_SHAPED_SEA_WORDS, (key, name)


def test_enclosed_waters_still_take_their_own_words():
    language = names.Language("arid", 123) if "arid" in names.FAMILIES else names.Language(
        next(iter(names.FAMILIES)), 123)
    found = {language.compose(np.random.default_rng(draw), "bay")["name"] for draw in range(80)}
    assert any(word in found_name for found_name in found
               for word in language.generic.get("bay", ())), found
