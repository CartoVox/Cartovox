"""Regressions for the post-v0.2 security pass.

Each test here corresponds to a defect that was reproduced on a running
instance before it was fixed, so the assertions describe the exploit rather
than the implementation.
"""

import hashlib
import json
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app_composition_probe import run_app_section, run_app_sections

import studio
from world import manager as world_manager
from world.project_backup import import_project_backup


REPO = Path(__file__).resolve().parents[1]
MARKDOWN_PAYLOAD_FIXTURE = (
    REPO / "tests" / "fixtures" / "security" /
    "imported-markdown-payloads.json"
)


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
            # /api/generate mints its own id with create_world_identity(worlds_root), so
            # that one join never sees a request-supplied value.
            and not line.strip().startswith("out_dir =")
        ]
        self.assertEqual(
            offenders, [],
            "world ids must go through _resolve_world_dir, not a bare join",
        )

    def test_generate_only_joins_a_server_minted_identity(self):
        source = (REPO / "studio_routes" / "jobs.py").read_text(
            encoding="utf-8")
        block = source.split("def post_generate(")[1]
        minted = block.index("world_id = create_world_identity(worlds_root,")
        joined = block.index("out_dir = os.path.join(worlds_root, world_id)")
        self.assertLess(
            minted, joined,
            "the generate out_dir must come from create_world_identity(worlds_root)",
        )

    def test_resimulate_validates_its_world_before_starting_work(self):
        source = (REPO / "studio_routes" / "jobs.py").read_text(
            encoding="utf-8")
        block = source.split("def post_resimulate(")[1]
        block = block.split("def _restore_adapter")[0]
        # The seed reached int() unguarded and killed the connection.
        self.assertIn("Seed must be a whole number", block)
        # A second run must not overwrite a live job's record.
        self.assertIn("_project_conflict(world_id)", block)
        self.assertIn('"generation_in_progress"', source.split(
            "def _project_conflict(")[1].split("\ndef ")[0])
        # The guard has to run before the job record is created: dispatch
        # resolves the world directory before any adapter can launch.
        dispatch = source.split("def dispatch_job_route(")[1]
        self.assertLess(
            dispatch.index("resolve_world_directory("),
            dispatch.index("route.adapter(world_id, world_dir"),
            "validate the world before registering a job for it",
        )
        registry = (REPO / "world" / "jobs.py").read_text(encoding="utf-8")
        launch = registry.split("def launch(self")[1].split("def _start(")[0]
        self.assertLess(
            launch.index("spec.world_conflict"), launch.index("new_job("),
            "refuse a busy world before creating its job record",
        )

    def test_style_key_cannot_escape_the_styles_folder(self):
        from studio_routes.world_map_reads import STYLE_KEY_RE

        self.assertIsNone(STYLE_KEY_RE.fullmatch("../../etc/passwd"))
        self.assertIsNone(STYLE_KEY_RE.fullmatch("tolkien/../.."))
        self.assertIsNone(STYLE_KEY_RE.fullmatch(""))
        for key in ("tolkien", "ink", "political", "realms", "grimdark",
                    "nautical", "modern"):
            self.assertTrue(STYLE_KEY_RE.fullmatch(key), key)


class MarkdownRenderingTests(unittest.TestCase):
    """Lore is untrusted: an imported .atlas can carry someone else's text."""

    def setUp(self):
        self.app = (REPO / "web" / "app.js").read_text(encoding="utf-8")
        self.codex = (
            REPO / "web" / "codex-browser.js").read_text(encoding="utf-8")
        self.codex_content = (
            REPO / "web" / "codex-content.js").read_text(encoding="utf-8")
        self.lore_editor = (
            REPO / "web" / "lore-editor.js").read_text(encoding="utf-8")
        self.payload_matrix = json.loads(
            MARKDOWN_PAYLOAD_FIXTURE.read_text(encoding="utf-8")
        )

    def test_adversarial_matrix_covers_the_imported_markdown_attack_surface(self):
        payloads = self.payload_matrix["payloads"]
        ids = [payload["id"] for payload in payloads]
        self.assertEqual(len(ids), len(set(ids)), "payload ids must be unique")
        self.assertIn("imported", self.payload_matrix["threat_model"].lower())
        self.assertIn(".cartovox", self.payload_matrix["threat_model"])
        categories = {payload["category"] for payload in payloads}
        self.assertTrue({
            "active-nodes", "namespaces", "attributes", "url-schemes",
            "parser-recovery", "wiki-links", "table-content", "url-parity",
        }.issubset(categories))
        combined = "\n".join(payload["markdown"] for payload in payloads).lower()
        for marker in (
            "<script", "<style", "<svg", "<math", "onclick=", "onerror=",
            "javascript:", "&#x6a;avascript:", "data:", "blob:",
            "data-wikilink", "<table",
        ):
            self.assertIn(marker, combined)

    def test_shared_atlas_backup_delivers_the_matrix_as_untrusted_dossier(self):
        dossier = "# Imported adversarial dossier\n\n" + "\n\n".join(
            payload["markdown"] for payload in self.payload_matrix["payloads"]
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            worlds = root / "worlds"
            worlds.mkdir()
            archive_path = root / "hostile.atlas"
            manifest = {
                "schema_version": 1,
                "id": "world_untrusted_source",
                "name": "Untrusted source",
                "seed": 1,
                "project_status": "completed",
                "active_revision": "r0001",
                "revisions": [{"id": "r0001", "kind": "generation"}],
            }
            metadata = {
                "schema_version": 1,
                "format": "cartovox-project-backup",
                "source_world_id": manifest["id"],
            }
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("atlas-project.json", json.dumps(metadata))
                archive.writestr("project/world.json", json.dumps(manifest))
                archive.writestr(
                    "project/world_summary.json",
                    json.dumps({"names": {"world": "Untrusted source"}}),
                )
                archive.writestr("project/world_data.npz", b"fixture-not-opened")
                archive.writestr("project/WORLDBOOK.md", dossier)

            imported = import_project_backup(str(archive_path), str(worlds))
            with mock.patch("world.paths.worlds_root", lambda: worlds):
                delivered = world_manager.get_world(imported["world_id"])

            self.assertIsNotNone(delivered)
            self.assertEqual(delivered["dossier_markdown"], dossier)
            self.assertIn("(Imported)", delivered["name"])
            self.assertNotIn("lore", delivered)

    def test_markup_is_sanitised_in_an_inert_document(self):
        # Stripping attributes after innerHTML races the browser's own
        # loading. DOMParser gives a document that never loads or executes.
        self.assertIn("function sanitizeMarkdownFragment", self.codex)
        self.assertIn("new DOMParserClass().parseFromString", self.codex)
        self.assertIn("node.namespaceURI", self.codex)
        self.assertIn("MARKDOWN_DROP_CONTENT_TAGS", self.codex)

    def test_the_element_and_attribute_allowlists_exclude_the_dangerous_ones(self):
        allowed_tags = self.codex.split("MARKDOWN_ALLOWED_TAGS = new Set([")[1]
        allowed_tags = allowed_tags.split("])")[0]
        for tag in ("SCRIPT", "IFRAME", "IMG", "OBJECT", "EMBED", "STYLE",
                    "LINK", "BASE", "FORM", "SVG"):
            self.assertNotIn(f"'{tag}'", allowed_tags, f"{tag} must not be allowed")
        for tag in ("P", "TABLE", "UL", "CODE", "H1"):
            self.assertIn(f"'{tag}'", allowed_tags, f"{tag} should render")

        allowed_attrs = self.codex.split("MARKDOWN_ALLOWED_ATTRS = new Set([")[1]
        allowed_attrs = allowed_attrs.split("])")[0]
        for attribute in ("onerror", "onload", "onclick", "src", "style",
                          "formaction", "data-wikilink"):
            self.assertNotIn(f"'{attribute}'", allowed_attrs)

    def test_link_targets_are_restricted_to_safe_schemes(self):
        pattern = self.codex.split("const SAFE_URL_SCHEME = ")[1].split("\n")[0]
        self.assertIn("https?:", pattern)
        for scheme in ("javascript", "data", "vbscript", "file"):
            self.assertNotIn(scheme, pattern)
        self.assertIn("isSafeMarkdownHref", self.codex)
        self.assertIn(r"\u0000-\u001f\u007f", self.codex)

    def test_the_only_markdown_sink_goes_through_the_safe_renderer(self):
        # marked has not sanitised anything since v5, so every call has to sit
        # behind the sanitising wrapper. One call site, inside it.
        self.assertIn("function renderMarkdownInto", self.codex)
        self.assertEqual(
            len(re.findall(r"markdownParser\.parse\(", self.codex)), 1,
            "the Markdown parser must only be called from renderMarkdownInto",
        )
        wrapper = self.codex.split("function renderMarkdownInto")[1]
        wrapper = wrapper.split("\n    function ")[0]
        self.assertIn("markdownParser.parse", wrapper)
        self.assertIn("sanitizeMarkdownFragment", wrapper)
        self.assertNotIn("innerHTML", wrapper)

    def test_wiki_links_carry_no_inline_handler_built_from_lore(self):
        self.assertNotIn("onclick=\"openCodexArticle(", self.codex)
        self.assertIn("function restoreTrustedWikiLinks", self.codex)
        self.assertIn("link.setAttribute('data-wikilink', title)", self.codex)
        self.assertIn("Only targets collected", self.codex)

    def test_lore_editor_option_lists_escape_their_names(self):
        # Realm, culture and era names reached <option> markup unescaped, so
        # the payload ran as soon as the Lore Editor was populated.
        block = self.lore_editor.split("function populateLoreEditor")[1]
        block = block.split("\nfunction ")[0]
        for element in ("le-rename-target", "le-realm-select", "le-era-select"):
            self.assertIn(element, block)
        self.assertNotIn("'<option value=\"' +", block)
        self.assertIn("escapeHtml(value)", block)
        self.assertIn("escapeHtml(label)", block)


class InlineHandlerEscapingTests(unittest.TestCase):
    """Dynamic UI values belong to HTML attributes, never JavaScript source."""

    def setUp(self):
        self.app = (REPO / "web" / "app.js").read_text(encoding="utf-8")
        self.candidate_results = (
            REPO / "web" / "candidate-results.js").read_text(encoding="utf-8")
        self.library = (REPO / "web" / "library.js").read_text(encoding="utf-8")
        self.codex_content = (
            REPO / "web" / "codex-content.js").read_text(encoding="utf-8")
        self.world_dashboard = (
            REPO / "web" / "world-dashboard.js").read_text(encoding="utf-8")
        self.codex = (
            REPO / "web" / "codex-browser.js").read_text(encoding="utf-8")

    def test_generated_markup_contains_no_inline_event_handlers(self):
        generated = "\n".join((self.app, self.candidate_results,
                                self.library, self.codex_content,
                                self.world_dashboard))
        self.assertNotRegex(
            generated,
            r"<[^>\n]*\bon(?:click|error|load|change|input|submit|keydown|keyup)\s*=",
            "generated markup must use delegated events rather than inline code",
        )
        listeners = run_app_section('shell', """
          const listeners=[];document.addEventListener=(event,callback)=>listeners.push([event,typeof callback]);
          section.setupDelegatedActions();return listeners;
        """)
        self.assertEqual(listeners, [['click', 'function'], ['keydown', 'function']])
        # A candidate card no longer builds (step 4 does), so the generate
        # action is only the World preview's, in index.html.
        for action in (
            "candidate-compare", "candidate-curate", "restore-revision", "health-focus",
            "health-repair", "open-codex-view",
            "create-checkpoint", "open-world",
            "favorite-world", "delete-world",
        ):
            # The Library's card menu writes data-ui-action="${action}"
            # through its item() helper (1d0ddfe0f).
            self.assertTrue(f'data-ui-action="{action}"' in generated
                            or f"item('{action}'," in self.library, action)
        self.assertIn('data-ui-action="${action}" data-world-id="${worldId}"', self.library)
        # Codex actions cross the untrusted Markdown boundary out of band and
        # are promoted to these delegated attributes only after sanitization.
        self.assertIn("uiAction: 'lock-name'", self.codex_content)
        self.assertIn("uiAction: 'apply-name-batch'", self.codex_content)
        self.assertIn("button.setAttribute('data-ui-action'", self.codex)

    def test_candidate_values_are_escaped_for_html_data_and_text_contexts(self):
        result = run_app_sections({'shell': 'shell', 'formatting': 'formatting', 'candidate': 'create-candidates'}, """
          const unsafe=`"'><script>danger & 冬</script>`;
          const world={seed:unsafe,label:unsafe,thumbnail:'data:image/png;base64,'+unsafe,story_affordances:[unsafe],
            metrics:{island_count:unsafe},contract:{status:unsafe,passed:false,checks:[{label:unsafe,target:'target '+unsafe,actual:'actual '+unsafe,passed:false}]}};
          state.candidateWorlds=[world];state.compareSeeds=new Set([NaN]);state.candidateCuration={};
          state.candidateCuration[unsafe]={note:unsafe,reason:unsafe,rejected:true};
          // The comparison reads the chosen build tier from the page too.
          const compare={innerHTML:''};document.getElementById=id=>id==='compare-grid'?compare:null;
          document.querySelector=()=>null;
          window.AtlasCandidateResults=webModule('candidate-results.js');
          actions.num=value=>String(value??'—');services.candidateChoiceDomain={sync(){}};
          services.createGenerationControlsDomain={renderSearchCost(){}};
          const domain=candidate.composeCandidateResultsDomain();
          const rejected=domain.cardMarkup(world);state.candidateCuration[unsafe].rejected=false;
          const noted=domain.cardMarkup(world);domain.renderCompare();
          return {unsafe,rejected,noted,check:domain.checkRow(world.contract.checks[0]),compare:compare.innerHTML,
            figure:formatting.figure(unsafe,unsafe)};
        """, initialize="environment.Formatting=webModule('formatting.js');")
        from html.parser import HTMLParser
        class Attributes(HTMLParser):
            def __init__(self):
                super().__init__(); self.tags = []; self.attributes = []
            def handle_starttag(self, tag, attrs):
                self.tags.append(tag); self.attributes.extend(attrs)
        for key in ('rejected', 'noted', 'check', 'compare', 'figure'):
            html = result[key]
            self.assertNotIn('<script>', html, key)
            self.assertIn('&lt;script&gt;', html, key)
            self.assertIn('&amp;', html, key)
            self.assertIn('冬', html, key)
            parser = Attributes(); parser.feed(html)
            self.assertNotIn('script', parser.tags)
            self.assertFalse(any(name.lower().startswith('on') for name, _value in parser.attributes))
            if key in ('rejected', 'noted', 'compare'):
                self.assertIn(('data-seed', 'NaN'), parser.attributes)
                self.assertNotIn(('data-seed', result['unsafe']), parser.attributes)
                self.assertIn(('src', 'data:image/png;base64,' + result['unsafe']), parser.attributes)

    def test_name_suggestions_use_data_not_javascript_string_escaping(self):
        naming = self.codex_content.split("function generateNamingStudio")[1]
        naming = naming.split("\nasync function applySuggestedNameBatch")[0]
        self.assertIn("nameSuggestion: a.name", naming)
        self.assertIn('href="#atlas-action-${index}"', self.codex_content)
        self.assertNotIn("data-name-suggestion", naming)
        self.assertNotIn("data-ui-action", naming)
        self.assertNotIn("replaceAll('&#039;', \"\\'\")", naming)


class OfflineAssetTests(unittest.TestCase):
    """CartoVox must not fetch executable code from a third party."""

    def setUp(self):
        self.index = (REPO / "web" / "index.html").read_text(encoding="utf-8")

    def test_no_remote_script_is_ever_loaded(self):
        self.assertNotIn("cdn.jsdelivr.net", self.index)
        self.assertNotIn("cdnjs.cloudflare.com", self.index)
        remote_scripts = re.findall(
            r"<script[^>]+src=[\"']https?://", self.index)
        self.assertEqual(remote_scripts, [])

    def test_a_missing_vendored_library_is_reported_not_replaced(self):
        self.assertIn("vendor/marked.min.js", self.index)
        self.assertIn("vendor/three.min.js", self.index)
        self.assertIn("atlas:startup-failed", self.index)
        self.assertIn('id="atlas-startup-error"', self.index)
        self.assertIn("Reload CartoVox", self.index)

    def test_dashboard_asset_mime_types_do_not_depend_on_the_windows_registry(self):
        with mock.patch.object(
            studio.mimetypes, "guess_type", return_value=("text/plain", None)
        ) as platform_guess:
            self.assertEqual(
                studio.static_content_type("C:/CartoVox/web/app.js"),
                "application/javascript; charset=utf-8",
            )
            self.assertEqual(
                studio.static_content_type("C:/CartoVox/web/vendor/three.min.js"),
                "application/javascript; charset=utf-8",
            )
            self.assertEqual(
                studio.static_content_type(
                    "C:/CartoVox/web/vendor/fonts/Inter-Variable.ttf"
                ),
                "font/ttf",
            )
        platform_guess.assert_not_called()

    def test_vendored_libraries_are_present_in_the_checkout(self):
        for name in ("marked.min.js", "three.min.js"):
            self.assertTrue(
                (REPO / "web" / "vendor" / name).is_file(),
                f"web/vendor/{name} must ship with the app",
            )

    def test_the_dashboard_requests_nothing_from_the_network(self):
        # Not just scripts. CartoVox fetched three webfonts from Google on every
        # launch, which told a third party each time the app was opened and
        # left an offline machine waiting on a stylesheet.
        loaded = re.findall(
            r'<(?:link|script|img|iframe)[^>]+(?:href|src)=["\']([^"\']+)',
            self.index)
        remote = [url for url in loaded if url.startswith(("http://", "https://", "//"))]
        self.assertEqual(remote, [], "the dashboard must load only local files")
        self.assertNotIn("fonts.googleapis.com", self.index)
        self.assertNotIn("fonts.gstatic.com", self.index)

    def test_dashboard_bundles_licensed_local_type_without_remote_requests(self):
        # The type roles are tokens of the design system (1.0); the faces
        # they name are declared, bundled, in styles.css.
        roles = (REPO / "web" / "design-system.css").read_text(encoding="utf-8")
        self.assertIn("--display: 'Cinzel'", roles)
        self.assertIn("Georgia, serif", roles)
        self.assertIn("--sans: 'Archivo'", roles)
        self.assertIn("--mono: 'DM Mono'", roles)
        self.assertIn("sans-serif", roles)
        styles = (REPO / "web" / "styles.css").read_text(encoding="utf-8")
        expected_fonts = {
            "Archivo-Variable.ttf": "0e094a7d3c7c4c25cf1310c4b30014f1dae9332220b1c2c88f4fa996f0b05053",
            "Archivo-Italic-Variable.ttf": "305d13b4eb80e62f7d517f78d7c045250d977552a420f2dbed906f314e761305",
            "DMMono-Regular.ttf": "55b4c98f123daebb3ed27947ba47b2af00554fc6284d639a540bcef5e6258ad2",
            "DMMono-Medium.ttf": "fd327daf461db87b44a87def475d251bf03b997f7c07d9680592d75dbbfaad0b",
            "Newsreader-Variable.ttf": "8a08d13f8a6c0d51be379a60af84f945f65369a67e509ee3c3bdcc421254d7c1",
            "Newsreader-Italic-Variable.ttf": "796668611f80b64d5adf182fde3b6f29ed83b4e7cbec7b96937e84ac01364792",
            "Cinzel-Variable.ttf": "f4d83d34d1f6c741193e4acf4b3dff9531e5a67b6aa65228d00a7db72a4e0f34",
            # Reading faces for the Write tab. OpenDyslexic ships unmodified
            # upstream OpenType and WOFF2: its licence reserves the name.
            "AtkinsonHyperlegible-Regular.ttf": "7fb917c89019896d0b52ee84b7cbb3304c18cb90b19a62f5e32712bd23e97669",
            "AtkinsonHyperlegible-Italic.ttf": "021beda4d3c6edfc78872e436d74009f9a1bcb294331908fe5747c61d3dcc514",
            "AtkinsonHyperlegible-Bold.ttf": "5a3b0c8cc8ca545155150b4512a1fa248298df121c50d6557e651e61fbdab92f",
            "AtkinsonHyperlegible-BoldItalic.ttf": "7a46f1b0ef2f64b61065c1a6b5a11fcb9b019b44062d88ba121a083cc39e86bf",
            "OpenDyslexic-Regular.otf": "32f5840fb2bf844bdabafe372591ddfb9286e98117f5b21950aaf54ea856919a",
            "OpenDyslexic-Italic.otf": "dfa0185bb0d47cb76cb5d082531822d0dca03152f5b6ec6c9f6e3f8d00b71782",
            "OpenDyslexic-Bold.otf": "5d690ea4c87ccb0d5d5d81487826a395e9b20a6c1d606f1f262c060d2bef4f03",
            "OpenDyslexic-BoldItalic.otf": "95894a308f534d152ce96fb764caddded0d56a82d67d4686eb1fb900368228ee",
        }
        # WOFF2 conversions of the same files: every glyph and axis, less
        # than half the bytes. They are what the browser actually loads.
        expected_woff2 = {
            "Archivo-Variable.woff2": "10c694254a982f70386c6d61b9a920722fd84dd360ac7901bb9ebef5fc3ae22e",
            "Archivo-Italic-Variable.woff2": "9f986e0815275e2f17d092d4fec8090e6fd291bec4e49a1f6c3d30f64ebde906",
            "DMMono-Regular.woff2": "4d52272fd942b5230dfe349211200a619b4efa2e57cc099c22f6e66ec033a38c",
            "DMMono-Medium.woff2": "238a4100d55a9e02e56c8e349db5a9b38cd1a25f681bf9e9e114a2c771a30400",
            "Newsreader-Variable.woff2": "8fd11a940a645467c2adc6504eaa693de9fbfe744cb9db1577edfe1f52db2144",
            "Newsreader-Italic-Variable.woff2": "bd937fed3e78cf14a0d583e4c5dfb22e0a9954e752628ffee36b178dd36583f5",
            "Cinzel-Variable.woff2": "e89c74f119ede3ebc752d35d77b8551f558cf9c88755c9a11a7a49d8f3714d73",
            "AtkinsonHyperlegible-Regular.woff2": "3b49338c815f21270ebad042893f91427135b6dce527473d958a1a0d40910834",
            "AtkinsonHyperlegible-Italic.woff2": "a81b835f0c68911f7298a62ed73717d2ccc6619c75965401de1b18712ac8bad5",
            "AtkinsonHyperlegible-Bold.woff2": "e86e3069048ff7acf9c6340ae64074ba1aacf8b5be93428ad36c94a0a043d5ee",
            "AtkinsonHyperlegible-BoldItalic.woff2": "80e6c69414fefebfa4079ed1b27139f2f57ec5cd0b50a57c88a04aeec3697f0c",
            "OpenDyslexic-Regular.woff2": "0441bc21071e42db57c217f93fbc48d3b55a2987c02814c94dc93621c42e8695",
            "OpenDyslexic-Italic.woff2": "b18685dcb99b4ba903549d215c0ae2ab39a5087097614fd4100ae6d387332b47",
            "OpenDyslexic-Bold.woff2": "b534a0b84ef3cca941ebdb506ce3f4e0010aa4ef881271bac8b6959dbf694fbf",
            "OpenDyslexic-BoldItalic.woff2": "d055755690b99774a69e90600d1efc60b99ce05b3092155165609453b4b81c34",
        }
        font_dir = REPO / "web" / "vendor" / "fonts"
        self.assertEqual(styles.count("@font-face"), len(expected_fonts) + 7)
        for table in (expected_fonts, expected_woff2):
            for name, expected_digest in table.items():
                asset = font_dir / name
                self.assertTrue(asset.is_file(), f"{name} must ship with the dashboard")
                self.assertEqual(hashlib.sha256(asset.read_bytes()).hexdigest(), expected_digest)
                self.assertIn(f"url('vendor/fonts/{name}')", styles)
        for name in expected_woff2:
            stem = name.removesuffix(".woff2")
            original = next(font for font in expected_fonts if font.rsplit(".", 1)[0] == stem)
            # WOFF2 is offered first; the TrueType/OpenType original is the fallback.
            self.assertLess(styles.index(f"{stem}.woff2"), styles.index(original))
        for family in ("Archivo", "DMMono", "Newsreader", "Cinzel", "AtkinsonHyperlegible",
                       "OpenDyslexic"):
            license_text = (font_dir / f"OFL-{family}.txt").read_text(encoding="utf-8")
            self.assertIn("SIL OPEN FONT LICENSE Version 1.1", license_text)
        font_sources = re.findall(r"@font-face\s*\{.*?url\(['\"]?([^)'\"]+)", styles, re.S)
        self.assertEqual(len(font_sources), len(expected_fonts) + 7)
        self.assertTrue(all(source.startswith("vendor/fonts/") for source in font_sources))
        self.assertFalse(any(source.startswith(("http:", "https:", "//")) for source in font_sources))
        readme = (font_dir / "README.md").read_text(encoding="utf-8")
        self.assertIn("SIL Open Font License 1.1", readme)
        self.assertIn("Packaging contract", readme)


if __name__ == "__main__":
    unittest.main()
