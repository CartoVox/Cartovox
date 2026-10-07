"""An author's existing map as a bounded, embedded scene background."""
from __future__ import annotations

import base64
from fractions import Fraction
import io

from PIL import Image

from .map_reference import DEFAULT, MAX_BYTES, MAX_PIXELS, MAX_SIDE, clean


def background(name: str, data: str) -> tuple[dict, str]:
    if not isinstance(data, str):
        raise ValueError('Choose a PNG or JPEG map image')
    header, separator, encoded = data.partition(',')
    if not separator or header not in ('data:image/png;base64', 'data:image/jpeg;base64'):
        raise ValueError('Choose a PNG or JPEG map image')
    if len(encoded) > 4 * ((MAX_BYTES + 2) // 3):
        raise ValueError('Map images must be at most 8 MiB')
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if (image.format not in ('PNG', 'JPEG') or getattr(image, 'n_frames', 1) != 1
                    or max(image.size) > MAX_SIDE or image.width * image.height > MAX_PIXELS):
                raise ValueError('Use a still map up to 8192 pixels per side and 16 million pixels')
            image.load()
            width, height = image.size
            output = io.BytesIO()
            image.convert('RGBA').save(output, format='PNG')
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError('Choose a complete PNG or JPEG map image') from error
    png = 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
    aspect = width / height
    parts = Fraction(min(2., max(.5, aspect))).limit_denominator(49)
    canvas = f'{parts.numerator}:{parts.denominator}'
    reference = clean({**DEFAULT, 'name': name, 'data': png, 'width': width, 'height': height,
                       'source_format': 'jpeg' if header == 'data:image/jpeg;base64' else 'png',
                       'opacity': 1, 'export': True, 'locked': True,
                       'width_percent': min(100., 100. * aspect / float(parts))})
    return reference, canvas
