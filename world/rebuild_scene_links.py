"""Explicit scene reconnection from a saved rebuild's confirmed identity evidence."""
import hashlib
import json
from pathlib import Path

from . import scene_links as links, scene_projects as scenes, rebuild_identity as identities
from .manifest import atomic_write_json
from .map_documents import DocumentConflict, synchronized


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _receipt(item, target_id):
    receipt = item.get('rebuild_reconnection') or {}
    return receipt if (isinstance(receipt, dict) and receipt.get('target_id') == target_id
                       and receipt.get('saved_revision') == item.get('link_revision')
                       and receipt.get('link_hash') == _hash(item.get('link'))) else {}


def _read(path):
    if path.is_symlink() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Rebuild evidence is unavailable or too large')
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict): raise ValueError('Invalid rebuild evidence')
    return value


def _preview(identifier, target_id):
    folder, manifest = links.world(target_id)
    evidence = _read(folder/'identity_review.json')
    origin = _read(folder/'rebuild_origin.json')
    if not evidence.get('draft_id') or origin.get('draft_id') != evidence['draft_id'] or origin.get('source_world_id') != evidence.get('source_world_id'):
        raise ValueError('Choose an accepted rebuilt copy with matching review evidence')
    report = evidence.get('report') or {}
    rows = [r for r in (report.get('reference_impact') or {}).get('rows', [])
            if r.get('kind') == 'scene' and r.get('scene_id') == identifier]
    if len(rows) != 1: raise ValueError('This scene has no unique captured context in the rebuild review')
    row = rows[0]
    original = links.clean(row.get('source_link'))
    if not original or type(row.get('link_revision')) is not int:
        raise ValueError('Build a fresh comparison to capture this scene’s complete saved context')
    if row.get('binding_issue') or original['world_id'] != evidence.get('source_world_id'):
        raise ValueError('The captured scene context does not match the reviewed source world')
    item = scenes.metadata(scenes.resolve(identifier))
    receipt = _receipt(item, target_id)
    if receipt.get('draft_id') == evidence['draft_id'] and item.get('source_link') == original:
        return dict(already_reconnected=True, current=links.describe(item))
    if item.get('link') != original or item.get('link_revision', 0) != row['link_revision']:
        raise DocumentConflict('The scene link changed since comparison. Open Scene Studio to review its current context.')
    feature = ''
    if original['feature_id']:
        feature = row.get('target_feature_id')
        if not feature or not row.get('entity_id'):
            raise ValueError('Confirm this scene’s intended entity correspondence before saving the rebuilt copy')
        ledger = _read(folder/identities.FILE)
        if ledger.get('draft_id') != evidence['draft_id']: raise ValueError('The identity ledger belongs to a different rebuild')
        current = identities.inventory(folder)
        matches = [key for key, record in ledger.get('records', {}).items()
                   if record.get('entity_id') == row['entity_id'] and record.get('origin') == 'confirmed' and record.get('source_world_id') == evidence['source_world_id']
                   and key in current and record.get('binding') == current[key]['binding']
                   and key.rsplit(':', 1)[-1] == feature]
        if len(matches) != 1:
            raise DocumentConflict('The rebuilt entity changed since identity review. Review its current context in Scene Studio.')
    choices = links.targets(target_id)
    # The scene's Codex article travels when the rebuilt copy still holds it;
    # one the rebuild let go is said so, never dropped unseen.
    wanted = original.get('article_id') or ''
    article = wanted if any(row['id'] == wanted for row in choices['articles']) else ''
    destination = links.choose(dict(world_id=target_id, feature_id=feature, article_id=article))
    region = next((r for r in choices['regions'] if r['id'] == original['region_id']), None)
    result = dict(scene_id=identifier, scene_name=item['name'], revision=item.get('link_revision', 0),
                  original=original, destination=destination, region=region,
                  region_review_required=bool(original['region_id']), draft_id=evidence['draft_id'],
                  article_released=bool(wanted and not article))
    regional_path = folder/'regional_projects.json'
    regional = _read(regional_path) if regional_path.exists() else None
    raw = json.dumps(dict(preview=result, evidence=evidence, manifest=manifest, regional=regional), sort_keys=True, ensure_ascii=False).encode()
    result['proof'] = hashlib.sha256(raw).hexdigest()
    return result


@synchronized
def preview(identifier, target_id):
    return _preview(identifier, target_id)


@synchronized
def save(identifier, command):
    item = scenes.metadata(scenes.resolve(identifier))
    receipt = _receipt(item, command.get('rebuild_world_id'))
    if (receipt and receipt.get('proof') == command.get('proof')
            and receipt.get('preview_revision') == command.get('revision')
            and receipt.get('region_choice') == command.get('region_choice')):
        return links.describe(item)
    proposal = _preview(identifier, command.get('rebuild_world_id'))
    if proposal.get('already_reconnected'):
        raise DocumentConflict('This scene has already been reconnected. Reload its current link.')
    if command.get('proof') != proposal['proof'] or command.get('revision') != proposal['revision']:
        raise DocumentConflict('The reconnection preview changed. Review it again before reconnecting.')
    region_choice = command.get('region_choice')
    if region_choice not in ('clear', 'retain') or region_choice == 'retain' and not proposal['region']:
        raise ValueError('Explicitly choose whether to retain the copied regional map or link without a region')
    destination = links.choose(dict(world_id=proposal['destination']['world_id'],
                                    feature_id=proposal['destination']['feature_id'],
                                    article_id=proposal['destination'].get('article_id') or '',
                                    region_id=proposal['region']['id'] if region_choice == 'retain' else ''))
    folder = scenes.resolve(identifier)
    item = scenes.metadata(folder)
    item.update(link=destination, source_link=proposal['original'], link_revision=proposal['revision'] + 1,
                rebuild_reconnection=dict(draft_id=proposal['draft_id'], target_id=destination['world_id'],
                    proof=proposal['proof'], preview_revision=proposal['revision'], saved_revision=proposal['revision'] + 1,
                    region_choice=region_choice, link_hash=_hash(destination)))
    # Keep the complete metadata readable by the existing scene storage contract.
    if len((json.dumps(item, indent=2, ensure_ascii=False)+'\n').encode()) > 4096:
        raise ValueError('The scene metadata has no room for its saved source context')
    atomic_write_json(str(folder/'scene.json'), item)
    # Child scenes that follow this one's place follow it to the rebuilt world.
    from .scene_inherit import propagate
    propagate(folder)
    return links.describe(item)
