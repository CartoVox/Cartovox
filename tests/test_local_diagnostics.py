"""Phase 4.4 — local diagnostics are opt-in, bounded, and redacted."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script: str):
    module = (WEB / "diagnostics.js").as_posix()
    source = textwrap.dedent(f"""
        const diagnostics = require({json.dumps(module)});
        const values = new Map();
        const storage = {{
          getItem(key) {{ return values.has(key) ? values.get(key) : null; }},
          setItem(key, value) {{ values.set(key, String(value)); }},
          removeItem(key) {{ values.delete(key); }},
        }};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], cwd=ROOT, capture_output=True,
        text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_diagnostics_are_off_until_the_author_explicitly_enables_them():
    result = _run("""
      let now = Date.parse('2026-08-31T12:00:00Z');
      const controller = diagnostics.createController(storage, () => now);
      const before = controller.record('feature_use', {control: 'id:create'});
      controller.setEnabled(true);
      const after = controller.record('feature_use', {control: 'id:create'});
      console.log(JSON.stringify({before, after, summary: controller.summary(),
        enabledValue: values.get(diagnostics.ENABLED_KEY)}));
    """)
    assert result == {
        "before": False,
        "after": True,
        "summary": {
            "enabled": True,
            "count": 1,
            "max_events": 500,
            "max_bytes": 262144,
            "retention_days": 14,
            "location": (
                "Browser storage key cartovox.localDiagnostics.v1"),
        },
        "enabledValue": "true",
    }


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_event_allowlist_redacts_world_ids_paths_prose_and_query_values():
    result = _run("""
      const at = Date.parse('2026-08-31T12:00:00Z');
      const rows = [
        diagnostics.cleanEvent('api_failure', {
          method: 'POST',
          route: 'http://atlas.local/api/worlds/world_secret/file/private-lore.md?token=my-key&name=Kumogawa',
          base_url: 'http://atlas.local/', status: 503,
          stage: 'Writing Kumogawa private lore to /Users/private/world',
        }, at),
        diagnostics.cleanEvent('ui_error', {
          kind: 'error', name: 'TypeError',
          source: '/Users/private/FantasyMap/web/app.js', line: 22, column: 8,
          message: 'Kumogawa failed',
        }, at),
        diagnostics.cleanEvent('feature_use', {
          control: 'Kumogawa private button',
        }, at),
      ];
      console.log(JSON.stringify(rows));
    """)
    assert result[0]["data"] == {
        "method": "POST",
        "route": "/api/worlds/{world_id}/file/{path}",
        "status": 503,
        "stage": "civilization",
    }
    assert result[1]["data"] == {
        "kind": "error",
        "name": "typeerror",
        "source": "app.js",
        "line": 22,
        "column": 8,
    }
    assert result[2] is None
    serialized = json.dumps(result)
    for private in (
        "world_secret", "private-lore", "my-key", "Kumogawa", "/Users/private",
    ):
        assert private not in serialized


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_retention_is_bounded_by_age_count_and_serialized_size():
    result = _run("""
      const now = Date.parse('2026-08-31T12:00:00Z');
      const old = diagnostics.cleanEvent('feature_use',
        {control: 'id:old'}, now - 15 * 24 * 60 * 60 * 1000);
      const recent = [];
      for (let i = 0; i < 800; i += 1) {
        recent.push(diagnostics.cleanEvent('feature_use',
          {control: `id:control-${i}`}, now - i));
      }
      const kept = diagnostics.pruneEvents([old, ...recent], now);
      console.log(JSON.stringify({count: kept.length,
        hasOld: kept.some(row => row.data.control === 'id:old'),
        bytes: new TextEncoder().encode(JSON.stringify({events: kept})).length,
        first: kept[0].data.control,
        last: kept[kept.length - 1].data.control}));
    """)
    assert result["count"] == 500
    assert result["hasOld"] is False
    assert result["bytes"] <= 262144
    assert result["first"] == "id:control-300"
    assert result["last"] == "id:control-799"


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_existing_storage_is_pruned_and_re_sanitized_even_while_off():
    result = _run("""
      const now = Date.parse('2026-08-31T12:00:00Z');
      values.set(diagnostics.JOURNAL_KEY, JSON.stringify({events: [
        {type: 'api_failure', at: '2026-08-31T11:59:00Z', data: {
          method: 'GET', status: 500,
          route: 'http://atlas.local/api/worlds/world_secret/file/private.md?name=Kumogawa',
          base_url: 'http://atlas.local/', raw_body: 'private prose'}},
        {type: 'feature_use', at: '2026-08-01T11:59:00Z',
          data: {control: 'id:old'}},
      ]}));
      const controller = diagnostics.createController(storage, () => now);
      console.log(JSON.stringify({events: controller.events(),
        stored: JSON.parse(values.get(diagnostics.JOURNAL_KEY))}));
    """)
    assert result["events"] == result["stored"]["events"]
    assert result["events"][0]["data"] == {
        "method": "GET",
        "route": "/api/worlds/{world_id}/file/{path}",
        "status": 500,
        "stage": "unknown",
    }
    serialized = json.dumps(result)
    for private in ("world_secret", "private.md", "Kumogawa", "private prose"):
        assert private not in serialized
    assert "id:old" not in serialized


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_support_bundle_contains_only_governed_events_and_privacy_manifest():
    result = _run("""
      const now = Date.parse('2026-08-31T12:00:00Z');
      const controller = diagnostics.createController(storage, () => now);
      controller.setEnabled(true);
      controller.record('time_to_first_preview', {duration_ms: 1234.4});
      controller.record('job_status', {
        status: 'completed', stage: 'Saving world_secret manifest'});
      controller.record('made_up_event', {private: 'Kumogawa'});
      console.log(JSON.stringify(controller.supportBundle()));
    """)
    assert result["privacy"] == {
        "local_only": True,
        "automatic_upload": False,
        "world_content_included": False,
        "world_identifiers_included": False,
        "paths_included": False,
        "request_or_response_bodies_included": False,
    }
    assert [row["type"] for row in result["events"]] == [
        "time_to_first_preview", "job_status",
    ]
    assert result["events"][0]["data"]["duration_ms"] == 1234
    assert result["events"][1]["data"] == {
        "status": "completed", "stage": "save",
    }
    assert "world_secret" not in json.dumps(result)


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_delete_clears_events_without_silently_disabling_the_opt_in():
    result = _run("""
      const controller = diagnostics.createController(storage);
      controller.setEnabled(true);
      controller.record('feature_use', {control: 'id:world'});
      const before = controller.summary();
      const after = controller.clear();
      console.log(JSON.stringify({before, after,
        journalPresent: values.has(diagnostics.JOURNAL_KEY),
        enabled: values.get(diagnostics.ENABLED_KEY)}));
    """)
    assert result["before"]["count"] == 1
    assert result["after"]["count"] == 0
    assert result["after"]["enabled"] is True
    assert result["journalPresent"] is False
    assert result["enabled"] == "true"


@pytest.mark.skipif(not NODE, reason="node is required for browser module tests")
def test_fetch_observer_records_preview_latency_and_failures_without_consuming():
    result = _run("""
      let tick = 100;
      const listeners = {};
      const document = {
        querySelectorAll() { return []; },
        querySelector() { return null; },
        getElementById() { return null; },
        addEventListener(name, fn) { listeners[name] = fn; },
      };
      const response = (ok, status) => ({
        ok, status,
        clone() { return {json: () => Promise.resolve({status: 'completed',
          world_id: 'world_secret', current_step: 'Saving manifest'})}; },
      });
      const context = {
        document, localStorage: storage,
        location: {href: 'http://atlas.local/'},
        performance: {now() { tick += 50; return tick; }},
        fetch(input) {
          return Promise.resolve(String(input).includes('broken')
            ? response(false, 503) : response(true, 200));
        },
        addEventListener(name, fn) { listeners[`window:${name}`] = fn; },
      };
      const controller = diagnostics.install(context);
      controller.setEnabled(true);
      Promise.all([
        context.fetch('/api/preview', {method: 'POST'}),
        context.fetch('/api/worlds/world_secret/broken'),
        context.fetch('/api/generate/status?world_id=world_secret'),
      ]).then(() => setTimeout(() => {
        console.log(JSON.stringify(controller.events()));
      }, 0));
    """)
    assert [row["type"] for row in result] == [
        "time_to_first_preview", "api_failure", "job_status",
    ]
    assert result[0]["data"]["duration_ms"] == 50
    assert result[1]["data"] == {
        "method": "GET",
        "route": "/api/worlds/{world_id}/broken",
        "status": 503,
        "stage": "unknown",
    }
    assert result[2]["data"] == {"status": "completed", "stage": "save"}
    assert "world_secret" not in json.dumps(result)


def test_settings_copy_is_explicit_and_the_script_loads_before_app_fetch():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    # App settings mounts its markup on first open (e6686fd5).
    settings = (WEB / "app-settings.html").read_text(encoding="utf-8")
    source = (WEB / "diagnostics.js").read_text(encoding="utf-8")
    assert "Optional local diagnostics" in settings
    assert "Off by default" in settings
    assert "Nothing is sent anywhere automatically" in settings
    assert 'data-diagnostics-action="export"' in settings
    assert 'data-diagnostics-action="delete"' in settings
    assert html.index('src="diagnostics.js"') < html.index('src="app.js"')
    assert "sendBeacon" not in source
    assert "XMLHttpRequest" not in source
    assert "WebSocket" not in source
    assert "controller.supportBundle()" in source
    assert "data-diagnostics-action" in source
