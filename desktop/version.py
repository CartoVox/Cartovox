"""Version metadata shared by the launcher and platform installers."""

APP_VERSION = "0.8.2"
APP_DISPLAY_NAME = "Atlas Studio"
APP_BUNDLE_ID = "io.github.harsit14.atlas-studio"

# The licence a tester accepts before the app will start.  Bump this whenever
# EULA.md changes in a way that materially affects the user: the first-run gate
# re-prompts when the stored acceptance does not match, and the settings
# surface reports which version is in force.  Keep it in step with the
# "Version" and "Effective" lines at the top of EULA.md.
EULA_VERSION = "1.0"
EULA_EFFECTIVE_DATE = "11 September 2026"
