"""Receiving shorelines, snapshot timing and unchanged finite water solves."""
from dataclasses import replace
import numpy as np
import pytest

from world.depression_paths import spill_channel, validate_spill_transfer
from world.depression_storage import StorageGeometry
from world.sphere import Grid


def geometry(ocean_level=0.):
    grid=Grid(24,10,100.);grid.cell_area_km2[:]=1e-6
    z=np.full((10,24),-10.);land=np.zeros(z.shape,bool)
    land[1:9,2:22]=True;z[land]=20.
    z[4,6:22]=[4,4,8,7,6,5,1,1,5,4,3,2,1,0,0,0]
    return StorageGeometry(grid,z+ocean_level,land,ocean_level_m=ocean_level)


def solve(g,receiver_volume=0.,source_volume=12.,record=True):
    initial=np.zeros(g.land.shape);initial[4,12]=receiver_volume
    initial=g.fill(initial).depth_m
    source=np.zeros(g.land.shape);source[4,6]=source_volume
    return g.fill(source,initial_depth_m=initial,record_spills=record)


@pytest.mark.parametrize('volume,head,fraction',[(2.,2.,.75),(4.,3.,.5),(8.,5.,0.)])
def test_channel_stops_at_interpolated_receiving_lake(volume,head,fraction):
    g=geometry();r=solve(g,volume);event=r.spills[0];c=event.channel_at_start
    assert c.receiver_kind=='lake' and c.receiving_pool==1
    assert c.receiving_head_m==head
    assert c.source_cells==(103,104) and c.dry_cells==(104,105,106,107)
    assert c.inlet_edge==(107,108) and c.inlet_fraction==fraction
    z=g.elevation.ravel();a,b=c.inlet_edge
    assert (1-fraction)*z[a]+fraction*z[b]==head
    assert all(z[i]>=head for i in c.dry_cells)
    assert z[b]<head
    # Preserve the original routing evidence and every m3, while removing the
    # submerged pit from the dry-channel interpretation.
    assert event.path.cells[-1]==108 and event.volume_m3==4.
    quiet=solve(g,volume,record=False)
    np.testing.assert_array_equal(r.depth_m,quiet.depth_m)
    assert r.ocean_m3==quiet.ocean_m3 and r.retained_m3==quiet.retained_m3


def test_dry_pit_and_later_wet_inlet_are_different_snapshots():
    g=geometry();first=solve(g);event=first.spills[0]
    assert event.channel_at_start.receiver_kind=='dry_pit'
    assert event.channel_at_start.inlet_edge is None
    assert event.channel_at_start.dry_cells[-1]==108
    # Final receiving head is3m, but the pulse entered an empty basin. Do not
    # rewrite the event's earlier geometry using the final water mask.
    assert first.depth_m[4,12]==2.
    later=spill_channel(g,event,receiving_pool=1,receiving_head_m=3.)
    assert later.receiver_kind=='lake' and later.inlet_fraction==.5
    assert event.channel_at_start.receiver_kind=='dry_pit'


@pytest.mark.parametrize('datum',[0.,1000.,-100.])
def test_ocean_contact_uses_prescribed_surface_and_is_datum_invariant(datum):
    g=geometry(datum);result=solve(g,8.,source_volume=20.)
    event=next(e for e in result.spills if not g.land.ravel()[e.path.terminal])
    channel=event.channel_at_start
    assert channel.receiver_kind=='ocean' and channel.receiving_pool is None
    assert channel.receiving_head_m==datum
    assert channel.inlet_edge==(117,94) and channel.inlet_fraction==0.
    assert g.elevation.ravel()[94]==datum-10.
    assert all(g.land.ravel()[i] for i in channel.dry_cells)


@pytest.mark.parametrize('pool,head,match',[
    (None,2.,'active receiving pool'),(True,2.,'active receiving pool'),
    (0,2.,'active receiving pool'),(99,2.,'active receiving pool'),
    (1,None,'finite pool level'),(1,float('nan'),'within its active pool'),
    (1,.5,'within its active pool'),(1,6.,'within its active pool'),
    (2,5.,'contain the spill terminal'),
])
def test_invalid_receiver_evidence_is_rejected(pool,head,match):
    g=geometry();event=solve(g).spills[0]
    with pytest.raises(ValueError,match=match):
        spill_channel(g,event,receiving_pool=pool,receiving_head_m=head)


def test_corrupt_path_is_not_hidden_by_shoreline_clipping():
    g=geometry();event=solve(g).spills[0]
    bad=replace(event,path=replace(event.path,cells=(103,104,107,108)))
    with pytest.raises(ValueError,match='non-neighbouring'):
        spill_channel(g,bad,receiving_pool=1,receiving_head_m=3.)


@pytest.mark.parametrize('change',[
    dict(inlet_fraction=.2),dict(dry_cells=(104,105,106,107,108)),
    dict(receiving_head_m=2.),dict(receiver_kind='invented'),
    dict(receiving_pool=99),dict(inlet_edge=(106,108)),
])
def test_independent_validator_rejects_inconsistent_channel_snapshot(change):
    g=geometry();event=solve(g,4.).spills[0]
    validate_spill_transfer(g,event)
    with pytest.raises(ValueError):
        validate_spill_transfer(g,replace(event,channel_at_start=replace(event.channel_at_start,**change)))


def test_merged_receiver_above_source_saddle_requires_backwater_model():
    grid=Grid(16,8,100.);grid.cell_area_km2[:]=1e-6
    z=np.full((8,16),-10.);land=np.zeros(z.shape,bool)
    land[1:7,3:13]=True;z[land]=9.
    z[3:5,5:7]=1.;z[3:5,9:11]=2.;z[3:5,7:9]=5.
    g=StorageGeometry(grid,z,land);source=np.zeros(z.shape);source[3,5]=20.
    event=g.fill(source,record_spills=True).spills[0]
    parent=g.hierarchy.nodes[event.path.source_pool-1].parent
    with pytest.raises(ValueError,match='backwater'):
        spill_channel(g,event,receiving_pool=parent,receiving_head_m=6.)


def test_full_zero_height_join_records_exact_topological_head():
    # Two lower bowls (floors 1 m) join across (2, 4) at 3 m, and a separate
    # saddle at (1, 5) = 3 m opens that merged pool to the sea at the same
    # height, so the parent has birth_m == spill_m == 3 m. An upper bowl
    # (floor 2 m, saddle 5 m) spills directly into that full zero-height join.
    # (Previously relied on rng(56) where a node detoured past an adjacent sea
    # cell to reach a zero-height join; LK-B1 fixed that detour.)
    grid=Grid(16,8,100.);grid.cell_area_km2[:]=1e-6
    z=np.full((8,16),-10.);land=np.zeros(z.shape,bool)
    land[1:7,2:14]=True;z[land]=10.
    z[2,3]=1.;z[2,5]=1.;z[2,4]=3.             # two bowls joining at 3 m (visited before row 3/col 6)
    z[3,5]=1.;z[4,5]=1.;z[5,5]=1.;z[6,5]=3.   # separate saddle at (6, 5) = 3 m to southern sea
    z[4,3]=2.;z[3,3]=5.                       # upper bowl spilling over 5 m saddle into (2, 3)
    g=StorageGeometry(grid,z,land)
    joined=[n for n in g.hierarchy.nodes if n.children and n.birth_m==n.spill_m==3.]
    assert len(joined)==1
    pool_id=joined[0].id
    initial_src=np.zeros(z.shape);initial_src[2,3]=2.;initial_src[2,5]=8.
    initial=g.fill(initial_src)
    source=np.zeros(z.shape);source[4,3]=10.
    traced=g.fill(source,initial_depth_m=initial.depth_m,record_spills=True)
    channels=[e.channel_at_start for e in traced.spills if e.channel_at_start.receiving_pool==pool_id]
    assert channels and channels[0].receiving_head_m==3.
    quiet=g.fill(source,initial_depth_m=initial.depth_m)
    np.testing.assert_array_equal(traced.depth_m,quiet.depth_m)
