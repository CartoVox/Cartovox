"""HTTP contract for bounded, cache-aware high-density map drawings."""

import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import studio


def _handler(path: str):
    instance = studio.StudioHandler.__new__(studio.StudioHandler)
    instance.path = path
    instance.server = SimpleNamespace(
        server_address=("127.0.0.1", 43125),
        atlas_session_token="test-session-token",
    )
    instance.headers = {"Host": "127.0.0.1:43125"}
    instance.json_responses = []
    instance.file_responses = []
    instance.byte_responses = []
    instance._send_json = lambda body, status=200: (
        instance.json_responses.append((body, status)))
    instance._send_file = lambda path, *args, **kwargs: (
        instance.file_responses.append((path, args, kwargs)))
    instance._send_bytes = lambda body, content_type, status=200, **kwargs: (
        instance.byte_responses.append(
            (body, content_type, status, kwargs)))
    return instance


class ScaledMapEndpointTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary.name)
        self.world = self.root / "world_test"
        self.world.mkdir()
        self.data = self.world / "world_data.npz"
        self.data.write_bytes(b"saved fields")
        self._root_patch = patch(
            "world.paths.worlds_root", lambda: self.root)
        self._root_patch.start()

    def tearDown(self):
        self._root_patch.stop()
        self._temporary.cleanup()

    def _dispatch(self, suffix):
        handler = _handler(f"/api/worlds/world_test/scaled-map{suffix}")
        with patch.object(
                studio.StudioHandler, "_trusted_host", return_value=True):
            handler.do_GET()
        return handler

    def test_endpoint_allowlist_contains_only_catalogued_map_views(self):
        from world.map_catalog import STATIC_MAP_VIEWS
        from world.upsample import SCALED_SOURCE_FILES, SCALED_VIEW_REGISTRY

        catalogued = {definition["id"] for definition in STATIC_MAP_VIEWS}
        self.assertEqual(set(SCALED_SOURCE_FILES), set(SCALED_VIEW_REGISTRY))
        self.assertTrue({
            "relief", "biomes", "temperature", "precipitation", "soils",
            "bedrock", "resources", "realms", "river_regimes",
            "stream_order", "lake_regimes", "drainage_basins",
            "natural_regions", "domestication", "koppen", "sea_ice",
            "groundwater", "soil_properties", "crust_history",
        }.issubset(SCALED_SOURCE_FILES))
        self.assertTrue(set(SCALED_SOURCE_FILES).issubset(catalogued))

    def test_valid_request_uses_the_single_scaled_renderer_and_http_validator(self):
        target = str(self.world / "projection_sources" / "01_relief@3x.png")
        with patch(
            "world.upsample.render_scaled_source", return_value=target
        ) as render, patch(
            "world.upsample.scaled_source_etag",
            return_value='"atlas-scaled-test"',
        ):
            handler = self._dispatch("?view=relief&scale=3")

        render.assert_called_once_with(
            os.path.realpath(self.world), "relief", 3)
        self.assertEqual(handler.json_responses, [])
        self.assertEqual(handler.file_responses[0][0], target)
        options = handler.file_responses[0][2]
        self.assertEqual(options["content_type"], "image/png")
        self.assertEqual(options["etag"], '"atlas-scaled-test"')
        self.assertIn("must-revalidate", options["cache_control"])

    def test_dynamic_variant_keeps_scale_filters_and_http_validator(self):
        body = b"filtered high-density property map"
        with patch(
            "world.dynamic_map_controls.dynamic_map_spec",
            return_value={"mode": "variants", "overlays": []},
        ), patch(
            "world.dynamic_maps.render_dynamic_map", return_value=body,
        ) as render:
            handler = self._dispatch(
                "?view=soil_properties&scale=3&variant=depth")

        args, kwargs = render.call_args
        self.assertEqual(
            args, (os.path.realpath(self.world), "soil_properties"))
        self.assertEqual(kwargs["variant"], "depth")
        self.assertEqual(kwargs["scale"], 3)
        self.assertIsNone(kwargs["selected_keys"])
        self.assertEqual(handler.file_responses, [])
        self.assertEqual(handler.byte_responses[0][:3], (body, "image/png", 200))
        # Named by what the drawing is made from, not by hashing it.
        self.assertTrue(handler.byte_responses[0][3]["etag"].startswith('"cv-'))

        invalid = self._dispatch(
            "?view=soil_properties&scale=2&variant=salinity")
        self.assertEqual(invalid.json_responses[-1][1], 400)
        self.assertIn("map property must be one of",
                      invalid.json_responses[-1][0]["error"])

    def test_directional_map_parameters_reach_the_shared_renderer(self):
        body = b"directional maritime catchment"
        controls = {
            "mode": "variants", "overlays": [],
            "parameters": [
                {"key": "origin", "default": "C1"},
                {"key": "season", "default": "annual"},
                {"key": "direction", "default": "outbound"},
            ],
        }
        with patch(
            "world.dynamic_map_controls.dynamic_map_spec", return_value=controls,
        ), patch(
            "world.dynamic_maps.render_dynamic_map", return_value=body,
        ) as render:
            handler = self._dispatch(
                "?view=maritime_accessibility&scale=2&variant=travel_days"
                "&origin=s1&season=spring&direction=inbound")

        _args, kwargs = render.call_args
        self.assertEqual(kwargs["origin"], "s1")
        self.assertEqual(kwargs["season"], "spring")
        self.assertEqual(kwargs["direction"], "inbound")
        self.assertEqual(kwargs["variant"], "travel_days")
        self.assertEqual(kwargs["scale"], 2)
        self.assertEqual(handler.byte_responses[0][0], body)

    def test_sea_level_delta_reaches_the_shared_renderer(self):
        body = b"sea-level scenario"
        controls = {
            "mode": "variants", "overlays": [],
            "parameters": [
                {"key": "sea_level_delta", "default": "0"},
            ],
        }
        with patch(
            "world.dynamic_map_controls.dynamic_map_spec", return_value=controls,
        ), patch(
            "world.dynamic_maps.render_dynamic_map", return_value=body,
        ) as render:
            handler = self._dispatch(
                "?view=sea_level_scenario&scale=3"
                "&variant=coastline_change&sea_level_delta=100")

        _args, kwargs = render.call_args
        self.assertEqual(kwargs["sea_level_delta"], "100")
        self.assertEqual(kwargs["variant"], "coastline_change")
        self.assertEqual(kwargs["scale"], 3)
        self.assertEqual(handler.byte_responses[0][0], body)

    def test_only_registered_saved_field_views_are_supported(self):
        from world.sheet_density import sheet_views
        from world.upsample import SCALED_SOURCE_FILES

        # The winds stay at their saved size: their seasonal fields are
        # saved at half the grid (world.sheet_density).
        with patch("world.upsample.render_scaled_source") as render:
            handler = self._dispatch("?view=wind_midwinter&scale=2")
        self.assertEqual(handler.json_responses[-1][1], 400)
        self.assertEqual(
            handler.json_responses[-1][0]["supported_views"],
            [*SCALED_SOURCE_FILES, *sheet_views()],
        )
        render.assert_not_called()

    def test_scale_must_be_a_canonical_integer_from_one_through_four(self):
        for scale in ("", "0", "5", "2.5", "03", "auto"):
            with self.subTest(scale=scale):
                handler = self._dispatch(f"?view=biomes&scale={scale}")
                self.assertEqual(handler.json_responses[-1][1], 400)
                self.assertIn("scale must be one of",
                              handler.json_responses[-1][0]["error"])

    def test_legacy_or_import_only_world_gets_an_explicit_conflict(self):
        self.data.unlink()
        handler = self._dispatch("?view=relief&scale=2")
        body, status = handler.json_responses[-1]
        self.assertEqual(status, 409)
        self.assertIn("legacy or import-only", body["error"])

    def test_corrupt_archive_is_a_client_error_not_a_dropped_request(self):
        with patch(
            "world.upsample.render_scaled_source",
            side_effect=ValueError("archive field is corrupt"),
        ):
            handler = self._dispatch("?view=relief&scale=2")
        body, status = handler.json_responses[-1]
        self.assertEqual(status, 422)
        self.assertIn("cannot render", body["error"])
        self.assertEqual(body["detail"], "archive field is corrupt")

    def test_world_id_still_uses_immediate_child_containment(self):
        handler = _handler("/api/worlds/../scaled-map?view=relief&scale=2")
        with patch.object(
                studio.StudioHandler, "_trusted_host", return_value=True):
            handler.do_GET()
        self.assertEqual(handler.json_responses[-1][1], 400)
        self.assertEqual(handler.json_responses[-1][0]["error"],
                         "Invalid world")
        self.assertEqual(handler.file_responses, [])


class ConditionalFileResponseTests(unittest.TestCase):
    def _response_handler(self, if_none_match=""):
        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        handler.headers = {"If-None-Match": if_none_match}
        handler.wfile = io.BytesIO()
        handler.statuses = []
        handler.response_headers = []
        handler.send_response = handler.statuses.append
        handler.send_header = lambda key, value: (
            handler.response_headers.append((key, value)))
        handler.end_headers = lambda: None
        handler.send_error = lambda *args: None
        return handler

    def test_matching_etag_returns_304_without_reading_the_file(self):
        etag = '"atlas-scaled-abc"'
        with tempfile.NamedTemporaryFile() as source:
            source.write(b"png body")
            source.flush()
            handler = self._response_handler(etag)
            handler._send_file(
                source.name, content_type="image/png", etag=etag,
                cache_control="private, no-cache, must-revalidate")

        self.assertEqual(handler.statuses, [304])
        self.assertIn(("ETag", etag), handler.response_headers)
        self.assertNotIn("Content-Length", {
            key for key, _value in handler.response_headers})
        self.assertEqual(handler.wfile.getvalue(), b"")

    def test_nonmatching_etag_serves_the_png_and_validator(self):
        etag = '"atlas-scaled-current"'
        with tempfile.NamedTemporaryFile() as source:
            source.write(b"png body")
            source.flush()
            handler = self._response_handler('"atlas-scaled-old"')
            handler._send_file(
                source.name, content_type="image/png", etag=etag)

        self.assertEqual(handler.statuses, [200])
        self.assertIn(("ETag", etag), handler.response_headers)
        self.assertEqual(handler.wfile.getvalue(), b"png body")


if __name__ == "__main__":
    unittest.main()


def test_a_repeat_map_request_is_answered_with_304():
    """The dashboard loads every map twice on purpose.

    `requestMapDetail` preloads into a detached Image so the swap does not
    flash, then sets the same URL on the visible element. Without a validator
    the browser had nothing to revalidate against, so the second load
    re-rendered and re-transferred the whole PNG -- 1.1 MB for the natural
    regions view.
    """
    import studio

    body = b"\x89PNG\r\n\x1a\n" + b"pretend pixels"
    etag = studio.StudioHandler._body_etag(body)

    class _Recorder(studio.StudioHandler):
        def __init__(self, if_none_match):
            self.headers = {"If-None-Match": if_none_match} if if_none_match else {}
            self.sent = {"headers": {}}

        def send_response(self, status):
            self.sent["status"] = status

        def send_header(self, key, value):
            self.sent["headers"][key] = value

        def end_headers(self):
            pass

        def wfile_write(self, data):
            pass

        @property
        def wfile(self):
            class _W:
                @staticmethod
                def write(data):
                    return len(data)
            return _W()

    fresh = _Recorder(None)
    fresh._send_bytes(body, "image/png", etag=etag)
    assert fresh.sent["status"] == 200
    assert fresh.sent["headers"]["ETag"] == etag

    repeat = _Recorder(etag)
    repeat._send_bytes(body, "image/png", etag=etag)
    assert repeat.sent["status"] == 304, "a matching ETag must not resend the body"
    assert "Content-Length" not in repeat.sent["headers"]

    stale = _Recorder('"something-else"')
    stale._send_bytes(body, "image/png", etag=etag)
    assert stale.sent["status"] == 200, "a stale validator must get fresh bytes"


def test_the_validator_follows_the_bytes_not_the_query():
    """A parameter-derived stamp would serve a stale map after a re-simulate."""
    import studio

    first = studio.StudioHandler._body_etag(b"one")
    second = studio.StudioHandler._body_etag(b"two")
    assert first != second
    assert first == studio.StudioHandler._body_etag(b"one")
    assert first.startswith('"') and first.endswith('"')
