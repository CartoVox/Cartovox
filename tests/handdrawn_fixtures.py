"""Photographed hand-drawn maps with a known coastline.

Two sheets, modelled on tester photos: (a) pencil outlines on ruled, punched
notebook paper lying on a dark table, rotated and unevenly lit; (b) an ink
outline map on cream paper with red borders, pasted label strips, a glare
band and a continent that runs off the sheet, on a blue cloth. Each returns
the photo (RGB uint8), the true land mask in photo pixels, and the sheet mask
in photo pixels, so a reader is scored by IoU rather than by eye.
"""

from __future__ import annotations

import io
import math

import cv2
import numpy as np
from PIL import Image


def _blob(rng, cx, cy, radius, points=72, wobble=0.22):
    angles = np.linspace(0, 2 * np.pi, points, endpoint=False)
    shape = np.ones(points)
    for harmonic in (2, 3, 5, 7):
        shape += (wobble / harmonic ** 0.6) * rng.uniform(-1, 1) * np.cos(
            harmonic * angles + rng.uniform(0, 2 * np.pi))
    return np.stack([cx + radius * shape * np.cos(angles),
                     cy + radius * shape * 0.85 * np.sin(angles)], axis=1)


def _fill(shape, polygon, scale):
    mask = np.zeros(shape, np.uint8)
    cv2.fillPoly(mask, [np.round(polygon * scale).astype(np.int32)], 1)
    return mask.astype(bool)


def _polyline(layer, points, width, scale, value=1.0, gaps=(), rng=None):
    """Draw a closed or open stroke; `gaps` are (index, length) breaks."""
    pts = np.round(np.asarray(points) * scale).astype(np.int32)
    skip = set()
    for start, length in gaps:
        skip.update(range(start, start + length))
    for i in range(len(pts) - 1):
        if i in skip:
            continue
        w = width
        if rng is not None:
            w = max(1, int(round(width * rng.uniform(0.75, 1.25))))
        cv2.line(layer, tuple(int(v) for v in pts[i]), tuple(int(v) for v in pts[i + 1]),
                 value, max(1, int(round(w * scale))), cv2.LINE_AA)


def _densify(polygon, step=4.0, closed=True):
    pts = np.asarray(polygon, float)
    if closed:
        pts = np.vstack([pts, pts[:1]])
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(1, int(np.hypot(*(b - a)) / step))
        for t in np.linspace(0, 1, n + 1)[1:]:
            out.append(a + (b - a) * t)
    return np.array(out)


def _jitter(points, rng, amount=1.2):
    return points + rng.normal(0, amount, points.shape)


def _word(layer, rng, x, y, length, height, width, scale, value=1.0):
    """Cursive-looking handwriting: loops along a baseline."""
    pts = []
    steps = max(6, int(length / (height * 0.35)))
    for i in range(steps + 1):
        t = i / steps
        px = x + t * length + rng.uniform(-1, 1)
        py = y - height * abs(math.sin(i * 1.7 + rng.uniform(0, 0.8))) * rng.uniform(0.5, 1)
        pts.append((px, py))
    _polyline(layer, pts, width, scale, value)
    # A capital to start the name.
    _polyline(layer, [(x - 2, y), (x + 2, y - height * 1.4), (x + 5, y)], width, scale, value)


def _wavy_line(rng, start, end, amplitude, points=40):
    start, end = np.asarray(start, float), np.asarray(end, float)
    t = np.linspace(0, 1, points)[:, None]
    line = start + (end - start) * t
    normal = np.array([-(end - start)[1], (end - start)[0]])
    normal /= max(np.hypot(*normal), 1e-9)
    offset = amplitude * np.sin(t * np.pi * rng.uniform(1.5, 3) + rng.uniform(0, 3))
    return line + normal * offset


def _composite(paper, layer, colour, strength):
    """Multiply ink of `colour` into paper where `layer` (0..1) is set."""
    colour = np.asarray(colour, np.float32) / 255.0
    alpha = np.clip(layer, 0, 1)[..., None] * strength
    return paper * (1 - alpha) + paper * colour * alpha


def _photo(sheet_rgb, sheet_land, backdrop, corners, rng, lighting, jpeg_quality):
    height, width = backdrop.shape[:2]
    sh, sw = sheet_rgb.shape[:2]
    source = np.float32([[0, 0], [sw - 1, 0], [sw - 1, sh - 1], [0, sh - 1]])
    matrix = cv2.getPerspectiveTransform(source, np.float32(corners))
    warped = cv2.warpPerspective(sheet_rgb, matrix, (width, height), flags=cv2.INTER_AREA)
    alpha = cv2.warpPerspective(np.ones((sh, sw), np.float32), matrix, (width, height),
                                flags=cv2.INTER_LINEAR)
    # A soft shadow of the sheet on the table.
    shadow = cv2.GaussianBlur(cv2.warpPerspective(
        np.ones((sh, sw), np.float32), matrix @ np.array([[1, 0, 6], [0, 1, 9], [0, 0, 1]]),
        (width, height)), (0, 0), 9)
    base = backdrop.astype(np.float32) * (1 - 0.45 * shadow[..., None])
    photo = warped * alpha[..., None] + base * (1 - alpha[..., None])
    photo = photo * lighting[..., None]
    photo = cv2.GaussianBlur(photo, (0, 0), 0.7)
    photo += rng.normal(0, 2.5, photo.shape)
    photo = np.clip(photo, 0, 255).astype(np.uint8)
    stream = io.BytesIO()
    Image.fromarray(photo).save(stream, format="JPEG", quality=jpeg_quality)
    photo = np.asarray(Image.open(io.BytesIO(stream.getvalue())).convert("RGB"))
    land = cv2.warpPerspective(sheet_land.astype(np.uint8), matrix, (width, height),
                               flags=cv2.INTER_NEAREST).astype(bool)
    sheet = alpha > 0.5
    return photo, land & sheet, sheet, stream.getvalue()


def _corners(rng, centre, size, degrees, keystone):
    cx, cy = centre
    w, h = size
    theta = math.radians(degrees)
    rot = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    corners = np.array([[-w / 2 * (1 - keystone), -h / 2], [w / 2 * (1 - keystone), -h / 2],
                        [w / 2, h / 2], [-w / 2, h / 2]])
    return (corners @ rot.T) + [cx, cy]


def pencil_notebook_photo(seed=7):
    """(a) Pencil countries on ruled, hole-punched notebook paper, on a dark table."""
    rng = np.random.default_rng(seed)
    scale = 2  # drawn at twice the sheet size, then reduced: antialiased pencil
    W, H = 850, 1100
    shape = (H * scale, W * scale)
    paper = np.ones((*shape, 3), np.float32) * np.float32([246, 246, 241])
    # Crumpled paper: slow shading and a few creases.
    field = cv2.GaussianBlur(rng.normal(0, 1, (H // 10, W // 10)).astype(np.float32), (0, 0), 3)
    field = cv2.resize(field / max(1e-6, np.abs(field).max()), (shape[1], shape[0]))
    paper *= (1 + 0.05 * field)[..., None]
    for _ in range(4):
        crease = np.zeros(shape, np.float32)
        a = (rng.uniform(0, W), 0)
        b = (rng.uniform(0, W), H)
        _polyline(crease, _wavy_line(rng, a, b, 8), 2, scale)
        crease = cv2.GaussianBlur(crease, (0, 0), 2)
        paper *= (1 - 0.05 * crease)[..., None]
    # Ruled lines and the red margin.
    ruling = np.zeros(shape, np.float32)
    for y in range(95, H - 20, 30):
        _polyline(ruling, [(0, y), (W, y)], 1.6, scale)
    paper = _composite(paper, ruling, (135, 172, 228), 0.75)
    margin = np.zeros(shape, np.float32)
    _polyline(margin, [(112, 0), (112, H)], 1.8, scale)
    paper = _composite(paper, margin, (226, 104, 118), 0.8)

    land = np.zeros(shape, bool)
    pencil = np.zeros(shape, np.float32)
    continent = _blob(rng, 470, 610, 250, wobble=0.25)
    islands = [_blob(rng, 690, 215, 85), _blob(rng, 245, 205, 70), _blob(rng, 700, 985, 38)]
    lake = _blob(rng, 520, 720, 34, wobble=0.1)
    for polygon in [continent, *islands]:
        land |= _fill(shape, polygon, scale)
    land &= ~_fill(shape, lake, scale)
    # Coasts, with a few small breaks the pencil skipped.
    for polygon in [continent, *islands]:
        dense = _jitter(_densify(polygon, 3.0), rng, 0.6)
        gaps = [(int(rng.integers(5, len(dense) - 10)), int(rng.integers(1, 2)))
                for _ in range(2)]
        _polyline(pencil, dense, 2.2, scale, gaps=gaps, rng=rng)
    _polyline(pencil, _jitter(_densify(lake, 3.0), rng, 0.4), 2.0, scale)
    # Country borders across the continent, drawn in the same pencil.
    inside = _fill(shape, continent, scale)
    borders = np.zeros(shape, np.float32)
    for start, end in [((300, 330), (420, 900)), ((420, 560), (760, 640))]:
        _polyline(borders, _wavy_line(rng, start, end, 25), 2.0, scale)
    grown = cv2.dilate(inside.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    pencil = np.maximum(pencil, borders * grown)
    # Names in every country and island, one in the sea.
    for x, y, length in [(245, 560, 70), (560, 520, 120), (590, 705, 90), (240, 690, 70),
                         (640, 215, 80), (205, 205, 70)]:
        _word(pencil, rng, x, y, length, 16, 1.6, scale)
    _word(pencil, rng, 190, 960, 120, 16, 1.6, scale)       # sea names
    _word(pencil, rng, 555, 360, 60, 14, 1.6, scale)
    paper = _composite(paper, pencil, (70, 70, 76), 0.85)

    sheet = cv2.resize(np.clip(paper, 0, 255), (W, H), interpolation=cv2.INTER_AREA).astype(np.uint8)
    sheet_land = cv2.resize(land.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)
    # Punch holes show the table through the sheet.
    holes = np.zeros((H, W), np.uint8)
    for fy in (0.18, 0.5, 0.82):
        cv2.circle(holes, (40, int(H * fy)), 14, 1, -1)

    width, height = 1600, 1200
    table = np.zeros((height, width, 3), np.float32) + np.float32([62, 49, 40])
    grain = cv2.GaussianBlur(rng.normal(0, 1, (height, width)).astype(np.float32), (0, 0), sigmaX=40, sigmaY=2)
    table += (grain / max(1e-6, np.abs(grain).max()) * 14)[..., None]
    corners = _corners(rng, (820, 610), (W * 0.9, H * 0.9), 5.0, 0.02)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    lighting = 0.72 + 0.33 * (xx / width) * 0.6 + 0.33 * (1 - yy / height) * 0.4
    # Holes: composite the table into the sheet before it is placed.
    sheet_with_holes = sheet.astype(np.float32)
    hole_colour = np.float32([40, 32, 27])
    sheet_with_holes[holes.astype(bool)] = hole_colour
    photo, land_photo, sheet_photo, jpeg = _photo(
        sheet_with_holes, sheet_land, table, corners, rng, lighting, 72)
    return {"photo": photo, "land": land_photo, "sheet": sheet_photo, "jpeg": jpeg,
            "corners": corners, "sheet_size": (W, H), "sheet_land": sheet_land}


def ink_cream_photo(seed=11):
    """(b) Ink coasts on cream paper, red borders, pasted labels, glare, blue cloth."""
    rng = np.random.default_rng(seed)
    scale = 2
    W, H = 1200, 850
    shape = (H * scale, W * scale)
    paper = np.ones((*shape, 3), np.float32) * np.float32([236, 226, 198])
    field = cv2.GaussianBlur(rng.normal(0, 1, (H // 10, W // 10)).astype(np.float32), (0, 0), 3)
    field = cv2.resize(field / max(1e-6, np.abs(field).max()), (shape[1], shape[0]))
    paper *= (1 + 0.03 * field)[..., None]

    continent = _blob(rng, 230, 690, 400, wobble=0.18)     # runs off the left and bottom
    island = _blob(rng, 850, 300, 170, wobble=0.2)
    islet = _blob(rng, 1060, 680, 42)
    land = np.zeros(shape, bool)
    for polygon in (continent, island, islet):
        land |= _fill(shape, polygon, scale)
    ink = np.zeros(shape, np.float32)
    for polygon in (continent, island, islet):
        _polyline(ink, _jitter(_densify(polygon, 3.0), rng, 0.3), 3.0, scale, rng=rng)
    # A river from the coast inland.
    river = np.zeros(shape, np.float32)
    _polyline(river, _wavy_line(rng, (560, 520), (330, 420), 18), 1.8, scale)
    borders = np.zeros(shape, np.float32)
    for start, end in [((120, 330), (360, 850)), ((330, 520), (700, 700)), ((760, 140), (930, 470))]:
        _polyline(borders, _wavy_line(rng, start, end, 20), 2.2, scale)
    grown = cv2.dilate(land.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)
    borders *= grown
    river *= land
    paper = _composite(paper, borders, (205, 40, 38), 0.9)
    paper = _composite(paper, river, (60, 72, 120), 0.8)
    paper = _composite(paper, ink, (22, 20, 26), 0.95)
    # Pasted label strips: whiter paper, a faint shadow edge, typed names.
    for x, y, w in [(90, 560, 170), (330, 690, 150), (480, 560, 130), (800, 260, 150),
                    (620, 110, 190)]:
        x0, y0, x1, y1 = [v * scale for v in (x, y, x + w, y + 34)]
        paper[y0 - 2 * scale:y1 + 2 * scale, x0 - 2 * scale:x1 + 2 * scale] *= 0.95
        paper[y0:y1, x0:x1] = np.float32([250, 247, 238])
        text = np.zeros(shape, np.float32)
        _word(text, rng, x + 12, y + 24, w - 30, 13, 1.8, scale)
        paper = _composite(paper, text, (30, 28, 30), 0.9)

    sheet = cv2.resize(np.clip(paper, 0, 255), (W, H), interpolation=cv2.INTER_AREA).astype(np.uint8)
    sheet_land = cv2.resize(land.astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST).astype(bool)

    width, height = 1600, 1200
    cloth = np.zeros((height, width, 3), np.float32) + np.float32([44, 86, 168])
    weave = cv2.GaussianBlur(rng.normal(0, 1, (height, width)).astype(np.float32), (0, 0), 1.2)
    cloth += (weave * 10)[..., None]
    corners = _corners(rng, (800, 600), (W * 1.12, H * 1.12), -2.0, 0.015)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    lighting = 0.95 - 0.28 * np.clip((yy / height - 0.55) * 1.6, 0, 1) * np.clip(1 - xx / width, 0, 1)
    lighting *= 1 - 0.12 * np.clip(1 - yy / (height * 0.25), 0, 1)
    photo, land_photo, sheet_photo, _ = _photo(sheet, sheet_land, cloth, corners, rng, lighting, 95)
    # Glare: a bright band down the middle, washing out the paper's colour.
    band = np.exp(-((xx - width * 0.52) / (width * 0.07)) ** 2)
    glare = photo.astype(np.float32)
    glare += (255 - glare) * (0.6 * band)[..., None]
    glare += rng.normal(0, 2, glare.shape)
    photo = np.clip(glare, 0, 255).astype(np.uint8)
    stream = io.BytesIO()
    Image.fromarray(photo).save(stream, format="JPEG", quality=78)
    photo = np.asarray(Image.open(io.BytesIO(stream.getvalue())).convert("RGB"))
    return {"photo": photo, "land": land_photo, "sheet": sheet_photo, "jpeg": stream.getvalue(),
            "corners": corners, "sheet_size": (W, H), "sheet_land": sheet_land}


def paper_sheet_photos(count=3, seed=5):
    """(c) One map drawn across `count` sheets of cream paper, each photographed.

    Modelled on a tester who drew a world over several sheets laid side by side
    and photographed each on a wooden table: off-white paper with a slow tint,
    a vignette and a gradient from the window, ink coasts (a continent that runs
    from one sheet onto the next, islands, a lake), country borders and names
    inside the land, a name in the sea. Every sheet is turned and keystoned a
    little differently. Returns one record per sheet, as `pencil_notebook_photo`
    does, plus where each sheet sits in the drawing ("offset").
    """
    rng = np.random.default_rng(seed)
    scale = 2
    W, H = 850, 1100
    world_w = W * count
    shape = (H * scale, world_w * scale)
    # The drawing across every sheet, at twice the size.
    continents = [_blob(rng, 0.82 * W, 600, 330, wobble=0.2)]
    islands = [_blob(rng, 230, 230, 85), _blob(rng, 1.45 * W, 950, 72),
               _blob(rng, 1.6 * W, 210, 55)]
    lakes = [_blob(rng, 0.66 * W, 640, 38, wobble=0.1)]
    if count >= 3:
        continents.append(_blob(rng, 2.42 * W, 470, 250, wobble=0.22))
        islands.append(_blob(rng, 2.7 * W, 960, 60))
    land = np.zeros(shape, bool)
    for polygon in continents + islands:
        land |= _fill(shape, polygon, scale)
    for polygon in lakes:
        land &= ~_fill(shape, polygon, scale)
    ink = np.zeros(shape, np.float32)
    for polygon in continents + islands + lakes:
        _polyline(ink, _jitter(_densify(polygon, 3.0), rng, 0.4), 2.6, scale, rng=rng)
    borders = np.zeros(shape, np.float32)
    for start, end in [((0.62 * W, 330), (0.75 * W, 900)), ((0.95 * W, 360), (1.1 * W, 860)),
                       ((2.3 * W, 260), (2.5 * W, 700))]:
        _polyline(borders, _wavy_line(rng, start, end, 22), 2.0, scale)
    borders *= land
    names = [(0.55 * W, 470, 90), (0.6 * W, 800, 80), (0.92 * W, 560, 90), (1.04 * W, 760, 70),
             (1.07 * W, 420, 60), (200, 236, 70), (1.41 * W, 957, 60), (1.57 * W, 216, 40),
             (2.33 * W, 430, 90), (2.45 * W, 600, 80), (2.66 * W, 966, 50)]
    for x, y, length in names:
        if x < world_w:
            _word(ink, rng, x, y, length, 15, 1.7, scale)
    _word(ink, rng, 0.3 * W, 1000, 110, 15, 1.7, scale)      # a sea's name

    photos = []
    for index in range(count):
        left = index * W * scale
        sheet_ink = ink[:, left:left + W * scale]
        sheet_borders = borders[:, left:left + W * scale]
        sheet_land = land[:, left:left + W * scale]
        paper = np.ones((H * scale, W * scale, 3), np.float32) * np.float32(
            [238 - 3 * index, 231 - 2 * index, 212 - 4 * index])
        field = cv2.GaussianBlur(rng.normal(0, 1, (H // 10, W // 10)).astype(np.float32), (0, 0), 3)
        field = cv2.resize(field / max(1e-6, np.abs(field).max()), (W * scale, H * scale))
        paper *= (1 + 0.035 * field)[..., None]
        paper = _composite(paper, sheet_borders, (190, 50, 45), 0.85)
        paper = _composite(paper, sheet_ink, (34, 30, 36), 0.92)
        sheet = cv2.resize(np.clip(paper, 0, 255), (W, H), interpolation=cv2.INTER_AREA).astype(np.uint8)
        small_land = cv2.resize(sheet_land.astype(np.uint8), (W, H),
                                interpolation=cv2.INTER_NEAREST).astype(bool)
        width, height = 1100, 1300
        table = np.zeros((height, width, 3), np.float32) + np.float32([70 - 6 * index, 54, 42])
        grain = cv2.GaussianBlur(rng.normal(0, 1, (height, width)).astype(np.float32), (0, 0),
                                 sigmaX=2, sigmaY=36)
        table += (grain / max(1e-6, np.abs(grain).max()) * 12)[..., None]
        corners = _corners(rng, (550 + rng.uniform(-20, 20), 650 + rng.uniform(-20, 20)),
                           (W * 0.98, H * 0.98), rng.uniform(-3.5, 3.5), rng.uniform(0, 0.025))
        yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
        radius = np.hypot((xx - width / 2) / width, (yy - height / 2) / height)
        lighting = (1.0 - 0.45 * radius ** 2) * (0.9 + 0.12 * (xx / width) * (1 if index % 2 else -1)
                                                 + (0.06 if index % 2 else 0.12))
        photo, land_photo, sheet_photo, jpeg = _photo(sheet, small_land, table, corners, rng, lighting, 80)
        photos.append({"photo": photo, "land": land_photo, "sheet": sheet_photo, "jpeg": jpeg,
                       "corners": corners, "sheet_size": (W, H), "sheet_land": small_land,
                       "offset": index * W, "name": f"sheet-{index + 1}.jpg"})
    return photos


def iou(actual, expected):
    actual, expected = np.asarray(actual, bool), np.asarray(expected, bool)
    union = np.count_nonzero(actual | expected)
    return np.count_nonzero(actual & expected) / union if union else 1.0
