"""Reopening Sculpt reuses controls and resumes one editor listener owner."""
import pytest

pytestmark = pytest.mark.e2e


def test_sculpt_editor_dispose_and_reinit_keep_draft_and_single_controls(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("""() => {
      const editor = window.mapEditor;
      editor.pendingEdits.elevation_nudges.push({id:'lifecycle-draft', tool:'raise',
        lat:0, lon:0, radius_km:100, intensity_m:100});
      editor.history.push({type:'lifecycle-sentinel'});
      window.lifecycleSnapshot = JSON.stringify([editor.pendingEdits, editor.history,
        editor.redoStack, editor.appliedEdits]);
      window.lifecycleTools = document.querySelectorAll('#sculpt-tool-select option').length;
      window.lifecycleUndoCount = 0;
      editor.undo = () => window.lifecycleUndoCount++;
      editor.init(); editor.init();
      document.getElementById('btn-undo-edit').dispatchEvent(new Event('click'));
    }""")
    assert page.evaluate('window.lifecycleUndoCount') == 1
    page.evaluate("""() => {
      const editor = window.mapEditor;
      editor.dispose(); editor.dispose();
      document.getElementById('btn-undo-edit').dispatchEvent(new Event('click'));
      editor.init(); editor.init();
      document.getElementById('btn-undo-edit').dispatchEvent(new Event('click'));
    }""")
    assert page.evaluate('window.lifecycleUndoCount') == 2
    assert page.evaluate("""() => JSON.stringify([mapEditor.pendingEdits, mapEditor.history,
      mapEditor.redoStack, mapEditor.appliedEdits]) === window.lifecycleSnapshot""")
    assert page.evaluate("document.querySelectorAll('#sculpt-tool-select option').length === window.lifecycleTools")
    assert page.locator('#sculpt-tool-catalogue').count() == 1
    page.locator('#editor-toolbar').evaluate('panel => panel.open = true')
    page.get_by_label('Sculpt tool', exact=True).select_option('raise')
    assert page.evaluate('mapEditor.activeTool') == 'raise'
    page.locator('#sculpt-browse-tools').click()
    assert page.locator('#sculpt-tool-catalogue').is_visible()
    page.get_by_role('button', name='Back to settings', exact=True).click()
    assert page.locator('#sculpt-tool-catalogue').is_hidden()
    # Retain a queued callback from a previous observer lifetime and invoke
    # it after reinit: it must not resize the newly active workbench.
    result = page.evaluate("""() => {
      const NativeObserver = window.ResizeObserver, observers = [];
      window.ResizeObserver = class {
        constructor(callback) {
          this.callback = callback; this.disconnects = 0;
          this.native = new NativeObserver(callback); observers.push(this);
        }
        observe(target) { this.native.observe(target); }
        disconnect() { this.disconnects++; this.native.disconnect(); }
      };
      try {
        mapEditor.dispose(); mapEditor.init();
        mapEditor.dispose(); mapEditor.init();
        const panel = document.getElementById('editor-toolbar');
        panel.style.setProperty('--sculpt-head-h', '123px');
        observers[0].callback([]);
        return {count: observers.length, disconnected: observers[0].disconnects,
          height: panel.style.getPropertyValue('--sculpt-head-h')};
      } finally { window.ResizeObserver = NativeObserver; }
    }""")
    assert result == {'count': 2, 'disconnected': 1, 'height': '123px'}
