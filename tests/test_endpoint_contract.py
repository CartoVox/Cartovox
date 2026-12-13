"""Phase 4.3 — govern every existing API route and browser API action.

Every route (with its owning service and side-effect class) and every literal
call the app makes is pinned in the generated
tests/contracts/endpoints.json. Adding a route or a call is:

    python3 scripts/update_contracts.py
    git diff tests/contracts/        # review it, then commit it

Removing one needs a reason first: RETIRED (or RENAMED, old -> new) in
tests/contracts/decisions.py, or the generator lists it under
`needs_decision` and the test below fails by name. The spot checks on
high-risk owners below are hand-written on purpose -- they state which
service must own a family, which the manifest only records.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import studio
from scripts.build_feature_surface import build_feature_surface
from scripts.update_contracts import COMMAND, check_manifest
from world.endpoint_contract import (
    ENDPOINT_CONTRACT_SCHEMA_VERSION,
    MAX_PROJECT_BACKUP_BYTES,
    endpoint_contract_report,
    endpoint_contracts,
    extract_frontend_actions,
    extract_server_routes,
)


ROOT = Path(__file__).resolve().parent.parent


def _by_id() -> dict[str, dict]:
    return {row["id"]: row for row in endpoint_contracts()}


def test_player_invitation_controls_are_ephemeral_and_campaign_owner_is_explicit():
    rows=_by_id()
    for identity in ('PATCH /api/worlds/{world_id}/campaigns/invite',
                     'POST /api/scenes/{scene_id}/tabletop/invite'):
        assert rows[identity]['side_effect']=='local-session-control'
    assert rows['GET /api/worlds/{world_id}/campaigns/invite']['side_effect']=='read-only'
    assert rows['PATCH /api/worlds/{world_id}/campaigns/invite']['owner']['service']=='world.campaign_invite'


def test_route_inventory_is_additive_to_the_preservation_surface():
    preserved = {
        row["identity"] for row in build_feature_surface()["api_routes"]
    }
    governed = {row["id"] for row in endpoint_contracts()}
    parser_artifacts = {
        "GET /api/worlds/{world_id}/render-studio/{path}",
        "GET /api/worlds/{world_id}/tester-report/{path}",
    }
    assert preserved - parser_artifacts <= governed
    assert not (parser_artifacts & governed)
    assert {
        "GET /api/geologic-history/{history_id}/frame/{path}",
        "GET /api/worlds/{world_id}/physiography/{path}",
    } <= governed


def test_every_endpoint_has_one_complete_versioned_contract():
    routes = extract_server_routes()
    contracts = endpoint_contracts()
    assert [row["identity"] for row in routes] == [
        row["id"] for row in contracts
    ]
    assert len(contracts) == len({row["id"] for row in contracts})
    required = {
        "schema_version", "id", "method", "pattern", "request",
        "response", "authorization", "side_effect", "owner",
        "compatibility", "test_reference",
    }
    for row in contracts:
        assert required <= set(row), row["id"]
        assert row["schema_version"] == ENDPOINT_CONTRACT_SCHEMA_VERSION
        assert row["id"] == f"{row['method']} {row['pattern']}"
        assert row["owner"]["handler"].endswith(
            f"_dispatch_{row['method'].lower()}")
        assert row["owner"]["service"].strip()
        assert row["response"]["schema_id"].endswith(".response.v1")
        assert row["response"]["schema"]["type"] in {"object", "string"}
        assert row["response"]["error_schema"] == "atlas.api.error.v1"
        assert row["compatibility"]["removal_policy"] == \
            "separately-approved-compatibility-change"
        assert row["test_reference"] == "tests/test_endpoint_contract.py"


def test_every_route_owner_and_side_effect_is_the_committed_one():
    """A new route, a moved owner or a changed side-effect class shows up as
    a reviewed line in tests/contracts/endpoints.json, never silently."""
    manifest = check_manifest("endpoints")
    routes = {row["id"]: {"service": row["owner"]["service"],
                          "side_effect": row["side_effect"]}
              for row in endpoint_contracts()}
    assert routes == manifest["routes"], (
        f"routes differ from tests/contracts/endpoints.json; run `{COMMAND}`, "
        "review `git diff tests/contracts/`, and commit")


def test_request_parsers_authorization_and_body_limits_match_runtime():
    for row in endpoint_contracts():
        request = row["request"]
        assert request["path_parser"] == "urllib.parse.urlparse"
        if row["method"] == "GET":
            assert request == {
                "path_parser": "urllib.parse.urlparse",
                "query_parser": "urllib.parse.parse_qs",
                "body_parser": "none",
                "max_body_bytes": 0,
            }
            assert row["authorization"] == {
                "policy": "trusted-loopback-host",
                "guard": "StudioHandler._trusted_host",
            }
        elif row["method"] == "DELETE":
            assert request["body_parser"] == "none"
            assert request["max_body_bytes"] == 0
        else:
            assert request["query_parser"] == "none"
            assert request["max_body_bytes"] in {
                studio.MAX_JSON_BODY_BYTES, studio.MAX_SETTLEMENT_JSON_BODY_BYTES, MAX_PROJECT_BACKUP_BYTES,
                studio.MAX_TRACING_DRAFT_BODY_BYTES,
                studio.MAX_DRAWING_DRAFT_BODY_BYTES,
                studio.MAX_OUTLINE_JSON_BODY_BYTES,
                studio.MAX_WRITING_IMPORT_BODY_BYTES,
                studio.MAX_STRUCTURE_LIBRARY_BODY_BYTES,
                studio.MAX_ATLAS_COLLECTION_BODY_BYTES,
                studio.MAX_SCENE_BACKUP_BODY_BYTES,
            }
            assert row["authorization"] == {
                "policy": (
                    "trusted-loopback-host+same-process-session-token"),
                "guard": "StudioHandler._authorize_mutation",
            }

    backup = _by_id()["POST /api/project-backup/import"]
    assert backup["request"] == {
        "path_parser": "urllib.parse.urlparse",
        "query_parser": "none",
        "body_parser": "bounded-raw-atlas-stream",
        "max_body_bytes": 20 * 1024 * 1024 * 1024,
    }
    outline = _by_id()["POST /api/world-canvas/detect-outline"]
    assert outline["request"]["max_body_bytes"] == studio.MAX_OUTLINE_JSON_BODY_BYTES
    assert outline["side_effect"] == "read-only-computation"
    assert outline["owner"]["service"] == "world.outline_detection"
    draft = _by_id()["POST /api/tracing-drafts"]
    assert draft["request"]["max_body_bytes"] == studio.MAX_TRACING_DRAFT_BODY_BYTES
    assert (_by_id()["POST /api/drawing-drafts"]["request"]["max_body_bytes"]
            == studio.MAX_DRAWING_DRAFT_BODY_BYTES)
    assert draft["owner"]["service"] == "world.tracing_drafts"
    assert draft["side_effect"] == "local-project-mutation"


def test_binary_and_structured_response_contracts_are_honest():
    rows = _by_id()
    assert rows[
        "GET /api/worlds/{world_id}/scaled-map"
    ]["response"]["media_type"] == "image/png"
    assert rows[
        "POST /api/worlds/{world_id}/render-studio/preview"
    ]["response"]["shape"] == "binary"
    assert rows[
        "GET /api/worlds/{world_id}/export/svg"
    ]["response"]["media_type"] == "image/svg+xml"
    vector_svg = rows["GET /api/worlds/{world_id}/export/vector-map/svg"]
    vector_pdf = rows["GET /api/worlds/{world_id}/export/vector-map/pdf"]
    assert vector_svg["response"]["media_type"] == "image/svg+xml"
    assert vector_pdf["response"]["media_type"] == "application/pdf"
    assert vector_svg["response"]["shape"] == vector_pdf["response"]["shape"] == "binary"
    assert vector_pdf["side_effect"] == "derived-artifact-write"
    assert vector_svg["owner"]["service"] == "world.vector_map"
    poster_pdf = rows["GET /api/worlds/{world_id}/export/star-poster/pdf"]
    poster_plan = rows["GET /api/worlds/{world_id}/export/star-poster/plan"]
    assert poster_pdf["response"]["media_type"] == "application/pdf"
    assert poster_pdf["side_effect"] == "derived-artifact-write"
    assert poster_plan["side_effect"] == "read-only"
    assert poster_plan["owner"]["service"] == "world.star_chart"
    assert rows[
        "GET /api/worlds/{world_id}/export/project_backup"
    ]["response"]["media_type"] == "application/x-atlas-project"
    assert rows["GET /api/worlds"]["response"]["shape"] == "object"


def test_side_effect_classes_distinguish_reads_previews_jobs_and_writes():
    rows = _by_id()
    assert rows["GET /api/worlds"]["side_effect"] == "read-only"
    assert rows["GET /api/library/rebuild"]["side_effect"] == \
        "local-index-rebuild"
    assert rows["POST /api/creation-checklist"]["side_effect"] == \
        "read-only-computation"
    assert rows["POST /api/brief/placement"]["side_effect"] == "read-only-computation"
    assert rows["POST /api/brief/sizing"]["side_effect"] == "read-only-computation"
    assert rows[
        "POST /api/worlds/{world_id}/sculpt-preview"
    ]["side_effect"] == "read-only-computation"
    assert rows["POST /api/worlds/{world_id}/sculpt-review"]["side_effect"] == "read-only-computation"
    assert rows["POST /api/worlds/{world_id}/detail-sections"]["side_effect"] == "local-project-mutation"
    assert rows["POST /api/worlds/{world_id}/detail-sections"]["owner"]["service"] == "world.detail_sections"
    assert rows["POST /api/worlds/{world_id}/sculpt-review"]["owner"]["service"] == "world.sculpt_review"
    assert rows["POST /api/worlds/{world_id}/render-studio/preview"]["side_effect"] == "read-only-computation"
    assert rows["POST /api/generate"]["side_effect"] == \
        "background-job-and-world-write"
    assert rows["POST /api/geologic-history/run"]["side_effect"] == \
        "background-job-and-world-write"
    assert rows["GET /api/geologic-history/{history_id}/job"]["side_effect"] == \
        "read-with-job-recovery"
    assert rows["POST /api/geologic-history/{history_id}/cancel"]["side_effect"] == \
        "job-control"
    assert rows[
        "POST /api/worlds/{world_id}/resimulate"
    ]["side_effect"] == "background-job-and-world-write"
    assert rows["PATCH /api/worlds/{world_id}"]["side_effect"] == \
        "local-project-mutation"
    assert rows["DELETE /api/worlds/{world_id}"]["side_effect"] == \
        "recoverable-world-delete"


def test_service_ownership_is_specific_for_high_risk_families():
    rows = _by_id()
    expected = {
        "POST /api/worlds/{world_id}/travel/route": "world.travel",
        "POST /api/worlds/{world_id}/resimulate": "world.override",
        "POST /api/worlds/{world_id}/erosion-lab/accept": "world.erosion_lab",
        "POST /api/worlds/{world_id}/generated-lore": "world.lore",
        "POST /api/worlds/{world_id}/civilisation": "world.civilization",
        "POST /api/worlds/{world_id}/naming-families": "world.names",
        "PATCH /api/worlds/{world_id}/lexicon": "world.lexicon",
        "GET /api/worlds/{world_id}/maps": "world.map_catalog",
        "GET /api/worlds/{world_id}/voxels": "world.voxels",
        "GET /api/worlds/{world_id}/physiography/{path}": "world.physiography",
        "GET /api/geologic-history/{history_id}/frame/{path}": (
            "world.geologic_history"),
    }
    for identity, owner in expected.items():
        assert rows[identity]["owner"]["service"] == owner


def test_every_literal_frontend_action_has_a_governed_endpoint():
    # The app's literal calls are pinned, by id, in the generated
    # tests/contracts/endpoints.json. Their count used to be a hand-bumped
    # `len(actions) == N` with a sentence of history per bump (159 to 216;
    # `git log -p` on this file has them all). A new call is now one
    # regeneration and a reviewed diff, and a call that goes away needs a
    # recorded reason in tests/contracts/decisions.py.
    actions = extract_frontend_actions()
    manifest = check_manifest("endpoints")
    assert [row["id"] for row in actions] == manifest["frontend_actions"], (
        "the app's calls differ from tests/contracts/endpoints.json; run "
        f"`{COMMAND}`, review `git diff tests/contracts/`, and commit")
    # Families the extractor once missed, each invisible until a transport
    # alias or a ternary URL was taught to it. Subsets, so adding a call
    # never needs an edit here.
    ids = {row["id"] for row in actions}
    assert {"GET /api/performance", "POST /api/performance"} <= ids
    # The release reader chose its URL with a ternary, which hid both of its
    # calls; dropping the retired GitHub refresh left one literal.
    assert {i for i in ids if "/api/release-notes" in i} == {
        "GET /api/release-notes"}
    assert {"GET /api/artwork-library", "POST /api/artwork-library",
            "GET /api/artwork-library/preview",
            "GET /api/structure-library", "POST /api/structure-library",
            "GET /api/structure-library/preview",
            "GET /api/style-library", "POST /api/style-library"} <= ids
    assert {"GET /api/scenes", "POST /api/scenes", "POST /api/scenes/import",
            "GET /api/scenes/{scene_id}/render-studio/view",
            "GET /api/scenes/{scene_id}/fog",
            "POST /api/scenes/{scene_id}/render-studio/preview"} <= ids
    assert "POST /api/worlds/{world_id}/lore-import" in ids
    # The players' view reads a scene's saved map straight from the scene.
    assert {"GET /api/worlds/{world_id}/map-documents",
            "POST /api/worlds/{world_id}/map-documents",
            "GET /api/scenes/{scene_id}/map-documents"} <= ids
    for action in actions:
        assert action["schema_version"] == ENDPOINT_CONTRACT_SCHEMA_VERSION
        assert action["method"] in {"GET", "POST", "PATCH", "DELETE"}
        assert action["sources"] and action["transports"]
        assert action["endpoint_binding"] == "method-and-normalised-path"
        assert action["test_reference"] == "tests/test_endpoint_contract.py"
    report = endpoint_contract_report()
    assert report["findings"]["frontend_without_endpoint"] == []


def test_injected_transport_aliases_keep_extracted_domains_visible_to_governance():
    actions = extract_frontend_actions()
    library_actions = [
        action for action in actions
        if any(source.startswith("web/library.js:")
               for source in action["sources"])
    ]
    assert library_actions
    assert {
        "GET /api/worlds",
        "GET /api/trash",
        "POST /api/trash/{entry_id}",
        "PATCH /api/worlds/{world_id}",
        "DELETE /api/worlds/{world_id}",
    } <= {action["id"] for action in library_actions}
    lore_actions = [
        action for action in actions
        if any(source.startswith("web/lore-editor.js:")
               for source in action["sources"])
    ]
    assert "GET /api/worlds/{world_id}/handbooks/zip" in {
        action["id"] for action in lore_actions
    }


def test_revision_aware_name_helper_keeps_literal_endpoints_in_inventory(tmp_path):
    code=(ROOT/'web/codex-content.js').read_text()
    fixture=tmp_path/'codex-content.js';fixture.write_text(code)
    actions={row['id']:row for row in extract_frontend_actions(tmp_path)}
    assert 'PATCH /api/worlds/{world_id}/names' in actions
    assert 'PATCH /api/worlds/{world_id}/names/batch' in actions
    assert 'PATCH /api/worlds/{world_id}/{path}' not in actions
    fixture.write_text(code.replace("method: 'PATCH'", "method: 'POST'"))
    assert 'PATCH /api/worlds/{world_id}/names' not in {row['id'] for row in extract_frontend_actions(tmp_path)}


def test_report_is_deterministic_and_flags_unreferenced_server_routes():
    first = endpoint_contract_report()
    second = endpoint_contract_report()
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["summary"]["endpoints"] == len(endpoint_contracts())
    assert first["summary"]["frontend_actions"] == len(
        extract_frontend_actions())
    assert first["findings"]["duplicate_endpoint_id"] == []
    assert first["findings"]["endpoint_without_contract_test"] == []
    assert first["findings"]["orphan_endpoints"] == sorted(
        first["findings"]["orphan_endpoints"])
    assert "GET /api/health" in first["findings"]["orphan_endpoints"]


def test_endpoint_contract_report_cli_is_reviewable(tmp_path):
    command = [sys.executable, "scripts/report_endpoint_contracts.py"]
    json_run = subprocess.run(
        command + ["--format", "json"], cwd=ROOT, check=True,
        capture_output=True, text=True,
        env={**os.environ, "MPLCONFIGDIR": str(tmp_path / "mpl")})
    assert json.loads(json_run.stdout) == endpoint_contract_report()
    markdown_run = subprocess.run(
        command + ["--format", "markdown"], cwd=ROOT, check=True,
        capture_output=True, text=True,
        env={**os.environ, "MPLCONFIGDIR": str(tmp_path / "mpl")})
    assert "# CartoVox endpoint contract report" in markdown_run.stdout
    assert "| Frontend Without Endpoint | 0 |" in markdown_run.stdout
    assert "### Orphan Endpoints" in markdown_run.stdout


def test_settlement_creation_body_limit_matches_runtime():
    from studio_routes.request import MAX_SETTLEMENT_JSON_BODY_BYTES
    import world.endpoint_contract as contract
    row = next(row for row in contract.endpoint_contracts() if row["id"] == "POST /api/scenes")
    assert row["request"]["max_body_bytes"] == MAX_SETTLEMENT_JSON_BODY_BYTES == 64 * 1024 * 1024


def test_world_meaning_is_a_governed_read_only_computation():
    row = _by_id()["GET /api/worlds/{world_id}/meaning"]
    assert row["owner"]["service"] == "world.world_meaning"
    assert row["side_effect"] == "read-only-computation"
    assert row["response"]["media_type"] == "application/json"
