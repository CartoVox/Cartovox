"""Compare the same unused-feature ring builds across two independent source trees.

Run with PYTHONHASHSEED=0 and pass a source tree and a fresh output directory.
Compare the four resulting SHA-256 manifests between runs. Each includes the
unmodified JSON bytes, every NumPy archive member (including dtype and shape),
the archives themselves and the rendered PNGs. The clock is fixed in each run.
Pass --planet to generate the source globe and audit its published files too.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from zipfile import ZipFile


def manifest(directory, *, published_only=False):
    hashes = {}
    for path in sorted(directory.rglob("*")):
        # Globe renderer caches include source-code fingerprints by design.
        if published_only and any(part.startswith(".") for part in path.relative_to(directory).parts):
            continue
        if path.suffix == ".npz":
            with ZipFile(path) as archive:
                for member in archive.namelist():
                    hashes[f"{path}/{member}"] = hashlib.sha256(archive.read(member)).hexdigest()
        if (path.suffix in (".npz", ".npy", ".png")
                or path.suffix == ".json" and ("config" in path.stem or "summary" in path.stem
                                               or path.stem == "flat_world")):
            hashes[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return json.dumps(hashes, indent=2, sort_keys=True) + "\n"


def save_manifest(directory, name, *, published_only=False):
    result = manifest(directory, published_only=published_only)
    Path(f"{name}.hashes").write_text(result)
    print(name, len(json.loads(result)), hashlib.sha256(result.encode()).hexdigest(), flush=True)


def build_planet(source):
    from types import SimpleNamespace
    from generate import build_world
    from world import progress
    from world.config import PlanetConfig

    clock = SimpleNamespace(time=lambda: 1796702400.0, monotonic=lambda: 100.0)
    with (patch("time.time", clock.time), patch("time.perf_counter", clock.monotonic),
          patch.object(progress, "time", clock)):
        build_world(PlanetConfig(seed=761, width=180, height=90, out_dir=str(source)))
    save_manifest(source, "planet", published_only=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--planet", action="store_true", help="build and hash a real source globe")
    parser.add_argument("--max-width", type=int, default=0,
                        help="cap a ring build's grid width (a proof may run at 240 or less)")
    args = parser.parse_args()
    sys.path.insert(0, str(args.tree.resolve(strict=True)))
    args.output.mkdir(parents=True, exist_ok=False)
    os.chdir(args.output)
    os.environ["CARTOVOX_DATA_DIR"] = str(Path("data").resolve())

    from dataclasses import replace
    import numpy as np
    from studio_routes.flat_worlds import generate_body
    from world import flat_world
    from world.composition import compose
    from world.config import load_saved_config
    from world.generation_quality import enforce_studio_quality

    source = Path("data/worlds/Source")
    source.mkdir(parents=True)
    if args.planet:
        build_planet(source)
    else:
        rows, cols = np.indices((90, 180))
        elevation = 450 * np.sin(rows / 20 + cols / 12) + 80 * np.cos(cols / 8)
        np.savez_compressed(source / "world_data.npz", elevation=elevation, land=elevation > 0,
                            biome_id=np.where(elevation > 0, 12, 0))
        (source / "world_config.json").write_text('{"world_shape":"globe"}')
    for name, settings in (
            ("default", {}),
            ("derived", {"ring_globe": "Source", "ring_inclination_deg": 48, "ring_globe_phase_deg": 37})):
        request = generate_body(dict(kind="ringworld", settings=settings, seed=761, detail="sketch"))
        cfg = compose(None, None, request["overrides"], preset=request["preset"])["config"]
        cfg, _ = enforce_studio_quality(replace(cfg, seed=request["seed"], out_dir=name), tier=request["tier"])
        if args.max_width and cfg.width > args.max_width:
            cfg = replace(cfg, width=args.max_width,
                          height=max(60, round(cfg.height * args.max_width / cfg.width)))
        for stage in ("build", "rebuild"):
            if stage == "rebuild":
                cfg, _ = load_saved_config(json.loads((Path(name) / "world_config.json").read_text()))
                if name == "derived":
                    (source / "world_data.npz").unlink()
            with patch("time.time", return_value=1796702400.0):
                flat_world.build(cfg)
            save_manifest(Path(name), f"{name}-{stage}")


if __name__ == "__main__":
    main()
