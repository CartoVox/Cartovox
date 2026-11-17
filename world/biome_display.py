"""Biome key presentation, independent of persisted numeric biome IDs."""

import colorsys

from .biomes import BIOMES


def biome_color_order(rgb):
    """Group blue, green, ochre, red, purple and neutral swatches by lightness.

    Hue families avoid interleaving nearby grass/forest colours with seas or
    deserts. Near-grey and pale neutral colours form their own final family.
    Linear sRGB luminance orders each family from dark to light.
    """
    if isinstance(rgb, str):
        rgb = tuple(int(rgb.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    channels = tuple(channel / 255.0 for channel in rgb)
    hue, saturation, _ = colorsys.rgb_to_hsv(*channels)
    if max(rgb) - min(rgb) <= 20 and saturation <= 0.15:
        family = 5
    elif 0.48 <= hue < 0.75:
        family = 0
    elif 0.18 <= hue < 0.48:
        family = 1
    elif 0.04 <= hue < 0.18:
        family = 2
    elif hue < 0.04 or hue >= 0.95:
        family = 3
    else:
        family = 4
    linear = tuple(channel / 12.92 if channel <= 0.04045 else
                   ((channel + 0.055) / 1.055) ** 2.4 for channel in channels)
    luminance = sum(channel * weight for channel, weight in
                    zip(linear, (0.2126, 0.7152, 0.0722)))
    return family, luminance, hue


def biome_display_rows():
    """Return (saved ID, biome row) pairs grouped by their unchanged colours.

    The slots no biome of the world's own holds are left out
    (world/custom_biomes.py); an author's biome sorts by its colour."""
    from .custom_biomes import unused_ids
    unused = unused_ids()
    return sorted(((index, row) for index, row in enumerate(BIOMES) if index not in unused),
                  key=lambda item: (*biome_color_order(item[1][2]), item[0]))


def order_biome_categories(categories):
    """Order the effective displayed swatches without changing category data."""
    return sorted(categories, key=lambda row: (*biome_color_order(row["color"]),
                                              str(row["key"])))
