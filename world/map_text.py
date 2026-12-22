"""Names written on an imported map picture, read on this computer.

A drawn or scanned fantasy map carries its names as lettering: towns beside
their dots, seas in spaced italic capitals, a realm across its heartland, a
range along its ridge. This module reads that lettering so an author does not
have to type every name again, and hands each reading to a review queue
rather than straight to the world, because what a text reader makes of
decorative map lettering is a guess the author has to approve.

Three promises shape it:

* **Local only.** CartoVox makes no network requests, and neither does this.
  The engines are the ones already on the machine: Apple's Vision framework
  on a Mac (through the pyobjc the desktop shell already ships, loading the
  system framework directly), Windows' own OCR through the ``winrt``
  packages when they are installed, or a ``tesseract`` program anywhere.
  No model is bundled. With none of them, the feature says so and how to
  get one (:func:`status`).
* **Nothing is decided for the author.** Every label comes back with its
  box, its confidence, a suggested kind and the reason for that kind, and
  stays ``pending`` until accepted in the review.
* **Positions are the picture's.** A label's position is a fraction of the
  uploaded picture (after its EXIF turn), so a later change of the frame
  crop, a quarter turn or a seam roll still lands the name where it was
  written: :func:`sheet_point` walks the same steps the importer takes.

Map lettering is hard for readers built for documents: it is rotated,
bent along coasts, letter-spaced, and set over texture. So the picture is
read in tiles (small names survive), at several turns (rotated names come
upright in one of them), and the overlapping readings are merged keeping
each word's box and confidence. Words are then grouped into labels along a
shared baseline, which follows a bend word by word, and single letters set
wide apart are joined back into their word. Finally each label is given a
kind from where it sits: over water, next to a town dot, over high ground,
or by its size against the map's other lettering.
"""

from __future__ import annotations

import copy
import io
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps

SCHEMA_VERSION = 1

#: What the review offers, and what each becomes in the world. A settlement
#: becomes a placed town (the drawn-city path: pinned and named); every other
#: kind becomes an author label on the finished map.
KINDS = {
    "settlement": "Settlement",
    "region": "Region",
    "sea": "Sea or lake",
    "mountain": "Mountains",
    "river": "River",
    "realm": "Realm",
    "other": "Other name",
}
#: `world.drawn_rivers.LABEL_KINDS` ids for the kinds that stay labels.
LABEL_KIND_FOR = {
    "region": "region", "realm": "region", "sea": "water",
    "mountain": "range", "river": "river", "other": "place",
}

#: The turns every picture is read at, in degrees of the text's own slope
#: (image y runs down, so a positive slope falls to the right). Upright and
#: the two verticals catch most lettering; the others catch names laid
#: along a coast or a range. Ten degrees apart because Tesseract loses a
#: name sloping by eight: "Empire of Sareth" at -8 came back as five
#: fragments until a pass turned it level.
DEFAULT_TURNS = (0, 10, -10, 20, -20, 30, -30, 45, -45, 60, -60, 75, -75, 90, -90)
#: Tiles, in pixels of the picture as read. A tile keeps a small town name
#: large enough to read, and the overlap means a word cut by one tile's edge
#: is whole in its neighbour.
TILE = 1600
TILE_OVERLAP = 320
#: A picture is read at no more than this on its long side (a 9,000 px scan
#: would take minutes and gain nothing over this), and small pictures are
#: enlarged up to twice to reach it, because both readers lose lettering
#: under about 12 px tall.
READ_EDGE = 4800
MIN_READ_EDGE = 2400
#: Labels past this many are not worth a review queue; the rest are dropped
#: smallest-confidence first and the count says so.
MAX_LABELS = 600


# ---------------------------------------------------------------------------
# Words and engines
# ---------------------------------------------------------------------------

@dataclass
class Word:
    """One word as a reader returned it, in pixels of the picture it read.

    ``quad`` runs top-left, top-right, bottom-right, bottom-left along the
    word's own reading direction, so a word read in a turned pass keeps its
    slope when mapped back.
    """

    text: str
    confidence: float
    quad: List[Tuple[float, float]]
    turn: float = 0.0

    @property
    def centre(self) -> np.ndarray:
        return np.mean(np.asarray(self.quad, dtype=float), axis=0)

    @property
    def direction(self) -> np.ndarray:
        q = np.asarray(self.quad, dtype=float)
        vector = (q[1] - q[0]) + (q[2] - q[3])
        norm = float(np.hypot(*vector))
        return vector / norm if norm > 1e-9 else np.array([1.0, 0.0])

    @property
    def width(self) -> float:
        q = np.asarray(self.quad, dtype=float)
        return float(np.hypot(*((q[1] - q[0]) + (q[2] - q[3])))) / 2

    @property
    def height(self) -> float:
        q = np.asarray(self.quad, dtype=float)
        return float(np.hypot(*((q[3] - q[0]) + (q[2] - q[1])))) / 2

    @property
    def angle(self) -> float:
        d = self.direction
        return math.degrees(math.atan2(d[1], d[0]))

    def bounds(self) -> Tuple[float, float, float, float]:
        q = np.asarray(self.quad, dtype=float)
        return (float(q[:, 0].min()), float(q[:, 1].min()),
                float(q[:, 0].max()), float(q[:, 1].max()))


#: The lettering a reader can be asked for, beyond English, and the codes
#: each engine knows it by. English is every engine's own default and is
#: read exactly as it always was (no language is named to the engine).
#: Tesseract needs the matching language data installed; Vision reads the
#: ones macOS supports; Windows the ones installed for the account.
DEFAULT_LANGUAGE = "en"
LANGUAGES: Dict[str, Dict[str, Any]] = {
    "en": {"label": "English", "vision": (), "tesseract": ("eng",), "windows": ()},
    "latin": {"label": "Latin letters with accents (French, German, Spanish, Italian, "
                       "Portuguese, Nordic)",
              "vision": ("fr-FR", "de-DE", "es-ES", "it-IT", "pt-BR"),
              "tesseract": ("fra", "deu", "spa", "ita", "por", "dan", "nor", "swe", "isl"),
              "windows": ("fr-FR", "de-DE", "es-ES", "it-IT", "pt-BR", "da-DK", "nb-NO", "sv-SE")},
    "cyrillic": {"label": "Cyrillic (Russian, Ukrainian)",
                 "vision": ("ru-RU", "uk-UA"), "tesseract": ("rus", "ukr"),
                 "windows": ("ru-RU", "uk-UA")},
    "zh-hans": {"label": "Chinese (simplified)", "vision": ("zh-Hans",),
                "tesseract": ("chi_sim",), "windows": ("zh-Hans-CN", "zh-CN")},
    "zh-hant": {"label": "Chinese (traditional)", "vision": ("zh-Hant",),
                "tesseract": ("chi_tra",), "windows": ("zh-Hant-TW", "zh-TW")},
    "ja": {"label": "Japanese", "vision": ("ja-JP",), "tesseract": ("jpn",),
           "windows": ("ja-JP", "ja")},
    "ko": {"label": "Korean", "vision": ("ko-KR",), "tesseract": ("kor",),
           "windows": ("ko-KR", "ko")},
}


class Engine:
    """A local text reader. Subclasses read one picture into words."""

    id = "none"
    label = "No text reader"
    #: The lettering asked for (a `LANGUAGES` key); English unless chosen.
    language = DEFAULT_LANGUAGE
    #: Whether the reader is given the lettering layer (`lettering_layer`)
    #: instead of the picture. Tesseract's page analysis takes an enclosing
    #: coastline for a picture and ignores every word inside it; with the
    #: lines gone it reads them.
    lettering_only = False
    #: The turns this reader needs (see DEFAULT_TURNS).
    turns: Tuple[float, ...] = ()

    def available(self) -> Tuple[bool, str]:
        return False, "not available"

    def read(self, image: Image.Image) -> List[Word]:
        raise NotImplementedError

    def supported_codes(self) -> Tuple[str, ...]:
        """The language codes this reader has on this computer."""
        return ()

    def codes(self, language: Optional[str] = None) -> Tuple[str, ...]:
        """The codes to ask this reader for, for ``language``; () is the
        reader's own default, which is how English is read."""
        key = language or self.language
        if key == DEFAULT_LANGUAGE:
            return ()
        have = set(self.supported_codes())
        return tuple(code for code in (LANGUAGES.get(key) or {}).get(self.id, ()) if code in have)

    def languages(self) -> List[str]:
        """Every `LANGUAGES` key this reader can read here."""
        return [key for key in LANGUAGES if key == DEFAULT_LANGUAGE or self.codes(key)]

    def reading(self, language: str) -> "Engine":
        """This reader, set to read ``language``, or a plain ValueError."""
        if language not in LANGUAGES:
            raise ValueError(f"Unknown lettering {language!r}")
        if language not in self.languages():
            raise ValueError(_missing_language(self, language))
        engine = copy.copy(self)
        engine.language = language
        return engine


def _quad_from_box(left: float, top: float, width: float, height: float):
    return [(left, top), (left + width, top), (left + width, top + height),
            (left, top + height)]


class VisionEngine(Engine):
    """Apple's Vision text recogniser, on the device, through pyobjc.

    The desktop shell already carries pyobjc-core and the Foundation bridge
    for its window; the Vision classes are loaded from the system framework
    by name, so no extra package and no model is shipped. Recognition is
    on-device by Apple's design: no request leaves the machine.
    """

    id = "vision"
    label = "Apple Vision (on this Mac)"
    #: Vision reads turned and even upside-down lettering by itself and
    #: reports each word's turned box, so it needs few passes of its own.
    turns = (0, 30, -30)
    _loaded: Optional[Dict[str, Any]] = None

    def _load(self) -> Dict[str, Any]:
        if VisionEngine._loaded is None:
            import objc  # noqa: F401 -- pyobjc-core, via pywebview on macOS
            from Foundation import NSData, NSDictionary
            namespace: Dict[str, Any] = {}
            objc.loadBundle("Vision", namespace,
                            bundle_path="/System/Library/Frameworks/Vision.framework")
            VisionEngine._loaded = {
                "request": objc.lookUpClass("VNRecognizeTextRequest"),
                "handler": objc.lookUpClass("VNImageRequestHandler"),
                "NSData": NSData, "NSDictionary": NSDictionary,
            }
        return VisionEngine._loaded

    def available(self) -> Tuple[bool, str]:
        if sys.platform != "darwin":
            return False, "only on macOS"
        try:
            self._load()
        except Exception as exc:  # ImportError, objc.error, missing class
            return False, f"the Vision bridge could not load ({type(exc).__name__})"
        return True, "ready"

    _codes: Optional[Tuple[str, ...]] = None

    def supported_codes(self) -> Tuple[str, ...]:
        if VisionEngine._codes is None:
            try:
                request = self._load()["request"].alloc().init()
                request.setRecognitionLevel_(0)
                found = request.supportedRecognitionLanguagesAndReturnError_(None)
                found = found[0] if isinstance(found, tuple) else found
                VisionEngine._codes = tuple(str(code) for code in found or ())
            except Exception:  # an older macOS, or no bridge
                VisionEngine._codes = ()
        return VisionEngine._codes

    def read(self, image: Image.Image) -> List[Word]:
        parts = self._load()
        stream = io.BytesIO()
        image.convert("RGB").save(stream, format="PNG")
        data = parts["NSData"].dataWithBytes_length_(stream.getvalue(), len(stream.getvalue()))
        request = parts["request"].alloc().init()
        request.setRecognitionLevel_(0)          # accurate
        # Invented names are not in any dictionary; correction "fixes" them.
        request.setUsesLanguageCorrection_(False)
        if self.codes():
            request.setRecognitionLanguages_(list(self.codes()))
        handler = parts["handler"].alloc().initWithData_options_(
            data, parts["NSDictionary"].dictionary())
        handler.performRequests_error_([request], None)
        width, height = image.size
        words: List[Word] = []
        for observation in request.results() or []:
            candidates = observation.topCandidates_(1)
            if not candidates:
                continue
            candidate = candidates[0]
            text = str(candidate.string())
            confidence = float(candidate.confidence())
            start = 0
            for token in text.split(" "):
                if not token:
                    start += 1
                    continue
                corners = None
                try:
                    found = candidate.boundingBoxForRange_error_((start, len(token)), None)
                    found = found[0] if isinstance(found, tuple) else found
                    if found is not None:
                        corners = [found.topLeft(), found.topRight(),
                                   found.bottomRight(), found.bottomLeft()]
                except Exception:
                    corners = None
                if corners is None:
                    corners = [observation.topLeft(), observation.topRight(),
                               observation.bottomRight(), observation.bottomLeft()]
                # Vision's corners follow the text's own reading direction
                # (upside-down lettering has its top-left at the bottom
                # right), normalised with the origin bottom-left.
                quad = [(float(p.x) * width, (1.0 - float(p.y)) * height) for p in corners]
                words.append(Word(token, confidence, quad))
                start += len(token) + 1
        return words


class WindowsEngine(Engine):
    """Windows' built-in OCR (Windows.Media.Ocr), through the winrt packages.

    Uses the recogniser for the user's own display languages, which Windows
    installs with them. It reports no per-word confidence, so its words are
    all given the same middling one and the review says so.
    """

    id = "windows"
    label = "Windows OCR (on this PC)"
    CONFIDENCE = 0.7

    def _modules(self):
        from winrt.windows.graphics.imaging import BitmapDecoder  # type: ignore
        from winrt.windows.media.ocr import OcrEngine  # type: ignore
        from winrt.windows.storage.streams import (  # type: ignore
            DataWriter, InMemoryRandomAccessStream)
        # Reading a result walks OcrResult.lines, a vector projected by this
        # package; without it the engine would pass the check and fail mid-read.
        import winrt.windows.foundation.collections  # type: ignore  # noqa: F401
        return BitmapDecoder, OcrEngine, DataWriter, InMemoryRandomAccessStream

    def available(self) -> Tuple[bool, str]:
        if not sys.platform.startswith("win"):
            return False, "only on Windows"
        try:
            _decoder, ocr, _writer, _stream = self._modules()
            if ocr.try_create_from_user_profile_languages() is None:
                return False, "no OCR language is installed for this Windows account"
        except Exception as exc:
            return False, f"the winrt OCR packages are not installed ({type(exc).__name__})"
        return True, "ready"

    def supported_codes(self) -> Tuple[str, ...]:
        try:
            _decoder, ocr, _writer, _stream = self._modules()
            return tuple(str(language.language_tag)
                         for language in ocr.available_recognizer_languages)
        except Exception:
            return ()

    def read(self, image: Image.Image) -> List[Word]:
        import asyncio
        decoder_class, ocr_class, writer_class, stream_class = self._modules()
        stream_bytes = io.BytesIO()
        image.convert("RGB").save(stream_bytes, format="PNG")

        async def run():
            stream = stream_class()
            writer = writer_class(stream)
            writer.write_bytes(list(stream_bytes.getvalue()))
            await writer.store_async()
            stream.seek(0)
            decoder = await decoder_class.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            if self.codes():
                from winrt.windows.globalization import Language  # type: ignore
                engine = ocr_class.try_create_from_language(Language(self.codes()[0]))
            else:
                engine = ocr_class.try_create_from_user_profile_languages()
            return await engine.recognize_async(bitmap)

        # A fresh loop on a thread of its own. The studio's handlers are
        # threads without a loop, but a caller already running one would make
        # run_until_complete refuse, and borrowing another's loop is how the
        # py3.14 "exception in an unrelated task" failures started. The
        # handler threads are not the thread that imported winrt either, so
        # this thread is no stranger to WinRT's implicit apartment than they are.
        import threading
        outcome: Dict[str, Any] = {}

        def work() -> None:
            loop = asyncio.new_event_loop()
            try:
                outcome["result"] = loop.run_until_complete(run())
            except BaseException as exc:  # handed back to the caller below
                outcome["error"] = exc
            finally:
                loop.close()

        worker = threading.Thread(target=work, name="cartovox-windows-ocr", daemon=True)
        worker.start()
        worker.join()
        if "error" in outcome:
            raise outcome["error"]
        result = outcome["result"]
        words: List[Word] = []
        for line in result.lines:
            for word in line.words:
                rect = word.bounding_rect
                words.append(Word(str(word.text), self.CONFIDENCE, _quad_from_box(
                    float(rect.x), float(rect.y), float(rect.width), float(rect.height))))
        return words


#: Where a tesseract program lives when the app was not started from a
#: shell: a Finder-launched app gets a PATH without Homebrew on it.
TESSERACT_PLACES = (
    "/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract", "/usr/bin/tesseract",
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def tesseract_places() -> Tuple[str, ...]:
    """`TESSERACT_PLACES`, and on Windows the per-user install: the
    installer's "just for me" choice puts it under the user's own programs."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return TESSERACT_PLACES
    return (*TESSERACT_PLACES,
            os.path.join(local, "Programs", "Tesseract-OCR", "tesseract.exe"))


class TesseractEngine(Engine):
    """A ``tesseract`` program on this computer, run as a subprocess.

    Sparse-text mode (page segmentation 11), which looks for words anywhere
    rather than for paragraphs -- a map has no paragraphs.
    """

    id = "tesseract"
    label = "Tesseract (installed on this computer)"
    TIMEOUT = 120
    lettering_only = True

    def __init__(self, path: Optional[str] = None):
        self.path = path

    def program(self) -> Optional[str]:
        if self.path:
            return self.path if os.path.isfile(self.path) else None
        found = shutil.which("tesseract")
        if found:
            return found
        for place in tesseract_places():
            if os.path.isfile(place):
                return place
        return None

    def available(self) -> Tuple[bool, str]:
        program = self.program()
        if not program:
            return False, "no tesseract program was found"
        return True, program

    _installed: Dict[str, Tuple[str, ...]] = {}

    def supported_codes(self) -> Tuple[str, ...]:
        """The language data installed beside this tesseract."""
        program = self.program()
        if not program:
            return ()
        if program not in TesseractEngine._installed:
            try:
                listed = subprocess.run(
                    [program, "--list-langs"], capture_output=True, timeout=20,
                    **({"creationflags": 0x08000000} if sys.platform.startswith("win") else {}))
                text = (listed.stdout or b"").decode("utf-8", "replace")
                TesseractEngine._installed[program] = tuple(
                    line.strip() for line in text.splitlines()[1:] if line.strip())
            except (OSError, subprocess.SubprocessError):
                TesseractEngine._installed[program] = ()
        return TesseractEngine._installed[program]

    def read(self, image: Image.Image) -> List[Word]:
        program = self.program()
        if not program:
            return []
        stream = io.BytesIO()
        image.convert("RGB").save(stream, format="PNG")
        completed = subprocess.run(
            # Invented names are in no dictionary: with the word lists on,
            # "VAEL" comes back as "VALE" at zero confidence.
            [program, "stdin", "stdout", "--psm", "11", "-l", "+".join(self.codes() or ("eng",)),
             "-c", "load_system_dawg=0", "-c", "load_freq_dawg=0", "tsv"],
            input=stream.getvalue(), capture_output=True, timeout=self.TIMEOUT,
            **({"creationflags": 0x08000000} if sys.platform.startswith("win") else {}))
        return parse_tesseract_tsv(completed.stdout.decode("utf-8", "replace"))


def parse_tesseract_tsv(text: str) -> List[Word]:
    """Word rows (level 5) of tesseract's TSV output."""
    words: List[Word] = []
    lines = text.splitlines()
    if not lines:
        return words
    header = lines[0].split("\t")
    try:
        index = {name: header.index(name) for name in
                 ("level", "left", "top", "width", "height", "conf", "text")}
    except ValueError:
        return words
    for line in lines[1:]:
        cells = line.split("\t")
        if len(cells) < len(header):
            continue
        try:
            if int(cells[index["level"]]) != 5:
                continue
            confidence = float(cells[index["conf"]])
            box = [float(cells[index[key]]) for key in ("left", "top", "width", "height")]
        except ValueError:
            continue
        token = cells[index["text"]].strip()
        if not token or confidence < 0:
            continue
        words.append(Word(token, confidence / 100.0, _quad_from_box(*box)))
    return words


def _missing_language(engine: Engine, language: str) -> str:
    """Why ``engine`` cannot read ``language`` here, and what would fix it."""
    label = LANGUAGES[language]["label"]
    if engine.id == "tesseract":
        return (f"Tesseract on this computer has no data for {label}. Install its "
                "language data (on a Mac: brew install tesseract-lang; on Linux the "
                "tesseract-ocr language package) and read the names again.")
    if engine.id == "vision":
        return f"Apple's text reader on this Mac does not read {label}."
    return (f"Windows has no OCR language installed for {label}; add it under Settings, "
            "Time & language, Language.")


def engines() -> List[Engine]:
    """Every reader this module knows, most capable first."""
    return [VisionEngine(), WindowsEngine(), TesseractEngine()]


def _how_to_enable() -> str:
    if sys.platform == "darwin":
        return ("On a Mac, CartoVox uses Apple's own text reader. It needs the "
                "desktop app (or pyobjc in the Python that runs a source checkout: "
                "pip install pyobjc-core pyobjc-framework-Cocoa). Installing "
                "Tesseract (brew install tesseract) works too.")
    if sys.platform.startswith("win"):
        return ("On Windows, install an OCR language under Settings, Time & "
                "language, Language (it comes with most display languages), and "
                "for a source checkout the winrt-Windows.Media.Ocr, "
                "winrt-Windows.Graphics.Imaging, winrt-Windows.Storage.Streams "
                "and winrt-Windows.Foundation.Collections packages. Installing "
                "Tesseract works too.")
    return ("Install Tesseract with your package manager (for example "
            "sudo apt install tesseract-ocr) and reopen CartoVox.")


_STATUS: Optional[Dict[str, Any]] = None


def pick_engine(preferred: str = "") -> Optional[Engine]:
    """The first reader that works here, or the named one if it does."""
    for engine in engines():
        if preferred and engine.id != preferred:
            continue
        ok, _why = engine.available()
        if ok:
            return engine
    return None


def status(refresh: bool = False) -> Dict[str, Any]:
    """Which readers work on this computer, cheaply and without reading.

    Kept for the life of the process: whether Vision loads or tesseract is
    installed does not change while the app runs, and the import workshop
    asks on every preview.
    """
    global _STATUS
    if _STATUS is not None and not refresh:
        return _STATUS
    rows = []
    for engine in engines():
        ok, why = engine.available()
        rows.append({"id": engine.id, "label": engine.label, "available": ok,
                     "detail": why if not ok else "",
                     "languages": engine.languages() if ok else []})
    chosen = next((row for row in rows if row["available"]), None)
    _STATUS = {
        "schema_version": SCHEMA_VERSION,
        "available": chosen is not None,
        "engine": chosen["id"] if chosen else None,
        "engine_label": chosen["label"] if chosen else None,
        "engines": rows,
        # What the chosen reader can be asked to read, English first.
        "languages": [{"id": key, "label": row["label"],
                       "available": bool(chosen) and key in chosen["languages"]}
                      for key, row in LANGUAGES.items()],
        "note": ("Names are read on this computer; nothing is sent anywhere."
                 if chosen else
                 "No text reader is available on this computer, so names cannot "
                 "be read from the picture. " + _how_to_enable()),
        "how_to_enable": _how_to_enable(),
    }
    return _STATUS


# ---------------------------------------------------------------------------
# Reading: tiles, turns and merging
# ---------------------------------------------------------------------------

_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
_EDGE_JUNK = " .,;:!?'\"`~|_-—–()[]{}<>@#*•°©®"


def clean_token(text: str) -> str:
    """A word without the punctuation a reader makes of dots and ticks."""
    return str(text or "").strip().strip(_EDGE_JUNK)


def _trim_quad(quad, raw: str, token: str):
    """The box of ``token`` inside the box a reader gave for ``raw``.

    A town dot is often read as part of its name ("@Aldmere"); cleaning the
    text drops the "@" but the box still covers the dot, which then hides it
    from `find_marks`. The box is cut back by the share of characters
    dropped from each end.
    """
    raw = str(raw or "").strip()
    start = raw.find(token)
    if start < 0 or len(token) == len(raw):
        return quad
    head, tail = start / len(raw), (len(raw) - start - len(token)) / len(raw)
    q = np.asarray(quad, dtype=float)
    top = (q[1] - q[0], q[0])
    bottom = (q[2] - q[3], q[3])
    return [tuple(top[1] + top[0] * head), tuple(top[1] + top[0] * (1 - tail)),
            tuple(bottom[1] + bottom[0] * (1 - tail)), tuple(bottom[1] + bottom[0] * head)]


#: Han characters, kana and hangul: one of them carries a syllable or a
#: word where a Latin letter carries a sound, so a two-character name ("東海")
#: says as much as a five-letter one. Letter counts that judge whether a
#: reading is a name count each of these as `SYLLABIC_WEIGHT` letters.
_SYLLABIC = re.compile("[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]")
SYLLABIC_WEIGHT = 2.5


def letter_weight(text: str) -> float:
    """How many letters' worth of lettering ``text`` holds."""
    syllabic = len(_SYLLABIC.findall(text))
    return len(_LETTER.findall(text)) - syllabic + SYLLABIC_WEIGHT * syllabic


def plausible(text: str) -> bool:
    """Lettering, not a dot or a mountain glyph read as a character."""
    letters = len(_LETTER.findall(text))
    return letters >= 1 and letters >= 0.6 * len(text.replace(" ", ""))


def _turned(image: Image.Image, turn: float) -> Tuple[Image.Image, np.ndarray]:
    """The picture turned so text sloping at ``turn`` degrees reads level.

    Returns the turned picture and the 2x3 affine that takes its pixels back
    to the original's.
    """
    import cv2
    if abs(turn) < 1e-6:
        return image, np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    array = np.asarray(image.convert("RGB"))
    height, width = array.shape[:2]
    centre = (width / 2.0, height / 2.0)
    forward = cv2.getRotationMatrix2D(centre, float(turn), 1.0)
    cos, sin = abs(forward[0, 0]), abs(forward[0, 1])
    new_w = int(math.ceil(height * sin + width * cos))
    new_h = int(math.ceil(height * cos + width * sin))
    forward[0, 2] += new_w / 2.0 - centre[0]
    forward[1, 2] += new_h / 2.0 - centre[1]
    background = tuple(int(v) for v in np.median(array.reshape(-1, 3), axis=0))
    turned = cv2.warpAffine(array, forward, (new_w, new_h), flags=cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=background)
    return Image.fromarray(turned), cv2.invertAffineTransform(forward)


def _tiles(width: int, height: int, tile: Optional[int] = None,
           overlap: Optional[int] = None) -> Iterable[Tuple[int, int, int, int]]:
    tile = TILE if tile is None else tile
    overlap = TILE_OVERLAP if overlap is None else overlap
    step = max(1, tile - overlap)

    def starts(extent: int) -> List[int]:
        if extent <= tile:
            return [0]
        points = list(range(0, extent - tile, step)) + [extent - tile]
        return sorted(set(points))
    for top in starts(height):
        for left in starts(width):
            yield left, top, min(width, left + tile), min(height, top + tile)


def lettering_layer(image: Image.Image) -> Tuple[Image.Image, np.ndarray]:
    """Dark-on-light lettering alone: the ink, without the map's lines.

    Ink is whatever is clearly darker than the ground around it (so blue
    sea lettering counts as well as black). Of that ink, what is too large
    to be a letter -- a coastline, a frame, a river -- or a long thin
    stroke is dropped, leaving letters, dots and small glyphs on white.
    Returns the layer and the ink mask it was cut from.
    """
    import cv2
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    background = cv2.blur(gray, (41, 41))
    ink = ((background - gray) > 40).astype(np.uint8)
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = np.zeros(count, dtype=bool)
    for index in range(1, count):
        _x, _y, w, h, area = (int(v) for v in stats[index])
        longest = max(w, h)
        if longest > 220 or (longest > 90 and area / float(w * h) < 0.08):
            continue
        keep[index] = True
    letters = keep[labels]
    return Image.fromarray(np.where(letters, 0, 255).astype(np.uint8)), letters


def _inside(quad: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Which points lie inside a convex quad (either winding)."""
    signs = []
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        signs.append((b[0] - a[0]) * (points[:, 1] - a[1])
                     - (b[1] - a[1]) * (points[:, 0] - a[0]))
    signs = np.asarray(signs)
    return np.all(signs >= 0, axis=0) | np.all(signs <= 0, axis=0)


def _samples(quad: np.ndarray, across: int = 3, along: int = 6) -> np.ndarray:
    points = []
    for s in np.linspace(0.1, 0.9, along):
        top = quad[0] + (quad[1] - quad[0]) * s
        bottom = quad[3] + (quad[2] - quad[3]) * s
        for t in np.linspace(0.2, 0.8, across):
            points.append(top + (bottom - top) * t)
    return np.asarray(points)


def overlap(a: Word, b: Word) -> float:
    """How much of the smaller word lies inside the other, 0..1.

    Measured on the words' own turned boxes, not their upright bounds: a
    word read at a slope has upright bounds far larger than its ink, and
    those were colliding with the level words beside it.
    """
    qa, qb = np.asarray(a.quad, dtype=float), np.asarray(b.quad, dtype=float)
    small, large = (qa, qb) if a.width * a.height <= b.width * b.height else (qb, qa)
    return float(_inside(large, _samples(small)).mean())


def _score(word: Word) -> float:
    """Confidence, shaded for fragments: of two readings of one place, the
    longer is usually the whole word and the shorter a piece of it."""
    letters = len(_LETTER.findall(word.text))
    length = min(1.0, 0.55 + 0.1 * letters)
    return float(word.confidence) * (letters / max(len(word.text), 1)) * length


def ink_slope(letters: np.ndarray, quad: Sequence[Tuple[float, float]]
              ) -> Optional[Tuple[float, float]]:
    """The slope of the lettering inside a box, and how clearly it runs.

    A word of several letters is ink stretched along its baseline, so the
    principal axis of its ink pixels is the line it was written on. Returns
    ``(degrees, elongation)`` or None when there is too little ink.
    """
    import cv2
    q = np.asarray(quad, dtype=float)
    height, width = letters.shape
    x0, y0 = max(0, int(q[:, 0].min())), max(0, int(q[:, 1].min()))
    x1, y1 = min(width, int(math.ceil(q[:, 0].max())) + 1), min(height, int(math.ceil(q[:, 1].max())) + 1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    region = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    cv2.fillConvexPoly(region, np.round(q - [x0, y0]).astype(np.int32), 1)
    ys, xs = np.nonzero(region.astype(bool) & letters[y0:y1, x0:x1])
    if xs.size < 20:
        return None
    cov = np.cov(np.vstack([xs, ys]).astype(float))
    values, vectors = np.linalg.eigh(cov)
    major = vectors[:, 1]
    elongation = float(math.sqrt(max(values[1], 1e-9) / max(values[0], 1e-9)))
    return math.degrees(math.atan2(major[1], major[0])), elongation


def _slope_agrees(word: Word, letters: np.ndarray) -> bool:
    """False when the ink under a word runs clearly at another slope.

    Every turn reads the whole picture, and a reader shown level lettering
    turned 30 degrees still tries: it returns fragments ("Cy", "uy") over a
    word that the level pass read whole. Their slope is the pass's, not the
    ink's, which is how they are told apart.
    """
    if len(word.text) < 3:
        return True
    # A level reading of three letters or more is wider than it is tall.
    # Vision reads a vertical name even in the upright pass, but boxes it
    # upright, so its box, not its ink, gives it away.
    if word.width < 0.25 * len(word.text) * word.height:
        return False
    found = ink_slope(letters, word.quad)
    if found is None:
        return True
    slope, elongation = found
    if elongation < 2.2:
        return True
    difference = abs((word.angle - slope + 90.0) % 180.0 - 90.0)
    return difference <= 18.0


def merge_words(words: Sequence[Word]) -> List[Word]:
    """One word per place, from readings that overlap.

    Tiles overlap and every turn reads the whole picture, so most words
    arrive several times, some whole and some cut or garbled. Where two
    readings cover the same ground the better one stays: a reading that
    contains a shorter one and scores near it wins (a tile edge cut
    "Brindle" out of "Brindlemoor"); otherwise the higher score does.
    """
    kept: List[Word] = []
    for word in sorted(words, key=lambda w: (-_score(w), -len(w.text))):
        clash = None
        for index, other in enumerate(kept):
            if overlap(word, other) >= 0.35:
                clash = index
                break
        if clash is None:
            kept.append(word)
            continue
        other = kept[clash]
        if (len(word.text) > len(other.text) + 1
                and word.width * word.height > other.width * other.height
                and _score(word) >= 0.8 * _score(other)
                and abs(word.height - other.height) < 0.5 * max(word.height, other.height)):
            kept[clash] = word
    return kept


def read_words(image: Image.Image, engine: Engine,
               turns: Optional[Sequence[float]] = None,
               progress: Optional[Callable[[int, int], None]] = None
               ) -> Tuple[List[Word], Dict[str, Any]]:
    """Every word on the picture, in its pixels, merged across passes."""
    turns = tuple(turns if turns is not None else (engine.turns or DEFAULT_TURNS))
    width, height = image.size
    longest = max(width, height)
    scale = min(2.0, MIN_READ_EDGE / longest) if longest < MIN_READ_EDGE \
        else min(1.0, READ_EDGE / longest)
    working = image.convert("RGB")
    if abs(scale - 1.0) > 1e-6:
        working = working.resize((max(1, round(width * scale)), max(1, round(height * scale))),
                                 Image.Resampling.LANCZOS)
    layer, letters = lettering_layer(working)
    source = layer.convert("RGB") if engine.lettering_only else working
    found: List[Word] = []
    passes = raw = disagreed = 0
    started = time.monotonic()
    plan = []
    for turn in turns:
        turned, back = _turned(source, turn)
        plan.append((turn, turned, back, list(_tiles(*turned.size))))
    total = sum(len(row[3]) for row in plan)
    for turn, turned, back, tiles in plan:
        for left, top, right, bottom in tiles:
            words = engine.read(turned.crop((left, top, right, bottom)))
            passes += 1
            if progress:
                progress(passes, total)
            for word in words:
                raw += 1
                token = clean_token(word.text)
                if not token or not plausible(token):
                    continue
                quad = []
                for x, y in _trim_quad(word.quad, word.text, token):
                    px, py = x + left, y + top
                    quad.append((back[0, 0] * px + back[0, 1] * py + back[0, 2],
                                 back[1, 0] * px + back[1, 1] * py + back[1, 2]))
                candidate = Word(token, max(0.0, min(1.0, float(word.confidence))),
                                 quad, float(turn))
                if not _slope_agrees(candidate, letters):
                    disagreed += 1
                    continue
                found.append(candidate)
    merged = merge_words(found)
    for word in merged:
        word.quad = [(x / scale, y / scale) for x, y in word.quad]
    return merged, {"passes": passes, "turns": [float(t) for t in turns],
                    "words_read": raw, "words_kept": len(merged),
                    "wrong_slope": disagreed,
                    "read_scale": round(scale, 3),
                    "seconds": round(time.monotonic() - started, 2)}


# ---------------------------------------------------------------------------
# Grouping words into labels
# ---------------------------------------------------------------------------

def _angle_between(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _follows(a: Word, b: Word) -> Optional[float]:
    """The gap from ``a`` to ``b`` when ``b`` continues ``a``'s line, else None.

    Continuing means: a similar slope and size, the same baseline (measured
    across the pair's shared direction, which is what lets a line bend word
    by word), and ``b`` starting a short way after ``a`` ends. Single letters
    set wide apart -- the spaced capitals of a sea or a realm -- may sit
    further apart than words do.

    A word of one or two letters has no slope worth the name: Vision boxes
    the "of" of a vertical "Gulf of Tern" upright, like a level word. Beside
    a longer word it takes that word's slope, and its height (an "of" is
    mostly x-height) is allowed to differ more.
    """
    short_a, short_b = len(a.text) <= 2, len(b.text) <= 2
    borrowed = short_a != short_b
    if not borrowed and _angle_between(a.angle, b.angle) > 25.0:
        return None
    ha, hb = a.height, b.height
    if borrowed:
        # Measured across the long word's line, which is the short one's too.
        long_word = b if short_a else a
        direction = long_word.direction
        normal = np.array([-direction[1], direction[0]])
        short_word = a if short_a else b
        span = np.asarray(short_word.quad, dtype=float) @ normal
        if short_a:
            ha = float(span.max() - span.min())
        else:
            hb = float(span.max() - span.min())
    else:
        direction = a.direction + b.direction
        norm = float(np.hypot(*direction))
        if norm < 1e-6:
            return None
        direction = direction / norm
        normal = np.array([-direction[1], direction[0]])
    if max(ha, hb) > (1.9 if borrowed else 1.6) * max(min(ha, hb), 1e-6):
        return None
    offset = b.centre - a.centre
    along = float(offset @ direction)
    qa, qb = np.asarray(a.quad, dtype=float), np.asarray(b.quad, dtype=float)
    # Across the line, measured where the two words meet: the end of one to
    # the start of the next. Between their centres instead, a bent name's
    # words drift apart by the bend (a sea name on an arc failed here).
    dir_a = direction if short_a and borrowed else a.direction
    dir_b = direction if short_b and borrowed else b.direction
    end_a = a.centre + dir_a * float(np.max((qa - a.centre) @ dir_a))
    start_b = b.centre + dir_b * float(np.min((qb - b.centre) @ dir_b))
    across = min(abs(float(offset @ normal)), abs(float((start_b - end_a) @ normal)))
    mean_h = (ha + hb) / 2.0
    if along <= 0 or across > 0.55 * mean_h:
        return None
    gap = float(np.min(qb @ direction) - np.max(qa @ direction))
    short = short_a or short_b
    if gap < -0.35 * mean_h or gap > (2.4 if short else 1.3) * mean_h:
        return None
    return gap


@dataclass
class Label:
    words: List[Word]
    gaps: List[float] = field(default_factory=list)
    lines: int = 1

    @property
    def height(self) -> float:
        return float(np.median([w.height for w in self.words]))

    @property
    def capitals(self) -> bool:
        """Set in capitals throughout, as a realm's name usually is."""
        letters = [ch for w in self.words for ch in _LETTER.findall(w.text)]
        return len(letters) >= 4 and not any(ch.islower() for ch in letters)

    @property
    def confidence(self) -> float:
        weights = np.array([max(len(w.text), 1) for w in self.words], dtype=float)
        return float(np.average([w.confidence for w in self.words], weights=weights))

    @property
    def angle(self) -> float:
        vector = np.sum([w.direction * w.width for w in self.words], axis=0)
        return math.degrees(math.atan2(vector[1], vector[0]))

    def points(self) -> np.ndarray:
        return np.asarray([p for w in self.words for p in w.quad], dtype=float)

    def bounds(self) -> Tuple[float, float, float, float]:
        pts = self.points()
        return (float(pts[:, 0].min()), float(pts[:, 1].min()),
                float(pts[:, 0].max()), float(pts[:, 1].max()))

    def text(self) -> str:
        """The words in reading order; wide-set capitals joined back up."""
        if not self.words:
            return ""
        letter_gaps = [gap for word, nxt, gap in zip(self.words, self.words[1:], self.gaps)
                       if len(word.text) == 1 and len(nxt.text) == 1 and gap is not None]
        tight = min(letter_gaps) if letter_gaps else None
        parts = [self.words[0].text]
        for word, nxt, gap in zip(self.words, self.words[1:], self.gaps):
            joined = (gap is not None and tight is not None
                      and len(word.text) == 1 and len(nxt.text) == 1
                      and gap <= max(1.7 * tight, tight + 0.25 * self.height))
            parts.append(("" if joined else " ") + nxt.text)
        return _tidy_case("".join(parts))


def _tidy_case(text: str) -> str:
    """Spaced capitals read as capitals; show them as a name.

    "KINGDOM OF VAEL" is how the map set it, not how the name is spelt, so
    an all-capitals label is given title case with its small words kept
    small. Mixed case is the author's and is left alone.
    """
    letters = _LETTER.findall(text)
    if len(letters) < 3 or any(ch.islower() for ch in letters):
        return text
    small = {"of", "the", "and", "a", "an", "in", "on", "at", "by", "to", "de", "du", "la", "le"}
    words = text.lower().split(" ")
    return " ".join(w if (i and w in small) else w[:1].upper() + w[1:]
                    for i, w in enumerate(words))


def _chains(words: Sequence[Word]) -> List[Label]:
    """Words linked into lines by mutual nearest continuation."""
    count = len(words)
    best_next: Dict[int, Tuple[float, int]] = {}
    best_prev: Dict[int, Tuple[float, int]] = {}
    centres = np.asarray([w.centre for w in words]) if count else np.zeros((0, 2))
    reach = np.asarray([3.5 * w.height + w.width for w in words]) if count else np.zeros(0)
    for i in range(count):
        near = np.nonzero(np.hypot(*(centres - centres[i]).T) <= reach[i] + reach)[0]
        for j in near:
            if i == j:
                continue
            gap = _follows(words[i], words[int(j)])
            if gap is None:
                continue
            if i not in best_next or gap < best_next[i][0]:
                best_next[i] = (gap, int(j))
    for i, (gap, j) in best_next.items():
        if j not in best_prev or gap < best_prev[j][0]:
            best_prev[j] = (gap, i)
    links = {i: (gap, j) for i, (gap, j) in best_next.items() if best_prev.get(j, (0, -1))[1] == i}
    heads = [i for i in range(count) if i not in {j for _g, j in links.values()}]
    labels: List[Label] = []
    seen = set()
    for head in heads:
        chain, gaps = [head], []
        current = head
        while current in links and links[current][1] not in seen and links[current][1] not in chain:
            gap, current = links[current]
            chain.append(current)
            gaps.append(gap)
        seen.update(chain)
        labels.append(Label([words[i] for i in chain], gaps))
    # A cycle has no head; its words are returned one per label.
    labels.extend(Label([words[i]]) for i in range(count) if i not in seen)
    return labels


def _stack(labels: List[Label]) -> List[Label]:
    """Join a name set over two level lines ("Kingdom" over "of Vael").

    Only for level lines of one size, the second directly under the first
    and centred with it, a line apart at most -- which a town's name and the
    next town's below it almost never are.
    """
    merged = True
    while merged:
        merged = False
        for i, upper in enumerate(labels):
            if abs(upper.angle) > 12:
                continue
            ux0, uy0, ux1, uy1 = upper.bounds()
            for j, lower in enumerate(labels):
                if i == j or abs(lower.angle) > 12:
                    continue
                if max(upper.height, lower.height) > 1.3 * min(upper.height, lower.height):
                    continue
                lx0, ly0, lx1, ly1 = lower.bounds()
                h = (upper.height + lower.height) / 2
                gap = ly0 - uy1
                if not (-0.2 * h <= gap <= 0.9 * h):
                    continue
                if abs((ux0 + ux1) / 2 - (lx0 + lx1) / 2) > 0.3 * max(ux1 - ux0, lx1 - lx0):
                    continue
                labels[i] = Label(upper.words + lower.words, upper.gaps + [None] + lower.gaps,
                                  upper.lines + lower.lines)
                del labels[j]
                merged = True
                break
            if merged:
                break
    return labels


#: How sure a reading must be to reach the review, by how many letters it
#: has. Map ink that is not lettering -- mountain strokes, hatching, a
#: compass rose -- reads as short fragments ("AS", "nen", "Aoa") at middling
#: confidence, while names are longer or read cleanly. Under three letters
#: nothing is offered: Vision reads a mountain stroke as "LL" at full
#: confidence, and a two-letter name is rarer than that.
REVIEW_FLOOR = ((5, 0.45), (3, 0.8))


def worth_reviewing(label: "Label") -> bool:
    text = label.text()
    letters = letter_weight(text)
    # A run of short fragments is hatching, not a name: every name with more
    # than one word has one of four letters or more ("Isle of Ys").
    tokens = [t for t in text.split(" ") if t]
    if len(tokens) > 1 and max(letter_weight(t) for t in tokens) < 4:
        return False
    for least, floor in REVIEW_FLOOR:
        if letters >= least:
            return label.confidence >= floor
    return False


def _trim(label: Label) -> Label:
    """Drop a stray fragment from either end of a line.

    A glyph beside a name -- a mountain stroke read as "NV" before "The
    Ashen Peaks" -- chains onto it like a word. A fragment of two letters or
    fewer at an end goes when it is unsure, or when it is capitals beside
    lettering that is not.
    """
    def stray(word: Word) -> bool:
        if letter_weight(word.text) > 2:
            return False
        rest = [w.text for w in label.words if w is not word]
        shouting = word.text.isupper() and any(ch.islower() for t in rest for ch in t)
        return word.confidence < 0.75 or shouting
    words, gaps = list(label.words), list(label.gaps)
    while len(words) > 1 and stray(words[0]):
        words.pop(0)
        gaps.pop(0)
    while len(words) > 1 and stray(words[-1]):
        words.pop()
        gaps.pop()
    return Label(words, gaps, label.lines)


def group_words(words: Sequence[Word]) -> List[Label]:
    """Words into labels: lines along a shared (possibly bending) baseline,
    trimmed of stray fragments, then two-line names stacked."""
    return _stack([_trim(label) for label in _chains(list(words))])


# ---------------------------------------------------------------------------
# Where a label sits: marks, ground and kind
# ---------------------------------------------------------------------------

def find_marks(image: Image.Image, avoid: Sequence[Sequence[Tuple[float, float]]] = ()
               ) -> List[Dict[str, float]]:
    """Town dots: small, round, filled dark marks, away from the lettering.

    A map's settlements are dots, rings or small castles; the ones a
    position alone can find are the compact filled ones. Mountain glyphs and
    coast lines are strokes (low fill) and letters are inside ``avoid``.
    """
    import cv2
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    height, width = gray.shape
    scale = min(1.0, 3000.0 / max(width, height))
    if scale < 1.0:
        gray = cv2.resize(gray, (max(1, int(width * scale)), max(1, int(height * scale))),
                          interpolation=cv2.INTER_AREA)
    background = cv2.blur(gray, (41, 41))
    dark = ((background - gray) > 55).astype(np.uint8)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(dark, connectivity=8)
    marks = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < 10 or w > 60 or h > 60:
            continue
        if not (0.6 <= w / max(h, 1) <= 1.6):
            continue
        if area / float(w * h) < 0.55:
            continue
        cx, cy = (float(v) / scale for v in centroids[index])
        if any(_inside(np.asarray(quad, dtype=float), np.array([[cx, cy]]))[0]
               for quad in avoid):
            continue
        marks.append({"x": cx, "y": cy, "size": max(w, h) / scale})
    return marks


def find_lines(image: Image.Image) -> Tuple[np.ndarray, float]:
    """Long thin ink -- rivers, roads, coasts, borders -- as a mask.

    The strokes `lettering_layer` drops as too long to be letters. Returns
    the mask and the scale it was taken at (at most 3,000 px on its long
    side).
    """
    import cv2
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    height, width = gray.shape
    scale = min(1.0, 3000.0 / max(width, height))
    if scale < 1.0:
        gray = cv2.resize(gray, (max(1, int(width * scale)), max(1, int(height * scale))),
                          interpolation=cv2.INTER_AREA)
    background = cv2.blur(gray, (41, 41))
    ink = ((background - gray) > 40).astype(np.uint8)
    count, labels, stats, _centres = cv2.connectedComponentsWithStats(ink, connectivity=8)
    line = np.zeros(count, dtype=bool)
    for index in range(1, count):
        _x, _y, w, h, area = (int(v) for v in stats[index])
        longest = max(w, h)
        line[index] = longest > 90 * scale and area / float(w * h) < 0.2
    return line[labels], scale


def _along_river(label: "Label", lines: Tuple[np.ndarray, float], ground: Optional["Ground"],
                 width: int, height: int) -> bool:
    """A name laid along a line that runs inland: a river's.

    Map-makers set a river's name beside it and parallel to it. A coast is
    a line too, but half its pixels sit on water; a river's are on land.
    """
    mask, scale = lines
    if ground is None or len(label.words) == 0:
        return False
    direction = np.sum([w.direction * w.width for w in label.words], axis=0)
    norm = float(np.hypot(*direction))
    if norm < 1e-6:
        return False
    direction = direction / norm
    normal = np.array([-direction[1], direction[0]])
    pts = label.points()
    centre = pts.mean(axis=0)
    half = float(np.max(np.abs((pts - centre) @ direction)))
    reach = 1.6 * label.height
    corners = [centre + direction * a + normal * b
               for a, b in ((-half, -reach), (half, -reach), (half, reach), (-half, reach))]
    xs = [c[0] * scale for c in corners]
    ys = [c[1] * scale for c in corners]
    rows, cols = mask.shape
    x0, x1 = max(0, int(min(xs))), min(cols, int(max(xs)) + 1)
    y0, y1 = max(0, int(min(ys))), min(rows, int(max(ys)) + 1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return False
    ys_, xs_ = np.nonzero(mask[y0:y1, x0:x1])
    if xs_.size < 10:
        return False
    points = np.column_stack([(xs_ + x0) / scale, (ys_ + y0) / scale])
    inside = _inside(np.asarray(corners), points)
    points = points[inside]
    if len(points) < max(10, 0.5 * half * scale):
        return False
    cov = np.cov(points.T)
    values, vectors = np.linalg.eigh(cov)
    slope = math.degrees(math.atan2(vectors[1, 1], vectors[0, 1]))
    if abs((label.angle - slope + 90.0) % 180.0 - 90.0) > 20.0:
        return False
    step = max(1, len(points) // 40)
    on_land = [ground.water(x / width, y / height) for x, y in points[::step]]
    known = [not w for w in on_land if w is not None]
    return bool(known) and sum(known) / len(known) >= 0.85


#: Words that say what a name is, whatever it is written over. English only,
#: and only a hint: the review shows the reason and the author decides.
KEYWORDS = {
    "sea": ("sea", "ocean", "bay", "gulf", "strait", "straits", "sound", "lake",
            "loch", "deep", "reach", "channel", "firth", "cove", "lagoon", "mere"),
    "mountain": ("mountains", "mountain", "mount", "mt", "mts", "peaks", "peak",
                 "range", "hills", "spine", "teeth", "heights", "crags", "fells"),
    "river": ("river", "r", "brook", "stream", "creek", "run", "falls"),
    "realm": ("kingdom", "empire", "realm", "duchy", "republic", "principality",
              "dominion", "march", "marches", "barony", "county", "caliphate",
              "khanate", "confederacy", "league", "sultanate", "province"),
    "region": ("forest", "wood", "woods", "desert", "marsh", "marshes", "plains",
               "vale", "valley", "wastes", "waste", "isle", "isles", "island",
               "islands", "moor", "moors", "downs", "wilds", "fen", "fens",
               "steppe", "jungle", "swamp", "tundra", "coast", "heath", "weald",
               "bog", "bogs", "mire", "mires", "swamps", "bayou", "taiga"),
}


def keyword_kind(text: str) -> Optional[Tuple[str, str]]:
    words = [w for w in re.split(r"[^\w']+", text.lower()) if w]
    for kind in ("realm", "sea", "mountain", "river", "region"):
        for word in words:
            if word in KEYWORDS[kind] and not (word == "r" and len(words) == 1):
                return kind, f"the word “{word}”"
    return None


@dataclass
class Ground:
    """What lies under a point of the picture, as the importer read it.

    ``water(x, y)`` is True, False or None (off the sheet); ``high(x, y)``
    says whether the ground is high (None when the picture says nothing
    about height). Both take fractions of the picture.
    """

    water: Callable[[float, float], Optional[bool]]
    high: Callable[[float, float], Optional[bool]] = lambda _x, _y: None


def _footprint(label: Label, width: int, height: int, samples: int = 5) -> List[Tuple[float, float]]:
    """Points spread over the label's words, as picture fractions."""
    points = []
    for word in label.words:
        q = np.asarray(word.quad, dtype=float)
        for s in np.linspace(0.1, 0.9, samples):
            for t in (0.3, 0.7):
                top = q[0] + (q[1] - q[0]) * s
                bottom = q[3] + (q[2] - q[3]) * s
                p = top + (bottom - top) * t
                points.append((float(p[0]) / width, float(p[1]) / height))
    return points


def classify_labels(labels: Sequence[Label], ground: Optional[Ground],
             marks: Sequence[Mapping[str, float]], width: int, height: int,
             lines: Optional[Tuple[np.ndarray, float]] = None
             ) -> List[Dict[str, Any]]:
    """A suggested kind for every label, with the reason, and its anchor.

    In order: a word in the name that says what it is ("Gulf of Tern");
    lettering over water; a name beside a town dot; a name over high
    ground; a name laid along an inland line (a river); then size against the map's other lettering -- the largest
    names on a map are its realms, the middling ones its regions. A
    settlement is anchored on its dot, everything else on its lettering.
    """
    typical = float(np.median([label.height for label in labels])) if labels else 1.0
    out = []
    for label in labels:
        x0, y0, x1, y1 = label.bounds()
        centre = label.points().mean(axis=0)
        anchor = (float(centre[0]), float(centre[1]))
        text = label.text()
        kind, reason = "other", "no strong clue; small lettering on land"
        points = _footprint(label, width, height)
        over_water = over_high = None
        if ground is not None and points:
            water = [ground.water(x, y) for x, y in points]
            known = [w for w in water if w is not None]
            over_water = (sum(known) / len(known)) if known else None
            high = [ground.high(x, y) for x, y in points]
            known_high = [h for h in high if h is not None]
            over_high = (sum(known_high) / len(known_high)) if known_high else None
        # The nearest dot within reach of the lettering's ends.
        mark = None
        reach = 1.8 * label.height
        for candidate in marks:
            if candidate["size"] > 1.6 * label.height:
                continue
            dx = max(x0 - candidate["x"], 0.0, candidate["x"] - x1)
            dy = max(y0 - candidate["y"], 0.0, candidate["y"] - y1)
            distance = math.hypot(dx, dy)
            if distance <= reach and (mark is None or distance < mark[0]):
                mark = (distance, candidate)
        hinted = keyword_kind(text)
        size = label.height / max(typical, 1e-6)
        if hinted:
            kind, reason = hinted[0], f"{hinted[1]} in the name"
        elif over_water is not None and over_water >= 0.6:
            kind, reason = "sea", "written over water"
        elif mark is not None and size < 1.5:
            kind, reason = "settlement", "written beside a town mark"
        elif over_high is not None and over_high >= 0.5:
            kind, reason = "mountain", "written over high ground"
        elif lines is not None and _along_river(label, lines, ground, width, height):
            kind, reason = "river", "written along a line running inland"
        elif size >= 1.9 or (size >= 1.15 and label.capitals):
            # Realms are set largest, and in capitals; a region's name is
            # large too but usually in the map's italic or roman.
            kind, reason = "realm", ("set in large capitals" if label.capitals
                                     else "among the largest lettering on the map")
        elif size >= 1.15:
            kind, reason = "region", "larger than the map's town names"
        if kind == "settlement" and mark is not None:
            anchor = (mark[1]["x"], mark[1]["y"])
        out.append({
            "text": text,
            "kind": kind,
            "kind_reason": reason,
            "confidence": round(label.confidence, 3),
            "box": [round(x0 / width, 5), round(y0 / height, 5),
                    round(x1 / width, 5), round(y1 / height, 5)],
            "quads": [[[round(x / width, 5), round(y / height, 5)] for x, y in w.quad]
                      for w in label.words],
            "words": [{"text": w.text, "confidence": round(w.confidence, 3)}
                      for w in label.words],
            "angle": round(label.angle, 1),
            "lines": label.lines,
            "height": round(label.height / height, 5),
            "x": round(anchor[0] / width, 5),
            "y": round(anchor[1] / height, 5),
            "over_water": None if over_water is None else round(over_water, 2),
            "status": "pending",
        })
    return out


# ---------------------------------------------------------------------------
# The picture and the importer's sheet
# ---------------------------------------------------------------------------

def reading_picture(data: Any) -> Tuple[Image.Image, Tuple[int, int]]:
    """The upload as the importer sees it, EXIF turn applied, in RGB, and
    the picture's own size.

    The picture is read in bands (world/import_picture.py). One the old
    whole-decode cap allowed is assembled as before, pixel for pixel; a
    bigger one is read at the size the word reader works at (``READ_EDGE``
    on its long side, the same LANCZOS filter), so a 16K map costs a
    4,800-pixel picture. Positions are fractions either way.
    """
    from .import_picture import (WHOLE_DECODE_PIXELS, PictureTooLarge,
                                 open_picture as read_picture)
    try:
        picture = read_picture(data)
    except PictureTooLarge as exc:
        raise ValueError(str(exc)) from exc
    except Image.DecompressionBombError as exc:  # pragma: no cover - our cap speaks first
        raise ValueError("That image has too many pixels to read") from exc
    turned = picture.orientation in {5, 6, 7, 8}
    size = (picture.height, picture.width) if turned else picture.size
    if picture.width * picture.height <= WHOLE_DECODE_PIXELS:
        if not picture.streamed:
            return picture.upright(picture.whole()).convert("RGB"), size
        rgb = Image.new("RGB", picture.size)
        for top, band in picture.bands():
            rgb.paste(band.convert("RGB"), (0, top))
        return picture.upright(rgb).convert("RGB"), size
    from .import_picture import resize_bands
    scale = READ_EDGE / max(picture.size)
    target = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
    if not picture.streamed:
        working = picture.thumbnail(target, Image.Resampling.LANCZOS)
    else:
        working = resize_bands(
            lambda rows: ((top, band.convert("RGB")) for top, band in picture.bands(rows)),
            picture.size, "RGB", target, Image.Resampling.LANCZOS,
            band_rows=lambda multiple=1, **_: picture.band_rows(multiple, bytes_per_pixel=4))
    return picture.upright(working).convert("RGB"), size


def open_picture(data: Any) -> Image.Image:
    """The upload as the importer sees it: EXIF turn applied, in RGB."""
    return reading_picture(data)[0]


def sheet_point(x: float, y: float, frame: Optional[Mapping[str, Any]],
                shape: Sequence[int], working_shape: Sequence[int],
                operations: Sequence[Mapping[str, Any]] = ()
                ) -> Optional[Tuple[float, float]]:
    """Where a point of the picture lands on the importer's cleaned sheet.

    ``x``, ``y`` are fractions of the picture; the answer is fractions of
    the sheet generation receives, or None when the point was cropped away.
    The steps are `read_source`'s frame crop and `apply_operations`'
    crop, quarter turn, flip and seam roll, in the author's order;
    ``working_shape`` is the sheet's size before the operations, which is
    what a crop's pixel numbers refer to.
    """
    fx, fy = float(x), float(y)
    if frame and frame.get("applied") and frame.get("homography"):
        # A photographed sheet, squared up: the picture's pixel through the
        # sheet's perspective (world/drawn_outline.py).
        matrix = np.asarray(frame["homography"], dtype=float)
        point = matrix @ np.array([fx * float(shape[1]), fy * float(shape[0]), 1.0])
        if abs(point[2]) < 1e-12:
            return None
        fx, fy = point[0] / point[2], point[1] / point[2]
    elif frame and frame.get("applied") and frame.get("bounds"):
        left, top, right, bottom = (float(v) for v in frame["bounds"])
        rows, cols = float(shape[0]), float(shape[1])
        fx = (fx * cols - left) / max(right - left, 1e-9)
        fy = (fy * rows - top) / max(bottom - top, 1e-9)
    if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
        return None
    rows, cols = int(working_shape[0]), int(working_shape[1])
    from .import_workshop import OPERATIONS
    for step in operations or []:
        name = str((step or {}).get("op") or "").strip().lower()
        if name not in OPERATIONS:
            continue
        try:
            if name == "crop":
                top = max(0, int(step.get("top", 0)))
                left = max(0, int(step.get("left", 0)))
                bottom = min(rows, int(step.get("bottom", rows)))
                right = min(cols, int(step.get("right", cols)))
                if bottom - top < 2 or right - left < 2:
                    continue
                fx = (fx * cols - left) / (right - left)
                fy = (fy * rows - top) / (bottom - top)
                rows, cols = bottom - top, right - left
                if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
                    return None
            elif name == "rotate":
                # np.rot90 turns counter-clockwise: a point's column becomes
                # its distance from the bottom, its row its column.
                for _ in range(int(step.get("quarter_turns", 1)) % 4):
                    fx, fy = fy, 1.0 - fx
                    rows, cols = cols, rows
            elif name == "flip":
                if str(step.get("axis", "vertical")) == "vertical":
                    fy = 1.0 - fy
                else:
                    fx = 1.0 - fx
            elif name == "roll":
                fx = (fx + int(step.get("columns", 0)) / max(cols, 1)) % 1.0
        except (TypeError, ValueError):
            continue
    return fx, fy


def _sheet_ground(data: bytes, filename: str, operations, kind: str,
                  sea_level: Optional[float], ocean_sensitivity: float,
                  crop_frame: bool, max_source_bytes: int):
    """The importer's own land (and height, where it has one) for this
    picture, and the mapping from picture fractions onto it."""
    from . import import_workshop as workshop
    source = workshop.read_source(data, filename, max_source_bytes=max_source_bytes,
                                  crop_frame=crop_frame)
    cleaned = workshop.apply_operations(source, operations)
    detected = workshop.detect_kind(source)
    resolved = kind if kind in (
        "heightfield", "land-water", "colour-map", "elevation-metres",
        "transparent-mask", "hypsometric-map", "contour-map") else detected["kind"]
    level, _source = workshop.resolve_sea_level(cleaned, resolved, sea_level)
    land, _interp, _specks = workshop._confirmed_land(
        cleaned, resolved, level, ocean_sensitivity, operations,
        auto_mask=kind in ("", "auto"))
    land = np.asarray(land, dtype=bool)
    high_mask = None
    if resolved in ("heightfield", "elevation-metres", "hypsometric-map"):
        field_ = np.asarray(cleaned["field"], dtype=float)
        if resolved == "hypsometric-map":
            field_ = workshop._hypsometric_field(cleaned.get("rgb"), land)
        if field_.shape != land.shape:
            field_ = workshop._resize(field_, land.shape[1], land.shape[0])
        if land.any():
            high_mask = land & (field_ >= np.quantile(field_[land], 0.8))
    elif resolved in workshop.COLOUR_KINDS and cleaned.get("rgb") is not None:
        reading = workshop.read_map_meaning(cleaned, land, resolved)
        index = reading.get("_class_index")
        from .map_reading import CLASS_IDS
        if index is not None:
            high_small = np.asarray(index) == CLASS_IDS.index("mountains")
            if high_small.any():
                high_mask = workshop._resize(high_small.astype(float),
                                             land.shape[1], land.shape[0]) >= 0.5
    rows, cols = land.shape
    frame = source.get("frame")
    shape = source["shape"]
    working = source.get("working_shape") or list(np.asarray(source["field"]).shape)

    def locate(x: float, y: float):
        point = sheet_point(x, y, frame, shape, working, operations)
        if point is None:
            return None
        return (min(rows - 1, max(0, int(point[1] * rows))),
                min(cols - 1, max(0, int(point[0] * cols))))

    def water(x: float, y: float) -> Optional[bool]:
        cell = locate(x, y)
        return None if cell is None else not bool(land[cell])

    def high(x: float, y: float) -> Optional[bool]:
        if high_mask is None:
            return None
        cell = locate(x, y)
        return None if cell is None else bool(high_mask[cell])

    return Ground(water, high), resolved


def read_labels(data: bytes, filename: str = "", *,
                operations: Sequence[Mapping[str, Any]] = (),
                kind: str = "", sea_level: Optional[float] = None,
                ocean_sensitivity: float = 0.22, crop_frame: bool = True,
                max_source_bytes: int = 24 * 1024 * 1024,
                engine: Optional[Engine] = None,
                turns: Optional[Sequence[float]] = None,
                language: str = "") -> Dict[str, Any]:
    """Read, group and classify every name on an uploaded map picture.

    Returns the review queue: every label pending, with its position as
    fractions of the picture. Nothing here touches a world. ``language`` is
    the lettering to read (a `LANGUAGES` key); English when not given.
    """
    engine = engine or pick_engine()
    if engine is None:
        found = status()
        return {"schema_version": SCHEMA_VERSION, "available": False,
                "labels": [], "note": found["note"],
                "how_to_enable": found["how_to_enable"], "engines": found["engines"]}
    if language and language != engine.language:
        engine = engine.reading(language)
    picture, original = reading_picture(data)
    width, height = picture.size
    words, reading = read_words(picture, engine, turns)
    labels = [label for label in group_words(words) if worth_reviewing(label)]
    try:
        ground, resolved = _sheet_ground(data, filename, operations, kind, sea_level,
                                         ocean_sensitivity, crop_frame, max_source_bytes)
    except (ValueError, TypeError):
        ground, resolved = None, None
    marks = find_marks(picture, avoid=[w.quad for label in labels for w in label.words])
    rows = classify_labels(labels, ground, marks, width, height, lines=find_lines(picture))
    dropped = max(0, len(rows) - MAX_LABELS)
    rows = sorted(rows, key=lambda r: -r["confidence"])[:MAX_LABELS]
    rows.sort(key=lambda r: (r["box"][1], r["box"][0]))
    for index, row in enumerate(rows, 1):
        row["id"] = f"L{index}"
    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "available": True,
        "engine": engine.id,
        "engine_label": engine.label,
        "language": engine.language,
        "picture": {"width": original[0], "height": original[1]},
        "labels": rows,
        "kinds": counts,
        "marks": len(marks),
        "dropped": dropped,
        "read_as": resolved,
        "reading": reading,
        "note": (f"{len(rows)} name{'s' if len(rows) != 1 else ''} read by "
                 f"{engine.label} in {reading['seconds']:.0f} s. Nothing is used "
                 "until you accept it."),
    }


# ---------------------------------------------------------------------------
# Accepted names into the world
# ---------------------------------------------------------------------------

#: Every name of a review may be accepted, and names may be typed in too. What
#: one world takes is drawn_rivers' own limit, 600 towns and 600 other names.
MAX_ACCEPTED = 1200


def normalise_accepted(raw: Any) -> List[Dict[str, Any]]:
    """The review's accepted names: bounded ``{text, kind, x, y}`` rows."""
    from .drawn_rivers import MAX_LABEL_CHARS
    rows: List[Dict[str, Any]] = []
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return rows
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        text = " ".join(str(item.get("text") or "").split())[:MAX_LABEL_CHARS]
        try:
            x, y = float(item.get("x")), float(item.get("y"))
        except (TypeError, ValueError):
            continue
        if not text or not (math.isfinite(x) and math.isfinite(y)):
            continue
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            continue
        kind = str(item.get("kind") or "other")
        rows.append({"text": text, "kind": kind if kind in KINDS else "other",
                     "x": round(x, 6), "y": round(y, 6)})
        if len(rows) >= MAX_ACCEPTED:
            break
    return rows


def sheet_geometry(accepted: Sequence[Mapping[str, Any]], *,
                   frame: Optional[Mapping[str, Any]], shape: Sequence[int],
                   working_shape: Sequence[int],
                   operations: Sequence[Mapping[str, Any]] = ()
                   ) -> Dict[str, Any]:
    """Accepted names as drawn-canvas rows on the whole sheet.

    Settlements become ``cities`` (towns: pinned where the dot is, carrying
    their name, exactly as a town placed on the blank canvas), every other
    kind a ``labels`` row, both in the sheet's own longitude and latitude,
    which `world.drawn_rivers.place_geometry` then moves with a placed
    sheet. Names on ground the author cropped away are counted, not placed.
    """
    from .drawn_rivers import normalise_cities, normalise_labels
    labels, cities, outside = [], [], 0
    seen_towns = set()
    for row in normalise_accepted(accepted):
        point = sheet_point(row["x"], row["y"], frame, shape, working_shape, operations)
        if point is None:
            outside += 1
            continue
        lon = point[0] * 360.0 - 180.0
        lat = 90.0 - point[1] * 180.0
        if row["kind"] == "settlement":
            key = row["text"].lower()
            if key in seen_towns:
                continue
            seen_towns.add(key)
            cities.append({"name": row["text"], "kind": "town", "lon": lon, "lat": lat})
        else:
            labels.append({"text": row["text"], "kind": LABEL_KIND_FOR[row["kind"]],
                           "lon": lon, "lat": lat, "map_kind": row["kind"]})
    placed_labels = normalise_labels(labels)
    # `normalise_labels` keeps the drawn-canvas vocabulary; the review's own
    # kind rides beside it so a realm is not reported as a region.
    for out, source in zip(placed_labels, labels):
        out["map_kind"] = source["map_kind"]
    return {"labels": placed_labels, "cities": normalise_cities(cities),
            "outside": outside}


def recipe_names(recipe: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """The placed names a world's import recipe carries from its picture."""
    block = recipe.get("map_labels") if isinstance(recipe, Mapping) else None
    if not isinstance(block, Mapping):
        return {"labels": [], "cities": []}
    from .drawn_rivers import normalise_cities, normalise_labels
    labels = normalise_labels(block.get("labels"))
    for out, source in zip(labels, [row for row in block.get("labels") or []
                                    if isinstance(row, Mapping)]):
        if source.get("map_kind") in KINDS:
            out["map_kind"] = source["map_kind"]
    return {"labels": labels, "cities": normalise_cities(block.get("cities"))}


# ---------------------------------------------------------------------------
# A realm's name read off the map names the realm grown under it
# ---------------------------------------------------------------------------

#: How far round a realm name's anchor to look for the realm it names, in
#: cells, when the anchor itself fell on a lake or unclaimed ground.
REALM_NAME_REACH = 3


def realm_under(realm_grid: np.ndarray, lat: float, lon: float) -> Optional[int]:
    """The realm (a `settle.realm` value) under a point, or the realm most of
    the ground round it belongs to, or None."""
    grid = np.asarray(realm_grid)
    height, width = grid.shape
    row = min(height - 1, max(0, int((90.0 - float(lat)) / 180.0 * height)))
    col = int((float(lon) + 180.0) / 360.0 * width) % width
    if int(grid[row, col]) >= 0:
        return int(grid[row, col])
    rows = np.clip(np.arange(row - REALM_NAME_REACH, row + REALM_NAME_REACH + 1), 0, height - 1)
    cols = np.arange(col - REALM_NAME_REACH, col + REALM_NAME_REACH + 1) % width
    around = grid[np.ix_(rows, cols)].ravel()
    around = around[around >= 0]
    if not around.size:
        return None
    values, counts = np.unique(around, return_counts=True)
    return int(values[int(np.argmax(counts))])


def lock_realm_names(world_dir: str, realm_grid: Any) -> Dict[str, Any]:
    """Name each realm the world grew under an accepted realm name.

    The review's realm names are lettered where they were written; the realm
    the world grows beneath one takes its name, through the same locked
    name choices the brief's names use (``name_choices.json``, keyed
    ``realms:C<n>`` as every map and page reads them). A name the author
    chose themselves for that realm wins; so does the first realm name read
    over it. Locks this made on an earlier build and no longer earns are
    taken back, so a rebuild that moved the realms moves the names.
    """
    from .manifest import read_json
    recipe = read_json(os.path.join(world_dir, "terrain_import_recipe.json"), None)
    labels = [row for row in recipe_names(recipe)["labels"] if row.get("map_kind") == "realm"] \
        if isinstance(recipe, Mapping) else []
    from .naming import load_name_choices, save_name_choices
    choices = load_name_choices(world_dir)
    entities = choices["entities"]
    stale = [key for key, entry in entities.items()
             if isinstance(entry, Mapping) and entry.get("source") == "map_text"]
    if not labels and not stale:
        return {"named": [], "unplaced": [], "taken": []}
    for key in stale:
        del entities[key]
    named, unplaced, taken = [], [], []
    if realm_grid is not None:
        for label in labels:
            owner = realm_under(realm_grid, label["lat"], label["lon"])
            if owner is None:
                unplaced.append(label["text"])
                continue
            key = f"realms:C{owner + 1}"
            if key in entities:
                taken.append(label["text"])
                continue
            entities[key] = {"selected": label["text"], "name": label["text"], "kind": "realm",
                             "source": "map_text", "locked": True}
            named.append({"key": key, "name": label["text"]})
    else:
        unplaced = [label["text"] for label in labels]
    save_name_choices(world_dir, choices)
    return {"named": named, "unplaced": unplaced, "taken": taken}
