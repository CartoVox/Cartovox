"""The names written on an imported picture, through the real workshop and
viewer: offered, read, reviewed name by name, and handed to generation.

The reading itself is answered by a fixed reply, so the journey is the same
on a machine with no text reader; tests/test_map_text.py covers the reader.
"""
import json
import sys
from pathlib import Path

import pytest

from tests.e2e.test_v082_flow import open_create
from tests.map_fixtures import _png

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from map_text_fixtures import synthetic_map  # noqa: E402

pytestmark = pytest.mark.e2e


def _reading(truth):
    labels = []
    for index, row in enumerate(truth, 1):
        x, y = row["centre"]
        labels.append({
            "id": f"L{index}", "text": row["text"], "kind": row["kind"],
            "kind_reason": "fixed for the journey", "status": "pending",
            "confidence": 0.95 if index % 2 else 0.6,
            "box": [x - 0.03, y - 0.012, x + 0.03, y + 0.012],
            "quads": [[[x - 0.03, y - 0.012], [x + 0.03, y - 0.012],
                       [x + 0.03, y + 0.012], [x - 0.03, y + 0.012]]],
            "x": row["anchor"][0], "y": row["anchor"][1],
        })
    return {"schema_version": 1, "available": True, "engine": "fake",
            "engine_label": "A fixed reply", "labels": labels,
            "note": f"{len(labels)} names read. Nothing is used until you accept it."}


def test_names_are_read_reviewed_and_handed_to_generation(atlas_page, tmp_path):
    image, truth, _land = synthetic_map()
    page = open_create(atlas_page)
    reading = _reading(truth)
    requests = []

    def answer(route):
        requests.append(route.request.post_data_json)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(reading))

    page.route("**/api/import-workshop/labels", answer)
    with page.expect_response('**/api/import-workshop/inspect', timeout=60000) as pending:
        page.locator('#terrain-heightfield-file').set_input_files({
            'name': 'aldmere.png', 'mimeType': 'image/png', 'buffer': _png(image)})
    offered = pending.value.json()['label_reading']
    # The names written on the map are one of its details: their own page.
    page.wait_for_function("document.querySelector('#import-workshop')?.getAttribute('aria-busy') !== 'true'")
    atlas_page.open_create_step("details")
    section = page.locator('[data-import-names]')
    if not offered['available']:
        assert 'not available on this computer' in section.inner_text()
    page.evaluate("document.querySelector('[data-import-names]').open = true")
    button = page.locator('[data-import-read-names]')
    if not offered['available']:
        # The reply stands in for a reader this machine does not have.
        pytest.skip("no text reader here, so the workshop does not offer reading")
    button.click()
    page.wait_for_selector('#import-names-panel:not([hidden])', timeout=30000)
    assert requests[0]['filename'] == 'aldmere.png' and requests[0]['crop_frame'] is True
    # English unless another lettering is chosen; the choice lists what this
    # computer's reader has, and the rest as not on this computer.
    assert requests[0]['language'] == 'en'
    choice = page.locator('[data-import-names-language]')
    assert choice.input_value() == 'en'
    for row in offered.get('languages') or []:
        option = choice.locator(f'option[value="{row["id"]}"]')
        assert (option.get_attribute('disabled') is not None) is (not row['available'])
    assert page.locator('#import-viewer-title').inner_text().startswith('Review the names')
    assert page.locator('#import-names-list [data-name-id]').count() == len(truth)
    page.locator('#import-names-accept-sure').click()
    rows = page.locator('#import-names-list [data-name-id]')
    # The first reading was sure, so it is accepted already; retyping it
    # keeps it accepted. The second was not, and is accepted by hand.
    rows.nth(0).locator('[data-name-text]').fill('Aldmere Keep')
    rows.nth(1).locator('[data-name-status="accepted"]').click()

    # A name the reader missed: placed with a click on the picture, then
    # typed and given its kind in the row that opens for it.
    page.locator('#import-names-add').click()
    assert page.locator('#import-names-add').get_attribute('aria-pressed') == 'true'
    assert page.locator('#import-viewer-status').inner_text().startswith('Click the map where the missing name')
    stage = page.locator('#import-viewer-stage')
    view = page.evaluate("importViewerDomain.state.view")
    box = stage.bounding_box()
    width, height = image.size
    stage.click(position={"x": view["x"] + 0.9 * width * view["zoom"],
                          "y": view["y"] + 0.9 * height * view["zoom"]})
    added = page.locator('#import-names-list [data-name-id="A1"]')
    added.wait_for()
    assert box and page.evaluate("document.activeElement?.dataset?.nameText !== undefined")
    added.locator('[data-name-text]').fill('Isle of Ys')
    added.locator('[data-name-kind]').select_option('region')

    # One reading that is two names, split at the cursor in its text.
    third = rows.nth(3)
    third_id = third.get_attribute('data-name-id')
    text, was = page.evaluate("""id => {
      const label = importViewerDomain.state.labels.find(l => l.id === id);
      return [label.text, label.status];
    }""", third_id)
    field = third.locator('[data-name-text]')
    field.click()
    # The cursor put after the third letter, then a key let go, as typing would.
    field.evaluate("el => el.setSelectionRange(3, 3)")
    field.press('Shift')
    page.locator('#import-names-split').click()
    parts = page.evaluate("id => importViewerDomain.state.labels.filter(l => l.split_from === id).map(l => l.text)",
                          third_id)
    assert parts == [text[:3].strip(), text[3:].strip()]
    page.screenshot(path=str(tmp_path / 'names-review.png'))
    page.locator('#import-viewer-close').click()
    assert page.locator('#import-names-panel').is_hidden()
    handed = page.evaluate("state.terrainImportUpload.interpretation.map_labels")
    sure = sum(1 for row in reading['labels'] if row['confidence'] >= 0.9)
    # The added name is accepted; the split reading's two parts wait for review.
    assert len(handed) == sure + 1 + 1 - int(was == 'accepted')
    added_row = handed[0]
    assert (added_row["text"], added_row["kind"]) == ("Isle of Ys", "region")
    assert abs(added_row["x"] - 0.9) < 1e-3 and abs(added_row["y"] - 0.9) < 1e-3
    assert handed[1] == {"text": "Aldmere Keep", "kind": "settlement",
                         "x": truth[0]["anchor"][0], "y": truth[0]["anchor"][1]}
    assert f"{len(handed)} accepted of {len(truth) + 2}" in section.inner_text()
