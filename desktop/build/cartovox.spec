# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform, one-folder PyInstaller specification for CartoVox."""

from pathlib import Path
import os
import sys

from PyInstaller.utils.hooks import collect_submodules, copy_metadata


ROOT = Path(SPEC).resolve().parents[2]
DESKTOP = ROOT / "desktop"
# The application is compiled from the docstring-free staging copy that
# desktop/build/build.py prepares; the checkout itself never goes in.
STAGE = DESKTOP / ".build" / "stage"
WEB_PACK = DESKTOP / ".build" / "web-pack" / "web.pack"
SOURCE_FACTS = DESKTOP / ".build" / "source-facts" / "source_facts.json"
for required in (STAGE / "desktop" / "launcher.py", WEB_PACK, SOURCE_FACTS):
    if not required.is_file():
        raise SystemExit(f"Run desktop/build/build.py: {required} has not been prepared")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(STAGE))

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
PLATFORM_DATA = copy_metadata("uharfbuzz") + copy_metadata("python-bidi")
for dependency in ("cryptography", "cffi", "pycparser"):
    PLATFORM_DATA += copy_metadata(dependency)
PLATFORM_DATA.append((str(DESKTOP / "legal" / "contextual" / "*.txt"), "third-party-licenses/contextual"))
# Optional bridges are binaries so PyInstaller signs them with the application.
# The transport kernel is loaded by path at run time (world/transport_kernel.py)
# and is optional everywhere: without it the simulation takes its unchanged
# NumPy path, so a platform that cannot build it still ships a working app.
# Only the library this build compiled is bundled (build.py builds it into
# .build/transport-kernel and clears it first), never one an earlier build
# left in the checkout.
METAL_BRIDGE = DESKTOP / ".build" / "metal-bridge" / "libcartovox_metal.dylib"
PLATFORM_BINARIES = [(str(METAL_BRIDGE), "native/atlas_metal")] if IS_MAC and METAL_BRIDGE.is_file() else []
TRANSPORT_LIBRARY = DESKTOP / ".build" / "transport-kernel" / (
    "libcartovox_transport.dylib" if IS_MAC else
    "cartovox_transport.dll" if IS_WINDOWS else
    "libcartovox_transport.so"
)
if TRANSPORT_LIBRARY.is_file():
    PLATFORM_BINARIES = PLATFORM_BINARIES + [
        (str(TRANSPORT_LIBRARY), "native/atlas_transport")]
if IS_LINUX:
    # PyInstaller's Qt hooks collect the binding and shared libraries. Keep
    # the distribution metadata plus the reviewed full LGPL/GPL texts; every
    # installed Linux copy must carry both the declarations and full terms.
    for distribution in (
        "PySide6", "PySide6-Addons", "PySide6-Essentials", "PySide6-WebEngine",
        "PySide6-Pdf", "shiboken6"
    ):
        PLATFORM_DATA += copy_metadata(distribution)
    PLATFORM_DATA.append((
        str(DESKTOP / "legal" / "qt" / "*.txt"),
        "third-party-licenses/qt",
    ))
if IS_WINDOWS:
    # Windows' own OCR (world/map_text.py imports it lazily, inside a function,
    # so it is collected by name). A build without the packages still works;
    # the map-names reader then says it is not available on this PC.
    try:
        PLATFORM_IMPORTS = PLATFORM_IMPORTS + collect_submodules("winrt")
    except Exception:
        pass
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

#: The backends ``savefig`` loads for the formats CartoVox writes: PNG through
#: Agg, SVG (climographs, distance charts, pointcrawls) and PDF (atlases,
#: booklets, printed sheets). The 1.0 Linux app failed drawing a place
#: almanac with "No module named matplotlib.backends.backend_svg".
#: tests/test_desktop_build.py holds this list to the formats the source saves.
MATPLOTLIB_SAVE_BACKENDS = [
    "matplotlib.backends.backend_agg",
    "matplotlib.backends.backend_svg",
    "matplotlib.backends.backend_pdf",
]

analysis = Analysis(
    [str(STAGE / "desktop" / "launcher.py")],
    pathex=[str(STAGE)],
    binaries=PLATFORM_BINARIES,
    datas=[
        # The interface, comment-stripped and sealed (world/web_assets.py);
        # only the third-party libraries and fonts stay loose.
        (str(WEB_PACK), "."),
        (str(ROOT / "web" / "vendor"), "web/vendor"),
        (str(ROOT / "assets" / "low-memory"), "assets/low-memory"),
        (str(ROOT / "assets" / "foundry"), "assets/foundry"),
        # The coated-paper CMYK profile Print (CMYK) atlases separate to and
        # embed, with its zlib licence (world/pdf_cmyk.py).
        (str(ROOT / "assets" / "icc"), "assets/icc"),
        # Languages CartoVox ships whole (world/shipped_tongues.py); the
        # public-domain source text beside each stays out of the bundle.
        (str(ROOT / "assets" / "tongues" / "*.json"), "assets/tongues"),
        (str(ROOT / ".github" / "release-notes" / "*.txt"), ".github/release-notes"),
        # The licence terms a tester accepts, and the third-party inventory
        # incorporated into them by reference.  `GET /api/legal` serves both,
        # so an installed copy can always show the exact agreement it was
        # distributed under.  `studio_routes/read.py` reads them through
        # `world.paths.resource_path`, which resolves to this bundle root.
        (str(ROOT / "EULA.md"), "."),
        (str(ROOT / "THIRD-PARTY-NOTICES.md"), "."),
        # What setting help and the Advanced sheet would otherwise read from
        # the source, measured by the build (world/source_facts.py). No
        # CartoVox source ships.
        (str(SOURCE_FACTS), "world"),
        (
            str(DESKTOP / ".build" / "provenance" / "*.json"),
            "build-provenance",
        ),
        # Where opt-in usage reports go once an author turns them on
        # (world/usage_report.py).
        (str(STAGE / "desktop" / "usage_service.json"), "desktop"),
    ] + PLATFORM_DATA,
    # The local server imports each route module on its first request
    # (studio_routes/registry.py), so the analysis cannot see them.
    # Matplotlib picks a figure's backend by name from its file format when
    # it is saved, so the analysis sees only Agg (see MATPLOTLIB_SAVE_BACKENDS).
    hiddenimports=(collect_submodules("world") + collect_submodules("studio_routes") + collect_submodules("pypdf") + collect_submodules("uharfbuzz") + collect_submodules("bidi")
                   + MATPLOTLIB_SAVE_BACKENDS + PLATFORM_IMPORTS),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(DESKTOP / "build" / "frozen_startup.py")],
    excludes=["pytest", "desktop.build"],
    noarchive=False,
    optimize=1,
)

BINARIES = analysis.binaries
# Matplotlib's hook collects its example datasets and Sphinx template along
# with the resources used for drawing. Keep the fonts, styles and backends.
EXAMPLE_DATA = ("matplotlib/mpl-data/sample_data/", "matplotlib/mpl-data/plot_directive/")
DATAS = [entry for entry in analysis.datas
         if not Path(entry[0]).as_posix().startswith(EXAMPLE_DATA)]
if IS_LINUX:
    # The build host's graphics, font, C++ runtime and session libraries
    # must not ship: from `_internal` they shadow the copies the system's
    # Mesa and fontconfig were built against (desktop/build/
    # linux_system_libraries.py). Loaded by path because `desktop` resolves
    # to the staging copy here, which carries no build machinery.
    import importlib.util

    _location = DESKTOP / "build" / "linux_system_libraries.py"
    _loader = importlib.util.spec_from_file_location(
        "cartovox_linux_system_libraries", _location)
    _system_libraries = importlib.util.module_from_spec(_loader)
    _loader.loader.exec_module(_system_libraries)
    BINARIES, _dropped_binaries = _system_libraries.drop_system_libraries(BINARIES)
    DATAS, _dropped_datas = _system_libraries.drop_system_libraries(DATAS)
    print(
        "Left to the system: " + ", ".join(sorted(
            Path(entry[0]).name for entry in _dropped_binaries + _dropped_datas)),
        flush=True,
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
    entitlements_file=str(DESKTOP / "build" / "macos-entitlements.plist") if MACOS_CODESIGN_IDENTITY else None,
    icon=EXECUTABLE_ICON,
    version=str(WINDOWS_VERSION) if IS_WINDOWS else None,
)

collection = COLLECT(
    executable,
    BINARIES,
    DATAS,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_DISPLAY_NAME,
)

if IS_MAC:
    PROJECT_UTI = f"{APP_BUNDLE_ID}.project"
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
            # A double-clicked .cartovox project opens here; Finder hands it
            # over as an open-documents event (desktop/app_menu.py).
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "CartoVox project",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": [PROJECT_UTI],
            }],
            "UTExportedTypeDeclarations": [{
                "UTTypeIdentifier": PROJECT_UTI,
                "UTTypeDescription": "CartoVox project",
                "UTTypeConformsTo": ["public.data", "public.archive"],
                "UTTypeTagSpecification": {
                    "public.filename-extension": ["cartovox"],
                    "public.mime-type": ["application/x-cartovox"],
                },
            }],
        },
    )
