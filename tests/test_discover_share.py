"""Discover offers local, consented, rebuildable submissions."""
import io
import json
from pathlib import Path
import zipfile

from PIL import Image
import pytest

from tools.add_discover_submission import import_file
from world import discover_share as share

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
CATALOGUE = json.loads((WEB / "assets/discover/catalogue.json").read_text())


def record(kind):
    if kind == "world":
        recipe = {k: v for k, v in CATALOGUE["worlds"][0]["recipe"].items() if k in share.WORLD_KEYS}
    else:
        row = next(r for r in CATALOGUE["entries"] if r["kind"] == kind)
        recipe = dict(row["recipe"])
        recipe.pop("name", None)
        if kind in {"scene", "tabletop"}:
            recipe["appearance"] = json.loads((WEB / recipe.pop("scene")).read_text())
    return {"format": "cvxshare", "version": 1, "kind": kind, "title": "The Salt Road",
            "credit": "Rook", "pitch": "A road across the salt.", "special": "An old ferry.", "consent": True,
            "recipe": recipe}


def pictures():
    image = Image.new("RGB", (24, 16), "purple")
    out = io.BytesIO()
    image.save(out, "WEBP", exif=b"private annotation")
    return {k: out.getvalue() for k in share.PICTURES}


@pytest.mark.parametrize("kind", sorted(share.KINDS))
def test_round_trip_each_kind_carries_only_its_recipe_credit_and_four_clean_pictures(kind):
    src = record(kind)
    bundle = share.pack(src, pictures())
    manifest, images = share.unpack(bundle)
    assert manifest == share.clean_manifest(src)
    assert manifest["credit"] == "Rook"
    assert set(images) == set(share.PICTURES)
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        assert set(archive.namelist()) == share.MEMBERS
        for kind in share.PICTURES:
            assert b"private annotation" not in archive.read(kind + ".webp")


@pytest.mark.parametrize("changes", [{"consent": False}, {"kind": "unknown"}, {"credit": "/Users/example/private"}])
def test_requires_consent_known_kind_and_portable_text(changes):
    with pytest.raises(ValueError):
        share.pack({**record("city"), **changes}, pictures())


@pytest.mark.parametrize("name", ["../map.webp", "extra.exe", "/card.webp", "nested/plate.webp"])
def test_only_the_five_named_members_are_read(name):
    data = io.BytesIO(share.pack(record("city"), pictures()))
    with zipfile.ZipFile(data, "a") as archive:
        archive.writestr(name, b"unlisted")
    with pytest.raises(ValueError):
        share.unpack(data.getvalue())


def test_rejects_oversize_picture_before_decoding():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("submission.json", json.dumps(record("city")))
        for key, raw in pictures().items():
            archive.writestr(key + ".webp", raw if key != "map" else bytes(share.MAX_PICTURE + 1))
    with pytest.raises(ValueError):
        share.unpack(data.getvalue())


def test_owner_rebuilds_a_dungeon_and_credits_it_once(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "library"))
    folder = tmp_path / "catalogue"
    folder.mkdir()
    (folder / "catalogue.json").write_text(json.dumps(CATALOGUE))
    file = tmp_path / "offer.cvxshare"
    file.write_bytes(share.pack(record("dungeon"), pictures()))
    identifier = import_file(file, folder=folder, port=8557)
    row = json.loads((folder / "catalogue.json").read_text())["entries"][-1]
    assert row["credit"] == "Rook" and row["id"] == identifier
    assert row["recipe"]["kind"] == next(r for r in CATALOGUE["entries"] if r["kind"] == "dungeon")["recipe"]["kind"]
    rebuilt = (folder / identifier / "map.webp").read_bytes()
    assert Image.open(io.BytesIO(rebuilt)).size != (24, 16)
    with pytest.raises(ValueError, match="already in Discover"):
        import_file(file, folder=folder)


def test_city_keeps_the_saved_districts_and_terrain(tmp_path):
    from city_node import run
    from tools.add_discover_submission import curatable
    saved = run("""
const generated=await city.generateCity(inputFor(3000));
out(await doc.packForSave(generated));
""")
    saved["document"]["frame"]["site"] = None
    saved["document"]["recipe"].pop("worldContext", None)
    offer = {**record("city"), "recipe": {"snapshot": saved}}
    manifest, _ = share.unpack(share.pack(offer, pictures()))
    row = curatable(manifest, "my-city", tmp_path)
    rebuilt = json.loads((tmp_path / "my-city/city.json").read_bytes())
    assert rebuilt["document"]["id"] == "shared-city"
    assert rebuilt["document"]["plan"] == saved["document"]["plan"]
    assert rebuilt["names"] == saved["names"]
    assert row["recipe"]["city"].endswith("/my-city/city.json")
