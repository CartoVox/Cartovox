"""The licence a tester accepts must be the licence the build ships.

Three things can silently drift apart here, and each one has bitten a project
before:

* `EULA.md` gets a new version line, and `desktop/version.py` keeps recording
  the old acceptance.
* `requirements.txt` gains a dependency that never reaches
  `THIRD-PARTY-NOTICES.md`.
* `LICENSE` reverts to something permissive, which would hand every recipient
  the right to resell the application the invite gate exists to control.

These tests fail loudly on all three.
"""

import re
from pathlib import Path

import pytest

from desktop.legal import (
    LEGAL_DOCUMENTS,
    MAX_LEGAL_BYTES,
    document_names,
    payload,
    plain_terms,
    read_document,
    resolve,
)
from desktop.version import EULA_EFFECTIVE_DATE, EULA_VERSION
from studio_routes.parsers import JsonResponse
from studio_routes.read import get_legal


ROOT = Path(__file__).resolve().parents[1]


def eula_markdown() -> str:
    return (ROOT / "EULA.md").read_text(encoding="utf-8")


def notices_markdown() -> str:
    return (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")


def collapsed(text: str) -> str:
    """Prose assertions must not care where a line happened to wrap."""
    return " ".join(text.split())


# --- the route ------------------------------------------------------------

def test_both_documents_are_served_over_the_legal_route():
    for key, (_filename, title) in LEGAL_DOCUMENTS.items():
        response = get_legal({"document": [key]})
        assert isinstance(response, JsonResponse)
        assert response.status == 200
        body = response.body
        assert body["document"] == key
        assert body["title"] == title
        assert body["version"] == EULA_VERSION
        assert body["effective_date"] == EULA_EFFECTIVE_DATE
        assert len(body["text"]) > 2000


def test_the_route_defaults_to_the_agreement_itself():
    assert get_legal({}).body["document"] == "eula"


def test_an_unknown_document_is_refused_rather_than_guessed():
    response = get_legal({"document": ["../../etc/passwd"]})
    assert response.status == 404
    assert "Unknown legal document" in response.body["error"]


def test_the_route_is_registered_for_the_dashboard():
    from studio_routes.registry import route_inventory

    identities = {row["identity"] for row in route_inventory()}
    assert "GET /api/legal" in identities


def test_the_document_list_is_published_for_the_settings_surface():
    response = get_legal({}).body
    assert {row["document"] for row in response["documents"]} == set(LEGAL_DOCUMENTS)
    assert {row["document"] for row in document_names()} == set(LEGAL_DOCUMENTS)


# --- presentation ---------------------------------------------------------

def test_the_served_text_carries_no_markdown_presentation_markers():
    """Both surfaces render inside a <pre>; nobody should read '**Licensor**'."""
    for key in LEGAL_DOCUMENTS:
        text = read_document(key)
        assert text and "**" not in text
        assert not any(line.startswith("#") for line in text.splitlines())
        assert not any(line.startswith("> ") for line in text.splitlines())


def test_stripping_markers_changes_no_words():
    source = eula_markdown()
    plain = plain_terms(source)
    # Every numbered clause survives, in order, with its wording intact.
    for marker in ("1.1", "3.", "7.2", "10.", "17."):
        assert marker in plain
    assert "Commercial use of your output is permitted" in plain
    assert len(plain.split()) > len(source.split()) * 0.9


def test_an_oversized_document_is_refused(monkeypatch, tmp_path):
    huge = tmp_path / "EULA.md"
    huge.write_text("x" * (MAX_LEGAL_BYTES + 1), encoding="utf-8")
    monkeypatch.setattr("desktop.legal.resource_path", lambda _name: huge)
    assert read_document("eula") is None
    assert payload("eula") is None


def test_an_unknown_key_resolves_to_nothing():
    assert resolve("no-such-document") is None
    assert read_document("no-such-document") is None
    assert payload("no-such-document") is None


# --- drift guards ---------------------------------------------------------

def test_the_eula_header_matches_the_version_the_app_records():
    """A changed agreement must not keep recording the old acceptance."""
    text = eula_markdown()
    assert f"**Version {EULA_VERSION} ·" in text or f"Version {EULA_VERSION}" in text
    assert EULA_EFFECTIVE_DATE in text


def test_the_eula_prohibits_reuse_and_resale_explicitly():
    text = collapsed(eula_markdown()).lower()
    for phrase in (
        "sell, resell, rent, lease, lend, license, sublicense",
        "copy, publish, distribute, share, upload, transmit, mirror",
        "reverse engineer, decompile, disassemble",
        "training data",
    ):
        assert phrase in text, phrase


def test_the_eula_says_the_usage_report_is_optional_and_what_it_sends():
    """From 1.0 the report is the author's choice, off until they turn it on;
    the agreement must say so, say exactly what it sends, and promise the
    author's content is not in it. No access code is left in it."""
    text = collapsed(eula_markdown()).lower()
    for phrase in ("usage report", "off unless you turn it on",
                   "send anonymous usage and crash reports", "sessions",
                   "feature use", "errors and crashes", "performance",
                   "never contains your content", "random identifier", "reset id",
                   "cloudflare", "24 months", "delta has ended"):
        assert phrase in text, phrase
    for gone in ("no telemetry", "condition of the programme", "access code is personal",
                 "unlocking the software"):
        assert gone not in text, gone


def test_the_eula_keeps_the_users_output_theirs():
    """The commercial-use grant is a selling point; losing it would be silent."""
    text = collapsed(eula_markdown()).lower()
    assert "commercial use of your output is permitted" in text
    assert "no ownership" in text and "no royalty" in text


def test_every_declared_dependency_appears_in_the_notices():
    """A dependency that never reaches the notices is an unlicensed copy."""
    notices = notices_markdown().lower()
    declared = set()
    for requirements in ("requirements.txt", "desktop/requirements.txt"):
        for line in (ROOT / requirements).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("-"):
                continue
            name = re.split(r"[<>=!\[;]", line, maxsplit=1)[0].strip()
            if name:
                declared.add(name)
    aliases = {
        "opencv-python-headless": "opencv",
        "pywebview": "pywebview",
        "pypdf": "pypdf",
        "numpy": "numpy",
        "pillow": "pillow",
        "matplotlib": "matplotlib",
        "pyside6": "pyside6",
    }
    missing = [
        name for name in sorted(declared)
        if aliases.get(name.lower(), name.lower()) not in notices
    ]
    assert missing == [], f"not listed in THIRD-PARTY-NOTICES.md: {missing}"


def test_the_notices_explain_the_linux_lgpl_choice_and_relinking_path():
    """The proprietary build must retain the rights its LGPL shell requires."""
    notices = collapsed(notices_markdown())
    assert "LGPL-3.0-only" in notices
    assert "GPL-3.0-only" in notices
    assert "PySide6" in notices
    assert "replace those LGPL libraries" in notices
    assert "EULA section 8.3" in notices
    assert "unverified installer" in notices


def test_the_repository_licence_is_proprietary_and_points_at_the_eula():
    licence = collapsed((ROOT / "LICENSE").read_text(encoding="utf-8"))
    # The MIT grant clause itself must be gone. Naming MIT to say the software
    # is *not* under it is fine and is what the file does.
    assert "Permission is hereby granted, free of charge" not in licence
    assert "NOT open source" in licence
    assert "All rights reserved" in licence
    assert "EULA.md" in licence
    assert "THIRD-PARTY-NOTICES.md" in licence
    # The summary must not accidentally grant redistribution.
    assert "may NOT copy, publish, distribute" in licence


def test_the_readme_states_the_licence_terms_a_buyer_asks_about():
    readme = collapsed((ROOT / "README.md").read_text(encoding="utf-8"))
    assert "EULA.md" in readme
    assert "THIRD-PARTY-NOTICES.md" in readme
    # The two questions a novelist actually asks, answered in the README.
    assert "your own" in readme.lower()
    assert "sell" in readme.lower()


@pytest.mark.parametrize("name", sorted(LEGAL_DOCUMENTS))
def test_each_document_is_tracked_by_git(name):
    """`.gitignore` ignores `*.md` by default; both must be re-included."""
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    filename = LEGAL_DOCUMENTS[name][0]
    assert f"!{filename}" in gitignore or f"!/{filename}" in gitignore
