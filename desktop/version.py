"""Version metadata shared by the launcher and platform installers."""

import re

APP_VERSION = "1.0.0"
APP_DISPLAY_NAME = "CartoVox"
# The programme a build is released under. The Delta programme (invited
# testers with access codes, a required usage report) ended with Delta V16.1;
# from 1.0 every build is a stable release anyone may open, and its usage
# report is the author's choice, off until they turn it on
# (desktop/usage_report.py). The release name is the version people see:
# About, the release notes, the reference pages and the installer file names
# say "CartoVox 1.0", never a three-part number. APP_VERSION stays a plain
# X.Y.Z inside the packages, where operating systems need one (Windows file
# version, the .deb, the macOS bundle), and in the provenance a build records.
# Delta V1 was 0.9.2 and Delta V16 0.9.17; Delta V16.1, the Windows fix of
# Delta V16 and the last Delta, is 0.9.18.
RELEASE_CHANNEL = "stable"
RELEASE_NAME = "CartoVox 1.0"
APP_BUNDLE_ID = "io.github.harsit14.cartovox"

SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def installer_stem(version: str = APP_VERSION) -> str:
    """The start of every installer file name for a release.

    This release's installers carry its name, not its number:
    ``CartoVox-1.0-macOS-arm64.dmg``. Any other version, such as an older
    release or a test one, keeps the numbered form, so a stray file from
    another release still reads as one.
    """
    if str(version).strip().lstrip("v") == APP_VERSION:
        return "-".join(RELEASE_NAME.split())
    return f"CartoVox-{str(version).strip().lstrip('v')}"


def version_tuple(value: str) -> tuple[int, int, int]:
    """Parse the strict three-part versions CartoVox releases under.

    The release-notes reader sorts and labels bundled notes by this, so a
    filename that is not a plain `vX.Y.Z` is rejected rather than guessed at.
    """
    match = SEMVER_RE.fullmatch(str(value).strip())
    if not match:
        raise ValueError(f"Unsupported release version: {value!r}")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]

# The oldest macOS the Apple Silicon bundle can start on. It is set by the
# libraries it carries, not by choice: NumPy's arm64 wheel links Apple's
# Accelerate and declares macOS 14.0, and on anything older the first
# `import numpy` dies inside the server worker. Declaring the floor in the
# bundle makes macOS refuse to open the app with its own explanation instead.
# The installer verifier reads every bundled library's own minimum and fails
# the build if any of them needs a newer macOS than this.
MACOS_MINIMUM_VERSION = "14.0"

# The licence a tester accepts before the app will start.  Bump this whenever
# EULA.md changes in a way that materially affects the user: the first-run gate
# re-prompts when the stored acceptance does not match, and the settings
# surface reports which version is in force.  Keep it in step with the
# "Version" and "Effective" lines at the top of EULA.md.
EULA_VERSION = "2.3"
EULA_EFFECTIVE_DATE = "5 October 2026"
