import base64
import io
import json
from pathlib import Path

from PIL import Image
import pytest

import world.calibration as calibration


def _thumbnail() -> str:
    output = io.BytesIO()
    Image.new("RGB", (48, 24), "navy").save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode()


def _metrics(seed: int) -> dict:
    return {
        key: float((seed % (index + 7)) + index) / (index + 3)
        for index, key in enumerate(calibration.METRICS)
    }


def test_cohorts_are_fixed_nested_and_increase_evidence():
    fast = calibration.COHORTS["fast"]
    standard = calibration.COHORTS["standard"]
    release = calibration.COHORTS["release"]
    assert len(fast.seeds) == 6
    assert len(standard.seeds) == 18
    assert len(release.seeds) == 36
    assert set(fast.seeds) < set(standard.seeds) < set(release.seeds)
    assert (fast.width, fast.height) == (180, 90)


def test_calibration_writes_raw_human_and_uncurated_visual_evidence(
    tmp_path, monkeypatch,
):
    cohort = calibration.Cohort(
        "test", "unit cohort", (11, 12, 13), 48, 24)
    monkeypatch.setitem(calibration.COHORTS, "test", cohort)

    def preview(seed, **_kwargs):
        if seed == 12:
            raise RuntimeError("synthetic failure")
        return {
            "seed": seed, "preset": "balanced", "metrics": _metrics(seed),
            "contract": {"status": "match"}, "thumbnail": _thumbnail(),
        }

    result = calibration.run_calibration(
        "test", out_dir=tmp_path, preview_builder=preview)
    assert result["summary"]["success_count"] == 2
    assert result["summary"]["failure_count"] == 1
    assert result["summary"]["failed_seeds"][0]["seed"] == 12
    assert result["summary"]["ordinary_seed"] in {11, 13}
    assert result["summary"]["outlier_seeds"]
    assert Path(result["raw"]).is_file()
    assert Path(result["human_summary"]).is_file()
    with Image.open(result["contact_sheet"]) as sheet:
        assert sheet.width >= 3 * 360
    raw = json.loads(Path(result["raw"]).read_text())
    assert [row["seed"] for row in raw["records"]] == [11, 12, 13]
    assert "ordinary, outlier, and failed" in Path(
        result["human_summary"]).read_text()


def test_robust_baseline_requires_an_explanation_only_for_material_drift():
    cohort = calibration.Cohort("test", "unit", (1, 2, 3), 10, 5)
    records = [
        {"seed": seed, "status": "passed", "metrics": _metrics(seed),
         "warnings": []}
        for seed in cohort.seeds
    ]
    summary = calibration.summarize_records(
        records, cohort=cohort, preset="balanced")
    baseline = calibration.baseline_from_summary(summary)
    same = calibration.compare_baseline(summary, baseline)
    assert same["compatible"] is True
    assert same["requires_explanation"] is False

    changed = json.loads(json.dumps(summary))
    changed["distributions"]["land_fraction"]["median"] += 100
    drift = calibration.compare_baseline(changed, baseline)
    assert drift["requires_explanation"] is True
    assert drift["material_drift"][0]["metric"] == "land_fraction"


def test_full_source_gate_runs_real_fast_cohort_against_versioned_baseline():
    root = Path(__file__).resolve().parents[1]
    gate = (root / "scripts/run_professionalization_gate.py").read_text()
    cli = (root / "calibrate.py").read_text()
    baseline = root / (
        "tests/fixtures/professionalization/calibration-fast-balanced.json")
    assert 'if full:' in gate
    assert '"calibration_fast"' in gate
    assert str(baseline.relative_to(root)) in gate
    assert "--drift-note" in cli
    assert "--write-baseline" in cli


def test_baseline_refuses_a_different_seed_population():
    cohort = calibration.Cohort("same-name", "unit", (1, 2, 3), 10, 5)
    summary = calibration.summarize_records(
        [{"seed": seed, "status": "passed", "metrics": _metrics(seed)}
         for seed in cohort.seeds], cohort=cohort, preset="balanced")
    baseline = calibration.baseline_from_summary(summary)
    summary["requested_seeds"] = [1, 2, 4]
    assert calibration.compare_baseline(summary, baseline)["compatible"] is False


@pytest.mark.parametrize("failed,drift,exit_code", [(1, False, 1), (0, True, 2)])
def test_cli_cannot_replace_a_baseline_from_failed_or_unreviewed_runs(
        tmp_path, monkeypatch, failed, drift, exit_code):
    import calibrate
    human = tmp_path / "summary.md"
    human.write_text("Synthetic calibration\n")
    baseline = tmp_path / "baseline.json"
    baseline.write_text("original baseline")
    result = {"summary": {"failure_count": failed},
              "requires_explanation": drift, "baseline": {"replacement": True},
              "human_summary": str(human), "raw": "raw", "contact_sheet": "sheet"}
    monkeypatch.setattr(calibrate, "run_calibration", lambda *a, **k: result)
    assert calibrate.main(["--write-baseline", str(baseline)]) == exit_code
    assert baseline.read_text() == "original baseline"


@pytest.mark.parametrize("dirty,unchanged", [(True, True), (False, False)])
@pytest.mark.parametrize('worlds',[False,True])
def test_baseline_requires_unchanged_clean_source(tmp_path, monkeypatch, dirty, unchanged, worlds):
    import calibrate
    human = tmp_path / "summary.md"
    human.write_text("Synthetic calibration\n")
    target = tmp_path / "baseline.json"
    result = {"summary": {"failure_count": 0, "source": {"dirty": dirty},
                          "source_unchanged": unchanged},
              "requires_explanation": False, "baseline": {},
              "human_summary": str(human), "raw": "raw", "contact_sheet": "sheet"}
    monkeypatch.setattr(calibrate, "run_world_calibration" if worlds else 'run_calibration', lambda *a, **k: result)
    assert calibrate.main([*(['--worlds'] if worlds else []), "--write-baseline", str(target)]) == 1
    assert not target.exists()


@pytest.mark.parametrize('worlds', [False, True])
@pytest.mark.parametrize('unchanged,exit_code', [(False, 1), (True, 0)])
def test_cli_requires_a_stable_source_even_without_writing_a_baseline(
        tmp_path, monkeypatch, capsys, worlds, unchanged, exit_code):
    import calibrate
    human = tmp_path / 'summary.md'
    human.write_text('Synthetic calibration\n')
    result = {'summary': {'failure_count': 0, 'source_unchanged': unchanged},
              'requires_explanation': False, 'human_summary': str(human),
              'raw': 'retained-raw.json', 'contact_sheet': 'retained-sheet.png'}
    monkeypatch.setattr(calibrate, 'run_world_calibration' if worlds else 'run_calibration',
                        lambda *a, **k: result)
    assert calibrate.main(['--worlds'] if worlds else []) == exit_code
    if not unchanged:
        assert 'source or runtime changed' in capsys.readouterr().out


def test_structural_cohort_detects_code_changes_with_unchanged_git_status(tmp_path,monkeypatch):
    cohort=calibration.Cohort('test','unit source binding',(1,),48,24)
    monkeypatch.setitem(calibration.COHORTS,'test',cohort)
    before={'commit':'same','tree':'same','dirty':True,'changes':[' M world/climate.py'],
            'source_code_sha256':'before','runtime':{'python':'same'}}
    after={**before,'source_code_sha256':'after'}
    snapshots=iter([before,after])
    monkeypatch.setattr(calibration,'calibration_source_snapshot',lambda:next(snapshots))
    result=calibration.run_calibration('test',out_dir=tmp_path,
        preview_builder=lambda *a,**k:{'metrics':_metrics(1),'thumbnail':_thumbnail()})
    assert result['summary']['source_unchanged'] is False
    raw=json.loads(Path(result['raw']).read_text())
    assert raw['source_before']==before and raw['summary']['source']==after


def test_diagnostic_source_equality_ignores_docs_but_checks_runtime():
    before={'commit':'same','tree':'same','source_code_sha256':'same',
            'dirty':True,'changes':[' M FUTURE-WORKS.md'],'runtime':{'numpy':'x'}}
    assert calibration.same_calibration_source(before,{**before,'changes':[' M other-doc.md']})
    assert not calibration.same_calibration_source(before,{**before,'runtime':{'numpy':'y'}})


def test_calibration_source_binding_omits_collection_authoring_ids(monkeypatch):
    from desktop.build import release_evidence
    secret = 'card_private_authoring_id'
    monkeypatch.setattr(release_evidence, 'source_snapshot', lambda root: {
        'dirty': True, 'changes': [f'?? world-collection/{secret}/card.json',
                                  ' M world/calibration.py']})
    snapshot = calibration.calibration_source_snapshot()
    assert snapshot['dirty'] is True
    assert snapshot['omitted_user_data_change_count'] == 1
    assert snapshot['changes'] == [' M world/calibration.py']
    assert snapshot['source_hashes']['world/calibration.py']
    assert secret not in json.dumps(snapshot)


@pytest.mark.parametrize('status', [
    '?? "world-collection/card_private_authoring_id/a b.json"',
    ' M "world-collection/card_private_authoring_id/a b.json"',
    'M "world-collection/card_private_authoring_id/a b.json"',
    r'?? "world-collection/card_private_authoring_id/monde\303\251.json"',
    'R  "world-collection/card_private_authoring_id/old file.json" -> "other/new file.json"',
    'R  "other/old file.json" -> "world-collection/card_private_authoring_id/new file.json"',
    'R "world-collection/card_private_authoring_id/old file.json" -> "other/new file.json"',
])
def test_collection_provenance_omits_quoted_renamed_and_stripped_status_paths(monkeypatch, status):
    from desktop.build import release_evidence
    remaining = ' M world/calibration.py'
    monkeypatch.setattr(release_evidence, 'source_snapshot', lambda root: {
        'dirty': True, 'changes': [status, remaining]})
    snapshot = calibration.calibration_source_snapshot()
    assert snapshot['dirty'] is True
    assert snapshot['changes'] == [remaining]
    assert snapshot['omitted_user_data_change_count'] == 1
    assert 'card_private_authoring_id' not in json.dumps(snapshot)


@pytest.mark.parametrize('status', [
    ' M world/calibration.py', 'M world/calibration.py',
    '?? "other/world-collection/file name.json"',
    'R  "world/old name.py" -> "world/new name.py"',
])
def test_collection_status_filter_retains_noncollection_source_changes(status):
    assert not calibration._collection_status_change(status)
