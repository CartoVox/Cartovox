"""Executable contract for the example-world card.

Two behaviours here were bugs first. The card is drawn in more than one place
and one of them is re-rendered by the Library, so a single bound listener and a
single render were both wrong; and the server marks the project a moment after
it accepts the job, so a module that stopped asking on one "absent" left the
button inviting a second build of work already running.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "example-world.js").as_posix()
    language_module = (WEB / "interface-language.js").as_posix()
    french_catalog = (WEB / "locales" / "fr.json").as_posix()
    source = textwrap.dedent(f"""
        const exampleWorld = require({json.dumps(module)});
        const interfaceLanguage = require({json.dumps(language_module)});
        const french = require({json.dumps(french_catalog)}).messages;

        function node(tag) {{
          const attributes = new Map();
          return {{
            tag, textContent: '', disabled: false, attributes,
            matches(selector) {{ return attributes.has(selector); }},
            setAttribute(name, value) {{ attributes.set(name, value); }},
          }};
        }}

        /* Two mounts, as the real page has: the Create card and the Library's
           empty state. */
        const createButton = node('button');
        createButton.setAttribute('data-example-world-action', '');
        const createNote = node('p');
        createNote.setAttribute('data-example-world-note', '');
        const libraryButton = node('button');
        libraryButton.setAttribute('data-example-world-action', '');
        const libraryNote = node('p');
        libraryNote.setAttribute('data-example-world-note', '');

        let mounts = [createButton, createNote, libraryButton, libraryNote];
        const listeners = new Map();
        const languageEvents = new EventTarget();
        const document = {{
          defaultView: languageEvents,
          querySelectorAll(selector) {{
            return mounts.filter(item => item.attributes.has(
              selector.replace('[', '').replace(']', '')));
          }},
          addEventListener(type, handler) {{
            const rows = listeners.get(type) || [];
            rows.push(handler);
            listeners.set(type, rows);
          }},
          dispatch(type, detail) {{
            for (const handler of [...(listeners.get(type) || [])]) {{
              handler(detail || {{ type }});
            }}
          }},
        }};

        const requests = [];
        let answers = [];
        const fetchStub = async (url, options) => {{
          requests.push({{ url, method: (options && options.method) || 'GET', opened: [...opened] }});
          const answer = answers.shift() || {{ ok: true, body: {{ status: 'absent' }} }};
          return {{ ok: answer.ok !== false, status: answer.status || 200,
                   json: async () => answer.body }};
        }};

        const opened = [];
        const startedJobs = [];
        const reviewed = [];
        const timers = [];
        let now = 1000;
        const controller = exampleWorld.create({{
          document,
          fetch: fetchStub,
          openWorld: id => opened.push(id),
          startJob: (id, options) => {{ startedJobs.push({{ id, options }}); return true; }},
          reviewUnusable: id => reviewed.push(id),
          setTimeout: (callback) => {{ timers.push(callback); return timers.length; }},
          clearTimeout: () => {{}},
        }});

        const labels = () => [createButton.textContent, libraryButton.textContent];
        const notes = () => [createNote.textContent, libraryNote.textContent];

        /* Node refuses to guess a module format when `require` and top-level
           await appear together, so the body runs inside an async function. */
        (async () => {{
        {script}
        }})();
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_every_mount_shows_the_same_answer_and_states_the_cost_first():
    result = _run("""
      answers = [{ ok: true, body: { status: 'absent',
        cost: { seconds: [80, 300], estimated_mb: 275 } } }];
      await controller.refresh();
      process.stdout.write(JSON.stringify({ labels: labels(), notes: notes() }));
    """)
    assert result["labels"] == ["Build the example world"] * 2
    # The cost belongs in front of the click, on both cards.
    for note in result["notes"]:
        assert note == ("Takes about 80 seconds on an M5 Pro Mac, up to 5 minutes "
                        "on slower machines, and about 275 MB of disk.")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_language_switch_rephrases_the_loaded_example_cost_in_each_mount():
    result = _run("""
      answers = [{ ok: true, body: { status: 'absent',
        cost: { seconds: [80, 300], estimated_mb: 275, text: 'English server prose' } } }];
      controller.init();
      await new Promise(resolve => setImmediate(resolve));
      globalThis.AtlasInterfaceLanguage = {t: (key, values) =>
        interfaceLanguage.message(french, key, values)};
      languageEvents.dispatchEvent(new Event('atlas:interface-language-changed'));
      const inFrench = notes();
      controller.dispose();
      delete globalThis.AtlasInterfaceLanguage;
      languageEvents.dispatchEvent(new Event('atlas:interface-language-changed'));
      process.stdout.write(JSON.stringify({inFrench, afterDispose: notes(), requests: requests.length}));
    """)
    assert result["inFrench"] == [
        "Prend environ 80 secondes sur un Mac équipé d’une puce M5 Pro, jusqu’à "
        "5 minutes sur les machines plus lentes, et occupe environ 275\u00a0Mo sur le disque."
    ] * 2
    assert result["afterDispose"] == result["inFrench"]
    assert result["requests"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_mount_drawn_later_is_filled_in_from_the_answer_already_held():
    """The Library re-renders its empty state; a blank button is a bug."""
    result = _run("""
      answers = [{ ok: true, body: { status: 'ready', world_id: 'world_x' } }];
      controller.init();
      await new Promise(resolve => setImmediate(resolve));
      // The Library redraws: fresh markup, empty labels.
      libraryButton.textContent = '';
      libraryNote.textContent = '';
      document.dispatch(exampleWorld.MOUNT_EVENT);
      await new Promise(resolve => setImmediate(resolve));
      process.stdout.write(JSON.stringify({
        labels: labels(), requests: requests.length }));
    """)
    assert result["labels"] == ["Open the example world"] * 2
    # Answered from the state already held rather than asking again.
    assert result["requests"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_one_delegated_listener_serves_a_card_the_library_replaced():
    result = _run("""
      answers = [
        { ok: true, body: { status: 'absent' } },
        { ok: true, body: { status: 'started', world_id: 'world_x' } },
        { ok: true, body: { status: 'building', world_id: 'world_x' } },
      ];
      controller.init();
      await new Promise(resolve => setImmediate(resolve));
      // A button that did not exist when init() ran.
      const replacement = node('button');
      replacement.setAttribute('data-example-world-action', '');
      mounts = [replacement, createNote, libraryNote];
      document.dispatch('click', { target: { closest: () => replacement },
                                   preventDefault() {} });
      await new Promise(resolve => setImmediate(resolve));
      await new Promise(resolve => setImmediate(resolve));
      process.stdout.write(JSON.stringify({
        methods: requests.map(row => row.method),
        label: replacement.textContent }));
    """)
    # GET on init, POST from the replaced button, GET to confirm.
    assert result["methods"] == ["GET", "POST", "GET"]
    assert result["label"] == "Building the example world…"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_build_just_started_is_not_reported_as_absent():
    """The server marks the project a moment after accepting the job. Showing
    "Build the example world" in that window invites a second click."""
    result = _run("""
      answers = [
        { ok: true, body: { status: 'absent' } },
        { ok: true, body: { status: 'started', world_id: 'world_x' } },
        { ok: true, body: { status: 'absent' } },
      ];
      controller.init();
      await new Promise(resolve => setImmediate(resolve));
      await controller.activate();
      process.stdout.write(JSON.stringify({
        labels: labels(), polling: timers.length }));
    """)
    assert result["labels"] == ["Building the example world…"] * 2
    # And it keeps asking, so it recovers on its own.
    assert result["polling"] >= 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_ready_example_opens_instead_of_building_a_second_one():
    result = _run("""
      answers = [{ ok: true, body: { status: 'ready', world_id: 'world_x' } }];
      await controller.refresh();
      await controller.activate();
      process.stdout.write(JSON.stringify({
        opened, methods: requests.map(row => row.method) }));
    """)
    assert result["opened"] == ["world_x"]
    assert "POST" not in result["methods"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_installed_example_opens_before_missing_plates_start():
    result = _run("""
      answers = [
        { ok: true, body: { status: 'absent', bundled: true } },
        { ok: true, body: { status: 'installed', world_id: 'new-world', plates: 'missing' } }
      ];
      await controller.refresh();
      await controller.activate();
      console.log(JSON.stringify({ opened, requests }));
    """)
    assert result["opened"] == ["new-world"]
    assert result["requests"][-1] == {
        "url": "/api/worlds/new-world/atlas/render-variants", "method": "POST", "opened": ["new-world"]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_accepted_build_joins_the_standard_generation_job_ui():
    result = _run("""
      answers = [
        { ok: true, body: { status: 'absent', recipe: {
          tier: 'quick', atlas: true, atlas_options: { quality: 'draft' } } } },
        { ok: true, body: { status: 'started', world_id: 'world_x' } },
        { ok: true, body: { status: 'building', world_id: 'world_x' } },
      ];
      await controller.refresh();
      await controller.activate();
      const job = startedJobs[0];
      process.stdout.write(JSON.stringify({
        count: startedJobs.length, id: job.id,
        kind: job.options.kind, startText: job.options.startText,
        subtitle: job.options.subtitle, doneText: job.options.doneText,
        labels: labels(), hooks: {
          complete: typeof job.options.onComplete,
          failure: typeof job.options.onFailure,
          cancel: typeof job.options.onCancel,
        },
      }));
    """)
    assert result["count"] == 1
    assert result["id"] == "world_x"
    assert result["kind"] == "generation"
    assert result["startText"] == "Starting the example world…"
    # The tier and finish the server's recipe builds, not "Publication".
    assert result["subtitle"] == "Example world · Quick simulation · Draft atlas"
    assert "Example world ready" in result["doneText"]
    assert result["labels"] == ["Building the example world…"] * 2
    assert result["hooks"] == {
        "complete": "function", "failure": "function", "cancel": "function"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_incomplete_example_opens_its_library_recovery_path():
    result = _run("""
      await controller.render({ status: 'unusable', world_id: 'world_broken' });
      await controller.activate();
      process.stdout.write(JSON.stringify({
        reviewed, labels: labels(), notes: notes(),
        methods: requests.map(row => row.method),
      }));
    """)
    assert result["reviewed"] == ["world_broken"]
    assert result["labels"] == ["Review the incomplete example"] * 2
    assert all("move it to Trash" in note for note in result["notes"])
    assert "POST" not in result["methods"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_refused_build_explains_itself_rather_than_failing_silently():
    result = _run("""
      answers = [
        { ok: true, body: { status: 'absent' } },
        { ok: false, status: 409, body: { error: 'Already building something' } },
        { ok: true, body: { status: 'absent' } },
      ];
      await controller.refresh();
      await controller.activate();
      process.stdout.write(JSON.stringify({ notes: notes(), labels: labels() }));
    """)
    for note in result["notes"]:
        assert note == "Already building something"
    # And the offer comes back rather than staying stuck on "Starting…".
    assert result["labels"] == ["Build the example world"] * 2
