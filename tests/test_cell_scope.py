"""Many dossiers from one reading of a world give exactly what one reading each gives."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from world import cell_data
from world.cell_inspector import inspect_world_cell
from world.cell_scope import cell_scope
from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, bulk_world
from tests.test_cell_data_cache import write
from tests.test_gazetteer import build_world


def test_a_pinned_archive_reads_the_same_values_and_decodes_each_field_once(tmp_path):
    path = tmp_path / "world_data.npz"
    fields = write(path, 11)
    real = np.lib.npyio.NpzFile.__getitem__
    decoded = []

    def counting(self, name):
        decoded.append(name)
        return real(self, name)

    with patch.object(np.lib.npyio.NpzFile, "__getitem__", counting):
        with cell_data.pinned_cell_data(path) as data:
            for name, array in fields.items():
                for row, col in [(0, 0), (31, 31), (36, 64), (5, 50)]:
                    assert data[name][row, col].tobytes() == array[row, col].tobytes()
    assert sorted(decoded) == sorted(fields)
    with cell_data.pinned_cell_data(path) as data:
        with pytest.raises(ValueError):
            data["elevation"][0, 0] = 1.0


def test_a_world_rewritten_during_the_scope_is_refused(tmp_path):
    path = tmp_path / "world_data.npz"
    write(path, 2)
    with pytest.raises(cell_data.WorldChangedError):
        with cell_data.pinned_cell_data(path) as data:
            data["elevation"][1, 1]
            write(path, 3)


def test_every_cell_and_dossier_matches_its_own_reading(tmp_path):
    world = build_world(tmp_path)
    with cell_scope(str(world)) as scope:
        for lat, lon in [(0.0, 0.0), (20.0, -40.0), (-30.0, 100.0), (60.0, 170.0)]:
            assert (inspect_world_cell(str(world), lat, lon, scope=scope)
                    == inspect_world_cell(str(world), lat, lon))
    entries = build_gazetteer_index(str(world))["entries"]
    assert entries
    with bulk_world(str(world)) as shared:
        for entry in entries:
            assert (build_gazetteer_entry(str(world), entry["id"], world=shared)
                    == build_gazetteer_entry(str(world), entry["id"])), entry["id"]


def test_the_player_vault_reads_its_world_once():
    source = (Path(__file__).resolve().parents[1] / "world" / "player_vault.py").read_text(
        encoding="utf-8")
    assert "bulk_world(world_dir) as world" in source
    assert "build_gazetteer_entry(world_dir, entry[\"id\"], world=world)" in source
