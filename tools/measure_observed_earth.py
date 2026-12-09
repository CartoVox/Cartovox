"""Measure one saved Earth against the source vectors and packed climate normals.

Run with --fetch-mouths once to cache independent river-mouth coordinates from Wikidata.
For the main discharge-ranked test, pass --river-atlas with the reference extracted
by river_atlas_reference.py. The Natural Earth cross-check ranks mapped named length.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from world.observed_earth import DAYS, Observations


def distances(points):
    lon, lat = np.radians(np.asarray(points)).T
    arc = np.sin(np.diff(lat) / 2)**2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(np.diff(lon) / 2)**2
    return 12742 * np.arcsin(np.sqrt(np.clip(arc, 0, 1)))


def source_rivers(path):
    rivers = defaultdict(list)
    for feature in json.loads(path.read_text())["features"]:
        props = feature["properties"]
        name = props.get("name_en") or props.get("name")
        if not name or not props.get("wikidataid"):
            continue
        geometry = feature["geometry"]
        parts = geometry["coordinates"] if geometry["type"] == "MultiLineString" else [geometry["coordinates"]]
        for points in parts:
            lengths = distances(points)
            if lengths.sum():
                rivers[props["wikidataid"]].append((name, np.asarray(points), lengths))
    ranked = sorted(rivers.items(), key=lambda item: sum(km.sum() for _, _, km in item[1]), reverse=True)
    return ranked[:50]


def fetch_mouths(raw):
    """Cache only statements that explicitly locate the mouth of a river."""
    from urllib.request import Request, urlopen
    names = [entity for entity, _ in source_rivers(raw / "ne_10m_rivers_lake_centerlines.geojson")]
    mouths = {}
    for start in range(0, len(names), 20):
        ids = "%7C".join(names[start:start + 20])
        url = f"https://www.wikidata.org/w/api.php?action=wbgetentities&props=claims&format=json&ids={ids}"
        request = Request(url, headers={"User-Agent": "CartoVox physical geography validation/1.0 (development)"})
        with urlopen(request, timeout=60) as response:
            entities = json.load(response)["entities"]
        for entity, record in entities.items():
            claims = record.get("claims", {})
            locations = []
            for claim in claims.get("P403", ()):  # mouth of the watercourse
                if claim["rank"] != "deprecated":
                    locations.extend(claim.get("qualifiers", {}).get("P625", ()))
            for claim in claims.get("P625", ()):  # coordinates explicitly qualified as the mouth
                scope = claim.get("qualifiers", {}).get("P518", ())
                if claim["rank"] != "deprecated" and any(
                    q.get("datavalue", {}).get("value", {}).get("id") == "Q1233637" for q in scope
                ):
                    locations.append(claim["mainsnak"])
            coords = set()
            for location in locations:
                where = location.get("datavalue", {}).get("value", {})
                if "longitude" in where and "latitude" in where:
                    coords.add((where["longitude"], where["latitude"]))
            mouths[entity] = sorted(coords)
    target = raw / "benchmark-river-mouths.json"
    target.write_text(json.dumps(mouths, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def cells(coords, shape):
    h, w = shape
    lon, lat = np.asarray(coords).T
    return np.clip(((90 - lat) * h / 180).astype(int), 0, h - 1), (((lon + 180) * w / 360).astype(int) % w)


def atlas_rivers(reference):
    """Raw full-resolution main-stem geometry and ocean/inland outlet for each system."""
    with np.load(reference, allow_pickle=False) as atlas:
        coordinates, offsets = atlas["vertices"], atlas["offsets"]
        reach, basin = atlas["reach"], atlas["basin"]
        for outlet in atlas["outlets"]:
            identifier = int(outlet["reach"])
            parts = []
            mouth = None
            for i in np.flatnonzero(basin == identifier):
                points = coordinates[offsets[i]:offsets[i+1]]
                parts.append((str(identifier), points, distances(points)))
                if reach[i] == identifier:
                    mouth = points[-1]
            if mouth is None:
                raise ValueError(f"Missing RiverATLAS outlet {identifier}")
            yield parts, [mouth]


def named_rivers(raw):
    mouths = json.loads((raw / "benchmark-river-mouths.json").read_text())
    for entity, parts in source_rivers(raw / "ne_10m_rivers_lake_centerlines.geojson"):
        yield parts, mouths.get(entity, ())


def reference_lengths(parts, shape):
    """Distance represented in each model cell by the unsimplified survey."""
    h, w = shape
    weights = np.zeros(h * w)
    for _, coords, lengths in parts:
        counts = np.maximum(1, np.ceil(lengths / 8).astype(int))
        segments = np.repeat(np.arange(len(lengths)), counts)
        starts = np.cumsum(counts) - counts
        along = (np.arange(segments.size) - starts[segments] + .5) / counts[segments]
        delta = np.diff(coords, axis=0)
        delta[:, 0] = (delta[:, 0] + 180) % 360 - 180
        samples = coords[segments] + along[:, None] * delta[segments]
        row, col = cells(samples, shape)
        np.add.at(weights, row * w + col, (lengths / counts)[segments])
    return weights


def longest_course(weights, wet, terminal, receiver, arms=None):
    """Most reference kilometres within one cell of one wet route to the outlet.

    Each bit represents a source cell. Union along a downstream chain counts
    a bend's length once, even if several model cells pass close to it. At a
    confluence the two upstream paths remain separate.
    """
    h, w = wet.shape
    reference = np.flatnonzero(weights)
    nearby = {}
    for bit, cell in enumerate(reference):
        row, col = divmod(int(cell), w)
        for y in range(max(0, row-1), min(h, row+2)):
            for x in range(col-1, col+2):
                if wet[y, x % w]:
                    index = y * w + x % w
                    nearby[index] = nearby.get(index, 0) | (1 << bit)
    if arms:
        # Score each alternative path separately. Two arms of a delta cannot
        # pool their kilometres to pass the course threshold.
        memo = {}
        for start in nearby:
            stack = [(start,False)]
            while stack:
                cell, visited = stack.pop()
                if cell in memo:
                    continue
                successors = [int(receiver[cell]), *arms.get(cell, ())]
                successors = [i for i in successors if i>=0 and (wet.flat[i] or terminal.flat[i])]
                if not visited:
                    stack.append((cell,True))
                    stack.extend((i,False) for i in successors if i not in memo)
                    continue
                choices = {0} if terminal.flat[cell] else set()
                for other in successors:
                    choices.update(memo[other])
                local = nearby.get(cell,0)
                options = sorted({bits|local for bits in choices},key=int.bit_count,reverse=True)
                keep = []
                for bits in options:
                    if not any(bits & ~other == 0 for other in keep):
                        keep.append(bits)
                memo[cell] = keep
        candidates = {bits for cell in nearby for bits in memo[cell]}
        return covered_km(candidates,weights[reference])
    # A negative value denotes a dry gap, cycle or unrelated outlet.
    reaches = {}
    wet = wet.ravel()
    terminal = terminal.ravel()
    for start in nearby:
        trail = []
        seen = set()
        cell = start
        while cell >= 0 and cell not in reaches and cell not in seen and wet[cell]:
            seen.add(cell)
            trail.append(cell)
            cell = int(receiver[cell])
        bits = reaches.get(cell, -1)
        if cell >= 0 and terminal[cell]:
            bits = nearby.get(cell, 0)
            reaches[cell] = bits
        for cell in reversed(trail):
            if terminal[cell] and bits < 0:
                bits = 0
            if bits >= 0:
                bits |= nearby.get(cell, 0)
            reaches[cell] = bits
    return covered_km({reaches.get(cell,-1) for cell in nearby},weights[reference])


def covered_km(candidates,values):
    best = 0.
    for bits in candidates:
        if bits > 0:
            included = np.frombuffer(bits.to_bytes((len(values) + 7) // 8, "little"), np.uint8)
            indices = np.unpackbits(included, bitorder="little", count=len(values))
            best = max(best, float(np.dot(values, indices)))
    return best


def river_scores(raw, saved, reference=None, arms=None, diagnostics=None):
    land = saved["land"]
    wet = saved["is_river"] | saved["lake"]
    receiver = saved["channel_receiver"].ravel()
    h, w = land.shape
    # RiverATLAS ranks terminal basins. A named tributary can instead
    # discharge at the surveyed confluence with a larger channel.
    outlet = wet | ~land
    if reference:
        outlet = outlet & (receiver.reshape(land.shape) < 0)
        to_sea = land.ravel() & (receiver >= 0) & ~land.ravel()[np.maximum(receiver, 0)]
        outlet.ravel()[to_sea] = True
        for src,targets in (arms or {}).items():
            if any(not land.flat[t] for t in targets):
                outlet.flat[src] = True
    # Geographic coverage without connectivity provides a diagnostic upper
    # bound. A near-complete upper bound and a short best path indicate
    # splitting or capture, even where the line was drawn in the right place.
    near_channel = wet.copy()
    if diagnostics is not None:
        horizontal = wet | np.roll(wet, 1, axis=1) | np.roll(wet, -1, axis=1)
        near_channel[:] = horizontal
        near_channel[:-1] |= horizontal[1:]
        near_channel[1:] |= horizontal[:-1]
    rows = []
    for parts, mouths in (atlas_rivers(reference) if reference else named_rivers(raw)):
        near = np.zeros_like(wet)
        for point in mouths:
            r, c = cells(point, land.shape)
            near[max(0, r-2):min(h, r+3), (c + np.arange(-2, 3)) % w] = True
        weights = reference_lengths(parts, land.shape)
        covered = longest_course(weights, wet, near & outlet, receiver, arms)
        total = weights.sum()
        name = max(parts, key=lambda p: p[2].sum())[0]
        rows.append((name, round(total), float(100 * covered / total)))
        if diagnostics is not None and covered < .8*total:
            # Separate a wrong receiving outlet from a disconnected course.
            # The benchmark above always keeps its fixed two-cell tolerance.
            anywhere=longest_course(weights,wet,outlet,receiver,arms)
            radius=None
            if anywhere>=.8*total:
                y,x=cells(mouths[0],land.shape)
                yy,xx=np.ogrid[:h,:w]
                distance=np.maximum(abs(yy-y),abs((xx-x+w//2)%w-w//2))
                lo,hi=2,max(h,w//2)
                while hi-lo>1:
                    mid=(lo+hi)//2
                    if longest_course(weights,wet,outlet&(distance<=mid),receiver,arms)>=.8*total:
                        hi=mid
                    else:
                        lo=mid
                radius=int(hi)
            diagnostics[name]=dict(near_channel_percent=100*weights[near_channel.ravel()].sum()/total,
                                   unconstrained_percent=100*anywhere/total,
                                   nearest_qualifying_outlet_cells=radius)
    return rows


def measure(world, raw, bundle_dir=None, river_reference=None):
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        land, lake = saved["land"], saved["lake"]
        observed = (Observations.load(land.shape) if bundle_dir is None else
                    Observations.load(land.shape, lambda name: (bundle_dir / name).read_bytes()))
        koppen = saved["observed_koppen"] if "observed_koppen" in saved else None
        if koppen is None:
            from world.koppen import classify_saved_world
            koppen = classify_saved_world(str(world))
        cover_cells = land & ~lake & (observed.cover > 0) & (observed.cover <= 16)
        cover_agreement = (float(100 * np.mean(saved["observed_land_cover"][cover_cells] == observed.cover[cover_cells]))
                           if "observed_land_cover" in saved.files else None)
        expected = observed.koppen
        cover, _ = observed.apply_cover(np.full(land.shape, -1), np.zeros_like(land), land, lake,
                                        np.average(observed.temperature, axis=0, weights=DAYS))
        valid = land & (expected >= 0)
        temp = np.average(observed.temperature, axis=0, weights=DAYS)
        rain = observed.precipitation.sum(axis=0)
        def rmse(key, ref):
            use = land & np.isfinite(ref)
            return float(np.sqrt(np.mean((saved[key][use] - ref[use]) ** 2)))

        from tools.hydrolakes_shapes import FILENAME
        from tools.measure_earth_lakes import measure as measure_lakes
        lakes = measure_lakes(lake, raw / FILENAME, saved["lake_id"])
        graph=json.loads((world/'hydrology_graph.json').read_text())
        splits=graph.get('lake_routing',{}).get('distributary_splits',[])
        arms={int(r['cell']):(int(r['arm']),) for r in splits if 0<r['share']<1}
        diagnostics={}
        rivers = river_scores(raw, saved, river_reference, arms, diagnostics)
        return dict(shape=list(land.shape), observed_koppen_percent=float(100 * (koppen[valid] == expected[valid]).mean()),
                    koppen_coverage_percent=float(100 * valid.sum() / land.sum()),
                    igbp_class_match_percent=cover_agreement,
                    biome_coverage_percent=float(100 * (cover >= 0).sum() / (land & ~lake).sum()),
                    biome_percent=float(100 * (cover[cover >= 0] == saved["biome_id"][cover >= 0]).mean()),
                    temperature_rmse_c=rmse("temp_annual", temp), precipitation_rmse_mm_year=rmse("precip_annual", rain),
                    rivers_passing=sum(row[2] >= 80 for row in rivers),
                    lakes_at_least_80_percent=lakes["passing"],
                    lakes_iou_at_least_80_percent=lakes["iou_passing"], rivers=rivers, river_failures=diagnostics)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("--raw", type=Path, default=Path.home() / ".cache/cartovox/observed-earth/raw")
    parser.add_argument("--bundle-dir", type=Path)
    parser.add_argument("--river-atlas", type=Path, help="Use the 50 greatest outlet discharges in RiverATLAS")
    parser.add_argument("--fetch-mouths", action="store_true", help="Update the development reference from Wikidata")
    args = parser.parse_args()
    if args.fetch_mouths:
        fetch_mouths(args.raw)
    print(json.dumps(measure(args.world, args.raw, args.bundle_dir, args.river_atlas), indent=2))
