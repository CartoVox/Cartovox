"""The licences the build ships are the licences it serves.

CartoVox is free software under the GNU AGPL-3.0-or-later (LICENSE); its own
artwork and data are under CC BY 4.0 (LICENSE-ASSETS.md); third-party
components keep their own terms (THIRD-PARTY-NOTICES.md). GET /api/legal
serves all three from the build's own files.
"""

import re
from pathlib import Path

from desktop.legal import (
    LEGAL_DOCUMENTS,
    MAX_LEGAL_BYTES,
    document_names,
    payload,
    plain_terms,
    read_document,
    resolve,
)
from studio_routes.parsers import JsonResponse
from studio_routes.read import get_legal


ROOT = Path(__file__).resolve().parents[1]


def notices_markdown() -> str:
    return (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")


def collapsed(text: str) -> str:
    """Prose assertions must not care where a line happened to wrap."""
    return " ".join(text.split())


# --- the route ------------------------------------------------------------

def test_every_document_is_served_over_the_legal_route():
    for key, (_filename, title) in LEGAL_DOCUMENTS.items():
        response = get_legal({"document": [key]})
        assert isinstance(response, JsonResponse)
        assert response.status == 200
        body = response.body
        assert body["document"] == key
        assert body["title"] == title
        assert len(body["text"]) > 500


def test_the_route_defaults_to_the_gnu_agpl():
    body = get_legal({}).body
    assert body["document"] == "licence"
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in body["text"]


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
    for key in ("assets", "third-party-notices"):
        text = read_document(key)
        assert text and "**" not in text
        assert not any(line.startswith("#") for line in text.splitlines())


def test_stripping_markers_changes_no_words():
    source = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert plain_terms(source).split() == source.split()


def test_an_oversized_document_is_refused(monkeypatch, tmp_path):
    huge = tmp_path / "LICENSE"
    huge.write_text("x" * (MAX_LEGAL_BYTES + 1), encoding="utf-8")
    monkeypatch.setattr("desktop.legal.resource_path", lambda _name: huge)
    assert read_document("licence") is None
    assert payload("licence") is None


def test_an_unknown_key_resolves_to_nothing():
    assert resolve("no-such-document") is None
    assert read_document("no-such-document") is None
    assert payload("no-such-document") is None


# --- drift guards ---------------------------------------------------------

def test_the_repository_licence_is_the_unmodified_gnu_agpl():
    licence = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert licence.startswith("                    GNU AFFERO GENERAL PUBLIC LICENSE\n"
                              "                       Version 3, 19 November 2007\n")
    assert "END OF TERMS AND CONDITIONS" in licence
    assert len(licence.splitlines()) == 661


def test_the_artwork_licence_names_cc_by_and_the_name_policy():
    assets = collapsed((ROOT / "LICENSE-ASSETS.md").read_text(encoding="utf-8"))
    assert "CC BY 4.0" in assets
    assert "https://creativecommons.org/licenses/by/4.0/legalcode" in assets
    assert "CartoVox" in assets and "name" in assets and "logo" in assets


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
    aliases = {"opencv-python-headless": "opencv"}
    missing = [
        name for name in sorted(declared)
        if aliases.get(name.lower(), name.lower()) not in notices
    ]
    assert missing == [], f"not listed in THIRD-PARTY-NOTICES.md: {missing}"


def test_the_notices_explain_the_linux_lgpl_choice_and_relinking_path():
    notices = collapsed(notices_markdown())
    assert "LGPL-3.0-only" in notices
    assert "GPL-3.0-only" in notices
    assert "PySide6" in notices
    assert "replace those LGPL libraries" in notices
    assert "EULA" not in notices


def test_the_trademark_notice_keeps_the_name_and_icon_out_of_both_licences():
    notice = (ROOT / "TRADEMARKS.md").read_text(encoding="utf-8")
    assert "trademarks of\nHarsit Upadhya" in notice
    assert "section 7(e)" in notice
    assert "based on CartoVox by Harsit\nUpadhya" in notice
    assets = (ROOT / "LICENSE-ASSETS.md").read_text(encoding="utf-8")
    covered = assets.split("## What this does not cover")[0]
    assert "assets/app-icon/" not in covered
    assert "TRADEMARKS.md" in assets
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "7(e)" in readme and "TRADEMARKS.md" in readme
