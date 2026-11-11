"""The printable history of a Deep Time run (world/history_booklet.py): its
cycle read as the viewer reads it, its eras, names and events measured off the
saved history, a PDF in the reader's language, and the route that serves it."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest

from world.geologic_history import CycleConfig, GeologicCycle, save_history
from world import history_booklet as booklet

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SMALL = dict(seed=11, width=48, height=24, duration_myr=60.0, step_myr=10.0,
             snapshot_interval_myr=10.0, breakup_end_myr=20.0,
             convergence_start_myr=27.0, n_plates=5)


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    folder = tmp_path_factory.mktemp("histories") / "history_booklet01"
    save_history(GeologicCycle(dataclasses.replace(CycleConfig(), **SMALL)).run(),
                 str(folder), render_frames=False)
    return folder


def _era(age, share, bodies):
    return {"age_myr": age, "metrics": {"largest_land_component_share": share,
                                        "land_components": bodies}}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_the_cycle_is_staged_as_the_viewer_stages_it():
    eras = [_era(0, 1.0, 1), _era(40, 0.7, 2), _era(80, 0.42, 4), _era(120, 0.45, 4),
            _era(160, 0.62, 3), _era(200, 0.9, 1), _era(240, 0.5, 2)]
    module = (ROOT / "web" / "deep-time-viewer.js").as_posix()
    script = textwrap.dedent(f"""
        const viewer = require({json.dumps(module)});
        process.stdout.write(JSON.stringify(viewer.cycleStages({json.dumps(eras)})));
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60, check=True)
    assert booklet.cycle_stages(eras) == json.loads(result.stdout)
    story = [str(line) for line in booklet.cycle_story(
        eras, booklet.cycle_stages(eras), ["Varuunel", None, None, None, None, "Ostra", None], 120.0)]
    assert story[0] == "One supercontinent, Varuunel, at 0 Myr, with 100% of the land in one mass."
    assert "Reassembled as Ostra by 200 Myr: one full cycle of about 200 million years." in story
    assert story[-1] == "The kept era, 120 Myr, stands among dispersed continents."


def test_the_booklet_reads_the_saved_history(saved):
    book = booklet.contents(str(saved))
    rows = json.loads((saved / "history.json").read_text())["snapshots"]
    assert book["stages"][0] == "assembled"
    first = book["supercontinent_names"][0]
    assert first and book["events"][0]["age_myr"] == 0.0
    assert str(book["events"][0]["text"]).startswith(f"The history opens on {first}")
    assert [row["age_myr"] for row in book["events"]] == sorted(row["age_myr"] for row in book["events"])
    # The first era, the most dispersed and the present are mapped; at most six.
    chosen = book["chosen"]
    assert chosen[0] == 0 and chosen[-1] == len(rows) - 1 and len(chosen) <= booklet.MAX_ERA_MAPS
    # Every name the eras gave, once, with the eras it lasted.
    names = {row["name"]: row for row in book["names"]}
    assert names[first]["kind"] == "supercontinent"
    for era in book["eras"]:
        for row in era["landmasses"] + era["oceans"]:
            assert names[row["name"]]["first_myr"] <= era["age_myr"] <= names[row["name"]]["last_myr"]
    # Landmasses parted from the supercontinent are said once a time, together.
    parted = [row for row in book["events"] if row["kind"] == "land"]
    assert len({(row["age_myr"], str(row["text"])) for row in parted}) == len(parted)


def _digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_the_booklet_prints_in_the_readers_language_and_changes_nothing(saved):
    from pypdf import PdfReader
    before = _digest(saved)
    english = booklet.booklet_pdf(str(saved))
    reader = PdfReader(io.BytesIO(english))
    pages = len(reader.pages)
    assert 5 <= pages <= 10
    text = "\n".join(page.extract_text() for page in reader.pages)
    assert "The supercontinent cycle" in text and "Key events" in text
    german = PdfReader(io.BytesIO(booklet.booklet_pdf(str(saved), language="de", paper="letter")))
    words = "\n".join(page.extract_text() for page in german.pages)
    assert "Der Superkontinent-Zyklus" in words and "Wichtige Ereignisse" in words
    assert german.pages[0].mediabox.width == pytest.approx(8.5 * 72.0)
    titled = PdfReader(io.BytesIO(booklet.booklet_pdf(str(saved), title="The Ages of Meridian")))
    assert "The Ages of Meridian" in titled.pages[0].extract_text()
    with pytest.raises(ValueError):
        booklet.booklet_pdf(str(saved), paper="a3")
    assert _digest(saved) == before


def test_the_booklet_route_serves_a_pdf(saved, tmp_path):
    from studio_routes.geologic_history import HISTORIES_DIRNAME, dispatch_history_route
    from studio_routes.parsers import BinaryResponse
    root = tmp_path / "worlds"
    shutil.copytree(saved, root / HISTORIES_DIRNAME / saved.name)
    response = dispatch_history_route("GET", f"/api/geologic-history/{saved.name}/booklet",
                                      worlds_root=str(root), query={"paper": ["letter"], "lang": ["fr"]})
    assert isinstance(response, BinaryResponse)
    assert response.content_type == "application/pdf" and response.body.startswith(b"%PDF")
    missing = dispatch_history_route("GET", "/api/geologic-history/history_nothere/booklet",
                                     worlds_root=str(root))
    assert missing.status == 404
    wrong = dispatch_history_route("GET", f"/api/geologic-history/{saved.name}/booklet",
                                   worlds_root=str(root), query={"paper": ["a0"]})
    assert wrong.status == 400
