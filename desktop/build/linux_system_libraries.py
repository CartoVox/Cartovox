"""The shared libraries a Linux CartoVox takes from the system it runs on.

PyInstaller collects every shared library the frozen application links,
wherever it finds one. The Linux freeze runs on a manylinux image (AlmaLinux
9 on manylinux_2_34 since Delta V9; AlmaLinux 8 on manylinux_2_28 before
that), so besides the libraries CartoVox genuinely has to carry it used to
pick up that host's graphics driver stack, font stack, C++ runtime and
desktop session libraries -- in Delta V7, copies from 2018-era AlmaLinux 8. The
bootloader puts ``_internal`` first on ``LD_LIBRARY_PATH``, so each of those
copies was found before the system's own, for the application *and for every
system library loaded into it afterwards*. That second half is the failure:

* On a current Arch (Mesa 26.2) the driver core, ``libgallium``, needs
  ``GLIBCXX_3.4.26`` and the bundled GCC 8 ``libstdc++`` stops at
  ``3.4.25``, so libglvnd could load no EGL or GLX vendor at all: "EGL not
  available" on Wayland, "Could not initialize GLX" (an abort) on X11, and
  Chromium falling back through every EGL display type to "GLOzone not
  found" -- Delta V7's tester report, reproduced exactly.
* The bundled ``libgbm`` carries Mesa 23.1's private DRI loader; Mesa's own
  ``libEGL_mesa`` links ``libgbm.so.1`` and expects the copy built with it.
* The bundled fontconfig 2.13 cannot read a current fontconfig's
  configuration (``<reset-dirs>``, ``xsi:nil``, new constants) and ignores its
  caches.

These are the libraries the AppImage project's excludelist and the
manylinux policy also leave to the host. Nothing here is CartoVox code: the
PySide6 and other wheels link every one of them from the system, and only
the freeze ever copied them.

What stays bundled, deliberately:

* CPython's own runtime and its dependencies (OpenSSL 1.1, ``libffi.so.6``,
  SQLite, Kerberos for Qt Network). Current distributions carry different
  sonames or none, so these never shadow a system copy and must ship.
* The XCB extension and xcb-util libraries and xkbcommon that Qt's XCB
  plugin needs (``build_linux_portable.sh`` copies some explicitly). They are
  not installed by default everywhere, which is why they are carried; their
  ABIs only grow, and ``libxcb.so.1`` itself already comes from the system
  (PyInstaller leaves it out).
* The X11 extension libraries (libXext, libXfixes, libXrender, libXau).
  The build host's are as old as the oldest system the bundle supports, so
  they only ever run on the same or a newer ``libxcb`` -- the safe direction.
  ``libX11`` itself is not among them: Chromium needs a thread-safe Xlib
  (1.8 or later), AlmaLinux 8's was 1.6, and an Arch tester on an AMD GPU
  saw "Xlib is not thread-safe" with it in place. It stays the system's
  even now that the build host's is 1.8.
* zlib, zstd and libatomic: plain, stable, needed by Qt, and not part of any
  desktop's configuration.

``build.py`` checks after every Linux freeze that none of these files is in
the bundle; ``scripts/verify_installer.py`` checks the shipped artifacts;
``desktop/installer/linux/check-runtime.sh`` names the ones a system lacks.
"""

from __future__ import annotations

from pathlib import Path


#: Why each group comes from the system.
GROUPS = {
    "graphics": (
        "the GPU driver stack: Mesa or a vendor driver ships these matched to "
        "its kernel driver and its own EGL/GLX vendor libraries"
    ),
    "compiler-runtime": (
        "the GCC runtime: every system library loaded into the process (Mesa "
        "and LLVM first) needs a libstdc++ at least as new as the one it was "
        "built with, and the bundle needs only GCC 11's (GLIBCXX_3.4.29)"
    ),
    "fonts": (
        "the font stack: fontconfig reads the system's configuration and "
        "caches, which a copy from another distribution cannot parse"
    ),
    "session": (
        "the desktop session libraries: D-Bus and GLib talk to the running "
        "desktop, and the system's GTK, portals and audio need the system's "
        "copies"
    ),
    "display": (
        "the X11 client library: Chromium needs a thread-safe Xlib (1.8 or "
        "later), AlmaLinux 8's was 1.6, and every desktop with X11 or "
        "XWayland has the system's"
    ),
    "dependency": (
        "linked only by the build host's copies of the libraries above; left "
        "in the bundle, each would shadow the system's copy for the system's "
        "own libraries"
    ),
}

#: soname -> group. Matched by file name anywhere in the bundle: a hashed
#: private copy a wheel carries (``libfreetype-9fc94c80.so.6.20.6``) has its
#: own soname and is not affected.
SYSTEM_LIBRARIES = {
    # Graphics. PyInstaller already leaves libGL/libEGL/libGLX/libGLdispatch/
    # libOpenGL/libGLES*, libdrm and libxcb-dri* out; they are listed so this
    # check holds whatever the next PyInstaller decides.
    "libgbm.so.1": "graphics",
    "libdrm.so.2": "graphics",
    "libEGL.so.1": "graphics",
    "libGL.so.1": "graphics",
    "libGLX.so.0": "graphics",
    "libGLdispatch.so.0": "graphics",
    "libOpenGL.so.0": "graphics",
    "libGLESv1_CM.so.1": "graphics",
    "libGLESv2.so.2": "graphics",
    "libglapi.so.0": "graphics",
    "libxshmfence.so.1": "graphics",
    "libxcb-dri2.so.0": "graphics",
    "libxcb-dri3.so.0": "graphics",
    "libxcb-present.so.0": "graphics",
    "libwayland-client.so.0": "graphics",
    "libwayland-cursor.so.0": "graphics",
    "libwayland-egl.so.1": "graphics",
    "libwayland-server.so.0": "graphics",
    "libvulkan.so.1": "graphics",
    # Xlib: Chromium needs 1.8's thread safety.
    "libX11.so.6": "display",
    "libX11-xcb.so.1": "display",
    # The GCC runtime.
    "libstdc++.so.6": "compiler-runtime",
    "libgcc_s.so.1": "compiler-runtime",
    # Fonts. Pillow's hashed FreeType/HarfBuzz stay; they are private.
    "libfontconfig.so.1": "fonts",
    "libfreetype.so.6": "fonts",
    "libharfbuzz.so.0": "fonts",
    "libexpat.so.1": "fonts",
    # D-Bus and GLib.
    "libdbus-1.so.3": "session",
    "libglib-2.0.so.0": "session",
    "libgobject-2.0.so.0": "session",
    "libgio-2.0.so.0": "session",
    "libgmodule-2.0.so.0": "session",
    "libgthread-2.0.so.0": "session",
    # Needed only by AlmaLinux 8's FreeType (libpng16, libbz2), libdbus
    # (systemd 239 and its tail) and GLib (RHEL's GnuTLS-backed checksums,
    # PCRE 1, libmount).
    "libpng16.so.16": "dependency",
    "libbz2.so.1": "dependency",
    "libsystemd.so.0": "dependency",
    "libcap.so.2": "dependency",
    "libgcrypt.so.20": "dependency",
    "libgpg-error.so.0": "dependency",
    "liblz4.so.1": "dependency",
    "liblzma.so.5": "dependency",
    "libmount.so.1": "dependency",
    "libblkid.so.1": "dependency",
    "libuuid.so.1": "dependency",
    "libpcre.so.1": "dependency",
    "libgnutls.so.30": "dependency",
    "libnettle.so.6": "dependency",
    "libhogweed.so.4": "dependency",
    "libgmp.so.10": "dependency",
    "libp11-kit.so.0": "dependency",
    "libtasn1.so.6": "dependency",
    "libidn2.so.0": "dependency",
    "libunistring.so.2": "dependency",
    # Needed only by AlmaLinux 9's fontconfig (libxml2) and HarfBuzz
    # (graphite2). libxml2 versions its symbols, so an older copy found first
    # would stop a newer system library that needs a newer one.
    "libxml2.so.2": "dependency",
    "libgraphite2.so.3": "dependency",
}

#: The ones a frozen CartoVox links directly, so a system without them
#: cannot start it. ``check-runtime.sh`` names each with an install hint.
REQUIRED_FROM_SYSTEM = (
    "libgbm.so.1", "libdrm.so.2", "libEGL.so.1", "libGL.so.1",
    "libxshmfence.so.1", "libxcb-dri3.so.0",
    "libstdc++.so.6", "libgcc_s.so.1",
    "libfontconfig.so.1", "libfreetype.so.6", "libexpat.so.1",
    "libdbus-1.so.3", "libglib-2.0.so.0", "libgthread-2.0.so.0",
    "libX11.so.6", "libX11-xcb.so.1",
)


def is_system_library(name: str) -> bool:
    """True for a system library's file name, or its FIPS ``.hmac`` sidecar."""
    name = Path(str(name)).name
    if name.startswith(".") and name.endswith(".hmac"):
        name = name[1:-len(".hmac")]
    return name in SYSTEM_LIBRARIES


def drop_system_libraries(toc):
    """Split a PyInstaller TOC into what ships and what the system provides.

    A TOC entry is ``(destination, source, typecode)``; the destination's
    file name decides, so a symbolic link PyInstaller would have made to a
    system library goes with it.
    """
    kept, dropped = [], []
    for entry in toc:
        (dropped if is_system_library(entry[0]) else kept).append(entry)
    return kept, dropped


def bundled_system_libraries(root: Path) -> list[str]:
    """Every file or link under ``root`` that should have come from the system."""
    root = Path(root)
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if (path.is_file() or path.is_symlink()) and is_system_library(path.name)
    )
