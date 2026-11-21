"""Readable biome ordering must never change saved class IDs or swatches."""

import unittest
from unittest.mock import Mock, patch

import numpy as np

from world.biomes import BIOMES, BIOME_INDEX
from world.biome_display import biome_color_order, biome_display_rows
from world.dynamic_map_controls import _view_categories, drawn_spec, dynamic_map_spec


class BiomeDisplayTests(unittest.TestCase):
    def test_complete_key_sequence_preserves_saved_ids_and_palette(self):
        before = list(BIOMES)
        rows = biome_display_rows()
        families = [biome_color_order(row[2])[0] for _, row in rows]
        self.assertEqual(families, sorted(families))
        for family in set(families):
            lightness = [biome_color_order(row[2])[1] for _, row in rows
                         if biome_color_order(row[2])[0] == family]
            self.assertEqual(lightness, sorted(lightness))
        ordered = [row[0] for _, row in rows]
        self.assertLess(ordered.index("reef"), ordered.index("taiga"))
        self.assertLess(ordered.index("montane_grassland"), ordered.index("hot_desert"))
        self.assertGreater(ordered.index("ice_cap"), ordered.index("hot_desert"))
        # Every generated biome; the empty slots of an author's own are left out.
        generated = [index for index, row in enumerate(BIOMES) if not row[0].startswith("custom_")]
        self.assertEqual({index for index, _ in rows}, set(generated))
        for index, row in rows:
            self.assertEqual(index, BIOME_INDEX[row[0]])
            self.assertEqual(row, BIOMES[index])
        self.assertEqual(BIOMES, before)

    def test_dynamic_classes_follow_key_with_original_values_and_colors(self):
        categories = _view_categories("", "biomes", None)
        self.assertEqual([row["key"] for row in categories],
                         [row[0] for _, row in biome_display_rows()])
        for category in categories:
            index = BIOME_INDEX[category["key"]]
            self.assertEqual(category["value"], index)
            self.assertEqual(category["label"], BIOMES[index][1])
            self.assertEqual(category["color"], "#%02x%02x%02x" % BIOMES[index][2])

    def test_effective_palette_reorders_without_changing_category_data(self):
        categories = [{"key": "ocean", "value": 0, "color": "#1234ab"},
                      {"key": "forest", "value": 12, "color": "#128834"}]
        original = [dict(row) for row in categories]
        self.assertEqual([row["key"] for row in drawn_spec("", "biomes", {
            "categories": categories})["categories"]], ["ocean", "forest"])
        recolored = [dict(categories[0], color="#128834"),
                     dict(categories[1], color="#1234ab")]
        spec = {"categories": recolored}
        ordered = drawn_spec("", "biomes", spec)["categories"]
        self.assertEqual([row["key"] for row in ordered], ["forest", "ocean"])
        self.assertEqual(categories, original)
        self.assertEqual(spec["categories"], recolored)
        self.assertIs(ordered[0], recolored[1])
        self.assertEqual({row["key"]: row["value"] for row in ordered},
                         {"ocean": 0, "forest": 12})

    def test_dynamic_spec_sorts_after_appearance_grading(self):
        categories = [{"key": "ocean", "value": 0, "color": "#1234ab"},
                      {"key": "forest", "value": 12, "color": "#128834"}]
        with patch("world.dynamic_map_controls._base_dynamic_map_spec", return_value={
                "categories": categories, "mode": "categories"}), \
                patch("world.presentation.load_presentation", return_value={
                    "map_style": "natural", "shallows": "glow", "rivers": True}), \
                patch("world.map_appearance.grade_hex", side_effect=lambda color, style:
                      {"#1234ab": "#128834", "#128834": "#1234ab"}[color]), \
                patch("world.map_appearance.categorical_hex", side_effect=lambda color, style:
                      {"#1234ab": "#128834", "#128834": "#1234ab"}[color]):
            spec = dynamic_map_spec("", "biomes")
        self.assertEqual([row["key"] for row in spec["categories"]], ["forest", "ocean"])
        self.assertEqual([row["color"] for row in spec["categories"]], ["#1234ab", "#128834"])

    def test_saved_key_uses_display_order_for_present_classes_only(self):
        from matplotlib import pyplot as plt

        from world import render
        from world.sphere import Grid

        keys = ("swamp", "tall_grass_prairie", "temperate_grass", "ocean")
        biome_id = np.array([[BIOME_INDEX[key] for key in keys]], dtype=np.int16)
        before = biome_id.copy()
        fig, ax = Mock(), Mock()
        with patch.object(render, "_base_fig", return_value=(fig, ax)), \
                patch.object(render, "_coast"), patch.object(plt, "close"):
            render.render_biome_legend(Grid(4, 1, 6371), biome_id > 0,
                                      biome_id, "unused.png")
        handles = ax.legend.call_args.kwargs["handles"]
        self.assertEqual([handle.get_label() for handle in handles],
                         ["Open ocean", "Swamp forest",
                          "Temperate grassland", "Tall-grass prairie"])
        np.testing.assert_array_equal(biome_id, before)


if __name__ == "__main__":
    unittest.main()
