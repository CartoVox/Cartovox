"""A build's progress lines follow the interface language (world/ui_text.py).

The pipeline names each phase, plate stage and step in English, which the
job record, the checkpoint and every test still read. Each is a ``Text``
too, so the job's records carry the message beside it (``i18n``) and the
build dock says it in the reader's language. Every phase and plate stage
must be a catalogue message, or it would stay English.
"""
import csv
import json
from pathlib import Path

from world.atlas_stages import PLATE_STAGES, STAGE_LABELS, StageTimer
from world.jobs import JobRegistry, job_card, new_job, said_error
from world.progress import FULL_PIPELINE, RESIM_PIPELINE, Progress
from world.ui_text import Text, english, keys

ROOT = Path(__file__).resolve().parents[1]


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t")}


def test_every_phase_and_plate_stage_is_a_catalogue_message():
    known = catalog()
    labels = [label for _key, label, _weight in (*FULL_PIPELINE, *RESIM_PIPELINE, *PLATE_STAGES)]
    assert [label for label in labels if label not in known] == []
    assert "Working" in known


def test_a_phase_and_its_detail_reach_the_job_record_as_messages():
    seen = []
    progress = Progress(FULL_PIPELINE, callback=lambda fraction, label: seen.append(label))
    progress.enter("plates")
    progress.sub(0.5, 1.0, Text("plate {number} of {total}, {plate}", number=2, total=9, plate="01_political"))
    assert seen[-1] == "Rendering the atlas plates — plate 2 of 9, 01_political"
    job = new_job("w", 1, "balanced", "start", "first")
    job["current_step"] = seen[-1]
    card = job_card("w", job)
    assert card["current_step"] == seen[-1]
    assert english(card["i18n"]["current_step"]) == seen[-1]
    assert keys(card["i18n"]) == {"Rendering the atlas plates", "plate {number} of {total}, {plate}"}
    # The English is what JSON and the checkpoint read.
    assert json.loads(json.dumps(card))["current_step"] == seen[-1]


def test_a_plate_stage_is_announced_as_a_message():
    seen = []
    timer = StageTimer(lambda fraction, label: seen.append(label))
    with timer.stage("roads"):
        pass
    assert seen == [STAGE_LABELS["roads"]] and isinstance(seen[0], Text)


def test_a_status_read_carries_the_step_and_the_error_messages():
    registry = JobRegistry()
    registry.jobs["w"] = {**new_job("w", 1, "balanced", "start", "first"),
                          "current_step": Text("Placing the names…"),
                          "error": said_error(RuntimeError(Text("Failed: {error}", error="disk")))}
    snapshot = registry.status_snapshot("w", "", 0)
    assert snapshot["i18n"]["current_step"] == {"key": "Placing the names…", "values": {}}
    assert snapshot["i18n"]["error"]["key"] == "Failed: {error}"
    assert said_error(RuntimeError("plain")) == "plain"


def test_a_failed_run_explained_after_a_restart_keeps_its_messages(tmp_path):
    from world.jobs import Checkpoint, classify_failure, explain_failed_job, explain_interrupted_job
    from world.ui_text import revive
    job = {**new_job("w", 1, "balanced", "start", "first"), "status": "failed",
           "current_step": Text("Placing the names…"), "error": said_error(MemoryError(Text("Render failed"))),
           "failure": classify_failure(MemoryError(), kind="generation")}
    Checkpoint("w", "generation", str(tmp_path)).write(job, force=True)
    failed = explain_failed_job(str(tmp_path))
    assert failed["advice"].startswith("Not enough memory for this simulation")
    assert set(failed["i18n"]) == {"stage", "error", "advice"}
    assert failed["i18n"]["stage"]["key"] == "Placing the names…"
    Checkpoint("w", "generation", str(tmp_path)).write({**job, "status": "running", "progress": 40.0}, force=True)
    interrupted = explain_interrupted_job(str(tmp_path))
    assert interrupted["explanation"].startswith("The local CartoVox process stopped during Placing the names… at 40%.")
    assert interrupted["i18n"]["explanation"]["values"]["stage"]["key"] == "Placing the names…"
    assert revive({"key": "{count} saved maps", "values": {"count": 3}}) == "3 saved maps"
    assert revive("plain", "plain") == "plain"
