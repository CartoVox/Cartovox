"""One voice: a new blended tongue sounds like one language.

A worldbuilder blended Japanese with a little Old Norse and the preview
read Shimafjord, Skogoholm, Higashistad: a word from each language. A new
tongue now speaks in one voice, the leading flavour saying the lent roots
its own way; the box on the card turns it off, and a tongue saved before
keeps its words.
"""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

NORSE_CLUSTERS = ("fj", "rd", "lm", "kj", "stad", "sk", "vang")


def _names(page):
    page.wait_for_function("""() => {
      const card = [...document.querySelectorAll('.tongue-card')].at(-1);
      return card && card.querySelectorAll('.tongue-names strong').length >= 6;
    }""")
    return page.locator('.tongue-card').last.locator('.tongue-names strong').all_inner_texts()


def test_a_new_blended_tongue_speaks_in_one_voice_and_the_box_turns_it_off(atlas_page, tmp_path):
    page = atlas_page.page
    page.evaluate("switchTab('explorer')")
    page.locator('#tab-explorer.active').wait_for(state='visible')
    page.evaluate("tonguesDomain.add({name: 'Kaldic', flavours: {japanese: 3, norse: 1}})")
    card = page.locator('.tongue-card').last
    card.scroll_into_view_if_needed()
    box = card.get_by_role("checkbox", name="One voice: the leading flavour says every word")
    expect(box).to_be_checked()
    voiced = _names(page)
    assert not [name for name in voiced if any(c in name.lower() for c in NORSE_CLUSTERS)], voiced
    stored = page.evaluate(
        "JSON.parse(localStorage.getItem('fantasymap.worldBrief')).naming.tongues.at(-1)")
    assert stored["one_voice"] is True
    card.screenshot(path=str(tmp_path / "one-voice.png"))

    # Off: the blend prints a word from each flavour again.
    with page.expect_response("**/api/tongues/preview") as answered:
        box.uncheck()
    assert answered.value.ok
    page.wait_for_function("""before => {
      const card = [...document.querySelectorAll('.tongue-card')].at(-1);
      const now = [...card.querySelectorAll('.tongue-names strong')].map(node => node.textContent);
      return now.length >= 6 && now.join('|') !== before;
    }""", arg="|".join(voiced))
    stored = page.evaluate(
        "JSON.parse(localStorage.getItem('fantasymap.worldBrief')).naming.tongues.at(-1)")
    assert "one_voice" not in stored
