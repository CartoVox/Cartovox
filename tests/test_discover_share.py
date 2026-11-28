"""Discover offers local, consented, rebuildable submissions."""
import io
import json
from pathlib import Path
import zipfile

from PIL import Image
import pytest

from tools.add_discover_submission import import_file
from world import discover_share as share, style_packs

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
        if kind == "style":
            recipe = style_packs.preset("woodcut")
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


def test_owner_rebuilds_a_style_and_credits_it_once(tmp_path):
    folder = tmp_path / "catalogue"
    folder.mkdir()
    (folder / "catalogue.json").write_text(json.dumps(CATALOGUE))
    file = tmp_path / "offer.cvxshare"
    file.write_bytes(share.pack(record("style"), pictures()))
    identifier = import_file(file, folder=folder, port=8557)
    row = json.loads((folder / "catalogue.json").read_text())["entries"][-1]
    assert row["credit"] == "Rook" and row["id"] == identifier
    assert row["recipe"]["manifest"]["map_look"]["map_style"] == "woodcut"
    rebuilt = (folder / identifier / "map.webp").read_bytes()
    assert Image.open(io.BytesIO(rebuilt)).size != (24, 16)
    with pytest.raises(ValueError, match="already in Discover"):
        import_file(file, folder=folder)


def test_city_keeps_the_saved_districts_and_terrain(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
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
    from urllib.parse import urlsplit, parse_qs
    from world.city_document import blank_root
    response = open_share(share.pack(offer, pictures()), "open", tmp_path)
    assert response.status == 200
    city_id = parse_qs(urlsplit(response.body["url"]).query)["city"][0]
    local = json.loads((blank_root() / city_id / "city.json").read_text())
    assert local["id"] == city_id and city_id != rebuilt["document"]["id"]
    assert local["plan"]["districts"] == rebuilt["document"]["plan"]["districts"]


def open_share(bundle, action, root, **fields):
    from studio_routes.discover import post_open_shared
    return post_open_shared({"action": action, "file": share.encoded(bundle), **fields},
                            {"worlds_root": lambda: root})


@pytest.mark.parametrize("kind", sorted(share.KINDS))
def test_local_preview_reads_only_the_consent_and_preview_fields(kind, tmp_path):
    bundle = share.pack(record(kind), pictures())
    response = open_share(bundle, "preview", tmp_path)
    assert response.status == 200 and response.body["credit"] == "Rook"
    assert set(response.body) == {"title", "kind", "pitch", "special", "credit", "pictures"}
    assert set(response.body["pictures"]) == set(share.PICTURES)
    assert not list(tmp_path.iterdir())


def test_open_revalidates_the_selected_file(tmp_path):
    bundle = share.pack(record("style"), pictures())
    assert open_share(bundle, "preview", tmp_path).status == 200
    assert open_share(b"not a submission", "open", tmp_path).status == 400
    assert open_share(bundle, "unknown", tmp_path).status == 400


@pytest.mark.parametrize(("kind", "module", "route"), [
    ("world", "jobs", "post_generate"), ("flat", "flat_worlds", "post_flat_world_build"),
    ("region", "jobs", "post_region_world_host"), ("disc", "jobs", "post_region_world_host"),
])
def test_shared_world_uses_the_normal_build_route(kind, module, route, tmp_path, monkeypatch):
    from studio_routes.parsers import JsonResponse
    calls = []
    def build(body, _context):
        calls.append(body)
        return JsonResponse({"world_id": "new"})
    monkeypatch.setattr("studio_routes." + module + "." + route, build)
    source = record(kind)
    response = open_share(share.pack(source, pictures()), "open", tmp_path)
    assert response.status == 200 and response.body["world_id"] == "new"
    assert calls[0]["name"] == source["title"] and "discover_entry" not in calls[0]
    if kind in {"disc", "region"}:
        assert response.body["region_recipe"]["seed"] == source["recipe"]["seed"]


@pytest.mark.parametrize("kind", ["city", "style", "ship", "dungeon", "scene", "tabletop"])
def test_open_shared_creates_an_editable_local_copy(kind, tmp_path, monkeypatch):
    import base64
    from urllib.parse import urlsplit, parse_qs
    from world import campaign, scene_projects
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    world = tmp_path / "worlds" / "test"
    world.mkdir(parents=True)
    (world / "world_summary.json").write_text(json.dumps({"planet": {"name": "Local"}}))
    (world / "world.json").write_text(json.dumps({"id": world.name, "name": "Local",
        "active_revision": "r1", "created_at": 12, "project_status": "completed"}))
    source = record(kind)
    response = open_share(share.pack(source, pictures()), "open", world.parent,
                          world_id=world.name if kind == "tabletop" else "")
    assert response.status in {200, 201}, response.body
    if kind == "style":
        manifest, _, _ = style_packs.read_pack(base64.b64decode(response.body["style_file"]))
        assert manifest["map_look"]["map_style"] == "woodcut"
        return
    url = urlsplit(response.body["url"])
    query = parse_qs(url.query)
    if kind == "city":
        assert url.path == "/city-builder.html" and query["shared_city"] == [source["title"]]
        assert query["seed"] == [str(source["recipe"]["seed"])]
        return
    folder = scene_projects.resolve(query["scene"][0])
    assert folder.is_dir()
    if kind == "tabletop":
        saved = campaign.load_campaigns(str(world))
        assert url.path == "/tabletop.html" and saved["active_id"] == query["campaign"][0]
        assert saved["campaigns"][-1]["name"] == source["title"]
    else:
        assert url.path == "/scene-studio.html"
