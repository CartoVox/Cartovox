"""Actual settings, switching, persistence, authored content and lazy catalogs."""
import hashlib
import os
from pathlib import Path
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from test_standalone_scene_flow import navigating
from e2e.browser_helpers import search_entry

pytestmark=pytest.mark.e2e


@pytest.mark.parametrize('theme',['dark','light'])
def test_five_languages_persist_switch_and_leave_authored_data(atlas_page,tmp_path,theme):
    page=atlas_page.page;atlas_page.set_theme(theme);atlas_page.open_fixture_world()
    archive=atlas_page.server.world_dir/'world_data.npz';before=hashlib.sha256(archive.read_bytes()).hexdigest()
    page.evaluate("""() => {
      const authored=document.createElement('article');authored.id='locale-authored-proof';
      authored.innerHTML='<h2>World</h2><p>Write Save Library</p><input value="Save"><textarea>World</textarea>';
      document.querySelector('#tab-studio').append(authored);
    }""")
    page.locator('[data-app-settings-launcher]:visible').click()
    dialog=page.locator('#app-settings');selector=dialog.locator('#interface-language')
    reports=Path(os.environ.get('ATLAS_E2E_ARTIFACTS','/tmp/cartovox-e13-browser'))/(theme+'-'+atlas_page.viewport['name'])
    for language,appearance,save in [('de','Darstellung','Speichern'),('fr','Apparence','Enregistrer'),('es','Apariencia','Guardar'),('pt','Aparência','Guardar'),('pl','Wygląd','Zapisz')]:
        selector.select_option(language)
        expect(page.locator('html')).to_have_attribute('lang',language)
        expect(dialog.locator('#settings-heading-appearance')).to_have_text(appearance)
        # The command and the new workshop reuse the published feature names.
        action = page.evaluate("AtlasInterfaceLanguage.t('Export a Deep Time video or GIF')")
        feature = {'de': 'Tiefen Zeit', 'fr': 'Temps géologiques', 'es': 'Tiempo geológico',
                   'pt': 'Tempo geológico', 'pl': 'Czasu geologicznego'}[language]
        assert feature in action
        if language == 'de':
            assert 'Startwert' in page.evaluate("AtlasInterfaceLanguage.t('A new random seed')")
        assert page.evaluate("lang=>JSON.parse(localStorage.getItem('cartovox.appPreferences.v1')).appearance.language===lang",language)
        # Newly mounted explicit UI gets the same messages; ordinary authored
        # text with the same words stays verbatim, including field values.
        page.evaluate("""() => {document.querySelector('#locale-transient-ui')?.remove();
          const button=document.createElement('button');button.id='locale-transient-ui';button.dataset.i18n='Save';button.textContent='Save';
          document.querySelector('#tab-studio').append(button);}""")
        expect(page.locator('#locale-transient-ui')).to_have_text(save)
        assert page.locator('#locale-authored-proof h2').inner_text()=='World'
        assert page.locator('#locale-authored-proof input').input_value()=='Save'
        assert page.locator('#locale-authored-proof textarea').input_value()=='World'
        assert page.locator('#locale-authored-proof p').inner_text()=='Write Save Library'
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    # Keep artificial author-test content out of document accessibility audits.
    page.evaluate("document.querySelector('#locale-authored-proof').remove();document.querySelector('#locale-transient-ui').remove()")
    audit(page,reports/'axe.json');page.screenshot(path=str(reports/'polish-settings.png'))
    atlas_page.reload();expect(page.locator('html')).to_have_attribute('lang','pl')
    # Reload restores the saved world asynchronously. Finish that real load
    # before leaving the app for the separate page.
    page.locator('#world-dashboard .eyebrow[data-active-revision="r0001"]').wait_for(state='attached',timeout=45000)
    page.locator('[data-app-settings-launcher]:visible').click()
    expect(selector).to_have_value('pl')
    selector.select_option('en');expect(page.locator('#settings-heading-appearance')).to_have_text('Appearance')
    selector.select_option('de');expect(page.locator('html')).to_have_attribute('lang','de')
    page.locator('[data-app-settings-close]').click()
    # Separate Scene Studio reads the same preference and sealed/local assets.
    with navigating(atlas_page):page.goto(atlas_page.server.url.rstrip('/')+'/scene-studio.html')
    expect(page.locator('html')).to_have_attribute('lang','de')
    # One name for the studio everywhere, Scene Studio (UI audit 4.2).
    expect(page.locator('h1')).to_have_text('Szenenstudio')
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==before


def test_delayed_catalog_switch_and_damaged_catalog_keep_english(atlas_page):
    page=atlas_page.page
    page.locator('[data-app-settings-launcher]:visible').click()
    selector=page.locator('#interface-language')
    # A fresh context has not loaded a non-English dictionary. Switch back
    # through the real control before the first German response is delivered.
    def delayed(route):
        response=route.fetch();selector.select_option('en');route.fulfill(response=response)
    page.route('**/locales/de.json',delayed,times=1)
    selector.select_option('de')
    expect(selector).to_have_value('en')
    expect(page.locator('html')).to_have_attribute('lang','en')
    expect(page.locator('#settings-heading-appearance')).to_have_text('Appearance')
    page.route('**/locales/fr.json',lambda route:route.fulfill(status=200,content_type='application/json',body='{"locale":"fr","messages":{"Save":"<script>bad</script>"}}'),times=1)
    selector.select_option('fr')
    expect(page.locator('#interface-language-status')).to_have_text('Language could not load. English remains available.')
    expect(page.locator('#settings-heading-appearance')).to_have_text('Appearance')
    selector.select_option('en');selector.select_option('fr')
    expect(page.locator('#settings-heading-appearance')).to_have_text('Apparence')
    # Even an explicit UI marker in protected authored content stays verbatim.
    page.evaluate("""() => {const container=document.createElement('div');container.dataset.i18nIgnore='';
      container.id='locale-protected-proof';container.innerHTML='<span data-i18n="Save">Save</span>';
      document.body.append(container);}""")
    expect(page.locator('#locale-protected-proof span')).to_have_text('Save')
    page.evaluate("""() => {const button=document.createElement('button');button.id='locale-working-proof';
      button.dataset.i18n='Save';button.textContent='Save';document.body.append(button);}""")
    selector.select_option('de');expect(page.locator('#locale-working-proof')).to_have_text('Speichern')
    old=page.locator('#locale-working-proof').inner_text()
    page.evaluate("document.querySelector('#locale-working-proof').textContent='Saving…'")
    expect(page.locator('#locale-working-proof')).to_have_text('Wird gespeichert…')
    selector.select_option('fr');expect(page.locator('#locale-working-proof')).to_have_text('Enregistrement…')
    page.evaluate("text=>document.querySelector('#locale-working-proof').textContent=text",old)
    expect(page.locator('#locale-working-proof')).to_have_text('Enregistrer')


def test_a_catalog_that_failed_before_settings_opened_is_reported_there(atlas_page):
    page=atlas_page.page
    # Settings mounts on first open, after the language has already failed.
    assert page.locator('#app-settings').count()==0
    page.route('**/locales/fr.json',lambda route:route.fulfill(status=200,content_type='application/json',body='{"locale":"fr","messages":{"Save":"<script>bad</script>"}}'),times=1)
    page.evaluate("window.atlasAppSettings.set({appearance:{language:'fr'}})")
    expect(page.locator('html')).to_have_attribute('lang','fr')
    page.locator('[data-app-settings-launcher]:visible').click()
    expect(page.locator('#interface-language')).to_have_value('fr')
    expect(page.locator('#interface-language-status')).to_have_text('Language could not load. English remains available.')


def test_a_manual_paragraph_is_one_message_around_its_own_markup(atlas_page):
    """data-i18n-html: the words between a paragraph's child elements are one
    message, {cN} its Nth child, which stays the page's own node; switching
    back to English puts the paragraph back exactly as the page wrote it."""
    page=atlas_page.page
    paragraph=page.locator('p[data-i18n-html^="The command palette"]')
    before=paragraph.evaluate("p=>{window.__paletteKids=[...p.children];return p.innerHTML}")
    page.locator('[data-app-settings-launcher]:visible').click()
    selector=page.locator('#interface-language')
    selector.select_option('de')
    expect(paragraph).to_have_attribute('lang','de')
    said=paragraph.evaluate("""p=>({text:p.textContent,kids:p.children.length,
      same:[...p.children].every((kid,index)=>kid===window.__paletteKids[index]),
      onlyText:[...p.childNodes].every(node=>node.nodeType===3 || window.__paletteKids.includes(node))})""")
    assert said['text'].startswith('Die Befehlspalette (Ctrl/⌘ K) setzt jede Einstellung')
    assert said['kids']==9 and said['same'] and said['onlyText']
    # Inserting a control in a large panel translates its new subtree once
    # without scanning the entire panel and its unchanged siblings again.
    text, scans = page.evaluate("""async () => {
      const panel=document.createElement('section');
      document.body.append(panel);
      const settle=()=>new Promise(resolve=>requestAnimationFrame(resolve));
      await settle();
      let scans=0;
      panel.querySelectorAll=function(...args){
        if(args[0].startsWith('[data-i18n]')) scans++;
        return Element.prototype.querySelectorAll.apply(this,args);
      };
      panel.insertAdjacentHTML('beforeend','<div><button data-i18n="Settings">Settings</button></div>');
      await settle();
      const translated=panel.textContent;
      panel.remove();
      return [translated,scans];
    }""")
    assert text == 'Einstellungen'
    assert scans == 0
    # The rail's German words ("Einstellungen") sit on one line, set tighter
    # where they need it, never split by a guessed hyphen. Two words
    # ("Welt prüfen") may take a line each.
    wide=atlas_page.viewport['name']!='compact'
    if wide:page.locator('#app .header-actions [data-rail-fit]').first.wait_for(state='attached')
    split=page.evaluate("""() => [...document.querySelectorAll('#app .header-actions :is(button, a) > span, #app .workspace-nav > :is(button, a) > span')]
      .filter(span => span.offsetParent && span.textContent.trim())
      .filter(span => {const range=document.createRange();range.selectNodeContents(span);
        return new Set([...range.getClientRects()].map(rect => Math.round(rect.top))).size>span.textContent.trim().split(/\\s+/).length;})
      .map(span => span.textContent.trim())""")
    assert split==[] or not wide
    selector.select_option('en')
    expect(page.locator('html')).to_have_attribute('lang','en')
    assert paragraph.evaluate('p=>p.innerHTML')==before


def test_labels_a_card_was_built_with_follow_a_runtime_switch(atlas_page):
    # The minimap card and the palette say their aria-labels and placeholder
    # once, when they are built; a language chosen afterwards says them
    # again, and the palette's long lists load with its first opening.
    page=atlas_page.page;atlas_page.open_fixture_world()
    page.evaluate("document.getElementById('btn-map-minimap').click()")
    minimap=page.locator('.map-minimap')
    expect(minimap).to_have_attribute('aria-label','Minimap')
    search_entry(page).click()
    page.locator('.cmdk-input').wait_for(state='visible')
    assert page.evaluate("AtlasCommand.instance.catalogue().some(row => row.id === 'act:keys')")
    page.keyboard.press('Escape')
    palette=page.locator('.cmdk')
    for language,minimap_label,palette_label in [('de','Minikarte','Überall hin'),('fr','Mini-carte','Aller n’importe où'),('en','Minimap','Go anywhere')]:
        page.evaluate("lang=>window.atlasAppSettings.set({appearance:{language:lang}})",language)
        expect(page.locator('html')).to_have_attribute('lang',language)
        expect(minimap).to_have_attribute('aria-label',minimap_label)
        expect(palette).to_have_attribute('aria-label',palette_label)
    # The desktop menu's palette items run through the palette, lists and all.
    page.evaluate("AtlasCommand.instance.run('act:keys')")
    expect(page.get_by_role('dialog',name='Keyboard shortcuts')).to_be_visible()
