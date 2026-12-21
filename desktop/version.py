"""Version metadata shared by the launcher and platform installers."""

import re

APP_VERSION = "1.3.1"
APP_DISPLAY_NAME = "CartoVox"
# The creator, shown in the About panel and the platform metadata.
APP_AUTHOR = "Harsit Upadhya"
APP_COPYRIGHT = "\u00a9 2026 Harsit Upadhya"
APP_LICENCE = "GNU AGPL-3.0-or-later"
# Where the source of this program can be had (the AGPL's offer of source).
SOURCE_URL = "https://github.com/CartoVox/Cartovox"
# APP_VERSION supplies the exact version for the updater, package metadata
# and build provenance.
RELEASE_CHANNEL = "stable"
APP_BUNDLE_ID = "io.github.harsit14.cartovox"

RELEASE_VERSION_RE = re.compile(r"([0-9]+)\.([0-9]+)(?:\.([0-9]+))?")


def version_tuple(value: str) -> tuple[int, int, int]:
    """Compare both tag spellings numerically, with an omitted patch equal to zero."""
    match = RELEASE_VERSION_RE.fullmatch(str(value).strip().removeprefix("v"))
    if not match:
        raise ValueError(f"Unsupported release version: {value!r}")
    major, minor, patch = match.groups(default="0")
    return int(major), int(minor), int(patch)


def release_name(version: str) -> str:
    """Stable minor releases have two numbers. Preserve historical Delta versions."""
    major, minor, patch = version_tuple(version)
    number = f"{major}.{minor}"
    if patch or (major == 0 and str(version).count(".") == 2):
        number += f".{patch}"
    return f"{APP_DISPLAY_NAME} {number}"


RELEASE_NAME = release_name(APP_VERSION)


def installer_stem(version: str = APP_VERSION) -> str:
    """The shared installer filename prefix for a release."""
    return "-".join(release_name(version).split())


# The oldest macOS the Apple Silicon bundle can start on. It is set by the
# libraries it carries, not by choice: NumPy's arm64 wheel links Apple's
# Accelerate and declares macOS 14.0, and on anything older the first
# `import numpy` dies inside the server worker. Declaring the floor in the
# bundle makes macOS refuse to open the app with its own explanation instead.
# The installer verifier reads every bundled library's own minimum and fails
# the build if any of them needs a newer macOS than this.
MACOS_MINIMUM_VERSION = "14.0"

