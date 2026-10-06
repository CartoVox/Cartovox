"""Late previews and edits cannot overwrite another draft's words."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which("node")
MODULE = Path(__file__).resolve().parents[1] / "web/lore-writing-tools.js"


@pytest.mark.skipif(not NODE, reason="node is required for the draft controller")
@pytest.mark.parametrize("scenario", ["late_edit", "closed_editor", "stale_apply", "stale_undo"])
def test_link_review_respects_draft_ownership_and_newer_input(scenario):
    harness = r"""
      const nodes = [];
      function node(tag) {
        const result = {tag, textContent:'', value:'', children:[], attrs:{}, listeners:{},
          setAttribute(key,value){this.attrs[key]=value;},
          append(...items){this.children.push(...items);},
          replaceChildren(...items){this.children=items;},
          addEventListener(key,handler){this.listeners[key]=handler;}, focus(){}};
        nodes.push(result); return result;
      }
      const text = node('textarea'); text.value='Ada arrived.';
      let live=true, release, changes=0;
      const panel=tools.links({document:{createElement:node},text,
        changed:()=>{changes++;}, active:()=>live,
        api:()=>new Promise(resolve=>{release=resolve;})});
      const button=label=>nodes.find(n=>n.tag==='button'&&n.textContent===label);
      const status=nodes.find(n=>n.attrs.role==='status');
      const find=button('Find wiki links'), apply=button('Apply reviewed links'), undo=button('Undo link insertions');
      const pending=find.listeners.click();
      if(scenario==='late_edit')text.value='Newer words.';
      if(scenario==='closed_editor')live=false;
      release({text:'[[Ada]] arrived.',changes:[{before:'Ada',after:'[[Ada]]',target:'Ada',id:'ada'}],ambiguous:0});
      await pending;
      if(scenario==='stale_apply') {text.value='Newer words.';apply.listeners.click();}
      if(scenario==='stale_undo') {apply.listeners.click();text.value+=' Newer words.';undo.listeners.click();}
      return {value:text.value,changes,status:status.textContent,disabled:apply.disabled};
    """
    script = (f"const tools=require({json.dumps(str(MODULE))});const scenario={json.dumps(scenario)};"
              "(async()=>{" + harness + "})().then(r=>process.stdout.write(JSON.stringify(r)));")
    done = subprocess.run([NODE, "-e", script], text=True, capture_output=True, timeout=20)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    if scenario == "stale_undo":
        assert result["value"] == "[[Ada]] arrived. Newer words."
        assert result["changes"] == 1
    else:
        assert result["value"] == ("Ada arrived." if scenario == "closed_editor" else "Newer words.")
        assert result["changes"] == 0 and result["disabled"]
    if scenario in ("late_edit", "stale_apply"):
        assert "Draft changed" in result["status"]
