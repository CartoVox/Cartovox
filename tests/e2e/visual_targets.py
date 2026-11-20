"""Run the same reviewed visual journeys on Darwin and Linux."""
import os
import sys

import pytest


DESKTOP_JOURNEYS = (
    ("test_campaign_catchup_flow", "test_closed_session_catchup_previews_each_player_and_downloads_only_visible_content"),
    ("test_candidate_strait_flow", "test_strait_selection_uses_real_sketch_and_shortlist_masks"),
    ("test_chronicle_years_flow", "test_a_war_is_dated_scrubbed_and_compared"),
    ("test_compendium_site_map_flow", "test_a_saved_compendium_ruin_becomes_a_linked_site_map"),
    ("test_disc_world_flow", "test_a_disc_world_is_described_built_and_opened_as_the_world"),
    ("test_health_repair_flow", "test_a_warning_is_shown_on_the_map_and_its_repair_previewed_discarded_and_applied"),
    ("test_health_repair_flow", "test_warning_comparisons_measure_the_rebuilt_copy_and_restore_the_world"),
    ("test_keyboard_map_flow", "test_keyboard_map_reads_cells_and_jumps_without_switching_layer"),
    ("test_map_zoom_seamless_flow", "test_a_political_map_and_the_planets_flow_stay_sharp_zoomed_deep"),
    ("test_moon_study_flow", "test_the_planetarium_studies_a_giant_hosts_saved_moons"),
    ("test_move_island_flow", "test_wrapping_band_previews_without_a_turn_handle_and_undo_restores_it"),
    ("test_oblique_controls_flow", "test_cinematic_flyover_uses_the_camera_path"),
    ("test_round_feature_baselines", "test_marine_classes_draw_at_deep_zoom"),
    ("test_round_feature_baselines", "test_personal_sketch_is_visible_over_the_saved_world"),
    ("test_round_feature_baselines", "test_rain_origin_distinguishes_traced_and_unresolved_water"),
    ("test_round_feature_baselines", "test_world_bible_export_options_are_visible"),
    ("test_specialist_language_flow", "test_campaign_and_city_language_changes_keep_open_fields"),
    ("test_v11_observatory_ui_flow", "test_sky_shows_seeded_stream_peaks_and_largest_crater"),
    ("test_weather_extremes_flow", "test_extreme_layers_read_at_the_pointer_and_the_year_lists_its_extremes"),
    ("test_write_flow", "test_scene_journey_matches_checks_travel_and_keeps_its_mode"),
)

TARGETS = (
    "tests/e2e/test_visual_baselines.py",
    "tests/e2e/test_continent_all_views_flow.py",
    "tests/e2e/test_offline_web_map_flow.py",
    *(f"tests/e2e/{module}.py::{test}[desktop]" for module, test in DESKTOP_JOURNEYS),
)


if __name__ == "__main__":
    os.environ["ATLAS_FEATURE_BASELINES"] = "1"
    raise SystemExit(pytest.main([*sys.argv[1:], *TARGETS]))
