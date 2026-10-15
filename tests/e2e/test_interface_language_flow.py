"""Actual settings, switching, persistence, authored content and lazy catalogs."""
import hashlib
import os
from pathlib import Path
import pytest
from playwright.sync_api import expect
from axe_probe import audit
from test_standalone_scene_flow import navigating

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
    page.locator('#world-dashboard .eyebrow').filter(has_text='Active r0001').wait_for(state='attached',timeout=45000)
    page.locator('[data-app-settings-launcher]:visible').click()
    expect(selector).to_have_value('pl')
    selector.select_option('en');expect(page.locator('#settings-heading-appearance')).to_have_text('Appearance')
    selector.select_option('de');expect(page.locator('html')).to_have_attribute('lang','de')
    page.locator('[data-app-settings-close]').click()
    # Separate Scene Studio reads the same preference and sealed/local assets.
    with navigating(atlas_page):page.goto(atlas_page.server.url.rstrip('/')+'/scene-studio.html')
    expect(page.locator('html')).to_have_attribute('lang','de')
    # The page was renamed "Scene maps and settlements" on 2026-10-08.
    expect(page.locator('h1')).to_have_text('Szenenkarten und Siedlungen')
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
