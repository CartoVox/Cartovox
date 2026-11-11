"""A region's first step holds its great rivers along the World map's drawn
courses (world/continent_terrain.py ``world_courses``), not along the links
between the world's cell centres, so they lie where the World map draws them."""

from types import SimpleNamespace

import numpy as np

from world import continent_terrain as cterr
from world.continent_tiles import WorldCrop
from world.frames import LAEAFrame
from world.regional_refinement_hydrology import corridor_depth

RADIUS = 6100.0
HEIGHT, WIDTH = 36, 72              # 5 degree world cells, about 530 km
ROW, FIRST, LAST = 17, 34, 39       # a river east along row 17


def _world():
    land = np.ones((HEIGHT, WIDTH), dtype=bool)
    river = np.zeros((HEIGHT, WIDTH), dtype=bool)
    river[ROW, FIRST:LAST + 1] = True
    receiver = np.full((HEIGHT, WIDTH), -1, dtype=np.int64)
    for c in range(FIRST, LAST + 1):
        receiver[ROW, c] = ROW * WIDTH + c + 1
    drainage = np.zeros((HEIGHT, WIDTH))
    drainage[ROW, FIRST:LAST + 1] = np.linspace(4e5, 9e5, LAST - FIRST + 1)
    fields = {"land": land, "is_river": river, "channel_receiver": receiver,
              "drainage_km2": drainage, "elevation": np.full((HEIGHT, WIDTH), 300.0)}
    # The World map's course swings a third of a cell either side of the
    # row its cells run along.
    x = np.linspace(FIRST + 0.5, LAST + 0.5, 61)
    y = ROW + 0.5 + 0.33 * np.sin((x - FIRST - 0.5) * np.pi / 2.5)
    reach = {"path": np.arange(FIRST, LAST + 1) + ROW * WIDTH,
             "geometry_xy": np.column_stack((x, y)),
             "path_drainage_km2": drainage[ROW, FIRST:LAST + 1]}
    return fields, reach


def _window(factor=8):
    cell_km = 2.0 * np.pi * RADIUS / WIDTH / factor
    frame = LAEAFrame(2.5, 5.0, cell_km, 56, 24, RADIUS)
    return SimpleNamespace(frame=frame, cell_km=cell_km, row0=0, col0=0,
                           shape=(frame.h, frame.w), factor=factor)


def test_courses_are_cut_to_the_crop_and_name_the_links_they_draw():
    fields, reach = _world()
    courses = cterr.world_courses([reach], HEIGHT, WIDTH)
    assert courses["starts"] == [0]
    assert courses["covered"] == list(range(ROW * WIDTH + FIRST, ROW * WIDTH + LAST))
    # About four points a cell, read as fractional (row, column).
    assert len(courses["rows"]) >= 4 * (LAST - FIRST)
    assert abs(courses["cols"][0] - FIRST) < 1e-9 and abs(courses["rows"][0] - ROW) < 1e-9
    near = cterr.courses_near(courses, ROW - 3, ROW + 3, FIRST - 2, 12)
    assert near is not None and near["covered"] == courses["covered"]
    assert cterr.courses_near(courses, 0, 5, 0, 10) is None


def test_a_region_holds_the_drawn_course_not_the_links_between_cell_centres():
    fields, reach = _world()
    courses = cterr.world_courses([reach], HEIGHT, WIDTH)
    window = _window()
    plain = WorldCrop(HEIGHT, WIDTH, RADIUS, 0, HEIGHT, 0, WIDTH, fields)
    held = WorldCrop(HEIGHT, WIDTH, RADIUS, 0, HEIGHT, 0, WIDTH, fields, courses=courses)
    assert held.with_fields(fields).courses is courses
    links = cterr.tile_boundary(window, plain)
    along = cterr.tile_boundary(window, held)
    # The river's links give way to the course; the exits stay the world's.
    assert links["fixed"] == [] and len(links["segments"]) > len(along["segments"])
    assert len(along["fixed"]) > 4 * (LAST - FIRST - 1)
    assert np.array_equal(links["exits"], along["exits"])
    shape = window.shape
    flat = np.zeros(shape)

    def deepest_rows(boundary):
        burn = corridor_depth(shape, boundary["segments"], window.factor, flat, None,
                              warp_noise=(flat, flat), fixed=boundary["fixed"])
        return burn, np.argmax(burn, axis=0)

    # Where the World map's course is drawn, fine row by fine column.
    rows = np.asarray(courses["rows"])
    cols = np.asarray(courses["cols"])
    y, x = held.place(window, rows, cols)
    burn_links, by_links = deepest_rows(links)
    burn_course, by_course = deepest_rows(along)
    wanted = np.interp(np.arange(shape[1]) + 0.5, x, y)
    inside = (np.arange(shape[1]) + 0.5 > x.min() + 4) & (np.arange(shape[1]) + 0.5 < x.max() - 4)
    off_course = np.abs(by_course[inside] + 0.5 - wanted[inside])
    off_links = np.abs(by_links[inside] + 0.5 - wanted[inside])
    assert off_course.max() <= 1.0
    assert off_links.max() > 2.0
    assert burn_course.max() > 0.0 and burn_links.max() > 0.0
