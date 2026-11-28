#!/usr/bin/env python3
"""Review a local .cvxshare and rebuild its recipe before adding it to Discover."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from world.discover_catalogue import MAX_CATALOGUE_BYTES, PREVIEW_KINDS, validate  # noqa: E402
from world.discover_share import MAX_FILE, unpack  # noqa: E402

FOLDER = ROOT / "web/assets/discover"


def curatable(manifest, identifier, stage):
    kind = manifest["kind"]
    entry = dict(id=identifier, name=manifest["title"], pitch=manifest["pitch"], special=manifest["special"],
                 credit=manifest["credit"], recipe=manifest["recipe"])
    path = stage / identifier
    path.mkdir()
    if kind in {"world", "region", "disc", "flat"}:
        entry["previews"] = {k: f"{identifier}/{k}.webp" for k in PREVIEW_KINDS}
    if kind == "world":
        # The curator can refine the rarity and tags after reviewing the rebuilt world.
        return dict(entry, rarity="common", tags=["continents", "climate"])
    entry.update(kind=kind, picture=f"assets/discover/{identifier}/map.webp")
    if kind in {"scene", "tabletop"}:
        raw = entry["recipe"]
        (path / "scene.json").write_text(json.dumps(raw["appearance"], ensure_ascii=False) + "\n")
        entry["recipe"] = {"scene": f"assets/discover/{identifier}/scene.json"}
        if kind == "tabletop":
            entry["recipe"]["setup"] = raw["setup"]
    elif kind == "city" and "snapshot" in entry["recipe"]:
        saved = entry["recipe"]["snapshot"]
        (path / "city.json").write_text(json.dumps(saved, ensure_ascii=False, separators=(",", ":")) + "\n")
        entry["recipe"] = {"city": f"assets/discover/{identifier}/city.json", "seed": saved["document"]["seed"]}
    elif kind == "style":
        style = entry["recipe"]
        entry["recipe"] = {"manifest": style}
    return entry


def import_file(path, *, check=False, port=8557, folder=FOLDER):
    with path.open("rb") as source:
        data = source.read(MAX_FILE + 1)
    manifest, _ = unpack(data)
    print(f'{manifest["kind"]} · {manifest["title"]} · {manifest["credit"] or "uncredited"}', flush=True)
    print(manifest["pitch"], manifest["special"], sep="\n")
    if check:
        return None
    slug = re.sub("[^a-z0-9]+", "-", manifest["title"].lower()).strip("-")[:32] or "submission"
    fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:10]
    identifier = f"{slug}-{fingerprint}"
    path = folder / "catalogue.json"
    original = path.read_bytes()
    catalogue = json.loads(original)
    if any(row["id"] == identifier for row in catalogue["worlds"] + catalogue.get("entries", [])):
        raise ValueError("This submission is already in Discover")
    # Build away from the catalogue. Ignore every picture supplied by the author.
    with tempfile.TemporaryDirectory(prefix="cvx-submission-") as temporary:
        root = Path(temporary)
        stage = root / "web/assets/discover"
        stage.mkdir(parents=True)
        entry = curatable(manifest, identifier, stage)
        group = "worlds" if manifest["kind"] == "world" else "entries"
        catalogue.setdefault(group, []).append(entry)
        (stage / "catalogue.json").write_text(json.dumps(catalogue, ensure_ascii=False))
        subprocess.run([sys.executable, str(ROOT / "tools/build_discover_catalogue.py"), "--only", identifier,
                        "--catalogue-dir", str(stage), "--sandbox", str(root / "library"), "--port", str(port)],
                       check=True, env={**os.environ, "CARTOVOX_DATA_DIR": str(root / "library")})
        rebuilt = json.loads((stage / "catalogue.json").read_text())
        row = next(r for r in rebuilt[group] if r["id"] == identifier)
        row["name"] = manifest["title"]
        errors = validate(rebuilt)
        if errors:
            raise ValueError(errors[0])
        rendered = stage / identifier
        if not (rendered / "map.webp").is_file():
            raise ValueError("The submitted recipe did not produce a picture")
        encoded = (json.dumps(rebuilt, ensure_ascii=False, indent=1) + "\n").encode()
        size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and p != path)
        size += len(encoded) + sum(p.stat().st_size for p in rendered.iterdir() if p.is_file())
        if size > MAX_CATALOGUE_BYTES:
            raise ValueError("The rebuilt entry exceeds the catalogue budget")
        # Serialize the short publish step. A curator may review another entry while this one builds.
        from world.document_lock import document_lock
        with document_lock(str(folder)):
            if path.read_bytes() != original or (folder / identifier).exists():
                raise ValueError("The catalogue changed during this build. Run the import again.")
            with tempfile.TemporaryDirectory(dir=folder, prefix=".curating-") as new:
                staged = Path(new)
                shutil.copytree(rendered, staged / identifier)
                (staged / "catalogue.json").write_bytes(encoded)
                (staged / identifier).rename(folder / identifier)
                try:
                    os.replace(staged / "catalogue.json", path)
                except OSError:
                    shutil.rmtree(folder / identifier)
                    raise
    print("Added", identifier)
    return identifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--check", action="store_true", help="validate and print the submission without adding it")
    parser.add_argument("--port", type=int, default=8557)
    args = parser.parse_args()
    try:
        import_file(args.file, check=args.check, port=args.port)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
