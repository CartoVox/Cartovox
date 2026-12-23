"""The Chronicle's forms, its undo labels and the city key write the history's
years in the world's calendar, and a form saves the very year it showed."""
import json
import shutil
from pathlib import Path

import pytest

from tests.node_helpers import run_node
from world.historical_maps import load_historical_map, update_historical_map
from world.history_years import split, year, years

WEB = Path(__file__).resolve().parents[1] / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is required to exercise browser modules")
AGES = [{"name": "the Third Age", "short": "TA", "start": 0, "first": 5204},
        {"name": "the Fourth Age", "short": "FoA", "start": 96, "first": 1}]


def _api(script, eras=AGES):
    return run_node(f"""
      const api = require({json.dumps(str(WEB / 'world-calendar.js'))});
      const eras = {json.dumps(eras)};
      api._set({{eras}});
      const box = () => ({{value: '', type: 'number'}});
      {script}
    """)


def test_every_year_a_form_shows_is_the_year_it_reads_back():
    out = _api("""
      const wrong = [];
      for (let n = -400; n < 400; n += 1) {
        if (api.parseYear(api.year(n)) !== n) wrong.push(n);
        for (const m of [n, n + 1, n + 99]) {
          const label = m === n ? String(n) : `${n}–${m}`;
          if (api.parseLabel(api.eraLabel(label)) !== label) wrong.push(label);
          const title = `Years ${n}–${m}: The Long War`;
          const input = box(); api.show(input, 'title', title);
          if (api.read(input, 'title') !== title) wrong.push(title);
        }
        const input = box(); api.show(input, 'year', n);
        if (input.type !== 'text' || api.read(input, 'year') !== n) wrong.push('input' + n);
      }
      console.log(JSON.stringify({wrong: wrong.slice(0, 9), typed: [api.parseYear('5210'), api.parseYear('5210 ta'), api.parseYear('12 the Fourth Age'),
        api.parseYear('12 foa'), api.parseYear(''), api.parseYear('12 XX') ?? 'none', api.parseYear('soon') ?? 'none'],
        words: ['The Long Winter', 'Deep time', '5204–5299 TA', '5204 TA–4 FoA'].map(text => api.parseLabel(text))}));
    """)
    out = out if isinstance(out, dict) else json.loads(out)
    assert out["wrong"] == []
    assert out["typed"] == [6, 6, 107, 107, None, "none", "none"]
    assert out["words"] == ["The Long Winter", "Deep time", "0–95", "0–99"]


def test_without_a_calendar_a_form_is_as_it_was():
    out = _api("""
      const input = box(); api.show(input, 'year', 96);
      const first = [input.type, input.value, api.read(input, 'year')];
      input.value = '12.6';
      console.log(JSON.stringify([...first, api.read(input, 'year'), api.parseLabel('12'), api.parseYear('x') ?? 'none']));
    """, eras=[])
    out = out if isinstance(out, list) else json.loads(out)
    assert out == ["number", "96", 96, 13, "12", "none"]


def test_a_sentence_edited_in_the_calendar_keeps_its_years():
    text, marks = split(f"The harvest of {year(9)} failed in {years(10, 12)}, and 9 ships sank")
    out = _api(f"""
      const row = {json.dumps({'title': text, 'dated': {'title': marks}}, ensure_ascii=False)};
      const input = box(); api.show(input, 'prose', {{row, field: 'title'}});
      const said = input.value;
      const untouched = api.read(input, 'prose');
      input.value = said.replace('ships', 'great ships');
      const edited = api.read(input, 'prose');
      input.value = said.replace('harvest of', 'sorrows after');
      console.log(JSON.stringify({{said, untouched, edited, rewritten: api.read(input, 'prose')}}));
    """)
    out = out if isinstance(out, dict) else json.loads(out)
    assert out["said"] == "The harvest of 5213 TA failed in 5214–5216 TA, and 9 ships sank"
    assert out["untouched"] == text
    assert out["edited"] == text.replace("ships", "great ships")
    # Rewritten round the year, it stays the year the author read.
    assert out["rewritten"] == "The sorrows after 5213 TA failed in 10–12, and 9 ships sank"


def test_a_form_open_while_the_calendar_changes_is_written_in_the_new_one():
    out = _api("""
      const year = box(), title = box(), typed = box();
      api.show(year, 'year', 12); api.show(title, 'title', 'Years 0–12: War'); api.show(typed, 'year', 12);
      typed.value = '5220 TA';
      api._set({eras: [{name: 'New', short: 'N', start: 0, first: 1}]}); api.reshow();
      const now = [year.value, title.value, typed.value, api.read(year, 'year'), api.read(typed, 'year')];
      api._set({eras: []}); api.reshow();
      console.log(JSON.stringify([now, [year.type, year.value, typed.value, api.read(title, 'title')]]));
    """)
    out = out if isinstance(out, list) else json.loads(out)
    assert out == [["13 N", "Years 1–13 N: War", "17 N", 12, 16], ["number", "12", "16", "Years 0–12: War"]]


def test_undo_names_an_edit_in_the_worlds_calendar(tmp_path):
    title, marks = split(f"The famine of {year(96)}")
    world = str(tmp_path)
    data = update_historical_map(world, {"action": "add_era", "era": {
        "title": "Years 0–99: The Long War", "year_label": "0–99",
        "events": [{"id": "event_1", "type": "other", "title": title, "dated": {"title": marks}}]}})
    said = lambda row, field: _said(row, field)  # noqa: E731
    assert data["undo"]["undo"] == "adding the era “Years 0–99: The Long War”"
    assert said(data["undo"], "undo") == "adding the era “Years 5204 TA–4 FoA: The Long War”"
    era = data["eras"][0]["id"]
    data = update_historical_map(world, {"action": "save_event", "era_id": era,
                                         "event": {"id": "event_1", "type": "other", "title": title, "year": 96}})
    assert said(data["undo"], "undo") == "the event “The famine of 1 FoA”"
    back = update_historical_map(world, {"action": "undo"})
    assert said(back["stepped"], "label") == "the event “The famine of 1 FoA”"
    assert said(back["undo"], "redo") == "the event “The famine of 1 FoA”"
    assert "dated" not in load_historical_map(world)["undo"] or load_historical_map(world)["undo"]["dated"]


def _said(row, field):
    out = _api(f"console.log(JSON.stringify([api.told({json.dumps(row)}, {json.dumps(field)})]));")
    return (out if isinstance(out, list) else json.loads(out))[0]


def test_the_city_key_tells_its_history_in_the_calendar():
    title, marks = split(f"Walled after the siege of {year(12)}")
    chronicle = {"founded": 3, "present": 99, "events": [{"year": 12, "title": title, "dated": {"title": marks}}]}
    out = _api(f"""
      globalThis.AtlasWorldCalendar = api;
      import({json.dumps((WEB / 'city-growth.js').as_uri())}).then(growth => {{
        const event = {json.dumps(chronicle)}.events[0];
        console.log(JSON.stringify([growth.yearText(12), growth.yearSpan(3, 99), growth.eventTitle(event)]));
      }});
    """)
    out = out if isinstance(out, list) else json.loads(out)
    assert out == ["5216 TA", "5207 TA–4 FoA", "Walled after the siege of 5216 TA"]
    sheet = (WEB / "city-key-sheet.js").read_text()
    assert "${e.year}" not in sheet and "${y.from}" not in sheet
