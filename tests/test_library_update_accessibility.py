"""Real DOM checks for phase-only Library update announcements."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def test_update_percentages_do_not_reannounce_the_phase(playwright_browser):
    page = playwright_browser.new_page()
    try:
        page.set_content('<main><div id="archive-grid"></div></main>')
        for name in ('formatting.js', 'manuscript-design.js', 'shared-helpers.js', 'library.js'):
            page.add_script_tag(path=str(WEB / name))
        page.evaluate("""() => {
          const statuses = [
            {status:'running', progress:20, current_step:'Building terrain'},
            {status:'running', progress:40, current_step:'Building terrain'},
            {status:'running', progress:60, current_step:'Drawing maps'},
            {status:'completed', progress:100, current_step:'Drawing maps'},
          ];
          window.phaseAnnouncements = [];
          window.updatePolls = 0;
          window.library = AtlasLibrary.create({
            document, state:{savedWorlds:[{id:'old', name:'Ashvale'}]},
            elements:{archiveGrid:document.getElementById('archive-grid')},
            requestConfirmation:async () => true,
            value:String, displayUnit:() => '',
            fetch:async url => ({ok:true, json:async () => {
              if (url.includes('/generate/status')) {
                window.updatePolls += 1;
                return statuses.shift();
              }
              if (url.includes('/version-update')) return {available:true, running:'Delta V6'};
              return {worlds:[], entries:[]};
            }}),
          });
          const observer = new MutationObserver(records => {
            for (const record of records) {
              const live = record.target.nodeType === 1 ? record.target : record.target.parentElement;
              if (live.closest('[role="status"], [aria-live="polite"]')) {
                const text = live.closest('[role="status"], [aria-live="polite"]').textContent;
                window.phaseAnnouncements.push(text);
              }
            }
          });
          observer.observe(document.querySelector('main'), {subtree:true, childList:true, characterData:true});
          window.updateFinished = false;
          library.updateWorldVersion('old').then(() => {window.updateFinished = true;});
        }""")
        page.wait_for_function('window.updatePolls >= 2', timeout=10_000)
        assert page.locator('#library-version-updates').get_attribute('aria-live') == 'off'
        assert '40%' in page.locator('#library-version-updates').inner_text()
        page.wait_for_function('window.updateFinished', timeout=15_000)
        announcements = page.evaluate('window.phaseAnnouncements')
        assert not any('%' in text for text in announcements)
        assert sum('Building terrain' in text for text in announcements) == 1
        assert sum('Drawing maps' in text for text in announcements) == 1
        assert sum('Updated Ashvale' in text for text in announcements) == 1
    finally:
        page.close()
