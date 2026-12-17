"""ES-2: empire life on a trade run. Wild ground and raids, trade ties, forms of
rule, great works and ruins, each seeded, bounded and checkpointed."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_trade_history import PARAMS, SEED, richer_world, snapshot
from world import history_events as ev, trade_empire as te, trade_ground as survey
from world.edit_schema import valid_edit_id
from world.history_engine import Engine, RunParams
from world.override import normalise_overrides
from world.trade_features import story_pins
from world.trade_history import TradeEngine, simulate


@pytest.fixture(scope="module")
def ground(tmp_path_factory):
    return survey.survey(richer_world(tmp_path_factory.mktemp("es2")))


def engine(ground, **params):
    return TradeEngine(ground, SEED, RunParams.read({**PARAMS, **params}))


def test_a_run_repeats_exactly_and_a_new_seed_changes_it(tmp_path):
    root = richer_world(tmp_path)
    before = snapshot(root)
    first = simulate(root, PARAMS, SEED)
    assert simulate(root, PARAMS, SEED) == first
    assert simulate(root, PARAMS, SEED+1)["yearly_digests"] != first["yearly_digests"]
    assert snapshot(root) == before
    life = first["empire"]
    assert json.loads(json.dumps(life, allow_nan=False)) == life
    assert [row[0] for row in life["series"]] == list(range(150, 250))
    assert len(life["start_forms"]) == len(life["realm_years"]) == len(first["final"]["realms"])
    assert all(0 <= f < len(te.FORMS) for f in life["start_forms"] + life["final_forms"])
    assert all(0 <= s < len(te.STANCES) for *_, s in life["start_ties"] + life["final_ties"])
    # Every dated empire change sits in the same sparse timeline the slider reads.
    for change in first["changes"]:
        for key in ("wild", "ties", "raids", "forms"):
            assert all(isinstance(row, list) for row in change.get(key, []))


def test_wild_ground_is_measured_tamed_by_traffic_and_returns(ground):
    ceiling = te.wild_ceiling(ground)
    assert ceiling.shape == (ground.count,) and np.all((ceiling >= 0) & (ceiling <= 1))
    e = engine(ground)
    life = e.life
    L = e.links
    life.wild[:] = .5
    load = np.zeros(len(L.a))
    busy = int(np.flatnonzero(L.mode > 0)[0])
    load[busy] = 1.
    life.after_trade(150, load, np.ones(len(L.a)), np.ones(e.P))
    a, b = L.a[busy], L.b[busy]
    assert life.wild[a] == life.wild[b] == pytest.approx(.48)
    quiet = next(p for p in range(e.P) if p not in (a, b) and ceiling[p] > .5)
    assert life.wild[quiet] == pytest.approx(.504)
    # Wilder ground carries less over the same link.
    life.wild[:] = 0.
    calm = life.link_factor(151)[0][busy]
    life.wild[[a, b]] = 1.
    assert life.link_factor(151)[0][busy] == pytest.approx(calm/2.5)


def test_a_raid_closes_its_route_for_three_years_and_is_told(ground, monkeypatch):
    e = engine(ground)
    life, L = e.life, e.links
    e.tick(150)
    road = next(i for i in np.flatnonzero(np.isin(L.mode, (1, 3, 4))).tolist() if e.owner[L.a[i]] >= 0)
    e.load = np.zeros(len(L.a))
    e.load[road] = 1.
    life.wild[:] = 0.
    life.wild[L.a[road]] = .9
    monkeypatch.setattr(te, "RAID_HAZARD", 1e9)
    life._raids(151)
    assert life.raided[road] == 154
    raid = e.events[-1]
    assert raid["kind"] == "raid" and raid["type"] == "war" and raid["end_year"] == 154
    for year, open_ in ((152, False), (154, False), (155, True)):
        factor, opened = life.link_factor(year)
        assert opened[road] == open_ and (factor[road] > 0) == open_
    life._raids(152)
    assert sum(row["kind"] == "raid" for row in e.events) == 1


def test_ties_warm_with_trade_sour_with_war_and_war_is_an_embargo(ground):
    e = engine(ground)
    life, L = e.life, e.links
    cross = next((i for i in range(len(L.a)) if L.recorded[i] and e.owner[L.a[i]] >= 0
                  and e.owner[L.b[i]] >= 0 and e.owner[L.a[i]] != e.owner[L.b[i]]), None)
    if cross is None:
        pytest.skip("the fixture has no recorded cross-border route")
    pair = te._key(int(e.owner[L.a[cross]]), int(e.owner[L.b[cross]]))
    load = np.zeros(len(L.a))
    L.mode[cross] = max(1, L.mode[cross])
    load[cross] = 1.
    before = life.score.get(pair, 0.)
    life.after_trade(150, load, np.ones(len(L.a)), np.ones(e.P))
    assert life.score[pair] > before and pair in life.traded
    assert e.events[-1]["kind"] == "first_trade"
    life.after_trade(151, load, np.ones(len(L.a)), np.ones(e.P))
    assert sum(row["kind"] == "first_trade" for row in e.events) == 1
    warm = life.war_factor(*pair)
    a, b = (e.realms[i] for i in pair)
    e.year = 152
    e.events.append(ev.make_event(year=152, kind="war", title="war", subject="x", realms=[a["id"], b["id"]],
                                  end_year=155))
    life._wars(152)
    assert life.stance_of(pair, 155) == "war" and life.stance_of(pair, 156) != "war"
    assert life.war_factor(*pair) > warm
    assert life.link_factor(153)[0][cross] == 0


def test_forms_of_rule_start_from_the_authored_design_and_change_on_evidence(ground):
    e = engine(ground)
    realm = e.realms[0]
    ground.governments = {realm["id"]: {"authority": "elected", "values": ["trade"], "pillars": []}}
    try:
        e = engine(ground)
    finally:
        ground.governments = {}
    life = e.life
    assert life.form[0] == te.FORMS.index("merchant_republic")
    assert life.initial[0] == life.form[0]
    # Authored forms hold for forty years before evidence may change them.
    e.realms[0]["last_war"] = e.params.start_year + 30
    e.last_food = {"need": np.ones(e.P), "unmet": np.ones(e.P)}
    life._forms(e.params.start_year + 35)
    assert life.form[0] == te.FORMS.index("merchant_republic")
    life._forms(e.params.start_year + 40)
    assert life.form[0] == te.FORMS.index("crown")
    event = e.events[-1]
    assert event["kind"] == "reform" and event["form"] == "crown" and event["previous_form"] == "merchant_republic"
    assert life._form_changes == [[0, te.FORMS.index("crown")]]
    # A merchant republic trades more and pays different upkeep than a crown.
    assert te.TRADE[2] > te.TRADE[1] and te.WAR[2] < te.WAR[1]


def test_a_great_work_is_paid_for_completed_and_becomes_a_story_pin(ground, monkeypatch):
    e = engine(ground)
    life = e.life
    e.tick(150)
    realm = e.realms[0]
    realm.update(treasury=4., stability=.9)
    monkeypatch.setattr(te, "year_rng", lambda *a: SimpleNamespace(random=lambda: 0.))
    life._works(151)
    work = life.works[0]
    assert work["realm"] == realm["id"] and work["completed"] is None
    town = e.towns[work["town_index"]]
    assert town["alive"] and e.owner[town["parcel"]] == 0
    paid = realm["treasury"]
    for year in range(152, 152 + te.WORK_YEARS):
        realm["treasury"] = max(realm["treasury"], te.WORK_COST)
        life._works(year)
    assert work["completed"] == 151 + te.WORK_YEARS
    assert paid >= te.WORK_COST
    told = next(row for row in e.events if row["kind"] == "great_work")
    assert told["settlements"] == [town["id"]] and told["work"] == work["kind"]
    result = life.result()
    run = dict(run_id="b"*32, empire=result)
    pins = story_pins(run)
    assert len(pins) == sum(w["completed"] is not None and w["ended"] is None for w in result["works"])
    assert pins and all(valid_edit_id(pin["id"]) for pin in pins)
    assert normalise_overrides({"custom_pois": pins})["custom_pois"] == pins
    assert pins[0]["name"].endswith(town["name"]) and pins[0]["trade_run"] == "b"*32
    # A work whose town is gone is not pinned.
    town["alive"] = False
    life._works(160)
    assert work["ended"] == 160 and not story_pins(dict(run_id="b"*32, empire=life.result()))


def test_a_town_its_trade_left_becomes_a_ruin_the_wild_takes_back(ground):
    e = engine(ground)
    life = e.life
    e.tick(150)
    realm = e.realms[0]
    p = next(q for q in e.parcels_of(0).tolist() if q != realm["capital"])
    town = Engine._found_town(e, 150, p, realm)
    degree = np.zeros(e.P, int)
    for year in range(151, 151 + te.QUIET_YEARS - 1):
        life.decline(year, degree)
    assert town["alive"]
    life.decline(151 + te.QUIET_YEARS, degree)
    assert not town["alive"] and p in life.ruins
    assert e.events[-1]["kind"] == "town_abandoned" and e.events[-1]["ends"] == [town["name"]]
    life.wild[p] = 0.
    life.after_trade(170, np.zeros(len(e.links.a)), np.ones(len(e.links.a)), np.ones(e.P))
    assert life.wild[p] == pytest.approx(.01)
    again = Engine._found_town(e, 171, p, realm)
    life.resettled(171, again)
    assert p not in life.ruins and life.ruin_log[-1][4] == 171
    assert e.events[-1]["kind"] == "settled"


def test_checkpoints_carry_the_empire_state(tmp_path):
    root = richer_world(tmp_path)
    first = simulate(root, PARAMS, SEED)
    restored = simulate(root, PARAMS, SEED, checkpoints=first["checkpoints"][1:2])
    assert restored["empire"] == first["empire"]


def test_an_ordinary_history_run_keeps_its_own_rules(ground):
    plain = Engine(ground, SEED, RunParams.read(PARAMS))
    assert plain._war_factor(0, 1) == 1.0
    assert plain._learning_contacts() == plain._contacts()
    assert not hasattr(plain, "life")
