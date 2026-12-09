"""Measure one saved Earth against the source vectors and packed climate normals.

Run with --fetch-mouths once to cache independent river-mouth coordinates from Wikidata.
Subsequent measurements run offline. Rivers are ranked by mapped named length.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

import cv2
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


def river_scores(raw, saved):
    land = saved["land"]
    stream = saved["is_river"]
    lake = saved["lake"]
    receiver = saved["channel_receiver"].ravel()
    h, w = stream.shape
    # A source cell only counts if its actual downstream chain also reaches
    # the observed mouth. Disconnected painted channel fragments cannot pass.
    jump = np.where(receiver >= 0, receiver, np.arange(receiver.size))
    powers = []
    for _ in range(receiver.size.bit_length()):
        powers.append(jump)
        next_jump = jump[jump]
        if np.array_equal(next_jump, jump):
            break
        jump = next_jump
    rows = []
    mouths = json.loads((raw / "benchmark-river-mouths.json").read_text())
    for entity, parts in source_rivers(raw / "ne_10m_rivers_lake_centerlines.geojson"):
        near = np.zeros_like(stream)
        for point in mouths.get(entity, ()):
            r, c = cells(point, stream.shape)
            near[max(0, r-2):min(h, r+3), (c + np.arange(-2, 3)) % w] = True
        marked = (near & (stream | lake | ~land)).ravel()
        for jump in powers:
            marked = marked | marked[jump]
        upstream = marked.reshape(stream.shape) & (stream | lake)
        # Dilate on the globe across the date line, clipped at each pole.
        near = np.pad(upstream, ((0, 0), (1, 1)), mode="wrap")
        near = cv2.dilate(near.astype(np.uint8), np.ones((3, 3), np.uint8))[:, 1:-1]
        covered = total = 0.
        for _, coords, lengths in parts:
            for a, b, km in zip(coords, coords[1:], lengths):
                n = max(1, int(np.ceil(km / 8)))
                delta = b - a
                delta[0] = (delta[0] + 180) % 360 - 180
                samples = a + (np.arange(n)[:, None] + .5) / n * delta
                covered += km * near[cells(samples, stream.shape)].mean()
                total += km
        name = max(parts, key=lambda p: p[2].sum())[0]
        rows.append((name, round(total), float(100 * covered / total)))
    return rows


def measure(world, raw, bundle_dir=None):
    with np.load(world / "world_data.npz", allow_pickle=False) as saved:
        land, lake = saved["land"], saved["lake"]
        observed = (Observations.load(land.shape) if bundle_dir is None else
                    Observations.load(land.shape, lambda name: (bundle_dir / name).read_bytes()))
        koppen = saved["observed_koppen"] if "observed_koppen" in saved else None
        if koppen is None:
            from world.koppen import classify_saved_world
            koppen = classify_saved_world(str(world))
        expected = observed.koppen
        cover, _ = observed.apply_cover(np.full(land.shape, -1), np.zeros_like(land), land, lake,
                                        np.average(observed.temperature, axis=0, weights=DAYS))
        valid = land & (expected >= 0)
        temp = np.average(observed.temperature, axis=0, weights=DAYS)
        rain = observed.precipitation.sum(axis=0)
        def rmse(key, ref):
            use = land & np.isfinite(ref)
            return float(np.sqrt(np.mean((saved[key][use] - ref[use]) ** 2)))

        # Rank the named polygons by their spherical footprint. Membership is
        # checked in the finished hydrology lake field, not the input label map.
        area = np.broadcast_to(np.cos(np.deg2rad(90 - (np.arange(land.shape[0]) + .5)
                                                  * 180 / land.shape[0]))[:, None], land.shape)
        ids = observed.lakes.ravel()
        sizes = np.bincount(ids, weights=area.ravel())
        wet = np.bincount(ids, weights=(area * lake).ravel(), minlength=sizes.size)
        top = np.argsort(sizes[1:])[-50:] + 1
        rivers = river_scores(raw, saved)
        return dict(shape=list(land.shape), observed_koppen_percent=float(100 * (koppen[valid] == expected[valid]).mean()),
                    biome_percent=float(100 * (cover[cover >= 0] == saved["biome_id"][cover >= 0]).mean()),
                    temperature_rmse_c=rmse("temp_annual", temp), precipitation_rmse_mm_year=rmse("precip_annual", rain),
                    rivers_passing=sum(row[2] >= 80 for row in rivers),
                    lakes_at_least_80_percent=int(np.sum(wet[top] >= .8 * sizes[top])), rivers=rivers)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", type=Path)
    parser.add_argument("--raw", type=Path, default=Path.home() / ".cache/cartovox/observed-earth/raw")
    parser.add_argument("--bundle-dir", type=Path)
    parser.add_argument("--fetch-mouths", action="store_true", help="Update the development reference from Wikidata")
    args = parser.parse_args()
    if args.fetch_mouths:
        fetch_mouths(args.raw)
    print(json.dumps(measure(args.world, args.raw, args.bundle_dir), indent=2))
