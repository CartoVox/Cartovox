CartoVox @VERSION@ - portable Linux x86-64 build
=====================================================

This archive is for non-Debian x86-64 Linux systems: Fedora 35 or newer,
RHEL, Rocky Linux or AlmaLinux 9 or newer, Arch, openSUSE Tumbleweed and other
current distributions. It is built against a glibc @GLIBC_BASELINE@
compatibility baseline, so it does not run on RHEL 8 and its relatives,
Slackware 15.0, Debian 11 or Ubuntu 20.04. Do not replace your system glibc
and do not add a private glibc just for CartoVox.

Run it
------

1. Extract the entire archive to a directory you control. It may live under
   your home directory or /opt; root access is not required when using a home
   directory.
2. In a terminal, enter the extracted directory.
3. Run ./check-runtime.sh to identify any missing graphics libraries.
4. Run ./run-cartovox to start CartoVox.

The bundle is relocatable. Keep the CartoVox directory beside the two
shell scripts and do not run the inner executable by itself.

System requirements
-------------------

- 64-bit x86 Linux with glibc @GLIBC_BASELINE@ or newer
- X11/XCB, libxkbcommon, fontconfig, FreeType, D-Bus, GLib, OpenGL/EGL with
  Mesa's GBM (or your GPU driver's equivalent), the GCC C++ runtime (GCC 11 or
  newer), and the usual desktop graphics libraries
- Enough free memory and disk space for the selected world resolution

CartoVox uses your system's own graphics, font, C++ runtime and desktop
libraries rather than carrying copies of them, so that they always match your
graphics driver and font configuration.

Package names differ between distributions. If the runtime check reports a
missing library, install your distribution's package that provides it rather
than downloading individual .so files from the web.

What it changes
---------------

Running the portable bundle does not install a system package and does not
write into /usr. CartoVox stores its generated worlds, settings, Delta access code,
logs, and update downloads in ~/.local/share/cartovox unless you explicitly
override the application data directory.

The app is an unsigned invited-test build. Obtain installers and access codes
only from the official CartoVox community and verify the release checksum.
