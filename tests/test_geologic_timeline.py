"""Timeline annotations use saved observations and tolerate earlier archives."""

from world.geologic_timeline import public_timeline_events, timeline_events


def _era(age, share=None, ice=None, **events):
    metrics = {"largest_land_component_share": share}
    if ice:
        metrics["glacial_epoch"] = {"state": ice}
    return {"age_myr": age, "metrics": metrics, "events_since_previous_snapshot": events}


def test_episodes_and_transitions_are_marked_at_the_saved_era():
    eras = [
        _era(0, .9, "greenhouse"),
        _era(20, .7, "icehouse", opened_rift=4, continental_collision=8),
        _era(40, .4, "icehouse", opened_rift=5, continental_collision=8, terrane_suture=2),
        _era(60, .82, "greenhouse"),
        _era(80, .85, "greenhouse", opened_rift=3),
    ]
    rows = public_timeline_events(eras)
    assert [(row["age_myr"], [event["kind"] for event in row["events"]]) for row in rows] == [
        (0, ["supercontinent"]),
        (20, ["supercontinent", "rift", "collision", "ice"]),
        (40, ["mountain"]),
        (60, ["supercontinent", "ice"]),
        (80, ["rift"]),
    ]
    assert rows[3]["events"][1]["i18n"]["caption"]["key"] == "The ice age ends."


def test_missing_fields_do_not_make_a_transition():
    assert timeline_events([{}, _era(5), _era(10, .9)]) == []
    rows = timeline_events([_era(0), _era(20, .6, "icehouse"), _era(40), _era(60, .6, "greenhouse")])
    assert [event["caption"] for row in rows for event in row["events"]] == ["An ice age is already underway."]

