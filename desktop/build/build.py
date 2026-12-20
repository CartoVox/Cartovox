#!/usr/bin/env python3
"""Freeze CartoVox and optionally create a native platform installer."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
BUILD_ROOT = DESKTOP / ".build"
PROVENANCE_BUILD_DIR = BUILD_ROOT / "provenance"
#: The docstring-free copy of the application PyInstaller compiles, the
#: sealed interface, and the facts that replace reading source at run time.
STAGE_DIR = BUILD_ROOT / "stage"
WEB_PACK_BUILD_DIR = BUILD_ROOT / "web-pack"
FACTS_BUILD_DIR = BUILD_ROOT / "source-facts"
USAGE_SERVICE_ENV = "CARTOVOX_USAGE_SERVICE_URL"
#: Where an author who opts in to anonymous usage reports sends them: the
#: cartovox.org Worker (services/delta-service). Nothing is sent until they
#: do (world/usage_report.py).
DEFAULT_USAGE_SERVICE_URL = "https://cartovox.org"
#: A local test build may leave the service out (it then offers no usage
#: reports); a release may not.
ALLOW_NO_SERVICE_ENV = "CARTOVOX_BUILD_WITHOUT_USAGE_SERVICE"
APP_DIST = DESKTOP / "dist" / "app"
INSTALLER_DIST = DESKTOP / "dist" / "installers"
SPEC = Path(__file__).with_name("cartovox.spec")
NSIS_SCRIPT = DESKTOP / "installer" / "windows" / "cartovox.nsi"
LINUX_INSTALLER = DESKTOP / "installer" / "linux"
LINUX_PORTABLE_GLIBC = "2.34"
LINUX_PYTHON_VERSION = (3, 14)
QT_LICENSE_ROOT = DESKTOP / "legal" / "qt"
QT_LICENSE_FILES = ("GPL-3.0.txt", "LGPL-3.0.txt")

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop.legal import eula_path, read_document
from desktop.version import (APP_DISPLAY_NAME, APP_VERSION, EULA_VERSION, MACOS_MINIMUM_VERSION,
                             RELEASE_NAME, installer_stem, version_tuple)
from desktop.build.build_provenance import (
    BUILD_RECORD_FILENAME,
    SBOM_FILENAME,
    verify_build_provenance,
    verify_locked_environment,
    write_build_provenance,
)


def run(command: list[str]) -> None:
    print("+", " ".join(command), flush=True)
    environment = os.environ.copy()
    # Do not scatter tool caches through a contributor's home directory.
    # Keeping them beside the other ignored build state also works in locked
    # down CI and sandboxed development environments.
    environment.setdefault(
        "PYINSTALLER_CONFIG_DIR", str(BUILD_ROOT / "pyinstaller-config")
    )
    environment.setdefault("MPLCONFIGDIR", str(BUILD_ROOT / "matplotlib"))
    subprocess.run(command, cwd=ROOT, check=True, env=environment)


#: Where freeze() compiles the transport kernel, and the only place
#: cartovox.spec bundles it from: a library an earlier build left in the
#: checkout, built from older source, must never ship.
TRANSPORT_BUILD_DIR = BUILD_ROOT / "transport-kernel"
#: Why the last build_transport_kernel() call produced no library, for the
#: build record ("" when it produced one).
TRANSPORT_KERNEL_NOTE = ""
#: How many threads the last library's self-check split its calls into and
#: still matched one thread byte for byte (0 when there is no library).
TRANSPORT_KERNEL_THREADS = 0


def build_transport_kernel(output_dir: Path | None = None) -> Path | None:
    """Compile the optional moisture transport kernel for this build host.

    It is loaded by path at run time and is optional at every step: without it
    the simulation takes its unchanged NumPy path, which only costs speed. So a
    host with no compiler, a compile that fails, or a library that fails its
    self-check (it must load, export its entry points and reproduce the NumPy
    reference) is said loudly and the build carries on without the kernel. The
    build record says which (``transport_kernel_record``), and the installer
    check and the packaged smoke hold the installed app to that record.
    Contraction is disabled because the kernel must reproduce the reference
    rounding exactly (native/atlas_transport/README.md).

    ``output_dir`` defaults to the source folder, where a source run looks for
    the library; freeze() builds into TRANSPORT_BUILD_DIR.
    """
    global TRANSPORT_KERNEL_NOTE, TRANSPORT_KERNEL_THREADS
    from world.transport_kernel import library_name
    source = ROOT / "native" / "atlas_transport" / "atlas_transport.c"
    # Hydrology's loops (world/hydro_kernel.py) are a second source file of
    # the same library, so it ships, loads and is checked as one.
    sources = [source, source.parent / "atlas_hydrology.c"]
    output_dir = Path(output_dir) if output_dir is not None else source.parent
    output_dir.mkdir(parents=True, exist_ok=True)
    library = output_dir / library_name()
    library.unlink(missing_ok=True)
    try:
        if sys.platform.startswith("win"):
            failure = _compile_transport_kernel_msvc(sources, library)
        else:
            failure = _compile_transport_kernel_cc(sources, library)
        if failure is None:
            check = _check_transport_kernel(library)
            if not check.get("ok"):
                failure = f"the compiled library failed its check: {check.get('reason')}"
            elif int(check.get("threads") or 0) < 2:
                failure = ("the compiled library was not checked split over "
                           "threads")
    except Exception as exc:  # noqa: BLE001 - a compile error must not stop the build
        failure = f"compiling it failed: {exc}"
    if failure is not None:
        library.unlink(missing_ok=True)
        TRANSPORT_KERNEL_NOTE = failure
        TRANSPORT_KERNEL_THREADS = 0
        banner = "!" * 72
        print(f"{banner}\nWITHOUT THE TRANSPORT KERNEL: {failure}.\nThis build "
              "ships the NumPy path, which gives the same worlds more slowly.\n"
              f"{banner}", flush=True)
        return None
    TRANSPORT_KERNEL_NOTE = ""
    TRANSPORT_KERNEL_THREADS = int(check["threads"])
    return library


def _compile_transport_kernel_cc(sources: list[Path], library: Path) -> str | None:
    """macOS and Linux: the system ``cc``. Returns why not, or None."""
    if sys.platform == "darwin":
        # Without an explicit floor the library declares the build host's own
        # macOS, and verify_frozen_macos_floor rejects the bundle.
        command = ["cc", "-O3", "-fPIC", "-dynamiclib", "-ffp-contract=off",
                   "-arch", platform.machine(),
                   f"-mmacosx-version-min={MACOS_MINIMUM_VERSION}",
                   "-o", str(library), *map(str, sources)]
    else:
        # -pthread: the kernel starts its own threads, and before glibc 2.34
        # pthread_create lived in a library of its own. -lm: the river walks
        # call nextafter and fma, and the ground readings fma, which glibc
        # keeps in libm.
        command = ["cc", "-O3", "-fPIC", "-shared", "-pthread", "-ffp-contract=off",
                   "-o", str(library), *map(str, sources), "-lm"]
    if shutil.which(command[0]) is None:
        return f"no {command[0]} on this host"
    run(command)
    return None


def _compile_transport_kernel_msvc(sources: list[Path], library: Path) -> str | None:
    """Windows: the Microsoft C++ compiler, found the way the allocator's is.

    An ordinary PowerShell has no ``cl`` on PATH. ``pip install
    native/atlas_alloc`` finds Visual Studio through setuptools (vswhere and
    vcvarsall), so the kernel uses the same discovery. The object file, the
    import library and its .exp go to a temporary folder: anything left in the
    checkout would mark the build's source dirty. Returns why not, or None.
    """
    import tempfile

    import setuptools  # noqa: F401 - provides distutils on Python 3.12+
    from distutils.ccompiler import new_compiler
    from distutils.errors import CCompilerError, DistutilsError

    compiler = new_compiler(compiler="msvc")
    try:
        compiler.initialize()
    except (CCompilerError, DistutilsError, OSError) as exc:
        return f"no Microsoft C++ compiler was found ({exc})"
    compiler.force = True
    with tempfile.TemporaryDirectory(prefix="cartovox-transport-") as scratch:
        # /fp:precise is MSVC's default and never contracts to FMA; say it.
        objects = compiler.compile([str(source) for source in sources], output_dir=scratch,
                                   extra_preargs=["/fp:precise"])
        compiler.link_shared_object(
            objects, str(library),
            extra_postargs=[f"/IMPLIB:{Path(scratch) / 'cartovox_transport.lib'}"])
    return None


def _check_transport_kernel(library: Path) -> dict:
    """Run the kernel's self-check on ``library`` in a fresh interpreter.

    A fresh process, so this build never holds the library open (Windows
    could then not replace it) and loads exactly the file it names.
    """
    checkout = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment.update({"ATLAS_TRANSPORT": "1",
                        "ATLAS_TRANSPORT_LIBRARY": str(library),
                        "PYTHONPATH": str(checkout)})
    result = subprocess.run(
        [sys.executable, "-c",
         "import json; from world.transport_kernel import self_check; "
         "print(json.dumps(self_check()))"],
        cwd=checkout, env=environment, capture_output=True, text=True)
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return {"ok": False, "reason": (result.stderr.strip() or "no answer")[-400:]}


def transport_kernel_record(library: Path | None) -> dict:
    """What the build record says about the kernel this build bundles."""
    from world.transport_kernel import library_name
    if library is None or not Path(library).is_file():
        return {"bundled": False, "file": library_name(),
                "reason": TRANSPORT_KERNEL_NOTE or "it was not built"}
    data = Path(library).read_bytes()
    return {"bundled": True, "file": Path(library).name,
            "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "threads_checked": TRANSPORT_KERNEL_THREADS}


def validate_release_tag(tag: str) -> None:
    """Prevent a GitHub tag from publishing installers with another version."""
    expected = f"v{APP_VERSION}"
    if tag != expected:
        raise RuntimeError(
            f"Release tag {tag!r} does not match desktop APP_VERSION {expected!r}"
        )


def write_windows_version_info() -> Path:
    """Render PyInstaller's Windows resource from the central app version."""
    major, minor, patch = version_tuple(APP_VERSION)
    destination = BUILD_ROOT / "windows_version_info.txt"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({major}, {minor}, {patch}, 0),
    prodvers=({major}, {minor}, {patch}, 0),
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
    subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'CartoVox Project'),
      StringStruct('FileDescription', '{APP_DISPLAY_NAME}'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', '{APP_DISPLAY_NAME}'),
      StringStruct('OriginalFilename', '{APP_DISPLAY_NAME}.exe'),
      StringStruct('ProductName', '{APP_DISPLAY_NAME}'),
      StringStruct('ProductVersion', '{APP_VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )
    return destination


def macos_architecture_tag(machine: str | None = None) -> str:
    """Return the release filename architecture for this macOS build."""
    machine = (machine or platform.machine()).strip().lower()
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    if machine in {"x86_64", "amd64"}:
        return "x64"
    raise RuntimeError(f"Unsupported macOS build architecture: {machine or 'unknown'}")


def linux_architecture_tags(machine: str | None = None) -> tuple[str, str]:
    """Return the release and Debian architecture labels for Linux."""
    machine = (machine or platform.machine()).strip().lower()
    if machine in {"x86_64", "amd64"}:
        return "x64", "amd64"
    if machine in {"arm64", "aarch64"}:
        return "arm64", "arm64"
    raise RuntimeError(f"Unsupported Linux build architecture: {machine or 'unknown'}")


def validate_linux_build_python(
    version_info: tuple[int, ...] | None = None,
) -> None:
    """Keep Linux releases on the CPython runtime validated by desktop CI."""
    version_info = version_info or tuple(sys.version_info)
    actual = tuple(version_info[:2])
    if actual != LINUX_PYTHON_VERSION:
        expected = ".".join(str(part) for part in LINUX_PYTHON_VERSION)
        found = ".".join(str(part) for part in actual)
        raise RuntimeError(
            f"Linux desktop releases must be frozen with CPython {expected}; "
            f"this interpreter is CPython {found}."
        )


def verify_frozen_linux_python(output: Path) -> Path:
    """Reject a Linux bundle built with an unvalidated embedded CPython."""
    internal = Path(output).parent / "_internal"
    candidates = sorted(internal.glob("libpython*.so*"))
    expected_prefix = (
        f"libpython{LINUX_PYTHON_VERSION[0]}.{LINUX_PYTHON_VERSION[1]}.so"
    )
    expected = [path for path in candidates if path.name.startswith(expected_prefix)]
    unexpected = [path for path in candidates if not path.name.startswith(expected_prefix)]
    if not expected or unexpected:
        found = ", ".join(path.name for path in candidates) or "none"
        raise RuntimeError(
            "Frozen Linux runtime verification failed: expected only "
            f"{expected_prefix}*, found {found}. Re-freeze with the pinned "
            "Linux CPython runtime before packaging."
        )
    return expected[0]


def verify_frozen_linux_system_libraries(output: Path) -> Path:
    """The Linux bundle leaves the graphics, font and runtime stack to the system.

    A host copy of libstdc++, libgbm, fontconfig or their kin in ``_internal``
    is found before the system's by everything loaded into the process,
    including the system's own Mesa -- which is how Delta V7 lost EGL and GLX
    on a current Arch desktop. ``cartovox.spec`` leaves them out; this is the
    check that it did, and that nothing copied in afterwards put one back.
    """
    from desktop.build.linux_system_libraries import bundled_system_libraries

    internal = Path(output).parent / "_internal"
    if not internal.is_dir():
        raise RuntimeError(
            f"Frozen Linux library verification failed: no bundle at {internal}")
    found = bundled_system_libraries(internal)
    if found:
        raise RuntimeError(
            "Frozen Linux library verification failed: the bundle carries "
            "libraries that must come from the system it runs on, where they "
            "shadow the copies the system's graphics and font stack need: "
            + ", ".join(found)
        )
    return internal


def _bundle_root(output: Path) -> Path:
    output = Path(output)
    if output.suffix.lower() == ".app":
        return output / "Contents" / "Resources"
    return output.parent / "_internal"


def _transport_kernel_paths(output: Path, name: str) -> list[Path]:
    """Where a frozen app may keep the kernel; resource_path() finds the first.

    A macOS bundle's sys._MEIPASS is Contents/Frameworks, where PyInstaller
    puts binaries, and Contents/Resources links to them.
    """
    output = Path(output)
    relative = Path("native") / "atlas_transport" / name
    if output.suffix.lower() == ".app":
        return [output / "Contents" / "Frameworks" / relative,
                output / "Contents" / "Resources" / relative]
    return [output.parent / "_internal" / relative]


def verify_frozen_transport_kernel(output: Path, record: dict | None) -> Path | None:
    """The bundle carries exactly the transport kernel its build record names.

    Returns the bundled library, or None when the record says this build has
    none (and the bundle agrees). The packaged smoke then proves the app
    loads what it carries.
    """
    if (not isinstance(record, dict) or not isinstance(record.get("bundled"), bool)
            or (record["bundled"] and not record.get("file"))):
        raise RuntimeError(
            "The build record does not say whether this build carries the "
            "moisture transport kernel")
    from world.transport_kernel import library_name
    found = next((path for path in _transport_kernel_paths(
        output, record.get("file") or library_name()) if path.is_file()), None)
    if not record["bundled"]:
        if found is not None:
            raise RuntimeError(
                f"{found} is bundled, but the build record says this build "
                f"compiled no transport kernel ({record.get('reason')})")
        return None
    if found is None:
        raise RuntimeError(
            f"The build record names the transport kernel {record['file']}, "
            "but the bundle does not carry it")
    if int(record.get("threads_checked") or 0) < 2:
        # Every build's self-check splits the kernel over several threads and
        # holds it to one thread's bytes; a record without that never ran it.
        raise RuntimeError(
            f"The build record names the transport kernel {record['file']}, "
            "but does not say it was checked split over threads")
    # The record's digest is the compiled file's. Signing rewrites a macOS
    # copy, so the bundle is held to the name and the smoke to the loading.
    return found


def verify_frozen_web_assets(
    output: Path, source_web: Path | None = None
) -> Path:
    """The interface is sealed, complete and exactly what the build packed.

    Every packed file must be in ``web.pack`` as the comment-stripped form of
    its source; ``web/vendor`` must be carried byte for byte; and nothing
    else may sit loose in the bundle's ``web`` folder, where anyone could
    read it.
    """
    from desktop.build.web_minify import minify_asset
    from desktop.build.web_pack import UNPACKED_PREFIXES, packed_names
    from world.web_assets import PACK_NAME, unseal
    import io
    import zipfile

    source_web = Path(source_web) if source_web is not None else ROOT / "web"
    bundle = _bundle_root(output)
    pack = bundle / PACK_NAME
    missing: list[str] = []
    changed: list[str] = []
    loose: list[str] = []
    if not pack.is_file():
        raise RuntimeError(f"Frozen dashboard asset verification failed (missing: {PACK_NAME})")
    archive = zipfile.ZipFile(io.BytesIO(unseal(pack.read_bytes())))
    members = set(archive.namelist())
    for relative in packed_names(source_web):
        if relative not in members:
            missing.append(relative)
        elif archive.read(relative) != minify_asset(
                relative, (source_web / relative).read_bytes()):
            changed.append(relative)
    bundled_web = bundle / "web"
    for source in sorted(source_web.rglob("*")):
        relative = source.relative_to(source_web).as_posix()
        if not source.is_file() or not relative.startswith(UNPACKED_PREFIXES):
            continue
        bundled = bundled_web / relative
        if not bundled.is_file():
            missing.append(relative)
        elif hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(
                bundled.read_bytes()).digest():
            changed.append(relative)
    if bundled_web.is_dir():
        for bundled in sorted(bundled_web.rglob("*")):
            relative = bundled.relative_to(bundled_web).as_posix()
            if bundled.is_file() and not relative.startswith(UNPACKED_PREFIXES):
                loose.append(relative)
    if missing or changed or loose:
        details = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if changed:
            details.append("changed: " + ", ".join(changed))
        if loose:
            details.append("readable outside the pack: " + ", ".join(loose))
        raise RuntimeError(
            "Frozen dashboard asset verification failed (" + "; ".join(details) + ")"
        )
    return pack


#: Nothing of CartoVox's own Python may ship as source.
_PROTECTED_SOURCES = ("world", "studio_routes", "desktop")


def verify_frozen_source_hidden(
    output: Path, facts_path: Path | None = None
) -> Path:
    """The build ships no CartoVox source, and the facts that replace it.

    Setting help and the Advanced sheet read ``world/source_facts.json``
    instead of the modules (world/source_facts.py); it must be the file this
    build measured. And no ``.py`` of CartoVox's own may be anywhere in the
    bundle: the code ships as bytecode compiled from the docstring-free
    staging copy.
    """
    from world.source_facts import FACTS_NAME

    bundle = _bundle_root(output)
    facts_path = Path(facts_path) if facts_path is not None else FACTS_BUILD_DIR / FACTS_NAME
    bundled = bundle / "world" / FACTS_NAME
    if not bundled.is_file():
        raise RuntimeError(f"Frozen build is missing world/{FACTS_NAME}")
    if facts_path.is_file() and bundled.read_bytes() != facts_path.read_bytes():
        raise RuntimeError(f"Frozen world/{FACTS_NAME} is not the one this build measured")
    shipped = sorted(
        path.relative_to(bundle).as_posix() for path in bundle.rglob("*.py")
        if path.relative_to(bundle).parts[0] in _PROTECTED_SOURCES)
    from desktop.build.stage_sources import SCRIPTS
    shipped += [name for name in SCRIPTS if (bundle / name).exists()]
    if shipped:
        raise RuntimeError("Frozen build ships CartoVox source: " + ", ".join(shipped[:12]))
    return bundled


def verify_frozen_licence_documents(
    output: Path, source_root: Path | None = None
) -> Path:
    """Require the shipped build to carry the licence it is distributed under.

    `GET /api/legal` and the first-run gate both read these through
    `world.paths.resource_path`. A build that drops them cannot show a tester
    the terms, and `desktop.legal.read_document` returns None rather than
    inventing text -- so the failure would surface as a licence page that
    refuses to display. Catch it here instead, where the message names the
    missing file.
    """
    output = Path(output)
    source_root = Path(source_root) if source_root is not None else ROOT
    if output.suffix.lower() == ".app":
        bundled_root = output / "Contents" / "Resources"
    else:
        bundled_root = output.parent / "_internal"

    missing: list[str] = []
    changed: list[str] = []
    for name in ("EULA.md", "THIRD-PARTY-NOTICES.md"):
        source = source_root / name
        if not source.is_file():
            missing.append(name)
            continue
        bundled = bundled_root / name
        if not bundled.is_file():
            missing.append(name)
            continue
        if hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(
                bundled.read_bytes()).digest():
            changed.append(name)
    if missing or changed:
        details = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if changed:
            details.append("changed: " + ", ".join(changed))
        raise RuntimeError(
            "Frozen licence document verification failed ("
            + "; ".join(details) + ")"
        )
    return bundled_root


def verify_update_licences(output: Path) -> Path:
    """Return the notices for the bundled update signature dependency."""
    root = _bundle_root(output)
    candidates = list(root.glob("cryptography-*.dist-info"))
    if len(candidates) != 1 or not (candidates[0] / "METADATA").is_file():
        raise RuntimeError("Frozen build must carry one cryptography dist-info directory")
    licences = candidates[0] / "licenses"
    for name in ("LICENSE.APACHE", "LICENSE.BSD"):
        notice = licences / name
        if not notice.is_file() or not notice.stat().st_size:
            raise RuntimeError(f"Frozen build is missing cryptography's {name}")
    return licences


def verify_frozen_qt_binding(
    output: Path, platform_name: str | None = None,
) -> Path:
    """Enforce the reviewed desktop binding and its retained licence texts.

    Linux deliberately uses PySide6 so CartoVox can keep its proprietary
    application licence while respecting Qt's LGPL terms. macOS and Windows
    use their operating-system web views and must not acquire either Python
    Qt binding accidentally. The installed-artifact verifier repeats this
    check after packaging.
    """
    output = Path(output)
    platform_name = platform_name or sys.platform
    if output.suffix.lower() == ".app":
        bundled_root = output / "Contents" / "Resources"
    else:
        bundled_root = output.parent / "_internal"

    pyside = bundled_root / "PySide6"
    pyqt = bundled_root / "PyQt6"
    if platform_name.startswith("linux"):
        if not pyside.is_dir():
            raise RuntimeError(
                "Frozen Linux Qt verification failed: PySide6 is missing"
            )
        if pyqt.exists():
            raise RuntimeError(
                "Frozen Linux Qt verification failed: PyQt6 is bundled; "
                "the reviewed Linux binding is PySide6"
            )
        licence_root = bundled_root / "third-party-licenses" / "qt"
        missing = []
        changed = []
        licence_files = []
        for name in QT_LICENSE_FILES:
            source = QT_LICENSE_ROOT / name
            bundled = licence_root / name
            if not source.is_file() or not bundled.is_file():
                missing.append(name)
                continue
            if hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(
                    bundled.read_bytes()).digest():
                changed.append(name)
                continue
            licence_files.append(bundled)
        licence_text = "\n".join(
            path.read_text(encoding="utf-8", errors="ignore")
            for path in licence_files
        )
        if (
            missing
            or changed
            or "GNU LESSER GENERAL PUBLIC LICENSE" not in licence_text
            or "GNU GENERAL PUBLIC LICENSE" not in licence_text
        ):
            details = []
            if missing:
                details.append("missing: " + ", ".join(missing))
            if changed:
                details.append("changed: " + ", ".join(changed))
            raise RuntimeError(
                "Frozen Linux Qt verification failed: the PySide6 LGPL and "
                "GPL licence texts are not retained unchanged"
                + (" (" + "; ".join(details) + ")" if details else "")
            )
    elif pyside.exists() or pyqt.exists():
        bundled = ", ".join(
            name for name, path in (("PySide6", pyside), ("PyQt6", pyqt))
            if path.exists()
        )
        raise RuntimeError(
            f"Frozen {platform_name} Qt verification failed: {bundled} is "
            "bundled even though this platform uses its system web view"
        )
    return bundled_root


_MACHO_THIN = {b"\xcf\xfa\xed\xfe": 32, b"\xce\xfa\xed\xfe": 28}
_MACHO_FAT = {b"\xca\xfe\xba\xbe": 20, b"\xca\xfe\xba\xbf": 32}
_LC_VERSION_MIN_MACOSX = 0x24
_LC_BUILD_VERSION = 0x32
_PLATFORM_MACOS = 1


def _version_tuple(text: str) -> tuple[int, int, int]:
    parts = [int(part) for part in str(text).split(".")]
    return tuple((parts + [0, 0, 0])[:3])  # type: ignore[return-value]


def _version_text(version: tuple[int, ...]) -> str:
    major, minor, patch = (tuple(version) + (0, 0, 0))[:3]
    return f"{major}.{minor}" + (f".{patch}" if patch else "")


def _thin_macos_minimum(data: bytes, offset: int, header: int) -> tuple[int, ...] | None:
    import struct
    ncmds = struct.unpack_from("<I", data, offset + 16)[0]
    cursor = offset + header
    for _ in range(ncmds):
        if cursor + 8 > len(data):
            return None
        command, size = struct.unpack_from("<II", data, cursor)
        if command == _LC_BUILD_VERSION:
            platform_id, encoded = struct.unpack_from("<II", data, cursor + 8)
            if platform_id == _PLATFORM_MACOS:
                return (encoded >> 16, (encoded >> 8) & 0xFF, encoded & 0xFF)
        elif command == _LC_VERSION_MIN_MACOSX:
            encoded = struct.unpack_from("<I", data, cursor + 8)[0]
            return (encoded >> 16, (encoded >> 8) & 0xFF, encoded & 0xFF)
        if size < 8:
            return None
        cursor += size
    return None


def macho_macos_minimum(path: Path) -> tuple[int, ...] | None:
    """The oldest macOS a Mach-O file declares it runs on, or None.

    Read from the file's own load commands (``LC_BUILD_VERSION``, or the older
    ``LC_VERSION_MIN_MACOSX``), the same field ``otool -l`` prints as minos.
    For a universal binary the highest slice wins. Anything that is not
    Mach-O answers None.
    """
    import struct
    try:
        with open(path, "rb") as handle:
            magic = handle.read(4)
            if magic not in _MACHO_THIN and magic not in _MACHO_FAT:
                return None
            data = magic + handle.read()
    except OSError:
        return None
    if magic in _MACHO_THIN:
        return _thin_macos_minimum(data, 0, _MACHO_THIN[magic])
    count = struct.unpack_from(">I", data, 4)[0]
    if count > 32:      # a Java class file shares the fat magic
        return None
    entry = _MACHO_FAT[magic]
    found = []
    for index in range(count):
        base = 8 + index * entry
        slice_offset = (struct.unpack_from(">I", data, base + 8)[0] if entry == 20
                        else struct.unpack_from(">Q", data, base + 8)[0])
        slice_magic = data[slice_offset:slice_offset + 4]
        if slice_magic in _MACHO_THIN:
            minimum = _thin_macos_minimum(data, slice_offset, _MACHO_THIN[slice_magic])
            if minimum:
                found.append(minimum)
    return max(found) if found else None


def verify_macos_architecture(app: Path, tag: str) -> None:
    """Require the named CPU in every loadable Mach-O, including native data assets."""
    import struct
    cpu_type = {"arm64": 0x0100000C, "x64": 0x01000007}[tag]
    executable = app / "Contents" / "MacOS" / APP_DISPLAY_NAME
    checked_executable = False
    for path in (app / "Contents").rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as stream:
            header = stream.read(8)
            magic = header[:4]
            if magic in _MACHO_THIN:
                architectures = {struct.unpack("<I", header[4:])[0]}
            elif magic in _MACHO_FAT:
                count = struct.unpack(">I", header[4:])[0]
                if count > 32:  # Java class files share the magic.
                    continue
                entry_size = _MACHO_FAT[magic]
                architectures = {struct.unpack_from(">I", stream.read(entry_size))[0]
                                 for _ in range(count)}
            else:
                continue
        if cpu_type not in architectures:
            raise RuntimeError(f"{path.relative_to(app)} has no {tag} macOS slice")
        if path == executable:
            checked_executable = True
    if not checked_executable:
        raise RuntimeError(f"Missing Mach-O application executable: {executable}")


def verify_frozen_macos_floor(app: Path) -> tuple[int, ...]:
    """The bundle's declared macOS floor covers every library inside it.

    0.8.3 shipped an app whose own executable ran on macOS 11 while NumPy's
    Accelerate build inside it needed 14, with no ``LSMinimumSystemVersion``
    at all: older Macs opened it and the server worker died seconds later.
    The floor is read back from the bundle, and every Mach-O file's own
    minimum is compared against it, so a dependency update that raises the
    floor fails the build instead of a tester's first launch.
    """
    import plistlib
    app = Path(app)
    with open(app / "Contents" / "Info.plist", "rb") as handle:
        declared_text = str(plistlib.load(handle).get("LSMinimumSystemVersion") or "")
    if not declared_text:
        raise RuntimeError(
            "Frozen macOS verification failed: Info.plist declares no "
            "LSMinimumSystemVersion")
    declared = _version_tuple(declared_text)
    if declared != _version_tuple(MACOS_MINIMUM_VERSION):
        raise RuntimeError(
            f"Frozen macOS verification failed: Info.plist declares macOS "
            f"{declared_text}, but desktop/version.py says {MACOS_MINIMUM_VERSION}")
    highest: tuple[int, ...] = (0, 0, 0)
    needs_more = []
    for path in sorted((app / "Contents").rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        minimum = macho_macos_minimum(path)
        if minimum is None:
            continue
        highest = max(highest, minimum)
        if minimum > declared:
            needs_more.append(
                f"{path.relative_to(app)} needs macOS {_version_text(minimum)}")
    if needs_more:
        raise RuntimeError(
            f"Frozen macOS verification failed: the bundle declares macOS "
            f"{declared_text}, but " + "; ".join(needs_more[:5])
            + (f" and {len(needs_more) - 5} more" if len(needs_more) > 5 else ""))
    return highest


def verify_frozen_build_provenance(
    output: Path, source: Path = PROVENANCE_BUILD_DIR,
) -> Path:
    """Require an exact, internally consistent record and SBOM in the app."""
    output = Path(output)
    if output.suffix.lower() == ".app":
        bundled = output / "Contents" / "Resources" / "build-provenance"
    else:
        bundled = output.parent / "_internal" / "build-provenance"
    verify_build_provenance(bundled)
    for filename in (BUILD_RECORD_FILENAME, SBOM_FILENAME):
        expected = Path(source) / filename
        actual = bundled / filename
        if not expected.is_file() or actual.read_bytes() != expected.read_bytes():
            raise RuntimeError(
                f"Frozen build provenance changed or omitted {filename}")
    return bundled


def prepare_windows_build_output() -> None:
    """Clear the previous Windows bundle before PyInstaller does expensive work."""
    if not sys.platform.startswith("win"):
        return
    output = APP_DIST / APP_DISPLAY_NAME
    if not output.exists():
        return

    def remove_readonly(function, path, error):
        # Windows refuses to delete read-only files. Clear only that attribute
        # on generated build output; a real sharing/permission error still fails.
        if not isinstance(error, PermissionError):
            raise error
        mode = os.stat(path).st_mode
        if mode & stat.S_IWRITE:
            raise error
        os.chmod(path, mode | stat.S_IWRITE)
        function(path)

    try:
        shutil.rmtree(output, onexc=remove_readonly)
    except PermissionError as error:
        blocked = error.filename or str(output)
        raise RuntimeError(
            f"Windows cannot remove the previous build file: {blocked}. "
            "Close CartoVox, including any background CartoVox.exe "
            "process, then retry the build. If no app is running, check this "
            "file's permissions or security-software lock. Compilation has "
            "not started; the installer was not rebuilt."
        ) from error


def usage_service_url(environ=None) -> str:
    """Where this build's opt-in usage reports go, if the author opts in.

    cartovox.org unless ``CARTOVOX_USAGE_SERVICE_URL`` names another; a local
    test build that must never touch the network sets
    ``CARTOVOX_BUILD_WITHOUT_USAGE_SERVICE=1``.
    """
    environment = os.environ if environ is None else environ
    if str(environment.get(ALLOW_NO_SERVICE_ENV, "")).strip() == "1":
        return ""
    url = str(environment.get(USAGE_SERVICE_ENV, "") or DEFAULT_USAGE_SERVICE_URL).strip().rstrip("/")
    if not url.startswith("https://"):
        raise RuntimeError(f"{USAGE_SERVICE_ENV} must be an https:// address")
    return url


def prepare_protected_inputs() -> dict:
    """Stage docstring-free sources, seal the interface, measure the source."""
    from desktop.build.stage_sources import stage
    from desktop.build.web_pack import build_pack
    from world.source_facts import write_facts
    from world.web_assets import PACK_NAME

    url = usage_service_url()
    staged = stage(ROOT, STAGE_DIR)
    service = STAGE_DIR / "desktop" / "usage_service.json"
    service.write_text(json.dumps({"url": url}) + "\n", encoding="utf-8")
    pack = build_pack(ROOT / "web", WEB_PACK_BUILD_DIR / PACK_NAME)
    facts = write_facts(FACTS_BUILD_DIR)
    print(f"Staged {staged['python_files']} modules without "
          f"{staged['docstrings_removed']} docstrings; sealed {pack['files']} "
          f"interface files ({pack['pack_bytes']:,} bytes); wrote {facts.name}.")
    return {"staged": staged, "pack": {k: v for k, v in pack.items() if k != "digests"},
            "service_url": url}


def freeze() -> Path:
    """Create the platform-native one-folder application bundle."""
    prepare_windows_build_output()
    transport_kernel = build_transport_kernel(TRANSPORT_BUILD_DIR)
    if sys.platform == "darwin":
        bridge = BUILD_ROOT / "metal-bridge" / "libcartovox_metal.dylib"
        bridge.unlink(missing_ok=True)
        if shutil.which("xcrun"):
            try:
                run([sys.executable, "-m", "scripts.build_gpu", "--output", str(bridge)])
            except subprocess.CalledProcessError as exc:
                bridge.unlink(missing_ok=True)
                print(f"Optional Metal bridge unavailable ({exc}); the app will use the CPU.")
    if sys.platform.startswith("win"):
        # Local builds must include the same accelerator as CI builds. It is
        # this checkout's own source, so there is no archive to check against
        # the lock's hashes; --no-deps keeps pip from fetching anything else.
        run([sys.executable, "-m", "pip", "install", "--no-deps",
             "--no-build-isolation", str(ROOT / "native" / "atlas_alloc")])
    # Keep release-tag validation dependency-free in the publishing job.
    from desktop.build.make_icons import generate_icons

    if sys.platform.startswith("linux"):
        validate_linux_build_python()
    verify_locked_environment()
    write_build_provenance(
        PROVENANCE_BUILD_DIR, require_installed=True,
        transport_kernel=transport_kernel_record(transport_kernel))
    prepare_protected_inputs()
    generate_icons(BUILD_ROOT / "icons")
    write_windows_version_info()
    run([
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(APP_DIST),
        "--workpath",
        str(BUILD_ROOT / "pyinstaller"),
        str(SPEC),
    ])
    if sys.platform == "darwin":
        output = APP_DIST / f"{APP_DISPLAY_NAME}.app"
    elif sys.platform.startswith("win"):
        output = APP_DIST / APP_DISPLAY_NAME / f"{APP_DISPLAY_NAME}.exe"
    else:
        output = APP_DIST / APP_DISPLAY_NAME / APP_DISPLAY_NAME
    if not output.exists():
        raise FileNotFoundError(f"PyInstaller did not create {output}")
    verify_frozen_web_assets(output)
    verify_frozen_source_hidden(output)
    verify_frozen_licence_documents(output)
    verify_update_licences(output)
    verify_frozen_transport_kernel(output, transport_kernel_record(transport_kernel))
    verify_frozen_qt_binding(output)
    verify_frozen_build_provenance(output)
    if sys.platform == "darwin":
        verify_frozen_macos_floor(output)
    if sys.platform.startswith("linux"):
        verify_frozen_linux_python(output)
        verify_frozen_linux_system_libraries(output)
    return output


def _macos_installer() -> Path:
    app = APP_DIST / f"{APP_DISPLAY_NAME}.app"
    if not app.is_dir():
        raise FileNotFoundError(f"Build the application first: {app}")
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    architecture = macos_architecture_tag()
    verify_macos_architecture(app, architecture)
    destination = INSTALLER_DIST / (
        f"{installer_stem()}-macOS-{architecture}.dmg"
    )
    staging = BUILD_ROOT / "dmg-staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        shutil.copytree(app, staging / app.name, symlinks=True)
        # Put the terms beside the app in the mounted image, so they are
        # readable before anything is dragged to Applications. The bundle
        # already carries both files (see cartovox.spec) and the installed
        # app presents the same agreement at first launch; this is the copy a
        # user sees while deciding whether to install.
        for name in ("EULA.md", "THIRD-PARTY-NOTICES.md"):
            source = ROOT / name
            if not source.is_file():
                raise FileNotFoundError(
                    f"{name} is missing; refusing to build an installer "
                    "without licence terms")
            shutil.copy2(source, staging / name)
        os.symlink("/Applications", staging / "Applications")
        run([
            "hdiutil", "create",
            "-volname", APP_DISPLAY_NAME,
            "-srcfolder", str(staging),
            # LZMA disk images open natively from macOS 10.15; our floor is 14.
            "-ov", "-format", "ULMO",
            str(destination),
        ])
        from desktop.build.signing import notarize_macos
        notarize_macos(destination)

    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return destination


def _windows_installer() -> Path:
    source = APP_DIST / APP_DISPLAY_NAME
    executable = source / f"{APP_DISPLAY_NAME}.exe"
    if not executable.is_file():
        raise FileNotFoundError(f"Build the application first: {executable}")
    terms = eula_path().read_bytes()
    if (source / "_internal" / "EULA.md").read_bytes() != terms:
        raise RuntimeError("Rebuild CartoVox before packaging a changed EULA.")
    eula_checksum = hashlib.sha256(terms).hexdigest()
    makensis = shutil.which("makensis")
    if not makensis:
        common = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
        candidate = common / "NSIS" / "makensis.exe"
        makensis = str(candidate) if candidate.is_file() else None
    if not makensis:
        raise RuntimeError("NSIS makensis is required to build the Windows installer")
    from desktop.build.signing import sign_windows
    sign_windows(executable, run=run)
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    destination = INSTALLER_DIST / f"{installer_stem()}-Windows-Setup.exe"
    icon = BUILD_ROOT / "icons" / "CartoVox.ico"
    if not icon.is_file():
        raise FileNotFoundError(f"Generate the application icon first: {icon}")
    run([
        makensis,
        f"/DAPP_VERSION={APP_VERSION}",
        f"/DRELEASE_NAME={RELEASE_NAME}",
        f"/DSOURCE_DIR={source}",
        f"/DOUTPUT_FILE={destination}",
        f"/DICON_FILE={icon}",
        f"/DLICENSE_FILE={windows_license_text()}",
        f"/DEULA_VERSION={EULA_VERSION}",
        f"/DEULA_SHA256={eula_checksum}",
        str(NSIS_SCRIPT),
    ])
    sign_windows(destination, run=run)
    return destination


def windows_license_text() -> Path:
    """Write the EULA as the plain text NSIS' licence page requires.

    Generated from the same `EULA.md` the application serves, so the terms a
    Windows user accepts at install time are the terms the installed app shows.
    A build that cannot read the agreement fails here rather than producing an
    installer with no licence page.
    """
    text = read_document("eula")
    if not text:
        raise RuntimeError("EULA.md is missing or unreadable; refusing to build "
                           "an installer without licence terms")
    destination = BUILD_ROOT / "EULA.txt"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")
    return destination


def stage_linux_package(source: Path, staging: Path, architecture: str) -> Path:
    """Create a Debian package tree around a frozen one-folder build.

    Keeping the package metadata as ordinary files under ``installer/linux``
    makes the installed layout reviewable without running a Linux build.
    """
    if staging.exists():
        shutil.rmtree(staging)
    payload = staging / "opt" / "cartovox"
    payload.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, payload, symlinks=True)

    binary = staging / "usr" / "bin" / "cartovox"
    desktop_entry = (
        staging / "usr" / "share" / "applications" / "cartovox.desktop"
    )
    icon = (
        staging / "usr" / "share" / "icons" / "hicolor" / "512x512"
        / "apps" / "cartovox.png"
    )
    # Names .cartovox files as CartoVox projects, so a double-click opens them.
    mime_type = staging / "usr" / "share" / "mime" / "packages" / "cartovox.xml"
    control_dir = staging / "DEBIAN"
    # Debian Policy requires the copyright file under /usr/share/doc/<pkg>.
    # Nothing shipped one before, so an installed package carried no licence
    # at all -- including no notice of the GPL-3.0 Qt components on Linux.
    docs_dir = staging / "usr" / "share" / "doc" / "cartovox"
    for directory in (binary.parent, desktop_entry.parent, icon.parent,
                      mime_type.parent, control_dir, docs_dir):
        directory.mkdir(parents=True, exist_ok=True)

    shutil.copy2(LINUX_INSTALLER / "cartovox", binary)
    shutil.copy2(LINUX_INSTALLER / "cartovox.desktop", desktop_entry)
    shutil.copy2(LINUX_INSTALLER / "cartovox-mime.xml", mime_type)
    shutil.copy2(LINUX_INSTALLER / "copyright", docs_dir / "copyright")
    for script_name in ("postinst", "postrm"):
        shutil.copy2(LINUX_INSTALLER / script_name, control_dir / script_name)
        (control_dir / script_name).chmod(0o755)
    binary.chmod(0o755)

    generated_icon = BUILD_ROOT / "icons" / "CartoVox.png"
    if not generated_icon.is_file():
        from desktop.build.make_icons import generate_icons

        generated_icon = generate_icons(BUILD_ROOT / "icons", platform="linux")
    shutil.copy2(generated_icon, icon)

    # Symlinks are copied as links (PyInstaller points 165 Qt libraries in
    # _internal at the copies under PySide6/Qt/lib); following them counted
    # those files twice and declared 1.34 GB for an 854 MB install in 0.9.1.
    installed_bytes = sum(
        path.stat().st_size for path in staging.rglob("*")
        if path.is_file() and not path.is_symlink()
    )
    control = (LINUX_INSTALLER / "control.in").read_text(encoding="utf-8")
    control = (
        control.replace("@VERSION@", APP_VERSION)
        .replace("@ARCHITECTURE@", architecture)
        .replace("@INSTALLED_SIZE@", str(max(1, (installed_bytes + 1023) // 1024)))
    )
    (control_dir / "control").write_text(control, encoding="utf-8")
    return staging


def _linux_installer() -> Path:
    source = APP_DIST / APP_DISPLAY_NAME
    executable = source / APP_DISPLAY_NAME
    if not executable.is_file():
        raise FileNotFoundError(f"Build the application first: {executable}")
    verify_frozen_linux_python(executable)
    verify_frozen_linux_system_libraries(executable)
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        raise RuntimeError("dpkg-deb is required to build the Linux installer")
    release_arch, package_arch = linux_architecture_tags()
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    destination = INSTALLER_DIST / (
        f"{installer_stem()}-Linux-{release_arch}.deb"
    )
    destination.unlink(missing_ok=True)
    staging = stage_linux_package(
        source, BUILD_ROOT / "linux-package", package_arch
    )
    run([dpkg_deb, "--root-owner-group", "--build", str(staging), str(destination)])
    if not destination.is_file():
        raise FileNotFoundError(f"dpkg-deb did not create {destination}")
    return destination


def stage_linux_portable(source: Path, staging: Path) -> Path:
    """Stage a relocatable Linux bundle around a frozen application.

    The Debian package remains the convenient choice on Debian-family
    desktops.  This bundle deliberately avoids package-manager assumptions so
    Fedora, RHEL 9, Arch and other glibc distributions can extract it
    anywhere and run CartoVox without installing or replacing the system C
    library.
    """
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copytree(source, staging / APP_DISPLAY_NAME, symlinks=True)

    launcher = staging / "run-cartovox"
    diagnostic = staging / "check-runtime.sh"
    readme = staging / "README.txt"
    shutil.copy2(LINUX_INSTALLER / "portable-launcher", launcher)
    shutil.copy2(LINUX_INSTALLER / "check-runtime.sh", diagnostic)
    shutil.copy2(LINUX_INSTALLER / "PORTABLE-README.txt", readme)
    for executable in (launcher, diagnostic):
        executable.chmod(0o755)

    readme.write_text(
        readme.read_text(encoding="utf-8")
        .replace("@VERSION@", APP_VERSION)
        .replace("@GLIBC_BASELINE@", LINUX_PORTABLE_GLIBC),
        encoding="utf-8",
    )
    return staging


def _linux_portable() -> Path:
    if not sys.platform.startswith("linux"):
        raise RuntimeError("The portable Linux bundle must be built on Linux")
    source = APP_DIST / APP_DISPLAY_NAME
    executable = source / APP_DISPLAY_NAME
    if not executable.is_file():
        raise FileNotFoundError(f"Build the application first: {executable}")
    verify_frozen_linux_python(executable)
    # Again here: build_linux_portable.sh copies the xcb-util libraries into
    # the freeze between the two build.py runs.
    verify_frozen_linux_system_libraries(executable)
    release_arch, _package_arch = linux_architecture_tags()
    bundle_name = (
        f"{installer_stem()}-Linux-{release_arch}-"
        f"glibc{LINUX_PORTABLE_GLIBC}-portable"
    )
    staging = stage_linux_portable(
        source, BUILD_ROOT / "linux-portable" / bundle_name
    )
    INSTALLER_DIST.mkdir(parents=True, exist_ok=True)
    destination = INSTALLER_DIST / f"{bundle_name}.tar.gz"
    destination.unlink(missing_ok=True)
    with tarfile.open(destination, "w:gz", compresslevel=9) as archive:
        archive.add(staging, arcname=bundle_name, recursive=True)
    if not destination.is_file():
        raise FileNotFoundError(f"Portable archive was not created: {destination}")
    return destination


def installer() -> Path:
    if sys.platform == "darwin":
        return _macos_installer()
    if sys.platform.startswith("win"):
        return _windows_installer()
    if sys.platform.startswith("linux"):
        return _linux_installer()
    raise RuntimeError("Installers are supported on macOS, Windows, and Linux")


def verify_installer_artifact(artifact: Path) -> None:
    """Install what was just built, start it, and take it off again.

    Freezing verifies the *bundle*: every check above this line reads the tree
    PyInstaller wrote. Nothing here had ever opened the DMG, run the Setup
    executable or unpacked the Debian package -- the hosted workflow did that,
    and was the only caller of the packaged smoke for all three. So the build
    ends by verifying its own artifact, on the machine that made it, rather
    than handing a tester the first copy anyone opens.

    Imported at call time because `scripts.verify_installer` imports this
    module for the layout helpers it shares.
    """
    from scripts.verify_installer import (
        verification_report_path,
        verify_installer,
    )

    verify_installer(artifact, report_path=verification_report_path(artifact))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--installer", action="store_true",
        help="also wrap the frozen app in a DMG, Windows Setup, or Debian package",
    )
    parser.add_argument(
        "--skip-freeze", action="store_true",
        help="reuse an existing frozen app when creating an installer",
    )
    parser.add_argument("--linux-appimage", action="store_true",
                        help="package the x86-64 glibc 2.34 freeze as a type-2 AppImage")
    parser.add_argument(
        "--linux-portable", action="store_true",
        help=(
            "create a relocatable Linux tarball; build inside the compatibility "
            "workflow to enforce its advertised glibc baseline"
        ),
    )
    parser.add_argument(
        "--check-release-tag",
        metavar="TAG",
        help="validate TAG against APP_VERSION, then exit without building",
    )
    parser.add_argument(
        "--transport-kernel", action="store_true",
        help=("compile the moisture transport kernel into native/atlas_transport "
              "for source runs on this machine, then exit without building"),
    )
    args = parser.parse_args(argv)

    if args.check_release_tag:
        validate_release_tag(args.check_release_tag)
        print(f"Release tag matches CartoVox {APP_VERSION}")
        return 0
    if args.transport_kernel:
        library = build_transport_kernel()
        if library is None:
            return 1
        print(f"Built and checked the transport kernel: {library}")
        return 0

    from desktop.build.signing import validate_native_configuration
    validate_native_configuration()

    if not args.skip_freeze:
        frozen = freeze()
        print(f"Built application: {frozen}")
    if args.installer:
        artifact = installer()
        print(f"Built installer: {artifact}")
        verify_installer_artifact(artifact)
    if args.linux_appimage:
        from desktop.build.linux_appimage import build as build_appimage
        print(f"Built Linux AppImage: {build_appimage()}")
    if args.linux_portable:
        artifact = _linux_portable()
        print(f"Built portable Linux bundle: {artifact}")
        # The one artifact whose freeze and verification cannot share a
        # container: it is frozen on manylinux to hold its glibc baseline,
        # which has no desktop userland to start it in.
        # `scripts/build_linux_portable.sh` verifies it in a second container.
        print("Verify it with: scripts/verify_installer.py --portable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
