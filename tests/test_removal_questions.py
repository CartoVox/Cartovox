"""Lexicon roots, drawn ties, invitation notes and detail sections ask before they go."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
ASK = "Delete {name}? This cannot be undone."


def test_those_four_removals_ask_the_same_question_other_removals_use():
    lexicon = (WEB / "lexicon.js").read_text(encoding="utf-8")
    relations = (WEB / "relations-graph.js").read_text(encoding="utf-8")
    invites = (WEB / "invite-grants.js").read_text(encoding="utf-8")
    sections = (WEB / "detail-sections.js").read_text(encoding="utf-8")
    for source in (lexicon, relations, invites, sections):
        assert ASK in source
        assert "requestConfirmation" in source
    # The click asks first; the removal itself still happens after a yes.
    assert "action === 'remove') {\n        change({ action: 'remove'" not in lexicon
    assert "askRemove(name)" in lexicon
    assert "data-relation-remove]')?.addEventListener('click', () => { changeTie({action: 'remove', id}); });" not in relations
    assert "await askRemove(" in relations
    assert "if (typeof ask === 'function' && !await ask({" in invites
    assert "remove.addEventListener('click', () => removeSection(section.id));" not in sections
    assert "askRemoveSection(section)" in sections
