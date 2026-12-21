Test suite boundaries
=====================

Keep numerical seed matrices and edited-world interruption/recovery checks.
Case count alone is not a reason to remove coverage. Use --durations or the
per-case JUnit receipts (pytest --junitxml) to find costs.

Browser journeys opt in with ATLAS_E2E=1. Their viewport fixture covers
desktop, laptop and compact layouts. A layout-independent real simulation
can declare @pytest.mark.viewports('desktop', reason='...'); exclusions happen
before browser or library setup. Keep interaction/layout checks at every
supported size. Unknown layout names fail collection instead of hiding tests.

Every journey starts with the same complete disposable-library baseline,
including collection, drafts and other sidecars. Shared HTTP handlers drain
before cleanup; an unfinished generation fails the boundary. Never use a real
library as test data. Shared helpers live in node_helpers.py and e2e/*_helpers.py,
not in another test module. Keep assertions in the suite that owns the behavior.

The candidate suites share a deterministic coarse search and variation packet
(e2e/candidate_helpers.py) for every-layout checks; test_candidate_choice_flow
also retains the real search/variation/Quick-build path, at desktop only.
Seed/tier consistency and archive recovery have their own real pipeline tests.

Large-data verification is explicit, so routine changes do not allocate GiB:

  ATLAS_E2E=1 CARTOVOX_LARGE_REBUILD_TEST=1 python3 -m pytest -q \
    tests/test_rebuild_capacity.py tests/e2e/test_large_rebuild_flow.py

Run it when changing rebuild capacity, uploads or preservation transport. It
exports and imports a real >256 MiB bundle through the UI, regenerates it,
compares edited lore, map bytes and saved ground, and records combined pytest
and Chromium RSS. CARTOVOX_LARGE_REBUILD_RSS_MB sets the permitted RSS growth
(default 7168 MiB, over a measured 5.2-5.9 GiB). The combined count is
conservative because shared pages can be counted in several Chromium
processes. Capacity journeys keep failure collectors, screenshots and memory
receipts; giant request-body tracing is disabled to avoid duplicating uploads
in the measurement.

Visual baselines (tests/e2e/test_visual_baselines.py) are not in the
repository: Chromium's pixels differ between machines. The first run on a
machine records them under tests/e2e/baselines/<platform>/ and skips; later
runs compare against them. Re-record deliberately with
ATLAS_UPDATE_BASELINES=1 python3 -m pytest tests/e2e/test_visual_baselines.py
