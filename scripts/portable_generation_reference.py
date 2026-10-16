"""Benchmark-only references before portable reuse: 2bc23b3 (2026-09-08).

The original solver arithmetic and RNG remain frozen. On 2026-10-04, the
precipitation reference gained observational ocean/land source accumulators
for Delta V6's saved evaporation diagnostics, before boundary-layer mixing.
"""

from __future__ import annotations

# Installed only in isolated comparison workers; never in the application.

def _priority_flood_core(grid, elevation: np.ndarray,
                         land: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fill land depressions outward from the ocean using a stable min-heap.

    Returns the filled elevation and a parent pointer for every routed land
    cell.  Parent pointers form a loop-free forest leading to the ocean even on
    perfectly flat filled surfaces; later stages do not need to invent a biased
    epsilon slope to decide which side of a flat drains first.
    """

    z = np.asarray(elevation, dtype=np.float64)
    L = np.asarray(land, dtype=bool)
    n = grid.h * grid.w
    neighbours = _neighbour_indices(grid)
    zf = z.reshape(-1)
    landf = L.reshape(-1)
    filled = zf.copy()
    parent = np.full(n, -1, dtype=np.int64)
    flat_distance = np.zeros(n, dtype=np.int32)
    visited = ~landf.copy()
    heap: list[tuple[float, int]] = []

    coast = np.flatnonzero(_coastal_land(grid, L).reshape(-1))
    if coast.size == 0:
        # A physically invalid all-land planet still receives deterministic
        # drainage toward its global low point instead of hanging forever.
        coast = np.array([int(np.argmin(zf))], dtype=np.int64)
    for cell in coast:
        cell = int(cell)
        visited[cell] = True
        ocean_neighbours = neighbours[:, cell][~landf[neighbours[:, cell]]]
        if ocean_neighbours.size:
            parent[cell] = int(ocean_neighbours[np.argmin(zf[ocean_neighbours])])
        heapq.heappush(heap, (float(zf[cell]), cell))

    while heap:
        level, cell = heapq.heappop(heap)
        for neighbour in neighbours[:, cell]:
            neighbour = int(neighbour)
            if visited[neighbour] or not landf[neighbour]:
                continue
            visited[neighbour] = True
            next_level = max(float(zf[neighbour]), level)
            filled[neighbour] = next_level
            parent[neighbour] = cell
            flat_distance[neighbour] = (
                flat_distance[cell] + 1 if abs(next_level - level) <= 1e-12 else 0)
            heapq.heappush(heap, (next_level, neighbour))

    return (filled.reshape(z.shape), parent.reshape(z.shape),
            flat_distance.reshape(z.shape))

def _spill_edge(grid, cells: np.ndarray, mask: np.ndarray,
                elevation: np.ndarray, filled: np.ndarray, *, parent=None,
                flat_distance=None) -> tuple[int, int, float]:
    """Return the lowest inside/outside edge connecting a depression onward."""

    neighbours = _neighbour_indices(grid)
    flat_mask = mask.reshape(-1)
    z = elevation.reshape(-1)
    f = filled.reshape(-1)
    best: tuple[float, int, float, int, int] | None = None
    for cell in cells:
        inside = int(cell[0]) * grid.w + int(cell[1])
        candidates = ([np.asarray(parent).reshape(-1)[inside]] if parent is not None
                      else neighbours[:, inside])
        for outside in candidates:
            outside = int(outside)
            if outside < 0 or flat_mask[outside]:
                continue
            # Filled level is the hydraulic saddle; original relief breaks ties
            # in favour of the least terrain alteration.
            saddle = max(float(f[inside]), float(f[outside]))
            alteration = max(0.0, saddle - min(float(z[inside]), float(z[outside])))
            distance = int(np.asarray(flat_distance).reshape(-1)[inside]) if flat_distance is not None else 0
            candidate = (saddle, distance, alteration, inside, outside)
            if best is None or candidate < best:
                best = candidate
    if best is None:
        inside = int(cells[0, 0]) * grid.w + int(cells[0, 1])
        return inside, inside, float(f.reshape(-1)[inside])
    return best[3], best[4], best[0]

def condition_terrain(grid, cfg, elevation: np.ndarray,
                      land: np.ndarray, *, propose_repairs=False) -> ConditioningResult:
    """Build the depression inventory and a minimally altered routing surface."""

    z = np.asarray(elevation, dtype=np.float64)
    L = np.asarray(land, dtype=bool)
    filled, parent, flat_distance = _priority_flood_core(grid, z, L)
    depth = np.where(L, np.maximum(filled - z, 0.0), 0.0)
    candidate = L & (depth > float(cfg.hydro_depression_epsilon_m))
    labels, components = label_components(grid, candidate, min_area_km2=0.0)
    depression_id = np.where(candidate, labels, -1).astype(np.int32)
    basins: list[DepressionBasin] = []
    routing = filled.copy()
    parent_flat = parent.reshape(-1)

    for component in components:
        cells = np.asarray(component["cells"], dtype=np.int64)
        ys, xs = cells[:, 0], cells[:, 1]
        flat = ys * grid.w + xs
        local_depth = depth[ys, xs]
        pit_local = int(np.argmin(z[ys, xs]))
        pit = int(flat[pit_local])
        spill_cell, outlet_cell, spill_elevation = _spill_edge(
            grid, cells, depression_id == int(component["id"]), z, filled,
            parent=parent, flat_distance=flat_distance)

        # The Priority-Flood parent chain is also the least-fill escape path.
        # Its length determines whether a shallow obstruction is best treated as
        # a breached channel or retained as a real basin.
        breach_steps = 0
        cursor = pit
        seen = set()
        component_flat = set(int(value) for value in flat)
        while cursor in component_flat and cursor not in seen and breach_steps < grid.h * grid.w:
            seen.add(cursor)
            cursor = int(parent_flat[cursor])
            breach_steps += 1
            if cursor < 0:
                break

        proposal = _conditioning_kind(
            cfg, float(component["area_km2"]), float(local_depth.max()), breach_steps)
        kind = proposal if propose_repairs else 'preserve'
        if kind == "fill":
            routing[ys, xs] = filled[ys, xs]
        elif kind == "breach":
            # Preserve the visible terrain.  The parent forest supplies a
            # hydraulic breach for routing without carving a conspicuous trench
            # into the delivered elevation map.
            routing[ys, xs] = z[ys, xs]
        else:
            # Preserved depressions become lake/endoreic nodes.  Their filled
            # surface is retained only as a routing potential toward the saddle.
            routing[ys, xs] = filled[ys, xs]

        basins.append(DepressionBasin(
            id=int(component["id"]),
            cells=cells,
            area_km2=float(component["area_km2"]),
            pit=pit,
            spill_cell=int(spill_cell),
            outlet_cell=int(outlet_cell),
            pit_elevation_m=float(z.reshape(-1)[pit]),
            spill_elevation_m=float(spill_elevation),
            maximum_depth_m=float(local_depth.max()),
            mean_depth_m=float(np.average(
                local_depth, weights=grid.cell_area_km2[ys, xs])),
            conditioning=kind,
            repair_proposal=proposal,
        ))

    # Link nested/serial depressions by walking from each outlet along the
    # Priority-Flood forest until another depression or the ocean is reached.
    # This turns a collection of polygons into the basin hierarchy needed for
    # lake chains and upstream-to-downstream water balances.
    labels_flat = depression_id.reshape(-1)
    updated: list[DepressionBasin] = []
    for basin in basins:
        cursor = int(basin.outlet_cell)
        seen = set()
        parent_id = -1
        while cursor >= 0 and cursor not in seen:
            seen.add(cursor)
            label = int(labels_flat[cursor])
            if label >= 0 and label != basin.id:
                parent_id = label
                break
            if not L.reshape(-1)[cursor]:
                break
            cursor = int(parent_flat[cursor])
        updated.append(replace(basin, parent_id=parent_id))
    basins = updated

    counts = {kind: sum(b.conditioning == kind for b in basins)
              for kind in ("fill", "breach", "preserve")}
    diagnostics = {
        'model_version': 2,
        'mode': 'repair_proposals' if propose_repairs else 'remaining_depressions',
        'repair_candidates': {kind: sum(b.repair_proposal == kind for b in basins)
                              for kind in ('fill', 'breach', 'preserve')},
        "model": "priority-flood depression hierarchy",
        "depression_count": len(basins),
        "filled_micro_depressions": counts["fill"],
        "breached_depressions": counts["breach"],
        "preserved_basins": counts["preserve"],
        "maximum_fill_depth_m": round(float(depth.max()), 3),
        "conditioned_area_km2": round(float(grid.cell_area_km2[candidate].sum()), 1),
    }
    return ConditioningResult(
        filled_elevation=filled,
        routing_elevation=routing,
        depression_depth=depth,
        depression_id=depression_id,
        flood_parent=parent,
        flat_distance=flat_distance,
        basins=tuple(basins),
        diagnostics=diagnostics,
    )

def precipitation(self, u, v, temp, sst):
        """
        Moisture is picked up over warm water, carried by the wind, and
        dropped where the air is forced to rise: over mountains (orographic),
        into convergence zones (the ITCZ and storm tracks), and by convection
        where it is hot and humid.
        """
        g, cfg = self.g, self.cfg
        q = np.zeros(self.elev.shape)
        precip = np.zeros(self.elev.shape)
        source_q = {
            "ocean": np.zeros(self.elev.shape),
            "recycled": np.zeros(self.elev.shape),
            "unresolved": np.zeros(self.elev.shape),
        }
        source_precip = {key: np.zeros(self.elev.shape) for key in source_q}
        evaporation_source = np.zeros(self.elev.shape)
        evapotranspiration_source = np.zeros(self.elev.shape)
        budget = {
            "initial_storage": self._area_total(q),
            "ocean_evaporation": 0.0,
            "recycled_evapotranspiration": 0.0,
            "precipitation": 0.0,
            "numerical_transport_adjustment": 0.0,
        }

        def transport(operation):
            """Apply one existing q operation and advance diagnostic tracers."""
            nonlocal q, source_q
            q_before = self._area_total(q)
            before_totals = {
                key: self._area_total(value) for key, value in source_q.items()
            }
            q = operation(q)
            source_q = {
                key: operation(value) for key, value in source_q.items()
            }
            source_q = self._reconcile_moisture_sources(
                q, source_q, before_totals)
            budget["numerical_transport_adjustment"] += (
                self._area_total(q) - q_before)

        # Static forcing terms
        # Orographic uplift responds to the mountain barrier the airflow
        # actually sees, not to single-pixel roughness. Differencing the raw
        # terrain and then rectifying with max(...,0) turns that roughness into
        # speckled uplift, which the wind then smears into streaks.
        dhe, dhn = g.gradient(g.smooth(np.maximum(self.elev, 0.0), passes=3, weight=0.5))
        # Divergence is effectively a second derivative of the pressure field,
        # built from central differences twice over. That chain amplifies
        # small-scale noise, and because the wind field is steady the resulting
        # ripple is baked into the rainfall forcing on every one of the hundreds
        # of transport steps -- which is what banded the whole planet. Smooth it
        # to the scale the circulation is actually resolved at.
        div = g.smooth_km(g.divergence(u, v), cfg.divergence_smoothing_km)
        conv = np.maximum(-div, 0.0)
        conv_n = conv / max(np.percentile(conv, 99), 1e-12)

        # Descending air does not rain, full stop. This -- not heavy rainout --
        # is what makes the subtropical deserts: the Hadley cell's sinking limb
        # suppresses precipitation even where there is plenty of moisture about.
        subs = np.maximum(div, 0.0)
        subs_n = np.clip(subs / max(np.percentile(subs, 97), 1e-12), 0.0, 1.0)
        suppress = 1.0 - cfg.subsidence_suppression * subs_n

        qsat_sea = magnus_qsat(np.clip(sst, -2.0, 34.0))
        qsat_air = magnus_qsat(np.clip(temp, -30.0, 45.0))
        # Smoothed, so the sharp land/sea temperature step at every coastline
        # does not act like a wall that wrings the air out on the beach.
        qsat_cap = g.smooth(qsat_air, passes=10, weight=0.5) * 1.35
        convective = np.clip((temp - 16.0) / 14.0, 0.0, 1.6)

        # Storm-track wander.
        #
        # A seasonal-mean wind field is perfectly steady, so in the winter
        # westerlies every air parcel follows the same latitude line for the
        # whole run. The dry streak cast by one coastal peak then rides east
        # across an entire continent without ever spreading, and the map ends up
        # ruled with horizontal stripes. Real weather is made of individual
        # storms that wander a few degrees either side of the mean track, which
        # is what smears those streaks out. These slowly-varying perturbations
        # stand in for that wander.
        wander = []
        if cfg.storm_wander_ms > 0:
            for k in range(6):
                pe = self.g.smooth(
                    self._noise_field(41.0 + 13.0 * k), passes=6, weight=0.5)
                pn = self.g.smooth(
                    self._noise_field(97.0 + 13.0 * k), passes=6, weight=0.5)
                s = max(np.percentile(np.abs(pn), 90), 1e-9)
                wander.append((pe / s * cfg.storm_wander_ms,
                               pn / s * cfg.storm_wander_ms))

        dt = 3.0e4
        for it in range(cfg.moisture_iterations):
            if wander:
                du, dv = wander[it % len(wander)]
                advect = self._advection_sampler(u + du, v + dv, dt)
            else:
                advect = self._advection_sampler(u, v, dt)
            # Humidity and its three source tracers follow the same flow.
            # Release the stencil before the rest of the moisture step; keeping
            # all six storm states would trade this saving for persistent RAM.
            transport(advect)
            del advect

            # Evaporation from the sea surface
            evap = cfg.evaporation_rate * np.maximum(qsat_sea - q, 0.0) * self.ocean
            q = q + evap
            source_q["ocean"] += evap
            evaporation_source += evap
            budget["ocean_evaporation"] += self._area_total(evap)

            # Uplift terms. Rain needs air to rise: over flat open ocean with
            # no convergence there is little forcing, so parcels keep their
            # moisture and carry it to the coast instead of dumping it at sea.
            upslope = np.maximum(u * dhe + v * dhn, 0.0) / 1000.0
            lift = (
                cfg.rainout_base
                + cfg.orographic_gain * upslope * 3.0e-3
                + cfg.convergence_gain * conv_n * 0.02
                + cfg.convective_gain * convective * 0.012
            ) * suppress
            # Backstop saturation, against the smoothed capacity. The ceiling is
            # generous because the moisture in transit sits in a deep column,
            # not in a thin film at the surface temperature.
            lift = lift + np.maximum(q - qsat_cap, 0.0) * 0.30

            p = np.minimum(q, q * np.clip(lift, 0.0, 0.9))
            attributed = sum(source_q.values())
            denominator = np.maximum(attributed, 1e-18)
            remaining = p.copy()
            for key in ("ocean", "recycled"):
                part = p * source_q[key] / denominator
                source_precip[key] += part
                source_q[key] = np.maximum(source_q[key] - part, 0.0)
                remaining -= part
            # Assign the final component by subtraction so the source fields
            # close cell-for-cell even at floating-point round-off limits.
            part = np.maximum(remaining, 0.0)
            source_precip["unresolved"] += part
            source_q["unresolved"] = np.maximum(
                source_q["unresolved"] - part, 0.0)
            q = q - p
            precip += p
            budget["precipitation"] += self._area_total(p)

            # Continental moisture recycling. A large share of what falls on
            # vegetated land transpires straight back into the passing air and
            # rains again further inland. Without this term every continental
            # interior turns to desert a few hundred km from the coast, which
            # is exactly what the first run produced.
            # Transpired moisture is returned to the *boundary layer*, which is
            # well mixed, so it is spread before it can rain again. Returning it
            # to the same cell makes recycling a point-wise positive feedback --
            # wetter cell, more moisture, wetter still -- and coupling that to
            # advection produces Turing-style banding right across every
            # continent at the scale of the mixing length.
            recycle = cfg.land_recycle * np.clip((temp - 2.0) / 22.0, 0.0, 1.0)
            returned = p * np.where(self.land, recycle, 0.0)
            evapotranspiration_source += returned
            returned = g.smooth(returned, passes=3, weight=0.55)
            q = q + returned
            source_q["recycled"] += returned
            budget["recycled_evapotranspiration"] += self._area_total(returned)

            transport(lambda field: self._eddy_mix(
                field, cfg.eddy_mixing, cfg.eddy_length_km))
            transport(lambda field: g.smooth(field, passes=1, weight=0.10))

        budget["final_storage"] = self._area_total(q)
        budget["closure_residual"] = (
            budget["initial_storage"]
            + budget["ocean_evaporation"]
            + budget["recycled_evapotranspiration"]
            + budget["numerical_transport_adjustment"]
            - budget["precipitation"]
            - budget["final_storage"]
        )
        self._last_moisture_diagnostic = {
            "source_precip_raw": source_precip,
            "evaporation_raw": evaporation_source,
            "evapotranspiration_raw": evapotranspiration_source,
            "budget": budget,
        }

        return precip

def build_name_registry(named: Dict[str, Any], seed: int,
                        choices: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Create stable records and flag confusing pairs among important names."""
    choices = choices or {"entities": {}, "banned": []}
    etymologies = named.get("etymology") or {}
    records: List[Dict[str, Any]] = []
    all_primary: List[str] = []
    for bucket in NAME_BUCKETS:
        values = named.get(bucket) or {}
        if not isinstance(values, dict):
            continue
        for key, generated_name in values.items():
            entity_id = f"{bucket}:{key}"
            major = bucket != "cities" or str(key).startswith("C")
            choice = (choices.get("entities") or {}).get(entity_id, {})
            canonical = choice.get("selected") or generated_name
            etymology = (etymologies.get(bucket) or {}).get(key, {})
            root_gloss = " + ".join(root.get("meaning", "")
                                    for root in etymology.get("roots", []) if root.get("meaning"))
            meaning, meaning_source = effective_meaning(
                choice, etymology, canonical, root_gloss)
            record = {
                "id": entity_id,
                "type": bucket,
                "feature_id": key,
                "generated": generated_name,
                "canonical": canonical,
                "status": "locked" if choice.get("locked") else (
                    "accepted" if choice.get("selected") else "generated"),
                "scope": "major" if major else "local",
                "language": etymology.get("lang"),
                "stem": etymology.get("stem"),
                "gloss": meaning,
                "meaning_source": meaning_source,
                "generated_gloss": root_gloss,
                "pronunciation": etymology.get("pronunciation") or etymology.get("ipa"),
                "phonetic_key": phonetic_key(canonical),
                "alternatives": [],
                "conflicts": [],
                # Choosing a canonical alternative is the author's review.
                # Keep the warning only while the generated form is still the
                # undecided canonical value.
                "review_warnings": (list(etymology.get("review_warnings") or [])
                                    if not choice.get("selected") else []),
            }
            if bucket == "cultures":
                record["alternatives"] = _culture_alternative_records(
                    entity_id, (named.get("languages") or {}).get(key, "khorash"),
                    seed, all_primary + [canonical], count=8)
            else:
                record["alternatives"] = _alternative_records(
                    entity_id, etymology, seed, all_primary + [canonical],
                    count=8 if major else 2)
            records.append(record)
            all_primary.append(canonical)

    locked_conflicts = []
    for i, left in enumerate(records):
        for right in records[i + 1:]:
            # Compare the invented word, not generic map scaffolding. "The Sea
            # of X" and "The Sea of Y" do not confuse a reader; X and Y might.
            left_word = left.get("stem") or left["canonical"]
            right_word = right.get("stem") or right["canonical"]
            score = similarity(left_word, right_word)
            same_opening = _letters(left_word)[:5] == _letters(right_word)[:5]
            if score >= 0.72 or (same_opening and len(_letters(left_word)) >= 5):
                severity = "high" if score >= 0.82 or same_opening else "medium"
                left["conflicts"].append({"with": right["id"], "name": right["canonical"],
                                          "similarity": round(score, 3), "severity": severity})
                right["conflicts"].append({"with": left["id"], "name": left["canonical"],
                                           "similarity": round(score, 3), "severity": severity})
                locked_types = _collision_types(
                    left["canonical"], right["canonical"])
                if (left["status"] == right["status"] == "locked"
                        and locked_types):
                    locked_conflicts.append({
                        "left_id": left["id"], "left_name": left["canonical"],
                        "right_id": right["id"], "right_name": right["canonical"],
                        "types": locked_types,
                        "resolution": "author_action_required",
                    })

    major_records = [item for item in records if item["scope"] == "major"]
    conflict_groups = {}
    for scope in ("major", "local"):
        for severity in ("high", "medium"):
            conflict_groups[f"{scope}_{severity}"] = sum(
                1 for item in records
                if item["scope"] == scope
                and any(conflict["severity"] == severity
                        for conflict in item["conflicts"])
            )
    return {
        "schema_version": 2,
        "seed": int(seed),
        "world": named.get("world"),
        "records": records,
        "audit": {
            "total": len(records),
            "exact_collisions": len(all_primary) - len(set(all_primary)),
            "high_conflicts": sum(1 for item in major_records
                                  if any(c["severity"] == "high" for c in item["conflicts"])),
            "local_high_conflicts": sum(1 for item in records
                                        if item["scope"] == "local" and
                                        any(c["severity"] == "high" for c in item["conflicts"])),
            "locked": sum(1 for item in records if item["status"] == "locked"),
            "locked_conflicts": len(locked_conflicts),
            "review_required": sum(
                1 for item in records if item.get("review_warnings")),
            "conflict_groups": conflict_groups,
        },
        "locked_conflicts": locked_conflicts,
        "banned": list(choices.get("banned") or []),
    }


def build_tectonic_provenance(grid, tectonics, elevation: np.ndarray,
                              land: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Return a JSON-safe audit of plates, boundaries, motion, and relief."""
    elev = np.asarray(elevation, dtype=float)
    land = np.asarray(tectonics.land if land is None else land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=float)
    total_area = max(float(area.sum()), 1.0)

    plates = []
    continental = np.asarray(tectonics.continental_mask, dtype=bool)
    for plate in tectonics.plates:
        mask = tectonics.plate_id == plate.id
        plate_area = float(area[mask].sum())
        continental_area = float(area[mask & continental].sum())
        plates.append({
            "id": int(plate.id),
            "area_mkm2": round(plate_area / 1e6, 3),
            "planet_area_share": round(plate_area / total_area, 5),
            "continental_crust_share": round(
                continental_area / max(plate_area, 1.0), 5),
            "oceanic_crust_reference_age_myr": round(float(plate.age_myr), 2),
            "angular_speed_deg_per_myr": round(float(plate.omega), 4),
            "euler_pole": _euler_pole(plate.euler),
            "primary_ridge_id": getattr(plate, "motion_anchor_id", None),
            "motion_alignment": _number(
                getattr(plate, "motion_alignment", float("nan")), 4),
        })

    ridge_anchors = []
    for anchor in getattr(tectonics, "primary_ridge_anchors", []):
        plate_a, plate_b = anchor["pair"]
        contact = tectonics.is_boundary & (
            ((tectonics.plate_id == plate_a)
             & (tectonics.other_plate == plate_b))
            | ((tectonics.plate_id == plate_b)
               & (tectonics.other_plate == plate_a)))
        divergent = contact & np.isin(tectonics.btype, (RIFT, RIDGE))
        ridge = contact & (tectonics.btype == RIDGE)
        ridge_anchors.append({
            "id": int(anchor["id"]),
            "plate_pair": [int(plate_a), int(plate_b)],
            "location": _euler_pole(anchor["xyz"]),
            "sampled_boundary_cells": int(anchor["boundary_cells"]),
            "approx_contact_length_km": round(
                float(anchor["boundary_length_km"])),
            "oceanic_contact_share": round(float(anchor["oceanic_share"]), 4),
            "active_contact_cells": int(contact.sum()),
            "divergent_contact_share": round(
                float(divergent.sum()) / max(int(contact.sum()), 1), 4),
            "spreading_ridge_contact_share": round(
                float(ridge.sum()) / max(int(contact.sum()), 1), 4),
        })

    alignments = [
        plate["motion_alignment"] for plate in plates
        if plate["motion_alignment"] is not None
    ]
    divergent_shares = [
        anchor["divergent_contact_share"] for anchor in ridge_anchors
        if anchor["active_contact_cells"]
    ]
    motion_summary = {
        "kind": getattr(tectonics, "motion_model", "deep_time_euler_motions"),
        "primary_ridge_count": len(ridge_anchors),
        "mean_plate_alignment_away_from_ridges": (
            round(float(np.mean(alignments)), 4) if alignments else None),
        "mean_primary_contact_divergent_share": (
            round(float(np.mean(divergent_shares)), 4)
            if divergent_shares else None),
        "primary_ridges": ridge_anchors,
    }

    boundary_rows = []
    for boundary_type in BOUNDARY_ORDER:
        mask = tectonics.btype == boundary_type
        # Boundaries occupy cells on both sides of a seam. Half of the local
        # square-cell span is therefore a more useful line-length estimate than
        # counting the whole double-width raster band.
        span_km = np.sqrt(area)
        approx_length = float((span_km[mask] * 0.5).sum())
        boundary_rows.append({
            "type": BOUNDARY_NAMES[boundary_type],
            "code": int(boundary_type),
            "cells": int(mask.sum()),
            "approx_length_km": round(approx_length),
            "median_relative_speed_cm_per_year": _number(
                np.percentile(tectonics.rel_speed[mask], 50)
                * grid.radius_km * 0.1, 3) if mask.any() else None,
            "median_normalized_intensity": _percentile(
                tectonics.b_intensity, mask, 50, digits=3),
            "land_share": round(float(mask[land].sum()) / max(int(mask.sum()), 1), 4),
            "elevation_p10_m": _percentile(elev, mask, 10),
            "elevation_median_m": _percentile(elev, mask, 50),
            "elevation_p90_m": _percentile(elev, mask, 90),
        })

    if np.asarray(tectonics.is_boundary).any():
        distance_to_boundary, _ = jump_flood_distance(
            grid, np.asarray(tectonics.is_boundary, dtype=bool))
    else:
        distance_to_boundary = np.full(elev.shape, np.inf)
    stable_ocean = (~land) & (distance_to_boundary >= 700.0)
    stable_land = land & (distance_to_boundary >= 700.0)

    def near_boundary(boundary_type: int, reach_km: float) -> np.ndarray:
        source = tectonics.btype == boundary_type
        if not source.any():
            return np.zeros(elev.shape, dtype=bool)
        distance, _ = jump_flood_distance(grid, source)
        return distance <= reach_km

    ridge_near = near_boundary(RIDGE, 260.0) & ~land
    collision_near = near_boundary(COLLIDE, 320.0) & land
    leading_edge_near = near_boundary(SUBDUCT, 520.0) & land
    rift_near = near_boundary(RIFT, 220.0) & land
    trench_near = (near_boundary(SUBDUCT, 180.0)
                   | near_boundary(ARC, 160.0)) & ~land

    signals = {
        "spreading_ridge_swell": _response(
            elev, ridge_near, stable_ocean,
            "ocean floor near spreading ridges should stand above old basin floor"),
        "subduction_trench": _response(
            elev, trench_near, stable_ocean,
            "the low tail near convergent ocean boundaries should deepen"),
        "continental_collision_uplift": _response(
            elev, collision_near, stable_land,
            "continental collision zones should rise above stable continental crust"),
        "leading_edge_orogeny": _response(
            elev, leading_edge_near, stable_land,
            "continental leading edges near subduction should rise above stable crust"),
        "continental_rift_relief": _response(
            elev, rift_near, stable_land,
            "rift floors and shoulders should widen the local elevation range"),
    }
    # Trench depth is a lower-tail signal; make the directly comparable value
    # explicit instead of asking a reader to infer it from the medians.
    trench = signals["subduction_trench"]
    stable_ocean_p10 = _percentile(elev, stable_ocean, 10)
    trench["reference_p10_m"] = stable_ocean_p10
    trench["p10_difference_m"] = (
        round(trench["near_p10_m"] - stable_ocean_p10, 1)
        if trench["near_p10_m"] is not None and stable_ocean_p10 is not None
        else None)

    ridge_delta = signals["spreading_ridge_swell"]["difference_m"]
    collision_delta = signals["continental_collision_uplift"]["difference_m"]
    leading_edge_delta = signals["leading_edge_orogeny"]["difference_m"]
    trench_delta = trench["p10_difference_m"]
    checks = {
        "finite_motion_fields": bool(
            np.isfinite(tectonics.vel_e).all()
            and np.isfinite(tectonics.vel_n).all()
            and np.isfinite(tectonics.rel_speed).all()),
        "spreading_ridges_present": bool((tectonics.btype == RIDGE).any()),
        "ridge_swell_signal_positive": None if ridge_delta is None else ridge_delta > 0,
        "trench_low_tail_deepens": None if trench_delta is None else trench_delta < 0,
        "collision_uplift_signal_positive": (
            None if collision_delta is None else collision_delta > 0),
        "leading_edge_uplift_signal_positive": (
            None if leading_edge_delta is None else leading_edge_delta > 0),
        "triple_junction_topology_only": (
            count_four_way_junctions(tectonics.plate_id) == 0),
        "plate_motion_correlated_with_primary_ridges": (
            None if not alignments else float(np.mean(alignments)) >= 0.55),
        "primary_ridges_realized_as_divergent_boundaries": (
            None if not divergent_shares
            else float(np.mean(divergent_shares)) >= 0.50),
        "coastal_elevation_transition_present": (
            None if not getattr(tectonics, "coastal_transition", None)
            else bool(tectonics.coastal_transition.get("applied"))
            and tectonics.coastal_transition.get(
                "intermediate_elevation_share", 0.0) >= 0.50
            and tectonics.coastal_transition.get(
                "shoreline_jump_p90_after_m", float("inf"))
            <= tectonics.coastal_transition.get(
                "shoreline_jump_p90_before_m", -float("inf"))),
    }
    foundation = getattr(tectonics, "foundation", None)
    terrain_import = getattr(tectonics, "terrain_import", None)
    imported_coast_with_generated_relief = bool(
        terrain_import is not None
        and str((terrain_import.get("mapping") or {}).get(
            "relief_basis", "")).startswith("author coastline"))
    if terrain_import is not None and not imported_coast_with_generated_relief:
        checks["ridge_swell_signal_positive"] = None
        checks["trench_low_tail_deepens"] = None
        checks["collision_uplift_signal_positive"] = None
        checks["leading_edge_uplift_signal_positive"] = None
        checks["coastal_elevation_transition_present"] = None
        checks["terrain_relief_derived_from_plate_model"] = False
        model_scope = {
            "kind": "author-supplied heightfield with diagnostic plate overlay",
            "simulates_geological_time": False,
            "simulates_supercontinent_cycle": False,
            "boundary_basis": (
                "generated relative Euler-rotation velocities, retained as an "
                "inspectable diagnostic overlay"),
            "relief_basis": "author-supplied heightfield; see terrain_import.json",
            "causal_warning": (
                "Plate boundaries did not generate the imported mountains, "
                "trenches, coastlines, or continental divisions."),
        }
    elif imported_coast_with_generated_relief:
        checks["terrain_relief_derived_from_plate_model"] = True
        checks["coastline_derived_from_plate_model"] = False
        model_scope = {
            "kind": "author-supplied coastline with generated tectonic relief",
            "simulates_geological_time": False,
            "simulates_supercontinent_cycle": False,
            "boundary_basis": (
                "relative Euler-rotation velocity projected onto generated "
                "plate boundaries"),
            "relief_basis": (
                "generated tectonic relief rescaled inside the author's land "
                "and water masks; see terrain_import.json"),
            "causal_warning": (
                "The imported coastline and continental outline were authored, "
                "not generated by the plate model."),
        }
    elif foundation is not None:
        checks["finite_foundation_fields"] = bool(all(
            np.isfinite(field).all() for field in (
                tectonics.foundation_crust_age_myr,
                tectonics.foundation_crust_thickness_km,
                tectonics.foundation_elevation_m)))
        model_scope = {
            "kind": "selected deep-time era refined as a finished world",
            "simulates_geological_time": True,
            "simulates_supercontinent_cycle": True,
            "selected_age_myr": tectonics.foundation_selected_age_myr,
            "history_phase": foundation.manifest.get("phase"),
            "boundary_basis": (
                "evolved persistent plate Euler motions projected onto each "
                "active, unsutured boundary"),
            "relief_basis": (
                "inherited deep-time crust age, thickness and relief, refined "
                "with high-resolution boundary response profiles"),
        }
    else:
        model_scope = {
            "kind": "single kinematic snapshot",
            "simulates_geological_time": False,
            "simulates_supercontinent_cycle": False,
            "boundary_basis": (
                "Euler-rotation velocities organized around a few primary "
                "spreading systems, then projected onto each plate boundary"),
            "relief_basis": (
                "distance-decayed profiles for collisions, subduction, arcs, "
                "rifts, ridges, transforms, hotspot tracks, and resolved "
                "coastal elevation envelopes"),
        }

    return {
        "schema_version": 1,
        "model_scope": model_scope,
        "plate_count": len(plates),
        "plate_topology": {
            "four_way_junction_blocks": count_four_way_junctions(
                tectonics.plate_id),
            "four_way_junction_blocks_before_repair": int(
                getattr(tectonics, "plate_junctions_before", 0)),
            "cells_reassigned_to_resolve_junctions": int(
                getattr(tectonics, "plate_junction_cells_reassigned", 0)),
            "sutured_plate_group_count": (
                int(len(np.unique(tectonics.foundation_plate_group_id)))
                if foundation is not None else None),
            "continental_boundary_share": round(
                float((tectonics.is_boundary & continental).sum())
                / max(int(tectonics.is_boundary.sum()), 1), 5),
            "note": (
                "Continents are buoyant crust carried across plates; they are "
                "not themselves plate IDs. Continental plate boundaries become "
                "rifts, collisions, or transforms according to relative motion."),
        },
        "plates": plates,
        "plate_motion": motion_summary,
        "boundaries": boundary_rows,
        "relief_signals": signals,
        "coastal_transition": (
            None if terrain_import is not None
            else getattr(tectonics, "coastal_transition", None)),
        # What the author pinned by hand, if anything. Absent on every world
        # the generator laid out on its own.
        "author_intent": _author_intent(tectonics),
        "checks": checks,
    }


def _bind(module, names):
    from types import FunctionType
    namespace = dict(vars(module))
    for name in names:
        original = globals()[name]
        namespace[name] = FunctionType(original.__code__, namespace, name,
                                       original.__defaults__)
        # Keyword-only defaults (condition_terrain's propose_repairs) are
        # not part of the code object; without them every caller must pass one.
        namespace[name].__kwdefaults__ = original.__kwdefaults__
    return namespace[names[-1]]


def install():
    """Restore previous work, retaining the same allocator and solver settings."""
    from world import climate, hydrography, hydrology, naming, styles, tectonic_provenance
    hydrography.condition_terrain = _bind(
        hydrography, ('_priority_flood_core', '_spill_edge', 'condition_terrain'))
    hydrology.condition_terrain = hydrography.condition_terrain
    previous_rain = _bind(climate, ('precipitation',))
    def rainfall(self, u, v, temp, sst, **_kwargs):
        return previous_rain(self, u, v, temp, sst)
    climate.Climate.precipitation = rainfall
    # The previous rainfall routine prepares its own wander fields per call.
    climate.Climate._storm_wander = lambda self: None
    naming.build_name_registry = _bind(naming, ('build_name_registry',))
    styles.PreparedStyleFields = lambda: None
    tectonic_provenance.build_tectonic_provenance = _bind(
        tectonic_provenance, ('build_tectonic_provenance',))
