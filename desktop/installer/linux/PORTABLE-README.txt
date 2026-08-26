Atlas Studio @VERSION@ - portable Linux x86-64 build
=====================================================

This archive is for Slackware 15.0 and other non-Debian x86-64 Linux systems.
It is built against a glibc @GLIBC_BASELINE@ compatibility baseline. Do not
replace your system glibc and do not add a private glibc just for Atlas Studio.

Run it
------

1. Extract the entire archive to a directory you control. It may live under
   your home directory or /opt; root access is not required when using a home
   directory.
2. In a terminal, enter the extracted directory.
3. Run ./check-runtime.sh to identify any missing graphics libraries.
4. Run ./atlas-studio to start Atlas Studio.

The bundle is relocatable. Keep the Atlas Studio directory beside the two
shell scripts and do not run the inner executable by itself.

System requirements
-------------------

- 64-bit x86 Linux with glibc @GLIBC_BASELINE@ or newer
- X11/XCB, libxkbcommon, fontconfig, FreeType, D-Bus, OpenGL/EGL, and the usual
  desktop graphics libraries
- Enough free memory and disk space for the selected world resolution

Slackware package names do not match Debian dependency names exactly. If the
runtime check reports a missing library, install the corresponding official
Slackware package rather than downloading individual .so files from the web.

What it changes
---------------

Running the portable bundle does not install a system package and does not
write into /usr. Atlas Studio stores its generated worlds, settings, beta key,
logs, and update downloads in ~/.local/share/atlas-studio unless you explicitly
override the application data directory.

The app is an unsigned invited-test build. Obtain installers and access keys
only from the official Atlas Studio community and verify the release checksum.
