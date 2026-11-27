"""Campaign reads take the summary's names from a cache that follows the file."""

import json
from unittest.mock import patch

from world import campaign


def _write(path, realm):
    path.write_text(json.dumps({"names": {"realms": {"C1": realm}}, "cradles": [{"lat": 1}],
                                "big": ["unrelated"] * 10}))


def test_summary_names_parse_once_per_version_of_the_file(tmp_path):
    summary = tmp_path / "world_summary.json"
    _write(summary, "Aldmark")
    with patch.object(campaign, "read_shared_json", wraps=campaign.read_shared_json) as read:
        first = campaign.summary_names(str(tmp_path))
        second = campaign.summary_names(str(tmp_path))
    assert read.call_count == 1
    assert first == second == {"names": {"realms": {"C1": "Aldmark"}}, "cradles": [{"lat": 1}]}

    # A lore save replaces the file: the next read sees the new name.
    replacement = tmp_path / "next.json"
    _write(replacement, "Brennholt")
    replacement.replace(summary)
    assert campaign.summary_names(str(tmp_path))["names"]["realms"]["C1"] == "Brennholt"
    assert [row["name"] for row in campaign.world_realms(str(tmp_path))] == ["Brennholt"]


def test_summary_names_of_a_world_without_a_summary(tmp_path):
    assert campaign.summary_names(str(tmp_path)) == {"names": {}, "cradles": []}
