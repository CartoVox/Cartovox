"""Inside shared_reads a large saved JSON file is parsed once, and only while unchanged.

A world's summary is parsed once between requests too (world/manifest.py
shared_document), frozen so that no reader can change it for the others.
"""
import json
import os
import threading

from world import manifest
from world.map_catalog import build_map_catalog


def _write(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_a_large_file_is_parsed_once_inside_the_scope(tmp_path, monkeypatch):
    big = tmp_path / "world_lore.json"
    small = tmp_path / "world_config.json"
    _write(big, {"names": {"cities": {f"t{i}": "x" * 40 for i in range(4000)}}})
    _write(small, {"seed": 1})
    assert big.stat().st_size >= manifest.SHARED_READ_MIN_BYTES > small.stat().st_size
    parsed = []
    original = json.loads
    monkeypatch.setattr(manifest.json, "loads", lambda text: parsed.append(len(text)) or original(text))
    with manifest.shared_reads():
        first = manifest.load_json(big)
        assert manifest.read_json(str(big)) is first
        manifest.load_json(small)
        manifest.load_json(small)
        with manifest.shared_reads():  # nested: the same scope
            assert manifest.load_json(big) is first
    assert len(parsed) == 3
    # Outside, every read parses afresh.
    assert manifest.load_json(big) is not first


def test_a_file_written_inside_the_scope_is_read_again(tmp_path):
    big = tmp_path / "world_summary.json"
    _write(big, {"value": 1, "pad": "x" * 70000})
    with manifest.shared_reads():
        assert manifest.load_json(big)["value"] == 1
        _write(big, {"value": 2, "pad": "y" * 70001})
        assert manifest.load_json(big)["value"] == 2
        os.remove(big)
        assert manifest.read_json(str(big), "gone") == "gone"


def test_the_scope_is_one_threads(tmp_path):
    big = tmp_path / "world_lore.json"
    _write(big, {"pad": "x" * 70000})
    seen = {}
    with manifest.shared_reads():
        first = manifest.load_json(big)

        def other():
            seen["object"] = manifest.load_json(big)
        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
    assert seen["object"] == first and seen["object"] is not first


def test_the_map_catalogue_is_the_same_read_shared(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    from PIL import Image
    for name in ("01_relief.png", "02_biomes.png", "13_seasonal_temperature.png"):
        Image.new("RGB", (8, 4), (30, 60, 90)).save(world / name)
    _write(world / "world_summary.json", {"names": {"cities": {f"t{i}": f"Town {i}" for i in range(3000)},
                                                    "realms": {"C1": "Arvel"}},
                                          "towns": [{"lat": 1.0, "lon": 2.0}] * 50})
    plain = json.dumps(build_map_catalog("world_test", str(world)), sort_keys=True, default=str)
    with manifest.shared_reads():
        shared = json.dumps(build_map_catalog("world_test", str(world)), sort_keys=True, default=str)
    assert plain == shared


def test_a_summary_is_parsed_once_between_scopes_and_threads_and_frozen(tmp_path):
    big = tmp_path / "world_summary.json"
    _write(big, {"names": {"cities": {"C1": "Bellcast"}}, "towns": [{"lat": 1.0}],
                 "pad": "x" * 70000})
    with manifest.shared_reads():
        first = manifest.load_json(big)
    seen = {}

    def other():
        with manifest.shared_reads():
            seen["object"] = manifest.load_json(big)
    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert seen["object"] is first
    assert manifest.read_shared_json(str(big)) is first
    # Still a dict and a list to every reader, and the same JSON.
    assert isinstance(first, dict) and isinstance(first["towns"], list)
    assert json.loads(json.dumps(first)) == json.loads(big.read_text(encoding="utf-8"))
    # No reader can change it for the others.
    for change in (lambda: first.__setitem__("names", {}),
                   lambda: first["names"]["cities"].update(C2="Ashford"),
                   lambda: first["towns"].append({}),
                   lambda: first["towns"][0].pop("lat"),
                   lambda: first.setdefault("missing", {})):
        try:
            change()
        except TypeError:
            continue
        raise AssertionError("a shared summary was changed in place")
    assert first.setdefault("names") is first["names"]
    # Copies are the reader's own to change.
    import copy
    own = copy.deepcopy(first)
    own["names"]["cities"]["C2"] = "Ashford"
    shallow = dict(first)
    shallow["names"] = {}
    assert first["names"]["cities"] == {"C1": "Bellcast"}
    # A save is read afresh.
    _write(big, {"names": {}, "pad": "y" * 70001})
    assert manifest.read_shared_json(str(big)) == {"names": {}, "pad": "y" * 70001}
    # Outside a scope, an ordinary read is the reader's own.
    assert type(manifest.read_json(str(big))) is dict


def test_the_lore_is_shared_frozen_with_the_readers_that_ask_only(tmp_path):
    """The lore is held between requests for read_shared_json, but a plain
    read inside a scope still gets a copy of its own to change."""
    lore = tmp_path / "world_lore.json"
    _write(lore, {"realms": [{"id": "realm_1", "name": "Aldmark"}], "pad": "x" * 70000})
    first = manifest.read_shared_json(str(lore))
    assert manifest.read_shared_json(str(lore)) is first
    try:
        first["realms"][0]["name"] = "Changed"
    except TypeError:
        pass
    else:
        raise AssertionError("the shared lore was changed in place")
    with manifest.shared_reads():
        scoped = manifest.load_json(lore)
    assert scoped is not first and type(scoped) is dict
    scoped["realms"][0]["name"] = "Brennholt"
    assert first["realms"][0]["name"] == "Aldmark"


def test_a_named_scope_shares_only_its_files_and_hands_them_back_frozen(tmp_path):
    graph = tmp_path / "hydrology_graph.json"
    lore = tmp_path / "world_lore.json"
    _write(graph, {"river_reaches": [{"id": i, "cells": [i, i + 1]} for i in range(4000)]})
    _write(lore, {"pad": "x" * 70000})
    with manifest.shared_reads(("hydrology_graph.json",), frozen=True):
        first = manifest.load_json(graph)
        assert manifest.load_json(graph) is first
        assert isinstance(first["river_reaches"], manifest.FrozenList)
        try:
            first["river_reaches"][0]["id"] = 5
        except TypeError:
            pass
        else:
            raise AssertionError("a shared document took a change")
        # Not named: every reader parses its own, and may change it.
        assert manifest.load_json(lore) is not manifest.load_json(lore)
    assert manifest.load_json(graph) is not first


def test_the_saved_world_checks_read_their_documents_shared_and_read_only(tmp_path, monkeypatch):
    from world import scientific_validation
    seen = []
    monkeypatch.setattr(scientific_validation, "_validate_saved_world", lambda root: seen.append(
        (manifest._shared.names, manifest._shared.frozen)))
    scientific_validation.validate_saved_world(tmp_path)
    assert seen == [(frozenset(scientific_validation.SHARED_CHECK_DOCUMENTS), True)]


def test_an_archive_is_opened_once_inside_the_scope(tmp_path, monkeypatch):
    import numpy as np
    path = tmp_path / "world_data.npz"
    np.savez(path, land=np.ones((4, 8), bool), elevation=np.arange(32.0).reshape(4, 8))
    opened = []
    real = np.load
    monkeypatch.setattr(np, "load", lambda *a, **k: opened.append(a[0]) or real(*a, **k))
    with manifest.saved_archive(path) as data:
        assert data["elevation"][1, 1] == 9.0
    with manifest.shared_reads():
        with manifest.saved_archive(path) as first:
            assert set(first.files) == {"land", "elevation"}
        with manifest.saved_archive(path) as again:
            assert again is first and again["land"].all()
        held = first
    assert len(opened) == 2
    # Closed with the scope.
    assert held.zip is None or held.fid is None


def test_open_map_can_read_old_archive_while_rebuild_publishes_the_new_one(tmp_path):
    import numpy as np
    path = tmp_path / "world_data.npz"
    np.savez(path, realm=np.array([1]))
    with manifest.shared_reads():
        with manifest.saved_archive(path) as old:
            manifest.atomic_savez_compressed(str(path), realm=np.array([2]))
            assert old["realm"].tolist() == [1]
            with manifest.saved_archive(path) as new:
                assert new["realm"].tolist() == [2]


def test_rebuild_swap_waits_for_the_http_reader_and_preserves_a_refused_save(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event
    import numpy as np
    import pytest
    from world import folder_access

    path = tmp_path / "world_data.npz"
    np.savez(path, realm=[1])
    original = path.read_bytes()
    reached_swap = Event()
    real_moving = folder_access.moving

    @contextmanager
    def observed_move(directory):
        reached_swap.set()
        with real_moving(directory):
            yield

    def simulate_refusal(*_):
        raise PermissionError("Access is denied")

    monkeypatch.setattr(manifest, "WINDOWS", True)
    monkeypatch.setattr(folder_access, "moving", observed_move)
    with ThreadPoolExecutor(1) as pool:
        with folder_access.reading(str(tmp_path)):
            future = pool.submit(manifest.atomic_savez_compressed, str(path), wait_for_readers=True, realm=[2])
            assert reached_swap.wait(5)
            assert path.read_bytes() == original
        future.result(timeout=5)
    with manifest.saved_archive(path) as archive:
        assert archive["realm"].tolist() == [2]

    published = path.read_bytes()
    monkeypatch.setattr(manifest, "replace_file", simulate_refusal)
    with pytest.raises(PermissionError, match="Access is denied"):
        manifest.atomic_savez_compressed(str(path), wait_for_readers=True, realm=[3])
    assert path.read_bytes() == published
