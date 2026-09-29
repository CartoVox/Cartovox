"""The downloadable vault's images and answer links work outside Studio."""
import hashlib
import json
import posixpath
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote

from PIL import Image

from tests.professionalization_world import build_professionalization_world
from world.codex import build_codex_vault, pack_codex_vault, _write_author_notes


def test_vault_bundles_referenced_images_with_valid_manifest_and_keeps_author_files(tmp_path):
    world = build_professionalization_world(tmp_path)
    lore = json.loads((world / 'world_lore.json').read_text())
    stats = json.loads((world / 'world_summary.json').read_text())
    (world / 'city_plans').mkdir(exist_ok=True)
    plan_path = world / 'city_plans' / 'C1-city (north).png'
    Image.new('RGB', (50, 50), 'tan').save(plan_path)
    stats['city_plans'] = [{'key':'C1', 'path':'city_plans/C1-city (north).png', 'why':'A measured setting'}]
    author = world / 'codex' / 'My manuscript.md'
    author.parent.mkdir(exist_ok=True)
    author.write_text('My words remain my words.')
    build_codex_vault(str(world), lore, stats)
    archive = pack_codex_vault(str(world))
    assert author.read_text() == 'My words remain my words.'
    with zipfile.ZipFile(archive) as vault:
        files = set(vault.namelist())
        manifest = json.loads(vault.read('Compendium/_generated/media-manifest.json'))
        assert len(manifest['media']) >= 1
        for record in manifest['media']:
            payload = vault.read('Compendium/_generated/' + record['path'])
            assert len(payload) == record['bytes']
            assert hashlib.sha256(payload).hexdigest() == record['sha256']
        images = 0
        for name in files:
            if not name.endswith('.md'):
                continue
            for target in re.findall(r'!\[[^\]]*\]\(([^)]+)\)', vault.read(name).decode()):
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(target)))
                assert resolved in files, (name, target)
                images += 1
        assert images >= 1
    # Removed/deferred media must not leave a dead image link on a later export.
    plan_path.unlink()
    build_codex_vault(str(world), lore, stats)
    archive = pack_codex_vault(str(world))
    with zipfile.ZipFile(archive) as vault:
        manifest = json.loads(vault.read('Compendium/_generated/media-manifest.json'))
        assert 'city_plans/C1-city (north).png' in manifest['not_included']
        assert not any('C1-city' in name for name in vault.namelist())


def test_export_notes_have_readable_titles_and_question_targets_including_unanswered(tmp_path):
    questions = [{"question":"Who keeps the well?", "realm_name":"North Reach",
                  "override_target":{"note_slug":"decision_realm_1_water"}},
                 {"question":"Who holds the pass?", "realm_name":"North Reach",
                  "override_target":{"note_slug":"decision_realm_1_border"}}]
    notes = {"decision_realm_1_water":"## Who keeps the well?\n\nThe pilgrims.\n\n# Evidence\nMeasured water.\n```md\n# Literal example\n```",
             "why-here-123":"# A neutral lake\n\nNo tolls."}
    _write_author_notes(str(tmp_path), notes, questions)
    page = (tmp_path / 'Author_Notes.md').read_text()
    assert '## North Reach: Who keeps the well?' in page
    assert '## North Reach: Who holds the pass?' in page
    assert '## A neutral lake' in page
    assert 'decision_realm_1' not in page and 'why-here-123' not in page
    assert '### Evidence' in page and '```md\n# Literal example\n```' in page
    assert '*Unanswered' in page
