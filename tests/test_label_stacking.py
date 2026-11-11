"""A long region name is broken onto two lines before it is dropped."""
from PIL import Image, ImageFont

from world.labels import LabelPlacer


def _placer(width=320, height=220):
    return LabelPlacer(Image.new("RGB", (width, height), (200, 200, 200)))


def _font(size):
    return ImageFont.load_default(size=size)


def test_a_name_too_wide_for_one_line_is_set_on_two():
    placer = _placer()
    font = _font(30)
    name = "Kingdom of the Western Reach"
    assert placer.d.textlength(name, font=font) > 320, "the fixture must be too wide for one line"
    box = placer.area([(160, 110)], name, [font], fill=(0, 0, 0), halo=None, key="realm test")
    assert box, "stacked rather than dropped"
    audit = placer.audit()
    assert audit["stacked"] == ["realm test"] and audit["dropped"] == []
    assert audit["overlaps"] == 0 and audit["clipped"] == 0
    assert len(placer.boxes) == 2, "two line boxes are claimed"


def test_a_name_that_fits_is_set_on_one_line_exactly_as_before():
    placer = _placer()
    box = placer.area([(160, 110)], "The Vale", [_font(30)], fill=(0, 0, 0), halo=None, key="vale")
    assert box and placer.stacked == [] and len(placer.boxes) == 1


def test_one_long_word_cannot_be_broken_and_is_still_dropped():
    placer = _placer()
    assert placer.area([(160, 110)], "Supercalifragilisticexpialidocious", [_font(30)],
                       fill=(0, 0, 0), halo=None, key="word") is False
    assert placer.audit()["dropped"] == [("word", "no clear box on its own ground")]


def test_the_split_balances_the_two_lines():
    assert LabelPlacer._two_lines("Kingdom of the Western Reach") == ("Kingdom of the", "Western Reach")
    assert LabelPlacer._two_lines("Solo") is None


def test_a_town_name_too_long_beside_its_symbol_is_set_on_two_lines():
    """A town in the middle of a narrow plate: its name fits on no side of
    its symbol on one line, and beside it on two."""
    placer = _placer(width=200, height=160)
    font = _font(18)
    name = "Saint Aldric upon Wendmere"
    assert placer.d.textlength(name, font=font) > 100, "the fixture must be too wide for either side"
    box = placer.point((100, 80), name, font, fill=(0, 0, 0), halo=None, radius=6,
                       want=None, key="village test")
    assert box, "stacked rather than dropped"
    audit = placer.audit()
    assert audit["stacked"] == ["village test"] and audit["dropped"] == []
    assert audit["overlaps"] == 0 and audit["clipped"] == 0
    first, second = (b for b, _group in placer.boxes)
    # One line above the other, ranged to the symbol or centred on it.
    assert first[3] <= second[1] + 1
    assert min(abs(first[0] - second[0]), abs(first[2] - second[2]),
               abs(first[0] + first[2] - second[0] - second[2]) / 2) < 1


def test_a_town_name_that_fits_beside_its_symbol_stays_on_one_line():
    placer = _placer()
    assert placer.point((160, 110), "Wendmere", _font(18), fill=(0, 0, 0), halo=None, radius=6,
                        want=None, key="village")
    assert placer.stacked == [] and len(placer.boxes) == 1
