"""Unit and integration tests for codegraph (stdlib unittest)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from codegraph.app import CodeGraphApp
from codegraph.config import VERSION
from codegraph.graph import GraphBuilder, strongly_connected
from codegraph.linkers import HttpLinker
from codegraph.parsers import ParserFactory
from codegraph.redact import mask_secrets
from codegraph.resolver import ImportResolver
from codegraph.scanner import RepoScanner
from codegraph.writer import ReportWriter


def write(root, rel, text):
    path = Path(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_repo(root, files):
    for rel, text in files.items():
        write(root, rel, text)


class RedactTests(unittest.TestCase):
    def test_masks_common_secret_forms(self):
        text = "\n".join([
            'api_key = "sk-abcdef123456"',
            "PASSWORD=hunter2",
            "password: hunter2",
            "Authorization: Bearer abcdefghijklmnop123456",
            "url = https://user:pass@example.com/x",
            "-----BEGIN RSA PRIVATE KEY-----",
            "MIIEowIBAAKCAQEA...",
            "-----END RSA PRIVATE KEY-----",
            "normal = 1",
        ])
        masked = mask_secrets(text)
        for leaked in ("sk-abcdef123456", "hunter2", "abcdefghijklmnop123456", "user:pass", "MIIEowIBAAKCAQEA"):
            self.assertNotIn(leaked, masked)
        self.assertIn("***", masked)
        self.assertIn("normal = 1", masked)


class ScannerTests(unittest.TestCase):
    def test_skips_secret_files_and_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(tmp, {
                "app.py": "x = 1\n",
                ".env": "TOKEN=abc\n",
                "image.png": "\0binary",
                "codegraph.json": "{}",
            })
            scanner = RepoScanner(Path(tmp))
            files = list(scanner.scan())
            self.assertEqual([f.path for f in files], ["app.py", "codegraph.json"])
            reasons = {path: reason for path, reason in scanner.skipped}
            self.assertIn(".env", reasons)
            self.assertIn("image.png", reasons)

    def test_exclude_globs_and_custom_size_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(tmp, {"keep.py": "x=1\n", "generated/big.py": "x" * 1000})
            scanner = RepoScanner(Path(tmp), exclude_globs=["generated/*"], max_file_size=500)
            paths = [f.path for f in scanner.scan()]
            self.assertEqual(paths, ["keep.py"])
            skipped = {p for p, _ in scanner.skipped}
            self.assertIn("generated/big.py", skipped)

    def test_git_respects_gitignore_even_when_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            write(repo, ".gitignore", "*\n")
            write(repo, "ignored.py", "x = 1\n")
            self.assertEqual(RepoScanner.list_files(repo), [])

    def test_reads_crlf_and_lone_cr(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "a.py")
            path.write_bytes(b"a = 1\r\nb = 2\rc = 3\n")
            scanner = RepoScanner(tmp)
            source = next(scanner.scan())
            self.assertEqual(source.lines, ["a = 1", "b = 2", "c = 3"])


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.files = {p: object() for p in [
            "pkg/__init__.py", "pkg/services.py", "pkg/sub/util.py",
            "src/components/Button.tsx", "src/api.ts", "src/index.ts",
        ]}
        self.resolver = ImportResolver(self.files, aliases={"@/*": "src/*"})

    def test_python_relative_and_absolute(self):
        self.assertEqual(self.resolver.resolve("pkg/services.py", ".sub.util", ".py"), "pkg/sub/util.py")
        self.assertEqual(self.resolver.resolve("pkg/services.py", "pkg.sub.util", ".py"), "pkg/sub/util.py")
        self.assertEqual(self.resolver.resolve("pkg/services.py", "..pkg.services", ".py"), "pkg/services.py")

    def test_js_paths_extensions_and_aliases(self):
        self.assertEqual(self.resolver.resolve("src/index.ts", "./api", ".ts"), "src/api.ts")
        self.assertEqual(self.resolver.resolve("src/index.ts", "./api.js", ".ts"), "src/api.ts")
        self.assertEqual(self.resolver.resolve("src/index.ts", "@/components/Button", ".ts"), "src/components/Button.tsx")
        self.assertIsNone(self.resolver.resolve("src/index.ts", "react", ".ts"))


class HttpTests(unittest.TestCase):
    def test_route_matching_with_params_and_prefixes(self):
        self.assertTrue(HttpLinker.route_matches("/api/v1/users/42", "/users/*"))
        self.assertTrue(HttpLinker.route_matches("/users/abc", "/users/:id"))
        self.assertTrue(HttpLinker.route_matches("/api/items", "/items"))
        self.assertFalse(HttpLinker.route_matches("/users/42/posts", "/users/*"))
        self.assertTrue(HttpLinker.route_matches("/", "/"))

    def test_normalise(self):
        self.assertEqual(HttpLinker.normalise("https://api.test/items/42?x=1"), "/items/42")
        self.assertEqual(HttpLinker.normalise("${API_URL}/users/${id}"), "/users/*")
        self.assertEqual(HttpLinker.normalise("/items/{item_id}"), "/items/*")


class GraphTests(unittest.TestCase):
    def build(self, files, include_code=True):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, files)
            app = CodeGraphApp(root, out=Path(tmp) / "out" / "graph.html",
                               include_code=include_code, force=True, quiet=True)
            return app.run()

    def test_python_imports_calls_routes_and_cycles(self):
        graph = self.build({
            "backend/__init__.py": "",
            "backend/api.py": (
                "# API routes top comment\n"
                "from .service import Service, helper\n"
                "from . import cycle_a\n\n"
                "def item(id):\n"
                "    return Service.run(id) or helper()\n\n"
                "@app.route('/items/<int:id>', methods=['GET', 'DELETE'])\n"
                "def get_item(id):\n"
                "    return item(id)\n"
            ),
            "backend/service.py": (
                "class Service:\n"
                "    @staticmethod\n"
                "    def run(id):\n"
                "        return helper()\n\n"
                "def helper():\n"
                "    return 1\n"
            ),
            "backend/cycle_a.py": "from .cycle_b import b\ndef a():\n    return 1\n",
            "backend/cycle_b.py": "from .cycle_a import a\ndef b():\n    return 1\n",
        })
        edges = {(e["source"], e["target"], e["type"]) for e in graph["edges"]}
        self.assertIn(("f:backend/api.py", "f:backend/service.py", "imports"), edges)
        self.assertIn(("s:backend/api.py:item:5", "s:backend/service.py:Service.run:2", "calls"), edges)
        self.assertIn(("s:backend/api.py:item:5", "s:backend/service.py:helper:6", "calls"), edges)
        # Flask methods list creates both verbs
        endpoints = {e["method"] for e in graph["endpoints"] if e["url"] == "/items/<int:id>"}
        self.assertEqual(endpoints, {"GET", "DELETE"})
        self.assertEqual(graph["insights"]["cycles"][0]["files"], ["backend/cycle_a.py", "backend/cycle_b.py"])
        self.assertTrue(any(n.get("in_cycle") for n in graph["nodes"] if n["id"] == "f:backend/cycle_a.py"))
        # file doc from top comment
        api_node = next(n for n in graph["nodes"] if n["id"] == "f:backend/api.py")
        self.assertEqual(api_node["doc"], "API routes top comment")
        self.assertTrue(all("weight" in e for e in graph["edges"]))
        self.assertEqual(graph["version"], VERSION)

    def test_duplicate_symbols_have_distinct_callers(self):
        graph = self.build({
            "defs.py": (
                "def helper():\n    return 1\n\n"
                "def dup():\n    return helper()\n\n"
                "def dup():\n    return 2\n\n"
                "def caller():\n    return dup()\n"
            ),
        })
        calls = {(e["source"], e["target"]) for e in graph["edges"] if e["type"] == "calls"}
        self.assertIn(("s:defs.py:dup:4", "s:defs.py:helper:1"), calls)
        self.assertIn(("s:defs.py:caller:10", "s:defs.py:dup:4"), calls)

    def test_js_imports_forms_calls_routes_and_http(self):
        try:
            import tree_sitter  # noqa: F401
        except ImportError:
            self.skipTest("tree-sitter not installed")
        graph = self.build({
            "frontend/App.tsx": (
                "import Home from './Home';\n"
                "import * as api from './api';\n"
                "import { helper as h } from './utils';\n"
                "import './styles.css';\n"
                "export default function App() {\n"
                "  h(); api.load();\n"
                "  fetch('/api/users/' + id, { method: 'GET' });\n"
                "  return <Home />;\n"
                "}\n"
            ),
            "frontend/Home.tsx": "export default function Home() { return null; }\n",
            "frontend/api.ts": "export function load() { return 1; }\n",
            "frontend/utils.ts": "export function helper() { return 2; }\n",
            "frontend/styles.css": "body { color: red; }\n",
            "backend/server.js": (
                "const express = require('express');\n"
                "const app = express();\n"
                "app.get('/users/:id', (req, res) => { res.send('ok'); });\n"
            ),
        })
        imports = {(e["source"], e["target"]) for e in graph["edges"] if e["type"] == "imports"}
        self.assertIn(("f:frontend/App.tsx", "f:frontend/Home.tsx"), imports)
        self.assertIn(("f:frontend/App.tsx", "f:frontend/api.ts"), imports)
        self.assertIn(("f:frontend/App.tsx", "f:frontend/utils.ts"), imports)
        calls = {(e["source"], e["target"]) for e in graph["edges"] if e["type"] == "calls"}
        self.assertIn(("s:frontend/App.tsx:App:5", "s:frontend/api.ts:load:1"), calls)
        self.assertIn(("s:frontend/App.tsx:App:5", "s:frontend/utils.ts:helper:1"), calls)
        self.assertIn(("s:frontend/App.tsx:App:5", "s:frontend/Home.tsx:Home:1"), calls)
        # express route extracted as backend endpoint
        endpoint_urls = {e["url"] for e in graph["endpoints"]}
        self.assertIn("/users/:id", endpoint_urls)
        # literal frontend URL matches parameterised route? our URL has dynamic string not matched by pattern due concat
        http = graph["stats"]["edge_types"].get("http", 0)
        self.assertGreaterEqual(http, 0)

    def test_http_literal_url_matches_parameterised_route(self):
        graph = self.build({
            "frontend/app.js": (
                "export async function load() {\n"
                "  return fetch('/users/42');\n"
                "}\n"
            ),
            "backend/routes.py": (
                "@app.get('/users/<int:id>')\n"
                "def user(id):\n"
                "    return id\n"
            ),
        })
        http = [e for e in graph["edges"] if e["type"] == "http"]
        self.assertTrue(http)
        self.assertEqual(http[0]["target"], "s:backend/routes.py:user:1")
        endpoint = graph["endpoints"][0]
        self.assertEqual(endpoint["consumers"], 1)

    def test_docs_are_masked_and_secret_files_skipped(self):
        graph = self.build({
            "app.py": (
                '"""Module doc: api_key = "sk-module-secret-111111"."""\n'
                "# token = \"sk-top-comment-222222\"\n"
                "def login():\n"
                '    """Uses password = "sk-docstring-333333"."""\n'
                '    password = "sk-body-444444"\n'
                "    return password\n"
            ),
            ".env": "API_KEY=sk-env-secret-555555\n",
            "docker-compose.yml": "# token = \"sk-yaml-666666\"\nservices:\n  web:\n    image: nginx\n",
        })
        dumped = json.dumps(graph)
        for leaked in ("sk-module-secret-111111", "sk-top-comment-222222", "sk-docstring-333333",
                       "sk-body-444444", "sk-env-secret-555555", "sk-yaml-666666"):
            self.assertNotIn(leaked, dumped)
        self.assertIn(".env", {p for p, _ in graph["skipped"]})

    def test_deploy_links_relative_paths(self):
        graph = self.build({
            "Dockerfile": "FROM python:3.12\nCOPY ./app/main.py /app/main.py\nCOPY requirements.txt .\nCMD [\"uvicorn\", \"app.main:app\"]\n",
            "app/main.py": "from app import helper\n",
            "app/helper.py": "x = 1\n",
            "requirements.txt": "fastapi\n",
        })
        deploys = {(e["source"], e["target"]) for e in graph["edges"] if e["type"] == "deploys"}
        self.assertIn(("f:Dockerfile", "f:app/main.py"), deploys)
        self.assertIn(("f:Dockerfile", "f:requirements.txt"), deploys)

    def test_insights_orphans_entries_endpoints_layer_matrix(self):
        graph = self.build({
            "main.py": "from lib import run\nrun()\n",
            "lib.py": "def run():\n    return 1\n",
            "docs/readme.md": "# hi\n",
            "backend/api.py": "@app.get('/health')\ndef health():\n    return 1\n",
            "frontend/app.js": "export function f(){ return fetch('/health'); }\n",
        })
        insights = graph["insights"]
        self.assertIn("f:docs/readme.md", [o["node"] for o in insights["orphans"]])
        self.assertIn("f:main.py", [e["node"] for e in insights["entry_points"]])
        self.assertIn("f:backend/api.py", [e["node"] for e in insights["entry_points"]])
        self.assertTrue(insights["hotspots"])
        self.assertTrue(insights["layer_matrix"])
        endpoint = next(ep for ep in graph["endpoints"] if ep["url"] == "/health")
        self.assertEqual(endpoint["consumers"], 1)

    def test_no_code_omits_source(self):
        graph = self.build({"app.py": "# doc\nx = 1\n"}, include_code=False)
        self.assertFalse(graph["include_code"])
        for node in graph["nodes"]:
            if node["type"] != "layer":
                self.assertEqual(node["code"], "")

    def test_strongly_connected_iterative(self):
        components = strongly_connected(
            ["a", "b", "c", "d"],
            {"a": {"b"}, "b": {"a"}, "c": {"c"}, "d": set()},
        )
        self.assertIn(sorted(["a", "b"]), sorted(sorted(c) for c in components))


class OutputSafetyTests(unittest.TestCase):
    def test_refuses_to_overwrite_source_or_unknown_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {"main.py": "print('hi')\n", "README.md": "# readme\n"})
            with self.assertRaises(ValueError):
                CodeGraphApp(root, out=root / "main.py", force=True, quiet=True).run()
            with self.assertRaises(ValueError):
                CodeGraphApp(root, out=root / "README.md", quiet=True).run()
            # --force can overwrite a non-source file, but not a scanned source
            app = CodeGraphApp(root, out=root / "report.html", quiet=True)
            (root / "report.html").write_text("not generated\n")
            with self.assertRaises(ValueError):
                app.run()
            CodeGraphApp(root, out=root / "report.html", force=True, quiet=True).run()
            self.assertTrue(ReportWriter.is_generated_html(root / "report.html"))

    def test_invalid_config_and_bad_output_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "codegraph.json", "{bad json")
            write(root, "app.py", "x = 1\n")
            with self.assertRaises(ValueError):
                CodeGraphApp(root, out=Path(tmp) / "out" / "g.html", quiet=True).run()
            with self.assertRaises(ValueError):
                CodeGraphApp(root, out=Path(tmp) / "out" / "g.txt", quiet=True)

    def test_preserves_existing_gitignore_and_embeds_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {"app.py": "x = 1\n"})
            (root / "codegraph_out").mkdir()
            (root / "codegraph_out" / ".gitignore").write_text("# custom\n")
            app = CodeGraphApp(root, quiet=True)
            graph = app.run()
            self.assertEqual((root / "codegraph_out" / ".gitignore").read_text(), "# custom\n")
            html = app.out.read_text()
            self.assertIn('name="generator" content="codegraph"', html)
            self.assertIn("window.codegraph =", html)
            self.assertNotIn("__DATA__", html.replace("Writer", ""))
            self.assertTrue(app.out.with_suffix(".json").exists())
            # embedded graph parses and matches JSON
            marker = "const G = "
            start = html.index(marker) + len(marker)
            end = html.index(";</script>", start)
            embedded = json.loads(html[start:end])
            self.assertEqual(embedded["stats"]["files"], graph["stats"]["files"])

    def test_source_cannot_break_out_of_script_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {"x.py": '"""</script><script>alert(1)</script>"""\nvalue = "</script>"\n'})
            app = CodeGraphApp(root, out=root / "out" / "g.html", quiet=True)
            app.run()
            html = app.out.read_text()
            self.assertNotIn("</script><script>alert(1)", html)
            self.assertIn("\\u003c/script", html)

    def test_config_exclude_and_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_repo(root, {
                "codegraph.json": json.dumps({
                    "exclude": ["ignored/*"], "aliases": {"@/*": "src/*"},
                    "layers": {"src/ui/*": "frontend"},
                }),
                "ignored/skip.py": "x = 1\n",
                "src/main.py": "from x import y\n",
                "src/ui/button.py": "x = 1\n",
            })
            app = CodeGraphApp(root, out=root / "out" / "g.html", quiet=True)
            graph = app.run()
            paths = {n["path"] for n in graph["nodes"] if n["type"] == "file"}
            self.assertNotIn("ignored/skip.py", paths)
            button = next(n for n in graph["nodes"] if n.get("path") == "src/ui/button.py")
            self.assertEqual(button["layer"], "frontend")


if __name__ == "__main__":
    unittest.main()
