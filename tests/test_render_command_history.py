"""Bounded Render Studio document history behavior."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "render-command-history.js"
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_history_orders_commands_clears_redo_and_bounds_memory():
    source = textwrap.dedent(f"""
      const historyTools=require({json.dumps(MODULE.as_posix())});
      let value={{n:0}},context=null;const states=[];
      const history=historyTools.create({{limit:2,apply:(next,nextContext)=>{{value=next;context=nextContext;}}}});
      const stop=history.subscribe(state=>states.push(state));
      history.record('first edit',{{n:0}},{{n:1}});value={{n:1}};
      history.record('second edit',{{n:1}},{{n:2}});value={{n:2}};
      history.record('third edit',{{n:2}},{{n:3}},{{before:{{selected:'old'}},after:{{selected:'new'}}}});value={{n:3}};
      const bounded=history.state();
      history.undo();const undone={{value,context,...history.state()}};
      history.redo();const redone={{value,context,...history.state()}};
      history.undo();
      history.record('replacement edit',{{n:2}},{{n:8}});value={{n:8}};
      const replacement=history.state();
      const noop=history.record('no change',{{n:8}},{{n:8}});
      stop();history.reset();
      process.stdout.write(JSON.stringify({{bounded,undone,redone,replacement,noop,states,value}}));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["bounded"]["undoCount"] == 2
    assert data["bounded"]["undoLabel"] == "third edit"
    assert data["undone"]["value"]["n"] == 2
    assert data["undone"]["context"] == {"selected": "old"}
    assert data["undone"]["redoLabel"] == "third edit"
    assert data["redone"]["value"]["n"] == 3
    assert data["redone"]["context"] == {"selected": "new"}
    assert data["replacement"]["redoCount"] == 0
    assert data["replacement"]["undoLabel"] == "replacement edit"
    assert data["noop"] is False
    assert any(state["lastAction"] == "Undid third edit." for state in data["states"])
