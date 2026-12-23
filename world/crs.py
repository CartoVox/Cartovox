"""Coordinate reference systems for map imports, read and undone in NumPy.

A GIS file says where it sits in one of thousands of coordinate systems.
Everything after the import reads longitude and latitude in degrees, so a
file in metres is turned back into degrees first -- and one this module
cannot turn back is refused by name rather than read as if it were degrees.

Twelve families are supported, which between them cover most files an author
is handed:

* geographic longitude/latitude: EPSG:4326 and its relatives (NAD83, ETRS89,
  GDA94 ...), which are taken as WGS 84, and older datums (OSGB 1936, ED50,
  NAD27 ...);
* Web Mercator / Pseudo-Mercator (EPSG:3857 and its aliases), the projection
  of web map tiles;
* ellipsoidal Mercator (EPSG:3395 and explicit variant A or B parameters,
  including ESRI's Mercator by its standard parallel);
* Lambert Conic Conformal 2SP (EPSG:2154, 3034, Belgian Lambert 72 31370 and
  explicit parameters) and
  1SP (the NTF Lambert zones, explicit parameters and GeoTIFF CT 9);
* Polar Stereographic variants A/B (EPSG:3413, 3031, 3976, 3995, 3032, the UPS
  zones, ESRI's Stereographic on a pole, and explicit parameters), and
  variant C (EPSG:2985, explicit WKT and registered GeoTIFF conversion);
* Albers Equal Area (EPSG:5070, 3577 and explicit parameters);
* Lambert Azimuthal Equal Area (EPSG method 9820): LAEA Europe (3035), the
  North Pole LAEA grids (3571-3576), EASE-Grid 2.0 (6931, 6932), explicit WKT
  and GeoTIFF CT 10, on any aspect from equatorial to polar;
* Hotine Oblique Mercator variant B (EPSG method 9815), which with azimuth 90
  degrees is the Swiss projection: EPSG:2056 (LV95), 21781 (LV03) and
  explicit WKT, including GDAL's Swiss Oblique Cylindrical;
* Oblique Stereographic (EPSG method 9809), through explicit WKT, EPSG:28992
  (Amersfoort / RD New), explicit GeoTIFF CT16 parameters, and registered
  GeoTIFF conversion 19914 with an explicit Amersfoort base and axis units;
* Equidistant Cylindrical (EPSG method 1028), the Plate Carrée of world
  maps: EPSG:4087 and 32662 (and 32663), ESRI:54001 and 54002, explicit WKT
  (GDAL's Equirectangular, ESRI's Equidistant_Cylindrical and Plate_Carree)
  and GeoTIFF CT 17, on the ellipsoid as PROJ's eqc reads all of them;
* Robinson: ESRI:54030 (World Robinson), explicit WKT and GeoTIFF CT 23, on
  a sphere of the datum's equatorial radius, by PROJ's robin table;
* Transverse Mercator, which includes every UTM zone, SWEREF99 TM (3006),
  NZTM2000 (2193) and British National Grid (27700), by the Krüger series
  to sixth order in the third flattening (C. F. F. Karney, "Transverse
  Mercator with an accuracy of a few nanometers", J. Geodesy 85 (2011)
  475-485). Its truncation error inside a
  UTM zone is nanometres; the checks against published values and PROJ are in
  tests/test_import_crs.py.

Every family's longitude and latitude are on its own datum. Where that is an
older datum with a published EPSG Helmert transformation to WGS 84 (OSGB
1936, BD72, NTF, CH1903 and CH1903+, Amersfoort, ED50, NAD27, Tokyo, Pulkovo
1942, AGD66/84, NZGD49: DATUM_TRANSFORMATIONS), to_lonlat moves the result
onto WGS 84 through Earth-centred coordinates, agreeing with PROJ's same
transformation to well under a millimetre, and the note names the
transformation and its accuracy. The GRS 1980 frames (ETRS89, NAD83, GDA94
...) sit within a metre or two of WGS 84 and are read as it, unchanged; a
datum with no known transformation is read unshifted, and the note says so.

pyproj and GDAL would read every CRS there is. They are not used because the
installers carry one locked set of dependencies on three platforms
(desktop/build/requirements.txt), and these twelve families fit in one module.

Detection reads what a file says and nothing else: a shapefile's ``.prj``
(WKT 1, ESRI's dialect of it, or WKT 2), a GeoTIFF's GeoKey directory, and a
GeoJSON file's legacy ``crs`` member. Nothing is inferred from the size of the
numbers.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

GEOGRAPHIC = "geographic"
WEB_MERCATOR = "web-mercator"
TRANSVERSE_MERCATOR = "transverse-mercator"
MERCATOR = "mercator"
LAMBERT_CONFORMAL_CONIC = "lambert-conformal-conic"
POLAR_STEREOGRAPHIC = "polar-stereographic"
ALBERS_EQUAL_AREA = "albers-equal-area"
OBLIQUE_STEREOGRAPHIC = "oblique-stereographic"
LAMBERT_AZIMUTHAL_EQUAL_AREA = "lambert-azimuthal-equal-area"
OBLIQUE_MERCATOR = "oblique-mercator"
EQUIDISTANT_CYLINDRICAL = "equidistant-cylindrical"
ROBINSON = "robinson"

WGS84_A, WGS84_F = 6378137.0, 1 / 298.257223563
GRS80_A, GRS80_F = 6378137.0, 1 / 298.257222101

REPROJECT_ADVICE = ("reproject to WGS 84 (EPSG:4326), Web Mercator or UTM and "
                    "import again")


class CRSError(ValueError):
    """A coordinate system that is unreadable, or readable but unsupported.

    ``found`` names what the file said, so a caller can put it in a sentence
    about that file ("That shapefile is in ...").
    """

    def __init__(self, found: str, why: str = "is not supported yet",
                 subject: str = "", unreadable: bool = False,
                 message: Optional[str] = None):
        self.found, self.why, self.unreadable = found, why, unreadable
        self.composed = message is None
        if message is None:
            text = f"{subject} is in {found}, which {why}" if subject else f"{found} {why}"
            message = f"{text}; {REPROJECT_ADVICE}"
        super().__init__(message)

    def about(self, subject: str) -> "CRSError":
        """The same refusal, said about one file."""
        if not self.composed:
            return self
        return CRSError(self.found, self.why, subject, self.unreadable)


def not_degrees(found: Optional[CRS], x: float, y: float) -> CRSError:
    """The refusal for coordinates that cannot be degrees.

    Said about what the file claimed: nothing, or a longitude/latitude
    system its numbers do not fit. The words "longitude/latitude" are kept
    in it; the shapefile reader recognises its own failure by them.
    """
    point = f"one point reads {x:,.6g}, {y:,.6g}"
    if found is None:
        return CRSError("", unreadable=True, message=(
            f"GeoJSON needs longitude/latitude in degrees, and these coordinates "
            f"are not ({point}); the file does not name a coordinate system. Add a "
            '"crs" member that names it, such as "EPSG:32633" or "EPSG:3857", or '
            "reproject it to WGS 84 (EPSG:4326) and export again."))
    return CRSError(found.label, unreadable=True, message=(
        f"This GeoJSON names {found.label}, longitude/latitude in degrees, but its "
        f"coordinates are not degrees ({point}). Correct its \"crs\" member, or "
        "reproject it to WGS 84 (EPSG:4326) and export again."))


# ---------------------------------------------------------------------------
# Datums and ellipsoids
# ---------------------------------------------------------------------------

#: name -> (a, f). Only the ellipsoids a supported projection is met on.
ELLIPSOIDS = {
    "WGS 84": (WGS84_A, WGS84_F),
    "GRS 1980": (GRS80_A, GRS80_F),
    "Clarke 1866": (6378206.4, 1 / 294.978698213898),
    "International 1924": (6378388.0, 1 / 297.0),
    "Airy 1830": (6377563.396, 1 / 299.3249646),
    "Bessel 1841": (6377397.155, 1 / 299.1528128),
    "Clarke 1880 (IGN)": (6378249.2, 1 / 293.466021293627),
    "Krassowsky 1940": (6378245.0, 1 / 298.3),
    "Australian National Spheroid": (6378160.0, 1 / 298.25),
}
#: EPSG ellipsoid codes, as GeoTIFF's GeogEllipsoidGeoKey gives them.
ELLIPSOID_CODES = {7030: "WGS 84", 7019: "GRS 1980", 7008: "Clarke 1866",
                   7022: "International 1924", 7001: "Airy 1830",
                   7004: "Bessel 1841", 7011: "Clarke 1880 (IGN)",
                   7024: "Krassowsky 1940", 7003: "Australian National Spheroid"}

#: (words in a datum's name, label, ellipsoid, how far it sits from WGS 84).
#: "small" datums are realisations of the same frame and sit within a metre
#: or two of WGS 84; "large" ones are older and can sit hundreds of metres off.
DATUMS = (
    (("wgs1984", "wgs84", "worldgeodeticsystem1984"), "WGS 84", "WGS 84", None),
    (("northamerican1983", "nad83", "northamericandatum1983"), "NAD83", "GRS 1980", "small"),
    (("etrs1989", "etrs89", "europeanterrestrialreference"), "ETRS89", "GRS 1980", "small"),
    (("gda2020", "geocentricdatumofaustralia2020"), "GDA2020", "GRS 1980", "small"),
    (("gda94", "gda1994", "geocentricdatumofaustralia1994"), "GDA94", "GRS 1980", "small"),
    (("sirgas2000", "sistemadereferenciageocentricoparalasamericas2000"),
     "SIRGAS 2000", "GRS 1980", "small"),
    (("nzgd2000", "newzealandgeodeticdatum2000"), "NZGD2000", "GRS 1980", "small"),
    (("jgd2011",), "JGD2011", "GRS 1980", "small"),
    (("jgd2000", "japanesegeodeticdatum2000"), "JGD2000", "GRS 1980", "small"),
    (("rgf93", "reseaugeodesiquefrancais1993"), "RGF93", "GRS 1980", "small"),
    (("cgcs2000", "chinageodeticcoordinatesystem2000"), "CGCS2000", "GRS 1980", "small"),
    (("sweref99",), "SWEREF99", "GRS 1980", "small"),
    (("hartebeesthoek94",), "Hartebeesthoek94", "WGS 84", "small"),
    (("northamerican1927", "nad27", "northamericandatum1927"), "NAD27", "Clarke 1866", "large"),
    (("european1950", "ed50", "europeandatum1950"), "ED50", "International 1924", "large"),
    (("osgb1936", "osgb36", "ordnancesurveyofgreatbritain1936"), "OSGB 1936", "Airy 1830", "large"),
    (("bd72", "belge1972", "reseaunationalbelge1972"), "BD72", "International 1924", "large"),
    (("tokyo",), "Tokyo", "Bessel 1841", "large"),
    (("ch1903",), "CH1903", "Bessel 1841", "large"),
    (("nouvelletriangulationfrancaise", "ntfparis", "dntf"), "NTF", "Clarke 1880 (IGN)", "large"),
    # The Polish and East German realisations have their own transformations;
    # they are named, and stay unshifted, rather than taken for Russia's.
    (("pulkovo194258",), "Pulkovo 1942(58)", "Krassowsky 1940", "large"),
    (("pulkovo194283",), "Pulkovo 1942(83)", "Krassowsky 1940", "large"),
    (("pulkovo1942",), "Pulkovo 1942", "Krassowsky 1940", "large"),
    (("agd66", "australiangeodeticdatum1966"), "AGD66", "Australian National Spheroid", "large"),
    (("agd84", "australiangeodeticdatum1984"), "AGD84", "Australian National Spheroid", "large"),
    (("nzgd49", "newzealandgeodeticdatum1949"), "NZGD49", "International 1924", "large"),
)
#: How far a "large" datum sits from WGS 84, where it is known more closely
#: than "a few hundred metres": PROJ 9.8.1's EPSG Helmert shifts 1314 and
#: 15929 across Great Britain (70 to 134 m) and Belgium (103 to 113 m).
#: Said only when the shift itself cannot be applied (datum_transformation).
DATUM_REACH = {"OSGB 1936": "can reach about 130 metres", "BD72": "is about 110 metres"}


@dataclass(frozen=True)
class DatumTransformation:
    """One published EPSG transformation from a datum to WGS 84.

    A Helmert transformation between Earth-centred coordinates: the point
    on the datum's ellipsoid (at height zero) goes to X, Y, Z, is moved by
    three translations, three small rotations and a scale, and comes back
    as longitude and latitude on WGS 84. Rotations are in radians, the
    scale difference in parts per million. ``frame`` is True for EPSG's
    coordinate frame convention (EPSG methods 9607 and 1032), whose
    rotations have the opposite sign to the position vector convention
    (9606 and 1033). PROJ applies the small-angle rotation matrix to both; so
    does this module, so the two agree to well under a millimetre.
    """

    code: str                 # "EPSG:1314"
    ellipsoid: str            # the source datum's ellipsoid, in ELLIPSOIDS
    translation: Tuple[float, float, float]
    rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale_ppm: float = 0.0
    frame: bool = False
    accuracy_m: float = 0.0   # EPSG's published accuracy for the transformation
    area: str = ""            # where that accuracy holds

    def matrix(self) -> np.ndarray:
        """(1 + s) R, so that X' = T + matrix @ X."""
        rx, ry, rz = (-r for r in self.rotation) if self.frame else self.rotation
        return (1 + self.scale_ppm * 1e-6) * np.array(
            [[1.0, -rz, ry], [rz, 1.0, -rx], [-ry, rx, 1.0]])


_ARCSEC = math.pi / 648000          # EPSG unit 9104
_MICRORADIAN = 1e-6                 # EPSG unit 9109

#: Datum label -> the EPSG transformation to WGS 84 applied to it, with the
#: parameters, method and accuracy EPSG publishes (read from PROJ 9.8.1's
#: copy of the EPSG dataset with ``projinfo -k operation EPSG:<code>``).
#: Where EPSG has several, the one for the datum's home country is used;
#: the area says where its accuracy holds. Grids (OSTN15, NADCON, NTv2,
#: RDNAPTRANS) are more accurate still and are not read. ETRS89, NAD83,
#: GDA94 and the other GRS 1980 frames are within a metre or two of
#: WGS 84 and EPSG's transformations for them are zero (EPSG:1149, 1188,
#: 1150): they are read as WGS 84, unchanged.
DATUM_TRANSFORMATIONS = {
    # OSGB36 to WGS 84 (6), position vector, 2 m.
    "OSGB 1936": DatumTransformation(
        "EPSG:1314", "Airy 1830", (446.448, -125.157, 542.06),
        tuple(r * _ARCSEC for r in (0.15, 0.247, 0.842)), -20.489, False, 2.0,
        "Great Britain"),
    # BD72 to WGS 84 (3), coordinate frame, 1 m.
    "BD72": DatumTransformation(
        "EPSG:15929", "International 1924", (-106.8686, 52.2978, -103.7239),
        tuple(r * _ARCSEC for r in (-0.3366, 0.457, -1.8422)), -1.2747, True, 1.0,
        "Belgium"),
    # NTF to WGS 84 (1), geocentric translations, 2 m.
    "NTF": DatumTransformation(
        "EPSG:1193", "Clarke 1880 (IGN)", (-168.0, -60.0, 320.0), accuracy_m=2.0,
        area="mainland France and Corsica"),
    # CH1903 to WGS 84 (2), geocentric translations, 1.5 m. EPSG marks the
    # older seven-parameter CH1903 to WGS 84 (1) (EPSG:1753) as replaced by it.
    "CH1903": DatumTransformation(
        "EPSG:1766", "Bessel 1841", (674.374, 15.056, 405.346), accuracy_m=1.5,
        area="Switzerland and Liechtenstein"),
    # CH1903+ to WGS 84 (1), geocentric translations, 1 m.
    "CH1903+": DatumTransformation(
        "EPSG:1676", "Bessel 1841", (674.374, 15.056, 405.346), accuracy_m=1.0,
        area="Switzerland and Liechtenstein"),
    # Amersfoort to WGS 84 (4), coordinate frame in microradians, 1 m.
    "Amersfoort": DatumTransformation(
        "EPSG:4833", "Bessel 1841", (565.4171, 50.3319, 465.5524),
        tuple(r * _MICRORADIAN for r in (1.9342, -1.6677, 9.1019)), 4.0725, True, 1.0,
        "the Netherlands"),
    # ED50 to WGS 84 (1), the western European mean, 10 m.
    "ED50": DatumTransformation(
        "EPSG:1133", "International 1924", (-87.0, -98.0, -121.0), accuracy_m=10.0,
        area="western Europe"),
    # NAD27 to WGS 84 (4), the mean for the contiguous United States, 10 m.
    # Canada, Alaska, Mexico and the Caribbean have their own (and NADCON
    # grids do better); there this mean can be tens of metres out.
    "NAD27": DatumTransformation(
        "EPSG:1173", "Clarke 1866", (-8.0, 160.0, 176.0), accuracy_m=10.0,
        area="the contiguous United States"),
    # Tokyo to WGS 84 (108), Japan, 9 m.
    "Tokyo": DatumTransformation(
        "EPSG:15484", "Bessel 1841", (-146.414, 507.337, 680.507), accuracy_m=9.0,
        area="Japan"),
    # Pulkovo 1942 to WGS 84 (16), coordinate frame, 4.5 m across the former
    # Soviet Union (Russia alone has a 3 m one, EPSG:5044).
    "Pulkovo 1942": DatumTransformation(
        "EPSG:15865", "Krassowsky 1940", (25.0, -141.0, -78.5),
        tuple(r * _ARCSEC for r in (0.0, -0.35, -0.736)), 0.0, True, 4.5,
        "the former Soviet Union"),
    # AGD66 to WGS 84 (16), geocentric translations, 5 m (it supersedes
    # AGD66 to WGS 84 (1), EPSG:1108, through AGD66 to GDA94 (1)).
    "AGD66": DatumTransformation(
        "EPSG:15788", "Australian National Spheroid", (-127.8, -52.3, 152.9),
        accuracy_m=5.0, area="Australia"),
    # AGD84 to WGS 84 (7), coordinate frame, 3 m.
    "AGD84": DatumTransformation(
        "EPSG:1669", "Australian National Spheroid", (-117.763, -51.51, 139.061),
        tuple(r * _ARCSEC for r in (-0.292, -0.443, -0.277)), -0.191, True, 3.0,
        "Queensland, South Australia and Western Australia"),
    # NZGD49 to WGS 84 (2), coordinate frame, 4 m.
    "NZGD49": DatumTransformation(
        "EPSG:1564", "International 1924", (59.47, -5.04, 187.44),
        tuple(r * _ARCSEC for r in (-0.47, 0.1, -1.024)), -4.5993, True, 4.0,
        "New Zealand"),
}


def _geocentric(lon, lat, a: float, f: float):
    """Earth-centred X, Y, Z in metres of points at height zero."""
    lam, phi = np.radians(lon), np.radians(lat)
    e2 = f * (2 - f)
    sine = np.sin(phi)
    n = a / np.sqrt(1 - e2 * sine**2)
    return n * np.cos(phi) * np.cos(lam), n * np.cos(phi) * np.sin(lam), n * (1 - e2) * sine


def _geodetic(x, y, z, a: float, f: float):
    """Longitude and latitude in degrees of Earth-centred points.

    Bowring's start, then fixed-point steps on the latitude; for points
    within kilometres of the ellipsoid each step gains more than seven
    digits, so three leave nothing at the nanometre.
    """
    e2 = f * (2 - f)
    b = a * (1 - f)
    p = np.hypot(x, y)
    theta = np.arctan2(z * a, p * b)
    phi = np.arctan2(z + e2 / (1 - e2) * b * np.sin(theta)**3, p - e2 * a * np.cos(theta)**3)
    for _ in range(3):
        sine = np.sin(phi)
        phi = np.arctan2(z + e2 * a / np.sqrt(1 - e2 * sine**2) * sine, p)
    return np.degrees(np.arctan2(y, x)), np.degrees(phi)


def _shift_datum(lon, lat, transformation: DatumTransformation, a: float, f: float,
                 inverse: bool = False):
    """Longitude/latitude moved from a datum to WGS 84, or back.

    Forward is EPSG's direction, datum to WGS 84, with the height on the
    datum taken as zero and the height on WGS 84 dropped, as PROJ does for
    two-dimensional coordinates. Inverse is the exact inverse of that
    forward map: the inverted Helmert gives a start a millimetre or so out
    (the dropped height), and two corrections through the forward map
    close it, so a raster resampled through it lands where its outline
    does. Longitudes keep their branch: a point at 181 degrees stays near 181.
    """
    lon = np.asarray(lon, dtype=np.float64)
    lat = np.asarray(lat, dtype=np.float64)

    def move(lon, lat, matrix, shift, source, target):
        x, y, z = _geocentric(lon, lat, *source)
        moved = [shift[i] + matrix[i, 0] * x + matrix[i, 1] * y + matrix[i, 2] * z
                 for i in range(3)]
        out_lon, out_lat = _geodetic(*moved, *target)
        return lon + (out_lon - lon + 180.0) % 360.0 - 180.0, out_lat

    matrix = transformation.matrix()
    shift = np.asarray(transformation.translation)
    if not inverse:
        return move(lon, lat, matrix, shift, (a, f), (WGS84_A, WGS84_F))
    back = np.linalg.inv(matrix)
    out_lon, out_lat = move(lon, lat, back, -back @ shift, (WGS84_A, WGS84_F), (a, f))
    for _ in range(2):
        there_lon, there_lat = move(out_lon, out_lat, matrix, shift, (a, f), (WGS84_A, WGS84_F))
        out_lon, out_lat = out_lon + (lon - there_lon), out_lat + (lat - there_lat)
    return out_lon, out_lat


def datum_transformation(datum: str, a: float, f: float) -> Optional[DatumTransformation]:
    """The transformation applied to a datum on these axes, or None.

    The ellipsoid must be the datum's own: a file that names OSGB 1936 on
    some other ellipsoid is not one the published parameters were fitted
    to, and is read unshifted, with the note saying so.
    """
    found = DATUM_TRANSFORMATIONS.get(datum)
    if found is None:
        return None
    major, flattening = ELLIPSOIDS[found.ellipsoid]
    if abs(a - major) > 0.1 or not f or abs(1 / f - 1 / flattening) > 1e-3:
        return None
    return found


def _squash(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _datum(*names: str):
    """(label, ellipsoid, shift) for the first name that is a known datum."""
    for name in names:
        squashed = _squash(name)
        if not squashed:
            continue
        if re.search(r"ch\s*_?1903\s*(\+|plus)", str(name).lower()):
            # CH1903+ (LV95) has its own transformation; squashing drops the "+".
            return "CH1903+", "Bessel 1841", "large"
        if squashed in ("ntf", "dntf", "gcsntf"):
            # EPSG's own name for NTF (4275); too short a word to look for inside others.
            return "NTF", "Clarke 1880 (IGN)", "large"
        for words, label, ellipsoid, shift in DATUMS:
            if any(word in squashed for word in words):
                return label, ellipsoid, shift
    return None


def _pretty(name: str) -> str:
    """ESRI writes names with underscores; people read them with spaces."""
    text = str(name or "").strip()
    if text.startswith(("D_", "GCS_")):
        text = text.split("_", 1)[1]
    return re.sub(r"\s+", " ", text.replace("_", " ")).strip()[:120]


# ---------------------------------------------------------------------------
# The coordinate system
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CRS:
    """One supported coordinate system, with its own forward and inverse."""

    name: str
    kind: str = GEOGRAPHIC
    code: str = ""
    datum: str = "WGS 84"
    datum_shift: Optional[str] = None     # None (WGS 84), "small", "large", "unknown"
    a: float = WGS84_A
    f: float = WGS84_F
    lon0: float = 0.0                     # degrees
    lat0: float = 0.0                     # degrees
    k0: float = 1.0
    false_easting: float = 0.0            # metres
    false_northing: float = 0.0           # metres
    unit: float = 1.0                     # metres per coordinate unit
    unit_name: str = "metre"
    lat1: float = 0.0
    lat2: float = 0.0
    lat_ts: Optional[float] = None        # polar variant B true-scale latitude
    polar_false_origin: bool = False     # variant C offsets are at lat_ts, not the pole
    azimuth: float = 0.0                  # Hotine: central line's azimuth at the centre
    grid_angle: float = 0.0               # Hotine: rectified-to-skew grid angle

    @property
    def geographic(self) -> bool:
        return self.kind == GEOGRAPHIC

    @property
    def label(self) -> str:
        if self.code and self.code not in self.name:
            return f"{self.name} ({self.code})"
        return self.name

    @property
    def transformation(self) -> Optional[DatumTransformation]:
        """The datum shift to WGS 84 that to_lonlat applies, or None."""
        if self.datum_shift not in ("large", "unknown"):
            return None
        return datum_transformation(self.datum, self.a, self.f)

    @property
    def reprojects(self) -> bool:
        """Whether coordinates in this system change on their way to WGS 84
        longitude/latitude: projected, or shifted off another datum."""
        return not self.geographic or self.transformation is not None

    @property
    def datum_note(self) -> str:
        """What happened to this datum on the way to WGS 84, or ''."""
        if self.datum_shift is None:
            return ""
        shift = self.transformation
        if shift is not None:
            return (f"Datum shift applied: {self.datum} → WGS 84 ({shift.code}, about "
                    f"{shift.accuracy_m:g} m accuracy in {shift.area}).")
        if self.datum_shift == "small":
            return (f"Its datum, {self.datum}, is read as WGS 84; the two differ "
                    "by about a metre or two, which is not applied.")
        if self.datum_shift == "large":
            reach = DATUM_REACH.get(self.datum, "can reach a few hundred metres")
            return (f"Its datum, {self.datum}, is read as WGS 84; the shift "
                    f"between them, which {reach}, is not applied.")
        return (f"Its datum, {self.datum}, is not WGS 84; its coordinates are "
                "used as they are, with no shift applied.")

    def summary(self) -> Dict[str, Any]:
        """JSON-safe, for an import's meta and its review."""
        out = {"name": self.name, "code": self.code, "label": self.label,
               "kind": self.kind, "datum": self.datum,
               "units": "degrees" if self.geographic else self.unit_name,
               "reprojected": not self.geographic, "note": self.datum_note}
        shift = self.transformation
        if shift is not None:
            out["shift"] = {"code": shift.code, "accuracy_m": shift.accuracy_m,
                            "area": shift.area}
        return out

    # -- projection --------------------------------------------------------

    def to_lonlat(self, x, y, wrap: bool = True,
                  datum: bool = True) -> Tuple[np.ndarray, np.ndarray]:
        """Longitude and latitude in degrees for this system's coordinates.

        ``wrap`` folds longitudes into [-180, 180); a raster that crosses the
        antimeridian is resampled unwrapped, around its own central meridian.
        On a datum with a known transformation the result is moved onto
        WGS 84 (DATUM_TRANSFORMATIONS) after the inverse projection;
        ``datum=False`` leaves it on the datum's own longitude/latitude, the
        projection alone.
        """
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        shift = self.transformation if datum else None
        if self.kind == GEOGRAPHIC:
            if shift is None:
                return x, y
            # Numbers that cannot be degrees are handed back as they are, for
            # the caller's own refusal to name them (not_degrees).
            degrees = (np.abs(x) <= 540.0) & (np.abs(y) <= 90.0)
            lon, lat = _shift_datum(np.where(degrees, x, 0.0), np.where(degrees, y, 0.0),
                                    shift, self.a, self.f)
            return np.where(degrees, lon, x), np.where(degrees, lat, y)
        east = x * self.unit - self.false_easting
        north = y * self.unit - self.false_northing
        if self.kind == WEB_MERCATOR:
            lon = self.lon0 + np.degrees(east / self.a)
            lat = np.degrees(np.arctan(np.sinh(north / self.a)))
        elif self.kind == MERCATOR:
            lon = self.lon0 + np.degrees(east / (self.a * self.k0))
            lat = np.degrees(_inverse_isometric(north / (self.a * self.k0), self.f))
        elif self.kind == LAMBERT_CONFORMAL_CONIC:
            n, F, rho0 = _lcc(self)
            dy = rho0 - north
            rho = np.copysign(np.hypot(east, dy), n)
            theta = np.arctan2(east * np.sign(n), dy * np.sign(n))
            with np.errstate(divide="ignore", invalid="ignore"):
                psi = -np.log(rho / (self.a * F)) / n
            lon = self.lon0 + np.degrees(theta / n)
            lat = np.degrees(_inverse_isometric(psi, self.f))
        elif self.kind == POLAR_STEREOGRAPHIC:
            hemisphere, factor = _polar(self)
            if self.polar_false_origin:
                north = y * self.unit - (self.false_northing + _polar_northing_shift(self))
            rho = np.hypot(east, north)
            with np.errstate(divide="ignore", invalid="ignore"):
                psi = -np.log(rho / factor)
            lat = hemisphere * np.degrees(_inverse_isometric(psi, self.f))
            lon = self.lon0 + np.degrees(np.arctan2(east, -hemisphere * north))
            lon = np.where(rho == 0, self.lon0, lon)
            if self.polar_false_origin:
                lon = np.where(lat == self.lat0, self.lon0, lon)
        elif self.kind == ALBERS_EQUAL_AREA:
            n, C, rho0 = _albers(self)
            dy = rho0 - north
            rho = np.copysign(np.hypot(east, dy), n)
            q = (C - (rho * n / self.a)**2) / n
            lat = np.degrees(_inverse_authalic(q, self.f))
            lon = self.lon0 + np.degrees(np.arctan2(east * np.sign(n), dy * np.sign(n)) / n)
        elif self.kind == OBLIQUE_STEREOGRAPHIC:
            n, log_c, chi0, radius = _oblique(self)
            rho = np.hypot(east, north)
            angle = 2 * np.arctan2(rho, 2 * radius * self.k0)
            sine, cosine = np.sin(angle), np.cos(angle)
            ratio = np.divide(north, rho, out=np.zeros_like(rho), where=rho != 0)
            chi = np.arcsin(np.clip(cosine * math.sin(chi0) + ratio * sine * math.cos(chi0), -1, 1))
            delta = np.arctan2(east * sine, rho * math.cos(chi0) * cosine - north * math.sin(chi0) * sine)
            with np.errstate(divide="ignore", invalid="ignore"):
                psi = (np.arctanh(np.sin(chi)) - log_c) / n
            lon = self.lon0 + np.degrees(delta / n)
            lat = np.degrees(_inverse_oblique_isometric(psi, self.f))
            lon, lat = np.where(rho == 0, self.lon0, lon), np.where(rho == 0, self.lat0, lat)
            valid = (np.isfinite(x) & np.isfinite(y) & np.isfinite(rho) & (np.abs(lat) < 90) &
                     (np.abs(delta) < math.pi) & (1 + cosine > 1e-14))
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        elif self.kind == LAMBERT_AZIMUTHAL_EQUAL_AREA:
            qp, radius, sin0, cos0, D = _laea(self)
            # The authalic sphere's plane (GN7-2 3.3.6.1), then the point as a
            # vector on that sphere, so latitudes near either pole stay exact.
            east, north = east / D, north * D
            rho = np.hypot(east, north)
            valid = np.isfinite(rho) & (rho <= 2 * radius * (1 + 1e-15))
            east, north, rho = (np.where(valid, value, 0.0) for value in (east, north, rho))
            angle = 2 * np.arcsin(np.clip(rho / (2 * radius), 0, 1))
            k = np.divide(np.sin(angle), rho, out=np.full_like(rho, 1 / radius), where=rho != 0)
            up = sin0 * np.cos(angle) + cos0 * k * north
            across = k * east
            along = cos0 * np.cos(angle) - sin0 * k * north
            level = np.hypot(across, along)
            colatitude = np.arctan2(level, np.abs(up))
            lat = np.degrees(np.copysign(math.pi / 2 - _laea_colatitude(
                2 * qp * np.sin(colatitude / 2)**2, qp, self.f), up))
            lon = np.where(rho == 0, self.lon0, self.lon0 + np.degrees(np.arctan2(across, along)))
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        elif self.kind == OBLIQUE_MERCATOR:
            h = _hotine(self)
            # IOGP GN7-2 3.2.4.1 (variant B) inverse, as PROJ's omerc writes it.
            v = east * h.cos_grid - north * h.sin_grid
            u = north * h.cos_grid + east * h.sin_grid + h.u0
            with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
                q = np.exp(-h.B * v / h.A)
                s, t = (q - 1 / q) / 2, (q + 1 / q) / 2
                sine = np.sin(h.B * u / h.A)
                U = (sine * h.cos_gamma0 + s * h.sin_gamma0) / t
                psi = (np.arctanh(U) - math.log(h.H)) / h.B
                lat = np.degrees(_inverse_isometric(psi, self.f))
                lon = h.lon0 - np.degrees(np.arctan2(s * h.cos_gamma0 - sine * h.sin_gamma0,
                                                     np.cos(h.B * u / h.A)) / h.B)
            valid = (np.isfinite(x) & np.isfinite(y) & np.isfinite(U) & (np.abs(U) < 1 - 1e-15)
                     & np.isfinite(lat) & (np.abs(lat) < 90))
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        elif self.kind == EQUIDISTANT_CYLINDRICAL:
            tm, radius, origin, pole = _eqc(self)
            north = north + origin
            # A sheet's edge on the pole, written to fewer digits, is still the pole.
            valid = np.isfinite(east) & np.isfinite(north) & (np.abs(north) <= pole * (1 + 1e-9))
            north = np.clip(np.where(valid, north, 0.0), -pole, pole)
            lat = np.degrees(tm.inverse(np.zeros_like(north), north)[1])
            lat = np.where(np.abs(north) == pole, np.copysign(90.0, north), lat)
            lon = self.lon0 + np.degrees(east / radius)
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        elif self.kind == ROBINSON:
            height = np.abs(north) / (_ROBINSON_FYC * self.a)
            valid = np.isfinite(east) & np.isfinite(height) & (height <= 1 + 1e-12)
            phi, length = _robinson_inverse(np.clip(np.where(valid, height, 0.0), 0.0, 1.0))
            offset = np.degrees(east / (_ROBINSON_FXC * self.a * length))
            # Beyond the outline: the sheet's corners are off the globe.
            valid &= np.abs(offset) <= 180.0 * (1 + 1e-12)
            lon = self.lon0 + np.clip(offset, -180.0, 180.0)
            lat = np.copysign(phi, north)
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        else:
            tm = _tm(self.a, self.f)
            lam, phi = tm.inverse(east / self.k0,
                                  north / self.k0 + tm.arc(math.radians(self.lat0)))
            lon = self.lon0 + np.degrees(lam)
            lat = np.degrees(phi)
        if self.kind in (MERCATOR, LAMBERT_CONFORMAL_CONIC):
            valid = np.isfinite(x) & np.isfinite(y) & (np.abs(lat) < 90)
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        if self.kind in (POLAR_STEREOGRAPHIC, ALBERS_EQUAL_AREA):
            valid = np.isfinite(x) & np.isfinite(y) & np.isfinite(lat)
            lon, lat = np.where(valid, lon, np.nan), np.where(valid, lat, np.nan)
        if shift is not None:
            lon, lat = _shift_datum(lon, lat, shift, self.a, self.f)
        if wrap:
            lon = (lon + 180.0) % 360.0 - 180.0
        return lon, lat

    def from_lonlat(self, lon, lat, datum: bool = True) -> Tuple[np.ndarray, np.ndarray]:
        """This system's coordinates for longitude and latitude in degrees.

        WGS 84 longitude/latitude, the inverse of to_lonlat; with
        ``datum=False``, the datum's own (the projection alone).
        """
        lon = np.asarray(lon, dtype=np.float64)
        lat = np.asarray(lat, dtype=np.float64)
        shift = self.transformation if datum else None
        if shift is not None:
            # WGS 84 back onto the datum first, the inverse of to_lonlat.
            lon, lat = _shift_datum(lon, lat, shift, self.a, self.f, inverse=True)
        if self.kind == GEOGRAPHIC:
            return lon, lat
        offset = lon - self.lon0
        offset = np.where(offset > 180.0, offset - 360.0,
                          np.where(offset < -180.0, offset + 360.0, offset))
        lam = np.radians(offset)
        phi = np.radians(np.clip(lat, -89.999999, 89.999999))
        if self.kind == WEB_MERCATOR:
            east = self.a * lam
            north = self.a * np.arcsinh(np.tan(phi))
        elif self.kind in (MERCATOR, LAMBERT_CONFORMAL_CONIC):
            # These added projections refuse poles/nonfinite positions rather
            # than silently clipping them as the legacy projections do.
            phi = np.radians(lat)
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) < 90)
            lam = np.where(valid, lam, 0.0)
            psi = _isometric(np.where(valid, phi, 0.0), self.f)
            if self.kind == MERCATOR:
                east = self.a * self.k0 * lam
                north = self.a * self.k0 * psi
            else:
                n, F, rho0 = _lcc(self)
                rho = self.a * F * np.exp(-n * psi)
                east = rho * np.sin(n * lam)
                north = rho0 - rho * np.cos(n * lam)
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        elif self.kind in (POLAR_STEREOGRAPHIC, ALBERS_EQUAL_AREA):
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) <= 90)
            phi = np.radians(np.where(valid, lat, 0.0))
            lam = np.where(valid, lam, 0.0)
            if self.kind == POLAR_STEREOGRAPHIC:
                hemisphere, factor = _polar(self)
                valid &= lat * hemisphere > -90  # antipode has infinite radius
                psi = _isometric(np.where(valid, hemisphere * phi, 0.0), self.f)
                rho = np.where(lat * hemisphere == 90, 0.0, factor * np.exp(-psi))
                east = rho * np.sin(lam)
                north = -hemisphere * rho * np.cos(lam)
                north = north + _polar_northing_shift(self)
            else:
                n, C, rho0 = _albers(self)
                radicand = C - n * _authalic(phi, self.f)
                valid &= radicand >= -1e-14
                rho = self.a * np.sqrt(np.maximum(radicand, 0.0)) / n
                east = rho * np.sin(n * lam)
                north = rho0 - rho * np.cos(n * lam)
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        elif self.kind == OBLIQUE_STEREOGRAPHIC:
            n, log_c, chi0, radius = _oblique(self)
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) < 90) & (np.abs(n * lam) < math.pi)
            phi = np.radians(np.where(valid, lat, 0.0))
            delta = np.where(valid, n * lam, 0.0)
            chi = np.arcsin(np.tanh(n * _isometric(phi, self.f) + log_c))
            denominator = 1 + math.sin(chi0) * np.sin(chi) + math.cos(chi0) * np.cos(chi) * np.cos(delta)
            valid &= denominator > 1e-14
            scale = 2 * radius * self.k0 / np.where(valid, denominator, 1.0)
            east = scale * np.cos(chi) * np.sin(delta)
            north = scale * (math.cos(chi0) * np.sin(chi) - math.sin(chi0) * np.cos(chi) * np.cos(delta))
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        elif self.kind == LAMBERT_AZIMUTHAL_EQUAL_AREA:
            qp, radius, sin0, cos0, D = _laea(self)
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) <= 90)
            lam = np.where(valid, lam, 0.0)
            phi = np.radians(np.where(valid, lat, 0.0))
            # sin and cos of the authalic latitude, from its distance to the
            # pole so neither loses digits there (GN7-2 3.3.6.1).
            deficit = _laea_deficit(np.abs(phi), self.f)
            sine = np.copysign(1 - deficit / qp, phi)
            cosine = np.sqrt(np.maximum(deficit * (2 * qp - deficit), 0.0)) / qp
            denominator = 1 + sin0 * sine + cos0 * cosine * np.cos(lam)
            valid &= denominator > 1e-14            # the antipode is a circle, not a point
            scale = radius * np.sqrt(2 / np.where(valid, denominator, 1.0))
            east = scale * D * cosine * np.sin(lam)
            north = scale / D * (cos0 * sine - sin0 * cosine * np.cos(lam))
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        elif self.kind == OBLIQUE_MERCATOR:
            h = _hotine(self)
            offset = np.radians(lon) - math.radians(h.lon0)
            offset = (offset + math.pi) % (2 * math.pi) - math.pi
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) < 90)
            phi = np.radians(np.where(valid, lat, 0.0))
            offset = np.where(valid, offset, 0.0)
            q = h.H * np.exp(h.B * _isometric(phi, self.f))
            s, t = (q - 1 / q) / 2, (q + 1 / q) / 2
            sine = np.sin(h.B * offset)
            U = (s * h.sin_gamma0 - sine * h.cos_gamma0) / t
            valid &= np.abs(U) < 1 - 1e-15          # 90 degrees from the central line
            v = -h.A / h.B * np.arctanh(np.where(valid, U, 0.0))
            u = h.A / h.B * np.arctan2(s * h.cos_gamma0 + sine * h.sin_gamma0,
                                       np.cos(h.B * offset)) - h.u0
            east = v * h.cos_grid + u * h.sin_grid
            north = u * h.cos_grid - v * h.sin_grid
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        elif self.kind == EQUIDISTANT_CYLINDRICAL:
            tm, radius, origin, _pole = _eqc(self)
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) <= 90)
            phi = np.radians(np.where(valid, lat, 0.0))
            east = radius * np.where(valid, lam, 0.0)
            north = tm.forward(np.zeros_like(phi), phi)[1] - origin
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        elif self.kind == ROBINSON:
            valid = np.isfinite(lon) & np.isfinite(lat) & (np.abs(lat) <= 90)
            length, height = _robinson_forward(np.abs(np.where(valid, lat, 0.0)))
            east = _ROBINSON_FXC * self.a * length * np.where(valid, lam, 0.0)
            north = np.copysign(_ROBINSON_FYC * self.a * height, np.where(valid, lat, 0.0))
            east, north = np.where(valid, east, np.nan), np.where(valid, north, np.nan)
        else:
            tm = _tm(self.a, self.f)
            east, north = tm.forward(lam, phi)
            east = east * self.k0
            north = (north - tm.arc(math.radians(self.lat0))) * self.k0
        return ((east + self.false_easting) / self.unit,
                (north + self.false_northing) / self.unit)


def _isometric(phi, f):
    """Ellipsoidal isometric latitude (PROJ Mercator mathematical definition)."""
    e = math.sqrt(f * (2 - f))
    return np.arcsinh(np.tan(phi)) - e * np.arctanh(e * np.sin(phi))


def _oblique(crs):
    """EPSG9809 double stereographic: ellipsoid -> conformal sphere -> plane.

    IOGP GN7-2 (Dec 2024), section 3.6.1.1, pp79-81. The spherical
    longitude branch is bounded to (-pi, pi); poles and antipode are refused.
    This is not the different nonpolar EPSG stereographic variant A math.
    """
    _check_added_projection(crs)
    if not math.isfinite(crs.lat0) or abs(crs.lat0) >= 90 or not math.isfinite(crs.k0) or crs.k0 <= 0:
        raise CRSError(crs.label, "has invalid oblique stereographic origin or scale")
    phi0 = math.radians(crs.lat0)
    e2 = crs.f * (2 - crs.f)
    if e2 >= 1:
        raise CRSError(crs.label, "has a degenerate oblique stereographic ellipsoid")
    n = math.sqrt(1 + e2 * math.cos(phi0)**4 / (1 - e2))
    chi0 = math.asin(math.sin(phi0) / n)
    log_c = math.atanh(math.sin(chi0)) - n * float(_isometric(phi0, crs.f))
    radius = crs.a * math.sqrt(1 - e2) / (1 - e2 * math.sin(phi0)**2)
    return n, log_c, chi0, radius


def _inverse_isometric(psi, f):
    e = math.sqrt(f * (2 - f))
    # Fixed point inversion of t(phi), avoiding sinh overflow near the poles.
    with np.errstate(over="ignore", invalid="ignore"):
        phi = 2 * np.arctan(np.exp(psi)) - math.pi / 2
        for _ in range(12):
            phi = 2 * np.arctan(np.exp(psi + e * np.arctanh(e * np.sin(phi)))) - math.pi / 2
    return phi


def _inverse_oblique_isometric(psi, f):
    """Bounded safeguarded Newton inverse for explicit oblique ellipsoids.

    Unlike the legacy fixed-point inverse, this path checks convergence even
    for highly flattened declared ellipsoids. An unresolved inverse is NaN.
    The derivative follows directly from the ellipsoidal isometric latitude.
    """
    psi = np.asarray(psi, dtype=np.float64)
    phi = _inverse_isometric(psi, f)
    valid = np.isfinite(psi) & np.isfinite(phi) & (np.abs(phi) < math.pi / 2)
    lower, upper = np.full_like(phi, -math.pi / 2), np.full_like(phi, math.pi / 2)
    target = np.where(valid, psi, 0.0)
    phi = np.where(valid, phi, 0.0)
    tolerance = 1e-14 * np.maximum(1.0, np.abs(target))
    e2 = f * (2 - f)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        for _ in range(64):
            residual = _isometric(phi, f) - target
            derivative = (1 - e2) / (np.cos(phi) * (1 - e2 * np.sin(phi)**2))
            converged = valid & (np.abs(residual) <= tolerance) & (np.abs(residual / derivative) <= 1e-13)
            if np.all(converged | ~valid):
                break
            lower = np.where(residual < 0, phi, lower)
            upper = np.where(residual > 0, phi, upper)
            candidate = phi - residual / derivative
            inside = np.isfinite(candidate) & (candidate > lower) & (candidate < upper)
            candidate = np.where(inside, candidate, lower + (upper - lower) / 2)
            phi = np.where(converged | ~valid, phi, candidate)
        residual = _isometric(phi, f) - target
        derivative = (1 - e2) / (np.cos(phi) * (1 - e2 * np.sin(phi)**2))
        converged = valid & (np.abs(residual) <= tolerance) & (np.abs(residual / derivative) <= 1e-13)
    return np.where(converged, phi, np.nan)


def _lcc(crs):
    """EPSG Lambert Conic Conformal 2SP (9802), including equal parallels.

    1SP (9801) is the equal-parallel cone through its origin with a scale
    factor k0 on that parallel (GN7-2 3.2.1.1): the radii are k0 times 2SP's.
    The false origin may be the cone's apex, the pole its parallels lie
    towards, as in Belgian Lambert 72 (EPSG:31370): its radius is then zero.
    """
    p1, p2, p0 = np.radians([crs.lat1, crs.lat2, crs.lat0])
    apex = math.isfinite(crs.lat0) and abs(crs.lat0) == 90
    if not all(np.isfinite([p1, p2, p0])) or max(abs(p1), abs(p2)) >= math.pi / 2 \
            or (abs(p0) >= math.pi / 2 and not apex):
        raise CRSError(crs.label, "has invalid Lambert latitudes")
    if not math.isfinite(crs.k0) or crs.k0 <= 0:
        raise CRSError(crs.label, "has an invalid Lambert scale factor")
    e2 = crs.f * (2 - crs.f)
    m1 = math.cos(p1) / math.sqrt(1 - e2 * math.sin(p1)**2)
    m2 = math.cos(p2) / math.sqrt(1 - e2 * math.sin(p2)**2)
    psi1, psi2 = float(_isometric(p1, crs.f)), float(_isometric(p2, crs.f))
    n = math.sin(p1) if abs(p1 - p2) < 1e-12 else math.log(m1 / m2) / (psi2 - psi1)
    if abs(n) < 1e-12:
        raise CRSError(crs.label, "has opposite or equatorial Lambert parallels")
    F = m1 * math.exp(n * psi1) / n * crs.k0
    if apex:
        if math.copysign(1.0, crs.lat0) != math.copysign(1.0, n):
            raise CRSError(crs.label, "has a Lambert origin at the pole its cone opens towards")
        return n, F, 0.0
    return n, F, crs.a * F * math.exp(-n * float(_isometric(p0, crs.f)))


def _polar(crs):
    """Polar stereographic A/B/C radius coefficient (EPSG 9810/9829/9830)."""
    _check_added_projection(crs)
    if not math.isfinite(crs.lat0) or abs(crs.lat0) != 90:
        raise CRSError(crs.label, "has a non-polar stereographic origin")
    hemisphere = math.copysign(1.0, crs.lat0)
    if not math.isfinite(crs.k0) or crs.k0 <= 0:
        raise CRSError(crs.label, "has an invalid polar scale factor")
    if crs.polar_false_origin and crs.lat_ts is None:
        raise CRSError(crs.label, "does not say its polar false-origin standard parallel")
    e = math.sqrt(crs.f * (2 - crs.f))
    if crs.lat_ts is None:
        factor = 2 * crs.a * crs.k0 / math.sqrt((1 + e)**(1 + e) * (1 - e)**(1 - e))
    else:
        if not math.isfinite(crs.lat_ts) or not 0 < hemisphere * crs.lat_ts < 90:
            raise CRSError(crs.label, "has an invalid polar standard parallel")
        if crs.k0 != 1:
            raise CRSError(crs.label, "combines polar standard-parallel and scale parameters")
        phi = math.radians(abs(crs.lat_ts))
        m = math.cos(phi) / math.sqrt(1 - e * e * math.sin(phi)**2)
        factor = crs.a * m * math.exp(float(_isometric(phi, crs.f)))
    return hemisphere, factor


def _polar_northing_shift(crs):
    """EPSG 9830: false-origin northing differs from pole northing by ±a*mF.

    IOGP GN7-2 (Dec 2024), §3.6.1.2, pp86-87. This is only an offset;
    the validated scale/latitude mathematics is shared with variant B.
    """
    if not crs.polar_false_origin:
        return 0.0
    phi = math.radians(crs.lat_ts)
    e2 = crs.f * (2 - crs.f)
    rho_false = crs.a * math.cos(phi) / math.sqrt(1 - e2 * math.sin(phi)**2)
    return math.copysign(rho_false, crs.lat0)


def _authalic(phi, f):
    """Ellipsoidal equal-area q(phi), with its exact spherical limit."""
    e2 = f * (2 - f)
    sine = np.sin(phi)
    if e2 == 0:
        return 2 * sine
    e = math.sqrt(e2)
    return (1 - e2) * (sine / (1 - e2 * sine**2) + np.arctanh(e * sine) / e)


def _inverse_authalic(q, f):
    qp = float(_authalic(math.pi / 2, f))
    valid = np.isfinite(q) & (np.abs(q) <= qp + 1e-12)
    target = np.clip(np.where(valid, q, 0.0), -qp, qp)
    pole = np.abs(target) >= qp - 1e-12
    phi = np.arcsin(np.clip(target / qp, -1, 1))
    e2 = f * (2 - f)
    for _ in range(12):
        derivative = 2 * (1 - e2) * np.cos(phi) / (1 - e2 * np.sin(phi)**2)**2
        step = (_authalic(phi, f) - target) / np.where(pole, 1.0, derivative)
        phi = np.where(pole, np.copysign(math.pi / 2, target), phi - step)
    return np.where(valid, phi, np.nan)


def _albers(crs):
    """Albers Equal Area parameters (EPSG 9822), north or south cones."""
    _check_added_projection(crs)
    p1, p2, p0 = np.radians([crs.lat1, crs.lat2, crs.lat0])
    if not all(np.isfinite([p1, p2, p0])) or max(abs(p1), abs(p2), abs(p0)) > math.pi / 2:
        raise CRSError(crs.label, "has invalid Albers latitudes")
    if abs(p1 + p2) < 1e-12:
        raise CRSError(crs.label, "has opposite or equatorial Albers parallels")
    e2 = crs.f * (2 - crs.f)
    m1 = math.cos(p1) / math.sqrt(1 - e2 * math.sin(p1)**2)
    m2 = math.cos(p2) / math.sqrt(1 - e2 * math.sin(p2)**2)
    q1, q2, q0 = _authalic(np.array([p1, p2, p0]), crs.f)
    n = math.sin(p1) if abs(p1 - p2) < 1e-12 else (m1*m1 - m2*m2) / (q2 - q1)
    C = m1*m1 + n*q1
    return n, C, crs.a * math.sqrt(max(0.0, C - n*q0)) / n


def _laea_deficit(phi, f):
    """q(90) - q(phi) for 0 <= phi <= 90 degrees, without cancellation.

    The authalic q of _authalic, measured down from the pole: 1 - sin(phi)
    is taken as 2 sin^2 of half the colatitude, and the two atanh terms are
    combined into one, so the difference keeps its digits near the pole.
    """
    sine = np.sin(phi)
    below = 2 * np.sin((math.pi / 2 - phi) / 2)**2          # 1 - sin(phi)
    e2 = f * (2 - f)
    if e2 == 0:
        return 2 * below
    e = math.sqrt(e2)
    return (below * (1 + e2 * sine) / (1 - e2 * sine**2)
            + (1 - e2) * np.arctanh(e * below / (1 - e2 * sine)) / e)


def _laea_colatitude(deficit, qp, f):
    """The colatitude whose _laea_deficit is ``deficit``, by Newton's method.

    Solved on sqrt(deficit), which is nearly linear in the colatitude all the
    way to the pole, from the exact spherical answer.
    """
    deficit = np.asarray(deficit, dtype=np.float64)
    target = np.sqrt(np.clip(deficit, 0.0, qp))
    colatitude = 2 * np.arcsin(np.clip(target / math.sqrt(2 * qp), 0.0, 1.0))
    e2 = f * (2 - f)
    with np.errstate(divide="ignore", invalid="ignore"):
        for _ in range(8):
            root = np.sqrt(_laea_deficit(math.pi / 2 - colatitude, f))
            slope = (2 * (1 - e2) * np.sin(colatitude) / (1 - e2 * np.cos(colatitude)**2)**2
                     / (2 * root))
            step = np.where(root > 0, (root - target) / slope, 0.0)
            colatitude = np.clip(colatitude - np.where(np.isfinite(step), step, 0.0),
                                 0.0, math.pi / 2)
    return np.where(target == 0, 0.0, colatitude)


def _laea(crs):
    """Lambert Azimuthal Equal Area (EPSG 9820) on any aspect.

    IOGP GN7-2 (Dec 2024) 3.3.6.1: the ellipsoid is mapped to the authalic
    sphere of radius Rq, and D rescales the plane so the origin keeps true
    scale. On the polar aspect cos(beta0) is 0 and D is 1, which is GN7-2's
    polar form exactly. Returns (qP, Rq, sin beta0, cos beta0, D).
    """
    _check_added_projection(crs)
    if not math.isfinite(crs.lat0) or abs(crs.lat0) > 90:
        raise CRSError(crs.label, "has an invalid Lambert azimuthal origin")
    qp = float(_authalic(math.pi / 2, crs.f))
    radius = crs.a * math.sqrt(qp / 2)
    phi0 = math.radians(crs.lat0)
    deficit = float(_laea_deficit(abs(phi0), crs.f))
    sin0 = math.copysign(1 - deficit / qp, crs.lat0)
    cos0 = math.sqrt(max(deficit * (2 * qp - deficit), 0.0)) / qp
    if cos0 == 0:
        return qp, radius, sin0, 0.0, 1.0
    e2 = crs.f * (2 - crs.f)
    D = crs.a * math.cos(phi0) / math.sqrt(1 - e2 * math.sin(phi0)**2) / (radius * cos0)
    return qp, radius, sin0, cos0, D


def _eqc(crs):
    """Equidistant Cylindrical (EPSG 1028, PROJ eqc) on the ellipsoid.

    IOGP GN7-2 3.2.5: eastings are the standard parallel's radius times the
    longitude; northings the distance along the meridian from the origin's
    latitude, which _KrugerTM's central meridian measures exactly. Returns
    (the meridian helper, the parallel's radius, the origin's and the pole's
    meridian distance).
    """
    _check_added_projection(crs)
    parallel = 0.0 if crs.lat_ts is None else crs.lat_ts
    if not all(math.isfinite(value) and abs(value) < 90 for value in (parallel, crs.lat0)):
        raise CRSError(crs.label, "has an invalid equidistant cylindrical parallel or origin")
    tm = _tm(crs.a, crs.f)
    phi1 = math.radians(parallel)
    radius = crs.a * math.cos(phi1) / math.sqrt(1 - tm.e2 * math.sin(phi1) ** 2)
    return tm, radius, tm.arc(math.radians(crs.lat0)), tm.arc(math.pi / 2)


#: Robinson's table as PROJ's robin evaluates it (src/projections/robin.cpp,
#: MIT): per five degrees of latitude, a cubic in the degrees past the node
#: for the parallel's length (X) and its distance from the equator (Y),
#: stored in single precision there, so cast through float32 here to give
#: PROJ's own numbers. Row 18 is the pole, where only its value is read.
_ROBINSON_X = np.asarray([
    (1, 2.2199e-17, -7.15515e-05, 3.1103e-06), (0.9986, -0.000482243, -2.4897e-05, -1.3309e-06),
    (0.9954, -0.00083103, -4.48605e-05, -9.86701e-07), (0.99, -0.00135364, -5.9661e-05, 3.6777e-06),
    (0.9822, -0.00167442, -4.49547e-06, -5.72411e-06), (0.973, -0.00214868, -9.03571e-05, 1.8736e-08),
    (0.96, -0.00305085, -9.00761e-05, 1.64917e-06), (0.9427, -0.00382792, -6.53386e-05, -2.6154e-06),
    (0.9216, -0.00467746, -0.00010457, 4.81243e-06), (0.8962, -0.00536223, -3.23831e-05, -5.43432e-06),
    (0.8679, -0.00609363, -0.000113898, 3.32484e-06), (0.835, -0.00698325, -6.40253e-05, 9.34959e-07),
    (0.7986, -0.00755338, -5.00009e-05, 9.35324e-07), (0.7597, -0.00798324, -3.5971e-05, -2.27626e-06),
    (0.7186, -0.00851367, -7.01149e-05, -8.6303e-06), (0.6732, -0.00986209, -0.000199569, 1.91974e-05),
    (0.6213, -0.010418, 8.83923e-05, 6.24051e-06), (0.5722, -0.00906601, 0.000182, 6.24051e-06),
    (0.5322, 0, 0, 0),
], dtype=np.float32).astype(np.float64)
_ROBINSON_Y = np.asarray([
    (-5.20417e-18, 0.0124, 1.21431e-18, -8.45284e-11), (0.062, 0.0124, -1.26793e-09, 4.22642e-10),
    (0.124, 0.0124, 5.07171e-09, -1.60604e-09), (0.186, 0.0123999, -1.90189e-08, 6.00152e-09),
    (0.248, 0.0124002, 7.10039e-08, -2.24e-08), (0.31, 0.0123992, -2.64997e-07, 8.35986e-08),
    (0.372, 0.0124029, 9.88983e-07, -3.11994e-07), (0.434, 0.0123893, -3.69093e-06, -4.35621e-07),
    (0.4958, 0.0123198, -1.02252e-05, -3.45523e-07), (0.5571, 0.0121916, -1.54081e-05, -5.82288e-07),
    (0.6176, 0.0119938, -2.41424e-05, -5.25327e-07), (0.6769, 0.011713, -3.20223e-05, -5.16405e-07),
    (0.7346, 0.0113541, -3.97684e-05, -6.09052e-07), (0.7903, 0.0109107, -4.89042e-05, -1.04739e-06),
    (0.8435, 0.0103431, -6.4615e-05, -1.40374e-09), (0.8936, 0.00969686, -6.4636e-05, -8.547e-06),
    (0.9394, 0.00840947, -0.000192841, -4.2106e-06), (0.9761, 0.00616527, -0.000256, -4.2106e-06),
    (1, 0, 0, 0),
], dtype=np.float32).astype(np.float64)
_ROBINSON_FXC, _ROBINSON_FYC = 0.8487, 1.3523


def _robinson_row(table, row, z):
    c = table[row]
    return c[..., 0] + z * (c[..., 1] + z * (c[..., 2] + z * c[..., 3]))


def _robinson_forward(phi_degrees):
    """Robinson's X and Y at |latitude| in degrees (0-90), as PROJ's robin."""
    row = np.clip(np.floor(phi_degrees / 5.0 + 1e-15).astype(np.int64), 0, 18)
    z = phi_degrees - 5.0 * row
    return _robinson_row(_ROBINSON_X, row, z), _robinson_row(_ROBINSON_Y, row, z)


def _robinson_inverse(height):
    """|Latitude| in degrees and X for Robinson's Y (0-1), by Newton's method
    on the cubic of its five-degree interval: the forward's own inverse, to
    within the metre or two by which the single-precision table jumps at a
    node (PROJ's inverse is that far out everywhere)."""
    row = np.clip(np.searchsorted(_ROBINSON_Y[:, 0], height, side="right") - 1, 0, 17)
    low, high = _ROBINSON_Y[row, 0], _ROBINSON_Y[row + 1, 0]
    z = 5.0 * (height - low) / (high - low)
    c = _ROBINSON_Y[row]
    for _ in range(8):
        value = c[..., 0] - height + z * (c[..., 1] + z * (c[..., 2] + z * c[..., 3]))
        slope = c[..., 1] + z * (2 * c[..., 2] + 3 * z * c[..., 3])
        z = z - value / slope
    return 5.0 * row + z, _robinson_row(_ROBINSON_X, row, z)


@dataclass(frozen=True)
class _HotineConstants:
    A: float
    B: float
    H: float
    lon0: float            # degrees: where the central line crosses the aposphere's equator
    u0: float
    sin_gamma0: float
    cos_gamma0: float
    sin_grid: float
    cos_grid: float


def _hotine(crs) -> _HotineConstants:
    """Hotine Oblique Mercator variant B (EPSG 9815), offsets at the centre.

    IOGP GN7-2 (Dec 2024) 3.2.4, in the arrangement of PROJ's omerc. With an
    azimuth of 90 degrees it is the Swiss projection (EPSG:2056, 21781),
    which PROJ writes as somerc; the two agree to the micrometre. The
    centre's latitude is off the poles, and the azimuth within 90 degrees of
    north and not along a meridian, which is where GN7-2's u_c and PROJ's
    agree and the method is defined.
    """
    _check_added_projection(crs)
    if not all(math.isfinite(value) for value in (crs.lat0, crs.k0, crs.azimuth, crs.grid_angle)) \
            or abs(crs.lat0) >= 90 or crs.k0 <= 0:
        raise CRSError(crs.label, "has an invalid oblique Mercator centre or scale")
    alpha = math.radians(crs.azimuth)
    if math.cos(alpha) < -1e-12 or abs(math.sin(alpha)) < 1e-9:
        raise CRSError(crs.label, "has an oblique Mercator azimuth CartoVox does not read")
    phi = math.radians(crs.lat0)
    e2 = crs.f * (2 - crs.f)
    sine, cosine = math.sin(phi), math.cos(phi)
    con = 1 - e2 * sine**2
    B = math.sqrt(1 + e2 * cosine**4 / (1 - e2))
    A = crs.a * B * crs.k0 * math.sqrt(1 - e2) / con
    D = B * math.sqrt(1 - e2) / (cosine * math.sqrt(con))
    root = math.sqrt(max(D * D - 1, 0.0))
    F = D + math.copysign(root, crs.lat0)
    H = F * math.exp(-B * float(_isometric(phi, crs.f)))
    gamma0 = math.asin(max(-1.0, min(1.0, math.sin(alpha) / D)))
    G = (F - 1 / F) / 2
    shift = math.asin(max(-1.0, min(1.0, G * math.tan(gamma0)))) / B
    if crs.azimuth == 90:
        u0 = A * shift                           # GN7-2's special case for 90 degrees
    else:
        u0 = abs(A / B * math.atan2(root, math.cos(alpha)))
    u0 = math.copysign(u0, crs.lat0) if crs.lat0 else 0.0
    grid = math.radians(crs.grid_angle)
    return _HotineConstants(A=A, B=B, H=H, lon0=crs.lon0 - math.degrees(shift), u0=u0,
                            sin_gamma0=math.sin(gamma0), cos_gamma0=math.cos(gamma0),
                            sin_grid=math.sin(grid), cos_grid=math.cos(grid))


def _check_added_projection(crs):
    if not all(math.isfinite(value) for value in
               (crs.a, crs.f, crs.lon0, crs.false_easting, crs.false_northing, crs.unit)) \
            or crs.a <= 0 or not 0 <= crs.f < 1 or crs.unit <= 0:
        raise CRSError(crs.label, "has invalid ellipsoid, origin or units")


class _KrugerTM:
    """Transverse Mercator on one ellipsoid, unit scale, origin on the equator.

    Karney (2011) eqs. 7-12 and 35-36: the conformal latitude, the spherical
    transverse Mercator of it, and a sixth-order series in n between that
    and the ellipsoid's. Lengths are metres; angles radians.
    """

    def __init__(self, a: float, f: float):
        n = f / (2.0 - f)
        n2, n3, n4, n5, n6 = n ** 2, n ** 3, n ** 4, n ** 5, n ** 6
        self.e2 = f * (2.0 - f)
        self.e = math.sqrt(self.e2)
        self.A = a / (1.0 + n) * (1.0 + n2 / 4.0 + n4 / 64.0 + n6 / 256.0)
        self.alpha = (
            n / 2 - 2 * n2 / 3 + 5 * n3 / 16 + 41 * n4 / 180 - 127 * n5 / 288 + 7891 * n6 / 37800,
            13 * n2 / 48 - 3 * n3 / 5 + 557 * n4 / 1440 + 281 * n5 / 630 - 1983433 * n6 / 1935360,
            61 * n3 / 240 - 103 * n4 / 140 + 15061 * n5 / 26880 + 167603 * n6 / 181440,
            49561 * n4 / 161280 - 179 * n5 / 168 + 6601661 * n6 / 7257600,
            34729 * n5 / 80640 - 3418889 * n6 / 1995840,
            212378941 * n6 / 319334400,
        )
        self.beta = (
            n / 2 - 2 * n2 / 3 + 37 * n3 / 96 - n4 / 360 - 81 * n5 / 512 + 96199 * n6 / 604800,
            n2 / 48 + n3 / 15 - 437 * n4 / 1440 + 46 * n5 / 105 - 1118711 * n6 / 3870720,
            17 * n3 / 480 - 37 * n4 / 840 - 209 * n5 / 4480 + 5569 * n6 / 90720,
            4397 * n4 / 161280 - 11 * n5 / 504 - 830251 * n6 / 7257600,
            4583 * n5 / 161280 - 108847 * n6 / 3991680,
            20648693 * n6 / 638668800,
        )

    def _taup(self, tau):
        """tan of the conformal latitude, from tan of the geographic one."""
        tau1 = np.hypot(1.0, tau)
        sig = np.sinh(self.e * np.arctanh(self.e * tau / tau1))
        return np.hypot(1.0, sig) * tau - sig * tau1

    def _tau(self, taup):
        """The inverse of _taup by Newton's method (Karney 2011, eqs. 19-21)."""
        e2m = 1.0 - self.e2
        tau = taup / e2m
        for _ in range(5):
            taupa = self._taup(tau)
            tau = tau + ((taup - taupa) * (1.0 + e2m * tau ** 2)
                         / (e2m * np.hypot(1.0, tau) * np.hypot(1.0, taupa)))
        return tau

    def forward(self, lam, phi):
        taup = self._taup(np.tan(phi))
        xip = np.arctan2(taup, np.cos(lam))
        etap = np.arcsinh(np.sin(lam) / np.hypot(taup, np.cos(lam)))
        xi, eta = xip.copy(), etap.copy()
        for j, coefficient in enumerate(self.alpha, 1):
            xi += coefficient * np.sin(2 * j * xip) * np.cosh(2 * j * etap)
            eta += coefficient * np.cos(2 * j * xip) * np.sinh(2 * j * etap)
        return self.A * eta, self.A * xi

    def inverse(self, east, north):
        xi = np.asarray(north, dtype=np.float64) / self.A
        eta = np.asarray(east, dtype=np.float64) / self.A
        xip, etap = xi.copy(), eta.copy()
        for j, coefficient in enumerate(self.beta, 1):
            xip -= coefficient * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
            etap -= coefficient * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
        sinh_etap, cos_xip = np.sinh(etap), np.cos(xip)
        taup = np.sin(xip) / np.hypot(sinh_etap, cos_xip)
        lam = np.arctan2(sinh_etap, cos_xip)
        return lam, np.arctan(self._tau(taup))

    def arc(self, phi: float) -> float:
        """Distance along the central meridian from the equator to ``phi``."""
        if phi == 0.0:
            return 0.0
        return float(self.forward(np.array(0.0), np.array(phi))[1])


_TM_CACHE: Dict[Tuple[float, float], _KrugerTM] = {}


def _tm(a: float, f: float) -> _KrugerTM:
    key = (float(a), float(f))
    if key not in _TM_CACHE:
        _TM_CACHE[key] = _KrugerTM(*key)
    return _TM_CACHE[key]


# ---------------------------------------------------------------------------
# EPSG codes
# ---------------------------------------------------------------------------

WEB_MERCATOR_CODES = (3857, 900913, 3785, 102100, 102113)

#: Geographic 2D/3D systems in degrees from Greenwich: code -> (name, datum words).
GEOGRAPHIC_CODES = {
    4326: "WGS 84", 4979: "WGS 84", 4269: "NAD83", 4258: "ETRS89",
    4283: "GDA94", 7844: "GDA2020", 4167: "NZGD2000", 4674: "SIRGAS 2000",
    4612: "JGD2000", 6668: "JGD2011", 4490: "CGCS2000", 4171: "RGF93",
    4617: "NAD83(CSRS)", 4148: "Hartebeesthoek94", 4619: "SWEREF99",
    4267: "NAD27", 4230: "ED50", 4277: "OSGB 1936", 4313: "BD72", 4301: "Tokyo",
    4149: "CH1903", 4150: "CH1903+", 4275: "NTF", 4284: "Pulkovo 1942",
    4202: "AGD66", 4203: "AGD84", 4272: "NZGD49",
}

#: Polar stereographic systems on WGS 84: code -> (name, lat0, lat_ts, lon0,
#: k0, false easting and northing). Parameters as PROJ 9.8.1 gives them.
POLAR_CODES = {
    3413: ("WGS 84 / NSIDC Sea Ice Polar Stereographic North", 90, 70, -45, 1.0, 0.0),
    3031: ("WGS 84 / Antarctic Polar Stereographic", -90, -71, 0, 1.0, 0.0),
    3976: ("WGS 84 / NSIDC Sea Ice Polar Stereographic South", -90, -70, 0, 1.0, 0.0),
    3995: ("WGS 84 / Arctic Polar Stereographic", 90, 71, 0, 1.0, 0.0),
    3032: ("WGS 84 / Australian Antarctic Polar Stereographic", -90, -71, 70, 1.0, 6000000.0),
    32661: ("WGS 84 / UPS North (N,E)", 90, None, 0, 0.994, 2000000.0),
    32761: ("WGS 84 / UPS South (N,E)", -90, None, 0, 0.994, 2000000.0),
    5041: ("WGS 84 / UPS North (E,N)", 90, None, 0, 0.994, 2000000.0),
    5042: ("WGS 84 / UPS South (E,N)", -90, None, 0, 0.994, 2000000.0),
}

#: The NTF Lambert zones count longitude from Paris; EPSG's Paris meridian
#: (8903) is 2.5969213 grads east of Greenwich.
PARIS = 2.5969213 * 0.9

#: National and continental grids: code -> (name, base code, datum, ellipsoid,
#: datum shift, parameters). Parameters as PROJ 9.8.1 gives them (projinfo -o
#: PROJ EPSG:<code>), with longitudes from Greenwich. The base code is the
#: geographic system a GeoTIFF may name beside the projected one.
NATIONAL_CODES = {
    3006: ("SWEREF99 TM", 4619, "SWEREF99", "GRS 1980", "small",
           dict(kind=TRANSVERSE_MERCATOR, lon0=15, k0=0.9996, false_easting=500000)),
    2193: ("NZGD2000 / New Zealand Transverse Mercator 2000", 4167, "NZGD2000", "GRS 1980",
           "small", dict(kind=TRANSVERSE_MERCATOR, lon0=173, k0=0.9996, false_easting=1600000,
                         false_northing=10000000)),
    3577: ("GDA94 / Australian Albers", 4283, "GDA94", "GRS 1980", "small",
           dict(kind=ALBERS_EQUAL_AREA, lon0=132, lat0=0, lat1=-18, lat2=-36)),
    3034: ("ETRS89-extended / LCC Europe", 4258, "ETRS89", "GRS 1980", "small",
           dict(kind=LAMBERT_CONFORMAL_CONIC, lon0=10, lat0=52, lat1=35, lat2=65,
                false_easting=4000000, false_northing=2800000)),
    3035: ("ETRS89-extended / LAEA Europe", 4258, "ETRS89", "GRS 1980", "small",
           dict(kind=LAMBERT_AZIMUTHAL_EQUAL_AREA, lon0=10, lat0=52,
                false_easting=4321000, false_northing=3210000)),
    2056: ("CH1903+ / LV95", 4150, "CH1903+", "Bessel 1841", "large",
           dict(kind=OBLIQUE_MERCATOR, lat0=46.9524055555556, lon0=7.43958333333333,
                azimuth=90, grid_angle=90, false_easting=2600000, false_northing=1200000)),
    21781: ("CH1903 / LV03", 4149, "CH1903", "Bessel 1841", "large",
            dict(kind=OBLIQUE_MERCATOR, lat0=46.9524055555556, lon0=7.43958333333333,
                 azimuth=90, grid_angle=90, false_easting=600000, false_northing=200000)),
    27700: ("OSGB 1936 / British National Grid", 4277, "OSGB 1936", "Airy 1830", "large",
            dict(kind=TRANSVERSE_MERCATOR, lat0=49, lon0=-2, k0=0.9996012717,
                 false_easting=400000, false_northing=-100000)),
    31370: ("BD72 / Belgian Lambert 72", 4313, "BD72", "International 1924", "large",
            dict(kind=LAMBERT_CONFORMAL_CONIC, lat0=90, lon0=4.36748666666667,
                 lat1=51.1666672333333, lat2=49.8333339, false_easting=150000.013,
                 false_northing=5400088.438)),
}
# The north-polar LAEA grids and NSIDC's EASE-Grid 2.0 (EPSG method 9820).
for _code, _name, _lat0, _lon0 in (
        (3571, "North Pole LAEA Bering Sea", 90, 180), (3572, "North Pole LAEA Alaska", 90, -150),
        (3573, "North Pole LAEA Canada", 90, -100), (3574, "North Pole LAEA Atlantic", 90, -40),
        (3575, "North Pole LAEA Europe", 90, 10), (3576, "North Pole LAEA Russia", 90, 90),
        (6931, "NSIDC EASE-Grid 2.0 North", 90, 0), (6932, "NSIDC EASE-Grid 2.0 South", -90, 0)):
    NATIONAL_CODES[_code] = (f"WGS 84 / {_name}", 4326, "WGS 84", "WGS 84", None,
                             dict(kind=LAMBERT_AZIMUTHAL_EQUAL_AREA, lat0=_lat0, lon0=_lon0))
# The NTF Lambert zones, Lambert Conic Conformal 1SP (EPSG method 9801).
for _code, _name, _lat, _k0, _fe, _fn in (
        (27571, "Lambert zone I", 49.5, 0.999877341, 600000, 1200000),
        (27572, "Lambert zone II", 46.8, 0.99987742, 600000, 2200000),
        (27573, "Lambert zone III", 44.1, 0.999877499, 600000, 3200000),
        (27574, "Lambert zone IV", 42.165, 0.99994471, 234.358, 4185861.369),
        (27561, "Lambert Nord France", 49.5, 0.999877341, 600000, 200000),
        (27562, "Lambert Centre France", 46.8, 0.99987742, 600000, 200000),
        (27563, "Lambert Sud France", 44.1, 0.999877499, 600000, 200000),
        (27564, "Lambert Corse", 42.165, 0.99994471, 234.358, 185861.369)):
    NATIONAL_CODES[_code] = (f"NTF (Paris) / {_name}", 4807, "NTF", "Clarke 1880 (IGN)", "large",
                             dict(kind=LAMBERT_CONFORMAL_CONIC, lat0=_lat, lat1=_lat, lat2=_lat,
                                  lon0=PARIS, k0=_k0, false_easting=_fe, false_northing=_fn))
del _code, _name, _lat0, _lon0, _lat, _k0, _fe, _fn

#: World equidistant cylindrical systems on WGS 84: code -> (name, standard
#: parallel). 32662 and 32663 are EPSG's deprecated codes, 54001 and 54002
#: ESRI's; PROJ 9.8.1 reads them all as its ellipsoidal eqc.
EQUIDISTANT_CYLINDRICAL_CODES = {
    4087: ("WGS 84 / World Equidistant Cylindrical", 0.0),
    32662: ("WGS 84 / Plate Carree", 0.0),
    32663: ("WGS 84 / World Equidistant Cylindrical", 0.0),
    54001: ("World Plate Carree", 0.0),
    54002: ("World Equidistant Cylindrical", 60.0),
}

#: Common systems this module does not project, so a refusal can name them.
KNOWN_UNSUPPORTED = {
    31300: "BD72 / Belge Lambert 72",
    4978: "WGS 84 (geocentric)", 4807: "NTF (Paris)",
}


def _utm(zone: int, south: bool, datum: str, ellipsoid: str, shift, code: str,
         name: str = "") -> CRS:
    a, f = ELLIPSOIDS[ellipsoid]
    return CRS(name=name or f"{datum} / UTM zone {zone}{'S' if south else 'N'}",
               kind=TRANSVERSE_MERCATOR, code=code, datum=datum, datum_shift=shift,
               a=a, f=f, lon0=-183.0 + 6.0 * zone, lat0=0.0, k0=0.9996,
               false_easting=500000.0,
               false_northing=10000000.0 if south else 0.0)


def web_mercator(code: str = "EPSG:3857", name: str = "WGS 84 / Pseudo-Mercator") -> CRS:
    return CRS(name=name, kind=WEB_MERCATOR, code=code, a=WGS84_A, f=0.0)


def from_epsg(code: Any, name: str = "", authority: str = "EPSG") -> CRS:
    """A supported system by its EPSG (or ESRI alias) code, or CRSError."""
    try:
        number = int(str(code).strip())
    except (TypeError, ValueError):
        raise CRSError(f"{authority}:{code}", "is not a code CartoVox can read",
                       unreadable=True) from None
    label = f"{authority.upper()}:{number}"
    if authority.upper() == "EPSG" and number in (28992, 4289):
        # EPSG base 4289 / datum 6289 / Bessel 1841. This is projection
        # conversion only: no grid, Helmert or other datum shift is applied.
        a, f = ELLIPSOIDS["Bessel 1841"]
        base = CRS(name="Amersfoort", datum="Amersfoort", datum_shift="unknown",
                   code=label, a=a, f=f)
        if number == 4289:
            return base
        return replace(base, name="Amersfoort / RD New", kind=OBLIQUE_STEREOGRAPHIC,
                       lat0=52.1561605555556, lon0=5.38763888888889, k0=.9999079,
                       false_easting=155000, false_northing=463000)
    if authority.upper() == "EPSG" and number in (2985, 4636):
        # EPSG 2985 uses conversion 19983 (method 9830), on Petrels 1972.
        # Keep the existing explicit-WKT policy: invert on its own ellipsoid,
        # then retain local longitude/latitude with an explicit no-shift note.
        base = CRS(name="Petrels 1972", datum="Petrels 1972", datum_shift="unknown",
                   code=label, a=6378388.0, f=1 / 297)
        if number == 4636:
            return base
        return replace(base, name="Petrels 1972 / Terre Adelie Polar Stereographic",
                       kind=POLAR_STEREOGRAPHIC, lat0=-90, lat_ts=-67, lon0=140,
                       false_easting=300000, false_northing=200000,
                       polar_false_origin=True)
    if authority.upper() == "EPSG" and number in NATIONAL_CODES:
        name, _base, datum, ellipsoid, shift, parameters = NATIONAL_CODES[number]
        a, f = ELLIPSOIDS[ellipsoid]
        return CRS(name=name, code=label, datum=datum, datum_shift=shift, a=a, f=f,
                   **parameters)
    if number in POLAR_CODES:
        # Variant B by standard parallel, or variant A (UPS) by scale factor.
        name, lat0, lat_ts, lon0, k0, offset = POLAR_CODES[number]
        return CRS(name=name, code=label, kind=POLAR_STEREOGRAPHIC, lat0=lat0,
                   lat_ts=lat_ts, lon0=lon0, k0=k0,
                   false_easting=offset, false_northing=offset)
    if number == 5070:
        return CRS(name="NAD83 / Conus Albers", code=label, kind=ALBERS_EQUAL_AREA,
                   datum="NAD83", datum_shift="small", a=GRS80_A, f=GRS80_F,
                   lon0=-96, lat0=23, lat1=29.5, lat2=45.5)
    if number == 3395:
        return CRS(name="WGS 84 / World Mercator", code=label, kind=MERCATOR)
    if number in EQUIDISTANT_CYLINDRICAL_CODES:
        name, parallel = EQUIDISTANT_CYLINDRICAL_CODES[number]
        return CRS(name=name, code=label, kind=EQUIDISTANT_CYLINDRICAL, lat_ts=parallel)
    if number == 54030:
        return CRS(name="World Robinson", code=label, kind=ROBINSON)
    if number == 2154:
        return CRS(name="RGF93 / Lambert-93", code=label, kind=LAMBERT_CONFORMAL_CONIC,
                   datum="RGF93", datum_shift="small", a=GRS80_A, f=GRS80_F,
                   lon0=3, lat0=46.5, lat1=49, lat2=44,
                   false_easting=700000, false_northing=6600000)
    if number in WEB_MERCATOR_CODES:
        return web_mercator(label)
    if number in GEOGRAPHIC_CODES:
        datum = GEOGRAPHIC_CODES[number]
        found = _datum(datum) or (datum, "WGS 84", "unknown")
        return CRS(name=datum, code=label, datum=found[0], datum_shift=found[2],
                   a=ELLIPSOIDS[found[1]][0], f=ELLIPSOIDS[found[1]][1])
    if 32601 <= number <= 32660 or 32701 <= number <= 32760:
        return _utm(number % 100, number > 32700, "WGS 84", "WGS 84", None, label)
    if 26901 <= number <= 26923:
        return _utm(number - 26900, False, "NAD83", "GRS 1980", "small", label)
    if 25828 <= number <= 25838:
        return _utm(number - 25800, False, "ETRS89", "GRS 1980", "small", label)
    if 28348 <= number <= 28358:
        zone = number - 28300
        return _utm(zone, True, "GDA94", "GRS 1980", "small", label,
                    f"GDA94 / MGA zone {zone}")
    if 7846 <= number <= 7859:
        zone = number - 7800
        return _utm(zone, True, "GDA2020", "GRS 1980", "small", label,
                    f"GDA2020 / MGA zone {zone}")
    # The file's own name for it, when it gave one: that is what was found.
    known = _pretty(name) or KNOWN_UNSUPPORTED.get(number)
    raise CRSError(f"{label} ({known})" if known else label)


# ---------------------------------------------------------------------------
# Names: GeoJSON's crs member, URNs and URLs
# ---------------------------------------------------------------------------

_AUTHORITY_CODE = re.compile(r"(?i)\b(epsg|esri)\b.*?(\d+)\s*$")


def from_name(text: Any) -> CRS:
    """A system named the way GeoJSON and OGC services name them.

    ``EPSG:32633``, ``urn:ogc:def:crs:EPSG::3857``,
    ``http://www.opengis.net/def/crs/EPSG/0/4326`` and the OGC CRS84 URN.
    GeoJSON's positions are longitude first whatever the name says about
    axis order, as every GeoJSON writer has always written them.
    """
    value = str(text or "").strip()
    if not value:
        raise CRSError('a "crs" with no name', "cannot be read", unreadable=True)
    squashed = _squash(value)
    if squashed.endswith(("crs84", "crs84h")):
        return CRS(name="WGS 84", code="OGC:CRS84")
    if squashed.endswith("crs83"):
        return from_epsg(4269)
    if squashed.endswith("crs27"):
        return from_epsg(4267)
    match = _AUTHORITY_CODE.search(value)
    if match:
        return from_epsg(match.group(2), authority=match.group(1))
    if re.match(r"(?i)\s*(PROJCS|GEOGCS|PROJCRS|GEOGCRS|GEODCRS)\b", value):
        return from_wkt(value)
    raise CRSError(f'"{value[:80]}"', "is not a coordinate system name CartoVox can read",
                   unreadable=True)


def from_geojson(document: Any) -> Optional[CRS]:
    """The system a GeoJSON document's legacy ``crs`` member names, or None.

    RFC 7946 removed the member: a file without it is longitude/latitude on
    WGS 84, and None says exactly that.
    """
    if not isinstance(document, Mapping) or document.get("crs") is None:
        return None
    member = document["crs"]
    if not isinstance(member, Mapping):
        raise CRSError('a "crs" member CartoVox cannot read', "is not readable",
                       unreadable=True)
    kind = str(member.get("type") or "").lower()
    properties = member.get("properties") if isinstance(member.get("properties"), Mapping) else {}
    if kind == "name":
        return from_name(properties.get("name"))
    if kind == "epsg":
        return from_epsg(properties.get("code"))
    if kind == "link":
        href = str(properties.get("href") or "")[:120]
        raise CRSError(f"a coordinate system given only as a link ({href})",
                       "cannot be read without fetching it", unreadable=True)
    raise CRSError(f'a "crs" member of type "{str(member.get("type"))[:40]}"',
                   "is not one CartoVox can read", unreadable=True)


def unwrap_longitudes(lon) -> np.ndarray:
    """A ring's longitudes made continuous across the antimeridian.

    A step of more than 180 degrees is taken the short way, across the
    antimeridian, unless both of its ends lie on it: a polygon split at the
    antimeridian runs along that edge, and Natural Earth's Antarctica closes
    from 180 to -180 along the pole that way.
    """
    lon = np.asarray(lon, dtype=np.float64)
    if len(lon) < 2:
        return lon.copy()
    step = np.diff(lon)
    along_seam = (np.abs(lon[:-1]) == 180.0) & (np.abs(lon[1:]) == 180.0)
    step = np.where((np.abs(step) > 180.0) & ~along_seam, step - 360.0 * np.sign(step), step)
    return np.concatenate([lon[:1], lon[0] + np.cumsum(step)])


def turns_round_pole(lon) -> int:
    """How many times a closed ring's continuous longitudes go round the globe."""
    lon = np.asarray(lon, dtype=np.float64)
    return int(round((lon[-1] - lon[0]) / 360.0)) if len(lon) > 1 else 0


def close_round_pole(lon, lat, pole: float):
    """A closed ring that runs once round the globe, closed through ``pole``.

    ``lon`` is continuous (unwrap_longitudes) and ends one turn from where it
    began; ``pole`` is 90 or -90. The ring is turned to begin where it crosses
    the antimeridian and is closed back along it through the pole, the way an
    RFC 7946 file draws Antarctica, so it encloses the polar cap it went round
    rather than a line along one latitude. Returns ``(lon, lat, index)``:
    ``index`` names the input vertex each output vertex came from.
    """
    lon = np.asarray(lon, dtype=np.float64)
    lat = np.asarray(lat, dtype=np.float64)
    last = len(lon) - 1
    turns = turns_round_pole(lon)
    copies = np.floor((lon + 180.0) / 360.0)
    i = int(np.flatnonzero(copies[1:] != copies[:-1])[0])
    seam = 360.0 * max(copies[i], copies[i + 1]) - 180.0
    crossing = lat[i] + (seam - lon[i]) / (lon[i + 1] - lon[i]) * (lat[i + 1] - lat[i])
    index = np.concatenate([np.arange(i + 1, last + 1), np.arange(1, i + 1)])
    coast = np.concatenate([lon[i + 1:], lon[1:i + 1] + 360.0 * turns])
    start = -180.0 if turns > 0 else 180.0
    end = start + 360.0 * turns
    return (np.concatenate([[start], coast + (start - seam), [end, end, start, start]]),
            np.concatenate([[crossing], lat[index], [crossing, pole, pole, crossing]]),
            np.concatenate([[i], index, [i, i, i, i]]))


def ring_to_lonlat(crs: CRS, x, y):
    """One closed ring of ``crs`` coordinates as longitude/latitude.

    A ring drawn round a pole -- Antarctica in EPSG:3031 -- comes back with
    longitudes that run once round the globe; it is closed through that pole
    (close_round_pole). A polar stereographic or polar Lambert azimuthal ring
    can only enclose the projection's own pole, its antipode being at infinity
    or the rim of the map; in any other system it is the pole on the ring's
    side of the equator. Every other ring keeps its vertices, one for one, in
    [-180, 180]. Returns ``(lon, lat, index)`` as close_round_pole does.
    """
    lon, lat = crs.to_lonlat(x, y)
    index = np.arange(len(lon))
    if len(lon) < 4 or not (np.isfinite(lon).all() and np.isfinite(lat).all()):
        return lon, lat, index
    continuous = unwrap_longitudes(lon)
    if abs(turns_round_pole(continuous)) != 1:
        return lon, lat, index
    if crs.kind == POLAR_STEREOGRAPHIC or (crs.kind == LAMBERT_AZIMUTHAL_EQUAL_AREA
                                           and abs(crs.lat0) == 90):
        pole = math.copysign(90.0, crs.lat0)
    else:
        pole = 90.0 if float(np.mean(lat)) >= 0 else -90.0
    lon, lat, index = close_round_pole(continuous, lat, pole)
    # A coast that wanders back over the antimeridian keeps each vertex on the
    # map; readers unwrap it again (unwrap_longitudes).
    lon = np.where(np.abs(lon) <= 180.0, lon, (lon + 180.0) % 360.0 - 180.0)
    return lon, lat, index


def reproject_geojson(document: Any, crs: CRS) -> Any:
    """A copy of ``document`` with every position in WGS 84 longitude/latitude.

    The ``crs`` member goes (the copy is RFC 7946 GeoJSON now) and so does
    every ``bbox``, which was in the old units. Positions keep any third
    value; a closed ring stays exactly closed, and a polygon ring drawn round
    a pole is closed through it (ring_to_lonlat).
    """
    if not crs.reprojects:
        return document

    def ring(value, array):
        lon, lat, index = ring_to_lonlat(crs, array[:, 0], array[:, 1])
        out = [[float(lo), float(la), *value[i][2:]] for lo, la, i in zip(lon, lat, index)]
        out[-1][:2] = out[0][:2]
        return out

    def positions(value, rings=False):
        if not isinstance(value, list) or not value:
            return value
        if isinstance(value[0], (int, float)) and not isinstance(value[0], bool):
            return positions([value])[0]
        if isinstance(value[0], list) and value[0] and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in value[0]):
            try:
                array = np.asarray(value, dtype=np.float64)
            except (TypeError, ValueError):
                return value
            if array.ndim != 2 or array.shape[1] < 2:
                return value
            if rings and len(value) >= 4 and value[0][:2] == value[-1][:2]:
                return ring(value, array)
            lon, lat = crs.to_lonlat(array[:, 0], array[:, 1])
            out = [[float(lo), float(la), *row[2:]] for lo, la, row in zip(lon, lat, value)]
            if len(out) > 1 and value[0][:2] == value[-1][:2]:
                out[-1][:2] = out[0][:2]
            return out
        return [positions(item, rings) for item in value]

    def walk(item, depth=0):
        if depth > 64:
            raise ValueError("Invalid or excessively nested GeoJSON")
        if isinstance(item, list):
            return [walk(child, depth + 1) for child in item]
        if not isinstance(item, Mapping):
            return item
        out = {}
        for key, value in item.items():
            if key in ("crs", "bbox"):
                continue
            if key == "coordinates":
                out[key] = positions(value, item.get("type") in ("Polygon", "MultiPolygon"))
            elif key in ("features", "geometries", "geometry"):
                out[key] = walk(value, depth + 1)
            else:
                out[key] = value
        return out

    return walk(document)


# ---------------------------------------------------------------------------
# WKT: shapefile .prj files (WKT 1, ESRI WKT) and WKT 2
# ---------------------------------------------------------------------------

class _Node:
    __slots__ = ("key", "args")

    def __init__(self, key: str, args: List[Any]):
        self.key, self.args = key.upper(), args

    @property
    def name(self) -> str:
        return self.args[0] if self.args and isinstance(self.args[0], str) else ""

    def nodes(self, *keys: str) -> List["_Node"]:
        return [arg for arg in self.args if isinstance(arg, _Node)
                and (not keys or arg.key in keys)]

    def node(self, *keys: str) -> Optional["_Node"]:
        found = self.nodes(*keys)
        return found[0] if found else None

    def find(self, *keys: str) -> Optional["_Node"]:
        for child in self.nodes():
            if child.key in keys:
                return child
            deeper = child.find(*keys)
            if deeper is not None:
                return deeper
        return None

    def number(self, index: int) -> Optional[float]:
        numbers = [arg for arg in self.args if isinstance(arg, float)]
        return numbers[index] if len(numbers) > index else None


_WKT_TOKEN = re.compile(r'\s*(?:(?P<word>[A-Za-z_][A-Za-z0-9_.]*)|(?P<string>"(?:[^"]|"")*")'
                        r'|(?P<number>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)'
                        r'|(?P<open>[\[(])|(?P<close>[\])])|(?P<comma>,))')

PROJECTED_KEYS = ("PROJCS", "PROJCRS", "PROJECTEDCRS")
GEOGRAPHIC_KEYS = ("GEOGCS", "GEOGCRS", "GEOGRAPHICCRS", "GEODCRS", "GEODETICCRS",
                   "BASEGEOGCRS", "BASEGEODCRS")


def _parse_wkt(text: str) -> _Node:
    text = str(text or "").strip().lstrip("﻿")
    if not text or len(text) > 65536:
        raise CRSError("a .prj CartoVox cannot read", "is empty or too long",
                       unreadable=True)
    tokens, position = [], 0
    while position < len(text):
        match = _WKT_TOKEN.match(text, position)
        if not match or match.end() == position:
            if text[position:].strip():
                raise CRSError("a .prj CartoVox cannot read", "is not WKT",
                               unreadable=True)
            break
        position = match.end()
        tokens.append((match.lastgroup, match.group(match.lastgroup)))
    index = 0

    def parse(depth: int) -> _Node:
        nonlocal index
        if depth > 32 or index + 1 >= len(tokens) or tokens[index][0] != "word" \
                or tokens[index + 1][0] != "open":
            raise CRSError("a .prj CartoVox cannot read", "is not WKT", unreadable=True)
        key = tokens[index][1]
        index += 2
        args: List[Any] = []
        while index < len(tokens):
            kind, value = tokens[index]
            if kind == "close":
                index += 1
                return _Node(key, args)
            if kind == "comma":
                index += 1
                continue
            if kind == "word" and index + 1 < len(tokens) and tokens[index + 1][0] == "open":
                args.append(parse(depth + 1))
                continue
            if kind == "string":
                args.append(value[1:-1].replace('""', '"'))
            elif kind == "number":
                args.append(float(value))
            elif kind == "word":
                args.append(value)          # an enumeration: AXIS["X",EAST]
            else:
                raise CRSError("a .prj CartoVox cannot read", "is not WKT",
                               unreadable=True)
            index += 1
        raise CRSError("a .prj CartoVox cannot read", "is not complete WKT",
                       unreadable=True)

    return parse(0)


def _authority(node: _Node) -> Optional[Tuple[str, str]]:
    for child in node.nodes("AUTHORITY", "ID"):
        if len(child.args) >= 2:
            code = child.args[1]
            if isinstance(code, float):
                code = str(int(code))
            return str(child.args[0]).upper(), str(code)
    return None


def _ellipsoid(node: Optional[_Node]) -> Optional[Tuple[float, float]]:
    found = node.find("SPHEROID", "ELLIPSOID") if node is not None else None
    if found is None:
        return None
    a, inverse = found.number(0), found.number(1)
    if not a or inverse is None or a <= 0 or inverse < 0:
        return None
    unit = found.node("LENGTHUNIT", "UNIT")
    if unit is not None and unit.number(0):
        a *= unit.number(0)
    return a, (0.0 if inverse == 0 else 1.0 / inverse)


def _datum_name(node: Optional[_Node]) -> str:
    if node is None:
        return ""
    found = node.find("DATUM", "TRF", "GEODETICDATUM", "ENSEMBLE")
    return found.name if found is not None else ""


def _geographic_from_wkt(node: _Node, label: str) -> CRS:
    """A geographic system in degrees from Greenwich, or CRSError."""
    if node.key in ("GEODCRS", "GEODETICCRS"):
        cs = node.node("CS")
        if cs is not None and cs.args and _squash(cs.args[0]) == "cartesian":
            raise CRSError(f"{label} (an Earth-centred X, Y, Z system)")
    primem = node.node("PRIMEM", "PRIMEMERIDIAN")
    if primem is not None and primem.number(0):
        meridian = primem.name or "a meridian other than Greenwich"
        raise CRSError(f"{label} (longitudes counted from {meridian})")
    units = [node.node("UNIT", "ANGLEUNIT")]
    units += [axis.node("ANGLEUNIT", "UNIT") for axis in node.nodes("AXIS")]
    for unit in units:
        if unit is not None and unit.number(0) is not None \
                and abs(unit.number(0) - math.pi / 180.0) > 1e-12:
            raise CRSError(f"{label} (angles in {unit.name or 'a unit other than degrees'})")
    datum_name = _datum_name(node)
    known = _datum(datum_name, node.name)
    ellipsoid = _ellipsoid(node)
    if known is not None:
        datum, ellipsoid_name, shift = known
        a, f = ellipsoid or ELLIPSOIDS[ellipsoid_name]
    else:
        datum, shift = _pretty(datum_name or node.name) or "an unnamed datum", "unknown"
        a, f = ellipsoid or (WGS84_A, WGS84_F)
    return CRS(name=_pretty(node.name) or datum, datum=datum, datum_shift=shift,
               a=a, f=f)


def _linear_unit(node: _Node) -> Tuple[float, str]:
    unit = node.node("UNIT", "LENGTHUNIT")
    if unit is None:
        cs_axes = node.nodes("AXIS")
        for axis in cs_axes:
            unit = axis.node("LENGTHUNIT", "UNIT")
            if unit is not None:
                break
    if unit is None or not unit.number(0):
        return 1.0, "metre"
    factor = unit.number(0)
    name = unit.name.lower().replace("_", " ")
    if abs(factor - 1.0) < 1e-12:
        return 1.0, "metre"
    if abs(factor - 0.3048) < 1e-9:
        return 0.3048, "foot"
    if abs(factor - 1200 / 3937) < 1e-9:
        return 1200 / 3937, "US survey foot"
    return factor, name or "a linear unit"


#: Parameter names, squashed, in WKT 1, ESRI WKT and WKT 2.
TM_PARAMETERS = {
    "lon0": ("centralmeridian", "longitudeofnaturalorigin", "longitudeoforigin",
             "longitudeofcenter", "longitudeoffalseorigin", "longitudeofprojectioncentre"),
    "lat0": ("latitudeoforigin", "latitudeofnaturalorigin", "latitudeofcenter", "latitudeoffalseorigin",
             "latitudeofprojectioncentre"),
    "lat1": ("standardparallel1", "latitudeof1ststandardparallel"),
    "lat2": ("standardparallel2", "latitudeof2ndstandardparallel"),
    "lat_ts": ("latitudeofstandardparallel", "standardparallel", "latitudetruescale"),
    "k0": ("scalefactor", "scalefactoratnaturalorigin", "scalefactoratprojectioncentre",
           "scalefactoroninitialline"),
    "false_easting": ("falseeasting", "eastingatfalseorigin", "eastingatprojectioncentre"),
    "false_northing": ("falsenorthing", "northingatfalseorigin", "northingatprojectioncentre"),
    "azimuth": ("azimuth", "azimuthatprojectioncentre", "azimuthofinitialline"),
    "grid_angle": ("rectifiedgridangle", "anglefromrectifiedtoskewgrid"),
}


def _parameter_dimension(name: str) -> Optional[str]:
    """The unit keyword a parameter's value is measured in, by its squashed name.

    WKT 2 also allows a generic ``UNIT[...]`` in a parameter (ISO 19162
    7.4); what that unit measures is then the parameter's own dimension.
    """
    for key, words in TM_PARAMETERS.items():
        if name in words:
            return ("LENGTHUNIT" if key.startswith("false_") else
                    "SCALEUNIT" if key == "k0" else "ANGLEUNIT")
    return None


def _unit_key(unit: Optional[_Node], parameter: _Node) -> Optional[str]:
    if unit is None or unit.key != "UNIT":
        return unit.key if unit is not None else None
    return _parameter_dimension(_squash(parameter.name))


def _parameters(node: _Node, conversion: Optional[_Node], linear: float,
                angular: float) -> Dict[str, float]:
    """Projection parameters in degrees and metres, by their squashed name."""
    out: Dict[str, float] = {}
    for parameter in (conversion or node).nodes("PARAMETER"):
        value = parameter.number(0)
        if value is None:
            continue
        unit = parameter.node("LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT", "UNIT")
        factor = unit.number(0) if unit is not None and unit.number(0) else None
        name = _squash(parameter.name)
        kind = _unit_key(unit, parameter)
        if kind == "ANGLEUNIT" and factor:
            value = _to_degrees(value, factor)
        elif kind == "LENGTHUNIT" and factor:
            value *= factor
        elif kind == "SCALEUNIT" and factor:
            value *= factor
        elif unit is None and name in TM_PARAMETERS["false_easting"] + TM_PARAMETERS["false_northing"]:
            value *= linear                         # WKT 1: the PROJCS unit
        elif unit is None and any(name in words for key, words in TM_PARAMETERS.items()
                                  if key in ("lon0", "lat0", "lat1", "lat2", "lat_ts", "azimuth",
                                             "grid_angle")):
            value = _to_degrees(value, angular)     # WKT 1: the GEOGCS unit
        out[name] = value
    return out


def _to_degrees(value: float, radians_per_unit: float) -> float:
    if abs(radians_per_unit - math.pi / 180.0) < 1e-12:
        return value
    return math.degrees(value * radians_per_unit)


def _parameter(parameters: Mapping[str, float], key: str, default=None):
    for name in TM_PARAMETERS[key]:
        if name in parameters:
            return parameters[name]
    return default


def _validate_added_wkt_parameters(node, conversion, linear, angular, polar, allowed=None):
    """Bounded new methods must not guess dimensions or discard parameters."""
    if allowed is None:
        allowed = {"lon0", "lat0", "false_easting", "false_northing"}
        allowed |= {"lat_ts", "lat1", "k0"} if polar else {"lat1", "lat2"}
    aliases = {name: key for key in allowed for name in TM_PARAMETERS[key]}
    seen = {}
    for parameter in (conversion or node).nodes("PARAMETER"):
        key = aliases.get(_squash(parameter.name))
        if key is None:
            raise CRSError(_pretty(node.name), f"uses unsupported projection parameter {parameter.name}")
        value = parameter.number(0)
        if value is None or not math.isfinite(value):
            raise CRSError(_pretty(node.name), "has an invalid projection parameter")
        dimension = ("LENGTHUNIT" if key.startswith("false_") else
                     "SCALEUNIT" if key == "k0" else "ANGLEUNIT")
        unit = parameter.node("UNIT", "LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT")
        if unit is not None and _unit_key(unit, parameter) != dimension:
            raise CRSError(_pretty(node.name), "has a projection parameter with an incompatible unit dimension")
        factor = unit.number(0) if unit is not None else (
            linear if dimension == "LENGTHUNIT" else angular if dimension == "ANGLEUNIT" else 1.0)
        value = _to_degrees(value, factor) if dimension == "ANGLEUNIT" else value * factor
        # Polar standard_parallel_1 is an alias of latitude of standard parallel.
        canonical = "lat_ts" if polar and key == "lat1" else key
        if canonical in seen and not math.isclose(value, seen[canonical], rel_tol=1e-12, abs_tol=1e-12):
            raise CRSError(_pretty(node.name), "has conflicting aliases for a projection parameter")
        seen[canonical] = value


def _polar_c_parameters(node, conversion, parameters, linear, method_node, base):
    """Variant C has four explicit parameters; variant A/B aliases are not C."""
    definitions = {"latitudeofstandardparallel": ("lat_ts", "8832"),
                   "longitudeoforigin": ("lon0", "8833"),
                   "eastingatfalseorigin": ("false_easting", "8826"),
                   "northingatfalseorigin": ("false_northing", "8827")}
    for item in (node, conversion, method_node):
        if item is not None and len(item.nodes("ID", "AUTHORITY")) > 1:
            raise CRSError(_pretty(node.name), "has multiple authorities in its polar variant C definition")
    ellipsoid = base.find("SPHEROID", "ELLIPSOID") if base is not None else None
    if ellipsoid is not None and _ellipsoid(base) is None:
        raise CRSError(_pretty(node.name), "has an invalid explicit polar variant C ellipsoid")
    ellipsoid_units = ellipsoid.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT") if ellipsoid is not None else []
    if any(unit.key not in ("UNIT", "LENGTHUNIT") or unit.number(0) is None
           or not math.isfinite(unit.number(0)) or unit.number(0) <= 0 for unit in ellipsoid_units) \
            or len(ellipsoid_units) > 1:
        raise CRSError(_pretty(node.name), "has invalid polar variant C ellipsoid units")
    cs = node.node("CS")
    if cs is not None and (not cs.args or _squash(cs.args[0]) != "cartesian" or cs.number(0) != 2):
        raise CRSError(_pretty(node.name), "has a polar variant C coordinate system other than Cartesian x/y")
    coordinate_units = node.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")
    for axis in node.nodes("AXIS"):
        coordinate_units += axis.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")
    if any(unit.key not in ("UNIT", "LENGTHUNIT") or unit.number(0) is None
           or not math.isclose(unit.number(0), linear, rel_tol=1e-12, abs_tol=1e-12)
           for unit in coordinate_units):
        raise CRSError(_pretty(node.name), "has incompatible polar variant C coordinate units")
    out = {}
    for parameter in (conversion or node).nodes("PARAMETER"):
        name = _squash(parameter.name)
        if name not in definitions:
            raise CRSError(_pretty(node.name), "uses parameters other than the four supported polar variant C parameters")
        key, expected_id = definitions[name]
        if len(parameter.nodes("ID", "AUTHORITY")) > 1 or len(parameter.nodes(
                "UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")) > 1:
            raise CRSError(_pretty(node.name), "has multiple authorities or units for a polar variant C parameter")
        authority = _authority(parameter)
        if authority is not None and authority != ("EPSG", expected_id):
            raise CRSError(_pretty(node.name), "has a polar variant C parameter authority inconsistent with its name")
        out[key] = parameters[name]
    if len(out) != 4:
        raise CRSError(_pretty(node.name), "does not say all four polar variant C parameters")
    return out


_OBLIQUE_NAMES = ("obliquestereographic", "doublestereographic")


def _declares_oblique(node):
    return any((child.key in ("METHOD", "PROJECTION") and (
        _squash(child.name) in _OBLIQUE_NAMES or _authority(child) == ("EPSG", "9809"))) or
        _declares_oblique(child) for child in node.nodes())


def _oblique_from_wkt(node, label):
    """Unambiguous explicit 9809 WKT, with bounded RD New authority checks."""
    fail = lambda why: CRSError(label, why)
    def validate_tree(item):
        for child in item.nodes():
            if child.key in ("ID", "AUTHORITY") and (len(child.args) < 2 or
                    isinstance(child.args[1], float) and (not math.isfinite(child.args[1]) or not child.args[1].is_integer())):
                raise fail("has an invalid oblique stereographic authority identifier")
            if child.key in ("TOWGS84", "EXTENSION", "PARAMETERFILE"):
                raise fail("uses unsupported oblique stereographic transformation metadata")
            if child.key in ("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT"):
                authorities = child.nodes("ID", "AUTHORITY")
                authority = _authority(child)
                if len(authorities) > 1:
                    raise fail("has multiple oblique stereographic unit authorities")
                if authority is not None:
                    unit_factors = {"9001": ("LENGTHUNIT", 1.0), "9002": ("LENGTHUNIT", .3048),
                                    "9003": ("LENGTHUNIT", 1200/3937), "9101": ("ANGLEUNIT", 1.0),
                                    "9102": ("ANGLEUNIT", math.pi/180), "9122": ("ANGLEUNIT", math.pi/180),
                                    "9201": ("SCALEUNIT", 1.0)}
                    expected = unit_factors.get(authority[1]) if authority[0] == "EPSG" else None
                    dimension = child.key
                    if dimension == "UNIT":
                        dimension = (_unit_key(child, item) if item.key == "PARAMETER" else
                                     "LENGTHUNIT" if item.key in (*PROJECTED_KEYS, "ELLIPSOID", "SPHEROID") else "ANGLEUNIT")
                    if expected is None or dimension != expected[0] or child.number(0) is None or not math.isclose(child.number(0), expected[1], rel_tol=1e-12):
                        raise fail("has a unit authority inconsistent with its explicit conversion factor")
            validate_tree(child)
    validate_tree(node)
    base_nodes = node.nodes("GEOGCS", "BASEGEOGCRS", "BASEGEODCRS", "GEODCRS", "GEOGCRS")
    conversions = node.nodes("CONVERSION")
    if len(base_nodes) != 1 or len(conversions) > 1 or node.nodes("DERIVINGCONVERSION"):
        raise fail("needs one explicit geographic base and conversion for oblique stereographic")
    base = base_nodes[0]
    conversion = conversions[0] if conversions else node
    methods = conversion.nodes("METHOD", "PROJECTION")
    if len(methods) != 1 or _squash(methods[0].name) not in _OBLIQUE_NAMES:
        raise fail("has an oblique stereographic method name inconsistent with EPSG:9809")
    if _authority(methods[0]) not in (None, ("EPSG", "9809")):
        raise fail("declares an oblique stereographic method other than EPSG:9809")
    # A named code cannot erase contradictory explicit metadata.
    outer = _authority(node)
    if len(node.nodes("ID", "AUTHORITY")) > 1 or outer not in (None, ("EPSG", "28992")):
        raise fail("uses a named authority outside bounded oblique stereographic support")
    for item in (base, conversion, methods[0], *base.nodes("DATUM", "ENSEMBLE")):
        if len(item.nodes("ID", "AUTHORITY")) > 1:
            raise fail("has multiple authorities in its oblique stereographic definition")
    if conversions and node.nodes("PARAMETER", "METHOD", "PROJECTION"):
        raise fail("has ambiguous projection parameters or methods outside its conversion")
    ellipsoids = []
    for datum in base.nodes("DATUM", "ENSEMBLE"):
        ellipsoids += datum.nodes("SPHEROID", "ELLIPSOID")
    if len(base.nodes("DATUM", "ENSEMBLE")) != 1 or len(ellipsoids) != 1:
        raise fail("needs one explicit datum and ellipsoid for oblique stereographic")
    ellipsoid = ellipsoids[0]
    if len(ellipsoid.nodes("ID", "AUTHORITY")) > 1:
        raise fail("has multiple oblique stereographic ellipsoid authorities")
    for item in (base, ellipsoid, *base.nodes("PRIMEM", "PRIMEMERIDIAN")):
        units = item.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")
        expected = ("UNIT", "LENGTHUNIT") if item is ellipsoid else ("UNIT", "ANGLEUNIT")
        if len(units) > 1 or any(unit.key not in expected or unit.number(0) is None or
                                  not math.isfinite(unit.number(0)) or unit.number(0) <= 0 for unit in units):
            raise fail("has invalid oblique stereographic base or ellipsoid units")
    if len(base.nodes("PRIMEM", "PRIMEMERIDIAN")) != 1 or _ellipsoid(base) is None:
        raise fail("needs a valid explicit ellipsoid and Greenwich meridian")
    if node.key == "PROJCS" and not base.nodes("UNIT", "ANGLEUNIT"):
        raise fail("needs an explicit WKT1 geographic angular unit")
    # The explicit DATUM is authoritative here. A display name such as
    # "WGS 84" must not overwrite an unknown donor's identity or warning.
    explicit_base = _Node(base.key, [_datum_name(base), *base.args[1:]])
    geographic = _geographic_from_wkt(explicit_base, label)
    if _squash(_datum_name(base)) in ("amersfoort", "damersfoort"):
        geographic = replace(geographic, datum="Amersfoort", datum_shift="unknown")
    _check_added_projection(geographic)
    prime = base.node("PRIMEM", "PRIMEMERIDIAN")
    if prime.number(0) != 0 or len(prime.nodes("ID", "AUTHORITY")) > 1 or _authority(prime) not in (None, ("EPSG", "8901")):
        raise fail("requires an unambiguous Greenwich prime meridian")
    ellipsoid_authority = _authority(ellipsoid)
    if ellipsoid_authority is not None:
        ellipsoid_name = ELLIPSOID_CODES.get(int(ellipsoid_authority[1])) if ellipsoid_authority[0] == "EPSG" and ellipsoid_authority[1].isdigit() else None
        expected = ELLIPSOIDS.get(ellipsoid_name)
        if expected is None or not (math.isclose(geographic.a, expected[0], rel_tol=1e-11) and
                                   math.isclose(geographic.f, expected[1], rel_tol=1e-11, abs_tol=1e-15)):
            raise fail("has an ellipsoid authority inconsistent with its explicit ellipsoid")
    datum_authority = _authority(base.node("DATUM", "ENSEMBLE"))
    if datum_authority is not None:
        datum_codes = {"6326": "WGS 84", "6269": "NAD83", "6258": "ETRS89", "6289": "Amersfoort"}
        if datum_authority[0] != "EPSG" or datum_codes.get(datum_authority[1]) != geographic.datum:
            raise fail("has a datum authority outside bounded oblique stereographic support")
    known = _datum(_datum_name(base))
    if geographic.datum == "Amersfoort" and (outer is not None or datum_authority == ("EPSG", "6289") or _authority(base) == ("EPSG", "4289")):
        known = ("Amersfoort", "Bessel 1841", "unknown")
    if known is not None:
        a, f = ELLIPSOIDS[known[1]]
        if not (math.isclose(geographic.a, a, rel_tol=1e-11) and math.isclose(geographic.f, f, rel_tol=1e-11, abs_tol=1e-15)):
            raise fail("has an ellipsoid inconsistent with its oblique stereographic datum")
    base_authority = _authority(base)
    if base_authority is not None:
        declared = from_epsg(base_authority[1], authority=base_authority[0])
        if not declared.geographic or declared.datum != geographic.datum or not (
                math.isclose(declared.a, geographic.a, rel_tol=1e-11) and
                math.isclose(declared.f, geographic.f, rel_tol=1e-11, abs_tol=1e-15)):
            raise fail("has a base CRS authority inconsistent with its explicit datum or ellipsoid")
    cs = node.node("CS")
    if cs is not None and (not cs.args or _squash(cs.args[0]) != "cartesian" or cs.number(0) != 2):
        raise fail("requires a two dimensional Cartesian coordinate system")
    axes = node.nodes("AXIS")
    if len(node.nodes("CS")) > 1 or axes and (len(axes) != 2 or any(len(axis.args) < 2 for axis in axes) or
                                             str(axes[0].args[1]).lower() != "east" or str(axes[1].args[1]).lower() != "north"):
        raise fail("requires easting then northing coordinate axes")
    for index, axis in enumerate(axes, 1):
        orders = axis.nodes("ORDER")
        if axis.nodes("MERIDIAN", "BEARING") or len(orders) > 1 or orders and orders[0].number(0) != index or len(axis.nodes("UNIT", "LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT")) > 1:
            raise fail("has ambiguous oblique stereographic axis order or units")
    base_cs = base.nodes("CS")
    if len(base_cs) > 1 or base_cs and (not base_cs[0].args or _squash(base_cs[0].args[0]) != "ellipsoidal" or base_cs[0].number(0) != 2):
        raise fail("needs a two dimensional ellipsoidal geographic base")
    base_axes = base.nodes("AXIS")
    if base_axes and (len(base_axes) != 2 or any(len(axis.args) < 2 for axis in base_axes) or
                      sorted(str(axis.args[1]).lower() for axis in base_axes) != ["east", "north"]):
        raise fail("has incompatible oblique stereographic geographic base axes")
    for index, axis in enumerate(base_axes, 1):
        units = axis.nodes("UNIT", "LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT")
        orders = axis.nodes("ORDER")
        if axis.nodes("MERIDIAN", "BEARING") or len(orders) > 1 or orders and orders[0].number(0) != index or len(units) > 1 or any(
                unit.key not in ("UNIT", "ANGLEUNIT") or unit.number(0) is None or
                not math.isclose(unit.number(0), math.pi/180, rel_tol=1e-12) for unit in units):
            raise fail("has ambiguous geographic base axes or angular units")
    linear, unit_name = _linear_unit(node)
    coordinate_units = node.nodes("UNIT", "LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT")
    coordinate_units += [unit for axis in axes for unit in axis.nodes("UNIT", "LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT")]
    if not coordinate_units or len(node.nodes("UNIT", "LENGTHUNIT", "ANGLEUNIT", "SCALEUNIT")) > 1 or any(
            unit.key not in ("UNIT", "LENGTHUNIT") or unit.number(0) is None or not math.isfinite(unit.number(0)) or
            unit.number(0) <= 0 or not math.isclose(unit.number(0), linear, rel_tol=1e-12) for unit in coordinate_units):
        raise fail("has missing or incompatible oblique stereographic coordinate units")
    definitions = {name: (key, code, dimension) for key, code, dimension, names in (
        ("lat0", "8801", "ANGLEUNIT", ("latitudeofnaturalorigin", "latitudeoforigin")),
        ("lon0", "8802", "ANGLEUNIT", ("longitudeofnaturalorigin", "centralmeridian")),
        ("k0", "8805", "SCALEUNIT", ("scalefactoratnaturalorigin", "scalefactor")),
        ("false_easting", "8806", "LENGTHUNIT", ("falseeasting",)),
        ("false_northing", "8807", "LENGTHUNIT", ("falsenorthing",))) for name in names}
    angular = math.pi / 180
    out = {}
    for parameter in conversion.nodes("PARAMETER"):
        definition = definitions.get(_squash(parameter.name))
        if definition is None:
            raise fail("uses unsupported oblique stereographic parameters")
        key, code, dimension = definition
        units = parameter.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")
        value = parameter.number(0)
        if key in out or value is None or not math.isfinite(value) or len(units) > 1 or len(parameter.nodes("ID", "AUTHORITY")) > 1:
            raise fail("has duplicate or invalid oblique stereographic parameters")
        if _authority(parameter) not in (None, ("EPSG", code)):
            raise fail("has an oblique stereographic parameter authority inconsistent with its name")
        if conversions and not units:
            raise fail("needs explicit WKT2 oblique stereographic parameter units")
        factor = angular if dimension == "ANGLEUNIT" else linear if dimension == "LENGTHUNIT" else 1.0
        if units:
            if _unit_key(units[0], parameter) != dimension or units[0].number(0) is None or not math.isfinite(units[0].number(0)) or units[0].number(0) <= 0:
                raise fail("has incompatible oblique stereographic parameter units")
            factor = units[0].number(0)
        out[key] = _to_degrees(value, factor) if dimension == "ANGLEUNIT" else value * factor
    if len(out) != 5:
        raise fail("does not say all five oblique stereographic parameters")
    result = CRS(name=_pretty(node.name), kind=OBLIQUE_STEREOGRAPHIC, datum=geographic.datum,
                 datum_shift=geographic.datum_shift, a=geographic.a, f=geographic.f,
                 unit=linear, unit_name=unit_name, **out)
    _oblique(result)
    if outer is not None:
        if conversions and _authority(conversion) not in (None, ("EPSG", "19914")):
            raise fail("has a conversion inconsistent with EPSG:28992")
        named = from_epsg(28992)
        fields = ("a", "f", "lat0", "lon0", "k0", "false_easting", "false_northing", "unit")
        if result.datum != named.datum or any(not math.isclose(getattr(result, key), getattr(named, key),
                rel_tol=1e-11, abs_tol=1e-11) for key in fields):
            raise fail("has a base, units or parameters inconsistent with EPSG:28992")
        return named
    return result


_LAEA_NAMES = ("lambertazimuthalequalarea",)
#: GDAL's Equirectangular, ESRI's Equidistant_Cylindrical and Plate_Carree,
#: and EPSG's method by its current (1028), spherical (1029) and deprecated
#: (9823, 9842) codes: PROJ evaluates all of them on the base's ellipsoid.
_EQC_NAMES = ("equirectangular", "equidistantcylindrical", "equidistantcylindricalspherical",
              "platecarree")
_EQC_IDS = (("EPSG", "1028"), ("EPSG", "1029"), ("EPSG", "9823"), ("EPSG", "9842"))
_HOTINE_NAMES = ("hotineobliquemercatorvariantb", "hotineobliquemercatorazimuthcenter",
                 "swissobliquecylindrical")
_LCC_1SP_NAMES = ("lambertconformalconic1sp", "lambertconicconformal1sp")
_LCC_2SP_NAMES = ("lambertconformalconic2sp", "lambertconicconformal2sp")


def _paris_meridian(base: _Node) -> Optional[float]:
    """The Greenwich longitude of a projected base's prime meridian: 0 for
    Greenwich, PARIS for Paris, None for any other.

    WKT 2 gives the meridian its own unit. WKT 1 as GDAL and ESRI write it
    gives Paris in degrees even when the base counts in grads (PROJ reads it
    the same way); EPSG's 2.5969213 grads is accepted too.
    """
    primem = base.node("PRIMEM", "PRIMEMERIDIAN")
    value = primem.number(0) if primem is not None else None
    if not value:
        return 0.0
    unit = primem.node("ANGLEUNIT", "UNIT")
    if _squash(primem.name) != "paris" or not math.isfinite(value):
        return None
    if unit is not None and unit.number(0):
        degrees = _to_degrees(value, unit.number(0))
    else:
        base_unit = base.node("UNIT", "ANGLEUNIT")
        grads = base_unit is not None and base_unit.number(0) is not None \
            and math.isclose(base_unit.number(0), math.pi / 200, rel_tol=1e-12)
        degrees = value * 0.9 if grads and math.isclose(value, 2.5969213, abs_tol=1e-9) else value
    return PARIS if math.isclose(degrees, PARIS, abs_tol=1e-8) else None


_UTM_NAME = re.compile(r"(?i)utm[\s_]*zone[\s_]*(\d{1,2})\s*([ns])?(?![a-z])")
_UTM_HEMISPHERE = re.compile(r"(?i)utm[\s_]*zone[\s_]*\d{1,2}[\s_,]*(north|south)")
_MGA_NAME = re.compile(r"(?i)mga[\s_]*zone[\s_]*(\d{1,2})")
_WEB_MERCATOR_NAME = re.compile(
    r"(?i)pseudo[\s_-]*mercator|web[\s_-]*mercator|popular[\s_]*visuali[sz]ation"
    r"|google[\s_]*maps[\s_]*global[\s_]*mercator|mercator[\s_]*auxiliary[\s_]*sphere")


def _projected_from_wkt(node: _Node, label: str) -> CRS:
    if _declares_oblique(node):
        return _oblique_from_wkt(node, label)
    name = node.name
    base = node.node("GEOGCS", "BASEGEOGCRS", "BASEGEODCRS", "GEODCRS", "GEOGCRS")
    conversion = node.node("CONVERSION", "DERIVINGCONVERSION")
    method_node = (conversion.node("METHOD", "PROJECTION") if conversion is not None
                   else node.node("PROJECTION", "METHOD"))
    method = _squash(method_node.name) if method_node is not None else ""
    method_id = _authority(method_node) if method_node is not None else None
    prime = 0.0
    if base is not None and (method in (*_LCC_1SP_NAMES, *_LCC_2SP_NAMES, "lambertconformalconic")
                             or method_id in (("EPSG", "9801"), ("EPSG", "9802"))):
        # The NTF Lambert zones count from Paris in grads. Their parameters
        # are converted by the base's unit below; the datum is read without
        # the meridian and unit, which _geographic_from_wkt would refuse.
        prime = _paris_meridian(base)
    if base is None:
        geographic = None
    elif prime:
        geographic = _geographic_from_wkt(_Node(base.key, [
            arg for arg in base.args if not (isinstance(arg, _Node) and arg.key in (
                "PRIMEM", "PRIMEMERIDIAN", "UNIT", "ANGLEUNIT"))]), label)
    else:
        geographic = _geographic_from_wkt(base, label)
    if geographic is None:
        known = _datum(name)
        if known is not None:
            a, f = ELLIPSOIDS[known[1]]
            geographic = CRS(name=known[0], datum=known[0], datum_shift=known[2], a=a, f=f)
    linear, unit_name = _linear_unit(node)
    angular = math.pi / 180.0
    if base is not None:
        unit = base.node("UNIT", "ANGLEUNIT")
        if unit is not None and unit.number(0):
            angular = unit.number(0)
    parameters = _parameters(node, conversion, linear, angular)
    pretty = _pretty(name) or "an unnamed projection"
    if method == "stereographic" and method_id is None \
            and abs(_parameter(parameters, "lat0", 0.0)) == 90:
        # ESRI's Stereographic centred on a pole (UPS, ESRI:102018/102021) is
        # polar stereographic variant A: a pole origin and a scale factor.
        method = "polarstereographicvarianta"
    supported_names = {
        ("EPSG", "9810"): ("polarstereographic", "polarstereographicvarianta",
                            "stereographicnorthpole", "stereographicsouthpole"),
        ("EPSG", "9829"): ("polarstereographic", "polarstereographicvariantb",
                            "stereographicnorthpole", "stereographicsouthpole"),
        ("EPSG", "9830"): ("polarstereographicvariantc",),
        ("EPSG", "9822"): ("albers", "albersequalarea", "albersconicequalarea"),
        ("EPSG", "9820"): _LAEA_NAMES,
        ("EPSG", "9815"): _HOTINE_NAMES[:2],
        ("EPSG", "9814"): _HOTINE_NAMES[2:],
    }
    if method_id in supported_names and method not in supported_names[method_id]:
        raise CRSError(label, "has a projection method name inconsistent with its method authority")
    lcc_1sp = (method in _LCC_1SP_NAMES or method_id == ("EPSG", "9801") or (
        method == "lambertconformalconic" and method_id is None and _parameter(parameters, "k0") is not None))
    added = {"laea": method in _LAEA_NAMES or method_id == ("EPSG", "9820"),
             "hotine": method in _HOTINE_NAMES or method_id in (("EPSG", "9815"), ("EPSG", "9814")),
             "lcc1sp": lcc_1sp and method not in _LCC_2SP_NAMES}
    if "polarstereographic" in method or method in ("stereographicnorthpole", "stereographicsouthpole",
                                                   "albers", "albersequalarea", "albersconicequalarea") \
            or method_id in (("EPSG", "9810"), ("EPSG", "9829"), ("EPSG", "9830"), ("EPSG", "9822")) \
            or any(added.values()):
        units = node.nodes("UNIT", "LENGTHUNIT")
        units += [unit for axis in node.nodes("AXIS") for unit in axis.nodes("UNIT", "LENGTHUNIT")]
        units += [unit for parameter in (conversion or node).nodes("PARAMETER")
                  for unit in parameter.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")]
        if any(unit.number(0) is None or not math.isfinite(unit.number(0)) or unit.number(0) <= 0
               for unit in units):
            raise CRSError(label, "has an invalid projection parameter or coordinate unit")
        polar = method_id in (("EPSG", "9810"), ("EPSG", "9829"), ("EPSG", "9830")) or "stereographic" in method
        allowed = ({"lon0", "lat0", "false_easting", "false_northing"} | (
            {"azimuth", "grid_angle", "k0"} if added["hotine"] else {"lat1", "k0"} if added["lcc1sp"]
            else set())) if any(added.values()) else None
        _validate_added_wkt_parameters(node, conversion, linear, angular, polar, allowed)
        if base is not None and _ellipsoid(base) is None and _datum(_datum_name(base), base.name) is None:
            raise CRSError(label, "names no known datum or explicit ellipsoid for its projection")
    # A conflicting ID must not route a named new projection through an older
    # method branch and silently use different mathematics.
    if method in ("albers", "albersequalarea", "albersconicequalarea") and method_id not in (None, ("EPSG", "9822")):
        raise CRSError(label, "declares an Albers method other than supported EPSG:9822")
    if method in ("polarstereographic", "polarstereographicvarianta", "polarstereographicvariantb",
                  "stereographicnorthpole", "stereographicsouthpole") and method_id not in (None, ("EPSG", "9810"), ("EPSG", "9829")):
        raise CRSError(label, "declares an unsupported polar stereographic variant")
    if method == "polarstereographicvariantc" and method_id not in (None, ("EPSG", "9830")):
        raise CRSError(label, "declares a polar variant C method inconsistent with its authority")
    if method in _LAEA_NAMES and method_id not in (None, ("EPSG", "9820")):
        raise CRSError(label, "declares a Lambert azimuthal method other than supported EPSG:9820")
    if method in _HOTINE_NAMES and method_id not in (None, ("EPSG", "9815"), ("EPSG", "9814")):
        raise CRSError(label, "declares an oblique Mercator method other than supported EPSG:9815")

    def need_ellipsoid() -> CRS:
        if geographic is None:
            raise CRSError(label, "names no datum or ellipsoid, so its metres cannot be "
                                  "turned into degrees")
        return geographic

    common = dict(name=pretty, code="", unit=linear, unit_name=unit_name)
    if method == "polarstereographicvariantc" or method_id == ("EPSG", "9830"):
        base_crs = need_ellipsoid()
        required = _polar_c_parameters(node, conversion, parameters, linear, method_node, base)
        result = CRS(kind=POLAR_STEREOGRAPHIC, datum=base_crs.datum,
                     datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                     lat0=math.copysign(90, required["lat_ts"]), polar_false_origin=True,
                     **required, **common)
        _polar(result)
        return result
    tm_ids = {("EPSG", "9807")}
    if method in ("transversemercator", "gausskruger", "transversemercatorcomplex",
                  "gaussboagaz") or (method_id in tm_ids):
        lon0 = _parameter(parameters, "lon0")
        if lon0 is None:
            raise CRSError(label, "does not say its central meridian")
        base_crs = need_ellipsoid()
        return CRS(kind=TRANSVERSE_MERCATOR, datum=base_crs.datum,
                   datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                   lon0=lon0, lat0=_parameter(parameters, "lat0", 0.0),
                   k0=_parameter(parameters, "k0", 1.0),
                   false_easting=_parameter(parameters, "false_easting", 0.0),
                   false_northing=_parameter(parameters, "false_northing", 0.0),
                   **common)
    extension = node.node("EXTENSION")
    proj4 = " ".join(str(arg) for arg in extension.args) if extension is not None else ""
    sphere = geographic is not None and geographic.f == 0.0 and abs(geographic.a - WGS84_A) < 1e-6
    if method in ("mercatorauxiliarysphere", "popularvisualisationpseudomercator",
                  "popularvisualizationpseudomercator") or method_id == ("EPSG", "1024") or (
            method in ("mercator", "mercator1sp", "mercatorvarianta")
            and (_WEB_MERCATOR_NAME.search(name) or sphere
                 or ("+nadgrids=@null" in proj4 and "+a=6378137" in proj4))):
        if parameters.get("auxiliaryspheretype", 0.0) not in (0.0,):
            raise CRSError(f"{label} (a Mercator on an auxiliary sphere of type "
                           f"{parameters['auxiliaryspheretype']:g})")
        return CRS(kind=WEB_MERCATOR, a=WGS84_A, f=0.0,
                   lon0=_parameter(parameters, "lon0", 0.0),
                   false_easting=_parameter(parameters, "false_easting", 0.0),
                   false_northing=_parameter(parameters, "false_northing", 0.0),
                   **common)
    if method in ("mercator", "mercator1sp", "mercatorvarianta", "mercator2sp", "mercatorvariantb") \
            or method_id in (("EPSG", "9804"), ("EPSG", "9805")):
        base_crs = need_ellipsoid()
        variant_a = method in ("mercator1sp", "mercatorvarianta") or method_id == ("EPSG", "9804")
        variant_b = method in ("mercator2sp", "mercatorvariantb") or method_id == ("EPSG", "9805")
        parallel = _parameter(parameters, "lat1", _parameter(parameters, "lat_ts"))
        scale = _parameter(parameters, "k0")
        if _parameter(parameters, "lat2") is not None or (variant_a and parallel is not None):
            raise CRSError(label, "combines a scale-factor Mercator with standard-parallel parameters")
        if variant_b and parallel is None:
            raise CRSError(label, "does not say its Mercator standard-parallel latitude")
        if _parameter(parameters, "lat0", 0.0) != 0:
            raise CRSError(label, "has a non-equatorial Mercator origin")
        if parallel is not None:
            # Variant B (EPSG 9805), which ESRI's plain Mercator is: its
            # standard parallel fixes the scale on the equator exactly,
            # k0 = cos(phi1) / sqrt(1 - e^2 sin^2 phi1) (IOGP GN7-2 3.5.1).
            if not math.isfinite(parallel) or abs(parallel) >= 90:
                raise CRSError(label, "has an invalid Mercator standard-parallel latitude")
            phi = math.radians(parallel)
            e2 = base_crs.f * (2 - base_crs.f)
            from_parallel = math.cos(phi) / math.sqrt(1 - e2 * math.sin(phi) ** 2)
            if scale is not None and not math.isclose(scale, from_parallel, rel_tol=1e-12):
                raise CRSError(label, "gives a Mercator scale factor that disagrees with its "
                                      "standard-parallel latitude")
            scale = from_parallel
        scale = 1.0 if scale is None else scale
        if not math.isfinite(scale) or scale <= 0:
            raise CRSError(label, "has an invalid scale factor")
        return CRS(kind=MERCATOR, datum=base_crs.datum, datum_shift=base_crs.datum_shift,
                   a=base_crs.a, f=base_crs.f, k0=scale,
                   lon0=_parameter(parameters, "lon0", 0.0),
                   false_easting=_parameter(parameters, "false_easting", 0.0),
                   false_northing=_parameter(parameters, "false_northing", 0.0), **common)
    if method in (*_LCC_1SP_NAMES, *_LCC_2SP_NAMES, "lambertconformalconic") \
            or method_id in (("EPSG", "9801"), ("EPSG", "9802")):
        base_crs = need_ellipsoid()
        if method in _LCC_2SP_NAMES and method_id not in (None, ("EPSG", "9802")):
            raise CRSError(label, "declares a Lambert method other than supported EPSG:9802")
        if method in _LCC_1SP_NAMES and method_id not in (None, ("EPSG", "9801")):
            raise CRSError(label, "declares a Lambert method other than supported EPSG:9801")
        if method_id not in (None, ("EPSG", "9801"), ("EPSG", "9802")):
            raise CRSError(label, "declares a Lambert method other than supported EPSG:9801 or 9802")
        lon0 = _parameter(parameters, "lon0")
        common_lcc = dict(kind=LAMBERT_CONFORMAL_CONIC, datum=base_crs.datum,
                          datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                          lon0=None if lon0 is None else lon0 + prime,
                          false_easting=_parameter(parameters, "false_easting", 0.0),
                          false_northing=_parameter(parameters, "false_northing", 0.0), **common)
        if added["lcc1sp"]:
            # 1SP (EPSG 9801), and ESRI's Lambert_Conformal_Conic with a scale
            # factor: one standard parallel, which is the origin's latitude.
            if any(("scale" in name or "scaling" in name) and name not in TM_PARAMETERS["k0"]
                   for name in parameters):
                raise CRSError(label, "uses Lambert scale parameters that are not supported yet")
            lat0, lat1 = _parameter(parameters, "lat0"), _parameter(parameters, "lat1")
            if lat0 is None or lon0 is None:
                raise CRSError(label, "does not say its Lambert origin")
            if lat1 is not None and not math.isclose(lat1, lat0, rel_tol=1e-12, abs_tol=1e-12):
                raise CRSError(label, "gives a one-parallel Lambert a standard parallel away "
                                      "from its origin, which is not supported yet")
            result = CRS(lat0=lat0, lat1=lat0, lat2=lat0, k0=_parameter(parameters, "k0", 1.0),
                         **common_lcc)
            _lcc(result)
            return result
        if any("scale" in name or "scaling" in name for name in parameters):
            raise CRSError(label, "uses Lambert scale parameters that are not supported yet")
        required = {key: _parameter(parameters, key) for key in ("lat0", "lat1", "lat2")}
        if lon0 is None or any(value is None for value in required.values()):
            raise CRSError(label, "does not say both standard parallels and its origin")
        result = CRS(**required, **common_lcc)
        _lcc(result)
        return result
    if added["laea"]:
        base_crs = need_ellipsoid()
        required = {key: _parameter(parameters, key) for key in ("lon0", "lat0")}
        if any(value is None for value in required.values()):
            raise CRSError(label, "does not say its Lambert azimuthal origin")
        result = CRS(kind=LAMBERT_AZIMUTHAL_EQUAL_AREA, datum=base_crs.datum,
                     datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                     false_easting=_parameter(parameters, "false_easting", 0.0),
                     false_northing=_parameter(parameters, "false_northing", 0.0),
                     **required, **common)
        _laea(result)
        return result
    if added["hotine"]:
        base_crs = need_ellipsoid()
        # GDAL's Swiss Oblique Cylindrical is variant B with both angles 90
        # degrees; ESRI's Azimuth_Center leaves the grid angle equal to the
        # azimuth (PROJ reads both so).
        swiss = method == "swissobliquecylindrical" or method_id == ("EPSG", "9814")
        azimuth = _parameter(parameters, "azimuth", 90.0 if swiss else None)
        grid_angle = _parameter(parameters, "grid_angle", azimuth)
        required = {key: _parameter(parameters, key) for key in ("lon0", "lat0")}
        if azimuth is None or any(value is None for value in required.values()):
            raise CRSError(label, "does not say its oblique Mercator centre and azimuth")
        if swiss and (azimuth != 90 or grid_angle != 90):
            raise CRSError(label, "gives the Swiss projection an azimuth other than 90 degrees")
        result = CRS(kind=OBLIQUE_MERCATOR, datum=base_crs.datum,
                     datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                     azimuth=azimuth, grid_angle=grid_angle, k0=_parameter(parameters, "k0", 1.0),
                     false_easting=_parameter(parameters, "false_easting", 0.0),
                     false_northing=_parameter(parameters, "false_northing", 0.0),
                     **required, **common)
        _hotine(result)
        return result
    if method in ("polarstereographic", "polarstereographicvarianta", "polarstereographicvariantb",
                  "stereographicnorthpole", "stereographicsouthpole") or method_id in (("EPSG", "9810"), ("EPSG", "9829")):
        base_crs = need_ellipsoid()
        if method_id is not None and method_id not in (("EPSG", "9810"), ("EPSG", "9829")):
            raise CRSError(label, "declares an unsupported polar stereographic variant")
        if _parameter(parameters, "lat2") is not None:
            raise CRSError(label, "uses unsupported polar second-parallel parameters")
        if any(("scale" in key or "scaling" in key) and key not in TM_PARAMETERS["k0"]
               for key in parameters):
            raise CRSError(label, "uses unsupported polar scale parameters")
        lat0 = _parameter(parameters, "lat0")
        lat_ts = _parameter(parameters, "lat_ts", _parameter(parameters, "lat1"))
        scale = _parameter(parameters, "k0")
        variant_a = method_id == ("EPSG", "9810") or method == "polarstereographicvarianta"
        variant_b = method_id == ("EPSG", "9829") or method == "polarstereographicvariantb"
        # GDAL WKT1 uses latitude_of_origin for variant B's true-scale latitude.
        if not variant_a and not variant_b and lat_ts is None and lat0 is not None and abs(lat0) != 90:
            lat_ts, lat0 = lat0, math.copysign(90, lat0)
        if variant_a and lat_ts is not None:
            raise CRSError(label, "combines polar variant A and standard-parallel parameters")
        if variant_b and lat_ts is None:
            raise CRSError(label, "does not say its polar standard parallel")
        if lat_ts is not None:
            if scale is not None and scale != 1:
                raise CRSError(label, "combines polar standard-parallel and scale parameters")
            if lat0 is None:
                lat0 = math.copysign(90, lat_ts)
        elif scale is None:
            raise CRSError(label, "does not say its polar scale factor")
        lon0 = _parameter(parameters, "lon0")
        if lat0 is None or lon0 is None:
            raise CRSError(label, "does not say its polar origin")
        result = CRS(kind=POLAR_STEREOGRAPHIC, datum=base_crs.datum,
                     datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                     lat0=lat0, lon0=lon0, lat_ts=lat_ts, k0=scale if scale is not None else 1,
                     false_easting=_parameter(parameters, "false_easting", 0.0),
                     false_northing=_parameter(parameters, "false_northing", 0.0), **common)
        _polar(result)
        return result
    if method in ("albers", "albersequalarea", "albersconicequalarea") or method_id == ("EPSG", "9822"):
        base_crs = need_ellipsoid()
        if method_id is not None and method_id != ("EPSG", "9822"):
            raise CRSError(label, "declares an Albers method other than supported EPSG:9822")
        if any("scale" in name or "scaling" in name for name in parameters):
            raise CRSError(label, "uses unsupported Albers scale parameters")
        if _parameter(parameters, "lat_ts") is not None:
            raise CRSError(label, "uses unsupported Albers true-scale latitude parameters")
        required = {key: _parameter(parameters, key) for key in ("lon0", "lat0", "lat1", "lat2")}
        if any(value is None for value in required.values()):
            raise CRSError(label, "does not say both Albers parallels and its origin")
        result = CRS(kind=ALBERS_EQUAL_AREA, datum=base_crs.datum,
                     datum_shift=base_crs.datum_shift, a=base_crs.a, f=base_crs.f,
                     false_easting=_parameter(parameters, "false_easting", 0.0),
                     false_northing=_parameter(parameters, "false_northing", 0.0), **required, **common)
        _albers(result)
        return result
    if method in _EQC_NAMES or method_id in _EQC_IDS or method == "robinson":
        base_crs = need_ellipsoid()
        robinson = method == "robinson"
        if robinson and method_id is not None:
            raise CRSError(label, "declares a Robinson method with an authority CartoVox does not know")
        if not robinson and method_id not in (None, *_EQC_IDS):
            raise CRSError(label, "declares an equidistant cylindrical method other than EPSG:1028")
        _validate_added_wkt_parameters(node, conversion, linear, angular, False, {
            "lon0", "false_easting", "false_northing"} | (set() if robinson else {"lat0", "lat1", "lat_ts"}))
        result = CRS(kind=ROBINSON if robinson else EQUIDISTANT_CYLINDRICAL,
                     datum=base_crs.datum, datum_shift=base_crs.datum_shift,
                     a=base_crs.a, f=base_crs.f,
                     lon0=_parameter(parameters, "lon0", 0.0),
                     lat0=0.0 if robinson else _parameter(parameters, "lat0", 0.0),
                     lat_ts=None if robinson else _parameter(
                         parameters, "lat1", _parameter(parameters, "lat_ts", 0.0)),
                     false_easting=_parameter(parameters, "false_easting", 0.0),
                     false_northing=_parameter(parameters, "false_northing", 0.0), **common)
        _check_added_projection(result)
        if not robinson:
            _eqc(result)
        return result
    if method:
        what = _pretty(method_node.name) if method_node is not None else method
        raise CRSError(f"{label} (a {what} projection)")
    # No method at all: a bare name. Only the two whose names fix every
    # parameter are read from it.
    if _WEB_MERCATOR_NAME.search(name):
        return replace(web_mercator("", pretty), unit=linear, unit_name=unit_name)
    utm, mga = _UTM_NAME.search(name), _MGA_NAME.search(name)
    if utm or mga:
        zone = int((utm or mga).group(1))
        hemisphere = (utm.group(2) if utm else "S") or ""
        if not hemisphere:
            word = _UTM_HEMISPHERE.search(name)
            hemisphere = word.group(1)[0] if word else ""
        if not 1 <= zone <= 60 or not hemisphere:
            raise CRSError(label, "does not say which UTM zone and hemisphere it is")
        base_crs = need_ellipsoid()
        crs = _utm(zone, hemisphere.upper() == "S", base_crs.datum, "WGS 84",
                   base_crs.datum_shift, "", pretty)
        return replace(crs, a=base_crs.a, f=base_crs.f, unit=linear, unit_name=unit_name)
    raise CRSError(label, "does not say which projection it uses")


def _amersfoort_wkt(node):
    """Validate redundant EPSG:4289 metadata before using the named base."""
    fail = lambda why: CRSError("EPSG:4289", why)
    if node.key not in GEOGRAPHIC_KEYS or len(node.nodes("ID", "AUTHORITY")) != 1:
        raise fail("does not unambiguously declare a geographic Amersfoort base")
    named = from_epsg(4289)
    def walk(item):
        for child in item.nodes():
            if child.key in ("TOWGS84", "EXTENSION", "PARAMETERFILE", "CONVERSION", "DERIVINGCONVERSION"):
                raise fail("uses unsupported Amersfoort transformation metadata")
            if child.key in ("ID", "AUTHORITY") and (len(child.args) < 2 or
                    isinstance(child.args[1], float) and not child.args[1].is_integer()):
                raise fail("has an invalid Amersfoort authority identifier")
            walk(child)
    walk(node)
    datums = node.nodes("DATUM", "ENSEMBLE")
    if len(datums) != 1 or _squash(datums[0].name) not in ("amersfoort", "damersfoort") or _authority(datums[0]) not in (None, ("EPSG", "6289")) or len(datums[0].nodes("ID", "AUTHORITY")) > 1:
        raise fail("has a datum inconsistent with its Amersfoort authority")
    ellipsoids = datums[0].nodes("ELLIPSOID", "SPHEROID")
    if len(ellipsoids) != 1 or _authority(ellipsoids[0]) not in (None, ("EPSG", "7004")) or len(ellipsoids[0].nodes("ID", "AUTHORITY")) > 1:
        raise fail("needs one consistent Bessel 1841 ellipsoid")
    dimensions = _ellipsoid(node)
    if dimensions is None or not (_same_geokey_number(dimensions[0], named.a) and _same_geokey_number(dimensions[1], named.f)):
        raise fail("has ellipsoid dimensions inconsistent with Amersfoort")
    prime = node.nodes("PRIMEM", "PRIMEMERIDIAN")
    if len(prime) != 1 or prime[0].number(0) != 0 or _authority(prime[0]) not in (None, ("EPSG", "8901")) or len(prime[0].nodes("ID", "AUTHORITY")) > 1:
        raise fail("needs an unambiguous Greenwich prime meridian")
    for item, dimension, factor, authorities in ((node, "ANGLEUNIT", math.pi/180, ("9102", "9122")),
            (prime[0], "ANGLEUNIT", math.pi/180, ("9102", "9122")),
            (ellipsoids[0], "LENGTHUNIT", 1, ("9001",))):
        units = item.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")
        if len(units) > 1 or any(unit.key not in ("UNIT", dimension) or not _same_geokey_number(unit.number(0), factor) or
                len(unit.nodes("ID", "AUTHORITY")) > 1 or _authority(unit) not in (None, *[("EPSG", code) for code in authorities]) for unit in units):
            raise fail("has units inconsistent with its Amersfoort authority")
    cs = node.nodes("CS")
    if len(cs) > 1 or cs and (not cs[0].args or _squash(cs[0].args[0]) != "ellipsoidal" or cs[0].number(0) != 2):
        raise fail("needs a two dimensional ellipsoidal Amersfoort base")
    axes = node.nodes("AXIS")
    if axes and (len(axes) != 2 or any(len(axis.args) < 2 for axis in axes) or
                 sorted(str(axis.args[1]).lower() for axis in axes) != ["east", "north"]):
        raise fail("has incompatible Amersfoort geographic axes")
    for index, axis in enumerate(axes, 1):
        orders = axis.nodes("ORDER")
        units = axis.nodes("UNIT", "ANGLEUNIT", "LENGTHUNIT", "SCALEUNIT")
        if axis.nodes("MERIDIAN", "BEARING") or len(orders) > 1 or orders and orders[0].number(0) != index or len(units) > 1 or any(
                unit.key not in ("UNIT", "ANGLEUNIT") or not _same_geokey_number(unit.number(0), math.pi/180) or
                len(unit.nodes("ID", "AUTHORITY")) > 1 or _authority(unit) not in (None, ("EPSG", "9102"), ("EPSG", "9122")) for unit in units):
            raise fail("has ambiguous Amersfoort axis order or units")
    _geographic_from_wkt(node, "EPSG:4289")
    return named


def from_wkt(text: str) -> CRS:
    """A supported system from WKT (a ``.prj``), or CRSError.

    An EPSG authority code is read first; then the projection method and
    its parameters; then, for a WKT that has neither, a name that fixes
    every parameter (a UTM zone, Web Mercator).
    """
    node = _parse_wkt(text)
    if node.key in ("BOUNDCRS", "COMPD_CS", "COMPOUNDCRS"):
        def added_authority(item):
            return _authority(item) in (("EPSG", "28992"), ("EPSG", "4289")) or any(added_authority(child) for child in item.nodes())
        if added_authority(node):
            raise CRSError("Amersfoort / RD New", "requires an unbound horizontal WKT definition")
    if _authority(node) == ("EPSG", "4289"):
        return _amersfoort_wkt(node)
    if _authority(node) == ("EPSG", "28992"):
        if node.key not in PROJECTED_KEYS:
            raise CRSError("EPSG:28992", "requires an unbound projected WKT definition")
        # Full explicit metadata must be checked even if its method is wrong.
        return _oblique_from_wkt(node, "EPSG:28992")
    if _declares_oblique(node):
        if node.key not in PROJECTED_KEYS:
            raise CRSError(_pretty(node.name) or "oblique stereographic", "requires an explicit unbound projected WKT definition")
        return _oblique_from_wkt(node, _pretty(node.name) or "oblique stereographic")
    if node.key in ("COMPD_CS", "COMPOUNDCRS"):
        horizontal = node.nodes(*PROJECTED_KEYS, *GEOGRAPHIC_KEYS)
        if not horizontal:
            raise CRSError(_pretty(node.name) or "a compound system",
                           "has no horizontal part CartoVox can read")
        node = horizontal[0]
    if node.key == "BOUNDCRS":
        source = node.node("SOURCECRS")
        inner = source.nodes()[0] if source is not None and source.nodes() else None
        if inner is None:
            raise CRSError("a bound coordinate system", "has no source system")
        node = inner
    authority = _authority(node)
    name = _pretty(node.name)
    label = name or "an unnamed coordinate system"
    refusal: Optional[CRSError] = None
    if authority and authority[0] in ("EPSG", "ESRI"):
        code = f"{authority[0]}:{authority[1]}"
        label = f"{code} ({name})" if name else code
        try:
            named = from_epsg(authority[1], name=node.name, authority=authority[0])
        except CRSError as exc:
            refusal = exc
        else:
            conversion = node.node("CONVERSION", "DERIVINGCONVERSION")
            method = conversion.node("METHOD", "PROJECTION") if conversion is not None else node.node("METHOD", "PROJECTION")
            declares_c = method is not None and (_squash(method.name) == "polarstereographicvariantc"
                                                  or _authority(method) == ("EPSG", "9830"))
            national = authority[0] == "EPSG" and int(authority[1]) in NATIONAL_CODES
            if (named.kind in (POLAR_STEREOGRAPHIC, ALBERS_EQUAL_AREA, EQUIDISTANT_CYLINDRICAL,
                               ROBINSON) or declares_c or national) \
                    and node.key in PROJECTED_KEYS \
                    and (node.node("CONVERSION", "DERIVINGCONVERSION", "PROJECTION", "METHOD") is not None):
                # These bounded codes do not excuse a contradictory explicit
                # method/definition. Otherwise an Albers file labelled 3413
                # would be inverted as polar stereographic without warning.
                explicit = _projected_from_wkt(node, label)
                fields = ("a", "f", "lon0", "lat0", "k0", "lat1", "lat2", "lat_ts",
                          "false_easting", "false_northing", "unit", "polar_false_origin",
                          "azimuth", "grid_angle")
                matches = explicit.kind == named.kind
                if named.polar_false_origin:
                    matches &= (explicit.datum == named.datum and
                                explicit.datum_shift == named.datum_shift)
                for key in fields:
                    first, second = getattr(explicit, key), getattr(named, key)
                    matches &= (first is second if first is None or second is None else
                                math.isclose(first, second, rel_tol=1e-11, abs_tol=1e-11))
                if not matches:
                    raise CRSError(label, "has projection parameters or a method inconsistent with its authority code")
            return named
    try:
        if node.key in PROJECTED_KEYS:
            crs = _projected_from_wkt(node, label)
        elif node.key in GEOGRAPHIC_KEYS:
            crs = _geographic_from_wkt(node, label)
        else:
            raise CRSError(label if label != "an unnamed coordinate system"
                           else f"a {node.key} system", "is not a map projection CartoVox reads")
    except CRSError:
        if refusal is not None:
            raise refusal from None
        raise
    if authority and crs.code == "":
        crs = replace(crs, code=f"{authority[0]}:{authority[1]}")
    return crs


# ---------------------------------------------------------------------------
# GeoTIFF GeoKeys
# ---------------------------------------------------------------------------

GEOKEY_DIRECTORY, GEOKEY_DOUBLES, GEOKEY_ASCII = 34735, 34736, 34737
USER_DEFINED = 32767
LINEAR_UNITS = {9001: (1.0, "metre"), 9002: (0.3048, "foot"),
                9003: (1200 / 3937, "US survey foot")}
DEGREE = 9102


def _geokey_doubles(tags: Mapping[int, Any]) -> Tuple[Any, ...]:
    """GeoDoubleParams as a tuple: Pillow gives a one-value tag as a bare float."""
    raw = tags.get(GEOKEY_DOUBLES)
    if raw is None:
        return ()
    return (raw,) if isinstance(raw, (int, float)) else tuple(raw)


def geokeys(tags: Mapping[int, Any]) -> Optional[Dict[int, Any]]:
    """The GeoKey directory as {key: value}, or None when there is none."""
    directory = tags.get(GEOKEY_DIRECTORY) if tags else None
    if not directory:
        return None
    try:
        values = [int(v) for v in directory]
    except (TypeError, ValueError):
        raise CRSError("a GeoTIFF key directory CartoVox cannot read", "is not readable",
                       unreadable=True) from None
    if len(values) < 4:
        return None
    doubles = _geokey_doubles(tags)
    ascii_params = tags.get(GEOKEY_ASCII) or ""
    if isinstance(ascii_params, bytes):
        ascii_params = ascii_params.decode("latin-1")
    if isinstance(ascii_params, (tuple, list)):
        ascii_params = "".join(str(part) for part in ascii_params)
    keys: Dict[int, Any] = {}
    for start in range(4, min(len(values), 4 + 4 * values[3]) - 3, 4):
        key, location, count, offset = values[start:start + 4]
        if location == 0:
            keys[key] = offset
        elif location == GEOKEY_DOUBLES:
            chunk = doubles[offset:offset + count]
            keys[key] = float(chunk[0]) if count == 1 and chunk else tuple(map(float, chunk))
        elif location == GEOKEY_ASCII:
            keys[key] = str(ascii_params)[offset:offset + count].rstrip("|\x00").strip()
    return keys


def from_geokeys(tags: Mapping[int, Any]) -> Optional[CRS]:
    """The system a GeoTIFF's GeoKeys name, None if it names none, or CRSError.

    EPSG codes in GeographicTypeGeoKey (2048) and ProjectedCSTypeGeoKey
    (3072), and user-defined systems when they are simple: a UTM zone by
    ProjectionGeoKey (3074), or a Transverse Mercator by its parameters.
    """
    if tags and tags.get(GEOKEY_DIRECTORY) and _raw_oblique_geokey_declaration(tags):
        _unique_oblique_geokeys(tags)
    keys = geokeys(tags)
    if not keys:
        return None
    model = keys.get(1024)
    projected = keys.get(3072)
    geographic = keys.get(2048)
    citation = str(keys.get(3073) or keys.get(1026) or "")
    if projected == 28992 or geographic == 4289 or keys.get(3075) == 16 or keys.get(3074) == 19914:
        _unique_oblique_geokeys(tags)
        if geographic == 4289 and projected not in (None, USER_DEFINED, 28992):
            raise CRSError("Amersfoort", "has a base CRS inconsistent with its projected authority")
        if projected == 28992 and model not in (None, 1):
            raise CRSError("EPSG:28992", "has an incompatible GeoTIFF model")
        if keys.get(3075) == 16 and (model not in (None, 1) or projected not in (None, USER_DEFINED, 28992)):
            raise CRSError("oblique stereographic", "has an incompatible GeoTIFF model or projected authority")
        if keys.get(3074) == 19914 and (model not in (None, 1) or projected not in (None, USER_DEFINED, 28992)):
            raise CRSError("RD New conversion EPSG:19914", "has an incompatible GeoTIFF model or projected authority")
    if model == 3:
        raise CRSError("an Earth-centred X, Y, Z system", "is not a map projection")
    if model == 1 or (model is None and (projected or keys.get(3075) == 16 or keys.get(3074) == 19914)):
        if projected and projected != USER_DEFINED:
            named = from_epsg(projected, name=citation)
            if projected in NATIONAL_CODES:
                _validate_national_geokeys(keys, named, projected)
            if named.kind == OBLIQUE_STEREOGRAPHIC:
                return _oblique_geokeys(keys, citation, named)
            if named.polar_false_origin:
                # A named C CRS cannot silently discard contradictory GeoKeys.
                _validate_polar_c_geokeys(keys, named)
                if keys.get(2048) not in (None, 4636):
                    raise CRSError(named.label, "has a base CRS inconsistent with its authority code")
                if keys.get(3074) not in (None, 19983):
                    raise CRSError(named.label, "has a conversion inconsistent with its authority code")
                if keys.get(3076) not in (None, 9001):
                    raise CRSError(named.label, "has coordinate units inconsistent with its authority code")
                if 3077 in keys and not _same_geokey_number(keys[3077], 1):
                    raise CRSError(named.label, "has coordinate units inconsistent with its authority code")
                for key, expected in ((2050, 6636), (2056, 7022), (2057, named.a),
                                      (2058, named.a * (1 - named.f)), (2059, 1 / named.f)):
                    if key in keys and not _same_geokey_number(keys[key], expected):
                        raise CRSError(named.label, "has a datum or ellipsoid inconsistent with its authority code")
            return named
        return _user_projected(keys, citation)
    if model == 2 or geographic:
        if geographic and geographic != USER_DEFINED:
            if geographic == 4289:
                # Reuse the bounded base validator with a named synthetic
                # projection; original projection metadata cannot be hidden.
                if any(key in keys for key in range(3072, 3096)):
                    raise CRSError("EPSG:4289", "has incompatible projected metadata")
                _oblique_geokeys({**keys, 1024: 1}, "", from_epsg(28992))
            return from_epsg(geographic, name=str(keys.get(2049) or ""))
        return _user_geographic(keys)
    return None


def _same_geokey_number(value, expected):
    return (isinstance(value, (int, float)) and math.isfinite(value) and
            math.isclose(value, expected, rel_tol=1e-11, abs_tol=1e-11))


#: Projection parameter GeoKeys by field, in the order libgeotiff reads them.
_PARAMETER_KEYS = {"lon0": (3080, 3084, 3088), "lat0": (3081, 3085, 3089), "lat1": (3078,),
                   "lat2": (3079,), "k0": (3092, 3093), "false_easting": (3082, 3086),
                   "false_northing": (3083, 3087)}


def _validate_national_geokeys(keys, named, number):
    """A national grid named by its code cannot discard contradictory GeoKeys.

    A GeoTIFF may repeat its base (2048), units, ellipsoid, coordinate
    transformation (3075) and parameters beside the code; each must agree
    with the code. The NTF zones' base counts grads from Paris, so their
    parameter keys, which would be in those units, are refused rather than
    reinterpreted; so are Hotine's, whose GeoTIFF codes vary between writers.
    """
    _name, base, _datum, ellipsoid, _shift, _parameters = NATIONAL_CODES[number]
    fail = lambda what: CRSError(named.label, f"has {what} inconsistent with its authority code")
    paris = named.lon0 == PARIS
    if keys.get(2048) not in (None, base):
        raise fail("a base CRS")
    if keys.get(3076) not in (None, 9001) or (3077 in keys and not _same_geokey_number(keys[3077], 1)):
        raise fail("coordinate units")
    if keys.get(2054) not in (None, 9105 if paris else DEGREE) \
            or keys.get(2051) not in (None, 8903 if paris else 8901):
        raise fail("angular units or a prime meridian")
    codes = {name: code for code, name in ELLIPSOID_CODES.items()}
    if keys.get(2056) not in (None, codes[ellipsoid]) or any(
            key in keys and not _same_geokey_number(keys[key], expected) for key, expected in
            ((2057, named.a), (2058, named.a * (1 - named.f)), (2059, 1 / named.f))):
        raise fail("an ellipsoid")
    transform = {TRANSVERSE_MERCATOR: 1, ALBERS_EQUAL_AREA: 11, LAMBERT_AZIMUTHAL_EQUAL_AREA: 10,
                 LAMBERT_CONFORMAL_CONIC: 9 if named.lat1 == named.lat2 else 8}.get(named.kind)
    if keys.get(3075) not in (None, transform):
        raise fail("a coordinate transformation")
    fields = {1: ("lon0", "lat0", "k0", "false_easting", "false_northing"),
              8: ("lon0", "lat0", "lat1", "lat2", "false_easting", "false_northing"),
              11: ("lon0", "lat0", "lat1", "lat2", "false_easting", "false_northing"),
              10: ("lon0", "lat0", "false_easting", "false_northing")}.get(transform, ())
    allowed = {} if paris else {key: field for field in fields for key in _PARAMETER_KEYS[field]}
    for key in range(3078, 3097):
        if key in keys and (key not in allowed or not _same_geokey_number(
                keys[key], getattr(named, allowed[key]))):
            raise fail(f"projection parameter {key}")


def _geokey_parameter(keys, label, *ids, default=None):
    """One projection parameter from the first of its alias keys; every
    alias given must agree, and one is required unless there is a default."""
    found = [keys[key] for key in ids if key in keys]
    if any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in found):
        raise CRSError(label, f"has invalid projection parameter {ids[0]}")
    if any(not _same_geokey_number(value, found[0]) for value in found[1:]):
        raise CRSError(label, f"gives projection parameter {ids[0]} two different values")
    if not found and default is None:
        raise CRSError(label, f"does not say projection parameter {ids[0]}")
    return float(found[0]) if found else default


def _validate_polar_c_geokeys(keys, result):
    """Only a registered conversion identifies C; CT15 alone does not.

    OGC 19-008r4 26.4 permits EPSG conversion codes in key 3074. Key 3075
    uses the older GeoTIFF method list, not EPSG method IDs (9830 is reserved).
    Redundant parameter keys must agree; ambiguous A/B offsets are refused.
    """
    if keys.get(3075) not in (None, 15):
        raise CRSError(result.label, "has a projection method inconsistent with its polar variant C conversion")
    if keys.get(2054) not in (None, DEGREE) or keys.get(2051) not in (None, 8901) \
            or (2055 in keys and not _same_geokey_number(keys[2055], math.pi / 180)) \
            or (2061 in keys and not _same_geokey_number(keys[2061], 0)):
        raise CRSError(result.label, "uses unsupported polar variant C angular units or prime meridian")
    if keys.get(2052) not in (None, 9001) or (2053 in keys and not _same_geokey_number(keys[2053], 1)):
        raise CRSError(result.label, "uses unsupported polar variant C ellipsoid units")
    expected = {3078: result.lat_ts, 3095: result.lon0,
                3086: result.false_easting / result.unit,
                3087: result.false_northing / result.unit}
    for key in range(3078, 3096):
        if key in keys and (key not in expected or not _same_geokey_number(keys[key], expected[key])):
            raise CRSError(result.label, f"has projection parameter {key} inconsistent with its polar variant C conversion")


def _polar_c_geokey_base(keys, label):
    """A declared base and consistent redundant metadata for conversion 19983.

    A citation alone is not a base-CRS definition. Keep these strict checks
    confined to the added conversion, leaving legacy GeoKey readers unchanged.
    """
    geographic = keys.get(2048)
    if not isinstance(geographic, int) or geographic <= 0:
        raise CRSError(label, "does not explicitly declare its polar variant C base CRS")
    if geographic == USER_DEFINED:
        if keys.get(2056) not in ELLIPSOID_CODES and not (
                isinstance(keys.get(2057), float) and isinstance(keys.get(2059), float)):
            raise CRSError(label, "does not explicitly declare its polar variant C base ellipsoid")
        base = _user_geographic(keys)
    else:
        base = from_epsg(geographic)
        if not base.geographic:
            raise CRSError(label, "does not declare a geographic polar variant C base CRS")
    ellipsoid_code = keys.get(2056)
    if ellipsoid_code == USER_DEFINED and not (
            isinstance(keys.get(2057), float) and isinstance(keys.get(2059), float)):
        raise CRSError(label, "does not explicitly declare its polar variant C base ellipsoid")
    if ellipsoid_code is not None and ellipsoid_code != USER_DEFINED:
        ellipsoid = ELLIPSOIDS.get(ELLIPSOID_CODES.get(ellipsoid_code))
        if ellipsoid is None or not (_same_geokey_number(base.a, ellipsoid[0]) and
                                     _same_geokey_number(base.f, ellipsoid[1])):
            raise CRSError(label, "has an ellipsoid inconsistent with its polar variant C base CRS")
    for key, expected in ((2057, base.a), (2058, base.a * (1 - base.f)),
                          (2059, 0 if base.f == 0 else 1 / base.f)):
        if key in keys and not _same_geokey_number(keys[key], expected):
            raise CRSError(label, "has ellipsoid parameters inconsistent with its polar variant C base CRS")
    datum_code = keys.get(2050)
    # These are the datum codes already understood by the user-base reader,
    # plus the explicit donor base. Other redundant datum codes stay bounded.
    datum_bases = {6326: 4326, 6269: 4269, 6258: 4258, 6636: 4636}
    if datum_code not in (None, USER_DEFINED):
        datum_base = from_epsg(datum_bases[datum_code]) if datum_code in datum_bases else None
        if datum_base is None or datum_base.datum != base.datum or not (
                _same_geokey_number(base.a, datum_base.a) and _same_geokey_number(base.f, datum_base.f)):
            raise CRSError(label, "has a datum inconsistent with its polar variant C base CRS")
    known = _datum(base.datum)
    if known is not None:
        a, f = ELLIPSOIDS[known[1]]
        if not (_same_geokey_number(base.a, a) and _same_geokey_number(base.f, f)):
            raise CRSError(label, "has an ellipsoid inconsistent with its polar variant C datum")
    return base


def _raw_oblique_geokey_declaration(tags):
    """Find added-slice declarations before duplicate keys can overwrite them."""
    try:
        directory = [int(value) for value in tags[GEOKEY_DIRECTORY]]
    except (TypeError, ValueError, OverflowError):
        return False  # The legacy decoder supplies the unreadable-directory error.
    doubles = _geokey_doubles(tags)
    declarations = {3072: 28992, 2048: 4289, 3075: 16, 3074: 19914}
    for offset in range(4, len(directory)-3, 4):
        key, location, count, value = directory[offset:offset+4]
        if location == GEOKEY_DOUBLES:
            value = doubles[value] if count == 1 and value < len(doubles) else None
        elif location != 0:
            value = None
        if key in declarations and value == declarations[key]:
            return True
    return False


def _unique_oblique_geokeys(tags):
    """Do not let duplicate or multi-valued added-slice keys hide metadata."""
    directory = list(tags[GEOKEY_DIRECTORY])
    if any(not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value for value in directory):
        raise CRSError("oblique stereographic", "has noninteger GeoTIFF key identifiers")
    if len(directory) != 4 + 4 * directory[3]:
        raise CRSError("oblique stereographic", "has an incomplete GeoTIFF key directory")
    seen = set()
    doubles = _geokey_doubles(tags)
    ascii_values = tags.get(GEOKEY_ASCII) or ""
    if isinstance(ascii_values, (tuple, list)):
        ascii_values = "".join(str(part) for part in ascii_values)
    for offset in range(4, len(directory), 4):
        key, location, count, value = directory[offset:offset+4]
        if key in seen or (key not in (1026, 2049, 3073) and count != 1):
            raise CRSError("oblique stereographic", "has duplicate or ambiguous GeoTIFF keys")
        if count <= 0 or value < 0 or location not in (0, GEOKEY_DOUBLES, GEOKEY_ASCII) or (
                location == 0 and count != 1) or (location == GEOKEY_DOUBLES and value + count > len(doubles)) or (
                location == GEOKEY_ASCII and (key not in (1026, 2049, 3073) or value + count > len(ascii_values))):
            raise CRSError("oblique stereographic", "has unreadable GeoTIFF key locations or offsets")
        seen.add(key)


def _oblique_geokeys(keys, citation, named=None):
    """GeoTIFF CT16 with all five GDAL-documented natural-origin keys.

    Named 28992 supplies omitted metadata. Registered conversion 19914
    supplies only the five RD New parameters, with explicit base 4289 and
    coordinate units required (OGC 19-008r4 26.4, GDAL CT16 parameter table,
    PROJ EPSG conversion 19914). Every redundant declaration must agree.
    EPSG method 9809 is not a GeoTIFF CT code. Citations are display
    strings and cannot replace explicit base/datum/ellipsoid identity.
    """
    registered = named is None and keys.get(3074) == 19914
    definition = named or (from_epsg(28992) if registered else None)
    label = named.label if named else ("RD New conversion EPSG:19914" if registered else
                                      _pretty(citation) or "a user-defined oblique stereographic projection")
    fail = lambda why: CRSError(label, why)
    if keys.get(1024) not in (None, 1) or keys.get(3075) not in ((None, 16) if definition else (16,)):
        raise fail("has an incompatible oblique stereographic model or method")
    if keys.get(3074) not in ((None, USER_DEFINED, 19914) if definition else (None, USER_DEFINED)):
        raise fail("uses a conversion outside bounded oblique stereographic support")
    if keys.get(2054) not in (None, DEGREE) or keys.get(2051) not in (None, 8901) or any(
            key in keys and not _same_geokey_number(keys[key], expected)
            for key, expected in ((2055, math.pi/180), (2061, 0), (2053, 1))):
        raise fail("uses unsupported oblique stereographic angular units or prime meridian")
    if keys.get(2052) not in (None, 9001):
        raise fail("uses unsupported oblique stereographic ellipsoid units")
    geographic = keys.get(2048, 4289 if named else None)
    if geographic is None or definition and geographic != 4289:
        raise fail("needs a consistent explicitly declared oblique stereographic base CRS")
    datum_bases = {6326: 4326, 6269: 4269, 6258: 4258, 6289: 4289}
    datum = keys.get(2050)
    if geographic == USER_DEFINED:
        ellipsoid = ELLIPSOIDS.get(ELLIPSOID_CODES.get(keys.get(2056)))
        if ellipsoid is None:
            a, inverse = keys.get(2057), keys.get(2059)
            if not isinstance(a, (int, float)) or not isinstance(inverse, (int, float)) or not math.isfinite(a) or not math.isfinite(inverse) or a <= 0 or inverse < 0:
                raise fail("needs an explicit oblique stereographic base ellipsoid")
            ellipsoid = (a, 0 if inverse == 0 else 1/inverse)
        if datum in datum_bases:
            base = replace(from_epsg(datum_bases[datum]), a=ellipsoid[0], f=ellipsoid[1])
        elif datum in (None, USER_DEFINED):
            base = CRS(name=_pretty(keys.get(2049)) or "an unnamed datum", datum=_pretty(keys.get(2049)) or "an unnamed datum",
                       datum_shift="unknown", a=ellipsoid[0], f=ellipsoid[1])
        else:
            raise fail("declares a datum outside bounded oblique stereographic support")
    else:
        base = from_epsg(geographic)
        if not base.geographic:
            raise fail("does not declare a geographic oblique stereographic base CRS")
    _check_added_projection(base)
    if datum not in (None, USER_DEFINED):
        declared = from_epsg(datum_bases[datum]) if datum in datum_bases else None
        if declared is None or declared.datum != base.datum or not (_same_geokey_number(base.a, declared.a) and _same_geokey_number(base.f, declared.f)):
            raise fail("has a datum inconsistent with its oblique stereographic base CRS")
    ellipsoid_code = keys.get(2056)
    if ellipsoid_code not in (None, USER_DEFINED):
        ellipsoid = ELLIPSOIDS.get(ELLIPSOID_CODES.get(ellipsoid_code))
        if ellipsoid is None or not (_same_geokey_number(base.a, ellipsoid[0]) and _same_geokey_number(base.f, ellipsoid[1])):
            raise fail("has an ellipsoid inconsistent with its oblique stereographic base CRS")
    if ellipsoid_code == USER_DEFINED and not all(key in keys for key in (2057, 2059)):
        raise fail("needs explicit user-defined oblique stereographic ellipsoid dimensions")
    for key, expected in ((2057, base.a), (2058, base.a*(1-base.f)), (2059, 0 if base.f == 0 else 1/base.f)):
        if key in keys and not _same_geokey_number(keys[key], expected):
            raise fail("has ellipsoid dimensions inconsistent with its oblique stereographic base CRS")
    unit = keys.get(3076, 9001 if named else None)
    linear_unit = LINEAR_UNITS.get(unit)
    if unit == USER_DEFINED and isinstance(keys.get(3077), (int, float)):
        linear_unit = (keys[3077], "a linear unit")
    if linear_unit is None or not math.isfinite(linear_unit[0]) or linear_unit[0] <= 0:
        raise fail("needs valid explicit oblique stereographic coordinate units")
    linear, unit_name = linear_unit
    if 3077 in keys and not _same_geokey_number(keys[3077], linear):
        raise fail("has inconsistent oblique stereographic coordinate unit declarations")
    if named and linear != 1:
        raise fail("has coordinate units inconsistent with EPSG:28992")
    definitions = {3080: "lon0", 3081: "lat0", 3092: "k0", 3082: "false_easting", 3083: "false_northing"}
    if any(key in keys for key in range(3078, 3096) if key not in definitions):
        raise fail("uses unsupported oblique stereographic projection parameters")
    parameters = {}
    for key, field in definitions.items():
        default = getattr(definition, field) if definition else None
        # Registry offsets are metres; redundant GeoKeys use the declared
        # coordinate units, including foot axes (OGC 19-008r4 30.3).
        if registered and field.startswith("false_"):
            default /= linear
        value = keys.get(key, default)
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise fail(f"does not say valid oblique stereographic parameter {key}")
        parameters[field] = value * linear if field.startswith("false_") else value
        if definition and not _same_geokey_number(parameters[field], getattr(definition, field)):
            raise fail("has projection parameters inconsistent with " + ("EPSG:19914" if registered else "EPSG:28992"))
    result = CRS(name=label, kind=OBLIQUE_STEREOGRAPHIC, datum=base.datum, datum_shift=base.datum_shift,
                 a=base.a, f=base.f, unit=linear, unit_name=unit_name, **parameters)
    _oblique(result)
    return named or result


def _user_geographic(keys: Mapping[int, Any]) -> CRS:
    citation = str(keys.get(2049) or "")
    angular = keys.get(2054)
    if angular not in (None, DEGREE):
        raise CRSError(f"{_pretty(citation) or 'a user-defined geographic system'} "
                       f"(angles in unit {angular})")
    datum_code = keys.get(2050)
    known = _datum(citation) or ({6326: ("WGS 84", "WGS 84", None),
                                  6269: ("NAD83", "GRS 1980", "small"),
                                  6258: ("ETRS89", "GRS 1980", "small")}.get(datum_code))
    ellipsoid = None
    if keys.get(2056) in ELLIPSOID_CODES:
        ellipsoid = ELLIPSOIDS[ELLIPSOID_CODES[keys[2056]]]
    elif isinstance(keys.get(2057), float) and isinstance(keys.get(2059), float):
        inverse = keys[2059]
        ellipsoid = (keys[2057], 0.0 if inverse == 0 else 1.0 / inverse)
    elif isinstance(keys.get(2057), float) and isinstance(keys.get(2058), float) \
            and 0.0 < keys[2058] <= keys[2057]:
        # The other way GeoTIFF gives an ellipsoid: its two axes.
        ellipsoid = (keys[2057], 1.0 - keys[2058] / keys[2057])
    if known is None and ellipsoid is None:
        raise CRSError(_pretty(citation) or "a user-defined geographic system",
                       "names no datum or ellipsoid CartoVox knows")
    if known is not None:
        datum, ellipsoid_name, shift = known
        a, f = ellipsoid or ELLIPSOIDS[ellipsoid_name]
    else:
        datum, shift = _pretty(citation) or "an unnamed datum", "unknown"
        a, f = ellipsoid
    return CRS(name=_pretty(citation) or datum, datum=datum, datum_shift=shift, a=a, f=f)


def _user_projected(keys: Mapping[int, Any], citation: str) -> CRS:
    label = _pretty(citation) or "a user-defined projection"
    if keys.get(3075) == 16 or keys.get(3074) == 19914:
        return _oblique_geokeys(keys, citation)
    geographic = keys.get(2048)
    projection = keys.get(3074)
    if projection == 19983:
        base = _polar_c_geokey_base(keys, label)
    elif geographic and geographic != USER_DEFINED:
        base = from_epsg(geographic)
        if not base.geographic:
            raise CRSError(label, "is not readable")
    else:
        base = _user_geographic(keys)
    unit = keys.get(3076)
    if unit is None:
        linear, unit_name = 1.0, "metre"
    elif unit in LINEAR_UNITS:
        linear, unit_name = LINEAR_UNITS[unit]
    elif unit == USER_DEFINED and isinstance(keys.get(3077), float):
        linear, unit_name = keys[3077], "a linear unit"
    else:
        raise CRSError(f"{label} (lengths in unit {unit})")
    common = dict(datum=base.datum, datum_shift=base.datum_shift, a=base.a, f=base.f)
    if projection == 19983:
        # Registered Terre Adelie conversion on the explicitly declared base.
        # Its parameter offsets stay metres even when output axes are feet.
        if not math.isfinite(linear) or linear <= 0:
            raise CRSError(label, "has an invalid linear unit")
        if 3077 in keys and not _same_geokey_number(keys[3077], linear):
            raise CRSError(label, "has coordinate units inconsistent with its polar variant C conversion")
        if not math.isfinite(base.a) or base.a <= 0 or not 0 <= base.f < 1:
            raise CRSError(label, "has an invalid polar variant C ellipsoid")
        result = CRS(name=label, kind=POLAR_STEREOGRAPHIC, lat0=-90, lat_ts=-67,
                     lon0=140, false_easting=300000, false_northing=200000,
                     polar_false_origin=True, unit=linear, unit_name=unit_name, **common)
        _validate_polar_c_geokeys(keys, result)
        _polar(result)
        return result
    if isinstance(projection, int) and (16001 <= projection <= 16060
                                        or 16101 <= projection <= 16160):
        zone = projection % 100
        crs = _utm(zone, projection > 16100, base.datum, "WGS 84", base.datum_shift, "",
                   _pretty(citation) or f"{base.datum} / UTM zone {zone}"
                   f"{'S' if projection > 16100 else 'N'}")
        return replace(crs, unit=linear, unit_name=unit_name, a=base.a, f=base.f)
    transform = keys.get(3075)
    if transform in (9, 10):
        # Lambert Conic Conformal 1SP (CT 9) and Lambert Azimuthal Equal Area
        # (CT 10), by the keys libgeotiff reads for them.
        if keys.get(2054) not in (None, DEGREE):
            raise CRSError(label, "uses angular units other than degrees")
        if not math.isfinite(linear) or linear <= 0:
            raise CRSError(label, "has an invalid linear unit")
        if any(key in keys for key in (3078, 3079, 3090, 3091, 3094, 3095, 3096)) \
                or (transform == 10 and (3092 in keys or 3093 in keys)):
            raise CRSError(label, "uses projection parameters that do not belong to its method")
        order = (3080, 3084, 3088) if transform == 9 else (3088, 3080, 3084)
        latitudes = (3081, 3085, 3089) if transform == 9 else (3089, 3081, 3085)
        common_keys = dict(lon0=_geokey_parameter(keys, label, *order),
                           lat0=_geokey_parameter(keys, label, *latitudes),
                           false_easting=_geokey_parameter(keys, label, 3082, 3086, default=0.0) * linear,
                           false_northing=_geokey_parameter(keys, label, 3083, 3087, default=0.0) * linear,
                           name=label, unit=linear, unit_name=unit_name, **common)
        if transform == 9:
            result = CRS(kind=LAMBERT_CONFORMAL_CONIC, k0=_geokey_parameter(keys, label, 3092, 3093),
                         lat1=common_keys["lat0"], lat2=common_keys["lat0"], **common_keys)
            _lcc(result)
        else:
            result = CRS(kind=LAMBERT_AZIMUTHAL_EQUAL_AREA, **common_keys)
            _laea(result)
        return result
    if transform in (11, 15):
        if keys.get(2054) not in (None, DEGREE):
            raise CRSError(label, "uses angular units other than degrees")
        if not math.isfinite(linear) or linear <= 0:
            raise CRSError(label, "has an invalid linear unit")
        def number(*ids, default=None):
            for key in ids:
                if key in keys:
                    value = keys[key]
                    if not isinstance(value, (int, float)) or not math.isfinite(value):
                        raise CRSError(label, f"has invalid projection parameter {key}")
                    return float(value)
            if default is None:
                raise CRSError(label, f"does not say projection parameter {ids[0]}")
            return default
        offsets = dict(false_easting=number(3082, 3086, default=0.0) * linear,
                       false_northing=number(3083, 3087, default=0.0) * linear,
                       unit=linear, unit_name=unit_name)
        if transform == 15:
            if any(key in keys for key in (3078, 3079, 3093)):
                raise CRSError(label, "uses unsupported polar parallel or centre-scale parameters")
            latitude = number(3081)
            lat_ts = latitude if abs(latitude) != 90 else None
            result = CRS(name=label, kind=POLAR_STEREOGRAPHIC,
                         lat0=math.copysign(90, latitude), lat_ts=lat_ts,
                         lon0=number(3095, 3080), k0=number(3092, default=1.0),
                         **offsets, **common)
            _polar(result)
        else:
            if 3092 in keys or 3093 in keys:
                raise CRSError(label, "uses unsupported Albers scale parameters")
            result = CRS(name=label, kind=ALBERS_EQUAL_AREA,
                         lat0=number(3081, 3085, 3089), lon0=number(3080, 3084, 3088),
                         lat1=number(3078), lat2=number(3079), **offsets, **common)
            _albers(result)
        return result
    if transform == 1:
        lon0 = keys.get(3080, keys.get(3088))
        if not isinstance(lon0, float):
            raise CRSError(label, "does not say its central meridian")
        angular = keys.get(2054)
        if angular not in (None, DEGREE):
            raise CRSError(f"{label} (angles in unit {angular})")

        def number(*ids, default=0.0):
            for key in ids:
                if isinstance(keys.get(key), float):
                    return keys[key]
            return default

        return CRS(name=label, kind=TRANSVERSE_MERCATOR, lon0=lon0,
                   lat0=number(3081, 3089), k0=number(3092, 3093, default=1.0),
                   false_easting=number(3082, 3086) * linear,
                   false_northing=number(3083, 3087) * linear,
                   unit=linear, unit_name=unit_name, **common)
    if transform in (7, 8) and not (transform == 7 and _WEB_MERCATOR_NAME.search(citation)):
        if keys.get(2054) not in (None, DEGREE):
            raise CRSError(label, "uses angular units other than degrees")
        def required(key):
            value = keys.get(key)
            if not isinstance(value, (float, int)) or not math.isfinite(value):
                raise CRSError(label, f"does not say projection parameter {key}")
            return float(value)
        if transform == 7:
            if 3078 in keys or 3079 in keys:
                raise CRSError(label, "uses Mercator standard-parallel parameters that are not supported yet")
            scale = float(keys.get(3092, 1.0))
            if not math.isfinite(scale) or scale <= 0 or keys.get(3081, 0.0) != 0:
                raise CRSError(label, "has invalid Mercator scale or origin")
            return CRS(name=label, kind=MERCATOR, lon0=required(3080), k0=scale,
                       false_easting=float(keys.get(3082, 0)) * linear,
                       false_northing=float(keys.get(3083, 0)) * linear,
                       unit=linear, unit_name=unit_name, **common)
        if 3092 in keys or 3093 in keys:
            raise CRSError(label, "uses Lambert scale parameters that are not supported yet")
        result = CRS(name=label, kind=LAMBERT_CONFORMAL_CONIC,
                     lon0=required(3084), lat0=required(3085),
                     lat1=required(3078), lat2=required(3079),
                     false_easting=required(3086) * linear,
                     false_northing=required(3087) * linear,
                     unit=linear, unit_name=unit_name, **common)
        _lcc(result)
        return result
    if transform == 7 and _WEB_MERCATOR_NAME.search(citation):
        return replace(web_mercator("", label), unit=linear, unit_name=unit_name)
    if transform in (17, 23):
        # Equirectangular (CT 17) and Robinson (CT 23), by the keys GDAL
        # reads and writes for them; a Robinson GeoTIFF has no EPSG code.
        if keys.get(2054) not in (None, DEGREE):
            raise CRSError(label, "uses angular units other than degrees")
        if not math.isfinite(linear) or linear <= 0:
            raise CRSError(label, "has an invalid linear unit")
        allowed = {3080, 3082, 3083, 3088} | ({3078, 3081, 3089} if transform == 17 else set())
        if any(key in keys for key in range(3078, 3097) if key not in allowed):
            raise CRSError(label, "uses projection parameters that do not belong to its method")
        result = CRS(name=label, kind=EQUIDISTANT_CYLINDRICAL if transform == 17 else ROBINSON,
                     lon0=_geokey_parameter(keys, label, 3088, 3080, default=0.0),
                     lat0=_geokey_parameter(keys, label, 3089, 3081, default=0.0) if transform == 17 else 0.0,
                     lat_ts=_geokey_parameter(keys, label, 3078, default=0.0) if transform == 17 else None,
                     false_easting=_geokey_parameter(keys, label, 3082, default=0.0) * linear,
                     false_northing=_geokey_parameter(keys, label, 3083, default=0.0) * linear,
                     unit=linear, unit_name=unit_name, **common)
        _check_added_projection(result)
        if transform == 17:
            _eqc(result)
        return result
    raise CRSError(label, "is a user-defined projection CartoVox cannot read yet")


# ---------------------------------------------------------------------------
# Rasters
# ---------------------------------------------------------------------------

#: The most pixels a reprojected raster is given. Its size otherwise follows
#: the source's own pixel count.
MAX_REPROJECTED_PIXELS = 4096 * 4096


def reproject_raster(values: np.ndarray, valid: np.ndarray, affine, crs: CRS,
                     max_pixels: int = MAX_REPROJECTED_PIXELS):
    """A projected raster resampled onto a regular longitude/latitude grid.

    ``affine`` is (a, b, c, d, e, f) with X = a*col + b*row + c and
    Y = d*col + e*row + f for raster coordinates whose pixel corners are
    whole numbers (GeoTIFF's PixelIsArea). The grid covers the source's
    whole extent with square-degree pixels and about as many of them as the
    source had. Each output pixel is projected forward into the source and
    sampled bilinearly from the valid neighbours; a pixel whose nearest
    source pixel is invalid, or which falls outside the source, is NaN.

    Returns ``(grid, extent, pixel_size, outside)``: extent is
    (west, south, east, north) in degrees and outside the number of output
    pixels beyond the source's footprint.
    """
    height, width = values.shape
    a, b, c, d, e, f = (float(v) for v in affine)
    det = a * e - b * d
    if not det or not all(np.isfinite([a, b, c, d, e, f])):
        raise CRSError("", message="That GeoTIFF's pixel grid cannot be inverted, so it "
                                   "cannot be reprojected")

    # The extent: the footprint's edge, projected back to degrees. A
    # ordinary projection maps the edge of a region to the edge of its image.
    steps = int(min(max(width, height), 2048)) + 1
    t = np.linspace(0.0, 1.0, steps)
    cols = np.concatenate([t * width, np.full(steps, width), t * width, np.zeros(steps)])
    rows = np.concatenate([np.zeros(steps), t * height, np.full(steps, height), t * height])
    lon, lat = crs.to_lonlat(a * cols + b * rows + c, d * cols + e * rows + f, wrap=False)
    if crs.kind == ROBINSON:
        # A whole-world Robinson sheet's corners are off the globe, beyond
        # the projection's outline. The footprint's edge is then the sheet's
        # edge inside the outline and the outline inside the sheet: its two
        # bounding meridians and the poles' lines.
        inverse = np.array([[e, -b], [-d, a]]) / det
        rim = np.linspace(-90.0, 90.0, 2 * steps)
        span = np.linspace(-180.0, 180.0, 2 * steps)
        rim_lon = np.concatenate([np.full(rim.size, -180.0), np.full(rim.size, 180.0), span, span])
        rim_lat = np.concatenate([rim, rim, np.full(span.size, -90.0), np.full(span.size, 90.0)])
        rim_x, rim_y = crs.from_lonlat(crs.lon0 + rim_lon * (1 - 1e-12), rim_lat)
        rim_col, rim_row = inverse @ np.vstack([rim_x - c, rim_y - f])
        on_sheet = (rim_col >= 0) & (rim_col <= width) & (rim_row >= 0) & (rim_row <= height)
        found = np.isfinite(lon) & np.isfinite(lat)
        if found.any() or on_sheet.any():
            lon = np.concatenate([lon[found], crs.lon0 + rim_lon[on_sheet]])
            lat = np.concatenate([lat[found], rim_lat[on_sheet]])
    if not (np.isfinite(lon).all() and np.isfinite(lat).all()):
        raise CRSError(crs.label, message=f"That GeoTIFF reaches beyond the area "
                                          f"{crs.label} can describe, so it cannot be "
                                          "reprojected")
    west, east = float(lon.min()), float(lon.max())
    south, north = max(-90.0, float(lat.min())), min(90.0, float(lat.max()))
    if crs.kind in (POLAR_STEREOGRAPHIC, LAMBERT_AZIMUTHAL_EQUAL_AREA):
        # A pole inside the footprint is an interior latitude maximum and a
        # longitude singularity. Edge-only bounds would discard its centre.
        # Lambert azimuthal maps either pole to a point, unless it is the
        # antipode, which is the rim of the map.
        inverse = np.array([[e, -b], [-d, a]]) / det
        inside = []
        for pole in (crs.lat0,) if crs.kind == POLAR_STEREOGRAPHIC else (90.0, -90.0):
            pole_x, pole_y = crs.from_lonlat(crs.lon0, pole)
            pole_col, pole_row = inverse @ np.array([pole_x - c, pole_y - f])
            if 0 <= pole_col <= width and 0 <= pole_row <= height:
                inside.append(pole)
        if inside:
            west, east = -180.0, 180.0
            for pole in inside:
                if pole > 0:
                    north = 90.0
                else:
                    south = -90.0
        else:
            # Choose the longitude branch around the tile centre; e.g. a
            # compact tile at 135E must not become a nearly global raster.
            centre_lon, _ = crs.to_lonlat(a*width/2 + b*height/2 + c,
                                         d*width/2 + e*height/2 + f)
            lon = float(centre_lon) + (lon - float(centre_lon) + 180) % 360 - 180
            west, east = float(lon.min()), float(lon.max())
    lon_span, lat_span = east - west, north - south
    if lon_span <= 0 or lat_span <= 0:
        raise CRSError("", message="That GeoTIFF covers no area, so it cannot be "
                                   "reprojected")

    pixels = min(width * height, int(max_pixels))
    size = math.sqrt(lon_span * lat_span / pixels)
    out_w = max(2, int(round(lon_span / size)))
    out_h = max(2, int(round(lat_span / size)))
    dlon, dlat = lon_span / out_w, lat_span / out_h

    inverse = np.array([[e, -b], [-d, a]]) / det
    filled = np.where(valid, values, 0.0)
    grid = np.empty((out_h, out_w), dtype=np.float64)
    outside = 0
    lons = west + (np.arange(out_w) + 0.5) * dlon
    chunk = max(1, 262144 // out_w)
    for top in range(0, out_h, chunk):
        lats = north - (np.arange(top, min(out_h, top + chunk)) + 0.5) * dlat
        glon, glat = np.meshgrid(lons, lats)
        x, y = crs.from_lonlat(glon, glat)
        x, y = x - c, y - f
        u = inverse[0, 0] * x + inverse[0, 1] * y - 0.5    # pixel-centre index
        v = inverse[1, 0] * x + inverse[1, 1] * y - 0.5
        inside = ((u >= -0.5) & (u <= width - 0.5) & (v >= -0.5) & (v <= height - 0.5)
                  & np.isfinite(u) & np.isfinite(v))
        outside += int((~inside).sum())
        u = np.clip(np.where(inside, u, 0.0), 0.0, width - 1.0)
        v = np.clip(np.where(inside, v, 0.0), 0.0, height - 1.0)
        u0 = np.minimum(np.floor(u).astype(np.int64), max(width - 2, 0))
        v0 = np.minimum(np.floor(v).astype(np.int64), max(height - 2, 0))
        u1, v1 = np.minimum(u0 + 1, width - 1), np.minimum(v0 + 1, height - 1)
        fu, fv = u - u0, v - v0
        total = np.zeros(u.shape)
        weighted = np.zeros(u.shape)
        for rr, cc, w in ((v0, u0, (1 - fu) * (1 - fv)), (v0, u1, fu * (1 - fv)),
                          (v1, u0, (1 - fu) * fv), (v1, u1, fu * fv)):
            w = w * valid[rr, cc]
            total += w
            weighted += w * filled[rr, cc]
        nearest = valid[np.rint(v).astype(np.int64), np.rint(u).astype(np.int64)]
        keep = inside & nearest & (total > 0)
        grid[top:top + len(lats)] = np.where(keep, weighted / np.where(total > 0, total, 1.0),
                                             np.nan)
    return grid, (west, south, east, north), (dlon, dlat), outside
