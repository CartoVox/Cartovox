#!/usr/bin/env bash
#
# Package and verify the Debian package on this machine.
#
# This is the Linux third of the hosted `Build desktop installers` workflow,
# moved to the desk -- with one deliberate difference from how that workflow
# did it.
#
# The hosted job froze the application on an `ubuntu-22.04` runner and wrapped
# that freeze in a `.deb`, which ties the package to the runner's glibc. This
# script wraps the freeze `build_linux_portable.sh` has already made on
# manylinux instead, whose baseline is glibc 2.28 -- older than any Ubuntu the
# package will meet. The result installs everywhere the hosted one did and on
# a good deal more besides, and it does not pay for a second emulated freeze.
# It is also what 0.8.3 actually shipped.
#
# So run the portable build first. This script refuses to invent a freeze it
# cannot find, rather than quietly packaging a stale one.
#
# The container is still pinned to 22.04. Nothing of it ends up inside the
# package, but the verification installs and starts the application, and it
# should do that on the oldest system the package claims to support.
#
# On Apple Silicon this runs through linux/amd64 emulation.
#
# Usage:
#   scripts/build_linux_deb.sh [--tag vX.Y.Z]

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

UBUNTU="ubuntu:22.04"
RELEASE_TAG=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag) RELEASE_TAG="$2"; shift 2 ;;
    -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker Desktop and try again." >&2
  exit 1
fi

FROZEN="desktop/dist/app/CartoVox/CartoVox"
if [[ ! -x "$FROZEN" ]]; then
  echo "No Linux freeze at $FROZEN." >&2
  echo "Run scripts/build_linux_portable.sh first: this packages the freeze" >&2
  echo "it makes, and will not silently package something older." >&2
  exit 1
fi

if [[ -n "$RELEASE_TAG" ]]; then
  echo "==> Validating release target $RELEASE_TAG"
  python3 desktop/build/build.py --check-release-tag "$RELEASE_TAG"
fi

echo "==> Packaging and verifying the Debian package on Ubuntu 22.04"
docker run --rm --platform linux/amd64 \
  --env HOME=/tmp/atlas-home \
  --env ATLAS_HOST_UID="$(id -u)" \
  --env ATLAS_HOST_GID="$(id -g)" \
  --env DEBIAN_FRONTEND=noninteractive \
  --volume "$ROOT:/workspace" \
  --workdir /workspace \
  "$UBUNTU" \
  /bin/bash -lc '
    set -euo pipefail
    # The container writes into the mounted tree as root; hand the build
    # directories back before leaving or the next run on the host cannot
    # clean up after this one.
    restore_owner() {
      chown -R "$ATLAS_HOST_UID:$ATLAS_HOST_GID" \
        desktop/.build desktop/dist 2>/dev/null || true
    }
    trap restore_owner EXIT

    apt-get update -qq
    apt-get install -y -qq --no-install-recommends \
      ca-certificates gnupg software-properties-common >/dev/null
    add-apt-repository -y ppa:deadsnakes/ppa >/dev/null
    apt-get update -qq

    # python3.12 is the runtime releases are frozen against, and the scripts
    # here are written for it; 22.04 ships 3.10. dpkg-dev carries dpkg-deb,
    # which build.py refuses to run without, and binutils carries readelf.
    #
    # The library list is the one the portable bundle is verified against,
    # not the shorter one the hosted job installed. That job ran on a GitHub
    # runner with hundreds of libraries already on it, so its list named only
    # what the image happened to lack; a bare container has nothing. Qt
    # WebEngine is Chromium, and without libnss3, libgbm1 and the rest of
    # these PySide6 will not import at all -- pywebview then reports that no
    # GUI toolkit is installed, which is true and deeply misleading.
    apt-get install -y -qq --no-install-recommends \
      python3.12 python3.12-venv dpkg-dev binutils desktop-file-utils \
      libasound2 libatomic1 libdbus-1-3 libegl1 libfontconfig1 libfreetype6 \
      libgbm1 libgl1 libgl1-mesa-dri libglib2.0-0 libice6 libnspr4 libnss3 \
      libpulse0 libsm6 libx11-xcb1 libxcb-cursor0 libxcb-glx0 libxcb-icccm4 \
      libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render0 \
      libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 \
      libxcb-util1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 \
      libxcomposite1 libxdamage1 libxi6 libxkbcommon-x11-0 libxkbfile1 \
      libxrandr2 libxrender1 libxshmfence1 libxtst6 libwayland-server0 \
      xauth xvfb >/dev/null

    python3.12 -c "import sys; assert sys.version_info[:2] == (3, 12), sys.version"

    # The verification drives the application from outside it, but the world
    # it opens has to be written first, and writing one needs the same
    # numerical stack the application ships. PyInstaller is deliberately not
    # installed: nothing here freezes anything.
    VENV=/tmp/atlas-deb-venv
    python3.12 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --disable-pip-version-check --quiet \
      --upgrade pip
    "$VENV/bin/python" -m pip install --disable-pip-version-check --quiet \
      packaging -r requirements.txt

    # Qt WebEngine is Chromium, and Chromium refuses to start as root unless
    # its sandbox is disabled -- which would verify a configuration no user
    # runs. The hosted runner was never root; a container is. So the work
    # happens as a user, and that user carries the same id as the host so it can
    # write the package into the mounted tree.
    #
    # Nothing here needs root anyway: `dpkg-deb --root-owner-group` sets the
    # ownership metadata in the package without owning anything, and the
    # package is verified by extracting it, not by installing it.
    if ! getent passwd "$ATLAS_HOST_UID" >/dev/null; then
      useradd --no-create-home --uid "$ATLAS_HOST_UID" atlas
    fi
    ATLAS_USER="$(getent passwd "$ATLAS_HOST_UID" | cut -d: -f1)"
    install -d -o "$ATLAS_HOST_UID" /tmp/atlas-home
    chown -R "$ATLAS_HOST_UID" "$VENV"

    # --skip-freeze reuses the manylinux freeze; --installer then packages it
    # and verifies the package it just made: metadata, the pinned CPython, the
    # menu entry, Qt XCB resolving its libraries, the packaged smoke against
    # the installed tree, and the world library surviving.
    runuser -u "$ATLAS_USER" -- env HOME=/tmp/atlas-home \
      xvfb-run -a "$VENV/bin/python" desktop/build/build.py \
      --installer --skip-freeze
  '

# By name, not by glob: a machine that has cut releases before holds all of
# them in this directory, and the point is to show the one just built.
#
# The architecture is the container's, not this machine's. Asking the host
# for it on an Apple Silicon Mac answers arm64 and names a file that does
# not exist, because the container above is pinned to linux/amd64.
DEB_NAME="$(python3 -c \
  'from desktop.version import APP_VERSION
print(f"CartoVox-{APP_VERSION}-Linux-x64.deb")')"

echo
echo "==> Debian package ready:"
ls -la "desktop/dist/installers/$DEB_NAME"
