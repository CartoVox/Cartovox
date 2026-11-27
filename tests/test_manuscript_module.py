"""The Manuscript editor saves safely without a DOM and cleans up after itself."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def _run(script):
    module = (WEB / "manuscript.js").as_posix()
    source = textwrap.dedent(f"""
        const manuscript = require({json.dumps(module)});
        const result = (async () => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


# A tiny DOM: elements by id, remembering listeners and classes.
HARNESS = """
    const controls = new Map();
    const listeners = [];
    const handlers = new Map();
    function control(id) {
      if (!controls.has(id)) {
        const classes = new Set();
        controls.set(id, {
          id, value: '', textContent: '', innerHTML: '', disabled: false,
          dataset: {}, readOnly: false,
          classList: {
            toggle(name, force) { force ? classes.add(name) : classes.delete(name); },
            has(name) { return classes.has(name); },
          },
          querySelector() { return { textContent: '' }; },
          addEventListener(type, handler) {
            listeners.push(['add', id, type]);
            // Every listener on a control hears the event, as in a browser: two
            // modules both listen for clicks on the outline body.
            const key = id + ':' + type, before = handlers.get(key);
            handlers.set(key, before ? event => {
              const first = before(event), second = handler(event);
              return first?.then || second?.then ? Promise.all([first, second]) : second;
            } : handler);
          },
          removeEventListener(type, handler) { listeners.push(['remove', id, type]); },
        });
      }
      return controls.get(id);
    }
    const doc = {
      getElementById: control, visibilityState: 'visible',
      addEventListener(type) { listeners.push(['add', 'document', type]); },
      removeEventListener(type) { listeners.push(['remove', 'document', type]); },
    };
    const store = new Map();
    const storage = {
      getItem: key => (store.has(key) ? store.get(key) : null),
      setItem: (key, value) => store.set(key, String(value)),
      removeItem: key => store.delete(key),
    };
    const calls = [];
    const exportEvents = [];
    let beforePatch = async () => {};
    let beforeRead = async () => {};
    const server = { books: [], trash: [], chapter: { markdown: '', version: 'v1' },
                     search: { query: '', matches: 0, chapters: [] }, saveStatus: 200 };
    const fetch = async (url, options = {}) => {
      if (!options.method) await beforeRead(url);
      calls.push({ url, method: options.method || 'GET',
                   body: options.body ? JSON.parse(options.body) : null,
                   keepalive: Boolean(options.keepalive) });
      const json = body => ({ ok: true, status: 200, json: async () => body });
      if (url.endsWith('/manuscript') && !options.method) {
        return json({ books: server.books, trash: server.trash });
      }
      if (url.includes('/manuscript/search')) return json(server.search);
      if (url.includes('/manuscript/chapter')) {
        return json({ book: 'Book', chapter: new URL(url, 'http://atlas').searchParams.get('chapter'), title: 'One', status: 'draft',
                      target_words: 0, updated_at: 1, history: [],
                      markdown: server.chapter.markdown, version: server.chapter.version });
      }
      if (options.method === 'PATCH') {
        const body = JSON.parse(options.body);
        await beforePatch(body);
        if (body.action === 'move_scene') {
          server.chapter = { markdown: server.moved || '', version: 'v-moved' };
          return json({ moved: { markdown: server.chapter.markdown, version: 'v-moved', words: 0, updated_at: 9,
                                 scenes: [{ id: 's1', title: 'Moved', pov: '', location: '', when: '', summary: '', words: 2, index: 0 }] },
                        manuscript: { books: server.books } });
        }
        if (body.action === 'save_chapter') {
          if (server.saveStatus === 409) {
            return { ok: false, status: 409, json: async () => ({
              error: 'changed', conflict: { markdown: 'Theirs', version: 'v9', words: 1 } }) };
          }
          if (server.saveStatus !== 200) {
            return { ok: false, status: server.saveStatus, json: async () => ({ error: 'disk full' }) };
          }
          server.chapter = { markdown: body.markdown, version: 'v' + (calls.length + 1) };
          return json({ saved: { version: server.chapter.version, words: 2, updated_at: 5 },
                        manuscript: { books: server.books } });
        }
        return json({ book: server.books[0], manuscript: { books: server.books } });
      }
      return json({});
    };
    const timers = [];
    const controller = manuscript.create({
      document: doc, state, fetch, storage,
      openExternal: (url, target) => exportEvents.push({ url, target, text: server.chapter.markdown }),
      requestConfirmation: async () => confirmAnswer,
      requestTextInput: async () => 'Typed',
      announceInteraction: (...args) => announcements.push(args),
      setTimeout: (callback, delay) => { timers.push({ callback, delay }); return timers.length; },
      clearTimeout: id => { if (timers[id - 1]) timers[id - 1].cleared = true; },
      now: () => 1000,
    });
    async function runTimers() {
      const pending = timers.filter(t => !t.cleared && !t.ran);
      for (const t of pending) { t.ran = true; await t.callback(); }
    }
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_word_count_and_draft_keys_are_stable():
    result = _run("""
        return {
          empty: manuscript.wordCount(''),
          words: manuscript.wordCount("It's a well-known road — naïve café."),
          markdown: manuscript.wordCount('# Heading\\n\\nTwo *words*.'),
          key: manuscript.draftKey('w1', 'Book', 'One'),
          delay: manuscript.AUTOSAVE_DELAY_MS,
        };
    """)
    assert result == {
        "empty": 0, "words": 6, "markdown": 3,
        "key": "cartovox.manuscriptDraft.v1:w1/Book/One", "delay": 1500,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_scene_outline_and_literal_replace_are_predictable():
    result = _run("""
        return {
          outline: manuscript.chapterOutline('# Chapter\\n\\n## Arrival\\nText\\n### The bargain ###\\n\\nNot a # heading'),
          replaced: manuscript.replaceAllLiteral('rain Rain rain', 'rain', 'snow'),
          empty: manuscript.replaceAllLiteral('keep', '', 'x'),
          links: manuscript.chapterLinks('[[Mara]] and [[cities/Salt Gate|the gate]] then [[mara]] ![[01_relief.png]]'),
        };
    """)
    assert result == {
        "outline": [
            {"level": 2, "title": "Arrival", "line": 3},
            {"level": 3, "title": "The bargain", "line": 5},
        ],
        "replaced": {"text": "snow Rain snow", "count": 2},
        "empty": {"text": "keep", "count": 0},
        "links": ["Mara", "cities/Salt Gate"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_lifecycle_registers_once_and_dispose_removes_everything():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = {}; const controller") + """
        controller.init();
        controller.init();
        const added = listeners.filter(row => row[0] === 'add').length;
        controller.dispose();
        controller.dispose();
        const removed = listeners.filter(row => row[0] === 'remove').length;
        return { added, removed, ids: Object.keys(controller.ids).length };
    """)
    assert result["added"] > 10
    assert result["added"] == result["removed"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_typing_mirrors_a_draft_then_idle_autosave_clears_it():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        controller.init();
        await controller.load();
        const opened = { chapter: controller.view.chapter.chapter, status: controller.view.status };
        controller.onInput({ target: { value: 'Hello road' } });
        const draftKey = manuscript.draftKey('w1', 'Book', 'One');
        const draftWhileTyping = JSON.parse(store.get(draftKey));
        const statusWhileTyping = controller.view.status;
        const saveButtonEnabled = !control('manuscript-save').disabled;
        await runTimers();
        const save = calls.find(row => row.body && row.body.action === 'save_chapter');
        return {
          opened, draftWhileTyping, statusWhileTyping, saveButtonEnabled,
          saveBody: save && save.body, draftAfter: store.has(draftKey),
          statusAfter: controller.view.status, version: controller.view.version,
          dirty: controller.isDirty(), words: control('manuscript-words').textContent,
          statusText: control('manuscript-status').textContent,
        };
    """)
    assert result["opened"] == {"chapter": "One", "status": "saved"}
    assert result["draftWhileTyping"] == {"text": "Hello road", "version": "v1", "at": 1000}
    assert result["statusWhileTyping"] == "unsaved"
    assert result["saveButtonEnabled"] is True
    assert result["saveBody"] == {
        "action": "save_chapter", "book": "Book", "chapter": "One",
        "markdown": "Hello road", "base_version": "v1",
    }
    assert result["draftAfter"] is False
    assert result["statusAfter"] == "saved"
    assert result["dirty"] is False
    assert result["words"] == "2 words"
    assert result["statusText"] == "Saved with this book"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_stale_save_shows_conflict_and_keep_mine_forces_with_current_version():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        controller.init();
        await controller.load();
        controller.onInput({ target: { value: 'Mine' } });
        server.saveStatus = 409;
        await controller.flush();
        const conflict = {
          status: controller.view.status, readOnly: control('manuscript-editor').readOnly,
          hidden: control('manuscript-conflict').classList.has('hidden'),
          announced: announcements.map(row => row[1]),
          draftKept: store.has(manuscript.draftKey('w1', 'Book', 'One')),
        };
        server.saveStatus = 200;
        await controller.keepMine();
        const forced = calls.filter(row => row.body && row.body.action === 'save_chapter').pop().body;
        return { conflict, forced, after: controller.view.status, text: controller.view.text };
    """)
    assert result["conflict"] == {
        "status": "conflict", "readOnly": True, "hidden": False,
        "announced": ["Chapter changed elsewhere"], "draftKept": True,
    }
    assert result["forced"]["base_version"] == "v9"
    assert result["forced"]["markdown"] == "Mine"
    assert result["after"] == "saved"
    assert result["text"] == "Mine"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_take_theirs_discards_the_draft_and_failed_saves_keep_it():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        controller.init();
        await controller.load();
        controller.onInput({ target: { value: 'Mine' } });
        server.saveStatus = 409;
        await controller.flush();
        controller.takeTheirs();
        const theirs = { text: controller.view.text, version: controller.view.version,
                         status: controller.view.status,
                         draft: store.has(manuscript.draftKey('w1', 'Book', 'One')) };
        server.saveStatus = 500;
        controller.onInput({ target: { value: 'Again' } });
        await controller.flush();
        const failed = { status: controller.view.status,
                         detail: control('manuscript-status').textContent,
                         draft: JSON.parse(store.get(manuscript.draftKey('w1', 'Book', 'One'))).text };
        return { theirs, failed };
    """)
    assert result["theirs"] == {"text": "Theirs", "version": "v9", "status": "saved", "draft": False}
    assert result["failed"] == {"status": "error", "detail": "Not saved · disk full", "draft": "Again"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_unsaved_draft_is_offered_when_the_chapter_reopens():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = true; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        server.chapter = { markdown: 'Saved text', version: 'v1' };
        store.set(manuscript.draftKey('w1', 'Book', 'One'),
                  JSON.stringify({ text: 'Recovered draft', version: 'v1', at: 1 }));
        controller.init();
        await controller.load();
        const restored = { text: controller.view.text, status: controller.view.status,
                           editor: control('manuscript-editor').value };
        await runTimers();
        const saved = calls.filter(row => row.body && row.body.action === 'save_chapter').pop().body;
        confirmAnswer = false;
        store.set(manuscript.draftKey('w1', 'Book', 'One'),
                  JSON.stringify({ text: 'Declined draft', version: 'v1', at: 1 }));
        await controller.openChapter('Book', 'One');
        return { restored, saved: saved.markdown,
                 declined: { text: controller.view.text,
                             draft: store.has(manuscript.draftKey('w1', 'Book', 'One')) } };
    """)
    assert result["restored"] == {"text": "Recovered draft", "status": "unsaved", "editor": "Recovered draft"}
    assert result["saved"] == "Recovered draft"
    assert result["declined"]["draft"] is False
    assert result["declined"]["text"] == "Recovered draft"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_no_world_renders_the_empty_state_and_nothing_is_fetched():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: null }; const controller") + """
        controller.init();
        await controller.load();
        return { calls: calls.length, empty: control('manuscript-empty').classList.has('hidden'),
                 workspace: control('manuscript-workspace').classList.has('hidden'),
                 newBook: control('manuscript-new-book').disabled,
                 importWriting: control('manuscript-import-writing').disabled };
    """)
    assert result == {"calls": 0, "empty": False, "workspace": True,
                      "newBook": True, "importWriting": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_empty_desk_names_the_missing_step_and_presses_the_real_button():
    """Delta V5: the empty Manuscript shows a sample page beside one action.

    The action is never a second implementation: with no world it opens the
    Library, with no book it presses the column's own New book button, and
    with a book it presses Add chapter.
    """
    result = _run(HARNESS.replace(
        "const controller", "let confirmAnswer = false; const announcements = []; "
        "const state = { activeWorldId: null }; const tabs = []; const controller").replace(
        "now: () => 1000,", "now: () => 1000, switchTab: tab => tabs.push(tab),") + """
        const parts = {};
        const empty = control('manuscript-empty');
        empty.querySelector = selector => parts[selector] ||= {
          textContent: '', attrs: {},
          setAttribute(name, value) { this.attrs[name] = value; },
          getAttribute(name) { return this.attrs[name]; },
          closest() { return this; },
        };
        const pressed = [];
        control('manuscript-new-book').click = () => pressed.push('new-book');
        control('manuscript-new-chapter').click = () => pressed.push('new-chapter');
        controller.init();
        await controller.load();
        const action = () => parts['[data-manuscript-empty-action]'];
        const seen = [];
        const look = () => seen.push({
          title: parts['.manuscript-empty-title'].textContent,
          label: action().textContent,
          action: action().getAttribute('data-manuscript-empty-action'),
        });
        look();
        handlers.get('manuscript-empty:click')({ target: action() });
        state.activeWorldId = 'w1';
        server.books = [];
        await controller.load();
        look();
        handlers.get('manuscript-empty:click')({ target: action() });
        return { seen, tabs, pressed };
    """)
    assert result["seen"][0] == {"title": "Write inside your world",
                                 "label": "Open the Library", "action": "library"}
    assert result["tabs"] == ["archive"]
    assert result["seen"][1]["action"] in ("new-book", "new-chapter")
    assert result["pressed"] == [result["seen"][1]["action"]]
    markup = INDEX[INDEX.index('id="manuscript-empty"'):]
    markup = markup[:markup.index('id="manuscript-workspace"')]
    assert 'class="manuscript-empty-sample" aria-hidden="true"' in markup
    assert "data-manuscript-empty-action" in markup


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_primary_action_follows_where_the_author_is():
    """Delta V5 design audit: emphasis follows the state.

    The controller names the state on the tab (`data-write-state`) for the
    Write shell, and the empty desk's one brass action follows it: with
    chapters but none open it resumes the chapter last written rather than
    offering to add another.
    """
    result = _run(HARNESS.replace(
        "const controller", "let confirmAnswer = false; const announcements = []; "
        "const state = { activeWorldId: null }; const controller") + """
        const parts = {};
        const empty = control('manuscript-empty');
        empty.querySelector = selector => parts[selector] ||= {
          textContent: '', attrs: {},
          setAttribute(name, value) { this.attrs[name] = value; },
          getAttribute(name) { return this.attrs[name]; },
          closest() { return this; },
        };
        const tab = control('tab-manuscript');
        const action = () => parts['[data-manuscript-empty-action]'];
        const seen = [];
        controller.init();
        await controller.load();
        seen.push([tab.dataset.writeState, controller.writeState()]);
        state.activeWorldId = 'w1';
        server.books = [];
        await controller.load();
        seen.push([tab.dataset.writeState, action().getAttribute('data-manuscript-empty-action')]);
        // A new book has no chapter to choose; the step is its first.
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0, chapters: [] }];
        await controller.load({ force: true });
        seen.push([tab.dataset.writeState, action().getAttribute('data-manuscript-empty-action'),
                   parts['.manuscript-empty-title'].textContent]);
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 },
                     { file: 'Two', title: 'The ford', status: 'draft', words: 0, target_words: 0 }] }];
        await controller.load({ force: true });
        seen.push([tab.dataset.writeState, controller.view.chapter?.chapter]);
        // The author was last in chapter Two; nothing is open now.
        await controller.openChapter('Book', 'Two');
        controller.view.chapter = null;
        controller.render();
        seen.push([tab.dataset.writeState, action().getAttribute('data-manuscript-empty-action'),
                   action().textContent, parts['.manuscript-empty-title'].textContent]);
        handlers.get('manuscript-empty:click')({ target: action() });
        for (let i = 0; i < 5; i += 1) await new Promise(resolve => setTimeout(resolve, 0));
        seen.push([tab.dataset.writeState, controller.view.chapter?.chapter]);
        return seen;
    """)
    assert result[0] == ["no-world", "no-world"]
    assert result[1] == ["no-book", "new-book"]
    assert result[2] == ["no-chapter", "new-chapter", "Begin the first chapter"]
    assert result[3] == ["writing", "One"]
    assert result[4] == ["no-chapter", "resume", "Resume “The ford”", "Pick up where you left off"]
    assert result[5] == ["writing", "Two"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_empty_manuscript_can_import_a_whole_book_without_setup():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [];
        controller.init();
        await controller.load();
        return {
          importWriting: control('manuscript-import-writing').disabled,
          newChapter: control('manuscript-new-chapter').disabled,
        };
    """)
    assert result == {"importWriting": False, "newChapter": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_planning_search_replace_scene_and_style_share_the_open_chapter():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 4, target_words: 1000,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 4,
                       target_words: 1000, synopsis: '', pov: '', setting: '', notes: '', labels: [] }] }];
        server.chapter = { markdown: 'Rain came. Rain stayed.', version: 'v1' };
        server.search = { query: 'Mara', matches: 2, chapters: [
          { file: 'One', title: 'One', matches: 2, excerpt: 'Mara crossed the gate.' } ] };
        controller.init();
        await controller.load();
        control('manuscript-plan-pov').value = 'Mara';
        control('manuscript-plan-setting').value = 'Salt Gate';
        control('manuscript-plan-labels').value = 'Act I, reveal';
        control('manuscript-plan-synopsis').value = 'The gate opens.';
        control('manuscript-plan-notes').value = 'Check the tide.';
        await controller.saveChapterDetails();
        const detailCall = calls.filter(row => row.body?.action === 'set_details').pop().body;
        const found = await controller.searchBook('Mara');
        control('manuscript-replace-find').value = 'Rain';
        control('manuscript-replace-with').value = 'Snow';
        const replacements = controller.replaceAllInChapter();
        await controller.newScene();
        controller.setSideTab('style');
        controller.setEditorZoom(150);
        return {
          details: detailCall.details, found: found.matches,
          searchMarkup: control('manuscript-search-results').innerHTML,
          replacements, text: controller.view.text,
          outline: manuscript.chapterOutline(controller.view.text),
          scenes: manuscript.chapterScenes(controller.view.text),
          sceneId: controller.view.sceneId, sceneList: control('manuscript-scenes-list').innerHTML,
          styleOpen: controller.view.sideOpen && controller.view.sideTab === 'style',
          zoom: controller.view.zoom, savedZoom: store.get(manuscript.ZOOM_KEY),
          session: control('manuscript-session').textContent,
        };
    """)
    assert result["details"] == {
        "pov": "Mara", "setting": "Salt Gate", "labels": ["Act I", "reveal"],
        "synopsis": "The gate opens.", "notes": "Check the tide.", "part": "",
    }
    assert result["found"] == 2 and 'data-search-chapter="One"' in result["searchMarkup"]
    assert result["replacements"] == 2
    assert result["text"] == "Snow came. Snow stayed.\n\n<!-- atlas:scene id=s1 -->\n\n"
    assert result["outline"] == []
    assert [(row["id"], row["words"]) for row in result["scenes"]] == [("open", 4), ("s1", 0)]
    assert result["sceneId"] == "s1" and "Scene 2" in result["sceneList"]
    assert result["styleOpen"] is True
    assert result["zoom"] == 150 and result["savedZoom"] == "150"
    assert result["session"] == ""


def test_every_full_page_view_of_the_book_leaves_the_same_way():
    """Read, insights, compare and outline each take over the whole page.

    Each one needs an exit that reads as an exit: first in its bar, carrying
    an arrow, and bordered so it is not mistaken for one of the options
    standing beside it — which is what happened in Insights, where "Back to
    writing" sat flush against the Chapter/Book/Series buttons.
    """
    for view in ("read", "insights", "diff", "outline"):
        button = f'id="manuscript-{view}-close"'
        assert button in INDEX, view
        start = INDEX.index(button)
        markup = INDEX[start:INDEX.index("</button>", start)]
        assert "manuscript-view-back" in markup, view
        assert 'class="manuscript-view-back-mark" aria-hidden="true">←' in markup, view
        assert markup.endswith("Back to writing"), view
        # The exit comes before the view's own controls.
        bar = INDEX.rindex(f'class="manuscript-{view}-bar"', 0, start)
        assert INDEX.count("<button", bar, INDEX.rindex("<button", 0, start)) == 0, view


def test_manuscript_markup_carries_every_controller_id_and_a_live_status():
    ids = (
        "manuscript-book-select", "manuscript-new-book", "manuscript-rename-book",
        "manuscript-delete-book", "manuscript-book-words", "manuscript-chapter-list",
        "manuscript-new-chapter", "manuscript-empty", "manuscript-workspace",
        "manuscript-title", "manuscript-editor", "manuscript-status",
        "manuscript-words", "manuscript-chapter-status", "manuscript-target",
        "manuscript-move-up", "manuscript-move-down", "manuscript-rename-chapter",
        "manuscript-delete-chapter", "manuscript-save", "manuscript-history",
        "manuscript-conflict", "manuscript-conflict-text",
        "manuscript-conflict-keep-mine", "manuscript-conflict-take-theirs",
        "manuscript-layout", "manuscript-side-tabs",
        "manuscript-side-plan", "manuscript-side-find",
        "manuscript-side-trash", "manuscript-trash-list", "manuscript-trash-empty",
        "manuscript-book-search",
        "manuscript-replace-all", "manuscript-new-scene", "manuscript-duplicate-chapter",
        "manuscript-side-insert",
        "manuscript-zoom-out", "manuscript-zoom-value", "manuscript-zoom-in",
        "manuscript-zoom-reset",
    )
    for control in ids:
        assert f'id="{control}"' in INDEX, control
    assert 'id="manuscript-status" role="status"' in INDEX
    assert 'data-workspace="write" data-tab="manuscript"' in INDEX
    assert 'data-collapse-icon-only="true"' in INDEX
    assert 'id="manuscript-focus"' not in INDEX


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_server_without_the_routes_is_named_instead_of_a_shrug():
    result = _run("""
        const announcements = [];
        const controller = manuscript.create({
          document: { getElementById: () => null },
          state: { activeWorldId: 'w1' },
          fetch: async () => ({ ok: false, status: 404, json: async () => { throw new Error('html'); } }),
          requestTextInput: async () => 'Book',
          announceInteraction: (...args) => announcements.push(args),
        });
        controller.view.worldId = 'w1';
        await controller.newBook();
        return announcements;
    """)
    assert result == [[
        "failed", "Manuscript change not applied",
        "The running CartoVox server does not know the Manuscript routes. "
        "Restart CartoVox and try again.",
    ]]


# --------------------------------------------------------------------------
# Phase 2: editor kit, link completion, world panel
# --------------------------------------------------------------------------

KIT = (WEB / "vendor" / "atlas-editor.min.js").as_posix()


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_editor_kit_round_trips_wiki_links_emphasis_and_embeds():
    result = _run(f"""
        const kit = require({json.dumps(KIT)});
        const md = '# One\\n\\nOut of [[Harrowgate]] ran *north* into the **rain**.\\n\\n<!-- atlas:scene id=s2 -->\\n\\nSee [[lands/Mithiath (phys_0035)|Mithiath]] and ![[map.png]] here.\\n\\n> quote';
        const doc = kit.parseMarkdown(md);
        const links = [];
        doc.descendants(node => {{ if (['wikilink', 'embed', 'scene_break'].includes(node.type.name)) links.push({{ ...node.attrs, kind: node.type.name }}); }});
        return {{ out: kit.serializeMarkdown(doc), links, text: doc.textContent,
                 label: kit.wikilinkLabel({{ target: 'lands/X (phys_1)', alias: null }}),
                 split: kit.splitWikilink(' a/b | Alias ') }};
    """)
    assert result["out"] == (
        "# One\n\nOut of [[Harrowgate]] ran *north* into the **rain**.\n\n<!-- atlas:scene id=s2 -->\n\n"
        "See [[lands/Mithiath (phys_0035)|Mithiath]] and ![[map.png]] here.\n\n> quote")
    assert result["links"] == [
        {"target": "Harrowgate", "alias": None, "kind": "wikilink"},
        {"id": "s2", "kind": "scene_break"},
        {"target": "lands/Mithiath (phys_0035)", "alias": "Mithiath", "kind": "wikilink"},
        {"target": "map.png", "alias": None, "kind": "embed"},
    ]
    assert "[[Harrowgate]]" in result["text"]
    assert result["label"] == "X (phys_1)"
    assert result["split"] == {"target": "a/b", "alias": "Alias"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_editor_kit_layout_hint_reaches_a_paragraph_after_a_reference_definition():
    # markdown-it 15 keeps reference definitions in the token stream until a
    # later core rule strips them; the hint must still land on the paragraph.
    result = _run(f"""
        const kit = require({json.dumps(KIT)});
        const doc = kit.parseMarkdown('<!-- atlas:layout align=right indent=1 -->\\n[ref]: http://example.com\\nAfter.\\n\\nUses [it][ref].');
        return {{ attrs: doc.firstChild.attrs, out: kit.serializeMarkdown(doc) }};
    """)
    assert result["attrs"] == {"align": "right", "indent": 1, "style": None, "suggest": None}
    assert result["out"] == (
        "<!-- atlas:layout align=right indent=1 -->\nAfter.\n\nUses [it](http://example.com).")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_link_query_ranking_and_target_resolution_are_pure():
    result = _run("""
        const targets = [
          { title: 'Mithiath (phys_0035)', path: 'codex/_generated/lands/Mithiath (phys_0035).md', kind: 'lands', label: 'Natural region' },
          { title: 'Baraziath', path: 'codex/_generated/cities/Baraziath.md', kind: 'cities', label: 'City' },
          { title: 'Beorrik', path: 'codex/_generated/realms/Beorrik.md', kind: 'realms', label: 'Realm' },
          { title: 'Ideas', path: 'codex/My notes/Ideas.md', kind: 'My notes', label: 'My Notes' },
          { title: 'Abar', path: 'codex/_generated/cultures/Abar.md', kind: 'cultures', label: 'Culture' },
        ];
        return {
          query: manuscript.linkQueryBefore('The road out of [[Bar'),
          noQuery: manuscript.linkQueryBefore('closed [[Harrowgate]] link'),
          leaf: manuscript.linkQueryBefore('a ￼ then [[x'),
          bar: manuscript.filterLinkTargets(targets, 'bar').map(r => r.title),
          empty: manuscript.filterLinkTargets(targets, '', 3).map(r => r.title),
          // A region world's own towns lead, the towns before the hamlets.
          region: manuscript.filterLinkTargets([...targets,
            { title: 'Barrowby', path: '', kind: 'regionplaces', label: 'Hamlet', rank: 4 },
            { title: 'Barford', path: '', kind: 'regionplaces', label: 'Town', rank: 2 }],
            'bar').map(r => r.title),
          brith: manuscript.filterLinkTargets([
            { title: 'Narabrithas', kind: 'realms' },
            { title: 'Barony of Brithath', kind: 'divisions' },
            { title: 'Overview', display_title: 'Brithiath', kind: 'world' },
          ], 'brith').map(row => row.display_title || row.title),
          world: manuscript.resolveLinkTarget([
            { title: 'Overview', path: 'codex/Overview.md' },
            { title: 'Overview', display_title: 'Brithiath', path: 'codex/_generated/Overview.md' },
          ], 'codex/_generated/Overview|Brithiath').display_title,
          byTitle: manuscript.resolveLinkTarget(targets, 'baraziath').path,
          byPath: manuscript.resolveLinkTarget(targets, 'lands/Mithiath (phys_0035)').title,
          byFolderless: manuscript.resolveLinkTarget(targets, 'My notes/Ideas').title,
          aliased: manuscript.resolveLinkTarget(targets, 'lands/Mithiath (phys_0035)|Mithiath').title,
          heading: manuscript.resolveLinkTarget(targets, 'Beorrik#Rulers').title,
          missing: manuscript.resolveLinkTarget(targets, 'Nowhere'),
          encoded: manuscript.encodePath('codex/_generated/lands/Mithiath (phys_0035).md'),
          // Prose and the menu show a region's name, not its page's id.
          named: targets.map(row => manuscript.linkTargetName(row.title)),
          // A page filed without its apostrophe is found by the name typed with one.
          apostrophe: ["Aeledor's", 'Aeledor’s', 'Aeledors'].map(query => manuscript.filterLinkTargets([
            { title: 'Aeledors Watch', display_title: "Aeledor's Watch", kind: 'cities' },
            { title: 'Abar', kind: 'cities' }], query).map(row => row.title)),
        };
    """)
    assert result["query"] == {"query": "Bar", "length": 5}
    assert result["noQuery"] is None
    assert result["leaf"] == {"query": "x", "length": 3}
    assert result["bar"] == ["Baraziath", "Abar"]
    assert result["empty"] == ["Beorrik", "Baraziath", "Abar"]
    assert result["region"] == ["Barford", "Barrowby", "Baraziath", "Abar"]
    assert result["brith"] == ["Brithiath", "Barony of Brithath", "Narabrithas"]
    assert result["world"] == "Brithiath"
    assert result["byTitle"] == "codex/_generated/cities/Baraziath.md"
    assert result["byPath"] == "Mithiath (phys_0035)"
    assert result["byFolderless"] == "Ideas"
    assert result["aliased"] == "Mithiath (phys_0035)"
    assert result["heading"] == "Beorrik"
    assert result["missing"] is None
    assert result["encoded"] == "codex/_generated/lands/Mithiath%20(phys_0035).md"
    assert result["named"] == ["Mithiath", "Baraziath", "Beorrik", "Ideas", "Abar"]
    assert result["apostrophe"] == [["Aeledors Watch"]] * 3


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_world_panel_opens_a_vault_page_and_names_a_missing_one():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        const rendered = [];
        const panelController = manuscript.create({
          document: doc, state, storage,
          fetch: async (url, options = {}) => {
            calls.push({ url });
            if (url.endsWith('/manuscript/links')) {
              return { ok: true, status: 200, json: async () => ({ targets: [
                { title: 'Baraziath', path: 'codex/_generated/cities/Baraziath.md', kind: 'cities', label: 'City' } ] }) };
            }
            if (url.includes('/file/')) {
              return { ok: true, status: 200, text: async () => '# Baraziath\\n\\nA port.' };
            }
            return fetch(url, options);
          },
          renderMarkdown: (target, markdown) => { rendered.push(markdown); target.textContent = 'rendered'; },
          editorKit: null,
        });
        panelController.view.worldId = 'w1';
        panelController.init();
        const page = await panelController.openLinkTarget('baraziath', { reveal: true });
        const shown = {
          title: control('manuscript-side-title').textContent,
          kind: control('manuscript-side-kind').textContent,
          body: control('manuscript-side-body').textContent,
          sideHidden: control('manuscript-side').classList.has('hidden'),
          openDisabled: control('manuscript-side-open').disabled,
          fileUrl: calls.find(row => row.url.includes('/file/')).url,
        };
        const missing = await panelController.openLinkTarget('Nowhere');
        return { page: page.title, shown, rendered, missingKind: control('manuscript-side-kind').textContent,
                 missingDisabled: control('manuscript-side-open').disabled, missing: missing.missing,
                 sideStored: store.get(manuscript.SIDE_KEY) };
    """)
    assert result["page"] == "Baraziath"
    assert result["shown"] == {
        "title": "Baraziath", "kind": "City", "body": "rendered", "sideHidden": False,
        "openDisabled": False,
        "fileUrl": "/api/worlds/w1/file/codex/_generated/cities/Baraziath.md",
    }
    assert result["rendered"] == ["# Baraziath\n\nA port."]
    assert result["missingKind"] == "No page in the vault yet"
    assert result["missingDisabled"] is True and result["missing"] is True
    assert result.get("sideStored") in (None, "open") or json.loads(result["sideStored"])["open"] is True


@pytest.mark.parametrize('guard', ['', 'conflict', 'draftBusy'])
def test_world_dossier_without_page_inserts_saves_and_reopens_a_link(guard):
    harness = HARNESS.replace('return json({});', """
      if(url.endsWith('/manuscript/links'))return json({targets:[]});
      if(url.endsWith('/gazetteer'))return json({entries:[{id:'coasts:F1',kind:'coasts',
        group:'waters',name:'Aghlun Fjords',subtitle:'Fjord',page:null,search:'aghlun fjords'}]});
      if(url.includes('/gazetteer/entry'))return json({id:'coasts:F1',kind:'coasts',
        kind_label:'Coastal landform',name:'Aghlun Fjords',pages:[],sections:[]});
      return json({});
    """)
    result = _run("const state={activeWorldId:'w1'},announcements=[];let confirmAnswer=false;" + harness + """
      server.books=[{id:'Book',title:'Book',chapters:[{file:'One',title:'One'}]}];
      controller.init();await controller.load();
      await controller.openGazetteerEntry('coasts:F1',{reveal:true});
      const missing=controller.view.sidePage.missing;
      if(GUARD)controller.view[GUARD]=true;
      controller.render();const disabled=control('manuscript-side-insert').disabled;
      handlers.get('manuscript-side-insert:click')();
      const guarded=controller.view.text;
      if(GUARD){controller.view[GUARD]=false;controller.render();
        handlers.get('manuscript-side-insert:click')();}
      await controller.save();
      await controller.load({force:true});
      await controller.openLinkTarget('Aghlun Fjords',{reveal:true});
      return {missing,disabled,guarded,saved:server.chapter.markdown,text:controller.view.text,
        dossier:controller.view.sideDossier.id,fileReads:calls.filter(r=>r.url.includes('/file/')).length};
    """.replace('GUARD', json.dumps(guard)))
    assert result['missing'] is True and result['disabled'] is bool(guard)
    if guard:
        assert result['guarded'] == ''
    assert result['saved'] == result['text'] == '[[Aghlun Fjords]]'
    assert result['dossier'] == 'coasts:F1' and result['fileReads'] == 0


def test_world_references_work_when_write_scripts_load_before_world_scripts():
    result = _run("""
      const fs=require('fs'),vm=require('vm'),path=require('path');
      const web=path.dirname(require.resolve(MODULE));
      const sandbox={AtlasManuscriptText:require(path.join(web,'manuscript-text.js'))};
      vm.runInNewContext(fs.readFileSync(path.join(web,'manuscript-world.js'),'utf8'),sandbox);
      const index={entries:[{id:'coasts:F1',name:'Aghlun Fjords',kind:'coasts',
        feature_kind:'fjord',search:'aghlun fjords'}]};
      const before=sandbox.AtlasManuscriptWorld.gazetteerIdFor(index,'Aghlun Fjords');
      sandbox.AtlasGazetteer=require(path.join(web,'gazetteer.js'));
      return {before,id:sandbox.AtlasManuscriptWorld.gazetteerIdFor(index,'Aghlun Fjords'),
        rows:sandbox.AtlasManuscriptWorld.searchWorld(index,[],'fjord').map(r=>r.title)};
    """.replace('MODULE', json.dumps(str(WEB / 'manuscript.js'))))
    assert result == {'before': None, 'id': 'coasts:F1', 'rows': ['Aghlun Fjords']}


def test_phase_two_markup_carries_the_editor_mount_menu_and_panel():
    for control in (
        "manuscript-editor-mount", "manuscript-editor-pane", "manuscript-format",
        "manuscript-link-menu", "manuscript-side-tabs", "manuscript-side",
        "manuscript-side-search", "manuscript-side-results", "manuscript-side-article",
        "manuscript-side-title", "manuscript-side-kind", "manuscript-side-open",
        "manuscript-side-body", "manuscript-side-empty", "manuscript-main",
        "manuscript-import-writing", "manuscript-import-book",
        "manuscript-import-file", "manuscript-import-status",
    ):
        assert f'id="{control}"' in INDEX, control
    for name in ("bold", "italic", "heading", "quote", "list", "break", "link", "undo", "redo"):
        assert f'data-format="{name}"' in INDEX, name
    bundle = (WEB / "vendor" / "atlas-editor.min.js").read_text(encoding="utf-8")
    assert bundle.startswith("/*! CartoVox manuscript editor kit.")
    assert "eval(" not in bundle and "new Function(" not in bundle


# --------------------------------------------------------------------------
# Phase 3: typesetting, read view, figures


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('blocked', ['conflict', 'draftBusy'])
def test_source_map_insertion_respects_chapter_write_guards(blocked):
    result = _run("const state={activeWorldId:'w1'}, announcements=[]; let confirmAnswer=false;" + HARNESS + """
        server.books=[{id:'Book',title:'Book',chapters:[{file:'One',title:'One'}]}];
        server.chapter.markdown='Existing table source.';
        controller.init(); await controller.load();
        controller.view.figures=[{path:'01_relief.png',label:'Relief'}];
        controller.view.BLOCKED=true; controller.render();
        const disabled=control('manuscript-figure').disabled;
        handlers.get('manuscript-figure:change')({target:{value:'01_relief.png'}});
        controller.insertFigure('01_relief.png');
        const untouched=controller.view.text;
        controller.view.BLOCKED=false; controller.render();
        handlers.get('manuscript-figure:change')({target:{value:'01_relief.png'}});
        return {disabled, untouched, enabled:!control('manuscript-figure').disabled, text:controller.view.text};
    """.replace('BLOCKED', blocked))
    assert result == {'disabled': True, 'untouched':'Existing table source.', 'enabled':True,
                      'text':'Existing table source.![[01_relief.png|Relief]]'}
# --------------------------------------------------------------------------

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_typesetting_helpers_are_pure_and_bounded():
    result = _run("""
        return {
          defaults: manuscript.styleToCss({}),
          palatino: manuscript.styleToCss({ font: 'palatino', heading_font: 'serif', font_size: 40, line_height: '2', measure: 'full', paragraphs: 'spaced' }),
          sizes: Object.keys(manuscript.PAGE_SIZES),
          numbered: manuscript.chapterHeading({ title: 'The Road' }, 2, { chapter_numbers: true }),
          prologue: manuscript.chapterHeading({ title: 'Prologue: Dust' }, 0, { chapter_numbers: true }),
          plain: manuscript.chapterHeading({ title: 'The Road' }, 2, { chapter_numbers: false }),
          figure: [manuscript.isFigurePath('01_relief.png'), manuscript.isFigurePath('plates/00-world.png'),
                   manuscript.isFigurePath('city_plans/C1-zhargundbar.png'), manuscript.isFigurePath('../secret.png'),
                   manuscript.isFigurePath('codex/x.md')],
          src: manuscript.figureSrc('w 1', 'plates/00-world.png'),
          badSrc: manuscript.figureSrc('w1', 'secret/x.png'),
          embeds: manuscript.figureEmbeds('Text ![[01_relief.png|The land]] more ![[secret/x.png]] end.'),
        };
    """)
    assert result["defaults"]["size"] == "17px"
    assert result["defaults"]["indent"] is False and result["defaults"]["gap"] is True
    assert result["defaults"]["pageMargin"] == 72
    assert "Georgia" in result["defaults"]["font"]
    assert result["defaults"]["measure"] == "680px"
    assert result["palatino"]["size"] == "26px"
    assert "Palatino" in result["palatino"]["font"] and "Palatino" in result["palatino"]["headingFont"]
    assert result["palatino"] == {**result["palatino"], "lineHeight": "2", "measure": "none", "indent": False, "gap": True}
    assert result["sizes"][:3] == ["letter", "a4", "trade"] and "5x8" in result["sizes"]
    assert result["numbered"] == "Chapter 3: The Road"
    assert result["prologue"] == "Prologue: Dust"
    assert result["plain"] == "The Road"
    assert result["figure"] == [True, True, True, False, False]
    assert result["src"] == "/api/worlds/w%201/file/plates/00-world.png"
    assert result["badSrc"] is None
    assert result["embeds"]["figures"] == [{"path": "01_relief.png", "caption": "The land", "width": 100, "align": "center"}]
    assert "%%ATLASFIG0%%" in result["embeds"]["text"]
    assert "![[secret/x.png]]" in result["embeds"]["text"]


def test_phase_three_markup_carries_the_read_view_style_form_and_checks():
    for control in (
        "manuscript-read-toggle", "manuscript-export", "manuscript-figure", "manuscript-read",
        "manuscript-read-close", "manuscript-read-print", "manuscript-read-info", "manuscript-read-pages",
        "manuscript-side-tabs", "manuscript-side-world", "manuscript-side-style", "manuscript-side-checks",
        "manuscript-style-size-value", "manuscript-checks-run", "manuscript-checks-body",
    ):
        assert f'id="{control}"' in INDEX, control
    for key in ("author", "subtitle", "font", "heading_font", "font_size", "line_height", "measure",
                "paragraphs", "page_margin", "header", "footer", "page_size", "chapter_numbers"):
        assert f'data-style-key="{key}"' in INDEX, key
    for name in ("heading1", "heading3", "numbered"):
        assert f'data-format="{name}"' in INDEX, name
    for value in ("docx", "markdown", "scrivener"):
        assert f'<option value="{value}"' in INDEX, value
    assert 'id="manuscript-read-info" role="status"' in INDEX


SAVING_HARNESS = HARNESS.replace(
    "const controller",
    "let confirmAnswer = false; const announcements = []; "
    "const state = { activeWorldId: 'w1' }; const controller",
) + """
    server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
      chapters: ['One', 'Two'].map(file => ({ file, title: file, status: 'draft', words: 0, target_words: 0 })) }];
    controller.init();
    await controller.load();
    let releaseSave, enteredSave;
    const saveStarted = new Promise(resolve => { enteredSave = resolve; });
    let delayed = false;
    beforePatch = async body => {
      if (body.action !== 'save_chapter' || delayed) return;
      delayed = true;
      enteredSave();
      await new Promise(resolve => { releaseSave = resolve; });
    };
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_switching_chapters_waits_for_inflight_save_and_newer_typing():
    result = _run(SAVING_HARNESS + """
        controller.onInput({ target: { value: 'First paragraph' } });
        const saving = controller.save();
        await saveStarted;
        controller.onInput({ target: { value: 'First paragraph plus later typing' } });
        const navigation = controller.openChapter('Book', 'Two');
        for (let i = 0; i < 10; i++) await Promise.resolve();
        const whileSaving = controller.view.chapter.chapter;
        releaseSave();
        await saving;
        await navigation;
        const saves = calls.filter(row => row.body?.action === 'save_chapter');
        return {
          whileSaving, opened: controller.view.chapter.chapter,
          text: server.chapter.markdown, saves: saves.map(row => row.body.markdown),
          latestBase: saves[1].body.base_version,
          draftRetained: store.has(manuscript.draftKey('w1', 'Book', 'One')),
        };
    """)
    assert result["whileSaving"] == "One"
    assert result["opened"] == "Two"
    assert result["text"] == "First paragraph plus later typing"
    assert result["saves"] == ["First paragraph", "First paragraph plus later typing"]
    assert result["latestBase"] != "v1"
    assert result["draftRetained"] is False  # Both versions reached the server.


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_export_waits_for_the_latest_text_and_uses_the_shared_export_download():
    result = _run(SAVING_HARNESS + """
        controller.onInput({ target: { value: 'Export this paragraph' } });
        const exporting = controller.exportBook('docx');
        await saveStarted;
        const earlyExports = exportEvents.length;
        controller.onInput({ target: { value: 'Export this paragraph and the last sentence' } });
        releaseSave();
        await exporting;
        return { earlyExports, exportEvents };
    """)
    assert result["earlyExports"] == 0
    assert result["exportEvents"] == [{
        "url": "/api/worlds/w1/manuscript/export?book=Book&format=docx&lang=en",
        "target": "_blank", "text": "Export this paragraph and the last sentence",
    }]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("status", [409, 500])
def test_failed_save_blocks_export_and_navigation_without_losing_the_draft(status):
    result = _run(SAVING_HARNESS + f"server.saveStatus = {status};" + """
        beforePatch = async () => {};
        controller.onInput({ target: { value: 'Keep this draft' } });
        await controller.exportBook('markdown');
        await controller.openChapter('Book', 'Two');
        return {
          exports: exportEvents.length, chapter: controller.view.chapter.chapter,
          draft: JSON.parse(store.get(manuscript.draftKey('w1', 'Book', 'One'))).text,
          status: controller.view.status,
        };
    """)
    assert result == {"exports": 0, "chapter": "One", "draft": "Keep this draft",
                      "status": "conflict" if status == 409 else "error"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_plan_save_stays_open_without_an_unbounded_retry_loop():
    result = _run(SAVING_HARNESS + """
        beforePatch = async body => { if (body.action === 'set_details') throw new Error('disk full'); };
        control('manuscript-plan-notes').value = 'Keep my chapter plan';
        handlers.get('manuscript-plan-notes:input')();
        await controller.openChapter('Book', 'Two');
        for (let i = 0; i < 20; i++) await Promise.resolve();
        return {
          chapter: controller.view.chapter.chapter,
          notes: control('manuscript-plan-notes').value,
          status: controller.view.detailsStatus,
          retries: timers.filter(row => !row.cleared && !row.ran && row.delay === 0).length,
        };
    """)
    assert result == {"chapter": "One", "notes": "Keep my chapter plan",
                      "status": "Plan not saved", "retries": 0}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_read_failure_disables_print_instead_of_omitting_a_chapter():
    result = _run(SAVING_HARNESS + """
        doc.createElement = () => ({});
        let cleared = false;
        control('manuscript-read-pages').replaceChildren = () => { cleared = true; };
        beforeRead = async url => {
          if (url.includes('/manuscript/chapter') && url.includes('chapter=Two')) throw new Error('Unreadable chapter');
        };
        const ready = await controller.setReading(true);
        return { ready, cleared, disabled: control('manuscript-read-print').disabled,
          message: control('manuscript-read-info').textContent };
    """)
    assert result == {"ready": False, "cleared": True, "disabled": True,
                      "message": "Book not ready · Unreadable chapter Reopen Read to retry."}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_world_search_ranks_gazetteer_entries_and_folds_duplicate_pages():
    result = _run("""
        const gazetteer = { entries: [
          { id: 'cities:C1', kind: 'cities', group: 'places', name: 'Zhargundbar', subtitle: 'Capital', kind_label: 'Settlement', page: 'codex/_generated/cities/Zhargundbar.md', search: 'zhargundbar capital', rank: 0 },
          { id: 'cities:t1', kind: 'cities', group: 'places', name: 'Zharrond', subtitle: 'Town', kind_label: 'Settlement', page: null, search: 'zharrond town', rank: 2 },
          { id: 'lands:phys_0606', kind: 'lands', group: 'lands', name: "Zhar'Nyxil", subtitle: 'hills', kind_label: 'Natural region', page: null, search: "zhar'nyxil hills", rank: 0 },
          { id: 'realms:C1', kind: 'realms', group: 'peoples', name: 'Old Kingdom', subtitle: 'Kingdom', kind_label: 'Realm', page: null, search: 'old kingdom zhari', rank: 0 },
        ] };
        const targets = [
          { title: 'Zhargundbar', path: 'codex/_generated/cities/Zhargundbar.md', kind: 'cities', label: 'City' },
          { title: 'ZharNyxil (phys_0606)', path: 'codex/_generated/lands/ZharNyxil (phys_0606).md', kind: 'lands', label: 'Natural region' },
          { title: 'Zhar Timeline', path: 'codex/Zhar Timeline.md', kind: '', label: 'Page' },
        ];
        return {
          all: manuscript.searchWorld(gazetteer, targets, 'zhar').map(r => [r.title, r.gazetteerId, r.path]),
          lands: manuscript.searchWorld(gazetteer, targets, '', 'lands').map(r => r.title),
          pages: manuscript.searchWorld(gazetteer, targets, 'zhar', 'pages').map(r => r.title),
          alias: manuscript.searchWorld(gazetteer, targets, 'zhari').map(r => r.title),
          id: manuscript.gazetteerIdFor(gazetteer, 'zhargundbar'),
          phys: manuscript.gazetteerIdFor(gazetteer, 'ZharNyxil (phys_0606)'),
          none: manuscript.gazetteerIdFor(gazetteer, 'Nowhere'),
        };
    """)
    assert result["all"] == [
        ["Zhargundbar", "cities:C1", "codex/_generated/cities/Zhargundbar.md"],
        ["Zharrond", "cities:t1", ""],
        ["Zhar'Nyxil", "lands:phys_0606", ""],
        ["Zhar Timeline", None, "codex/Zhar Timeline.md"],
        ["Old Kingdom", "realms:C1", ""],
    ]
    assert result["lands"] == ["Zhar'Nyxil"]
    assert result["pages"] == ["Zhar Timeline"]
    assert result["alias"] == ["Old Kingdom"]
    assert result["id"] == "cities:C1" and result["phys"] == "lands:phys_0606"
    assert result["none"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_world_panel_opens_a_dossier_beside_the_vault_page_and_pins_it():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        const rendered = [];
        const focused = [];
        const copied = [];
        const dossier = {
          id: 'cities:C1', kind: 'cities', kind_label: 'Settlement', name: 'Zhargundbar',
          subtitle: 'Capital · Old Kingdom', pronunciation: { say: 'zhar-gund-BAR', gloss: 'home of the molten flow' },
          location: { lat: 20.1, lon: -77.6 },
          sections: [
            { id: 'place', title: 'The place', facts: [{ label: 'Where', value: '20.1°N 77.6°W', status: 'measured' }], paragraphs: [], items: [] },
            { id: 'name', title: 'The name', facts: [{ label: 'Said', value: 'zhar-gund-BAR', status: 'derived' }], paragraphs: [], items: [] },
            { id: 'story', title: 'Story material', facts: [], paragraphs: [], items: [{ kind: 'hook', title: 'The claim', text: 'Who holds it?', status: 'suggestion' }] },
          ],
          seasons: [{ id: 'midwinter', label: 'Midwinter', local_label: 'midwinter', temperature_c: 19, rain_mm: 122, daylight_hours: 11.6, wind_from: 'S', notes: ['dry'] }],
          senses: { sight: ['tall grass <b>'] },
          neighbours: [{ id: 'cities:t1', name: 'Zharrond', tier: 'Town', distance_km: 212, bearing: 'SSW', route: { kind: 'road', length_km: 250 }, travel: [{ mode: 'foot', label: 'on foot', days: 9.8 }] }],
          landmarks: [], related: [{ id: 'realms:C1', name: 'Old Kingdom', kind: 'realms', relation: 'held by' }],
          lexicon: [{ form: 'Zhar', meaning: 'molten flow' }],
          figures: [{ path: 'city_plans/C1-zhargundbar.png', label: 'Plan of Zhargundbar', kind: 'city plan' }],
          pages: [{ title: 'Zhargundbar', path: 'codex/_generated/cities/Zhargundbar.md', label: 'City' }],
          caveats: ['One cell of many kilometres.'], statuses: { derived: 'Derived from measured fields' },
          brief_markdown: '## Zhargundbar — settlement\\n- **Where**: 20.1°N 77.6°W\\n',
        };
        const panelController = manuscript.create({
          document: doc, state, storage,
          fetch: async (url, options = {}) => {
            calls.push({ url });
            if (url.endsWith('/manuscript/links')) {
              return { ok: true, status: 200, json: async () => ({ targets: [
                { title: 'Zhargundbar', path: 'codex/_generated/cities/Zhargundbar.md', kind: 'cities', label: 'City' } ] }) };
            }
            if (url.endsWith('/gazetteer')) {
              return { ok: true, status: 200, json: async () => ({ entries: [
                { id: 'cities:C1', kind: 'cities', group: 'places', name: 'Zhargundbar', subtitle: 'Capital', kind_label: 'Settlement', page: 'codex/_generated/cities/Zhargundbar.md', search: 'zhargundbar', rank: 0 } ] }) };
            }
            if (url.includes('/gazetteer/entry?id=cities%3AC1')) {
              return { ok: true, status: 200, json: async () => dossier };
            }
            if (url.includes('/gazetteer/entry')) {
              return { ok: false, status: 404, json: async () => ({ error: 'No settlement' }) };
            }
            if (url.includes('/file/')) {
              return { ok: true, status: 200, text: async () => '# Zhargundbar\\n\\nA capital.' };
            }
            return fetch(url, options);
          },
          renderMarkdown: (target, markdown) => { rendered.push(markdown); target.textContent = 'rendered'; },
          escapeHtml: value => String(value ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
          focusMap: (lat, lon) => focused.push([lat, lon]),
          copyText: async text => { copied.push(text); },
          announceInteraction: (...args) => announcements.push(args),
          setTimeout: (callback, delay) => { timers.push({ callback, delay }); return timers.length; },
          clearTimeout: id => { if (timers[id - 1]) timers[id - 1].cleared = true; },
          editorKit: null,
        });
        panelController.view.worldId = 'w1';
        panelController.init();
        const page = await panelController.openLinkTarget('Zhargundbar', { reveal: true });
        const html = control('manuscript-side-dossier').innerHTML;
        const shown = {
          title: control('manuscript-side-title').textContent,
          kind: control('manuscript-side-kind').textContent,
          subtitle: control('manuscript-side-subtitle').textContent,
          body: control('manuscript-side-body').textContent,
          hasPlace: html.includes('<summary>The place</summary>'),
          hasYear: html.includes('A year here') && html.includes('122 mm'),
          hasSenses: html.includes('tall grass &lt;b&gt;'),
          hasRoad: html.includes('data-gazetteer-id="cities:t1"') && html.includes('by road (250 km)'),
          hasRelated: html.includes('data-gazetteer-id="realms:C1"'),
          hasFigure: html.includes('src="/api/worlds/w1/file/city_plans/C1-zhargundbar.png"'),
          // Delta V5: a measured or derived fact is the unmarked default and
          // the dossier opens on the key that says so, in the shared
          // provenance words; "derived" was a badge on almost every fact.
          hasBadge: html.includes('class="ms-provenance-key">Measured unless marked')
            && html.includes('>Suggested</span>') && html.includes('>Your canon</span>')
            && !html.includes('ms-badge-derived'),
          hasCaveat: html.includes('One cell of many kilometres.'),
          entryUrl: calls.find(row => row.url.includes('/gazetteer/entry')).url,
          fileUrl: calls.find(row => row.url.includes('/file/')).url,
          disabled: ['insert', 'pin', 'brief', 'map', 'open'].map(k => control('manuscript-side-' + k).disabled),
        };
        const mapped = panelController.showDossierOnMap();
        const copiedOk = await panelController.copyBrief();
        // Pin needs an open chapter; the notes field then carries the brief.
        panelController.view.chapter = { chapter: 'One', notes: '' };
        panelController.view.bookId = 'Book';
        control('manuscript-plan-notes').value = 'Keep the rain.';
        const pinned = panelController.pinBriefToNotes();
        const pinnedTwice = panelController.pinBriefToNotes();
        const failed = await panelController.openGazetteerEntry('cities:C9');
        return { page: page.title, dossier: panelController.view.sideDossier === null, shown, rendered,
                 mapped, focused, copiedOk, copied, pinned, pinnedTwice,
                 notes: control('manuscript-plan-notes').value, status: panelController.view.detailsStatus,
                 failed, failedKind: control('manuscript-side-kind').textContent,
                 announced: announcements.map(row => row[1]) };
    """)
    assert result["page"] == "Zhargundbar"
    assert result["shown"] == {
        "title": "Zhargundbar", "kind": "Settlement",
        "subtitle": "Capital · Old Kingdom · said zhar-gund-BAR, “home of the molten flow”",
        "body": "rendered", "hasPlace": True, "hasYear": True, "hasSenses": True, "hasRoad": True,
        "hasRelated": True, "hasFigure": True, "hasBadge": True, "hasCaveat": True,
        "entryUrl": "/api/worlds/w1/gazetteer/entry?id=cities%3AC1",
        "fileUrl": "/api/worlds/w1/file/codex/_generated/cities/Zhargundbar.md",
        "disabled": [True, True, False, False, False],
    }
    assert result["rendered"] == ["# Zhargundbar\n\nA capital."]
    assert result["mapped"] is True and result["focused"] == [[20.1, -77.6]]
    assert result["copiedOk"] is True and result["copied"] == ["## Zhargundbar — settlement\n- **Where**: 20.1°N 77.6°W\n"]
    assert result["pinned"] is True and result["pinnedTwice"] is True
    assert result["notes"] == "Keep the rain.\n\n## Zhargundbar — settlement\n- **Where**: 20.1°N 77.6°W\n"
    assert result["status"] == "Unsaved plan changes"
    assert result["failed"] is None and result["failedKind"] == "No page in the vault yet"
    assert "Brief copied" in result["announced"] and "Pinned to chapter notes" in result["announced"]
    assert "The world could not answer" in result["announced"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_insights_tab_measures_the_open_chapter_and_keeps_lens_choices():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        server.chapter = { markdown: '"Go now," she said. He looked and looked, just looking.\\n\\nThe rain fell.', version: 'v1' };
        controller.init();
        await controller.load();
        controller.setSideTab('insights');
        await runTimers();
        const side = control('manuscript-insights-body').innerHTML;
        const scope = control('manuscript-insights-scope').innerHTML;
        const chapter = controller.chapterInsights();
        controller.setLens('rhythm', true);
        controller.setLens('tags', true);
        const stored = store.get('cartovox.manuscriptLenses.v1');
        controller.onInput({ target: { value: 'Only one line here.' } });
        await runTimers();
        const after = controller.chapterInsights();
        return { tab: controller.view.sideTab, hasTiles: side.includes('ms-stat'), hasTags: side.includes('said'),
                 scopeButtons: (scope.match(/data-insights-scope/g) || []).length,
                 words: chapter && chapter.words, sentences: chapter && chapter.sentences, tags: chapter && chapter.tags,
                 stored, afterWords: after && after.words, title: control('manuscript-words').title };
    """)
    assert result["tab"] == "insights"
    assert result["hasTiles"] and result["hasTags"]
    assert result["scopeButtons"] == 3
    assert result["words"] == 13 and result["sentences"] == 3 and result["tags"] == {"said": 1}
    assert json.loads(result["stored"]) == {
        "rhythm": True, "dialogue": False, "overused": False, "tags": True,
        "mentions": True, "passive": False, "adverbs": False, "speech": False}
    assert result["afterWords"] == 4
    assert "4 words per sentence" in result["title"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saving_a_scene_break_adopts_details_already_saved_for_it():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        const chapter = { file: 'One', title: 'One', status: 'draft', words: 1, scenes: [{ id: 'open' }] };
        server.books = [{ id: 'Book', title: 'Book', chapters: [chapter] }];
        server.chapter = { markdown: 'Opening.', version: 'v1' };
        controller.init();
        await controller.load();
        controller.setSideTab('plan');
        const scene = controller.newScene();
        control('manuscript-scene-title').value = 'The Drowned Bell';
        handlers.get('manuscript-scene-title:input')();
        let details;
        beforePatch = async body => {
          if (body.action === 'set_scene') details = { id: body.scene, ...body.details };
          if (body.action === 'save_chapter' && body.markdown.includes('id=' + details.id)) {
            chapter.scenes = [...chapter.scenes, details];
          }
        };
        // The first response only describes breaks in the text on disk.
        timers.at(-1).callback();
        await controller.save();
        return {
          actions: calls.filter(call => call.method === 'PATCH').map(call => call.body.action),
          after: controller.scenes().find(row => row.id === scene.id)?.title,
          listed: control('manuscript-scenes-list').innerHTML.includes('The Drowned Bell'),
        };
    """)
    assert result == {
        "actions": ["set_scene", "save_chapter"],
        "after": "The Drowned Bell",
        "listed": True,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_scene_details_save_by_id_and_moves_adopt_the_rewritten_text():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0,
                       scenes: [{ id: 's1', title: 'The landing', pov: 'Mara', location: '', when: '', summary: '', words: 2 }] }] }];
        server.chapter = { markdown: 'Opening two.\\n\\n<!-- atlas:scene id=s1 -->\\n\\nLanding words here.', version: 'v1' };
        server.moved = '<!-- atlas:scene id=s2 -->\\n\\nLanding words here.\\n\\n<!-- atlas:scene id=s1 -->\\n\\nOpening two.\\n';
        controller.init();
        await controller.load();
        controller.view.chapter.scenes = server.books[0].chapters[0].scenes;
        controller.setSideTab('plan');
        const listed = control('manuscript-scenes-list').innerHTML;
        const before = controller.scenes().map(row => [row.id, row.words, row.title]);
        controller.selectScene('s1', { jump: false });
        const heading = control('manuscript-scene-heading').textContent;
        control('manuscript-scene-title').value = 'The vow';
        handlers.get('manuscript-scene-title:input')();
        control('manuscript-scene-when').value = 'Day 3';
        handlers.get('manuscript-scene-when:input')();
        await runTimers();
        const setCall = calls.filter(row => row.body?.action === 'set_scene').pop().body;
        const moved = await controller.moveScene('s1', -1);
        const moveCall = calls.filter(row => row.body?.action === 'move_scene').pop().body;
        return { listed: listed.includes('Scene 1') && listed.includes('Scene 2 · The landing'), before, heading,
                 setCall, moveCall, text: controller.view.text, version: controller.view.version,
                 status: controller.view.status, dirty: controller.isDirty(), movedScenes: moved && moved.scenes.length,
                 position: control('manuscript-scene-position').textContent };
    """)
    assert result["listed"] is True
    assert result["before"] == [["open", 2, ""], ["s1", 3, "The landing"]]
    assert result["heading"] == "Scene 2 · The landing · 3 words"
    assert result["setCall"] == {"action": "set_scene", "book": "Book", "chapter": "One", "scene": "s1",
                                 "details": {"title": "The vow", "pov": "Mara", "plotlines": "", "characters": "", "location": "", "when": "Day 3", "summary": "",
                                             "day": "", "hour": "", "year": "", "history_branch": "canon", "location_id": "",
                                             "travel_mode": "", "travel_profile": "balanced", "travel_party_size": "4",
                                             "travel_season": "", "chronology": "", "journey_from_id": "",
                                             "journey_exception": ""}}
    assert result["moveCall"]["scene"] == "s1" and result["moveCall"]["direction"] == -1 and result["moveCall"]["base_version"] == "v1"
    assert result["text"].startswith("<!-- atlas:scene id=s2 -->") and result["version"] == "v-moved"
    assert result["status"] == "saved" and result["dirty"] is False and result["movedScenes"] == 1
    assert result["position"] == "Scene 2 of 2" or result["position"] == "Scene 1 of 2"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_find_options_book_replace_diff_and_daily_goal_share_the_open_chapter():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = true; const announcements = []; const state = { activeWorldId: 'w1' }; const controller")
                  .replace("if (body.action === 'move_scene') {", """if (body.action === 'preview_replace_book') {
          return json({ preview: { total: 2, truncated: false, versions: { One: 'v1' },
                                   matches: [{ file: 'One', title: 'One', start: 0, end: 4, text: 'Rain', replacement: 'Snow', before: '', after: ' came.' },
                                             { file: 'One', title: 'One', start: 11, end: 15, text: 'Rain', replacement: 'Snow', before: 'Rain came. ', after: ' stayed.' }] },
                        manuscript: { books: server.books } });
        }
        if (body.action === 'replace_book') {
          server.chapter = { markdown: 'Snow came. Snow stayed.', version: 'v-replaced' };
          return json({ replaced: { replaced: 2, undo: true, chapters: [{ file: 'One', title: 'One', count: 2, version: 'v-replaced', markdown: server.chapter.markdown, words: 4 }] },
                        manuscript: { books: server.books } });
        }
        if (body.action === 'log_words') return json({ goals: { daily_words: 500, log: { [body.date]: body.words } }, manuscript: { books: server.books } });
        if (body.action === 'move_scene') {""") + """
        server.books = [{ id: 'Book', title: 'Book', words: 4, target_words: 0, goals: { daily_words: 500, log: {} },
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 4, target_words: 0 }] }];
        server.chapter = { markdown: 'Rain came. Rain stayed.', version: 'v1' };
        controller.init();
        await controller.load();
        const tools = require(""" + json.dumps((WEB / "manuscript-tools.js").as_posix()) + """);
        const patterns = ['rain', 'Rain'].map(q => String(controller.view.text.match(new RegExp(q, 'gi')) || []).split(',').length);
        control('manuscript-replace-find').value = 'rain';
        control('manuscript-replace-with').value = 'Snow';
        control('manuscript-find-case').checked = true;
        const caseOnly = controller.view.text.replace(new RegExp('rain', 'gu'), 'x');
        control('manuscript-find-case').checked = false;
        const preview = await controller.replaceInBook();
        const listed = (control('manuscript-replace-preview-list').innerHTML.match(/data-replace-index/g) || []).length;
        const untouched = controller.view.text;
        controller.skipMatch(1, true);
        const replaced = await controller.applyReplace(false);
        const replaceCall = calls.filter(row => row.body?.action === 'replace_book').pop().body;
        const textAfterReplace = controller.view.text;
        const versionAfterReplace = controller.view.version;
        const diff = tools.diffMarkdown('One two three.\\n\\nOld paragraph here.\\n\\nSame.', 'One two four.\\n\\nSame.\\n\\nNew paragraph.');
        controller.onInput({ target: { value: 'Snow came. Snow stayed. And then the rain came back.' } });
        await runTimers();
        await runTimers();
        const logCall = calls.filter(row => row.body?.action === 'log_words').pop();
        return { patterns, caseOnly, replaced: replaced && replaced.replaced, replaceCall, listed, untouched,
                 previewTotal: preview && preview.total, undoShown: !control('manuscript-replace-undo').classList.has('hidden'), text: textAfterReplace, version: versionAfterReplace,
                 status: controller.view.status, diff: diff.map(row => row.kind), change: diff.find(row => row.kind === 'change'),
                 goal: control('manuscript-goal-progress').textContent, logCall: logCall && logCall.body };
    """)
    assert result["patterns"] == [2, 2]
    assert result["caseOnly"] == "Rain came. Rain stayed."
    assert result["replaced"] == 2
    # The preview lists both matches and changes nothing; the second is
    # skipped, so only the first is sent, with the versions the preview read.
    assert result["previewTotal"] == 2 and result["listed"] == 2 and result["untouched"] == "Rain came. Rain stayed."
    assert result["replaceCall"] == {"action": "replace_book", "book": "Book", "find": "rain", "replace": "Snow", "case": False,
                                     "whole": False, "regex": False, "versions": {"One": "v1"}, "accept": {"One": [0]}}
    assert result["text"] == "Snow came. Snow stayed." and result["version"] == "v-replaced" and result["status"] == "saved"
    assert result["undoShown"] is True
    assert result["diff"] == ["change", "delete", "equal", "insert"]
    assert [op for op in result["change"]["words"] if op[0] != "equal"] == [["delete", "three."], ["insert", "four."]]
    assert result["logCall"]["words"] == 6 and result["logCall"]["book"] == "Book"
    assert "6 of 500 words today" in result["goal"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_word_count_clears_its_hover_text_through_an_empty_title():
    """The statistics line is withdrawn with '', never removeAttribute.

    ui-hints moves a native title into its own tooltip and removes the
    attribute, so removing it a second time is a no-op no tooltip can see:
    the previous chapter's figures would hover over the new chapter's count.
    """
    result = _run(HARNESS.replace("const controller", "const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        controller.init();
        await controller.load();
        const words = control('manuscript-words');
        return { title: words.title ?? null, removeAttribute: typeof words.removeAttribute };
    """)
    # No measurement has been taken, so there is no line to show and the
    # title must be an empty string rather than a leftover from before.
    assert result["title"] == ""
    # The old clear could never have worked here either: this element has no
    # removeAttribute at all, and the optional call quietly did nothing.
    assert result["removeAttribute"] == "undefined"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_full_browser_store_is_said_once_and_writing_goes_on():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        storage.setItem = () => { throw new Error('QuotaExceededError'); };
        controller.init();
        await controller.load();
        controller.onInput({ target: { value: 'Hello road' } });
        controller.onInput({ target: { value: 'Hello road again' } });
        const warned = announcements.filter(row => row[1] === 'Recovery copy not kept');
        await runTimers();
        const save = calls.find(row => row.body && row.body.action === 'save_chapter');
        return { warned: warned.map(row => row[0]), statusWhileTyping: 'unsaved',
                 saved: save && save.body.markdown, statusAfter: controller.view.status };
    """)
    # Once, as a notice rather than a failure, and the world save still happens.
    assert result["warned"] == ["unavailable"]
    assert result["saved"] == "Hello road again"
    assert result["statusAfter"] == "saved"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_insights_appendix_export_asks_for_a_saved_report_first():
    assert '<option value="docx-insights"' in INDEX
    result = _run(SAVING_HARNESS + """
        releaseSave?.();
        const refused = await controller.exportBook('docx-insights');
        const refusedEvents = exportEvents.length;
        controller.view.manuscript.books[0].insights_report = { path: 'renders/manuscript/Book/insights-book-x', scope: 'book' };
        const url = await controller.exportBook('docx-insights');
        return { refused, refusedEvents, announced: announcements.map(row => row[1]), url };
    """)
    assert result["refused"] is None and result["refusedEvents"] == 0
    assert result["announced"] == ["No Insights report saved yet"]
    assert result["url"] == "/api/worlds/w1/manuscript/export?book=Book&format=docx-insights&lang=en"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_book_reads_per_point_of_view_from_its_scenes():
    script = textwrap.dedent(f"""
        const insights = require({json.dumps((ROOT / 'web' / 'manuscript-insights.js').as_posix())});
        const prose = require({json.dumps((ROOT / 'web' / 'prose-analysis.js').as_posix())});
        const text = require({json.dumps((ROOT / 'web' / 'manuscript-text.js').as_posix())});
        const chapter = 'Mara looked at the sea. "It is late," she said.\\n\\n<!-- atlas:scene id=s1 -->\\n\\nTobbe hammered. He hammered all day and did not stop.\\n';
        const scenes = text.chapterScenes(chapter, [{{ id: 'open', pov: 'Mara' }}, {{ id: 's1', pov: 'Tobbe' }}]);
        const part = scene => ({{ pov: scene.pov, result: prose.analyze(chapter.slice(scene.start, scene.end)) }});
        const rows = insights.viewpointRows([
          {{ viewpoints: scenes.map(part) }},
          {{ viewpoints: [{{ pov: 'mara', result: prose.analyze('She walked the long road home again.') }}] }},
          {{ viewpoints: [] }},
        ]);
        process.stdout.write(JSON.stringify(rows));
    """)
    rows = json.loads(subprocess.run([NODE, "-e", script], capture_output=True, text=True, check=True).stdout)
    assert [row["pov"] for row in rows] == ["Mara", "Tobbe"], "case-folded together, first spelling kept"
    mara, tobbe = rows
    assert mara["scenes"] == 2 and tobbe["scenes"] == 1
    assert mara["dialogue"] > 0 and tobbe["dialogue"] == 0
    assert tobbe["words"] == 10 and mara["words"] > tobbe["words"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_chapters_drag_and_alt_arrow_to_a_new_place():
    """Delta V1 tester: "an easy way to grab a chapter and slide it down to
    reorganize your manuscript"."""
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        const chapter = file => ({ file, title: file, status: 'draft', words: 0, target_words: 0 });
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [chapter('One'), chapter('Two'), chapter('Three')] }];
        controller.init();
        await controller.load();
        const html = control('manuscript-chapter-list').innerHTML;
        const rows = {};
        const element = file => {
          if (rows[file]) return rows[file];
          const row = { dataset: { chapterRow: file }, classList: { add() {}, remove() {} },
                        getBoundingClientRect: () => ({ top: 100, height: 40 }) };
          const button = { dataset: { chapter: file },
            closest: sel => sel === '[data-chapter]' ? button : sel === '[data-chapter-row]' ? row : null };
          row.closest = sel => sel === '[data-chapter-row]' ? row : null;
          rows[file] = { row, button };
          return rows[file];
        };
        const data = new Map();
        const dataTransfer = { setData: (type, value) => data.set(type, value), effectAllowed: '', dropEffect: '' };
        const fire = (type, target, extra = {}) => handlers.get('manuscript-chapter-list:' + type)(
          { target, dataTransfer, preventDefault() { this.prevented = true; }, ...extra });
        fire('dragstart', element('One').button);
        const over = { target: element('Three').row, clientY: 130, dataTransfer, preventDefault() { this.prevented = true; } };
        handlers.get('manuscript-chapter-list:dragover')(over);
        const marked = element('Three').row.dataset.chapterDrop;
        await fire('drop', element('Three').row, { clientY: 130 });
        const dragged = calls.filter(row => row.body && row.body.action === 'reorder').map(row => row.body.order);
        await handlers.get('manuscript-chapter-list:keydown')(
          { key: 'ArrowUp', altKey: true, target: element('Three').button, preventDefault() {} });
        const keyed = calls.filter(row => row.body && row.body.action === 'reorder').map(row => row.body.order);
        return { draggable: html.includes('draggable="true"'), type: [...data.keys()],
                 prevented: over.prevented, marked, dragged, keyed };
    """)
    assert result["draggable"] is True
    assert result["type"] == ["application/x-cartovox-chapter"], "never text/plain into the prose"
    assert result["prevented"] is True and result["marked"] == "after"
    assert result["dragged"] == [["Two", "Three", "One"]]
    # The harness server keeps its order, so Alt+Up moves Three above Two.
    assert result["keyed"][-1] == ["One", "Three", "Two"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_move_in_order_and_the_reading_face_stay_on_this_computer():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        const Text = manuscript;
        const order = ['A', 'B', 'C', 'D'];
        const moves = {
          downAfter: Text.moveInOrder(order, 'A', 'C', 'after'),
          upBefore: Text.moveInOrder(order, 'D', 'B', 'before'),
          noop: Text.moveInOrder(order, 'B', 'C', 'before'),
          unknown: Text.moveInOrder(order, 'Z', 'A'),
        };
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        controller.init();
        await controller.load();
        handlers.get('manuscript-screen-font:change')({ target: { value: 'opendyslexic' } });
        const chosen = { view: controller.view.screenFont, stored: store.get('cartovox.manuscriptScreenFont.v1') };
        handlers.get('manuscript-screen-font:change')({ target: { value: 'comic' } });
        const refused = { view: controller.view.screenFont, stored: store.has('cartovox.manuscriptScreenFont.v1') };
        const stacks = {
          screen: Text.screenFontStack('opendyslexic', { font: 'georgia' }),
          book: Text.screenFontStack('', { font: 'atkinson' }),
        };
        const styleCalls = calls.filter(row => row.body && row.body.action === 'set_style').length;
        return { moves, chosen, refused, stacks, styleCalls };
    """)
    assert result["moves"] == {"downAfter": ["B", "C", "A", "D"], "upBefore": ["A", "D", "B", "C"],
                               "noop": None, "unknown": None}
    assert result["chosen"] == {"view": "opendyslexic", "stored": "opendyslexic"}
    assert result["refused"] == {"view": "", "stored": False}
    assert result["stacks"]["screen"].startswith("OpenDyslexic")
    assert result["stacks"]["book"].startswith('"Atkinson Hyperlegible"')
    assert result["styleCalls"] == 0, "the reading face never changes the book"


# --------------------------------------------------------------------------
# Editable split: a second chapter open beside the first
# --------------------------------------------------------------------------

SPLIT_HARNESS = HARNESS.replace(
    "const controller",
    "let confirmAnswer = false; const announcements = []; "
    "const state = { activeWorldId: 'w1' }; const controller",
) + """
    server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
      chapters: ['One', 'Two', 'Three'].map(file => ({ file, title: file, status: 'draft', words: 0, target_words: 0 })) }];
    const BESIDE_KEY = 'cartovox.manuscriptBeside.v1:w1';
    const settle = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
    const typeInto = (id, text) => { control(id).value = text; controller.onInput({ target: control(id) }); };
    controller.init();
    await controller.load();
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_second_chapter_opens_beside_and_each_pane_saves_its_own():
    result = _run(SPLIT_HARNESS + """
        const opened = await controller.openChapterBeside('Book', 'Two');
        const shown = !control('manuscript-beside-pane').classList.has('hidden');
        const activeAfterOpen = controller.activePane();
        typeInto('manuscript-editor', 'Main words here');
        typeInto('manuscript-beside-editor', 'Beside words');
        const draftOf = file => JSON.parse(store.get(manuscript.draftKey('w1', 'Book', file))).text;
        const drafts = { one: draftOf('One'), two: draftOf('Two') };
        const headsWhileTyping = {
          main: control('manuscript-main-status').textContent,
          beside: control('manuscript-beside-status').textContent,
          strip: control('manuscript-status').textContent,
        };
        await runTimers();
        const saves = calls.filter(row => row.body?.action === 'save_chapter').map(row => [row.body.chapter, row.body.markdown]);
        const list = control('manuscript-chapter-list').innerHTML;
        return {
          opened: opened.chapter, shown, activeAfterOpen, drafts, headsWhileTyping, saves,
          draftsLeft: [store.has(manuscript.draftKey('w1', 'Book', 'One')), store.has(manuscript.draftKey('w1', 'Book', 'Two'))],
          statuses: { main: controller.pane('main').status, beside: controller.pane('beside').status },
          remembered: JSON.parse(store.get(BESIDE_KEY)),
          listMarksBeside: list.includes('class="manuscript-chapter beside"'),
          besideButtons: ['One', 'Two', 'Three'].map(file => list.includes(`data-chapter-beside="${file}"`)),
          headWords: control('manuscript-beside-words').textContent,
          mainHeadActive: control('manuscript-main-head').classList.has('is-active'),
          besideHeadActive: control('manuscript-beside-head').classList.has('is-active'),
          picks: { main: control('manuscript-main-pick').innerHTML, beside: control('manuscript-beside-pick').innerHTML },
        };
    """)
    assert result["opened"] == "Two" and result["shown"] is True
    assert result["activeAfterOpen"] == "main", "opening beside keeps the caret where it was"
    assert result["drafts"] == {"one": "Main words here", "two": "Beside words"}
    # Each pane's own recovery draft is kept while its words wait to save.
    pending = "Changes not saved yet · recovery draft kept"
    assert result["headsWhileTyping"] == {"main": pending, "beside": pending, "strip": pending}
    assert result["saves"] == [["One", "Main words here"], ["Two", "Beside words"]]
    assert result["draftsLeft"] == [False, False]
    assert result["statuses"] == {"main": "saved", "beside": "saved"}
    assert result["remembered"] == {"book": "Book", "chapter": "Two"}
    assert result["listMarksBeside"] is True
    # Neither open chapter offers a second copy of itself; the third does.
    assert result["besideButtons"] == [False, False, True]
    assert result["headWords"] == "2 words"
    assert result["mainHeadActive"] is True and result["besideHeadActive"] is False
    assert 'value="Two"' not in result["picks"]["main"] and 'value="One"' not in result["picks"]["beside"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_same_chapter_is_never_open_twice_and_focus_makes_a_pane_active():
    result = _run(SPLIT_HARNESS + """
        await controller.openChapterBeside('Book', 'Two');
        const fetches = () => calls.filter(row => row.url.includes('/manuscript/chapter')).length;
        const before = fetches();
        await controller.openChapter('Book', 'Two');
        const wentBeside = { fetched: fetches() - before, active: controller.activePane(),
          viewChapter: controller.view.chapter.chapter, mainStill: controller.pane('main').chapter.chapter,
          headActive: control('manuscript-beside-head').classList.has('is-active'),
          mainHeadActive: control('manuscript-main-head').classList.has('is-active') };
        const list = control('manuscript-chapter-list').innerHTML;
        const rows = { two: /class="manuscript-chapter active"[^>]*data-chapter="Two"/.test(list),
                       one: /class="manuscript-chapter beside"[^>]*data-chapter="One"/.test(list) };
        controller.onInput({ target: { value: 'Typed after the switch' } });
        const typedInto = { main: controller.pane('main').text, beside: controller.pane('beside').text };
        await controller.openChapterBeside('Book', 'One');
        const backToMain = { fetched: fetches() - before, active: controller.activePane() };
        handlers.get('manuscript-beside-pane:focusin')();
        await settle();
        const focused = controller.activePane();
        await controller.activatePane('main');
        const drafts = [store.has(manuscript.draftKey('w1', 'Book', 'One')), store.has(manuscript.draftKey('w1', 'Book', 'Two'))];
        return { wentBeside, rows, typedInto, backToMain, focused, drafts, session: controller.view.sessionStartWords };
    """)
    assert result["wentBeside"] == {"fetched": 0, "active": "beside", "viewChapter": "Two", "mainStill": "One",
                                    "headActive": True, "mainHeadActive": False}
    assert result["rows"] == {"two": True, "one": True}
    assert result["typedInto"] == {"main": "", "beside": "Typed after the switch"}
    assert result["backToMain"] == {"fetched": 0, "active": "main"}
    assert result["focused"] == "beside"
    assert result["drafts"] == [False, True], "the beside draft waits for its own idle save"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_conflict_beside_keeps_its_draft_and_blocks_export_until_answered():
    result = _run(SPLIT_HARNESS + """
        await controller.openChapterBeside('Book', 'Two');
        typeInto('manuscript-beside-editor', 'Beside mine');
        server.saveStatus = 409;
        const flushed = await controller.flush();
        const conflict = {
          status: controller.pane('beside').status, mainStatus: controller.pane('main').status,
          noticeShown: !control('manuscript-beside-conflict').classList.has('hidden'),
          mainNoticeHidden: control('manuscript-conflict').classList.has('hidden'),
          readOnly: control('manuscript-beside-editor').readOnly,
          mainWritable: !control('manuscript-editor').readOnly,
          draftKept: store.has(manuscript.draftKey('w1', 'Book', 'Two')),
          head: control('manuscript-beside-status').textContent,
        };
        await controller.exportBook('markdown');
        const exportsWhileConflicted = exportEvents.length;
        const closeRefused = await controller.closeBeside();
        const stillShown = !control('manuscript-beside-pane').classList.has('hidden');
        server.saveStatus = 200;
        await controller.keepMine('beside');
        const forced = calls.filter(row => row.body?.action === 'save_chapter').pop().body;
        const closed = await controller.closeBeside();
        return { flushed, conflict, exportsWhileConflicted, closeRefused, stillShown,
                 forced: [forced.chapter, forced.base_version, forced.markdown], closed,
                 hidden: control('manuscript-beside-pane').classList.has('hidden'),
                 remembered: store.has(BESIDE_KEY), active: controller.activePane(),
                 announced: announcements.map(row => row[1]) };
    """)
    assert result["flushed"] is False
    assert result["conflict"] == {
        "status": "conflict", "mainStatus": "saved", "noticeShown": True, "mainNoticeHidden": True,
        "readOnly": True, "mainWritable": True, "draftKept": True, "head": "Saved copy differs",
    }
    assert result["exportsWhileConflicted"] == 0
    assert result["closeRefused"] is False and result["stillShown"] is True
    assert result["forced"] == ["Two", "v9", "Beside mine"]
    assert result["closed"] is True and result["hidden"] is True
    assert result["remembered"] is False and result["active"] == "main"
    assert "Chapter beside not closed" in result["announced"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_split_comes_back_on_reload_and_pasted_scene_markers_get_fresh_ids():
    result = _run(SPLIT_HARNESS + """
        const Text = manuscript;
        const pure = {
          repeat: Text.renumberDuplicateScenes('A\\n\\n<!-- atlas:scene id=s1 -->\\n\\nB\\n\\n<!-- atlas:scene id=s1 -->\\n\\nC'),
          withMeta: Text.renumberDuplicateScenes('<!-- atlas:scene id=s1 -->\\n\\n<!-- atlas:scene id=s1 -->', ['s2']),
          untouched: Text.renumberDuplicateScenes('<!-- atlas:scene id=s1 -->\\n\\n<!-- atlas:scene id=s2 -->'),
        };
        const fresh = Text.sceneIdAllocator(['s1', 's3', 'open']);
        const allocated = [fresh(), fresh()];
        server.chapter = { markdown: 'Two opens.\\n\\n<!-- atlas:scene id=s1 -->\\n\\nTwo scene.', version: 'v1' };
        await controller.openChapterBeside('Book', 'Two');
        // A passage cut from One arrives with One's marker id.
        typeInto('manuscript-beside-editor', controller.pane('beside').text + '\\n\\n<!-- atlas:scene id=s1 -->\\n\\nMoved passage.');
        const besideText = controller.pane('beside').text;
        const besideValue = control('manuscript-beside-editor').value;
        await runTimers();
        const saved = calls.filter(row => row.body?.action === 'save_chapter').pop().body.markdown;
        // A reload: the same browser store, a fresh controller lifecycle.
        controller.dispose();
        controller.init();
        await controller.load({ force: true });
        return {
          pure, allocated, besideText, sameOnScreen: besideValue === besideText, saved,
          restored: { main: controller.pane('main').chapter?.chapter, beside: controller.pane('beside').chapter?.chapter,
                      active: controller.activePane(), shown: !control('manuscript-beside-pane').classList.has('hidden') },
        };
    """)
    assert result["pure"]["repeat"] == "A\n\n<!-- atlas:scene id=s1 -->\n\nB\n\n<!-- atlas:scene id=s2 -->\n\nC"
    assert result["pure"]["withMeta"] == "<!-- atlas:scene id=s1 -->\n\n<!-- atlas:scene id=s3 -->"
    assert result["pure"]["untouched"] == "<!-- atlas:scene id=s1 -->\n\n<!-- atlas:scene id=s2 -->"
    assert result["allocated"] == ["s4", "s5"]
    assert result["besideText"] == "Two opens.\n\n<!-- atlas:scene id=s1 -->\n\nTwo scene.\n\n<!-- atlas:scene id=s2 -->\n\nMoved passage."
    assert result["sameOnScreen"] is True and result["saved"] == result["besideText"]
    assert result["restored"] == {"main": "One", "beside": "Two", "active": "main", "shown": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_trashing_a_chapter_open_beside_closes_only_its_pane():
    result = _run(SPLIT_HARNESS.replace("let confirmAnswer = false", "let confirmAnswer = true") + """
        beforePatch = async body => {
          if (body.action === 'delete_chapter') {
            server.books[0].chapters = server.books[0].chapters.filter(row => row.file !== body.chapter);
          }
        };
        const trashed = async () => {
          handlers.get('manuscript-delete-chapter:click')();
          await new Promise(resolve => setTimeout(resolve, 60));
          return calls.filter(row => row.body?.action === 'delete_chapter').pop().body.chapter;
        };
        await controller.openChapterBeside('Book', 'Two');
        await controller.activatePane('beside');
        const first = await trashed();
        const afterBeside = { trashed: first, active: controller.activePane(),
          main: controller.pane('main').chapter.chapter, beside: controller.pane('beside').chapter,
          hidden: control('manuscript-beside-pane').classList.has('hidden'), remembered: store.has(BESIDE_KEY) };
        await controller.openChapterBeside('Book', 'Three');
        const second = await trashed();
        const afterMain = { trashed: second, active: controller.activePane(),
          main: controller.pane('main').chapter?.chapter || null, beside: controller.pane('beside').chapter?.chapter || null };
        return { afterBeside, afterMain };
    """)
    assert result["afterBeside"] == {"trashed": "Two", "active": "main", "main": "One", "beside": None,
                                     "hidden": True, "remembered": False}
    # Trashing the main chapter with Three beside: Three is the only chapter
    # left, so it comes over to the page rather than staying open twice.
    assert result["afterMain"] == {"trashed": "One", "active": "main", "main": "Three", "beside": None}


def test_split_markup_carries_both_panes_and_loads_its_part_before_the_controller():
    for control in (
        "manuscript-beside-pane", "manuscript-beside-head", "manuscript-beside-pick",
        "manuscript-beside-words", "manuscript-beside-status", "manuscript-beside-close",
        "manuscript-beside-conflict", "manuscript-beside-conflict-text",
        "manuscript-beside-keep-mine", "manuscript-beside-take-theirs",
        "manuscript-beside-mount", "manuscript-beside-editor", "manuscript-beside-link-menu",
        "manuscript-main-head", "manuscript-main-pick", "manuscript-main-words", "manuscript-main-status",
    ):
        assert f'id="{control}"' in INDEX, control
    # The pane beside precedes the page, so the desk's status line still follows the page.
    assert INDEX.index('id="manuscript-beside-pane"') < INDEX.index('id="manuscript-editor-pane"')
    assert 'class="manuscript-editor-pane"' in INDEX and INDEX.count('class="manuscript-editor-pane"') == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_right_hand_pane_comes_back_active_after_a_reload():
    result = _run(SPLIT_HARNESS + """
        await controller.openChapterBeside('Book', 'Two');
        await controller.activatePane('beside');
        const remembered = JSON.parse(store.get(BESIDE_KEY));
        const selection = JSON.parse(store.get('cartovox.manuscriptSelection.v1:w1') || 'null');
        controller.dispose();
        controller.init();
        await controller.load({ force: true });
        const restored = { main: controller.pane('main').chapter?.chapter, beside: controller.pane('beside').chapter?.chapter,
                           active: controller.activePane(), viewChapter: controller.view.chapter?.chapter,
                           besideHead: control('manuscript-beside-head').classList.has('is-active') };
        // Back on the left: a reload keeps the left pane active, as before.
        await controller.activatePane('main');
        const left = JSON.parse(store.get(BESIDE_KEY));
        controller.dispose();
        controller.init();
        await controller.load({ force: true });
        return { remembered, restored, left,
                 again: { main: controller.pane('main').chapter?.chapter, beside: controller.pane('beside').chapter?.chapter,
                          active: controller.activePane() } };
    """)
    assert result["remembered"] == {"book": "Book", "chapter": "One", "active": "beside"}
    assert result["restored"] == {"main": "One", "beside": "Two", "active": "beside", "viewChapter": "Two",
                                  "besideHead": True}
    assert result["left"] == {"book": "Book", "chapter": "Two"}
    assert result["again"] == {"main": "One", "beside": "Two", "active": "main"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_pane_beside_draws_its_lens_from_its_own_chapter():
    result = _run(SPLIT_HARNESS + """
        typeInto('manuscript-editor', "'Stay,' she said. 'Go on,' he said. 'No,' she said. The lantern swung. A lantern, a lantern, another lantern. Lanterns everywhere, lantern light.");
        server.chapter = { markdown: '"Go," he said. The harbour slept. The harbour, the harbour, a harbour wall. Harbour bells, harbour light.', version: 'v2' };
        await controller.openChapterBeside('Book', 'Two');
        controller.setLens('overused', true);
        controller.setLens('dialogue', true);
        await runTimers();
        const read = id => { const c = controller.lensContext(id); return { watch: [...c.watch].sort(), dialogue: c.dialogue }; };
        const before = { main: read('main'), beside: read('beside') };
        // The author moves to the right-hand pane: each pane keeps its own.
        await controller.activatePane('beside');
        const switched = { main: read('main'), beside: read('beside') };
        await runTimers();
        const settled = { main: read('main'), beside: read('beside') };
        return { before, switched, settled };
    """)
    main, beside = result["before"]["main"], result["before"]["beside"]
    assert "lantern" in main["watch"] and "harbour" not in main["watch"]
    assert "harbour" in beside["watch"] and "lantern" not in beside["watch"]
    assert main["dialogue"] == "single" and beside["dialogue"] == "double"
    assert result["switched"] == result["before"] == result["settled"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_pane_switch_that_waited_on_a_save_does_not_undo_a_later_one():
    """Moving into the pane beside waits for the plan edit being saved; a
    click straight back into the main pane meanwhile must win."""
    module = (WEB / "manuscript-split.js").as_posix()
    source = textwrap.dedent(f"""
        const Split = require({json.dumps(module)});
        const panes = {{ main: {{ name: 'main', slot: {{ chapter: {{ chapter: 'c1' }} }}, ids: {{}} }},
          beside: {{ name: 'beside', slot: {{ chapter: {{ chapter: 'c2' }} }}, ids: {{}} }} }};
        let active = panes.main; let release; let pending = true;
        const hub = {{ render() {{}}, rememberBeside() {{}}, currentBook() {{ return null; }},
          flushChapterDetails: () => {{ if (!pending) return Promise.resolve(); pending = false;
            return new Promise(resolve => {{ release = resolve; }}); }} }};
        const ctx = {{ view: {{ bookId: 'b' }}, panes, ids: {{}}, hub,
          deps: {{ escapeHtml: s => s, announceInteraction() {{}} }}, el: () => null, listen() {{}}, setHtml() {{}},
          activePane: () => active, otherPane: () => active === panes.main ? panes.beside : panes.main,
          setActivePane: pane => {{ active = pane; }} }};
        const api = Split.create(ctx);
        (async () => {{
          const toBeside = api.activatePane(panes.beside);
          const toMain = await api.activatePane(panes.main);
          release();
          const besideResult = await toBeside;
          const first = active.name;
          // With nothing pending, a switch still happens at once.
          const again = await api.activatePane(panes.beside);
          process.stdout.write(JSON.stringify({{ toMain, besideResult, first, again, last: active.name }}));
        }})().catch(error => {{ console.error(error.stack); process.exit(1); }});
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result == {"toMain": True, "besideResult": False, "first": "main", "again": True, "last": "beside"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_panel_tabs_open_every_tool_after_duplicate_toolbar_retirement():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = false; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        controller.init();
        const states = [];
        for (const tab of ['plan', 'draft', 'world', 'search', 'style', 'insights', 'trash']) {
          handlers.get('manuscript-side-tabs:click')({target:{closest:() => ({dataset:{sideTab:tab}})}});
          states.push({tab:controller.view.sideTab, open:controller.view.sideOpen,
            visible:!control('manuscript-side').classList.has('hidden')});
          handlers.get('manuscript-side-close:click')();
          states.push({open:controller.view.sideOpen,
            visible:!control('manuscript-side').classList.has('hidden')});
        }
        return states;
    """)
    expected = []
    for tab in ('plan', 'draft', 'world', 'search', 'style', 'insights', 'trash'):
        expected.extend([{'tab': tab, 'open': True, 'visible': True},
                         {'open': False, 'visible': False}])
    assert result == expected


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_revisiting_loaded_workspace_does_not_cancel_pending_chapter_open():
    result = _run(SPLIT_HARNESS + """
        let release;
        beforeRead = async url => {
          if (url.includes('/manuscript/chapter') && url.includes('chapter=Two'))
            await new Promise(resolve => { release = resolve; });
        };
        const opening = controller.openChapter('Book', 'Two');
        while (!release) await Promise.resolve();
        await controller.load();
        release();
        const opened = await opening;
        return { returned: opened?.chapter || null, active: controller.view.chapter?.chapter };
    """)
    assert result == {"returned": "Two", "active": "Two"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_any_two_versions_compare_side_by_side_from_the_named_ones():
    copies = {"20261101T100000": "One two three.\n\nOld paragraph.\n\nSame.",
              "20261102T100000": "One two four.\n\nSame.\n\nNew paragraph."}
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = true; const announcements = []; const state = { activeWorldId: 'w1' }; const controller")
                  .replace("updated_at: 1, history: [],", "updated_at: 1, history: server.history || [],")
                  .replace("if (url.includes('/manuscript/chapter')) {", """if (url.includes('/manuscript/history')) {
        return json({ markdown: server.copies[new URL(url, 'http://atlas').searchParams.get('stamp')] });
      }
      if (url.includes('/manuscript/chapter')) {""") + """
        server.books = [{ id: 'Book', title: 'Book', words: 4, target_words: 0, goals: { daily_words: 0, log: {} },
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 3, target_words: 0 }] }];
        server.copies = """ + json.dumps(copies) + """;
        server.history = [{ stamp: '20261102T100000', bytes: 40, name: '' }, { stamp: '20261101T100000', bytes: 40, name: 'Draft one' }];
        server.chapter = { markdown: 'One two four.\\n\\nSame.', version: 'v1' };
        controller.init();
        await controller.load();
        const reads = () => calls.filter(row => row.url.includes('/manuscript/history')).length;
        const two = await controller.compareVersions('20261101T100000', '20261102T100000');
        const side = control('manuscript-diff-body').innerHTML;
        const picker = control('manuscript-diff-from').innerHTML;
        const info = control('manuscript-diff-info').textContent;
        const readsAfterTwo = reads();
        await controller.compareVersions('20261101T100000', '');
        const againstNow = control('manuscript-diff-body').innerHTML;
        handlers.get('manuscript-diff-side:click')();
        const inline = control('manuscript-diff-body').innerHTML;
        return { kinds: two.rows.map(row => row.kind), side, picker, info, readsAfterTwo, readsAfterNow: reads(), againstNow, inline,
                 open: controller.view.diffOpen };
    """)
    assert result["kinds"] == ["change", "delete", "equal", "insert"]
    side = result["side"]
    assert side.count('class="ms-diff-row') == 5 and "<del>three.</del>" in side and "<ins>four.</ins>" in side
    # Nothing can be put back into a saved copy; into the chapter now, it can.
    assert "data-diff-restore" not in side and "data-diff-restore" in result["againstNow"]
    assert '<optgroup label="Named versions"><option value="20261101T100000" selected>Draft one · ' in result["picker"]
    assert result["info"].startswith("Draft one · ") and "1 changed, 1 removed, 1 added" in result["info"]
    # Each copy is read once while the comparison stays open.
    assert result["readsAfterTwo"] == 2 and result["readsAfterNow"] == 2
    assert "ms-diff-row" not in result["inline"] and 'class="ms-diff-change"' in result["inline"]
    assert result["open"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_typing_while_the_next_chapter_loads_is_saved_to_the_chapter_left():
    # The words reached a browser draft only, and the chapter they belonged
    # to offered them back later as "unsaved writing".
    result = _run(SAVING_HARNESS + """
        delayed = true;
        server.chapter = { markdown: 'One text', version: 'v1' };
        await controller.openChapter('Book', 'One');
        let releaseRead;
        beforeRead = url => url.includes('chapter=Two')
          ? new Promise(resolve => { releaseRead = resolve; }) : undefined;
        const navigation = controller.openChapter('Book', 'Two');
        for (let i = 0; i < 10; i++) await Promise.resolve();
        controller.onInput({ target: { value: 'One text typed late' } });
        server.chapter = { markdown: 'Two text', version: 'v2' };
        releaseRead();
        await navigation;
        const saves = calls.filter(row => row.body?.action === 'save_chapter');
        return { opened: controller.view.chapter.chapter, text: controller.view.text,
                 saved: saves.map(row => [row.body.chapter, row.body.markdown]),
                 draft: store.has(manuscript.draftKey('w1', 'Book', 'One')) };
    """)
    assert result["opened"] == "Two"
    assert result["saved"] == [["One", "One text typed late"]]
    assert result["draft"] is False


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_draft_answered_after_the_pane_moved_on_is_not_applied_to_the_new_chapter():
    result = _run(HARNESS.replace(
        "requestConfirmation: async () => confirmAnswer,",
        "requestConfirmation: () => new Promise(resolve => { answer = resolve; }),",
    ).replace("const controller", "let answer; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: ['One', 'Two'].map(file => ({ file, title: file, status: 'draft', words: 0, target_words: 0 })) }];
        server.chapter = { markdown: 'One text', version: 'v1' };
        store.set(manuscript.draftKey('w1', 'Book', 'One'),
                  JSON.stringify({ text: 'One draft', version: 'v1', at: 1 }));
        controller.init();
        const loading = controller.load();
        for (let i = 0; i < 20 && !answer; i++) await new Promise(resolve => setImmediate(resolve));
        const asking = answer;
        answer = null;
        server.chapter = { markdown: 'Two text', version: 'v2' };
        await controller.openChapter('Book', 'Two');
        asking(true);
        await loading;
        await runTimers();
        const saves = calls.filter(row => row.body?.action === 'save_chapter');
        return { opened: controller.view.chapter.chapter, text: controller.view.text,
                 saved: saves.map(row => [row.body.chapter, row.body.markdown]),
                 kept: store.has(manuscript.draftKey('w1', 'Book', 'One')) };
    """)
    assert result["opened"] == "Two"
    assert result["text"] == "Two text"
    assert result["saved"] == []
    assert result["kept"] is True  # Offered again when One opens.


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_empty_draft_is_not_offered_over_a_written_chapter():
    result = _run(HARNESS.replace("const controller", "let confirmAnswer = true; const announcements = []; const state = { activeWorldId: 'w1' }; const controller") + """
        server.books = [{ id: 'Book', title: 'Book', words: 0, target_words: 0,
          chapters: [{ file: 'One', title: 'One', status: 'draft', words: 0, target_words: 0 }] }];
        server.chapter = { markdown: 'Saved text', version: 'v1' };
        store.set(manuscript.draftKey('w1', 'Book', 'One'),
                  JSON.stringify({ text: '', version: 'v1', at: 1 }));
        controller.init();
        await controller.load();
        await runTimers();
        const saves = calls.filter(row => row.body?.action === 'save_chapter');
        return { text: controller.view.text, saves: saves.length,
                 draft: store.has(manuscript.draftKey('w1', 'Book', 'One')) };
    """)
    assert result == {"text": "Saved text", "saves": 0, "draft": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_only_an_author_emptied_chapter_asks_the_server_to_clear_it():
    result = _run(SAVING_HARNESS + """
        delayed = true;
        server.chapter = { markdown: 'One text', version: 'v1' };
        await controller.openChapter('Book', 'One');
        controller.onInput({ target: { value: '' } });
        await controller.save();
        const saves = calls.filter(row => row.body?.action === 'save_chapter');
        return saves.map(row => [row.body.markdown, row.body.clear === true]);
    """)
    assert result == [["", True]]
