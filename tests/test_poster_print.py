"""A big picture tiled across A4 or Letter pages, with overlap and an index page."""
import io

import pytest
from PIL import Image
from pypdf import PdfReader

from world import poster_print as poster


def test_a_scale_decides_the_pages_and_pages_decide_the_scale():
    # 3000 px at 100 px to the inch is 30 in across: A4 portrait prints
    # 8.27 - 0.8 = 7.47 in a page, 7.07 in a step after the overlap.
    shape = poster.plan(3000, 1000, "a4", "portrait", px_per_inch=100)
    assert (shape["across"], shape["down"]) == (5, 1) and shape["dpi"] == 100
    fitted = poster.plan(3000, 1000, "letter", "landscape", across=2, down=1)
    assert (fitted["across"], fitted["down"]) == (2, 1)
    assert fitted["picture_in"][0] <= 2 * (11.0 - 0.8) - 0.4 + 1e-6
    with pytest.raises(ValueError):
        poster.plan(100, 100, "a3", "portrait", px_per_inch=10)
    with pytest.raises(ValueError):
        poster.plan(100, 100, "a4", "portrait")
    assert not poster.plan(40000, 40000, "a4", "portrait", px_per_inch=72)["within_limit"]


def test_the_poster_is_an_index_page_then_every_page_row_by_row():
    picture = Image.new("RGB", (900, 600), (90, 140, 200))
    data, shape = poster.tile(picture, "a4", "landscape", across=2, down=2, title="Test map")
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 1 + shape["across"] * shape["down"] == 5
    width, height = (float(n) for n in reader.pages[1].mediabox[2:])
    assert width > height  # landscape
    assert abs(width / 72 - 11.69) < 0.05
    with pytest.raises(ValueError, match="pages"):
        poster.tile(Image.new("RGB", (3000, 3000)), "a4", "portrait", px_per_inch=10)


def test_a_city_plan_or_plate_prints_as_a_poster(tmp_path):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_read import dispatch_world_read_route
    folder = tmp_path / "world_posters"
    (folder / "city_plans").mkdir(parents=True)
    (folder / "world_config.json").write_text("{}")
    # City plans are kept as WebP; the listing may name either suffix.
    Image.new("RGB", (1200, 800), (200, 180, 140)).save(folder / "city_plans" / "01-hightown.webp", lossless=True)

    def ask(**query):
        return dispatch_world_read_route("/api/worlds/world_posters/plate-poster",
                                         query={key: [value] for key, value in query.items()},
                                         worlds_root=str(tmp_path))

    answer = ask(path="city_plans/01-hightown.png", across="2", down="1", orientation="landscape")
    assert isinstance(answer, FileResponse) and answer.download_name == "01-hightown poster 2x1.pdf"
    with open(answer.path, "rb") as stream:
        assert len(PdfReader(stream).pages) == 3  # the index, then two pages
    assert isinstance(ask(path="../world_config.json"), JsonResponse)
    assert ask(path="city_plans/02-nowhere.png").status == 404
    assert ask(path="styles/style_x.png").status == 400
