#!/usr/bin/env bash
#
# Build the Linux compatibility bundle and optional Linux installers.
#
# This is the hosted `Build portable Linux compatibility bundle` workflow,
# moved to the desk it was always really running from. The Ubuntu runner
# was never what made the bundle: the freeze happens inside a pinned
# manylinux container so the result is tied to glibc 2.34 rather than to
# whatever the host happened to be, and a container runs here as readily as
# it ran there. The runner contributed one thing the host must now supply --
# a Linux userland to unpack the archive and start the application in -- and
# stage two below supplies it with a second container.
#
# On Apple Silicon both stages run through linux/amd64 emulation. It works,
# and it is slow: stage one compiles CPython from source, and emulated
# compilation is the slowest thing here by a wide margin. The runner passed
# `make -j2` because it had two cores; this machine has many more, so the
# job count is taken from the machine instead of frozen at the runner's.
#
# Usage:
#   scripts/build_linux_portable.sh [--appimage] [--deb] [--skip-verify] [--jobs N] [--tag vX.Y.Z]
#   Pass --appimage --deb to package all three formats from one freeze.
#   --skip-verify skips the portable and AppImage checks. Debian still verifies.
#
# Publishing is deliberately not here. The workflow's publish step pushed to
# GitHub Releases and to the beta portal repository; where releases live is
# a distribution decision, not a build one, and it is made elsewhere.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# manylinux_2_34 2026.10.10-1: AlmaLinux 9 with its security updates to that
# date. PySide6 6.10 and later publish only manylinux_2_34 wheels, so glibc
# 2.34 (Ubuntu 22.04, Debian 12, Fedora 35, RHEL 9) is the Linux floor.
MANYLINUX="quay.io/pypa/manylinux_2_34_x86_64@sha256:3cb61cd981757b4ed54bc658f8bd0f4e829af49372cf8cf6c237268dacf168d0"
UBUNTU="ubuntu:24.04"
PYTHON_VERSION=3.14.8
PYTHON_SHA256=a65b20a728f169f4e66ae143f40b1bd3d33c38d770251663f627c9767b79b210

APPIMAGE=0
DEB=0
SKIP_VERIFY=0
RELEASE_TAG=""
JOBS="$(sysctl -n hw.ncpu 2>/dev/null || nproc 2>/dev/null || echo 2)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --appimage) APPIMAGE=1; shift ;;
    --deb) DEB=1; shift ;;
    --skip-verify) SKIP_VERIFY=1; shift ;;
    --jobs) JOBS="$2"; shift 2 ;;
    --tag) RELEASE_TAG="$2"; shift 2 ;;
    -h|--help) sed -n '2,27p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ "$APPIMAGE" == 1 ]]; then
  case "$(uname -m)" in
    arm64|aarch64)
      if [[ -z "${CARTOVOX_APPIMAGE_EMULATOR:-}" ]]; then
        echo "Set CARTOVOX_APPIMAGE_EMULATOR to the absolute path of an executable Linux arm64 qemu-x86_64-static before building the AppImage. See docs/reference/installing.md." >&2
        exit 2
      fi
      ;;
  esac
  if [[ -n "${CARTOVOX_APPIMAGE_EMULATOR:-}" ]] &&
     [[ ! -f "$CARTOVOX_APPIMAGE_EMULATOR" || ! -x "$CARTOVOX_APPIMAGE_EMULATOR" ]]; then
    echo "CARTOVOX_APPIMAGE_EMULATOR must name an executable Linux qemu-x86_64-static file." >&2
    exit 2
  fi
fi

if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker Desktop and try again." >&2
  exit 1
fi

# The archive this run is producing, by name. Old releases live in the same
# directory on a machine that has cut one before.
PORTABLE_NAME="$(python3 -c \
  'from desktop.build.release_checksums import portable_linux_name
print(portable_linux_name())')"
PORTABLE_ARCHIVE="desktop/dist/installers/$PORTABLE_NAME"
CARTOVOX_SOURCE_COMMIT="$(git rev-parse HEAD)"
CARTOVOX_SOURCE_TREE="$(git rev-parse 'HEAD^{tree}')"
if [[ -n "$(git status --porcelain --untracked-files=all)" ]]; then
  CARTOVOX_SOURCE_DIRTY=true
else
  CARTOVOX_SOURCE_DIRTY=false
fi

if [[ -n "$RELEASE_TAG" ]]; then
  echo "==> Validating release target $RELEASE_TAG"
  python3 desktop/build/build.py --check-release-tag "$RELEASE_TAG"
fi

# Only this optional format needs the pinned packaging tools.
APPIMAGE_ARGS=()
if [[ "$APPIMAGE" == 1 ]]; then
  : "${CARTOVOX_APPIMAGETOOL:?See docs/reference/installing.md for the pinned packaging tool}"
  : "${CARTOVOX_APPIMAGE_RUNTIME:?Set this to the pinned type-2 runtime file}"
  APPIMAGE_ARGS+=(--volume "$CARTOVOX_APPIMAGETOOL:/tools/appimagetool:ro"
    --volume "$CARTOVOX_APPIMAGE_RUNTIME:/tools/runtime:ro"
    --env CARTOVOX_APPIMAGETOOL=/tools/appimagetool --env CARTOVOX_APPIMAGE_RUNTIME=/tools/runtime)
  if [[ -n "${CARTOVOX_APPIMAGE_EMULATOR:-}" ]]; then
    APPIMAGE_ARGS+=(--volume "$CARTOVOX_APPIMAGE_EMULATOR:/tools/emulator:ro" --env CARTOVOX_APPIMAGE_EMULATOR=/tools/emulator)
  fi
fi

echo "==> Stage 1/2: freezing on the manylinux glibc 2.34 baseline (make -j$JOBS)"
docker run --rm --platform linux/amd64 \
  --env HOME=/tmp/atlas-home \
  --env ATLAS_HOST_UID="$(id -u)" \
  --env ATLAS_HOST_GID="$(id -g)" \
  --env ATLAS_MAKE_JOBS="$JOBS" \
  --env ATLAS_BUILD_SOURCE_COMMIT="$CARTOVOX_SOURCE_COMMIT" \
  --env ATLAS_BUILD_SOURCE_TREE="$CARTOVOX_SOURCE_TREE" \
  --env ATLAS_BUILD_SOURCE_DIRTY="$CARTOVOX_SOURCE_DIRTY" \
  --env PYTHON_VERSION="$PYTHON_VERSION" \
  --env PYTHON_SHA256="$PYTHON_SHA256" \
  --env BUILD_APPIMAGE="$APPIMAGE" \
  ${APPIMAGE_ARGS[@]+"${APPIMAGE_ARGS[@]}"} \
  --volume "$ROOT:/workspace" \
  --workdir /workspace \
  "$MANYLINUX" \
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
    PYTHON_PREFIX=/opt/atlas-python
    # libXfixes is one of the X11 extension libraries the bundle carries
    # (desktop/build/linux_system_libraries.py). The manylinux_2_28 image had
    # it already; manylinux_2_34 does not, and without it Qt WebEngine looks
    # for the system copy that a minimal desktop may lack.
    dnf install -y \
      libffi-devel libxkbcommon-x11 openssl-devel xcb-util \
      xcb-util-cursor xcb-util-image xcb-util-keysyms \
      xcb-util-renderutil xcb-util-wm libXfixes
    cd /tmp
    curl --fail --location --silent --show-error \
      --output "Python-$PYTHON_VERSION.tgz" \
      "https://www.python.org/ftp/python/$PYTHON_VERSION/Python-$PYTHON_VERSION.tgz"
    echo "$PYTHON_SHA256  Python-$PYTHON_VERSION.tgz" | sha256sum --check --strict
    tar -xzf "Python-$PYTHON_VERSION.tgz"
    cd "Python-$PYTHON_VERSION"
    ./configure --prefix="$PYTHON_PREFIX" --enable-shared --with-ensurepip=install
    make -j"$ATLAS_MAKE_JOBS"
    make install
    export LD_LIBRARY_PATH="$PYTHON_PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    PYTHON="$PYTHON_PREFIX/bin/python3.14"
    "$PYTHON" -c "import ssl, sys, sysconfig; assert sys.version_info[:2] == (3, 14); assert sysconfig.get_config_var(\"Py_ENABLE_SHARED\") == 1"
    cd /workspace
    VENV=/workspace/desktop/.build/linux-compat-venv
    # A release build must resolve only the current pinned inputs. Reusing an
    # existing venv can leave a removed Qt binding installed, which changes
    # PyInstaller hook selection even after pip installs the current pins.
    "$PYTHON" -m venv --clear "$VENV"
    "$VENV/bin/python" -m pip install --disable-pip-version-check \
      --require-hashes -r desktop/build/requirements.txt
    "$VENV/bin/python" desktop/build/build.py
    INTERNAL="desktop/dist/app/CartoVox/_internal"
    # The Qt XCB plugin needs these and many desktops do not install them, so
    # they ship. The graphics, font and C++ runtime libraries of this host
    # must not: cartovox.spec leaves them to the system (desktop/build/
    # linux_system_libraries.py) and the next build.py run refuses a bundle
    # that carries one.
    for LIBRARY in \
      libxcb-cursor.so.0 \
      libxcb-icccm.so.4 \
      libxcb-image.so.0 \
      libxcb-keysyms.so.1 \
      libxcb-render-util.so.0 \
      libxcb-util.so.1 \
      libxkbcommon-x11.so.0; do
      cp -L "/usr/lib64/$LIBRARY" "$INTERNAL/"
    done
    "$VENV/bin/python" desktop/build/build.py --linux-portable --skip-freeze
    if [[ "$BUILD_APPIMAGE" == 1 ]]; then
      "$VENV/bin/python" desktop/build/build.py --linux-appimage --skip-freeze
    fi
    test -f "desktop/dist/app/CartoVox/_internal/libpython3.14.so.1.0"
  '

if [[ "$SKIP_VERIFY" -eq 1 ]]; then
  echo "==> Stage 2/2 skipped (--skip-verify)"
else
echo "==> Stage 2/2: verifying ABI, archive and graphical startup in a Linux userland"
# The hosted job ran this on the Ubuntu runner itself. macOS cannot execute
# the bundle it just built, so the Linux host becomes a container too. The
# library list is the runner's, unchanged -- it is what the frozen Qt
# application asks of a desktop Linux system, and dropping any of it would
# weaken the check rather than speed it up.
#
# What the container then runs is `scripts/verify_installer.py`, the same
# verification every other artifact goes through. This bundle is the only one
# whose freeze and verification cannot share a container, so it is the only
# one that has to ask for its verification by hand; what gets asked for is not
# a second, looser copy of the checks.
docker run --rm --platform linux/amd64 \
  --env ATLAS_HOST_UID="$(id -u)" \
  --env ATLAS_HOST_GID="$(id -g)" \
  --env DEBIAN_FRONTEND=noninteractive \
  --env BUILD_APPIMAGE="$APPIMAGE" \
  ${APPIMAGE_ARGS[@]+"${APPIMAGE_ARGS[@]}"} \
  --volume "$ROOT:/workspace" \
  --workdir /workspace \
  "$UBUNTU" \
  /bin/bash -lc '
    set -euo pipefail
    apt-get update -qq
    # binutils carries readelf, which the glibc ceiling check runs. A hosted
    # runner had it preinstalled and a clean container does not, so the check
    # refused to run rather than passing without looking.
    apt-get install -y -qq --no-install-recommends \
      python3 python3-venv binutils \
      libasound2t64 libdbus-1-3 libegl1 libfontconfig1 libfreetype6 \
      libgbm1 libgl1 libgl1-mesa-dri libglib2.0-0t64 libice6 libnspr4 libnss3 \
      libpulse0 libsm6 \
      libx11-xcb1 libxcb-cursor0 libxcb-glx0 libxcb-icccm4 \
      libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render0 \
      libxcb-render-util0 libxcb-shape0 libxcb-shm0 libxcb-sync1 \
      libxcb-util1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 \
      libxcomposite1 libxdamage1 libxi6 libxkbfile1 libxrandr2 \
      libxshmfence1 libxtst6 libwayland-server0 libxkbcommon-x11-0 \
      libxrender1 xauth xvfb >/dev/null

    # The verification drives the application from outside it, but the world
    # it opens has to be written first, and writing one needs the same
    # numerical stack the application ships. A bare `python3` cannot import
    # numpy, so the checks would stop before they started. The stack is the
    # release lock, every archive checked against its hash.
    VENV=/tmp/atlas-verify-venv
    python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --disable-pip-version-check --quiet \
      --require-hashes -r desktop/build/requirements.txt

    # Qt WebEngine is Chromium, and Chromium refuses to start as root unless
    # its sandbox is disabled. The hosted runner was never root, so this
    # never came up there; a container is root by default. Disabling the
    # sandbox to get past it would be verifying a configuration no user runs,
    # so the container grows a user instead.
    useradd --create-home --uid 2000 atlas
    install -d -o atlas -g atlas /tmp/atlas-home
    chown -R atlas:atlas "$VENV"

    # By name, not by glob. A runner had exactly one archive in this
    # directory; a machine that has cut releases before has all of them, and
    # the first one a glob returns is the oldest -- so this verified a
    # bundle from a previous version and reported its age as a failure.
    ARCHIVE="desktop/dist/installers/$("$VENV/bin/python" -c \
      "from desktop.build.release_checksums import portable_linux_name
print(portable_linux_name())")"
    test -f "$ARCHIVE"
    REPORT="/tmp/$(basename "$ARCHIVE").verification.json"
    # The scratch tree is disposable and lives outside the mount: the user
    # this runs as cannot write into the host-owned checkout, and the
    # verifier rightly refuses to empty a directory it did not fill.
    runuser -u atlas -- env HOME=/tmp/atlas-home \
      "$VENV/bin/python" scripts/verify_installer.py --portable "$ARCHIVE" \
      --scratch /tmp/atlas-verification --report "$REPORT"
    cp "$REPORT" "desktop/dist/installers/$(basename "$ARCHIVE").verification.json"
    if [[ "$BUILD_APPIMAGE" == 1 ]]; then
      IMAGE="desktop/dist/installers/$("$VENV/bin/python" -c "from desktop.build.release_checksums import linux_appimage_name; print(linux_appimage_name())")"
      REPORT="/tmp/$(basename "$IMAGE").verification.json"
      runuser -u atlas -- env HOME=/tmp/atlas-home "$VENV/bin/python" scripts/verify_installer.py "$IMAGE" \
        --scratch /tmp/atlas-appimage-verification --report "$REPORT"
      cp "$REPORT" "$IMAGE.verification.json"
    fi
  '

fi

echo
echo "==> Portable bundle ready:"
ls -la "$PORTABLE_ARCHIVE"

if [[ "$DEB" == 1 ]]; then
  echo "==> Packaging Debian from this run's freeze"
  DEB_ARGS=()
  if [[ -n "$RELEASE_TAG" ]]; then
    DEB_ARGS+=(--tag "$RELEASE_TAG")
  fi
  "$ROOT/scripts/build_linux_deb.sh" ${DEB_ARGS[@]+"${DEB_ARGS[@]}"}
fi
