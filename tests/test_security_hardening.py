"""Regressions for the post-v0.2 security pass.

Each test here corresponds to a defect that was reproduced on a running
instance before it was fixed, so the assertions describe the exploit rather
than the implementation.
"""

import os
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import studio


REPO = Path(__file__).resolve().parents[1]


def _handler(worlds_dir: str) -> studio.StudioHandler:
    """A handler bound to a temporary library, with responses captured."""
    instance = studio.StudioHandler.__new__(studio.StudioHandler)
    instance.server = SimpleNamespace(
        server_address=("127.0.0.1", 43125),
        atlas_session_token="test-session-token",
    )
    instance.headers = {"Host": "127.0.0.1:43125"}
    instance.sent = []
    instance._send_json = lambda body, status=200: instance.sent.append(
        (body, status)
    )
    return instance


class WorldDirectoryResolutionTests(unittest.TestCase):
    """`_resolve_world_dir` is the single guard every world endpoint shares."""

    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.worlds = Path(self._temporary.name) / "worlds"
        (self.worlds / "world_abc123").mkdir(parents=True)
        (self.worlds / "world_abc123" / "WORLDBOOK.md").write_text("ok")
        # A file that used to be reachable through a `..` world id.
        (Path(self._temporary.name) / "requirements.txt").write_text("secret")
        self._patch = mock.patch("world.paths.worlds_root",
                                 lambda: Path(self.worlds))
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._temporary.cleanup()

    def test_parent_directory_id_is_rejected(self):
        handler = _handler(str(self.worlds))
        self.assertIsNone(handler._resolve_world_dir(".."))
        self.assertEqual(handler.sent[-1][1], 400)

    def test_nested_and_absolute_ids_are_rejected(self):
        handler = _handler(str(self.worlds))
        for world_id in ("../..", "a/b", os.path.abspath(os.sep), "world_abc123/.."):
            handler.sent.clear()
            self.assertIsNone(
                handler._resolve_world_dir(world_id),
                f"{world_id!r} should not resolve",
            )
            self.assertEqual(handler.sent[-1][1], 400)

    def test_unknown_world_is_a_404_not_a_created_directory(self):
        handler = _handler(str(self.worlds))
        self.assertIsNone(handler._resolve_world_dir("world_missing"))
        self.assertEqual(handler.sent[-1][1], 404)
        self.assertFalse((self.worlds / "world_missing").exists())

    def test_real_world_resolves(self):
        handler = _handler(str(self.worlds))
        resolved = handler._resolve_world_dir("world_abc123")
        self.assertEqual(
            os.path.realpath(resolved),
            os.path.realpath(self.worlds / "world_abc123"),
        )
        self.assertEqual(handler.sent, [])


class EndpointGuardTests(unittest.TestCase):
    """Every world endpoint must route through the shared resolver."""

    def test_no_endpoint_joins_a_request_id_onto_the_library_root(self):
        source = (REPO / "studio.py").read_text(encoding="utf-8")
        offenders = [
            line.strip()
            for line in source.splitlines()
            if "os.path.join(worlds_dir(), world_id" in line
            and "``" not in line  # the docstring naming the old mistake
            # /api/generate mints its own id with create_world_identity(), so
            # that one join never sees a request-supplied value.
            and not line.strip().startswith("out_dir =")
        ]
        self.assertEqual(
            offenders, [],
            "world ids must go through _resolve_world_dir, not a bare join",
        )

    def test_generate_only_joins_a_server_minted_identity(self):
        source = (REPO / "studio.py").read_text(encoding="utf-8")
        block = source.split('path == "/api/generate"')[1]
        minted = block.index("world_id = create_world_identity()")
        joined = block.index("out_dir = os.path.join(worlds_dir(), world_id)")
        self.assertLess(
            minted, joined,
            "the generate out_dir must come from create_world_identity()",
        )

    def test_resimulate_validates_its_world_before_starting_work(self):
        source = (REPO / "studio.py").read_text(encoding="utf-8")
        block = source.split('path.endswith("/resimulate")')[1]
        block = block.split("def run_resim_job")[0]
        self.assertIn("_resolve_world_dir", block)
        # The seed reached int() unguarded and killed the connection.
        self.assertIn("Seed must be a whole number", block)
        # A second run must not overwrite a live job's record.
        self.assertIn("generation_in_progress", block)
        # The guard has to run before the job record is created.
        self.assertLess(
            block.index("_resolve_world_dir"), block.index("_new_job"),
            "validate the world before registering a job for it",
        )

    def test_style_key_cannot_escape_the_styles_folder(self):
        self.assertIsNone(studio.STYLE_KEY_RE.fullmatch("../../etc/passwd"))
        self.assertIsNone(studio.STYLE_KEY_RE.fullmatch("tolkien/../.."))
        self.assertIsNone(studio.STYLE_KEY_RE.fullmatch(""))
        for key in ("tolkien", "ink", "political", "realms", "grimdark",
                    "nautical", "modern"):
            self.assertTrue(studio.STYLE_KEY_RE.fullmatch(key), key)


class MarkdownRenderingTests(unittest.TestCase):
    """Lore is untrusted: an imported .atlas can carry someone else's text."""

    def setUp(self):
        self.app = (REPO / "web" / "app.js").read_text(encoding="utf-8")

    def test_markup_is_sanitised_in_an_inert_document(self):
        # Stripping attributes after innerHTML races the browser's own
        # loading. DOMParser gives a document that never loads or executes.
        self.assertIn("function sanitizeMarkdownFragment", self.app)
        self.assertIn("new DOMParser().parseFromString", self.app)

    def test_the_element_and_attribute_allowlists_exclude_the_dangerous_ones(self):
        allowed_tags = self.app.split("MARKDOWN_ALLOWED_TAGS = new Set([")[1]
        allowed_tags = allowed_tags.split("])")[0]
        for tag in ("SCRIPT", "IFRAME", "IMG", "OBJECT", "EMBED", "STYLE",
                    "LINK", "BASE", "FORM", "SVG"):
            self.assertNotIn(f"'{tag}'", allowed_tags, f"{tag} must not be allowed")
        for tag in ("P", "TABLE", "UL", "CODE", "H1"):
            self.assertIn(f"'{tag}'", allowed_tags, f"{tag} should render")

        allowed_attrs = self.app.split("MARKDOWN_ALLOWED_ATTRS = new Set([")[1]
        allowed_attrs = allowed_attrs.split("])")[0]
        for attribute in ("onerror", "onload", "onclick", "src", "style",
                          "formaction"):
            self.assertNotIn(f"'{attribute}'", allowed_attrs)

    def test_link_targets_are_restricted_to_safe_schemes(self):
        pattern = self.app.split("const SAFE_URL_SCHEME = ")[1].split("\n")[0]
        self.assertIn("https?:", pattern)
        for scheme in ("javascript", "data", "vbscript", "file"):
            self.assertNotIn(scheme, pattern)

    def test_the_only_markdown_sink_goes_through_the_safe_renderer(self):
        # marked has not sanitised anything since v5, so every call has to sit
        # behind the sanitising wrapper. One call site, inside it.
        self.assertIn("function renderMarkdownInto", self.app)
        self.assertEqual(
            len(re.findall(r"marked\.parse", self.app)), 1,
            "marked.parse must only be called from renderMarkdownInto",
        )
        wrapper = self.app.split("function renderMarkdownInto")[1]
        wrapper = wrapper.split("\nfunction ")[0]
        self.assertIn("marked.parse", wrapper)
        self.assertIn("sanitizeMarkdownFragment", wrapper)
        self.assertNotIn("innerHTML", wrapper)

    def test_wiki_links_carry_no_inline_handler_built_from_lore(self):
        self.assertNotIn("onclick=\"openCodexArticle(", self.app)
        self.assertIn("data-wikilink", self.app)

    def test_lore_editor_option_lists_escape_their_names(self):
        # Realm, culture and era names reached <option> markup unescaped, so
        # the payload ran as soon as the Lore Editor was populated.
        block = self.app.split("function populateLoreEditor")[1]
        block = block.split("\nfunction ")[0]
        for element in ("le-rename-target", "le-realm-select", "le-era-select"):
            self.assertIn(element, block)
        self.assertNotIn("'<option value=\"' +", block)
        self.assertIn("escapeHtml(value)", block)
        self.assertIn("escapeHtml(label)", block)


class OfflineAssetTests(unittest.TestCase):
    """Atlas must not fetch executable code from a third party."""

    def setUp(self):
        self.index = (REPO / "web" / "index.html").read_text(encoding="utf-8")

    def test_no_remote_script_is_ever_loaded(self):
        self.assertNotIn("cdn.jsdelivr.net", self.index)
        self.assertNotIn("cdnjs.cloudflare.com", self.index)
        remote_scripts = re.findall(
            r"<script[^>]+src=[\"']https?://", self.index)
        self.assertEqual(remote_scripts, [])

    def test_a_missing_vendored_library_is_reported_not_replaced(self):
        self.assertIn("ATLAS_MISSING_VENDOR_ASSETS", self.index)
        self.assertIn("vendor/marked.min.js", self.index)
        self.assertIn("vendor/three.min.js", self.index)

    def test_vendored_libraries_are_present_in_the_checkout(self):
        for name in ("marked.min.js", "three.min.js"):
            self.assertTrue(
                (REPO / "web" / "vendor" / name).is_file(),
                f"web/vendor/{name} must ship with the app",
            )

    def test_the_dashboard_requests_nothing_from_the_network(self):
        # Not just scripts. Atlas fetched three webfonts from Google on every
        # launch, which told a third party each time the app was opened and
        # left an offline machine waiting on a stylesheet.
        loaded = re.findall(
            r'<(?:link|script|img|iframe)[^>]+(?:href|src)=["\']([^"\']+)',
            self.index)
        remote = [url for url in loaded if url.startswith(("http://", "https://", "//"))]
        self.assertEqual(remote, [], "the dashboard must load only local files")
        self.assertNotIn("fonts.googleapis.com", self.index)
        self.assertNotIn("fonts.gstatic.com", self.index)

    def test_type_falls_back_without_a_webfont_request(self):
        # The stacks still name the intended families first, so a machine that
        # has them installed — or an author who vendors them — gets them.
        styles = (REPO / "web" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("--display: 'Cinzel'", styles)
        self.assertIn("Georgia, serif", styles)
        self.assertIn("--sans: 'Inter'", styles)
        self.assertIn("sans-serif", styles)
        # And a @font-face pointing at absent files would 404 on every load.
        self.assertNotIn("@font-face", styles)
        self.assertTrue((REPO / "web" / "vendor" / "fonts" / "README.md").is_file())


if __name__ == "__main__":
    unittest.main()
