"""A newer CartoVox is hard to miss and a skip is never final
(web/desktop-shell.js): one update state drives Settings › Updates &
support, the title screen's line, the dots on the ways into Settings, the
palette's command and the notices. Driven here through a stand-in bridge
and a small stand-in page."""

import json

import pytest

from tests.test_desktop_shell import NODE, _node

_PAGE = r"""
  const all = [];
  class El {
    constructor(tag) {
      this.tagName = String(tag).toUpperCase();
      this.children = []; this.attrs = {}; this.dataset = {}; this.listeners = {};
      this.hidden = false; this.disabled = false; this.id = ''; this.own = ''; this.parent = null;
      const names = new Set();
      this.names = names;
      this.classList = { add: name => names.add(name), remove: name => names.delete(name),
        contains: name => names.has(name),
        toggle: (name, on) => { if (on) names.add(name); else names.delete(name); return !!on; } };
      all.push(this);
    }
    set className(value) { this.names.clear(); String(value).split(/\s+/).filter(Boolean).forEach(n => this.names.add(n)); }
    get className() { return [...this.names].join(' '); }
    get textContent() { return this.own + this.children.map(child => child.textContent).join(''); }
    set textContent(value) { this.own = String(value); this.children = []; }
    get firstChild() { return this.children[0] || null; }
    append(...nodes) { nodes.forEach(node => { node.parent = this; this.children.push(node); }); }
    prepend(node) { node.parent = this; this.children.unshift(node); }
    remove() { this.removed = true; if (this.parent) this.parent.children = this.parent.children.filter(c => c !== this); }
    setAttribute(name, value) { this.attrs[name] = String(value); }
    getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    focus() { focused = this; }
    scrollIntoView() {}
    within() { return this.children.flatMap(child => [child, ...child.within()]); }
    matches(selector) {
      if (selector.startsWith('#')) return this.id === selector.slice(1);
      if (selector === '[data-update-action]') return 'updateAction' in this.dataset;
      return false;
    }
    querySelector(selector) { return this.within().find(node => node.matches(selector)) || null; }
    querySelectorAll(selector) { return this.within().filter(node => node.matches(selector)); }
    closest(selector) {
      for (let node = this; node; node = node.parent) if (node.matches(selector)) return node;
      return null;
    }
    click() {
      for (let node = this; node; node = node.parent) (node.listeners.click || []).forEach(fn => fn({ target: this }));
    }
  }
  const make = (tag, id, data = {}) => { const node = new El(tag); node.id = id || ''; Object.assign(node.dataset, data); return node; };
  let focused = null;

  // The page: the title screen's foot, the rail's Settings button, the
  // title menu's Settings label, and Settings' Updates & support.
  const foot = make('footer');
  const launcher = make('button', 'app-settings-launcher');
  launcher.setAttribute('aria-label', 'App settings');
  const titleLabel = make('span');
  const tab = make('button');
  const box = make('fieldset', 'desktop-updates');
  box.hidden = true;
  const status = make('p', 'desktop-updates-status');
  const automatic = make('input', 'desktop-updates-automatic');
  const progress = make('progress', 'desktop-updates-progress');
  const skippedRow = make('div', 'desktop-updates-skipped');
  const skippedLine = make('p', 'desktop-updates-skipped-line');
  const buttons = {};
  for (const action of ['check', 'download', 'restart', 'reveal', 'notes', 'cancel', 'later', 'skip',
    'install-skipped', 'unskip']) {
    buttons[action] = make('button', '', { updateAction: action });
  }
  skippedRow.append(skippedLine, buttons['install-skipped'], buttons.unskip);
  box.append(status, automatic, progress, ...['check', 'download', 'restart', 'reveal', 'notes', 'cancel',
    'later', 'skip'].map(action => buttons[action]), skippedRow);
  const selectors = {
    '#title-screen .title-foot': foot,
    '#app-settings-launcher': launcher,
    '#title-screen [data-title-action="settings"] .title-item-label': titleLabel,
    '#app-settings [data-settings-section="updates"]': tab,
  };
  const root = { attrs: { 'data-title-screen': TITLE }, getAttribute(name) { return this.attrs[name] ?? null; } };
  const docListeners = {}, events = [], notices = [];
  const doc = {
    documentElement: root, body: null,
    getElementById: id => all.find(node => node.id === id && !node.removed) || null,
    querySelector: selector => (PAGE ? selectors[selector] || null : null),
    createElement: tag => new El(tag),
    addEventListener: (type, fn) => { (docListeners[type] ||= []).push(fn); },
    removeEventListener() {},
    dispatchEvent: event => { events.push(event.detail); (docListeners[event.type] || []).forEach(fn => fn(event)); },
  };
  const timers = [];
  const win = {
    navigator: { platform: 'MacIntel' }, setInterval: () => 0, clearInterval() {},
    setTimeout: (fn, ms) => { timers.push(fn); return timers.length; }, clearTimeout() {},
    addEventListener() {}, removeEventListener() {},
    CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
    AtlasInteractionState: { notify: (_doc, notice) => {
      const row = new El('div');
      row.notice = notice;
      notices.push(row);
      return row;
    } },
  };

  // The bridge: what the updater says, and what each action makes of it.
  let state = STATE;
  const actions = [];
  const THEN = {};
  const answers = {
    update_status: () => state,
    update_action: action => {
      actions.push(action);
      if (THEN[action]) state = { ...state, ...THEN[action](state) };
      return state;
    },
  };
  const call = (name, arg) => Promise.resolve(answers[name] ? answers[name](arg) : {});
  const instance = shell.create({ document: doc, window: win, call });
  const tick = async () => { for (let i = 0; i < 8; i += 1) await new Promise(resolve => setImmediate(resolve)); };
  const pill = () => foot.children.find(node => node.id === 'title-update') || null;
  const dotOn = node => node.children.some(child => child.className === 'update-dot' && !child.hidden);
  const view = () => {
    const line = pill();
    return {
      pill: line ? !line.hidden : null,
      line: line?.children[1].textContent ?? null,
      detail: line && !line.children[2].hidden ? line.children[2].textContent : null,
      primary: line && !line.children[3].hidden ? [line.children[3].textContent, line.children[3].dataset.updateAction] : null,
      notes: line && !line.children[4].hidden ? line.children[4].textContent : null,
      dots: [dotOn(launcher), dotOn(titleLabel), dotOn(tab)],
      label: launcher.getAttribute('aria-label'),
      settings: box.hidden ? null : Object.keys(buttons).filter(action => !buttons[action].hidden),
      skipped: skippedRow.hidden ? null : skippedLine.textContent,
      palette: instance.commands().filter(cmd => cmd.id.startsWith('update:')).map(cmd => [cmd.id, cmd.label]),
      notices: notices.filter(row => !row.removed).map(row => [row.notice.title,
        ...row.children.map(button => button.textContent)]),
      announced: notices.length,
    };
  };
"""


def _page(script, state, title="left", page=True):
    source = (_PAGE.replace("STATE", json.dumps(state)).replace("TITLE", json.dumps(title))
              .replace("PAGE ?", "true ?" if page else "false ?"))
    return _node(source + "\ninstance.start();\nreturn tick().then(async () => {" + script + "});")


OFFER = {"available": True, "automatic": True, "phase": "offer", "manual": False,
         "running_version": "1.0.1", "version": "1.0.2", "received": 0, "size": 100,
         "can_restart": True, "can_download": True, "message": None, "downloaded": False,
         "skipped": None}
SKIPPED = {**OFFER, "phase": "idle", "version": None, "skipped": "1.0.2"}

needs_node = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


@needs_node
def test_an_offer_on_the_title_screen_is_one_line_dots_and_a_palette_command_not_a_toast():
    result = _page("""
      const shown = view();
      pill().children[3].click();
      await tick();
      return { shown, actions, event: events[0] && { pending: events[0].pending, version: events[0].version } };
    """, OFFER, title="shown")
    shown = result["shown"]
    assert shown["pill"] is True and shown["line"] == "CartoVox 1.0.2 is available."
    assert shown["primary"] == ["Update and restart", "download"]
    assert shown["notes"] == "What’s new in 1.0.2" and shown["detail"] is None
    assert shown["dots"] == [True, True, True]
    assert shown["label"] == "App settings — update available"
    assert shown["palette"] == [["update:install", "Update CartoVox to 1.0.2"]]
    # The title line is the notice there: no toast stacked on it.
    assert shown["notices"] == []
    assert result["event"] == {"pending": True, "version": "1.0.2"}
    assert result["actions"] == ["download"]


@needs_node
def test_off_the_title_screen_the_offer_is_a_toast_once_and_later_keeps_only_the_dots():
    result = _page("""
      const first = view();
      buttons.check.click();
      await tick();
      const again = view();
      buttons.later.click();
      await tick();
      return { first, again, later: view(), actions };
    """, OFFER)
    assert result["first"]["notices"] == [["CartoVox 1.0.2 is available.", "View update"]]
    # The same version again (a check) is not announced twice.
    assert result["again"]["announced"] == 1
    later = result["later"]
    assert later["notices"] == [] and later["dots"] == [True, True, True]
    assert "later" not in later["settings"] and "download" in later["settings"]
    # Later stays on this page: the update is still there to install.
    assert result["actions"] == ["check"]


@needs_node
def test_skip_clears_the_dots_says_where_it_went_and_undo_brings_it_back():
    result = _page("""
      THEN.skip = () => ({ phase: 'idle', version: null, skipped: '1.0.2' });
      THEN.unskip = () => ({ phase: 'offer', version: '1.0.2', skipped: null, manual: true });
      buttons.skip.click();
      await tick();
      const skipped = view();
      notices.find(row => !row.removed).children[0].click();
      await tick();
      return { skipped, undone: view(), actions };
    """, OFFER, title="shown")
    skipped = result["skipped"]
    assert skipped["dots"] == [False, False, False] and skipped["pill"] is False
    assert skipped["label"] == "App settings"
    assert skipped["notices"] == [[
        "Skipped CartoVox 1.0.2. You can still install it from Settings › Updates.", "Undo"]]
    # Settings keeps the skipped version, with both ways back.
    assert skipped["skipped"] == "You skipped CartoVox 1.0.2."
    assert {"install-skipped", "unskip"} <= set(skipped["settings"])
    assert skipped["palette"] == [["update:install-skipped", "Install skipped update 1.0.2"]]
    undone = result["undone"]
    assert undone["dots"] == [True, True, True] and undone["pill"] is True
    assert undone["skipped"] is None and undone["notices"] == []
    assert result["actions"] == ["skip", "unskip"]


@needs_node
def test_install_it_anyway_takes_the_skipped_version_through_the_usual_download():
    result = _page("""
      THEN.unskip = () => ({ phase: 'offer', version: '1.0.2', skipped: null, manual: true });
      THEN.download = () => ({ phase: 'waiting' });
      buttons['install-skipped'].click();
      await tick();
      return { actions, palette: view().palette };
    """, SKIPPED)
    assert result["actions"] == ["unskip", "download"]
    assert result["palette"] == [["update:install", "Update CartoVox to 1.0.2"]]


@needs_node
def test_the_palette_installs_a_skipped_version_and_on_linux_it_is_the_release_page():
    result = _page("""
      THEN.unskip = () => ({ phase: 'offer', version: '1.0.2', skipped: null, manual: true });
      const command = instance.commands().find(cmd => cmd.id === 'update:install-skipped');
      await command.run();
      await tick();
      return { actions, shown: view() };
    """, {**SKIPPED, "can_download": False, "can_restart": False})
    assert result["actions"] == ["unskip", "notes"]
    shown = result["shown"]
    assert shown["primary"] == ["Get it from the release page", "notes"]
    # The release page is the button already, so no second link to it.
    assert shown["notes"] is None


@needs_node
def test_check_for_updates_offers_a_skipped_version_again_and_a_newer_one_carries_no_skip():
    result = _page("""
      const before = view();
      THEN.check = () => ({ phase: 'offer', version: '1.0.2', skipped: null, manual: true });
      buttons.check.click();
      await tick();
      const checked = view();
      THEN.check = () => ({ phase: 'offer', version: '1.0.3', skipped: null, manual: true });
      buttons.check.click();
      await tick();
      return { before, checked, newer: view(), actions };
    """, SKIPPED)
    assert result["before"]["dots"] == [False, False, False]
    assert result["before"]["skipped"] == "You skipped CartoVox 1.0.2."
    for key, version in (("checked", "1.0.2"), ("newer", "1.0.3")):
        shown = result[key]
        assert shown["dots"] == [True, True, True] and shown["skipped"] is None
        assert shown["palette"] == [["update:install", f"Update CartoVox to {version}"]]
        # A check is the author asking: no toast on top of Settings.
        assert shown["notices"] == []
    assert result["actions"] == ["check", "check"]


@needs_node
def test_a_ready_download_asks_to_restart_once_per_version():
    result = _page("""
      const first = view();
      buttons.check.click();
      await tick();
      const again = view();
      notices[0].children[0].click();
      await tick();
      return { first, again, actions };
    """, {**OFFER, "phase": "ready", "downloaded": True, "received": 100})
    first = result["first"]
    assert first["notices"] == [["CartoVox 1.0.2 is downloaded and ready.", "Restart to update"]]
    assert first["palette"] == [["update:install", "Restart to update"]]
    assert first["primary"] == ["Restart to update", "restart"]
    assert first["detail"] == "The verified update is ready."
    assert result["again"]["announced"] == 1
    assert result["actions"] == ["check", "restart"]


@needs_node
def test_a_download_shows_its_progress_on_the_title_line():
    result = _page("return view();", {**OFFER, "phase": "downloading", "received": 42}, title="shown")
    assert result["detail"] == "Downloading update… 42%" and result["primary"] is None
    assert result["dots"] == [True, True, True]


@needs_node
def test_a_browser_or_an_app_that_cannot_update_shows_nothing():
    result = _page("return { shown: view(), made: !!pill(), events: events.length };",
                   {"available": False})
    shown = result["shown"]
    assert result["made"] is False and result["events"] == 0
    assert shown["dots"] == [False, False, False] and shown["label"] == "App settings"
    assert shown["palette"] == [] and shown["notices"] == [] and shown["settings"] is None
