"""Phase 4.3 — govern every existing API route and browser API action."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import studio
from scripts.build_feature_surface import build_feature_surface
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
                studio.MAX_OUTLINE_JSON_BODY_BYTES,
                studio.MAX_WRITING_IMPORT_BODY_BYTES,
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
    assert rows[
        "POST /api/worlds/{world_id}/sculpt-preview"
    ]["side_effect"] == "read-only-computation"
    assert rows["POST /api/worlds/{world_id}/sculpt-review"]["side_effect"] == "read-only-computation"
    assert rows["POST /api/worlds/{world_id}/sculpt-review"]["owner"]["service"] == "world.sculpt_review"
    assert rows["POST /api/worlds/{world_id}/render-studio/preview"]["side_effect"] == "read-only-computation"
    assert rows["POST /api/generate"]["side_effect"] == \
        "background-job-and-world-write"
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
    actions = extract_frontend_actions()
    # 159 before the example world added its GET and POST, 161 before the
    # bound PDF atlas gained its download link, 162 before the settlement
    # studio gained its virtual-tabletop export, 163 before the oblique camera.
    # The camera's GET is not here: it arrives as an image source on a map
    # catalog entry rather than as a literal fetch. 164 before the thesis
    # vocabulary gained its GET, which prints the phrase tables the reading
    # is built from so authors stop reverse engineering them. 165 before a
    # drawn region gained its reading, which tells an author which words in
    # their description were acted on and which were only kept. 166 while the
    # release reader chose its URL with a ternary, which hid both of its calls
    # from this contract; dropping the retired GitHub refresh left one literal
    # the reader can be held to. 167 before the direct quick-A4 atlas export
    # exposed its bound endpoint to the same inventory. 168 before saved artwork
    # styles gained their shared library's GET and POST. 170 before the named
    # places gained their KML download, 171 before the hexcrawl sheet, 172
    # before the Sculptor's quick look (climate, rivers and biomes solved
    # coarsely over pending edits), 173 before the offline interactive map,
    # 174 before the MBTiles pyramid, 175 before World-map hotspots gained
    # their GET and PATCH, 177 before a campaign's player handout, 178 before
    # the Delta usage batch (POST /api/usage), 179 before the GeoPackage and
    # the textured glTF terrain, 181 before a campaign's player vault, 182
    # before a settlement could be kept in place through rebuilds, 183 before
    # a saved world could take its generated lore out (or ask for it again),
    # 184 before a thesis phrase could be previewed on its own, 185 before a
    # settlement scene's buildings could be stepped inside, 186 before a
    # scene's fog of war and its players' view (which reads the saved map and
    # draws it itself), 189 before the atlas memory allowance's GET and POST,
    # 191 before the Planet panel's tallest peak and deepest trench asked the
    # gazetteer where they are, 192 before the realms' outlines (the map
    # tinted by relations), 193 before the web of relations, 194 before the
    # reader's companion (which also reads the gazetteer's index by name),
    # 196 before a name could be asked for by what it means, 197 before a
    # tongue's names could become character pages from the gazetteer, 198
    # before Deep Time's editor could show the plates a run would seed
    # (POST, because the crust drawing decides where they are), 199 before a
    # campaign's player atlas, 200 before its token sheet, 201 before the
    # player atlas became a background job (POST player-atlas/render), 202
    # before an edited Obsidian vault could come back (POST codex/vault-sync),
    # 203 before the names on an imported picture could be read (POST
    # import-workshop/labels), 204 before a scene kept its isometric settings
    # and viewpoints (GET and POST views), 206 before a world's mineral and
    # gem deposits could be pinpointed (GET deposits), 207 before several map
    # files could be combined into one import (POST import-workshop/mosaic).
    # 209 with the layered vector map as SVG and as PDF, less the flat
    # sheet's export/svg, which the Export menu no longer calls (the Map
    # Library's vector sheet still reads it, as an image source). 211 once
    # a saved world could choose its realms and settlements (POST
    # civilisation, a rebuild from the peoples onward) and the Sculptor's
    # Realm tool saved the realms it traced (POST nation-brief, which the
    # server had long offered and the app never called). 215 with a world's
    # Lexicon (its GET, the PATCH that changes a root, the CSV/Markdown
    # export) and a saved world's language families (POST naming-families,
    # a rebuild from the names onward). 216 with the World panel's "What
    # this world means" findings (GET meaning).
    assert len(actions) == 216
    assert {row['id'] for row in actions if '/api/performance' in row['id']} == {
        'GET /api/performance', 'POST /api/performance'}
    assert {row['id'] for row in actions if '/api/release-notes' in row['id']} == {
        'GET /api/release-notes'}
    assert {row['id'] for row in actions if '/api/artwork-library' in row['id']} == {
        'GET /api/artwork-library', 'POST /api/artwork-library', 'GET /api/artwork-library/preview'}
    assert {row['id'] for row in actions if '/api/structure-library' in row['id']} == {
        'GET /api/structure-library', 'POST /api/structure-library', 'GET /api/structure-library/preview'}
    assert {row['id'] for row in actions if '/api/style-library' in row['id']} == {
        'GET /api/style-library', 'POST /api/style-library'}
    assert {row['id'] for row in actions if '/api/scenes' in row['id']} == {
        'GET /api/scenes', 'POST /api/scenes', 'POST /api/scenes/import',
        'POST /api/scenes/{scene_id}/trash', 'POST /api/scenes/{scene_id}/restore',
        'GET /api/scenes/{scene_id}/backup', 'GET /api/scenes/{scene_id}/render-studio/view',
        'GET /api/scenes/targets', 'GET /api/scenes/{scene_id}/link', 'POST /api/scenes/{scene_id}/link',
        'GET /api/scenes/{scene_id}/hierarchy', 'POST /api/scenes/{scene_id}/hierarchy',
        'GET /api/scenes/{scene_id}/tree-backup', 'POST /api/scenes/import-tree',
        'GET /api/scenes/{scene_id}/hotspots', 'POST /api/scenes/{scene_id}/hotspots',
        'GET /api/scenes/{scene_id}/settlement-source', 'POST /api/scenes/{scene_id}/interior',
        'GET /api/scenes/{scene_id}/fog', 'GET /api/scenes/{scene_id}/map-documents',
        'POST /api/scenes/{scene_id}/render-studio/preview',
        'GET /api/scenes/{scene_id}/views', 'POST /api/scenes/{scene_id}/views'}
    assert {row['id'] for row in actions if '/lore-import' in row['id']} == {'POST /api/worlds/{world_id}/lore-import'}
    document_actions = {row['id'] for row in actions if '/map-documents' in row['id']}
    # The players' view reads a scene's saved map straight from the scene.
    assert document_actions == {'GET /api/worlds/{world_id}/map-documents',
                                'POST /api/worlds/{world_id}/map-documents',
                                'GET /api/scenes/{scene_id}/map-documents'}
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
        "POST /api/worlds/{world_id}/migrate",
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
