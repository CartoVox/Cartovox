"""Independent replay of saved lake cuts and releases against saved discharge.

This validator does not use LakeRouting's incremental algorithm. It rebuilds
seasonal accumulation from runoff with a fresh topological traversal and checks
each intercepted lake budget plus terminal-flow closure.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
from .storage import read_json
from .scientific_validation import InvariantResult
from .sphere import Grid

SEASONS=('midwinter','spring','midsummer','autumn')


def check_lake_routing(fields, graph, *, radius_km):
    from .surface_liquid_validation import check_source
    liquid_source = check_source(fields, graph, radius_km=radius_km)
    model=graph.get('lake_routing') or {}
    version=int(np.asarray(fields.get('lake_routing_schema',0)))
    if not version:
        if model:
            raise ValueError('Lake-routing graph evidence requires the archive model marker')
        return InvariantResult('hydrology.lake_flux','warning',
            'This older world has no proof of distributed lake-flow accounting',{'model_version':None})
    if version!=1 or model.get('model_version')!=1:
        raise ValueError('Unsupported or missing lake-routing model evidence')
    seasons=tuple(graph.get('season_names') or ())
    if seasons not in (SEASONS,('annual',)):raise ValueError('Unrecognized lake-routing seasons')
    k=len(seasons)
    runoff_keys=[f'runoff_{s}_mm' for s in seasons]
    discharge_keys=(['discharge_mean_m3s'] if seasons==('annual',) else [f'discharge_{s}_m3s' for s in seasons])
    required=['land','hydrology_runoff_source','depression_id','lake_id',
        'flow_receiver_a','flow_receiver_b','flow_fraction_a','flow_fraction_b',
        'discharge_mean_m3s',*runoff_keys,*discharge_keys]
    missing=[k for k in required if k not in fields]
    if missing:raise ValueError('Lake flow evidence is missing: '+', '.join(missing))
    land=np.asarray(fields['land'],bool)
    if land.ndim!=2:raise ValueError('Lake evidence needs a two-dimensional grid')
    h,w=land.shape;n=land.size
    for key in required:
        data=np.asarray(fields[key])
        if data.shape!=land.shape or not np.isfinite(data).all():
            raise ValueError('Invalid lake-routing field: '+key)
    source=np.asarray(fields['hydrology_runoff_source'],bool).ravel()
    if (source & ~land.ravel()).any():raise ValueError('Ocean cannot contribute terrestrial runoff')
    dep=np.asarray(fields['depression_id']).ravel();lake_id=np.asarray(fields['lake_id']).ravel()
    receivers=np.stack([fields['flow_receiver_a'],fields['flow_receiver_b']]).reshape(2,n)
    if not np.issubdtype(receivers.dtype,np.integer):raise ValueError('Receivers must be integer indices')
    original=np.stack([fields['flow_fraction_a'],fields['flow_fraction_b']]).astype(float).reshape(2,n)
    original[:,~land.ravel()]=0
    active=original>0
    if (original<0).any() or (original>1).any() or ((receivers<0)|(receivers>=n))[active].any():
        raise ValueError('Invalid lake-routing receivers or fractions')
    weights=original.copy()
    season_weights=np.asarray(model.get('season_weights'),float)
    seconds=float(model.get('seconds_per_year',0))
    if (season_weights.shape!=(k,) or not np.isfinite(season_weights).all()
            or (season_weights<=0).any() or not np.isclose(season_weights.sum(),1.)
            or not np.isfinite(seconds) or seconds<=0):
        raise ValueError('Lake-routing seasonal durations are invalid')
    area=Grid(w,h,radius_km).cell_area_km2.ravel()
    local=np.stack([fields[key] for key in runoff_keys]).astype(float).reshape(k,n)*area[None,:]*1000.
    if (local<0).any():raise ValueError('Runoff cannot be negative')
    local[:,~source]=0
    replay=local.copy()
    basins={int(b['id']):b for b in graph.get('depressions') or []}
    nodes=graph.get('lakes') or []
    if int(model.get('solved_basins',-1))!=len(nodes):raise ValueError('Lake node count does not match routing evidence')
    intercepted=[];seen=set();seen_ids=set()
    for node in nodes:
        bid=int(node['depression_basin_id']);lid=int(node['id'])
        if bid in seen or lid in seen_ids:raise ValueError('Duplicate solved lake basin or identifier')
        seen.add(bid);seen_ids.add(lid)
        if bid not in basins or basins[bid].get('conditioning')!='preserve':
            raise ValueError('A solved lake requires a preserved depression')
        cells=np.flatnonzero(dep==bid)
        if not len(cells):raise ValueError('Lake basin has no saved cells')
        branch,idx=np.nonzero((~np.isin(receivers[:,cells],cells)) & (original[:,cells]>0))
        starts=cells[idx];weights[branch,starts]=0
        wet=np.flatnonzero(lake_id==lid)
        if not len(wet) or not np.isin(wet,cells).all():raise ValueError('Lake footprint disagrees with its depression')
        flux=np.asarray(node['seasonal_outflow_m3'],float)
        if flux.shape!=(k,) or not np.isfinite(flux).all() or (flux<0).any():
            raise ValueError('Lake outflow is not a finite seasonal volume')
        outlet=node.get('outlet')
        if node['hydrologically_open']:
            target=int(outlet['cell']) if outlet else -1
            if not 0<=target<n or target in cells:raise ValueError('Open lake outlet is not outside its basin')
            replay[:,target]+=flux
        elif outlet or np.any(flux):
            raise ValueError('Closed lake cannot release water')
        intercepted.append((node,branch,starts,wet,flux))
    # Kahn traversal is independent of the generator's filled-height ordering.
    active=weights>0
    indegree=np.bincount(receivers[active],minlength=n)
    ready=np.flatnonzero(indegree==0).tolist();visited=0
    while ready:
        cell=ready.pop();visited+=1
        for branch in range(2):
            weight=weights[branch,cell]
            if weight<=0:continue
            target=int(receivers[branch,cell]);replay[:,target]+=replay[:,cell]*weight
            indegree[target]-=1
            if indegree[target]==0:ready.append(target)
    if visited!=n:raise ValueError('Saved lake-flow graph has a cycle')
    saved=np.stack([fields[key] for key in discharge_keys]).astype(float).reshape(k,n)
    saved*=seconds*season_weights[:,None]
    tolerance=1e-3+1e-5*np.abs(replay)
    invalid=np.abs(saved-replay)>tolerance
    max_relative=float(np.max(np.abs(saved-replay)/np.maximum(np.abs(replay),1.)))
    annual=np.asarray(fields['discharge_mean_m3s'],float).ravel()*seconds
    bad_annual=np.abs(annual-replay.sum(axis=0))>(1e-3+1e-5*np.abs(replay.sum(axis=0)))
    budget_failures=[];displaced_total=0.;precip_total=0.;loss_total=0.
    def agrees(a,b):return bool(np.all(np.abs(np.asarray(a)-np.asarray(b))<=1e-3+1e-5*np.abs(np.asarray(b))))
    for node,branch,starts,wet,flux in intercepted:
        routed=(replay[:,starts]*original[branch,starts][None,:]).sum(axis=1)
        displaced=local[:,wet].sum(axis=1)
        proof=node.get('routing') or {};budget=node['annual_water_balance_m3']
        if not np.isfinite(list(budget.values())).all():raise ValueError('Lake budget contains non-finite values')
        inflow=float((routed-displaced).sum())
        # Report an unsupported subtraction; do not silently clip a bad budget.
        valid=(agrees(proof.get('intercepted_seasonal_m3',[-1]*k),routed)
               and agrees(proof.get('displaced_runoff_seasonal_m3',[-1]*k),displaced)
               and agrees(budget['inflow'],inflow) and agrees(budget['outflow'],flux.sum())
               and agrees(budget['inflow']+budget['direct_precipitation'],
                          budget['evaporation']+budget['seepage']+budget['outflow']+budget['storage_change']))
        if not valid:budget_failures.append(int(node['id']))
        displaced_total+=float(displaced.sum());precip_total+=float(budget['direct_precipitation'])
        loss_total+=float(budget['evaporation']+budget['seepage']+budget['storage_change'])
    terminal=~(original>0).any(axis=0)
    sources=float(local.sum())-displaced_total+precip_total
    sinks=float(replay[:,terminal].sum())+loss_total
    closure=abs(sources-sinks)/max(abs(sources),abs(sinks),1.)
    failed=invalid.any() or bad_annual.any() or budget_failures or closure>1e-5
    return InvariantResult('hydrology.lake_flux','error' if failed else 'pass',
        'Saved lake releases and distributed discharge disagree' if failed else
        'Saved lake budgets and both downstream branches conserve water',
        {'model_version':version,'lake_count':len(nodes),'seasonal_cell_mismatches':int(invalid.sum()),
         'annual_cell_mismatches':int(bad_annual.sum()),'max_relative_discharge_error':max_relative,
         'lake_budget_failures':budget_failures,'global_relative_closure':closure,
         'source_m3':sources,'terminal_and_lake_sink_m3':sinks,
         'absolute_tolerance_m3':1e-3,'relative_tolerance':1e-5,
         'liquid_source_verified': liquid_source is not None,
         'scope':'Runoff, recorded direct lake liquid input, losses/storage and original network terminals; not calibrated evaporation or a transient lake forecast.'})


def saved_check(root,archive):
    try:
        graph=read_json(str(Path(root)/'hydrology_graph.json'),{}) or {}
        config=read_json(str(Path(root)/'world_config.json'),{}) or {}
        return check_lake_routing(archive,graph,radius_km=float(config.get('radius_km') or 6371.))
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as error:
        return InvariantResult('hydrology.lake_flux','error','Lake-flow evidence cannot be verified: '+str(error),{})
