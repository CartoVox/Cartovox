#!/usr/bin/env bash
#
# Re-resolve every package a CartoVox release installs, for macOS, Windows and
# Linux at once, into desktop/build/lock-py314.txt.
#
# desktop/build/constraints-py314.txt names the reviewed direct inputs
# (numpy, Pillow, matplotlib, pywebview, PySide6 ...). Everything those pull
# in -- pyobjc on macOS, pythonnet and pywinrt on Windows, Qt on Linux,
# contourpy, fonttools and the rest -- used to float to whatever was newest on
# the day of each build, so two build machines could package different
# libraries from one tag. The lock pins them all, and build.py refuses to
# freeze when the installed environment differs from it.
#
# To update a dependency: change its pin in constraints-py314.txt (or the
# range in requirements.txt), run this script, and review the diff.
#
# uv keeps every version already in the lock that still satisfies the inputs;
# pass --upgrade to move unpinned transitive packages to their newest too.
#
# Needs uv (https://docs.astral.sh/uv/); nothing is installed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Resolve reviewed inputs, not the hash-enforced installation entrypoint.
uv pip compile desktop/build/requirements.in \
  --universal \
  --python-version 3.14 \
  --generate-hashes \
  --no-annotate \
  --custom-compile-command "scripts/lock_release_dependencies.sh" \
  --output-file desktop/build/lock-py314.txt \
  "$@"

# pip's hash mode is all-or-nothing. Source/test installs use this version-only
# companion as a constraint; release installs always consume the hashed lock.
{ printf '# Version-only source/test constraints; generated from lock-py314.txt.\n';
  awk '/^[[:alnum:]]/ { sub(/[[:space:]]+\\$/, ""); print }' desktop/build/lock-py314.txt;
} > desktop/build/versions-py314.txt
