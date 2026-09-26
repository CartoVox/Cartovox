"""Discovery snapshots — named point-in-time reveal states.

CartoVox could already record what a table has discovered, but not what
that state looked like last month. A snapshot is that memory, and restoring
one has to be exactly reversible: an author who reveals a secret early needs
to put the board back without reconstructing it by hand.

The rules that matter, and that these tests hold:

* a snapshot stores complete state, never a delta against its neighbour;
* restoring never hides work created after the snapshot was taken;
* a snapshot with no readable state is rejected rather than treated as
  "the party knows nothing", which would blank the whole world on restore.
"""

import tempfile
import unittest

from world import discovery
from world.campaign import (compare_snapshots, load_campaigns,
                            update_campaigns)


class SnapshotStateTests(unittest.TestCase):
    def test_a_snapshot_captures_every_reveal_field(self):
        campaign = {"revealed_feature_ids": ["a", "b"],
                    "visible_lore_categories": ["realms"],
                    "visible_map_views": ["relief", "tectonics"],
                    "base_map_view": "relief",
                    "player_title": "The known world",
                    "player_summary": "So far.",
                    "tracks": [{"id": "t1", "player_visible": False}],
                    "regions": [{"id": "r1", "player_visible": True}],
                    "tokens": [{"id": "k1", "player_visible": True}],
                    "quests": [{"id": "q1", "player_visible": False}],
                    "operations": [{"id": "o1", "player_visible": True}]}
        state = discovery.capture(campaign, "Session 12")["state"]
        for field in discovery.LIST_FIELDS:
            self.assertEqual(state[field], campaign[field], field)
        for field, _limit in discovery.TEXT_FIELDS:
            self.assertEqual(state[field], campaign[field], field)
        self.assertEqual(state["visibility"],
                         {"tracks": {"t1": False}, "regions": {"r1": True},
                          "tokens": {"k1": True}, "quests": {"q1": False},
                          "operations": {"o1": True}, "territory": {}})

    def test_a_snapshot_without_readable_state_is_rejected(self):
        # An empty reveal state is indistinguishable from "knows nothing",
        # which on restore would silently hide the entire world.
        for bad in ({}, {"state": None}, {"state": "gone"}, {"state": []}):
            with self.assertRaises(ValueError):
                discovery.normalise({"id": "s1", "label": "X", **bad})

    def test_a_normalised_snapshot_survives_a_round_trip(self):
        original = discovery.capture(
            {"revealed_feature_ids": ["a"], "visible_map_views": ["relief"],
             "base_map_view": "relief",
             "tracks": [{"id": "t1", "player_visible": False}]},
            "Session 1", "notes here")
        self.assertEqual(discovery.normalise(original), original)

    def test_pruning_keeps_the_newest_and_reports_the_drop(self):
        rows = [{"id": f"s{n}", "captured_at": n} for n in range(50)]
        kept, dropped = discovery.prune(rows, limit=40)
        self.assertEqual(len(kept), 40)
        self.assertEqual(dropped, 10)
        # Stored order stays insertion order — oldest first.
        self.assertEqual(kept[0]["id"], "s10")
        self.assertEqual(kept[-1]["id"], "s49")

    def test_snapshots_taken_in_the_same_second_drop_the_oldest(self):
        # Stamps are whole seconds, so two captures in quick succession tie.
        # Sorting on the stamp alone kept the earlier of two equal stamps,
        # which threw away the snapshot the author had just taken.
        rows = [{"id": f"s{n}", "captured_at": 1700000000} for n in range(50)]
        kept, dropped = discovery.prune(rows, limit=40)
        self.assertEqual(dropped, 10)
        self.assertIn("s49", [row["id"] for row in kept])
        self.assertNotIn("s0", [row["id"] for row in kept])


class CompareTests(unittest.TestCase):
    def _snapshot(self, **campaign):
        return discovery.capture({"visible_map_views": ["relief"], **campaign})

    def test_a_diff_names_what_was_learned_and_unlearned(self):
        before = self._snapshot(revealed_feature_ids=["keep", "shrine"])
        after = self._snapshot(revealed_feature_ids=["keep", "tomb"])
        changes = discovery.compare(before, after)["revealed_feature_ids"]
        self.assertEqual(changes["added"], ["tomb"])
        self.assertEqual(changes["removed"], ["shrine"])

    def test_a_diff_reports_annotations_shown_and_hidden(self):
        before = self._snapshot(tracks=[{"id": "t1", "player_visible": False},
                                        {"id": "t2", "player_visible": True}])
        after = self._snapshot(tracks=[{"id": "t1", "player_visible": True},
                                       {"id": "t2", "player_visible": False}])
        visibility = discovery.compare(before, after)["visibility"]
        self.assertEqual([row["id"] for row in visibility["shown"]], ["t1"])
        self.assertEqual([row["id"] for row in visibility["hidden"]], ["t2"])

    def test_a_diff_accepts_a_live_campaign_on_either_side(self):
        # "What has the party learned since session twelve" and "how do
        # these two sessions differ" are the same question.
        before = self._snapshot(revealed_feature_ids=["keep"])
        live = {"visible_map_views": ["relief"],
                "revealed_feature_ids": ["keep", "tomb"]}
        self.assertEqual(
            discovery.compare(before, live)["revealed_feature_ids"]["added"],
            ["tomb"])

    def test_an_unchanged_state_reports_no_changes(self):
        snapshot = self._snapshot(revealed_feature_ids=["keep"],
                                  tracks=[{"id": "t1",
                                           "player_visible": True}])
        self.assertEqual(discovery.compare(snapshot, snapshot)["total_changes"],
                         0)


class RestoreTests(unittest.TestCase):
    def test_restoring_puts_back_reveals_and_visibility(self):
        campaign = {"revealed_feature_ids": ["keep"],
                    "visible_map_views": ["relief"],
                    "base_map_view": "relief",
                    "tracks": [{"id": "t1", "player_visible": False}]}
        snapshot = discovery.capture(campaign, "Session 12")
        campaign["revealed_feature_ids"] = ["keep", "tomb"]
        campaign["tracks"][0]["player_visible"] = True

        report = discovery.restore(campaign, snapshot)
        self.assertEqual(campaign["revealed_feature_ids"], ["keep"])
        self.assertFalse(campaign["tracks"][0]["player_visible"])
        self.assertEqual(report["visibility_changed"], 1)

    def test_restoring_never_hides_work_made_after_the_snapshot(self):
        # The snapshot has no opinion about a track that did not exist when
        # it was taken; defaulting those to hidden would quietly blank new
        # work every time an author looked at an old session.
        campaign = {"visible_map_views": ["relief"], "base_map_view": "relief",
                    "revealed_feature_ids": [],
                    "tracks": [{"id": "t1", "player_visible": True}]}
        snapshot = discovery.capture(campaign)
        campaign["tracks"].append({"id": "t2", "player_visible": True})

        report = discovery.restore(campaign, snapshot)
        self.assertTrue(campaign["tracks"][1]["player_visible"])
        self.assertEqual(report["records_newer_than_snapshot"], 1)

    def test_a_restored_base_view_stays_one_the_campaign_offers(self):
        campaign = {"visible_map_views": ["relief"], "base_map_view": "relief",
                    "revealed_feature_ids": []}
        snapshot = discovery.capture(campaign)
        snapshot["state"]["base_map_view"] = "a_view_since_removed"
        discovery.restore(campaign, snapshot)
        self.assertEqual(campaign["base_map_view"], "relief")

    def test_a_deleted_annotation_does_not_break_a_restore(self):
        campaign = {"visible_map_views": ["relief"], "base_map_view": "relief",
                    "revealed_feature_ids": [],
                    "tracks": [{"id": "t1", "player_visible": False}]}
        snapshot = discovery.capture(campaign)
        campaign["tracks"] = []
        self.assertEqual(discovery.restore(campaign, snapshot)
                         ["visibility_changed"], 0)


class CampaignIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.world = self.tmp.name
        self.addCleanup(self.tmp.cleanup)
        update_campaigns(self.world, {"action": "create", "name": "Table"})
        self.cid = load_campaigns(self.world)["active_id"]

    def cmd(self, **kwargs):
        return update_campaigns(self.world,
                                {"campaign_id": self.cid, **kwargs})

    def campaign(self):
        return next(row for row in load_campaigns(self.world)["campaigns"]
                    if row["id"] == self.cid)

    def test_the_full_lifecycle_survives_saving_and_reloading(self):
        for feature in ("keep", "river", "shrine"):
            self.cmd(action="reveal_feature", feature_id=feature)
        self.cmd(action="save_track",
                 track={"id": "t1", "title": "Secret path",
                        "coordinates": [[2, 2], [3, 3]],
                        "player_visible": False})
        captured = self.cmd(action="capture_snapshot",
                            label="Session 12")["snapshot_report"]
        self.assertEqual(captured["revealed_features"], 3)
        self.assertEqual(captured["hidden_annotations"], 1)

        self.cmd(action="reveal_feature", feature_id="tomb")
        self.cmd(action="reveal_feature", feature_id="shrine", revealed=False)
        self.cmd(action="save_track",
                 track={"id": "t1", "title": "Secret path",
                        "coordinates": [[2, 2], [3, 3]],
                        "player_visible": True})

        diff = compare_snapshots(self.world, self.cid, captured["id"])
        changes = diff["changes"]
        self.assertEqual(changes["revealed_feature_ids"]["added"], ["tomb"])
        self.assertEqual(changes["revealed_feature_ids"]["removed"],
                         ["shrine"])
        self.assertEqual([row["id"] for row in changes["visibility"]["shown"]],
                         ["t1"])

        report = self.cmd(action="restore_snapshot",
                          snapshot_id=captured["id"])["snapshot_report"]
        self.assertEqual(report["visibility_changed"], 1)
        restored = self.campaign()
        self.assertEqual(sorted(restored["revealed_feature_ids"]),
                         ["keep", "river", "shrine"])
        self.assertFalse(restored["tracks"][0]["player_visible"])

    def test_snapshots_can_be_renamed_and_deleted(self):
        first = self.cmd(action="capture_snapshot",
                         label="One")["snapshot_report"]["id"]
        self.cmd(action="rename_snapshot", snapshot_id=first,
                 label="Session 12", notes="the fall of the keep")
        snapshot = self.campaign()["snapshots"][0]
        self.assertEqual(snapshot["label"], "Session 12")
        self.assertEqual(snapshot["notes"], "the fall of the keep")

        self.cmd(action="delete_snapshot", snapshot_id=first)
        self.assertEqual(self.campaign()["snapshots"], [])

    def test_an_unknown_snapshot_id_is_reported_not_ignored(self):
        for action in ("restore_snapshot", "rename_snapshot",
                       "delete_snapshot"):
            with self.assertRaises(KeyError, msg=action):
                self.cmd(action=action, snapshot_id="does_not_exist")

    def test_a_campaign_saved_before_snapshots_existed_still_loads(self):
        data = load_campaigns(self.world)
        for row in data["campaigns"]:
            row.pop("snapshots", None)
        from world.campaign import save_campaigns
        save_campaigns(self.world, data)
        self.assertEqual(self.campaign()["snapshots"], [])

    def test_the_snapshot_ceiling_drops_the_oldest_and_says_so(self):
        for index in range(discovery.MAX_SNAPSHOTS):
            self.cmd(action="capture_snapshot", label=f"S{index}")
        self.assertEqual(len(self.campaign()["snapshots"]),
                         discovery.MAX_SNAPSHOTS)
        report = self.cmd(action="capture_snapshot",
                          label="one too many")["snapshot_report"]
        self.assertEqual(report["dropped_oldest"], 1)
        labels = [row["label"] for row in self.campaign()["snapshots"]]
        self.assertEqual(len(labels), discovery.MAX_SNAPSHOTS)
        # The snapshot just taken must survive; the first one must not.
        self.assertIn("one too many", labels)
        self.assertNotIn("S0", labels)


if __name__ == "__main__":
    unittest.main()
