"""A bound atlas in print colour: CMYK for coated paper, with its output intent.

The atlas is drawn and bound in sRGB (world/pdf_atlas.py). A print shop asks
for CMYK, and for the profile the file was separated for, so "Print (CMYK)"
converts the finished PDF: every RGB image to CMYK through the FOGRA39 coated
profile (ISO Coated v2, Pillow ImageCms, relative colorimetric with black
point compensation), every RGB fill and stroke the same way, and greys to the
black plate alone, so text and hairlines print in one ink. The profile is
then embedded as the document's output intent, which tells the press what the
numbers mean.

It is not a certified PDF/X file: transparency stays live, and no preflight
is run. The colophon says so.

The profile ships in assets/icc with its zlib licence (OpenICC, via CTAN's
colorprofiles). A copy without it refuses CMYK in words rather than writing
an RGB file under a CMYK name.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Dict, Tuple

#: The output profile, and what the output intent calls it.
PROFILE_FILE = "FOGRA39L_coated.icc"
CONDITION = "FOGRA39"
CONDITION_INFO = "ISO Coated v2 (ECI), FOGRA39L, offset on coated paper"
REGISTRY = "http://www.color.org"

UNAVAILABLE = ("Print (CMYK) needs the coated-paper colour profile, which is not "
               "installed with this copy of CartoVox. Export in screen colour (sRGB) instead.")


def profile_path():
    from .paths import resource_path
    return resource_path("assets", "icc", PROFILE_FILE)


def available() -> bool:
    """Whether this copy can separate to CMYK: the profile is installed and reads."""
    try:
        _transform()
    except (OSError, ValueError):
        return False
    return True


@lru_cache(maxsize=1)
def _transform():
    from PIL import ImageCms
    path = profile_path()
    if not path.is_file():
        raise OSError(UNAVAILABLE)
    try:
        profile = ImageCms.getOpenProfile(str(path))
    except (OSError, ImageCms.PyCMSError) as exc:
        raise ValueError(UNAVAILABLE) from exc
    if profile.profile.xcolor_space.strip() != "CMYK":
        raise ValueError(UNAVAILABLE)
    return ImageCms.buildTransform(
        ImageCms.createProfile("sRGB"), profile, "RGB", "CMYK",
        renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)


def _cmyk_image(image):
    from PIL import ImageCms
    return ImageCms.applyTransform(image.convert("RGB"), _transform())


class _Colours:
    """RGB operands to CMYK ones, each colour converted once."""

    def __init__(self) -> None:
        self.seen: Dict[Tuple[float, float, float], Tuple[float, float, float, float]] = {}

    def cmyk(self, red: float, green: float, blue: float) -> Tuple[float, ...]:
        key = (red, green, blue)
        if key not in self.seen:
            from PIL import Image
            pixel = Image.new("RGB", (1, 1), tuple(round(max(0.0, min(1.0, v)) * 255) for v in key))
            self.seen[key] = tuple(round(v / 255, 4) for v in _cmyk_image(pixel).getpixel((0, 0)))
        return self.seen[key]


def _numbers(values):
    from pypdf.generic import FloatObject
    return [FloatObject(value) for value in values]


def _convert_content(content, colours: _Colours) -> bool:
    """Rewrite one content stream's colour operators in place; True if any changed."""
    from pypdf.generic import NameObject
    changed = False
    operations = []
    # Which colour space each of "cs" (fill) and "CS" (stroke) last set.
    space = {"fill": None, "stroke": None}
    for operands, operator in content.operations:
        if operator in (b"rg", b"RG") and len(operands) == 3:
            operands = _numbers(colours.cmyk(*(float(v) for v in operands)))
            operator = b"k" if operator == b"rg" else b"K"
            changed = True
        elif operator in (b"g", b"G") and len(operands) == 1:
            # Grey goes to the black plate alone: text and rules in one ink.
            operands = _numbers((0.0, 0.0, 0.0, round(1.0 - float(operands[0]), 4)))
            operator = b"k" if operator == b"g" else b"K"
            changed = True
        elif operator in (b"cs", b"CS") and operands:
            side = "fill" if operator == b"cs" else "stroke"
            space[side] = str(operands[0])
            if space[side] == "/DeviceRGB":
                operands = [NameObject("/DeviceCMYK")]
                changed = True
        elif operator in (b"sc", b"scn", b"SC", b"SCN") and len(operands) == 3:
            side = "fill" if operator in (b"sc", b"scn") else "stroke"
            if space[side] == "/DeviceRGB":
                operands = _numbers(colours.cmyk(*(float(v) for v in operands)))
                changed = True
        operations.append((operands, operator))
    if changed:
        content.operations = operations
    return changed


def _convert_images(resources, done: set) -> None:
    """Every RGB image under ``resources`` (and in its forms) to CMYK, once each."""
    from PIL import Image
    from pypdf.generic import NameObject, NumberObject
    xobjects = resources.get("/XObject") if resources else None
    if not xobjects:
        return
    for _name, reference in xobjects.get_object().items():
        xobject = reference.get_object()
        if id(xobject) in done:
            continue
        done.add(id(xobject))
        subtype = xobject.get("/Subtype")
        if subtype == "/Form":
            _convert_images(xobject.get("/Resources"), done)
            continue
        if subtype != "/Image":
            continue
        space = xobject.get("/ColorSpace")
        if _convert_palette(xobject, space):
            continue
        if space != "/DeviceRGB" or int(xobject.get("/BitsPerComponent", 8)) != 8:
            continue
        size = (int(xobject["/Width"]), int(xobject["/Height"]))
        rgb = Image.frombytes("RGB", size, xobject.get_data())
        cmyk = _cmyk_image(rgb)
        # pypdf compresses what it is given under the stream's own filter, so
        # the PNG predictor the RGB data carried goes first.
        if "/DecodeParms" in xobject:
            del xobject["/DecodeParms"]
        xobject[NameObject("/Filter")] = NameObject("/FlateDecode")
        xobject.set_data(cmyk.tobytes())
        xobject[NameObject("/ColorSpace")] = NameObject("/DeviceCMYK")
        xobject[NameObject("/BitsPerComponent")] = NumberObject(8)


def _convert_palette(xobject, space) -> bool:
    """An indexed image over RGB (Matplotlib writes few-colour images so): its
    palette to CMYK, its indices as they are. True when it was one."""
    from PIL import Image
    from pypdf.generic import ArrayObject, ByteStringObject, NameObject
    space = space.get_object() if space is not None else None
    if not (isinstance(space, ArrayObject) and len(space) == 4 and space[0] == "/Indexed"
            and space[1] == "/DeviceRGB"):
        return False
    table = space[3].get_object()
    # A stream, or a string pypdf may have read as text.
    table = (table.get_data() if hasattr(table, "get_data")
             else getattr(table, "original_bytes", None) or bytes(table))
    entries = int(space[2]) + 1
    palette = Image.frombytes("RGB", (entries, 1), table[:entries * 3].ljust(entries * 3, b"\0"))
    xobject[NameObject("/ColorSpace")] = ArrayObject([
        NameObject("/Indexed"), NameObject("/DeviceCMYK"), space[2],
        ByteStringObject(_cmyk_image(palette).tobytes())])
    return True


def _output_intent(writer):
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject,
                               NameObject, NumberObject, TextStringObject)
    profile = DecodedStreamObject()
    profile.set_data(profile_path().read_bytes())
    profile[NameObject("/N")] = NumberObject(4)
    profile = profile.flate_encode()
    intent = DictionaryObject({
        NameObject("/Type"): NameObject("/OutputIntent"),
        NameObject("/S"): NameObject("/GTS_PDFX"),
        NameObject("/OutputConditionIdentifier"): TextStringObject(CONDITION),
        NameObject("/RegistryName"): TextStringObject(REGISTRY),
        NameObject("/Info"): TextStringObject(CONDITION_INFO),
        NameObject("/DestOutputProfile"): writer._add_object(profile),
    })
    writer._root_object[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(intent)])


def convert_pdf(path: str) -> Dict[str, int]:
    """Separate the PDF at ``path`` to CMYK in place, with its output intent.

    Raises OSError or ValueError, saying so, when the profile is missing.
    """
    import os
    import tempfile
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ContentStream, NameObject
    from .windows_safe import replace_file
    _transform()
    writer = PdfWriter(clone_from=PdfReader(path))
    colours, done, pages = _Colours(), set(), 0
    for page in writer.pages:
        _convert_images(page.get("/Resources"), done)
        contents = page.get_contents()
        if contents is not None:
            content = ContentStream(contents, writer)
            if _convert_content(content, colours):
                page.replace_contents(content)
        group = page.get("/Group")
        if group is not None and group.get_object().get("/CS") == "/DeviceRGB":
            group.get_object()[NameObject("/CS")] = NameObject("/DeviceCMYK")
        pages += 1
    _output_intent(writer)
    folder = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(dir=folder, suffix=".cmyk.tmp")
    os.close(handle)
    try:
        with open(temporary, "wb") as stream:
            writer.write(stream)
        replace_file(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"pages": pages, "images": len(done), "colours": len(colours.seen)}
