#!/bin/sh
set -eu

ATLAS_PORTABLE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ATLAS_BINARY="$ATLAS_PORTABLE_DIR/Atlas Studio/Atlas Studio"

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

ATLAS_MISSING=$(ldd "$ATLAS_BINARY" 2>/dev/null | sed -n '/not found/p' || true)
ATLAS_QXCB=$(find "$ATLAS_PORTABLE_DIR/Atlas Studio" -path '*/platforms/libqxcb.so' -print -quit)
if [ -n "$ATLAS_QXCB" ]; then
  ATLAS_QXCB_MISSING=$(ldd "$ATLAS_QXCB" 2>/dev/null | sed -n '/not found/p' || true)
else
  ATLAS_QXCB_MISSING="Qt XCB platform plugin was not found in the bundle"
fi

if [ -n "$ATLAS_MISSING$ATLAS_QXCB_MISSING" ]; then
  echo "ERROR: Runtime libraries are missing:" >&2
  [ -z "$ATLAS_MISSING" ] || printf '%s\n' "$ATLAS_MISSING" >&2
  [ -z "$ATLAS_QXCB_MISSING" ] || printf '%s\n' "$ATLAS_QXCB_MISSING" >&2
  exit 1
fi

echo "OK: the executable and Qt XCB plugin resolve their shared libraries."
