"""Suggest mode: tracked insertions and deletions saved with the chapter,
accepted or rejected in the editor, and left out of every export."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, read_chapter
from world.manuscript.metrics import count_words, suggested_words
from world.manuscript.suggestions import as_accepted, as_written, count, settled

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


def _plain_lists(markdown):
    markdown = re.sub(r"(?m)^(\d+)\)", r"\1.", re.sub(r"(?m)^- ", "* ", markdown))
    return re.sub(r"\n{3,}", "\n\n", markdown)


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
      // Undo passes through untracked.
      const undone=state.tr.insertText('x',1).setMeta('history$',{redo:false});
      const untouched=S.track(kit,undone,state)===undone;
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


STRUCTURE = r"""
  const web=process.argv[1],kit=require(web+'/vendor/atlas-editor.min.js'),S=require(web+'/manuscript-suggest.js');
  const who={by:'Ann Lee',now:Date.UTC(2026,10,11,14,30,15)};
  let state;
  const start=md=>{state=kit.EditorState.create({doc:kit.parseMarkdown(md)});};
  const run=tr=>{state=state.apply(S.track(kit,tr,state,who));};
  const sel=(a,b=a)=>{state=state.apply(state.tr.setSelection(kit.TextSelection.create(state.doc,a,b)));};
  const md=()=>kit.serializeMarkdown(state.doc);
  const settle=accept=>kit.serializeMarkdown(state.apply(S.resolve(state,null,accept,kit)).doc);
  const sample=()=>({md:md(),accepted:settle(true),rejected:settle(false),count:S.count(md()),
    jsAccepted:S.accepted(md()),jsOriginal:S.original(md()),jsSettled:S.settled(md())});
  const out={};
  // Enter between two words: the break is proposed, its space struck.
  start('One two.'); sel(4); run(state.tr.split(4)); out.split=sample();
  // Backspace at a paragraph's start proposes the join, and goes on into
  // the paragraph before.
  start('One two.\n\nThree four.'); const cut=state.doc.child(0).nodeSize; sel(cut+1);
  run(state.tr.join(cut)); out.caret=[state.selection.head,cut-1]; out.join=sample();
  // Wrapping paragraphs in a list proposes the list.
  start('Alpha.\n\nBeta.'); sel(1,state.doc.content.size-1);
  kit.wrapInList(state.schema.nodes.bullet_list)(state,run); out.list=sample();
  // Enter inside a list item proposes the new item.
  start('- ab\n- cd'); sel(4); kit.splitListItem(state.schema.nodes.list_item)(state,run); out.item=sample();
  // A deletion across a paragraph break strikes the break with the text.
  start('abXX\n\nYYcd'); sel(3,9); run(state.tr.deleteSelection()); out.across=sample();
  // Taking a paragraph out of a list proposes it out: the list splits
  // around it and the item, a list of its own, is proposed for removal.
  const at=text=>{let found=0;state.doc.descendants((node,pos)=>{if(!found&&node.isText&&node.text.includes(text))found=pos+node.text.indexOf(text);});return found;};
  start('- one\n- two\n- three'); sel(at('two')+1); kit.liftListItem(state.schema.nodes.list_item)(state,run); out.lift=sample();
  start('1. one\n2. two'); sel(at('one')+1); kit.liftListItem(state.schema.nodes.list_item)(state,run); out.liftFirst=sample();
  // Enter twice at a list's end: the proposed item leaves the list as a
  // proposed paragraph, not a second suggestion.
  start('- one\n\nAfter.'); sel(at('one')+3);
  const enter=kit.chainCommands(kit.splitListItem(state.schema.nodes.list_item),kit.baseKeymap.Enter);
  enter(state,run); enter(state,run); out.enterTwice=sample();
  // Pasting paragraphs with a list in them proposes the list too, and
  // rejecting takes it all away.
  start('xy'); const pasted=kit.parseMarkdown('P1\n\n- L1\n- L2\n\nP2');
  sel(2); run(state.tr.replaceSelection(pasted.slice(1,pasted.content.size-1,true))); out.paste=sample();
  // An input method's composition, marked once it is done.
  start('Hello world.'); const base=state.doc;
  state=state.apply(state.tr.insertText('k',7,12)); state=state.apply(state.tr.insertText('\u304b',7,8));
  state=state.apply(S.trackComposition(kit,base,state,who)); out.ime=sample();
  out.rows=S.ranges(state.doc).map(row=>[row.kind,row.type,row.text,row.by,row.at]);
  process.stdout.write(JSON.stringify(out));
"""


def test_breaks_joins_lists_and_compositions_are_tracked():
    result = _node(STRUCTURE)
    split = result["split"]
    assert "<!-- atlas:break ins id=" in split["md"] and 'by="Ann Lee" at=2026-11-11T14:30:15Z' in split["md"]
    assert split["rejected"] == "One two." and split["accepted"] == "One\n\ntwo."
    assert result["join"]["md"].count("atlas:break del") == 1
    assert result["join"]["accepted"] == "One two.Three four." and result["join"]["rejected"] == "One two.\n\nThree four."
    assert result["caret"][0] == result["caret"][1]
    assert result["list"]["md"].startswith("<!-- atlas:list ins id=")
    assert result["list"]["rejected"] == "Alpha.\n\nBeta." and result["list"]["accepted"] == "* Alpha.\n\n* Beta."
    assert result["item"]["rejected"] == "* ab\n* cd" and result["item"]["accepted"] == "* a\n* b\n* cd"
    assert result["across"]["accepted"] == "abcd" and result["across"]["rejected"] == "abXX\n\nYYcd"
    assert result["across"]["count"] == 1
    assert result["ime"]["accepted"] == "Hello \u304b." and result["ime"]["rejected"] == "Hello world."
    assert result["rows"] == [["del", "text", "world", "Ann Lee", "2026-11-11T14:30:15Z"],
                              ["ins", "text", "\u304b", "Ann Lee", "2026-11-11T14:30:15Z"]]
    lift = result["lift"]
    assert "<!-- atlas:list del id=" in lift["md"] and lift["count"] == 1
    assert lift["rejected"] == "* one\n* two\n* three" and lift["accepted"] == "* one\n\ntwo\n\n* three"
    assert result["liftFirst"]["rejected"] == "1. one\n2. two" and result["liftFirst"]["accepted"] == "one\n\n2. two"
    assert result["enterTwice"]["md"].count("atlas:") == 1 and "atlas:break ins" in result["enterTwice"]["md"]
    paste = result["paste"]
    assert "<!-- atlas:list ins id=" in paste["md"] and paste["count"] == 1
    assert paste["rejected"] == "xy" and paste["accepted"] == "xP1\n\n* L1\n* L2\n\nP2y"
    for name in ("split", "join", "list", "item", "across", "ime", "lift", "liftFirst", "enterTwice", "paste"):
        sample = result[name]
        # The Markdown readers (JS and Python) agree with the editor.
        # A list proposed out of another reads back as its own list beside
        # it: the same Markdown, give or take blank lines and which bullet
        # or delimiter keeps neighbouring lists apart.
        # An empty proposed paragraph leaves its blank line behind.
        loose = name.startswith("lift") or name == "enterTwice"
        same = (lambda a, b: _plain_lists(a) == _plain_lists(b)) if loose else str.__eq__
        if not name.startswith("lift"):
            assert same(sample["jsOriginal"], sample["rejected"]), name
            assert same(as_written(sample["md"]), sample["rejected"]), name
        assert same(sample["jsAccepted"], sample["accepted"]), name
        assert same(as_accepted(sample["md"]), sample["accepted"]), name
        assert as_written(sample["md"]) == sample["jsOriginal"], name
        assert settled(sample["md"]) == sample["jsSettled"], name
        assert count(sample["md"]) == sample["count"], name


def test_counts_leave_pending_suggestions_out_and_count_proposals_apart():
    text = ('She <!-- atlas:del id=s1 by="Ann" at=2026-11-11T14:30Z -->walked slowly<!-- /atlas:del -->'
            '<!-- atlas:ins id=s2 by="Ann" -->ran very fast<!-- /atlas:ins --> home.')
    assert count_words(text) == 2
    assert suggested_words(text) == 3
    result = _node(r"""
      const web=process.argv[1],P=require(web+'/prose-analysis.js');
      const text='She <!-- atlas:del id=s1 by="Ann" at=2026-11-11T14:30Z -->walked slowly<!-- /atlas:del -->'
        +'<!-- atlas:ins id=s2 by="Ann" -->ran very fast<!-- /atlas:ins --> home.';
      const result=P.analyze(text);
      process.stdout.write(JSON.stringify({words:P.wordCount(text),suggested:P.suggestedWordCount(text),
        analyzed:result.words,proposed:P.summarize?P.summarize(result).overview.suggestedWords:result.suggestedWords}));
    """)
    assert result["words"] == 2 and result["analyzed"] == 2
    assert result["suggested"] == 3 and result["proposed"] == 3


def test_the_chapter_list_counts_each_chapters_suggestions(tmp_path):
    from world.manuscript.books import list_manuscript
    world = tmp_path / "world"
    world.mkdir()
    create_book(str(world), "Novel")
    create_chapter(str(world), "Novel", "One", markdown=SUGGESTED)
    create_chapter(str(world), "Novel", "Two", markdown="Nothing proposed.\n")
    rows = {row["title"]: row for row in list_manuscript(str(world))["books"][0]["chapters"]}
    assert rows["One"]["suggestions"] == 3 and rows["One"]["suggested_words"] == 5
    assert rows["One"]["words"] == 2
    assert rows["Two"]["suggestions"] == 0
