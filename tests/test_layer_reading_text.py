"""A data map's hover line reads as a person would write it."""

from world.layer_reading import _reading_value, _view_title, plain_number


def test_numbers_never_read_in_scientific_notation():
    assert plain_number(2260.4) == "2,260"
    assert plain_number(1966.2) == "1,966"
    assert plain_number(164.4) == "164"
    assert plain_number(14.12) == "14.1"
    assert plain_number(0.586) == "0.59"
    assert plain_number(0.0414) == "0.041"
    assert plain_number(2.6e-08) == "0"
    assert plain_number(1.55e-251) == "0"
    assert plain_number(-12.0) == "-12"
    for value in (2260.4, 0.00192, 1.2e6, 3e-5):
        assert "e" not in plain_number(value)


def test_a_range_written_as_a_unit_is_bracketed():
    assert _reading_value(0.296, "0 to 1") == "0.3 (0 to 1)"
    assert _reading_value(1533.0, "km²") == "1,533 km²"
    assert _reading_value(3.0, "") == "3"


def test_an_empty_cell_is_named_by_the_views_own_title():
    assert _view_title("koppen") == "Köppen climate classification"
    assert _view_title("drainage_basins") == "Watersheds"


def test_a_class_and_a_unit_are_said_in_the_readers_language_with_codes_kept():
    from world.layer_reading import _named
    from world.ui_text import say
    named = _named("Cfa · Humid subtropical")
    assert named == "Cfa · Humid subtropical"
    assert named.message() == {"join": [{"key": "Cfa", "values": {}}, {"key": "Humid subtropical", "values": {}}],
                               "separator": " · "}
    assert say(named, "de") == "Cfa · Feuchtes Subtropenklima"
    assert say(_reading_value(0.4, "relative index"), "de") == "0.4 relativer Index"
    assert say(_reading_value(0.296, "0 to 1"), "de") == "0.3 (0 bis 1)"
