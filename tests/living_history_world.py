"""A small saved world for Living History tests: two continents, ten realms, towns, a river.

Test infrastructure, not a claim about generated worlds: just enough coherent
saved state (``world_data.npz``, the summary's settlements, the lore's realms
with their rivals) for a history run to have ground, people and pressure.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

H, W = 90, 180
RADIUS_KM = 3400.0
SEED = 424242
FAMILIES = ("vahlen", "khorash", "motu", "aeloria", "qadir")


def build(folder: Path, *, seed: int = SEED, realms: int = 10) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:H, :W]
    lat = 90.0 - (yy + 0.5) * 180.0 / H
    lon = -180.0 + (xx + 0.5) * 360.0 / W
    wobble = 6.0 * np.sin(np.radians(lon) * 3.0) + 4.0 * np.cos(np.radians(lat) * 5.0)
    land = (np.abs(lat + 0.3 * wobble) < 48) & (
        ((lon > -150 + wobble) & (lon < -35 - wobble)) | ((lon > 5 + wobble) & (lon < 150 - wobble)))
    ridge = np.exp(-((lon + 95.0) / 6.0) ** 2) + np.exp(-((lon - 80.0) / 7.0) ** 2)
    elevation = np.where(land, 250.0 + 2600.0 * ridge + 120.0 * rng.random((H, W)), -3200.0).astype(np.float32)
    precip = np.where(land, 250.0 + 1100.0 * np.exp(-(lat / 28.0) ** 2) * (1.0 - 0.5 * ridge), 1100.0)
    suitability = np.where(land, np.clip(0.75 - np.abs(lat) / 90.0 - 0.3 * ridge
                                         + 0.08 * rng.standard_normal((H, W)), 0.03, 1.0), 0.0)
    drainage = np.where(land & (np.abs(lon + 60.0) < 1.2), 150_000.0, np.where(land, 2_000.0, 0.0))
    # Seats spread over the land; realms are their nearest ground within reach.
    cells = np.argwhere(land & (suitability > 0.35))
    order = rng.permutation(len(cells))
    seats = []
    for index in order:
        r, c = cells[index]
        if all((abs(r - r2) + min(abs(c - c2), W - abs(c - c2))) > 18 for r2, c2 in seats):
            seats.append((int(r), int(c)))
        if len(seats) >= realms:
            break
    realm = np.full((H, W), -1, np.int16)
    best = np.full((H, W), np.inf)
    for value, (r, c) in enumerate(seats):
        dc = np.minimum(np.abs(xx - c), W - np.abs(xx - c))
        d = np.hypot(yy - r, dc)
        nearer = land & (d < best) & (d < 26)
        realm[nearer] = value
        best = np.where(nearer, d, best)
    np.savez_compressed(folder / "world_data.npz", land=land, elevation=elevation,
                        suitability=suitability.astype(np.float32), realm=realm,
                        precip_annual=precip.astype(np.float32), drainage_km2=drainage.astype(np.float32),
                        lake=np.zeros((H, W), bool))
    # Settlements: a capital at each seat and towns over the realms' ground.
    def row(r, c, port=False):
        return {"row": int(r), "col": int(c), "lat": float(lat[r, c]), "lon": float(lon[r, c]),
                "suitability": float(suitability[r, c]), "port": port}
    cradles = [row(r, c) for r, c in seats]
    town_cells = np.argwhere(land & (realm >= 0) & (suitability > 0.2))
    picks = rng.choice(len(town_cells), size=min(70, len(town_cells)), replace=False)
    towns = [row(*town_cells[i], port=bool(i % 5 == 0)) for i in sorted(picks.tolist())]
    names = {f"C{i + 1}": f"Seat{chr(65 + i)}" for i in range(len(cradles))}
    names.update({f"t{i + 1}": f"Town{i + 1}" for i in range(len(towns))})
    languages = {f"C{i + 1}": FAMILIES[i % len(FAMILIES)] for i in range(len(cradles))}
    summary = {"planet": {"seed": seed, "radius_km": RADIUS_KM}, "cradles": cradles, "secondary_centres": [],
               "towns": towns, "names": {"cities": names, "languages": languages}}
    (folder / "world_summary.json").write_text(json.dumps(summary))
    # Neighbouring realms are rivals, as the lore usually makes them.
    touching = set()
    for a, b in ((realm[:, :-1], realm[:, 1:]), (realm[:-1], realm[1:])):
        mask = (a != b) & (a >= 0) & (b >= 0)
        touching |= {(int(x), int(y)) for x, y in zip(a[mask], b[mask])}
    lore_realms = []
    for value in range(len(seats)):
        rivals = sorted({f"Realm {chr(65 + y)}" for x, y in touching if x == value}
                        | {f"Realm {chr(65 + x)}" for x, y in touching if y == value})
        lore_realms.append({"id": f"realm_{value + 1}", "name": f"Realm {chr(65 + value)}",
                            "capital": f"Seat{chr(65 + value)}", "culture_id": f"culture_{value + 1}",
                            "rivals": rivals, "allies": [], "disputes": []})
    (folder / "world_lore.json").write_text(json.dumps({"realms": lore_realms, "timeline": []}))
    return folder
