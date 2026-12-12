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


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_history_jumps_to_any_step_in_one_apply_and_keeps_the_rest():
    source = textwrap.dedent(f"""
      const historyTools=require({json.dumps(MODULE.as_posix())});
      let value={{n:0}},applied=0;
      const history=historyTools.create({{apply:next=>{{value=next;applied++;}}}});
      for (const n of [1,2,3,4]) history.record('edit '+n,{{n:n-1}},{{n}});
      const start=history.state();
      history.jump(1);const back={{value,applied,...history.state()}};
      history.jump(3);const forward={{value,applied,...history.state()}};
      const same=history.jump(3);
      history.jump(0);const origin={{value,...history.state()}};
      process.stdout.write(JSON.stringify({{start,back,forward,same,origin}}));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["start"]["undoLabels"] == ["edit 1", "edit 2", "edit 3", "edit 4"]
    assert data["back"]["value"] == {"n": 1} and data["back"]["applied"] == 1
    assert data["back"]["undoLabels"] == ["edit 1"]
    assert data["back"]["redoLabels"] == ["edit 2", "edit 3", "edit 4"]
    assert data["back"]["lastAction"] == "Went back to before edit 2."
    # The same step for the interface to say in its own language.
    assert data["back"]["lastStep"] == {"kind": "back", "label": "edit 2"}
    assert data["forward"]["lastStep"] == {"kind": "forward", "label": "edit 3"}
    assert data["start"]["lastStep"] is None
    assert data["forward"]["value"] == {"n": 3} and data["forward"]["applied"] == 2
    assert data["forward"]["redoLabels"] == ["edit 4"]
    assert data["same"] is False
    assert data["origin"]["value"] == {"n": 0} and data["origin"]["undoCount"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_ready_made_scene_is_one_undo_step():
    # Scene Studio's starters lay the place, set its time of day and light its
    # fires: three records the workspace folds into one, so one Undo empties
    # the canvas again and one Redo brings the whole place back.
    source = textwrap.dedent(f"""
      const historyTools=require({json.dumps(MODULE.as_posix())});
      let value={{n:0}};
      const history=historyTools.create({{apply:next=>{{value=next;}}}});
      history.record('earlier edit',{{n:-1}},{{n:0}});
      const mark=history.state().undoCount;
      history.record('create scene',{{n:0}},{{n:1}},{{before:{{selected:'a'}},after:{{selected:'b'}}}});
      history.record('change the scene sun',{{n:1}},{{n:2}});
      history.record('light the fires',{{n:2}},{{n:3}},{{before:{{selected:'c'}},after:{{selected:'d'}}}});value={{n:3}};
      const folded=history.fold(history.state().undoCount-mark);
      const after=history.state();
      history.undo();const undone=value;
      history.redo();const redone=value;
      process.stdout.write(JSON.stringify({{folded,after,undone,redone,single:history.fold(1)}}));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["folded"] is True and data["single"] is False
    assert data["after"]["undoCount"] == 2 and data["after"]["undoLabel"] == "create scene"
    assert data["undone"] == {"n": 0} and data["redone"] == {"n": 3}
