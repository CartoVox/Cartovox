"""The world plate's printed key names what its swatches key."""
from world import atlas


class _Draw:
    def __init__(self):
        self.texts = []

    def rectangle(self, *_args, **_kwargs):
        pass

    def text(self, _xy, text, **_kwargs):
        self.texts.append(text)

    def textlength(self, text, **_kwargs):
        return float(len(str(text)) * 7)


def test_the_world_plate_key_heads_its_places_of_power_rows():
    draw = _Draw()
    atlas._legend(
        draw, 1000, 800, 20, atlas._legend_font(1000),
        [{"fid": 1, "label": "The Glass Wood", "count": 1}], band=80)
    assert "Places of Power" in draw.texts
    assert "The Glass Wood" in draw.texts
