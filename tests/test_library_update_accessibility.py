"""Real DOM checks for phase-only Library update announcements."""
import json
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


def test_loading_library_reconnects_to_server_update_and_can_stop_it(playwright_browser):
    page = playwright_browser.new_page()
    try:
        page.set_content('<main><div id="archive-grid"></div></main>')
        for name in ('formatting.js', 'manuscript-design.js', 'shared-helpers.js', 'library.js'):
            page.add_script_tag(path=str(WEB / name))
        page.evaluate("""async () => {
          window.requests = [];
          window.cancelled = false;
          window.library = AtlasLibrary.create({
            document, state:{},
            elements:{archiveGrid:document.getElementById('archive-grid')},
            value:String, displayUnit:() => '',
            fetch:async (url, options={}) => {
              requests.push({url, method:options.method || 'GET', body:options.body});
              if (url === '/api/generate/cancel') window.cancelled = true;
              return {ok:true, json:async () => {
                if (url === '/api/worlds') return {worlds:[
                  {id:'old', name:'Ashvale', project_status:'editing', stats:{}},
                  {id:'queued', name:'Harrow', project_status:'editing', stats:{}},
                ]};
                if (url === '/api/generate/active' && cancelled) return {running:[]};
                if (url === '/api/generate/active') return {running:[
                  {world_id:'other', kind:'generation', status:'running'},
                  {world_id:'queued', kind:'version_update', status:'queued', progress:0},
                  {world_id:'old', kind:'version_update', status:'running', progress:42,
                   current_step:'Building terrain'},
                ]};
                if (url === '/api/generate/cancel') return {success:true};
                if (url.includes('/generate/status')) return {
                  status:cancelled ? 'cancelled' : 'running', progress:42,
                  current_step:'Building terrain',
                };
                return {entries:[]};
              }};
            },
          });
          await library.loadArchive();
        }""")
        strip = page.locator('#library-version-updates')
        assert 'Ashvale' in strip.inner_text()
        assert '42%' in strip.inner_text()
        assert page.evaluate('library.isUpdating()')
        # A second list while observing must not start a duplicate observer/job.
        page.evaluate('library.loadArchive()')
        page.evaluate('library.stopWorldUpdates()')
        page.wait_for_function('!library.isUpdating()', timeout=10_000)
        assert 'Stopped. Ashvale is unchanged.' in strip.inner_text()
        requests = page.evaluate('window.requests')
        assert {json.loads(row['body'])['world_id'] for row in requests
                if row['url'] == '/api/generate/cancel'} == {'old', 'queued'}
        assert not any('/version-update' in row['url'] for row in requests)
        assert not any('world_id=queued' in row['url'] for row in requests)
        assert not any('world_id=other' in row['url'] for row in requests)
    finally:
        page.close()
