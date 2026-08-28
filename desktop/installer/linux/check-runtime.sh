#!/bin/sh
set -eu

ATLAS_PORTABLE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ATLAS_BINARY="$ATLAS_PORTABLE_DIR/Atlas Studio/Atlas Studio"
ATLAS_INTERNAL="$ATLAS_PORTABLE_DIR/Atlas Studio/_internal"

echo "Atlas Studio portable Linux runtime check"
if command -v getconf >/dev/null 2>&1; then
  echo "System: $(getconf GNU_LIBC_VERSION 2>/dev/null || echo 'glibc version unknown')"
fi
echo "Executable: $ATLAS_BINARY"

if [ ! -x "$ATLAS_BINARY" ]; then
  echo "ERROR: Atlas Studio executable is missing or not executable." >&2
  exit 1
fi
if ! command -v ldd >/dev/null 2>&1; then
  echo "ERROR: ldd is required to inspect runtime libraries." >&2
  exit 1
fi

ATLAS_PYTHON=$(find "$ATLAS_INTERNAL" -maxdepth 1 -name 'libpython*.so*' -print 2>/dev/null | sort || true)
ATLAS_PYTHON_312=$(find "$ATLAS_INTERNAL" -maxdepth 1 -name 'libpython3.12.so*' -print -quit 2>/dev/null || true)
ATLAS_OTHER_PYTHON=$(printf '%s\n' "$ATLAS_PYTHON" | sed '/\/libpython3\.12\.so/d; /^$/d')
if [ -z "$ATLAS_PYTHON_312" ] || [ -n "$ATLAS_OTHER_PYTHON" ]; then
  echo "ERROR: This bundle does not contain the supported CPython 3.12 runtime." >&2
  echo "Found: ${ATLAS_PYTHON:-no embedded libpython}" >&2
  echo "Download a corrected Atlas Studio release; reinstalling this archive will not repair it." >&2
  exit 1
fi
echo "Embedded Python: $(basename "$ATLAS_PYTHON_312")"

ATLAS_LIBRARY_PATH="$ATLAS_INTERNAL${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
ATLAS_MISSING=$(LD_LIBRARY_PATH="$ATLAS_LIBRARY_PATH" ldd "$ATLAS_BINARY" 2>/dev/null | sed -n '/not found/p' || true)
ATLAS_QXCB=$(find "$ATLAS_PORTABLE_DIR/Atlas Studio" -path '*/platforms/libqxcb.so' -print -quit)
if [ -n "$ATLAS_QXCB" ]; then
  ATLAS_QXCB_MISSING=$(LD_LIBRARY_PATH="$ATLAS_LIBRARY_PATH" ldd "$ATLAS_QXCB" 2>/dev/null | sed -n '/not found/p' || true)
else
  ATLAS_QXCB_MISSING="Qt XCB platform plugin was not found in the bundle"
fi
ATLAS_WEBENGINE=$(find "$ATLAS_PORTABLE_DIR/Atlas Studio" -path '*/libexec/QtWebEngineProcess' -print -quit)
if [ -n "$ATLAS_WEBENGINE" ]; then
  ATLAS_WEBENGINE_MISSING=$(LD_LIBRARY_PATH="$ATLAS_LIBRARY_PATH" ldd "$ATLAS_WEBENGINE" 2>/dev/null | sed -n '/not found/p' || true)
else
  ATLAS_WEBENGINE_MISSING="Qt WebEngine process was not found in the bundle"
fi

if [ -n "$ATLAS_MISSING$ATLAS_QXCB_MISSING$ATLAS_WEBENGINE_MISSING" ]; then
  echo "ERROR: Runtime libraries are missing:" >&2
  [ -z "$ATLAS_MISSING" ] || printf '%s\n' "$ATLAS_MISSING" >&2
  [ -z "$ATLAS_QXCB_MISSING" ] || printf '%s\n' "$ATLAS_QXCB_MISSING" >&2
  [ -z "$ATLAS_WEBENGINE_MISSING" ] || printf '%s\n' "$ATLAS_WEBENGINE_MISSING" >&2
  exit 1
fi

echo "OK: the embedded Python runtime, executable, Qt XCB plugin, and Qt WebEngine process passed validation."
