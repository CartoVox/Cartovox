#!/usr/bin/env bash
#
# Re-resolve every package a CartoVox release installs, for macOS, Windows and
# Linux at once, into desktop/build/lock-py312.txt.
#
# desktop/build/constraints-py312.txt names the reviewed direct inputs
# (numpy, Pillow, matplotlib, pywebview, PySide6 ...). Everything those pull
# in -- pyobjc on macOS, pythonnet and pywinrt on Windows, Qt on Linux,
# contourpy, fonttools and the rest -- used to float to whatever was newest on
# the day of each build, so two build machines could package different
# libraries from one tag. The lock pins them all, and build.py refuses to
# freeze when the installed environment differs from it.
#
# To update a dependency: change its pin in constraints-py312.txt (or the
# range in requirements.txt), run this script, and review the diff.
#
# Needs uv (https://docs.astral.sh/uv/); nothing is installed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Resolve without the existing lock as a constraint, or nothing could move.
INPUT=desktop/build/.lock-input.txt
trap 'rm -f "$INPUT"' EXIT
grep -v '^-c lock-py312.txt' desktop/build/requirements.txt > "$INPUT"

uv pip compile "$INPUT" \
  --universal \
  --python-version 3.12 \
  --no-annotate \
  --custom-compile-command "scripts/lock_release_dependencies.sh" \
  --output-file desktop/build/lock-py312.txt
