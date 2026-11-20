"""Shared resident budgets, exact personnel and honest legacy/author handling."""
import copy
import json
import math

import numpy as np
import pytest

from tests.test_history_capacity import agrarian_world
from tests.test_regiments import divided
from world import population, regiments
from world.history_ground import build_ground
from world.history_engine import Engine, RunParams
from world.lore_override import apply_lore_overrides


@pytest.mark.parametrize('crossing', [None, 'sea_lanes'])
def test_realm_references_are_exactly_the_history_start(crossing):
    state = agrarian_world(crossing=crossing)
    reference = population.world_reference(state)
    engine = Engine(build_ground(state, state['seed']), state['seed'], RunParams(span=100))
    assert reference['reference_residents'] == float(engine.pop.sum())
    for realm in engine.realms:
        assert reference['realms'][realm['id']] == float(engine.pop[engine.owner == realm['index']].sum())
    assert reference['source_fingerprint'] == population.source_fingerprint(state)
    assert reference['model'] == engine.population_evidence


@pytest.mark.parametrize('residents', [0., 50., 19999., 266600., 266700., 999999., 1000000000.])
def test_suggested_personnel_never_exceed_population_budget(residents):
    summary, lore, geometry = divided(ports=[('towns', 2)])
    reference = {'method': 'shared_history_reference', 'realms': {'realm_a': residents, 'realm_b': residents}}
    evidence = {}
    rows = regiments.generated(lore, summary, geometry['realms'], population=reference, evidence=evidence)
    for realm_id, proof in evidence.items():
        held = [row for row in rows if row['realm_id'] == realm_id]
        assert sum(row['total'] for row in held) == proof['personnel_budget'] == math.floor(residents*.01)
        for row in held:
            assert row['total'] > 0
            assert all(type(count) is int and count >= 0 for count in row['units'].values())
            if row['kind'] == 'fleet':
                assert row['units']['crew'] == 100*row['units']['warships'] + 30*row['units']['transports']
                assert row['total'] == row['units']['crew'] + row['units']['marines']
                assert row['total'] <= math.floor(proof['personnel_budget']*.15)
            else:
                assert row['total'] == sum(row['units'].values())


def test_a_sea_government_keeps_a_squadron_its_budget_can_crew_and_says_why_when_it_cannot():
    """Three small sea governments (a 76,000-resident Thalassocratic Court
    among them) kept no fleet: their 15% sea share fell short of one
    squadron. A government that rests on ships keeps one whenever its whole
    budget can crew it; one too small even for that, and any other realm
    whose sea share falls short, says why it has none."""
    summary, lore, geometry = divided(ports=[('towns', 2)])

    def suggest(government, residents):
        lore['realms'][0]['government_type'] = government
        reference = {'method': 'shared_history_reference', 'realms': {'realm_a': residents, 'realm_b': residents}}
        evidence = {}
        rows = regiments.generated(lore, summary, geometry['realms'], population=reference, evidence=evidence)
        lore['regiments'] = rows
        lore['military_reference'] = {'realms': evidence, 'population': reference}
        fleet = [row for row in rows if row['kind'] == 'fleet' and row['realm_id'] == 'realm_a']
        held = sum(row['total'] for row in rows if row['realm_id'] == 'realm_a')
        assert held == evidence['realm_a']['personnel_budget'] == math.floor(residents*.01)
        return fleet, evidence['realm_a'], regiments.evidence_text(lore, 'realm_a')

    # 760 under arms: one squadron of 400 although 15% of them is 114.
    fleet, proof, text = suggest('Thalassocratic Court', 76025.)
    assert [row['total'] for row in fleet] == [400] and proof['least_squadron'] and proof['squadrons'] == 1
    assert ('Its government, a Thalassocratic Court, rests on ships, so it keeps one 400-person squadron though '
            'the 15% sea share of this budget is 114 people; the rest serve on land.') in text
    assert 'no suggested fleet' not in text
    # 300 under arms cannot crew one at all.
    fleet, proof, text = suggest('Thalassocratic Court', 30000.)
    assert fleet == [] and not proof['least_squadron'] and proof['ports'] == 1
    assert ('It has 1 port but no suggested fleet: its whole budget, 300 people, cannot crew one 400-person '
            'squadron. Its government, a Thalassocratic Court, rests on ships') in text
    # A government that does not rest on ships keeps the 15% rule.
    fleet, proof, text = suggest('High Kingdom', 76025.)
    assert fleet == [] and not proof['least_squadron']
    assert ('It has 1 port but no suggested fleet: the 15% sea share of this budget, 114 people, '
            'cannot crew one 400-person squadron.') in text and 'rests on ships' not in text
    # Large enough, the share crews it and nothing needs saying.
    fleet, proof, text = suggest('Thalassocratic Court', 266700.)
    assert [row['total'] for row in fleet] == [400] and not proof['least_squadron']
    assert 'no suggested fleet' not in text and 'rests on ships' not in text
    # A realm with no port is not told about ships.
    assert 'no suggested fleet' not in regiments.evidence_text(lore, 'realm_b')


def test_armies_stand_where_a_realms_people_live_not_where_its_ground_lies():
    """Regiments went to provincial seats by province area (half again for
    the capital's): in 11 of 27 divided realms the largest army stood
    outside the most populous province."""
    summary, lore, geometry = divided()
    assert {row['id']: row['share_pct'] for row in geometry['provinces']} == {'province_C1': 52.5, 'province_t3': 47.5}
    reference = {'method': 'shared_history_reference', 'realms': {'realm_a': 400000., 'realm_b': 50000.},
                 'provinces': {'province_C1': 100000., 'province_t3': 300000.}}
    lore['military_reference'] = {'realms': {}, 'population': reference}
    evidence = {}
    rows = regiments.generated(lore, summary, geometry['realms'], population=reference, evidence=evidence)
    assert {row['station']: row['total'] for row in rows if row['realm_id'] == 'realm_a'} == {'C1': 1000, 't3': 3000}
    assert evidence['realm_a']['station_basis'] == 'province_residents'
    assert evidence['realm_b']['station_basis'] == 'undivided'
    lore['military_reference']['realms'] = evidence
    assert "in proportion to each province's reference residents" in regiments.evidence_text(lore, 'realm_a')
    # A reference kept without its archive has no split: by area, as before.
    del reference['provinces']
    rows = regiments.generated(lore, summary, geometry['realms'], population=reference, evidence=evidence)
    by_area = {row['station']: row['total'] for row in rows if row['realm_id'] == 'realm_a'}
    assert sum(by_area.values()) == 4000 and by_area['C1'] > by_area['t3']
    assert evidence['realm_a']['station_basis'] == 'province_area'
    assert "this save keeps no split of its residents" in regiments.evidence_text(lore, 'realm_a')


def test_an_undivided_realm_says_where_its_armies_stand():
    """A divided realm's military text says its armies are spread over its
    provincial seats by residents; an undivided realm's said nothing of
    where they stood (15 of 42 realms of the compact test world)."""
    summary, lore, geometry = divided()
    names = summary['names']
    reference = {'method': 'shared_history_reference', 'realms': {'realm_a': 400000., 'realm_b': 50000.}}

    def suggest(realm_id):
        evidence = {}
        lore['regiments'] = regiments.generated(lore, summary, geometry['realms'], names,
                                                population=reference, evidence=evidence)
        lore['military_reference'] = {'realms': evidence, 'population': reference}
        lore['realm_settlements'] = regiments.stations(geometry['realms'], summary, names)
        armies = {row['station']: row['total'] for row in lore['regiments']
                  if row['realm_id'] == realm_id and row['kind'] == 'army'}
        return evidence[realm_id], armies, regiments.evidence_text(lore, realm_id)

    why = 'the realm is not divided into provinces, so there are no provincial seats to spread them over by residents.'
    proof, armies, text = suggest('realm_b')
    assert proof['station_basis'] == 'undivided' and proof['stations'] == list(armies) == ['s1']
    assert f'Armies stand at the capital, Eastfold: {why}' in text
    # With four settlements or more, the capital and its next town of note,
    # two to one, each named.
    lore['provinces'] = [row for row in lore['provinces'] if row['realm_id'] != 'realm_a']
    proof, armies, text = suggest('realm_a')
    assert proof['station_basis'] == 'undivided' and proof['stations'] == list(armies) and len(armies) == 2
    capital, other = proof['stations']
    assert capital == 'C1' and armies['C1'] + armies[other] == 4000 and abs(armies['C1'] - 2 * armies[other]) <= 2
    town = names['cities'][other]
    assert f'Armies stand at the capital, Aldhaven, and at its next town of note, {town}, two to one: {why}' in text
    # Too few under arms for a second post: the capital alone, and it says so.
    reference['realms']['realm_a'] = 40000.
    proof, armies, text = suggest('realm_a')
    assert proof['stations'] == list(armies) == ['C1'] and f'Armies stand at the capital, Aldhaven: {why}' in text
    # A divided realm keeps its own words and records no stations.
    summary, lore, geometry = divided()
    evidence = {}
    regiments.generated(lore, summary, geometry['realms'], names, population=reference, evidence=evidence)
    assert 'stations' not in evidence['realm_a'] and evidence['realm_a']['station_basis'] == 'province_area'


def test_province_residents_split_each_realms_reference_where_its_people_can_live():
    state = agrarian_world()
    land = state['arrays']['land']
    suitability = state['arrays']['suitability'] = land * .7
    raster = np.full(land.shape, -1, np.int16)
    raster[42:49, 48], raster[42:49, 49:51] = 0, 1       # realm_1's island: one column, then two
    suitability[42:49, 48] = 1.
    rows = [{'id': 'province_west', 'realm_id': 'realm_1'}, {'id': 'province_east', 'realm_id': 'realm_1'}]
    reference = population.world_reference(state, (raster, rows))
    split = reference['provinces']
    assert math.isclose(sum(split.values()), reference['realms']['realm_1'], rel_tol=1e-12)
    # By settlement capacity: the richer column holds more than its third.
    west, east = (1. - .08) ** 1.6, 2 * (.7 - .08) ** 1.6
    assert math.isclose(split['province_west'] / reference['realms']['realm_1'], west / (west + east), rel_tol=1e-9)
    plain = population.world_reference(state)
    assert 'provinces' not in plain and plain['realms'] == reference['realms']


def test_exact_apportionment_at_small_numbers_and_ties():
    for budget in range(251):
        parts = regiments._split(budget, {'a': 1., 'b': 1., 'c': 1.})
        assert sum(parts.values()) == budget
        assert max(parts.values())-min(parts.values()) <= 1
    assert regiments._split(1, {'a': 1., 'b': 1.}) == {'a': 1, 'b': 0}


def test_government_and_culture_edits_precede_suggestions_and_army_overrides():
    summary, lore, geometry = divided(ports=[('towns', 2)])
    lore['realms'][0]['culture_id'] = 'c1'
    lore['cultures'] = [{'id': 'c1', 'name': 'People', 'military': ''}]
    reference = {'method': 'shared_history_reference', 'realms': {'realm_a': 100000., 'realm_b': 100000.}}
    context = {'summary': summary, 'realms': geometry['realms'], 'population': reference}
    overrides = {'realms': {'realm_a': {'government_type': 'Warlord Horde'}},
        'cultures': {'c1': {'military': 'horse archers'}},
        'regiments': {'edits': {'regiment_realm_a_C1': {'units': {'infantry': 800000}, 'notes': 'My canon'}}}}
    applied = apply_lore_overrides(lore, overrides, names=summary['names'], regiment_context=context)
    evidence = applied['military_reference']['realms']['realm_a']
    assert evidence['personnel_budget'] == 1600
    assert evidence['allocated_personnel'] == 1600
    guard = next(r for r in applied['regiments'] if r['id'] == 'regiment_realm_a_C1')
    assert guard['units']['infantry'] == 800000 and guard['notes'] == 'My canon'
    assert guard['total'] > evidence['personnel_budget'] and guard['authored']
    # An author-edited formation survives when the reference later supports nobody.
    context['previous'] = copy.deepcopy(applied['regiments'])
    reference['realms']['realm_a'] = 0.
    zero = apply_lore_overrides(lore, overrides, names=summary['names'], regiment_context=context)
    retained = next(r for r in zero['regiments'] if r['id'] == guard['id'])
    assert retained['units'] == guard['units'] and retained['retained_author_formation']
    reset = apply_lore_overrides(lore, {}, names=summary['names'], regiment_context=context)
    assert not any(r['realm_id'] == 'realm_a' for r in reset['regiments'])


def test_missing_crew_is_not_fabricated_for_an_authors_old_fleet():
    lore = {'realms': [{'id': 'r'}]}
    rows = regiments.apply(lore, {'added': [{'id': 'regiment_author_a', 'realm_id': 'r',
        'kind': 'fleet', 'name': 'Own ships', 'units': {'warships': 3, 'marines': 30}}]})
    assert 'crew' not in rows[0]['units'] and rows[0]['total'] == 30
    assert not regiments.personnel_complete(rows)
    assert 'no saved population budget' in regiments.evidence_text(lore, 'r')


def test_saved_reference_handles_missing_archive_but_rejects_corruption(tmp_path):
    reference = {'realms': {'r': 20}, 'method': 'shared_history_reference'}
    summary = {'population_reference': reference}
    saved = population.saved_reference(str(tmp_path), summary, {})
    assert 'archive not retained' in saved['verification']
    assert 'verification' not in reference
    (tmp_path/'world_data.npz').write_bytes(b'not an archive')
    with pytest.raises(ValueError):
        population.saved_reference(str(tmp_path), summary, {})


def test_saved_reference_keeps_snapshot_when_archive_has_no_realm_owners(tmp_path):
    reference = {'realms': {'r': 20}, 'method': 'shared_history_reference'}
    summary = {'population_reference': reference}
    np.savez(tmp_path/'world_data.npz', land=np.ones((2, 4), bool), elevation=np.ones((2, 4)))
    saved = population.saved_reference(str(tmp_path), summary, {})
    assert saved['realms'] == {'r': 20} and 'no realm owners' in saved['verification']
    assert population.saved_reference(str(tmp_path), {}, {}) is None


def test_empty_world_has_zero_residents_not_a_town_proxy():
    state = agrarian_world()
    state['arrays']['land'][:] = False
    result = population.world_reference(state)
    assert result['reference_residents'] == 0 and result['method'] == 'no_inhabitable_ground'


def test_saved_audit_recomputes_population_and_preserves_authored_exceptions(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.lore_override import reapply_to_world, save_lore_overrides
    from world.military_validation import check_saved_military
    root = build_professionalization_world(tmp_path)
    reapply_to_world(str(root))
    result = check_saved_military(root)
    assert result.status == 'pass', result
    save_lore_overrides(str(root), {'regiments': {'edits': {
        'regiment_realm_0_C1': {'units': {'infantry': 999999}, 'notes': 'Deliberate exception'}}}})
    reapply_to_world(str(root))
    assert check_saved_military(root).status == 'pass'
    path = root/'world_lore.json'
    original = path.read_text()
    lore = json.loads(original)
    lore['regiments'][0]['total'] += 1
    path.write_text(json.dumps(lore))
    assert check_saved_military(root).status == 'error'
    path.write_text(original)
    # Changing source suitability without recomputing lore must be caught even
    # when every declared troop total and copied budget still agrees internally.
    with np.load(root/'world_data.npz') as data:
        arrays = {key: data[key] for key in data.files}
    arrays['suitability'] *= .5
    np.savez_compressed(root/'world_data.npz', **arrays)
    result = check_saved_military(root)
    assert result.status == 'error' and 'saved ground' in str(result)


def test_local_population_checks_reuse_exact_owner_inputs_and_match_full_report(tmp_path, monkeypatch):
    from tests.professionalization_world import build_professionalization_world
    from world import history_ground
    from world.lore_override import reapply_to_world
    from world.military_validation import check_saved_military
    from world.publication_cache import _receipt

    root = build_professionalization_world(tmp_path)
    reapply_to_world(str(root))
    expected = check_saved_military(root).to_dict()
    assert expected["status"] == "pass"
    flood = history_ground._flood
    calls = []

    def measure(land, *args):
        calls.append(int(land.sum()))
        return flood(land, *args)

    monkeypatch.setattr(history_ground, "_flood", measure)
    pending = []
    cache = root / ".stage-cache" / "check-population-parcels.json"
    assert check_saved_military(root, prime=pending).to_dict() == expected
    assert len(calls) == 1 and not cache.exists()  # The original full oracle.
    assert len(pending) == 1 and len(pending[0].next) == 2 and not pending[0].read
    pending[0].save()  # The publication seal performs this step.
    calls.clear()
    assert check_saved_military(root, local=True).to_dict() == expected
    assert calls == []
    saved = cache.read_bytes()
    assert check_saved_military(root).to_dict() == expected
    assert len(calls) == 1 and cache.read_bytes() == saved
    calls.clear()

    # A cache record can have a consistent digest and still have malformed
    # labels. Refuse that partition, keep the valid neighbour, and repair it.
    data = json.loads(cache.read_text())
    key, record = next(iter(data["entries"].items()))
    record["value"][0] = True
    record["digest"] = _receipt(data["identity"], key, record["value"])
    cache.write_text(json.dumps(data))
    assert check_saved_military(root, local=True).to_dict() == expected
    assert len(calls) == 1
    calls.clear()
    assert check_saved_military(root, local=True).to_dict() == expected
    assert calls == []

    path = root / "world_lore.json"
    original = path.read_text()
    lore = json.loads(original)
    mutations = (
        list(reversed(lore["regiments"])),
        lore["regiments"][1:],
        [{**lore["regiments"][0], "total": lore["regiments"][0]["total"] + 1},
         *lore["regiments"][1:]],
    )
    for rows in mutations:
        path.write_text(json.dumps({**lore, "regiments": rows}))
        actual = check_saved_military(root, local=True).to_dict()
        assert calls == []
        assert actual == check_saved_military(root).to_dict()
        assert len(calls) == 1
        calls.clear()
        assert actual["status"] == "error"
    path.write_text(original)

    # Modify one realm beyond any advertised edit footprint. Both check
    # policies must identify the same source/lore disagreement.
    archive = root / "world_data.npz"
    with np.load(archive, allow_pickle=False) as data:
        arrays = {name: data[name] for name in data.files}
    row, col = np.argwhere(arrays["realm"] == 1)[-1]
    arrays["elevation"][row, col] += 1800
    np.savez_compressed(archive, **arrays)
    actual = check_saved_military(root, local=True).to_dict()
    assert len(calls) == 1
    assert actual == check_saved_military(root).to_dict()
    assert actual["status"] == "error"
    assert "saved ground" in str(actual)


@pytest.mark.parametrize("wraps", [True, False])
def test_owner_flood_preserves_seam_and_seed_order_across_edits(tmp_path, monkeypatch, wraps):
    from world import history_ground
    from world.publication_cache import ResultMemo

    owners = np.array([[0, 1, 1, 1, 1, 0], [0, 1, 1, 1, 1, 0]])
    land = np.ones_like(owners, dtype=bool)
    cost = np.ones(owners.shape)
    river = np.zeros_like(land)
    river[1, -1] = True
    dy, dx = 2.0, np.array([1.0, 2.0])
    monkeypatch.setattr(history_ground, "_wraps", lambda: wraps)
    cases = ([(0, 0), (0, 2), (1, 1), (1, 5)],
             [(0, 2), (0, 0), (1, 1), (1, 5)],
             [(0, 2), (0, 0), (1, 5)], [(0, 0), (1, 5)])
    prime = ResultMemo(tmp_path, "test-owner-flood", identity="test", read=False)
    labels = history_ground._flood(land, owners, cases[0], cost, river, dy, dx)
    history_ground._flood_by_owner(land, owners, cases[0], cost, river, dy, dx,
                                  prime, full_labels=labels)
    prime.save()
    memo = ResultMemo(tmp_path, "test-owner-flood", identity="test")
    for seeds in cases:
        expected = history_ground._flood(land, owners, seeds, cost, river, dy, dx)
        actual = history_ground._flood_by_owner(land, owners, seeds, cost, river, dy, dx, memo)
        assert actual.tobytes() == expected.tobytes()
    assert memo.hits > 0


def test_population_fingerprint_follows_numeric_inputs_not_names_or_armies():
    state = agrarian_world()
    before = population.source_fingerprint(state)
    state['lore']['realms'][0]['name'] = 'My new realm'
    state['lore']['regiments'] = [{'units': {'infantry': 999999}}]
    assert population.source_fingerprint(state) == before
    state['arrays']['suitability'] *= .9
    assert population.source_fingerprint(state) != before


def test_old_import_without_seed_keeps_explicit_legacy_suggestions(tmp_path):
    np.savez_compressed(tmp_path/'world_data.npz', land=np.ones((4,8), bool), realm=np.zeros((4,8), np.int16))
    assert population.saved_reference(str(tmp_path), {}, {}) is None
