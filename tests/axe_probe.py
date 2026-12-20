"""Pinned, offline accessibility audits for the real browser suite."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

AXE_ROOT = Path(__file__).resolve().parent / 'vendor' / 'axe-core'
AXE_VERSION = '4.13.0'
AXE_SHA256 = 'c24f097bd2f451d4f933e8bc7d8d539f8672a2ebcb5cc9f9f3eec8ca9470a0c1'
WCAG_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']


def audit(page, report_path: Path, *, csp_safe: bool = False, include: str | None = None,
          rules_off: tuple = ()) -> dict:
    """Audit the document (or only what lies under the ``include`` selector),
    preserving violations and uncertain manual checks. ``rules_off`` names
    rules a caller has a recorded reason not to hold here."""
    source = AXE_ROOT / 'axe.min.js'
    assert hashlib.sha256(source.read_bytes()).hexdigest() == AXE_SHA256
    assert json.loads((AXE_ROOT / 'package.json').read_text())['version'] == AXE_VERSION
    if csp_safe:
        page.evaluate(source.read_text(encoding='utf-8'))
    else:
        page.add_script_tag(path=str(source))
    report = page.evaluate("""async ([tags, include, off]) => {
      const context = include ? {include: [include]} : document;
      const rules = Object.fromEntries(off.map(rule => [rule, {enabled: false}]));
      const result = await axe.run(context, {runOnly: {type: 'tag', values: tags}, rules});
      return {version: axe.version, url: result.url, tags,
        violations: result.violations, incomplete: result.incomplete,
        passed: result.passes.map(rule=>rule.id),
        inapplicable: result.inapplicable.map(rule=>rule.id)};
    }""", [WCAG_TAGS, include, list(rules_off)])
    assert report['version'] == AXE_VERSION
    report['engine_sha256'] = AXE_SHA256
    report['viewport'] = page.evaluate('() => ({width: innerWidth, height: innerHeight})')
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    problems = [f"{rule['id']} ({rule['impact']}): {node['target']}\n{node['failureSummary']}"
                for rule in report['violations'] for node in rule['nodes']]
    assert not problems, '\n'.join(problems) + f'\nFull axe report: {report_path}'
    return report
