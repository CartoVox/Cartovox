"""Compare the same unused-feature ring builds across two independent source trees.

Run with PYTHONHASHSEED=0 and pass a source tree and a fresh output directory.
Compare the four resulting SHA-256 manifests between runs. Each includes the
unmodified JSON bytes, every NumPy archive member (including dtype and shape),
the archives themselves and the rendered PNGs. Only the wall clock is frozen.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from zipfile import ZipFile


def manifest(directory):
    hashes = {}
    for path in sorted(directory.rglob("*")):
        if path.suffix == ".npz":
            with ZipFile(path) as archive:
                for member in archive.namelist():
                    hashes[f"{path}/{member}"] = hashlib.sha256(archive.read(member)).hexdigest()
        if (path.suffix in (".npz", ".npy", ".png")
                or path.suffix == ".json" and ("config" in path.stem or "summary" in path.stem
                                               or path.stem == "flat_world")):
            hashes[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return json.dumps(hashes, indent=2, sort_keys=True) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("output", type=Path)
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
        for stage in ("build", "rebuild"):
            if stage == "rebuild":
                cfg, _ = load_saved_config(json.loads((Path(name) / "world_config.json").read_text()))
                if name == "derived":
                    (source / "world_data.npz").unlink()
            with patch("time.time", return_value=1796702400.0):
                flat_world.build(cfg)
            result = manifest(Path(name))
            Path(f"{name}-{stage}.hashes").write_text(result)
            print(name, stage, len(json.loads(result)), hashlib.sha256(result.encode()).hexdigest(), flush=True)


if __name__ == "__main__":
    main()
