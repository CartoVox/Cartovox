"""Comments: a note on the selected words grows a thread of replies, is
resolved and reopened, stays anchored in the chapter, and never reaches an
export."""
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, export_book, read_chapter
from world.manuscript.books import list_manuscript, update_manuscript
from world.manuscript.base import ManuscriptError

ANCHORED = "She <!-- atlas:note id=n1 -->walked<!-- /atlas:note --> home.\n"


def _command(world, **command):
    return update_manuscript(str(world), {"book": "Novel", "chapter": "One", **command})


def test_a_comment_holds_a_thread_and_is_resolved_and_reopened(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    create_book(str(world), "Novel")
    create_chapter(str(world), "Novel", "One", markdown=ANCHORED)

    first = _command(world, action="set_note", note="n1", text="Too plain a verb?", by="Ann")
    [comment] = first["notes"]["annotations"]
    assert comment["by"] == "Ann" and comment["text"] == "Too plain a verb?" and "resolved" not in comment
    # Who wrote it is kept from the first save; editing the words does not
    # hand the comment to someone else.
    _command(world, action="set_note", note="n1", text="Too plain a verb.", by="Ben")
    replied = _command(world, action="reply_note", note="n1", text="Strode, then.", by="Ben")
    [comment] = replied["notes"]["annotations"]
    assert comment["by"] == "Ann" and comment["text"] == "Too plain a verb."
    assert [(row["text"], row["by"]) for row in comment["replies"]] == [("Strode, then.", "Ben")]
    assert comment["replies"][0]["at"] > 0

    resolved = _command(world, action="set_note", note="n1", text="Too plain a verb.", resolved=True)
    [comment] = resolved["notes"]["annotations"]
    assert comment["resolved"] is True and comment["resolved_at"] > 0 and len(comment["replies"]) == 1
    rows = list_manuscript(str(world))["books"][0]["chapters"]
    assert rows[0]["annotations"][0]["resolved"] is True
    # A reply reopens a resolved comment; so does Reopen.
    reopened = _command(world, action="reply_note", note="n1", text="Not yet.", by="Ann")
    assert "resolved" not in reopened["notes"]["annotations"][0]
    _command(world, action="set_note", note="n1", text="Too plain a verb.", resolved=True)
    again = _command(world, action="set_note", note="n1", text="Too plain a verb.", resolved=False)
    assert "resolved" not in again["notes"]["annotations"][0]

    trimmed = _command(world, action="reply_note", note="n1", remove=0)
    assert [row["text"] for row in trimmed["notes"]["annotations"][0]["replies"]] == ["Not yet."]
    with pytest.raises(ManuscriptError):
        _command(world, action="reply_note", note="n1", text="   ")
    with pytest.raises(ManuscriptError):
        _command(world, action="reply_note", note="n9", text="Nobody here.")
    assert read_chapter(str(world), "Novel", "One")["annotations"][0]["replies"][0]["by"] == "Ann"

    # The anchor stays in the chapter like a suggestion's marker; no export
    # carries it, the comment or a reply.
    assert read_chapter(str(world), "Novel", "One")["markdown"] == ANCHORED
    for fmt in ("markdown", "html"):
        exported = Path(export_book(str(world), "Novel", fmt)["path"]).read_text(encoding="utf-8")
        assert "walked" in exported and "atlas:" not in exported, fmt
        assert "plain a verb" not in exported and "Not yet" not in exported, fmt

    # Removing the comment takes its thread with it.
    _command(world, action="set_note", note="n1", text="")
    assert read_chapter(str(world), "Novel", "One")["annotations"] == []
