"""The real command catalogue and renderer on a small deterministic page."""
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / 'web'


def open_palette(browser, *, width=1280):
    page = browser.new_page(viewport={'width': width, 'height': 800})
    page.set_content('''<!doctype html><html><body>
      <header class="app-header"><button id="rail-search">Search</button></header>
      <button class="tab-btn" data-tab="dossier" data-workspace="write">Compendium</button>
      <section id="tab-explorer" class="tab-view"><label for="annual-cycle"><span>Annual cycle
        <span class="hint-mark">i</span><span class="ui-tip">Extra explanation</span></span>
        <select id="annual-cycle"><option>Option text</option></select>
      </label></section>
    </body></html>''')
    page.evaluate('''() => {
      const values = new Map();
      Object.defineProperty(window, 'localStorage', {value:{
        getItem:k=>values.get(k)||null, setItem:(k,v)=>values.set(k,v), removeItem:k=>values.delete(k)}});
      window.state = {activeWorldId:'world', savedWorlds:[
        {id:'one', name:'Relief coast'}, {id:'two', name:'Relief'}],
        mapCatalog:[{id:'profile',title:'Relief profiles'}, {id:'plain',title:'Relief'}]};
    }''')
    for name in ('styles.css', 'survey-sheet.css'):
        page.add_style_tag(content=(WEB / name).read_text())
    for name in ('shared-helpers.js', 'manuscript-design.js', 'command-features.js', 'command-actions.js', 'atlas-command.js'):
        page.add_script_tag(content=(WEB / name).read_text())
    page.locator('#rail-search').click()
    page.locator('.cmdk-input').wait_for(state='visible')
    return page
