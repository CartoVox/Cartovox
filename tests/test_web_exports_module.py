"""The dialog's side of a web map or website export (web/web-exports.js)."""
from pathlib import Path

from tests.node_helpers import run_commonjs

MODULE = Path(__file__).resolve().parents[1] / "web" / "web-exports.js"
SETUP = """
  const node = () => ({hidden: true, textContent: '', on: {}, removeAttribute(name) { delete this[name]; },
    addEventListener(kind, act) { this.on[kind] = act; }, click() { this.clicked = (this.clicked || 0) + 1; }});
  const nodes = {bar: node(), status: node(), start: node(), stop: node(), link: node()};
  const asked = [], told = [], seen = [];
  const win = {AtlasJobPresentation: {stepText: job => job.current_step, plainTimeLeft: job => `${job.eta} s left`},
    setTimeout: act => { seen.push([nodes.status.textContent, nodes.bar.value ?? null, nodes.stop.hidden]);
      setImmediate(act); },
    fetch: async (url, options) => { asked.push([url, options.body ? JSON.parse(options.body) : null]);
      const [ok, body] = answer(url); return {ok, json: async () => body}; }};
  const made = api.createExport({nodes, win, finished: (...row) => told.push(row)});
"""


def test_an_export_is_followed_and_its_file_saved():
    result = run_commonjs(MODULE, """
      const steps = [{status: 'running', current_step: 'Map tiles: 0 of 60', progress: 3, eta: null},
        {status: 'running', current_step: 'Map tiles: 30 of 60', progress: 50, eta: 40},
        {status: 'completed', outputs: {web_export: {name: 'w_web-map.zip', url: '/file'}}}];
      const answer = url => url.endsWith('/web-exports') ? [true, {export_id: 'webexport_1'}] : [true, steps.shift()];
    """ + SETUP + """
      const going = await made.start('w 1', {kind: 'web-map'});
      return {going, asked, seen, told, link: nodes.link, status: nodes.status.textContent,
        start: nodes.start.disabled, stop: nodes.stop.hidden, running: made.running()};
    """)
    assert result["asked"][0] == ["/api/worlds/w%201/web-exports", {"kind": "web-map"}]
    assert result["asked"][1][0] == "/api/generate/status?world_id=webexport_1"
    assert result["seen"] == [["Map tiles: 0 of 60 · Measuring how long this will take", 3, False],
                              ["Map tiles: 30 of 60 · 40 s left", 50, False]]
    assert result["link"]["href"] == "/file" and result["link"]["download"] == "w_web-map.zip"
    assert result["link"]["clicked"] == 1 and result["link"]["hidden"] is False
    assert result["told"] == [["completed", "w_web-map.zip"]] and "Ready" in result["status"]
    assert result["start"] is False and result["stop"] is True and result["running"] is False


def test_stop_asks_once_and_says_what_is_kept():
    result = run_commonjs(MODULE, """
      let stopped = false;
      const answer = url => url.endsWith('/web-exports') ? [true, {export_id: 'webexport_1'}]
        : url.endsWith('/cancel') ? (stopped = true, [true, {}])
        : [true, stopped ? {status: 'cancelled'} : {status: 'running', progress: 10, eta: null}];
    """ + SETUP + """
      const going = made.start('w1', {});
      await new Promise(resolve => setTimeout(resolve, 20));
      await Promise.all([nodes.stop.on.click(), nodes.stop.on.click()]);
      await going;
      return {cancels: asked.filter(row => row[0].endsWith('/cancel')), status: nodes.status.textContent,
        file: nodes.link.hidden, told};
    """)
    assert result["cancels"] == [["/api/generate/cancel", {"world_id": "webexport_1"}]]
    assert result["status"].startswith("Export stopped.") and result["file"] is True
    assert result["told"][0][0] == "cancelled"


def test_a_refused_export_says_why():
    result = run_commonjs(MODULE, "const answer = () => [false, {error: 'Show a layer first.'}];" + SETUP + """
      const going = await made.start('w1', {});
      return {going, status: nodes.status.textContent, start: nodes.start.disabled};
    """)
    assert result == {"going": False, "status": "Show a layer first.", "start": False}


def test_stop_pressed_while_the_export_starts_is_kept():
    result = run_commonjs(MODULE, """
      let stopped = false, begin;
      const began = new Promise(resolve => { begin = resolve; });
      const answer = url => url.endsWith('/web-exports') ? [true, {export_id: 'webexport_1'}]
        : url.endsWith('/cancel') ? (stopped = true, [true, {}])
        : [true, stopped ? {status: 'cancelled'} : {status: 'completed', outputs: {}}];
    """ + SETUP + """
      const quick = win.fetch;
      win.fetch = async (url, options) => { if (url.endsWith('/web-exports')) await began; return quick(url, options); };
      const going = made.start('w1', {});
      nodes.stop.on.click();
      const said = nodes.status.textContent;
      begin();
      await going;
      return {said, cancels: asked.filter(row => row[0].endsWith('/cancel')), told};
    """)
    assert result["said"] == "Stopping…"
    assert result["cancels"] == [["/api/generate/cancel", {"world_id": "webexport_1"}]]
    assert result["told"][0][0] == "cancelled"
