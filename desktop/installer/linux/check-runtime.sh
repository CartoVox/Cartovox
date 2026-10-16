#!/bin/sh
set -eu

ATLAS_PORTABLE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ATLAS_BINARY="$ATLAS_PORTABLE_DIR/CartoVox/CartoVox"
ATLAS_INTERNAL="$ATLAS_PORTABLE_DIR/CartoVox/_internal"

ATLAS_GLIBC_FLOOR="2.34"
ATLAS_DISTRIBUTIONS="Ubuntu 22.04, Debian 12, Fedora 35, RHEL/Rocky/AlmaLinux 9 or newer, or a current Arch"

echo "CartoVox portable Linux runtime check"
if command -v getconf >/dev/null 2>&1; then
  ATLAS_LIBC=$(getconf GNU_LIBC_VERSION 2>/dev/null || true)
  echo "System: ${ATLAS_LIBC:-glibc version unknown}"
  # Qt 6.10 and later are built for glibc 2.34. On an older system every Qt
  # library fails to load, which ldd below reports as dozens of missing
  # GLIBC_2.3x versions; say the one thing that actually helps instead.
  ATLAS_LIBC_VERSION=${ATLAS_LIBC#glibc }
  if [ -n "$ATLAS_LIBC" ] && [ "$ATLAS_LIBC_VERSION" != "$ATLAS_LIBC" ]; then
    ATLAS_OLDEST=$(printf '%s\n%s\n' "$ATLAS_GLIBC_FLOOR" "$ATLAS_LIBC_VERSION" | sort -t. -k1,1n -k2,2n | head -n 1)
    if [ "$ATLAS_OLDEST" != "$ATLAS_GLIBC_FLOOR" ]; then
      echo "ERROR: CartoVox needs glibc $ATLAS_GLIBC_FLOOR or newer; this system has $ATLAS_LIBC_VERSION." >&2
      echo "It runs on $ATLAS_DISTRIBUTIONS." >&2
      echo "Older systems such as Ubuntu 20.04, Debian 11 and RHEL 8 are no longer supported." >&2
      exit 1
    fi
  fi
fi
echo "Executable: $ATLAS_BINARY"

if [ ! -x "$ATLAS_BINARY" ]; then
  echo "ERROR: CartoVox executable is missing or not executable." >&2
  exit 1
fi
if ! command -v ldd >/dev/null 2>&1; then
  echo "ERROR: ldd is required to inspect runtime libraries." >&2
  exit 1
fi

ATLAS_PYTHON=$(find "$ATLAS_INTERNAL" -maxdepth 1 -name 'libpython*.so*' -print 2>/dev/null | sort || true)
ATLAS_PYTHON_PINNED=$(find "$ATLAS_INTERNAL" -maxdepth 1 -name 'libpython3.14.so*' -print -quit 2>/dev/null || true)
ATLAS_OTHER_PYTHON=$(printf '%s\n' "$ATLAS_PYTHON" | sed '/\/libpython3\.14\.so/d; /^$/d')
if [ -z "$ATLAS_PYTHON_PINNED" ] || [ -n "$ATLAS_OTHER_PYTHON" ]; then
  echo "ERROR: This bundle does not contain the supported CPython 3.14 runtime." >&2
  echo "Found: ${ATLAS_PYTHON:-no embedded libpython}" >&2
  echo "Download a corrected CartoVox release; reinstalling this archive will not repair it." >&2
  exit 1
fi
echo "Embedded Python: $(basename "$ATLAS_PYTHON_PINNED")"

# What to install for a library this system lacks. CartoVox deliberately
# uses the system's graphics, font, C++ runtime and desktop-session
# libraries rather than carrying its own: they have to match the system's
# graphics driver and font configuration. Package names differ between
# distributions, so each hint names the component and its usual packages.
atlas_hint() {
  case "$1" in
    libgbm.so*) echo "Mesa's GBM buffer library (often packaged as mesa, libgbm1 or mesa-libgbm)" ;;
    libEGL.so*|libGL.so*|libGLX.so*|libOpenGL.so*|libGLdispatch.so*)
      echo "the OpenGL and EGL libraries (libglvnd or Mesa; often packaged as libglvnd, libegl1/libgl1/libopengl0, or mesa-libEGL/mesa-libGL)" ;;
    libdrm.so*) echo "libdrm, the kernel graphics interface (often packaged as libdrm or libdrm2)" ;;
    libxshmfence.so*) echo "libxshmfence, used by Mesa (often packaged as libxshmfence or libxshmfence1)" ;;
    libstdc++.so*|libgcc_s.so*)
      echo "the GCC C++ runtime, from GCC 11 or newer (often packaged as gcc-libs, libstdc++6 and libgcc-s1, or libstdc++ and libgcc)" ;;
    libc.so*|libm.so*|ld-linux*.so*)
      echo "glibc, the system C library; CartoVox needs glibc $ATLAS_GLIBC_FLOOR or newer ($ATLAS_DISTRIBUTIONS)" ;;
    libfontconfig.so*) echo "Fontconfig (often packaged as fontconfig or libfontconfig1)" ;;
    libfreetype.so*) echo "FreeType (often packaged as freetype2, freetype or libfreetype6)" ;;
    libexpat.so*) echo "Expat (often packaged as expat or libexpat1)" ;;
    libdbus-1.so*) echo "the D-Bus library (often packaged as dbus, dbus-libs or libdbus-1-3)" ;;
    libglib-2.0.so*|libgobject-2.0.so*|libgio-2.0.so*|libgthread-2.0.so*|libgmodule-2.0.so*)
      echo "GLib (often packaged as glib2 or libglib2.0-0)" ;;
    libnss3.so*|libnssutil3.so*|libsmime3.so*) echo "NSS (often packaged as nss or libnss3)" ;;
    libnspr4.so*|libplc4.so*|libplds4.so*) echo "NSPR (often packaged as nspr or libnspr4)" ;;
    libasound.so*) echo "the ALSA sound library (often packaged as alsa-lib or libasound2)" ;;
    libudev.so*) echo "libudev, which Qt WebEngine uses to find input devices (often packaged as systemd-libs, libudev1 or eudev)" ;;
    libxcb-cursor.so*) echo "the XCB cursor library Qt 6.5 and later need (often packaged as xcb-util-cursor or libxcb-cursor0)" ;;
    libxcb*.so*) echo "the XCB libraries (often packaged as libxcb, or libxcb1 and the matching libxcb-* packages)" ;;
    libxkbcommon*.so*|libxkbfile.so*) echo "the X keyboard libraries (often packaged as libxkbcommon, libxkbcommon-x11 or libxkbfile)" ;;
    libX*.so*) echo "the X11 client libraries (often packaged as libx11, libxext, libxrandr, libxcomposite and similar)" ;;
    libwayland-*.so*) echo "the Wayland client libraries (often packaged as wayland or libwayland-client0)" ;;
    *) echo "install the package that provides it" ;;
  esac
}

ATLAS_LIBRARY_PATH="$ATLAS_INTERNAL${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
ATLAS_QXCB=$(find "$ATLAS_PORTABLE_DIR/CartoVox" -path '*/platforms/libqxcb.so' -print -quit)
ATLAS_WEBENGINE=$(find "$ATLAS_PORTABLE_DIR/CartoVox" -path '*/libexec/QtWebEngineProcess' -print -quit)
ATLAS_STRUCTURE=""
[ -n "$ATLAS_QXCB" ] || ATLAS_STRUCTURE="Qt XCB platform plugin was not found in the bundle"
[ -n "$ATLAS_WEBENGINE" ] || ATLAS_STRUCTURE="${ATLAS_STRUCTURE:+$ATLAS_STRUCTURE
}Qt WebEngine process was not found in the bundle"
if [ -n "$ATLAS_STRUCTURE" ]; then
  echo "ERROR: The bundle is incomplete:" >&2
  printf '%s\n' "$ATLAS_STRUCTURE" >&2
  echo "Download the archive again and extract all of it." >&2
  exit 1
fi

# ldd follows every dependency of the executable, the X11 platform plugin
# and the web engine (which together reach Qt, Chromium and everything they
# link), resolving the bundle first exactly as the launcher does.
ATLAS_LDD=""
for ATLAS_OBJECT in "$ATLAS_BINARY" "$ATLAS_QXCB" "$ATLAS_WEBENGINE"; do
  ATLAS_LDD="$ATLAS_LDD
$(LD_LIBRARY_PATH="$ATLAS_LIBRARY_PATH" ldd "$ATLAS_OBJECT" 2>&1 || true)"
done
ATLAS_MISSING=$(printf '%s\n' "$ATLAS_LDD" | sed -n 's/^[[:space:]]*\([^[:space:]]*\) => not found.*$/\1/p' | sort -u)
ATLAS_TOO_OLD=$(printf '%s\n' "$ATLAS_LDD" | sed -n 's/^.*[: ]\(\/[^ :]*\): version .\([A-Za-z0-9_.]*\). not found.*$/\1 \2/p' | sort -u)

if [ -n "$ATLAS_MISSING$ATLAS_TOO_OLD" ]; then
  if [ -n "$ATLAS_MISSING" ]; then
    echo "ERROR: CartoVox needs these libraries from your system, and they are missing:" >&2
    for ATLAS_SONAME in $ATLAS_MISSING; do
      echo "  $ATLAS_SONAME: $(atlas_hint "$ATLAS_SONAME")" >&2
    done
  fi
  if [ -n "$ATLAS_TOO_OLD" ]; then
    echo "ERROR: These system libraries are older than CartoVox needs:" >&2
    printf '%s\n' "$ATLAS_TOO_OLD" | while read -r ATLAS_PATH ATLAS_VERSION; do
      ATLAS_SONAME=$(basename "$ATLAS_PATH")
      echo "  $ATLAS_PATH lacks $ATLAS_VERSION: update $(atlas_hint "$ATLAS_SONAME")" >&2
    done
  fi
  echo "Install them with your distribution's package manager, then run this check again." >&2
  echo "Do not copy individual .so files into CartoVox: it uses your system's copies so" >&2
  echo "they match your graphics driver and font configuration." >&2
  exit 1
fi

# Say where the libraries that have to match this system came from, so a
# support conversation can start from it.
for ATLAS_SONAME in libEGL.so.1 libgbm.so.1 libfontconfig.so.1 libstdc++.so.6 libX11.so.6; do
  ATLAS_FOUND=$(printf '%s\n' "$ATLAS_LDD" | sed -n "s/^[[:space:]]*$ATLAS_SONAME => \\([^ ]*\\).*$/\\1/p" | head -n 1)
  echo "System $ATLAS_SONAME: ${ATLAS_FOUND:-not linked}"
done

echo "OK: the embedded Python runtime, executable, Qt XCB plugin, Qt WebEngine process and the system's graphics, font and C++ runtime libraries passed validation."
