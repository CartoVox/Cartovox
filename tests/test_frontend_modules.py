"""Phase 5 frontend module-loading and shared-formatting contract."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_formatting(script):
    module = (WEB / "formatting.js").as_posix()
    source = textwrap.dedent(f"""
        const formatting = require({json.dumps(module)});
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shared_formatters_preserve_missing_numeric_and_time_copy():
    result = _run_formatting("""
        process.stdout.write(JSON.stringify({
          escaped: formatting.escapeHtml(`<a title="x">Tom & 'June'</a>`),
          missing: formatting.value(null, '%'),
          zero: formatting.value(0, '%'),
          rounded: formatting.rounded(12.04, 1, ' km'),
          seconds: formatting.duration(59.6),
          minutes: formatting.duration(125),
          hours: formatting.duration(7320),
          bytes: [999, 1000, 1_000_000_000].map(formatting.bytes),
          invalidFixed: formatting.fixed(NaN, 2, '°'),
          fixed: formatting.fixed(2, 2, '°'),
        }));
    """)
    assert result == {
        "escaped": "&lt;a title=&quot;x&quot;&gt;Tom &amp; &#039;June&#039;&lt;/a&gt;",
        "missing": "—",
        "zero": "0%",
        "rounded": "12 km",
        "seconds": "1m 00s",
        "minutes": "2m 05s",
        "hours": "2h 02m",
        "bytes": ["999 B", "1 KB", "1.0 GB"],
        "invalidFixed": "—",
        "fixed": "2.00°",
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shared_date_formatters_keep_unknown_and_retention_language():
    result = _run_formatting("""
        process.stdout.write(JSON.stringify({
          unknown: formatting.dateStamp(0, 'en-US'),
          stamped: formatting.dateStamp(946728000, 'en-US'),
          unknownExpiry: formatting.expiry({}, 'en-US'),
          today: formatting.expiry({expires_in_days: 0}, 'en-US'),
          tomorrow: formatting.expiry({expires_in_days: 1}, 'en-US'),
          later: formatting.expiry({
            expires_in_days: 3, expires_at: 946728000,
          }, 'en-US'),
        }));
    """)
    assert result == {
        "unknown": "Unknown date",
        "stamped": "Jan 1, 2000",
        "unknownExpiry": "expiry unknown",
        "today": "expires today",
        "tomorrow": "expires tomorrow",
        "later": "expires in 3 days · 1/1/2000",
    }


def test_classic_script_order_and_commonjs_contract_are_documented():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    architecture = (WEB / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert index.index('src="units.js"') < index.index('src="formatting.js"')
    assert index.index('src="formatting.js"') < index.index('src="interaction-state.js"')
    assert index.index('src="formatting.js"') < index.index('src="app.js"')
    for promise in ("classic `<script src>`", "CommonJS", "no runtime bundler",
                    "`init(context)`", "`dispose()`"):
        assert promise in architecture


def test_existing_controller_names_are_compatibility_shims():
    app = (WEB / "app.js").read_text(encoding="utf-8")
    interaction = (WEB / "interaction-state.js").read_text(encoding="utf-8")
    library = (WEB / "library.js").read_text(encoding="utf-8")
    campaign = (WEB / "campaign.js").read_text(encoding="utf-8")
    for call in (
        "Formatting.escapeHtml(value)",
        "Formatting.value(v, suffix)",
        "Formatting.rounded(v, digits, suffix)",
        "Formatting.duration(seconds)",
    ):
        assert call in app
    assert "fixed: Formatting.fixed" in app
    assert "geologicHistoryDomain.formatOrbitMetric(" in app
    assert "dateStamp: value => Formatting.dateStamp(value)" in app
    assert "return dateStamp(seconds)" in campaign
    for call in ("formatting.bytes(bytes)", "formatting.expiry(entry)"):
        assert call in library
    assert "formatting?.escapeHtml(value)" in interaction
