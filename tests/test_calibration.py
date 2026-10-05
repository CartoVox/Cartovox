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
def test_world_baseline_requires_unchanged_clean_source(tmp_path, monkeypatch, dirty, unchanged):
    import calibrate
    human = tmp_path / "summary.md"
    human.write_text("Synthetic calibration\n")
    target = tmp_path / "baseline.json"
    result = {"summary": {"failure_count": 0, "source": {"dirty": dirty},
                          "source_unchanged": unchanged},
              "requires_explanation": False, "baseline": {},
              "human_summary": str(human), "raw": "raw", "contact_sheet": "sheet"}
    monkeypatch.setattr(calibrate, "run_world_calibration", lambda *a, **k: result)
    assert calibrate.main(["--worlds", "--write-baseline", str(target)]) == 1
    assert not target.exists()
