"""Suggest mode: tracked insertions and deletions saved with the chapter,
accepted or rejected in the editor, and left out of every export."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, read_chapter
from world.manuscript.suggestions import as_accepted, as_written

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
SUGGESTED = ("She <!-- atlas:del id=s1 -->walked<!-- /atlas:del --><!-- atlas:ins id=s2 -->ran"
             " **fast**<!-- /atlas:ins --> home.\n\n<!-- atlas:ins id=s3 -->A new line.<!-- /atlas:ins -->\n")


def test_a_chapter_reads_as_written_or_as_accepted():
    assert as_written(SUGGESTED) == "She walked home.\n\n\n"
    assert as_accepted(SUGGESTED) == "She ran **fast** home.\n\nA new line.\n"
    assert as_written("No suggestions here.") == "No suggestions here."


def test_suggestions_are_saved_with_the_chapter_and_never_exported(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    create_book(str(world), "Novel")
    create_chapter(str(world), "Novel", "One", markdown=SUGGESTED)
    assert read_chapter(str(world), "Novel", "One")["markdown"] == SUGGESTED
    for fmt in ("markdown", "html"):
        exported = Path(export_book(str(world), "Novel", fmt)["path"]).read_text(encoding="utf-8")
        assert "walked" in exported and "ran" not in exported and "atlas:" not in exported, fmt
        assert "A new line" not in exported, fmt


def _node(script):
    if not NODE:
        pytest.skip("node is required")
    result = subprocess.run([NODE, "-e", script, str(WEB)], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_typing_and_deleting_in_suggest_mode_are_tracked_and_resolved():
    result = _node(r"""
      const web=process.argv[1],kit=require(web+'/vendor/atlas-editor.min.js'),S=require(web+'/manuscript-suggest.js');
      let state=kit.EditorState.create({doc:kit.parseMarkdown('She walked home.')});
      const run=tr=>{state=state.apply(S.track(kit,tr,state));};
      state=state.apply(state.tr.setSelection(kit.TextSelection.create(state.doc,5,11)));
      for(const letter of 'ran')run(state.tr.insertText(letter,state.selection.from,state.selection.to));
      const typed=kit.serializeMarkdown(state.doc);
      // Backspace over typed text removes it; over written text strikes it.
      let head=state.selection.head;run(state.tr.delete(head-1,head));
      const end=state.doc.content.size-2;
      state=state.apply(state.tr.setSelection(kit.TextSelection.create(state.doc,end)));
      head=state.selection.head;run(state.tr.delete(head-1,head));
      const struck=kit.serializeMarkdown(state.doc),caret=state.selection.head;
      const rows=S.ranges(state.doc);
      const one=kit.serializeMarkdown(state.apply(S.resolve(state,[rows[0].id],true)).doc);
      const all=kit.serializeMarkdown(state.apply(S.resolve(state,null,true)).doc);
      const none=kit.serializeMarkdown(state.apply(S.resolve(state,null,false)).doc);
      // Undo and structure pass through untracked.
      const split=state.tr.split(3);
      const untouched=S.track(kit,split,state)===split;
      process.stdout.write(JSON.stringify({typed,struck,caret,end,rows:rows.map(r=>[r.kind,r.text]),one,all,none,untouched,
        count:S.count(struck),accepted:S.accepted(struck),original:S.original(struck)}));
    """)
    assert result["typed"].startswith("She <!-- atlas:del id=") and ">walked<!-- /atlas:del -->" in result["typed"]
    assert ">ran<!-- /atlas:ins --> home." in result["typed"]
    assert result["rows"] == [["del", "walked"], ["ins", "ra"], ["del", "e"]]
    # Backspace leaves the caret before the letter it struck.
    assert result["caret"] == result["end"] - 1
    assert result["count"] == 3
    assert result["accepted"] == "She ra hom." and result["original"] == "She walked home."
    assert result["all"] == "She ra hom." and result["none"] == "She walked home."
    assert result["one"].startswith("She <!-- atlas:ins") and "walked" not in result["one"]
    assert result["untouched"]
