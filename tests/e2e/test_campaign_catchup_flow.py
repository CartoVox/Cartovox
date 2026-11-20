"""One player's catch-up is the previewed Markdown, scoped by current visibility."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from world.campaign import update_campaigns
from world.campaign_invite import catchup_key

from tests.e2e.feature_baselines import compare_feature

pytestmark = pytest.mark.e2e


def prepare_campaign(atlas_page):
    path = atlas_page.server.world_dir / "campaigns.json"
    data = json.loads(path.read_text())
    party = data["campaigns"][0]
    party["visible_lore_categories"] = ["capitals"]
    party["sessions"] = [{"id": "after-the-ferry", "number": 4, "start_day": 2,
                          "title": "The River Crossing", "summary": "GM notes about the river gate."}]
    party["clock"] = {"day": 3}
    party["board"] = {"lanes": [{"id": "play", "title": "In play"}], "cards": [
        {"id": "ferry", "lane": "play", "title": "The ferry reached the west bank", "day": 2,
         "player_visible": True},
        {"id": "hidden", "lane": "play", "title": "The salt door in the river gate", "day": 3,
         "player_visible": True, "links": [{"kind": "pin", "id": "salt-door", "label": "Salt Door"}]},
    ]}
    ada, meral = catchup_key("a" * 32), catchup_key("b" * 32)
    party["player_log"] = [
        {"player_key": ada, "by": "Ada", "kind": "roll", "day": 2, "session_id": "after-the-ferry"},
        {"player_key": meral, "by": "Meral", "kind": "move", "day": 3, "session_id": "after-the-ferry",
         "text": "Private token name"},
    ]
    path.write_text(json.dumps(data))
    update_campaigns(str(path.parent), {"action": "end_session", "campaign_id": party["id"]})
    return ada, meral


def open_sessions(atlas_page):
    atlas_page.open_fixture_world()
    atlas_page.open_tab("campaign")
    page = atlas_page.page
    page.locator("#campaign-player-summary").wait_for(state="visible")
    page.locator("#campaign-table-panel summary", has_text="Sessions").click()
    expect(page.locator(".campaign-session-recap")).to_contain_text("GM notes about the river gate.")


@pytest.mark.viewports("desktop", reason="one desktop view covers the GM session controls and download")
def test_closed_session_catchup_previews_each_player_and_downloads_only_visible_content(atlas_page):
    ada, meral = prepare_campaign(atlas_page)
    open_sessions(atlas_page)
    page = atlas_page.page
    feature = page.get_by_role("button", name="Player catch-up", exact=True)
    feature.click()
    expect(page.locator("#campaign-catchup-title")).to_be_focused()
    player = page.locator("#campaign-catchup-player")
    player.select_option(meral)
    preview = page.locator("#campaign-catchup-preview")
    expect(preview).to_contain_text("Moved your token.")
    expect(preview).not_to_contain_text("Rolled dice")
    player.select_option(ada)
    expect(preview).to_contain_text("Session 4 catch-up for Ada")
    expect(preview).to_contain_text("Rolled dice at the table.")
    expect(preview).to_contain_text("The ferry reached the west bank")
    expect(preview).not_to_contain_text("Moved your token.")
    expect(preview).not_to_contain_text("Salt Door")
    compare_feature(atlas_page, "campaign-player-catchup", locator=page.locator("#campaign-catchup"))
    with page.expect_download() as pending:
        page.locator("#campaign-catchup-download").click()
    document = Path(pending.value.path()).read_text()
    assert "Session 4 catch-up for Ada" in document and "The ferry reached the west bank" in document
    for hidden in ("Meral", "Moved your token", "Salt Door", "Private token name", "river gate"):
        assert hidden not in document
    page.locator("#campaign-catchup-close").click()
    expect(page.locator("#campaign-catchup")).to_be_hidden()
    expect(feature).to_be_focused()
