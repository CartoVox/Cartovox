"""Canon saves made close together fold into one revision, and old automatic
edit revisions thin to the last few plus one a day; nothing the author named
or built is touched, and a kept revision still restores exactly."""
import json
import os

from world import manifest as mf
from world.lore_entry_history import entry_history

DAY = 24 * 3600


def _world(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    (world / "world_config.json").write_text('{"seed": 1}', encoding="utf-8")
    mf.atomic_write_json(str(world / "world_summary.json"), {"names": {"C0": "Ardel"}})
    return world


class _Clock:
    def __init__(self, monkeypatch, start=1_800_000_000):
        self.now = start
        monkeypatch.setattr(mf, "utc_timestamp", lambda: self.now)


def _edit(world, motto, *, kind="canon_edit", label="Lore and canon edit"):
    (world / "lore_overrides.json").write_text(
        json.dumps({"realms": {"realm_1": {"motto": motto}}}), encoding="utf-8")
    mf.atomic_write_json(str(world / "world_summary.json"), {"names": {"C0": motto}})
    return mf.record_revision(str(world), kind=kind, label=label)


def _kinds(world):
    return [(row["kind"], row["id"]) for row in mf.load_manifest(str(world))["revisions"]]


def test_saves_minutes_apart_fold_into_one_revision_from_the_build(tmp_path, monkeypatch):
    world = _world(tmp_path)
    clock = _Clock(monkeypatch)
    build = mf.record_revision(str(world), kind="generation")
    for step in range(5):
        clock.now += 60
        last = _edit(world, f"Motto {step}")
    rows = mf.load_manifest(str(world))["revisions"]
    assert [row["kind"] for row in rows] == ["generation", "canon_edit"]
    assert rows[-1]["id"] == last["id"] == mf.load_manifest(str(world))["active_revision"]
    assert rows[-1]["parent"] == build["id"]
    assert rows[-1]["metadata"]["folded_saves"] == 5
    folders = sorted(os.listdir(world / "revisions"))
    assert folders == ["objects", build["id"], last["id"]]

    # Every save's words stay in the entry's history.
    history = entry_history(str(world), "realms", "realm_1")
    assert [row["value"]["motto"] for row in history["versions"] if row["value"]] == [
        f"Motto {step}" for step in reversed(range(5))]

    # The folded saves' summaries go at once, not after the prune's hour;
    # what is left is the two revisions' files and the trail's lore.
    named = mf._referenced_objects(str(world))
    stored = {name for name in os.listdir(mf.objects_dir(str(world))) if not name.startswith(".")}
    assert stored == named
    summaries = {mf._file_digest(mf.revision_file(str(world), row["id"], "world_summary.json"))
                 for row in rows}
    assert len(stored) == len(summaries) + 1 + 5   # + world_config + five lore
    mf.restore_revision_files(str(world), build["id"])
    assert json.loads((world / "world_summary.json").read_text()) == {"names": {"C0": "Ardel"}}
    assert not (world / "lore_overrides.json").exists()


def test_a_pause_a_long_sitting_or_another_revision_starts_a_new_one(tmp_path, monkeypatch):
    world = _world(tmp_path)
    clock = _Clock(monkeypatch)
    mf.record_revision(str(world), kind="generation")
    _edit(world, "a")
    clock.now += mf.FOLD_GAP_SECONDS + 1
    _edit(world, "b")                                # a pause
    clock.now += 10
    mf.record_revision(str(world), kind="checkpoint", label="Before the war")
    clock.now += 10
    _edit(world, "c")                                # after a named checkpoint
    clock.now += 10
    _edit(world, "d", label="Renamed world")         # another kind of canon edit
    for _ in range(12):                              # a sitting longer than the span
        clock.now += 4 * 60
        _edit(world, "e")
    kinds = [kind for kind, _ in _kinds(world)]
    # a, b | checkpoint | c, d, then the sitting as two half-hour runs.
    assert kinds == ["generation", "canon_edit", "canon_edit", "checkpoint",
                     "canon_edit", "canon_edit", "canon_edit", "canon_edit"]
    assert [row["label"] for row in mf.load_manifest(str(world))["revisions"]][3] == "Before the war"


def test_old_edit_revisions_keep_the_last_few_and_one_a_day(tmp_path, monkeypatch):
    world = _world(tmp_path)
    clock = _Clock(monkeypatch)
    build = mf.record_revision(str(world), kind="generation")
    clock.now += 60
    named = mf.record_revision(str(world), kind="checkpoint", label="Kept by name")
    # Three days of edits, ten a day an hour apart, then today's thirty.
    for day in range(3):
        for hour in range(10):
            clock.now = 1_800_000_000 + (day + 1) * DAY + hour * 3600
            _edit(world, f"day {day} hour {hour}")
    for step in range(30):
        clock.now = 1_800_000_000 + 5 * DAY + step * 3600 // 4
        last = _edit(world, f"today {step}", kind="name_choice", label="Locked a name")

    rows = mf.load_manifest(str(world))["revisions"]
    ids = [row["id"] for row in rows]
    assert build["id"] in ids and named["id"] in ids
    edits = [row for row in rows if row["kind"] in mf.AUTOMATIC_EDIT_KINDS]
    assert edits[-1]["id"] == last["id"]
    # The newest twenty, then the last of each earlier day (today's older ten
    # leave one, and each of the three days one).
    assert len(edits) == mf.KEEP_RECENT_EDITS + 4
    folders = {name for name in os.listdir(world / "revisions") if name != "objects"}
    assert folders == set(ids)

    # A kept old revision restores byte for byte.
    keeper = edits[0]
    lore = mf.revision_file(str(world), keeper["id"], "lore_overrides.json")
    expected = open(lore, "rb").read()
    mf.restore_revision_files(str(world), keeper["id"])
    assert (world / "lore_overrides.json").read_bytes() == expected


def test_the_revision_a_restore_came_from_is_never_thinned(tmp_path, monkeypatch):
    world = _world(tmp_path)
    clock = _Clock(monkeypatch)
    mf.record_revision(str(world), kind="generation")
    clock.now += 3600
    restored = _edit(world, "the one")
    clock.now += 60
    clock.now += mf.FOLD_GAP_SECONDS + 1
    _edit(world, "same day")       # the newest of the day, so the first is spare
    mf.record_revision(str(world), kind="restore", extra={"restored_from": restored["id"]})
    for step in range(mf.KEEP_RECENT_EDITS + 2):
        clock.now += mf.FOLD_GAP_SECONDS + 1
        _edit(world, f"later {step}")
    assert restored["id"] in [row["id"] for row in mf.load_manifest(str(world))["revisions"]]
