"""Version metadata shared by the launcher and platform installers."""

import re

APP_VERSION = "1.1.6"
APP_DISPLAY_NAME = "CartoVox"
# The Delta programme for invited testers ended with Delta V16.1. From 1.0,
# every build is a stable release anyone may open. APP_VERSION supplies the
# exact version for the updater, package metadata and build provenance.
# Delta V1 was 0.9.2 and Delta V16 0.9.17; Delta V16.1, the Windows fix of
# Delta V16 and the last Delta, is 0.9.18.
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

# The licence the app is used under.  Bump this whenever EULA.md changes in a
# way that materially affects the user: the settings surface reports which
# version is in force and the installers show the same text.  Keep it in step
# with the "Version" and "Effective" lines at the top of EULA.md.
EULA_VERSION = "3.1"
EULA_EFFECTIVE_DATE = "21 November 2026"
