"""Independent replay of saved lake cuts and releases against saved discharge.

This validator does not use LakeRouting's incremental algorithm. It rebuilds
seasonal accumulation from runoff with a fresh topological traversal and checks
each intercepted lake budget plus terminal-flow closure.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
from .analysis import cells_by_label
from .storage import read_json
from .scientific_validation import InvariantResult
from .sphere import Grid

SEASONS=('midwinter','spring','midsummer','autumn')
BUDGET_TERMS=('inflow','direct_precipitation','evaporation','seepage','outflow','storage_change')


def _budget_closes(budget, author_exchange=0.):
    """A lake's year closes: what reaches it leaves, is lost or is stored.

    Each term is saved to 1e-3 m3, so the tolerance follows the largest term,
    not the inflow side: a lake the routing fallback left draining its own
    storage (nothing reaching it, no liquid falling on it) has an inflow side of
    zero against terms of billions of cubic metres.
    """
    terms=[float(budget[key]) for key in BUDGET_TERMS]
    gap=terms[0]+terms[1]+author_exchange-sum(terms[2:])
    return abs(gap)<=1e-3*len(terms)+1e-5*max(abs(term) for term in (*terms, author_exchange))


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
    if version==3 and model.get('model_version')==3:
        from .observed_water_validation import check
        return check(fields, graph, model, radius_km)
    if version==2 and model.get('model_version')==2:
        return check_settled_lakes(fields,graph,model,radius_km=radius_km,liquid_source=liquid_source)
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
               and _budget_closes(budget))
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


def check_settled_lakes(fields, graph, model, *, radius_km, liquid_source=None):
    """Replay lake model 2: channel discharge, lake arrivals and spill paths.

    Independent of the equilibrium solver: dry runoff is accumulated with a
    fresh Kahn traversal of the saved channel receivers (the one course each
    cell's water and its river take), stopping at saved lake cells and at
    each lake's outlet crest, where water reaching its brim joins it.
    Recorded overflow leaves its crest and runs on down the channel, and must
    reach the lake, hollow or sea it is recorded for. Its native path must
    start in its lake, cross the crest at lake level and never climb.
    """
    from .surface_topology import neighbours
    seasons=tuple(graph.get('season_names') or ())
    if seasons not in (SEASONS,('annual',)):raise ValueError('Unrecognized lake-routing seasons')
    k=len(seasons)
    runoff_keys=[f'runoff_{s}_mm' for s in seasons]
    discharge_keys=(['discharge_mean_m3s'] if seasons==('annual',) else [f'discharge_{s}_m3s' for s in seasons])
    required=['land','elevation','hydrology_runoff_source','lake_id','channel_receiver',
        'discharge_mean_m3s',*runoff_keys,*discharge_keys]
    missing=[key for key in required if key not in fields]
    if missing:raise ValueError('Settled lake evidence is missing: '+', '.join(missing))
    land=np.asarray(fields['land'],bool)
    if land.ndim!=2:raise ValueError('Lake evidence needs a two-dimensional grid')
    h,w=land.shape;n=land.size
    for key in required:
        data=np.asarray(fields[key])
        if data.shape!=land.shape or not np.isfinite(data).all():
            raise ValueError('Invalid settled lake field: '+key)
    flat_land=land.ravel()
    source=np.asarray(fields['hydrology_runoff_source'],bool).ravel()
    if (source&~flat_land).any():raise ValueError('Ocean cannot contribute terrestrial runoff')
    lake_id=np.asarray(fields['lake_id']).ravel()
    if lake_id.dtype.kind not in 'iu':raise ValueError('Lake identifiers must be integers')
    wet=lake_id>=0
    if (wet&~flat_land).any():raise ValueError('A saved lake lies outside land')
    z=np.asarray(fields['elevation'],float).ravel()
    receiver=np.asarray(fields['channel_receiver'])
    if not np.issubdtype(receiver.dtype,np.integer):raise ValueError('Receivers must be integer indices')
    receiver=receiver.astype(np.int64).ravel()
    if ((receiver<-1)|(receiver>=n)).any() or (receiver[~flat_land]>=0).any():
        raise ValueError('Invalid settled channel receivers')
    active=(receiver>=0)&~wet  # standing water stops dry runoff
    season_weights=np.asarray(model.get('season_weights'),float)
    seconds=float(model.get('seconds_per_year',0))
    if (season_weights.shape!=(k,) or not np.isfinite(season_weights).all()
            or (season_weights<=0).any() or not np.isclose(season_weights.sum(),1.)
            or not np.isfinite(seconds) or seconds<=0):
        raise ValueError('Lake-routing seasonal durations are invalid')
    grid=Grid(w,h,radius_km);area=grid.cell_area_km2.ravel()
    nodes=graph.get('lakes') or []
    if int(model.get('solved_basins',-1))!=len(nodes):raise ValueError('Lake node count does not match routing evidence')
    by_id={}
    shore=np.zeros(n)
    # Every lake's cells from one grouping of the raster, in raster order.
    values,grouped,bounds=cells_by_label(lake_id)
    footprint={int(value):grouped[bounds[index]:bounds[index+1]] for index,value in enumerate(values.tolist())}
    for node in nodes:
        lid=int(node['id'])
        if lid in by_id:raise ValueError('Duplicate lake identifier')
        by_id[lid]=node
        if lid not in footprint:raise ValueError(f'Lake {lid} has no saved footprint')
        routing=node.get('routing') or {}
        fraction=float(routing.get('shoreline_fraction',0.))
        shoreline=np.asarray(routing.get('shoreline_cells',[]),dtype=np.int64)
        if (not 0.<=fraction<=1. or (shoreline<0).any() or (shoreline>=n).any()
                or wet[shoreline].any() or not flat_land[shoreline].all()):
            raise ValueError(f'Lake {lid} shoreline share is invalid')
        shore[shoreline]=fraction
    for record in model.get('terminal_hollow_records') or []:
        # Unpainted hollows can still wet a share of their floor group.
        fraction=float(record.get('shoreline_fraction',0.))
        shoreline=np.asarray(record.get('shoreline_cells',[]),dtype=np.int64)
        if (not 0.<=fraction<=1. or (shoreline<0).any() or (shoreline>=n).any()
                or wet[shoreline].any() or not flat_land[shoreline].all()):
            raise ValueError('A terminal hollow floor share is invalid')
        shore[shoreline]=fraction
    if not np.isin(lake_id[wet],list(by_id)).all():raise ValueError('Unrecorded lake footprint')
    local=np.stack([fields[key] for key in runoff_keys]).astype(float).reshape(k,n)*area[None,:]*1000.
    if (local<0).any():raise ValueError('Runoff cannot be negative')
    local[:,~source]=0;local[:,wet]=0;local*=(1.-shore)[None,:]
    replay=local.copy()
    adjacent=neighbours(grid)
    # A lake's outlet crest (the dry cells its overflow crosses at its own
    # level) is where water arriving at its brim joins it; the crest carries
    # the outflow on.
    delivery={}
    for record in model.get('outlet_entries') or []:
        cell=int(record.get('cell',-1));lid=int(record.get('lake',-1))
        if (not 0<=cell<n or lid not in by_id or not flat_land[cell] or wet[cell] or receiver[cell]<0
                or cell in delivery):
            raise ValueError('A lake outlet entry is invalid')
        delivery[cell]=lid
    for cell,lid in delivery.items():
        near=adjacent[:,cell]
        if not (np.any(lake_id[near]==lid) or any(delivery.get(int(other))==lid for other in near)):
            raise ValueError('A lake outlet entry is not on its lake')
    entry=np.zeros(n,dtype=bool);entry[list(delivery)]=True
    active&=~entry
    # A delta's branches: the one place water splits, into exact shares. A
    # branch can lie on a lake's outlet crest (a lake brimming at the delta's
    # apex): water reaching it joins the lake, and the overflow leaving the
    # lake divides there.
    split={}
    for record in model.get('distributary_splits') or []:
        cell=int(record.get('cell',-1));arm=int(record.get('arm',-1));share=float(record.get('share',-1))
        if (not 0<=cell<n or not 0<=arm<n or not (active[cell] or entry[cell]) or not 0.<share<1.
                or not np.any(adjacent[:,cell]==arm) or arm==receiver[cell] or cell in split):
            raise ValueError('A delta distributary split is invalid')
        split[cell]=(arm,share)
    terminal=flat_land&~wet&~entry&(receiver<0)
    transfer_out={lid:np.zeros(k) for lid in by_id}
    spilled=np.zeros((k,n))
    hollow_out=np.zeros(k);path_failures=[];ends=[];ocean_arm=np.zeros(k)
    tolerance_m=1e-3
    paved = np.asarray(fields.get("sealed_runoff_mask", np.zeros_like(land)), dtype=bool).ravel()
    starts={}  # where each pool's own overflow courses start
    for record in model.get('transfers') or []:
        cells=record.get('cells') or []
        if len(cells)>1:starts.setdefault(int(record.get('source_hierarchy_node',-1)),set()).add(int(cells[1]))
    for index,record in enumerate(model.get('transfers') or []):
        cells=np.asarray(record.get('cells'),dtype=np.int64);crest=int(record.get('crest_end',-1))
        amount=np.asarray(record.get('seasonal_m3'),float)
        if (cells.ndim!=1 or cells.size<2 or (cells<0).any() or (cells>=n).any()
                or not 1<=crest<cells.size or amount.shape!=(k,)
                or not np.isfinite(amount).all() or (amount<0).any()
                or not np.isclose(amount.sum(),float(record.get('rate_m3yr',-1)),rtol=1e-9,atol=1e-6)
                or not np.all(np.any(adjacent[:,cells[:-1]]==cells[None,1:],axis=0))):
            path_failures.append(index);continue
        source_lake=int(record.get('source_lake',-1))
        # A paved hollow can spill straight off its bank into a natural
        # terminal. A lake already at that bank receives the water there.
        bank = (source_lake < 0 and paved.size == n and paved[cells[crest-1]]
                and not paved[cells[crest]] and flat_land[cells[crest]])
        if crest == cells.size-1 and not (bank and (wet[cells[-1]] or receiver[cells[-1]] < 0)):
            path_failures.append(index);continue
        tail=[]
        for cell in cells[1:]:
            if wet[cell] or not flat_land[cell]:break
            tail.append(int(cell))
        tail=np.asarray(tail,dtype=np.int64)
        level=z[cells[1]]
        heads=z[tail]
        spacing=np.abs(np.spacing(np.float32(level)))+tolerance_m
        if ((not tail.size and not (bank and wet[cells[1]])) or np.any(np.diff(heads[crest-1:])>spacing)
                or np.any(np.abs(z[cells[1:crest+1]]-level)>spacing)):
            path_failures.append(index);continue
        if source_lake>=0:
            node=by_id.get(source_lake)
            if (node is None or lake_id[cells[0]]!=source_lake
                    or abs(float(node['level_m'])-level)>spacing+1e-4):
                path_failures.append(index);continue
            transfer_out[source_lake]+=amount
        else:
            hollow_out+=amount
        # The overflow leaves its outlet entry and runs on with the channel,
        # past other lakes' entries, to the water it was sent to, the sea, a
        # dry hollow, or where the outflow of the pool it was sent to starts
        # (one brimming at the same saddle, which carries it on) or where it
        # joined that pool at its brim (``joins_at``).
        joins=(starts.get(int(record.get('receiving_hierarchy_node',-1)),set())
               |{int(record.get('joins_at',-1))}
               if record.get('joins_outflow') else set())
        end=int(cells[1]);steps=0;part=1.;arms=[];mouths=[]
        if end not in joins and source_lake>=0 and delivery.get(end)==source_lake:
            spilled[:,end]+=amount
            if end in split:
                arms.append((split[end][0],split[end][1]));part=1.-split[end][1]
            end=int(receiver[end])
        while (end not in joins and flat_land[end] and not wet[end] and receiver[end]>=0 and steps<=n):
            spilled[:,end]+=amount*part
            if end in split:
                arms.append((split[end][0],part*split[end][1]));part*=1.-split[end][1]
            end=int(receiver[end]);steps+=1
        while arms:
            # A delta arm carries its share to its own mouth in the sea.
            arm,share=arms.pop()
            while flat_land[arm] and not wet[arm] and receiver[arm]>=0 and steps<=n:
                spilled[:,arm]+=amount*share
                if arm in split:
                    arms.append((split[arm][0],share*split[arm][1]));share*=1.-split[arm][1]
                arm=int(receiver[arm]);steps+=1
            mouths.append((arm,share))
        for mouth,share in mouths:
            if flat_land[mouth]:path_failures.append(index)
            else:ocean_arm+=amount*share
        amount=amount*part
        ends.append((index,record,end,amount,end in joins))
    indegree=np.bincount(receiver[active],minlength=n)
    for cell,(arm,_share) in split.items():
        if active[cell]:indegree[arm]+=1
    ready=np.flatnonzero(indegree==0).tolist();visited=0
    while ready:
        cell=ready.pop();visited+=1
        if not active[cell]:continue
        target=int(receiver[cell])
        if cell in split:
            arm,share=split[cell]
            replay[:,target]+=replay[:,cell]*(1.-share);replay[:,arm]+=replay[:,cell]*share
            indegree[arm]-=1
            if indegree[arm]==0:ready.append(arm)
        else:replay[:,target]+=replay[:,cell]
        indegree[target]-=1
        if indegree[target]==0:ready.append(target)
    if visited!=n:raise ValueError('Saved channel receivers contain a cycle')
    # A lake's arrivals are the dry water reaching its cells or its outlet
    # entry, and the overflow other lakes send it.
    arrival={lid:replay[:,footprint[lid]].sum(axis=1) for lid in by_id}
    for cell,lid in delivery.items():
        arrival[lid]=arrival[lid]+replay[:,cell]
    ocean_arrival=replay[:,~flat_land].sum(axis=1)+ocean_arm;sink_arrival=replay[:,terminal].sum(axis=1)
    for index,record,end,amount,joined in ends:
        receiving=int(record.get('receiving_lake',-2))
        if bool(record.get('joins_outflow'))!=joined:path_failures.append(index)
        elif joined:
            if receiving in arrival:arrival[receiving]=arrival[receiving]+amount
            elif receiving==-1:sink_arrival=sink_arrival+amount
            else:path_failures.append(index)
        elif bool(record.get('to_ocean')):
            if flat_land[end]:path_failures.append(index)
            else:ocean_arrival=ocean_arrival+amount
        elif entry[end] or wet[end]:
            if receiving!=(delivery[end] if entry[end] else int(lake_id[end])):path_failures.append(index)
            else:arrival[receiving]=arrival[receiving]+amount
        elif receiving!=-1 or not terminal[end]:path_failures.append(index)
        else:
            sink_arrival=sink_arrival+amount
            spilled[:,end]+=amount  # the hollow's pit holds what arrives
    replay[:,entry]=0.
    replay+=spilled
    saved=np.stack([fields[key] for key in discharge_keys]).astype(float).reshape(k,n)
    saved*=seconds*season_weights[:,None]
    dry=flat_land&~wet
    tolerance=1e-3+1e-5*np.abs(replay)
    invalid=(np.abs(saved-replay)>tolerance)&dry[None,:]
    max_relative=float(np.max((np.abs(saved-replay)/np.maximum(np.abs(replay),1.))[:,dry])) if dry.any() else 0.
    def agrees(a,b):return bool(np.all(np.abs(np.asarray(a,float)-np.asarray(b,float))<=1e-3+1e-5*np.abs(np.asarray(b,float))))
    budget_failures=[];precip_total=0.;loss_total=0.;author_total=0.
    for lid,node in by_id.items():
        proof=node.get('routing') or {};budget=node['annual_water_balance_m3']
        values=[budget[key] for key in ('inflow','direct_precipitation','evaporation','seepage','outflow','storage_change')]
        author_exchange = float(budget.get('author_exchange', 0.))
        if not np.isfinite([*values, author_exchange]).all():raise ValueError('Lake budget contains non-finite values')
        incoming=arrival[lid]
        lake_discharge=saved[:,footprint[lid]]
        valid=(agrees(proof.get('intercepted_seasonal_m3',[-1]*k),incoming)
               and agrees(budget['inflow'],incoming.sum())
               and agrees(budget['outflow'],transfer_out[lid].sum())
               and agrees(node.get('seasonal_outflow_m3',[-1]*k),transfer_out[lid])
               and agrees(lake_discharge,np.repeat(incoming[:,None],lake_discharge.shape[1],axis=1))
               and bool(node['hydrologically_open'])==bool(transfer_out[lid].sum()>0)
               and (author_exchange == 0. or proof.get('authored_level'))
               and agrees(author_exchange, proof.get('author_exchange_m3yr', 0.))
               and _budget_closes(budget, author_exchange))
        if not valid:budget_failures.append(lid)
        precip_total+=float(budget['direct_precipitation'])
        loss_total+=float(budget['evaporation']+budget['seepage']+budget['storage_change'])
        author_total+=author_exchange
    sources=float(local.sum())+precip_total+max(author_total, 0.)
    sinks=float(ocean_arrival.sum())+loss_total+float(sink_arrival.sum()-hollow_out.sum())
    sinks+=max(-author_total, 0.)
    closure=abs(sources-sinks)/max(abs(sources),abs(sinks),1.)
    failed=bool(invalid.any() or budget_failures or path_failures or closure>1e-5)
    return InvariantResult('hydrology.lake_flux','error' if failed else 'pass',
        'Saved settled lakes, spill paths and dry discharge disagree' if failed else
        'Settled lake budgets, spill paths and channel discharge conserve water',
        {'model_version':2,'lake_count':len(nodes),'transfer_count':len(model.get('transfers') or []),
         'seasonal_cell_mismatches':int(invalid.sum()),'max_relative_discharge_error':max_relative,
         'lake_budget_failures':budget_failures[:20],'spill_path_failures':path_failures[:20],
         'global_relative_closure':closure,'source_m3':sources,'terminal_and_lake_sink_m3':sinks,
         'absolute_tolerance_m3':1e-3,'relative_tolerance':1e-5,
         'liquid_source_verified':liquid_source is not None,
         'scope':'Saved runoff on the saved channel receivers, recorded lake liquid input, losses and native spill paths; '
                 'not a re-solve of the equilibrium, calibrated evaporation or a transient lake forecast.'})


def saved_check(root,archive):
    try:
        graph=read_json(str(Path(root)/'hydrology_graph.json'),{}) or {}
        config=read_json(str(Path(root)/'world_config.json'),{}) or {}
        return check_lake_routing(archive,graph,radius_km=float(config.get('radius_km') or 6371.))
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as error:
        return InvariantResult('hydrology.lake_flux','error','Lake-flow evidence cannot be verified: '+str(error),{})
