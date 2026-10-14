"""Accepted binary traces keep their midpoint after bounded image resizing."""
import base64
import io

import numpy as np
from PIL import Image, ImageDraw

from studio_routes.jobs import _terrain_upload
from world import import_workshop as iw


def test_resized_binary_trace_uses_confirmed_midpoint_without_land_fringe(tmp_path):
    picture = Image.new("L", (4096, 2048), 0)
    pen = ImageDraw.Draw(picture)
    pen.ellipse((600, 300, 2600, 1700), fill=255)
    pen.ellipse((1100, 700, 1350, 950), fill=0)
    pen.ellipse((3100, 750, 3260, 910), fill=255)
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    raw = buffer.getvalue()
    source = iw.read_source(raw, "accepted-trace.png")
    shape = source["working_shape"]
    assert shape == [1024, 2048]
    expected = np.asarray(picture.resize((shape[1], shape[0]), Image.Resampling.NEAREST)) > 127
    # The authored binary threshold distinguishes the interpolation fringe
    # from land; it is independent of inferred numeric terrain water levels.
    correct = iw.inspect(raw, "accepted-trace.png", kind="land-water",
                         sea_level=.5, complete_world=False, import_rivers="water")
    inferred = iw.inspect(raw, "accepted-trace.png", kind="land-water",
                          complete_world=False, import_rivers="water")

    def mask(review):
        data = base64.b64decode(review["land_mask_data_url"].split(",", 1)[1])
        return np.asarray(Image.open(io.BytesIO(data)).convert("L")) > 127

    accepted, old_guess = mask(correct), mask(inferred)
    assert correct["sea_level_source"]["method"] == "author"
    assert inferred["sea_level"] < .05
    assert np.count_nonzero(accepted & ~expected) < np.count_nonzero(old_guess & ~expected)
    assert np.count_nonzero(accepted & expected) / np.count_nonzero(accepted | expected) > .998
    # This is the upload envelope produced when Apply trace accepts the
    # midpoint: the production preparation adapter must retain that coast.
    upload = {
        "name": "accepted-trace.png",
        "data_url": "data:image/png;base64," + base64.b64encode(raw).decode(),
        "interpretation": {"kind": "land-water", "requested_kind": "land-water",
                           "confirmed": True, "sea_level": .5,
                           "operations": [], "complete_world": False,
                           "import_rivers": "water"},
        "traced": {"source": "original-picture.png", "land_outlines": 2,
                   "water_outlines": 1, "width": 4096, "height": 2048},
    }
    prepared = _terrain_upload(upload, str(tmp_path))
    pixels = np.asarray(Image.open(io.BytesIO(prepared["bytes"])).convert("RGB"))
    np.testing.assert_array_equal(pixels[..., 0] == 255, accepted)
    assert prepared["preparation"]["report"]["traced_outline"]["source"] == "original-picture.png"
