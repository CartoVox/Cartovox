"""The piecewise JSON writer writes, byte for byte, what ``json.dump`` wrote."""
import io
import json
import random

import numpy as np
import pytest

from world.manifest import atomic_write_json, dump_json, json_safe, write_json


def _dumped(data, compact):
    buffer = io.StringIO()
    if compact:
        json.dump(json_safe(data), buffer, separators=(",", ":"), ensure_ascii=False,
                  default=str, allow_nan=False)
    else:
        json.dump(json_safe(data), buffer, indent=2, ensure_ascii=False, default=str, allow_nan=False)
    return buffer.getvalue()


def _written(data, compact):
    buffer = io.StringIO()
    write_json(buffer, data, compact=compact)
    return buffer.getvalue()


def _document(rng, depth):
    leaves = (lambda: rng.random(), lambda: rng.randint(-5, 10 ** 6), lambda: "näme\n\"q\"\t",
              lambda: None, lambda: True, lambda: float("nan"), lambda: float("-inf"),
              lambda: np.float64(rng.random()), lambda: np.float32(0.5), lambda: (1, 2), lambda: [],
              lambda: {}, lambda: {1: "a", 2.5: "b", None: "c"}, lambda: np.float64("nan"))
    if depth == 0 or rng.random() < 0.25:
        return rng.choice(leaves)()
    if rng.random() < 0.5:
        return {f"k{i}é": _document(rng, depth - 1) for i in range(rng.randint(0, 5))}
    return rng.choice((list, tuple))(_document(rng, depth - 1) for _ in range(rng.randint(0, 5)))


@pytest.mark.parametrize("compact", [False, True])
def test_written_text_is_what_json_dump_wrote(compact):
    rng = random.Random(7)
    for _ in range(800):
        data = _document(rng, rng.randint(0, 6))
        assert _written(data, compact) == _dumped(data, compact)


def test_a_non_finite_number_is_written_as_null(tmp_path):
    path = tmp_path / "doc.json"
    atomic_write_json(str(path), {"rows": [{"a": float("nan"), "b": [1.5, float("inf")]}]})
    assert json.loads(path.read_text()) == {"rows": [{"a": None, "b": [1.5, None]}]}


@pytest.mark.parametrize("options", [dict(), dict(separators=(",", ":")), dict(indent=4, sort_keys=True),
                                     dict(indent="\t", ensure_ascii=False), dict(indent=2, default=str)])
def test_dump_json_writes_what_json_dump_writes(options):
    rng = random.Random(11)
    for _ in range(300):
        data = json_safe(_document(rng, rng.randint(0, 5)))
        expected, written = io.StringIO(), io.StringIO()
        try:
            json.dump(data, expected, **options)
        except TypeError:
            continue
        dump_json(written, data, **options)
        assert written.getvalue() == expected.getvalue()


@pytest.mark.parametrize("compact", [False, True])
def test_long_lists_of_rows_deep_in_a_document_are_written_alike(compact):
    rows = [{"id": i, "path": [[i, 0.5], [i + 1, 1.5]], "tags": {"a": [1, 2]}} for i in range(40)]
    data = {"lore": {"markets": rows, "realms": [{"towns": rows[:33], "n": 1}]}, "x": [rows]}
    assert _written(data, compact) == _dumped(data, compact)
