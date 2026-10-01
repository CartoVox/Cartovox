"""The release gate does not pass by skipping the browser modules.

About four hundred and forty tests run a ``web/`` module under node and are
marked to skip when node is not on PATH, which is right on a machine that
only wants the Python half. Inside the gate the same skip would turn a
missing node into a green run that never looked at the browser code. So when
``ATLAS_REQUIRE_NODE`` is set (``scripts/run_local_ci.py`` and
``scripts/run_professionalization_gate.py`` set it), a missing node stops the
run before it starts, and any test that still skips for want of node is
reported as a failure.

``tests/conftest.py`` installs the two hooks below.
"""
from __future__ import annotations

import os
import re
import shutil

import pytest

REQUIRE_NODE = "ATLAS_REQUIRE_NODE"

#: Every node skip in the suite names node in its reason ("node is required",
#: "Node required", "node is not installed", ...).
_NODE_REASON = re.compile(r"\bnode\b", re.IGNORECASE)


def node_required(environ=None) -> bool:
    value = (os.environ if environ is None else environ).get(REQUIRE_NODE, "")
    return value.strip() not in ("", "0", "false", "no")


def missing_node_message() -> str:
    return (f"{REQUIRE_NODE} is set but node is not on PATH, so every test of a web/ "
            "module would skip and the run would pass without them. Install Node.js "
            f"(or put it on PATH) and run again; unset {REQUIRE_NODE} to skip them on purpose.")


def skip_reason(report) -> str:
    longrepr = report.longrepr
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        return str(longrepr[2])
    return str(longrepr or "")


def is_node_skip(reason: str) -> bool:
    return bool(_NODE_REASON.search(reason))


def pytest_configure(config):
    if node_required() and shutil.which("node") is None:
        raise pytest.UsageError(missing_node_message())


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.skipped and node_required() and not hasattr(report, "wasxfail"):
        reason = skip_reason(report)
        if is_node_skip(reason):
            report.outcome = "failed"
            report.longrepr = (f"{reason}\n{REQUIRE_NODE} is set: a test that skips for want of "
                               "node is a failure here, not a pass.")
