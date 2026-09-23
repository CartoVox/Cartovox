# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform, one-folder PyInstaller specification for CartoVox."""

from pathlib import Path
import os
import sys

from PyInstaller.utils.hooks import collect_submodules, copy_metadata


ROOT = Path(SPEC).resolve().parents[2]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(ROOT))

from desktop.version import (
    APP_BUNDLE_ID, APP_DISPLAY_NAME, APP_VERSION, MACOS_MINIMUM_VERSION,
)

ICON_DIR = DESKTOP / ".build" / "icons"
IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")
ICON = ICON_DIR / (
    "CartoVox.icns" if IS_MAC else
    "CartoVox.ico" if IS_WINDOWS else
    "CartoVox.png"
)
WINDOWS_VERSION = DESKTOP / ".build" / "windows_version_info.txt"
MACOS_CODESIGN_IDENTITY = os.environ.get("ATLAS_MACOS_CODESIGN_IDENTITY") or None
PLATFORM_IMPORTS = ["webview.platforms.qt"] if IS_LINUX else []
PLATFORM_DATA = []
if IS_LINUX:
    # PyInstaller's Qt hooks collect the binding and shared libraries. Keep
    # the distribution metadata plus the reviewed full LGPL/GPL texts; every
    # installed Linux copy must carry both the declarations and full terms.
    for distribution in (
        "PySide6", "PySide6-Addons", "PySide6-Essentials", "shiboken6"
    ):
        PLATFORM_DATA += copy_metadata(distribution)
    PLATFORM_DATA.append((
        str(DESKTOP / "legal" / "qt" / "*.txt"),
        "third-party-licenses/qt",
    ))
# Windows builds require the NumPy buffer cache; other platforms may omit it.
try:
    import atlas_alloc  # noqa: F401
    PLATFORM_IMPORTS = PLATFORM_IMPORTS + ["atlas_alloc"]
except ImportError:
    if IS_WINDOWS:
        raise RuntimeError("Build native/atlas_alloc before freezing Windows")
EXECUTABLE_ICON = (
    str(ICON) if ICON.exists() and (IS_MAC or IS_WINDOWS) else None
)

analysis = Analysis(
    [str(DESKTOP / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "web"), "web"),
        (str(ROOT / ".github" / "release-notes" / "*.txt"), ".github/release-notes"),
        # The licence terms a tester accepts, and the third-party inventory
        # incorporated into them by reference.  `GET /api/legal` serves both,
        # so an installed copy can always show the exact agreement it was
        # distributed under.  `studio_routes/read.py` reads them through
        # `world.paths.resource_path`, which resolves to this bundle root.
        (str(ROOT / "EULA.md"), "."),
        (str(ROOT / "THIRD-PARTY-NOTICES.md"), "."),
        # Setting reach, the Create setup guide and generation preflight read
        # Atlas's own modules to explain which systems a control can affect.
        # PyInstaller's PYZ contains bytecode, not readable source paths, so
        # installed builds need the same analysis inputs as a source checkout.
        (str(ROOT / "generate.py"), "."),
        (str(ROOT / "studio.py"), "."),
        (str(ROOT / "world" / "*.py"), "world"),
        (
            str(DESKTOP / ".build" / "provenance" / "*.json"),
            "build-provenance",
        ),
        (
            str(DESKTOP / "beta_access" / "public_key.json"),
            "desktop/beta_access",
        ),
    ] + PLATFORM_DATA,
    hiddenimports=(collect_submodules("world") + collect_submodules("pypdf")
                   + PLATFORM_IMPORTS),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest"],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(analysis.pure)

executable = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=APP_DISPLAY_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=MACOS_CODESIGN_IDENTITY,
    entitlements_file=None,
    icon=EXECUTABLE_ICON,
    version=str(WINDOWS_VERSION) if IS_WINDOWS else None,
)

collection = COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_DISPLAY_NAME,
)

if IS_MAC:
    app = BUNDLE(
        collection,
        name=f"{APP_DISPLAY_NAME}.app",
        icon=str(ICON) if ICON.exists() else None,
        bundle_identifier=APP_BUNDLE_ID,
        version=APP_VERSION,
        info_plist={
            "CFBundleDisplayName": APP_DISPLAY_NAME,
            "CFBundleName": APP_DISPLAY_NAME,
            "LSApplicationCategoryType": "public.app-category.graphics-design",
            "NSHighResolutionCapable": True,
            # macOS refuses to open the app below this, with its own message,
            # instead of letting the server worker die on `import numpy`.
            "LSMinimumSystemVersion": MACOS_MINIMUM_VERSION,
        },
    )
