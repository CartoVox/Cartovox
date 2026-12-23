"""Place a confirmed import on the surface of a non-globe world."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import math

import numpy as np
from PIL import Image, PngImagePlugin

from . import held_lakes
from .ui_text import Text

SHAPES = ("flat", "disc", "disc-two", "ringworld", "torus")


@dataclass(frozen=True)
class Placement:
    shape: str
    source_ratio: float
    width_km: float
    height_km: float
    #: A CartoVox heightmap of a disc: how many km one face's picture covers,
    #: a little more than the disc, and the arc from its hub to its rim.
    face_km: float | None = None
    rim_deg: float | None = None

    @property
    def faces(self) -> int:
        return 2 if self.shape == "disc-two" else 1

    @property
    def disc(self) -> bool:
        return self.shape in ("disc", "disc-two")

    @property
    def fit(self) -> str:
        if self.disc:
            return "pad" if self.face_km is None else "exact"
        if math.isclose(self.source_ratio, self.width_km / self.height_km, rel_tol=0.005):
            return "exact"
        return "pad" if self.shape == "flat" else "stretch"

    def public(self) -> dict:
        return {"shape": self.shape, "source_ratio": self.source_ratio,
                "width_km": self.width_km, "height_km": self.height_km, "fit": self.fit}


def disc_settings(placement: Placement | str) -> dict:
    """The disc an import makes: a usual one for a shape's name, and for the
    heightmap of a disc its own size and span of climates."""
    from .disc_worlds import SPANS, clean_disc
    shape = placement if isinstance(placement, str) else placement.shape
    asked = {"faces": "two" if shape == "disc-two" else "one"}
    if not isinstance(placement, str) and placement.face_km is not None:
        asked["diameter_km"] = placement.width_km
        span = next((name for name, arc in SPANS.items() if arc == placement.rim_deg), None)
        if span:
            asked["span"] = span
    return clean_disc(asked)


def _own_disc(shape: str, ratio: float, sheet) -> Placement | None:
    """A CartoVox heightmap of a disc on a disc of its own size."""
    faces = 2 if shape == "disc-two" else 1
    if not sheet or sheet.get("projection") != "disc_plane" or sheet.get("faces") != faces:
        return None
    face_km = float(sheet.get("height_km") or 0.0)
    diameter = float(sheet.get("diameter_km") or 0.0)
    # A sheet cropped or stretched since is only a picture.
    if not 0.0 < diameter <= face_km <= 1.5 * diameter or not math.isclose(ratio, faces, rel_tol=0.01):
        return None
    own = Placement(shape, ratio, diameter, diameter, face_km, sheet.get("rim_deg"))
    try:
        disc_settings(own)
    except ValueError:
        return None
    return own


def _own_size(shape: str, ratio: float, sheet) -> tuple[float, float] | None:
    """The kilometres a CartoVox heightmap of the same kind of world was
    drawn over (:func:`world.import_workshop.heightmap_sheet`)."""
    from .config import LIMITS
    if not sheet or sheet.get("projection") != {"flat": "flat_sheet", "ringworld": "ring_sheet"}.get(shape):
        return None
    across, down = float(sheet.get("width_km") or 0.0), float(sheet.get("height_km") or 0.0)
    if across <= 0.0 or down <= 0.0 or not math.isclose(across / down, ratio, rel_tol=0.05):
        return None
    limits = (LIMITS["flat_width_km"], LIMITS["flat_height_km"])
    if all(low <= size <= high for size, (low, high) in zip((across, down), limits)) \
            and (shape == "flat" or down <= across / 2):
        return across, down
    return None


def plan(shape: str, height: int, width: int, sheet=None) -> Placement:
    """``sheet`` is what a CartoVox heightmap says about itself: a flat world
    or a ringworld comes back at its own size, not at the usual one."""
    ratio = width / height
    own = _own_size(shape, ratio, sheet)
    if own is None and shape in ("disc", "disc-two"):
        disc = _own_disc(shape, ratio, sheet)
        if disc is not None:
            return disc
    if own:
        # The cells of the picture divide the sheet evenly, so it fills it.
        return Placement(shape, own[0] / own[1], *own)
    if shape == "flat":
        # Use a default 6,000 km across, widening a tall sheet when its
        # height would otherwise cross the flat workshop's size limits.
        across = min(40000.0, max(500.0, min(6000.0, 40000.0 * ratio)))
        down = min(40000.0, max(500.0, across / ratio))
    elif shape == "ringworld":
        across = 12000.0
        down = min(across / 2, max(5.0, across / ratio))
    elif shape == "torus":
        from .torus_world import ASPECT, MAJOR_KM
        across = math.tau * MAJOR_KM[2]
        down = across / min(ASPECT[1], max(ASPECT[0], ratio))
    elif shape in ("disc", "disc-two"):
        across = down = disc_settings(shape)["diameter_km"]
    else:
        raise ValueError(Text("Choose an available world shape for this map."))
    return Placement(shape, ratio, across, down)


def build_settings(placement: Placement) -> dict:
    if placement.shape == "flat":
        return {"world_shape": "flat", "flat_outline": "rectangle", "flat_edge": "sea",
                "flat_width_km": placement.width_km, "flat_height_km": placement.height_km}
    if placement.shape == "ringworld":
        from .ringworld import settings
        return settings({"flat_width_km": placement.width_km, "flat_height_km": placement.height_km,
                         "ring_rim_sea_percent": 0})
    if placement.shape == "torus":
        from .torus_world import settings
        # For a circular tube the two chart circumferences have ratio R/r.
        # The usual non-circular tube would shift the ratio after the fit.
        return settings({"torus_aspect": placement.width_km / placement.height_km,
                         "torus_tube_scale": 0.0})
    from .disc_worlds import host_overrides
    return host_overrides(disc_settings(placement))


def _flat_spans(placement: Placement) -> tuple[float, float]:
    target = placement.width_km / placement.height_km
    return min(1.0, placement.source_ratio / target), min(1.0, target / placement.source_ratio)


def _disc_spans(placement: Placement) -> tuple[float, float]:
    # A rectangle with its corners on the rim, expressed as fractions of
    # the face diameter. Each half of a two-sided sheet is its own rectangle.
    # A disc's own heightmap already has the rim on it.
    if placement.face_km is not None:
        return placement.face_km / placement.width_km, placement.face_km / placement.height_km
    ratio = placement.source_ratio / placement.faces
    diagonal = math.hypot(ratio, 1.0)
    return ratio / diagonal, 1.0 / diagonal


def _disc_frame(disc: dict, face: str):
    from .disc_shape import FACE_CENTRES
    from .frames import LAEAFrame
    return LAEAFrame(*FACE_CENTRES[face], 1.0, 1, 1, disc["globe_radius_km"])


def map_point(placement: Placement, lon: float, lat: float) -> list[float]:
    """Move geometry with the same source-to-surface map as the raster."""
    if placement.disc:
        disc = disc_settings(placement)
        x = (float(lon) + 180.0) / 360.0 * placement.faces
        face = "back" if placement.faces == 2 and x >= 1.0 else "front"
        x -= face == "back"
        width, height = _disc_spans(placement)
        across = (x - 0.5) * width * disc["diameter_km"]
        north = float(lat) / 180.0 * height * disc["diameter_km"]
        lat, lon = _disc_frame(disc, face).inverse_km(across, north)
    elif placement.fit == "pad":
        width, height = _flat_spans(placement)
        lon, lat = lon * width, lat * height
    return [round(float(lon), 6), round(float(lat), 6)]


def _samples(placement: Placement, source_shape: tuple[int, int]):
    """Fractions of the source at each output cell, with a mask for the sea pad."""
    if placement.disc:
        disc = disc_settings(placement)
        columns = max(1024, min(2048, max(source_shape) * 2))
        rows = columns // 2
        lon = (np.arange(columns) + 0.5) * 360 / columns - 180
        lat = 90 - (np.arange(rows) + 0.5) * 180 / rows
        width, height = _disc_spans(placement)
        x, y = _disc_frame(disc, "front").forward_km(lat[:, None], lon[None, :])
        if placement.faces == 2:
            bx, by = _disc_frame(disc, "back").forward_km(lat[:, None], lon[None, :])
            back = lat[:, None] < 0
            x, y = np.where(back, bx, x), np.where(back, by, y)
        # A disc's own sheet is at its lowest past the rim, a cliff no
        # resampling may draw into the disc: plain sea stands there.
        on_disc = np.hypot(x, y) <= disc["rim_km"] if placement.face_km is not None else True
        x = x / (width * disc["diameter_km"]) + 0.5
        y = 0.5 - y / (height * disc["diameter_km"])
        inside = (x >= 0) & (x < 1) & (y >= 0) & (y < 1) & on_disc
        if placement.faces == 2:
            x = (x + back) / 2
        return x, y, inside
    if placement.fit != "pad":
        return None
    width, height = _flat_spans(placement)
    rows = max(1, min(2048, math.ceil(source_shape[0] / height)))
    columns = max(1, min(2048, math.ceil(source_shape[1] / width)))
    x = ((np.arange(columns)[None, :] + 0.5) / columns - 0.5) / width + 0.5
    y = ((np.arange(rows)[:, None] + 0.5) / rows - 0.5) / height + 0.5
    return x, y, (x >= 0) & (x < 1) & (y >= 0) & (y < 1)


def _sample(array, samples, outside):
    if samples is None:
        return array
    x, y, inside = samples
    rows, columns = array.shape[:2]
    # Safe indices even outside the disc. Those samples are replaced below.
    i = (np.clip(np.nan_to_num(x), 0, 1) * columns).astype(int).clip(0, columns - 1)
    j = (np.clip(np.nan_to_num(y), 0, 1) * rows).astype(int).clip(0, rows - 1)
    result = array[j, i]
    result[~inside] = outside
    return result


def _placement_words(placement: Placement) -> str:
    """What the import report says of the ground the sheet was laid on."""
    if placement.face_km is not None:
        return (f"The sheet is the whole map of a disc {placement.width_km:,.0f} km across"
                + (": its front on the left, its back on the right." if placement.faces == 2 else "."))
    if placement.disc:
        return (f"The sheet is laid on the face of a disc {placement.width_km:,.0f} km across, "
                "with sea around it." if placement.faces == 1 else
                "The left half of the sheet is the front of a disc and the right half its back, "
                f"each {placement.width_km:,.0f} km across, with sea around them.")
    size = f"{placement.width_km:,.0f} × {placement.height_km:,.0f} km"
    edges = {"flat": "none of its edges meet",
             "ringworld": "its left and right edges meet around the belt",
             "torus": "its left and right edges meet, and so do its top and bottom"}[placement.shape]
    return f"The sheet becomes the whole surface, {size}: {edges}."


def place_rasters(preparation: dict, placement: Placement) -> None:
    """Keep every guide in register with the imported land and water."""
    report = preparation["report"]
    source_shape = tuple(report["working_shape"])
    report["shape_placement"] = placement.public()
    for row in (report.get("import_report") or {}).get("transformed") or []:
        if row.get("what") == "Placement":
            row["detail"] = _placement_words(placement)
    samples = _samples(placement, source_shape)
    if samples is None:
        return
    source = BytesIO(preparation["data"])
    output = BytesIO()
    if preparation["extension"] == ".npz":
        with np.load(source, allow_pickle=False) as archive:
            np.savez_compressed(output,
                elevation=_sample(archive["elevation"], samples, -1000),
                authored_land=_sample(archive["authored_land"], samples, 0),
                **({held_lakes.ARRAY: _sample(archive[held_lakes.ARRAY], samples, np.nan)}
                   if held_lakes.ARRAY in archive.files else {}),
                **({held_lakes.FRESH_ARRAY: _sample(archive[held_lakes.FRESH_ARRAY], samples, 0)}
                   if held_lakes.FRESH_ARRAY in archive.files else {}))
    else:
        with Image.open(source) as image:
            categorical = preparation["terrain_image_mode"] == "land-water"
            array = np.asarray(image.convert("RGB") if categorical else image)
            outside = (24, 72, 156) if categorical else 0
            meta = PngImagePlugin.PngInfo()
            for key, value in image.text.items():
                meta.add_text(key, value)
            Image.fromarray(_sample(array, samples, outside)).save(output, format="PNG", pnginfo=meta)
    preparation["data"] = output.getvalue()
    if preparation.get("class_index") is not None:
        from .map_intent import NO_READING
        preparation["class_index"] = _sample(preparation["class_index"], samples, NO_READING)
    if preparation.get("mountain_guide") is not None:
        guide = preparation["mountain_guide"]
        guide["level"] = _sample(guide["level"], samples, 0)
    if preparation.get("tectonic_guide") is not None:
        guide = preparation["tectonic_guide"]
        guide["plate_id"] = _sample(guide["plate_id"], samples, -1)
        guide["authored_land"] = _sample(guide["authored_land"], samples, False)


def placed_picture(picture: Image.Image, placement: Placement) -> Image.Image:
    """Keep the authored art on the same frame as the simulated coastline."""
    samples = _samples(placement, (picture.height, picture.width))
    if samples is not None:
        return Image.fromarray(_sample(np.asarray(picture), samples, (24, 72, 156)))
    scale = min(2048 / max(placement.width_km, placement.height_km),
                picture.width / placement.width_km)
    return picture.resize((max(1, round(placement.width_km * scale)),
                           max(1, round(placement.height_km * scale))),
                          Image.Resampling.LANCZOS)
