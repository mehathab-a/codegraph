"""Writes the HTML + JSON and prints a summary."""
import json
from collections import Counter
from pathlib import Path

from .config import JS_EXTS, PY_EXTS


class ReportWriter:
    TEMPLATE = Path(__file__).with_name("viewer.html")
    VENDOR = Path(__file__).with_name("vendor")
    GENERATOR_META = '<meta name="generator" content="codegraph" />'

    def __init__(self, out):
        self.out = Path(out)

    @staticmethod
    def is_generated_html(path):
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:800]
        except OSError:
            return False
        return 'name="generator" content="codegraph"' in head or "const G = " in head

    @staticmethod
    def is_generated_json(path):
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:400]
        except OSError:
            return False
        return '"generator": "codegraph"' in head or '"repo"' in head and '"nodes"' in head

    @staticmethod
    def read_vendor(name):
        path = ReportWriter.VENDOR / name
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def render(self, graph):
        # escape "<" so source code can't close the script tag
        data = (json.dumps(graph)
                .replace("<", "\\u003c")
                .replace("\u2028", "\\u2028")
                .replace("\u2029", "\\u2029"))
        html = self.TEMPLATE.read_text(encoding="utf-8")
        html = html.replace("__LIB_CYTOSCAPE__", self.read_vendor("cytoscape.min.js"))
        html = html.replace("__LIB_DAGRE__", self.read_vendor("dagre.min.js"))
        html = html.replace("__LIB_CYTOSCAPE_DAGRE__", self.read_vendor("cytoscape-dagre.js"))
        app_js = Path(__file__).with_name("viewer.js").read_text(encoding="utf-8")
        html = html.replace("__APP_JS__", app_js)
        return html.replace("__DATA__", data)

    def write(self, graph):
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.with_suffix(".json").write_text(json.dumps(graph, indent=1), encoding="utf-8")
        self.out.write_text(self.render(graph), encoding="utf-8")

    def summary(self, files, graph):
        totals = graph["totals"]
        stats = graph.get("stats", {})
        insights = graph.get("insights", {})
        print(f"{len(files)} files, {totals.get('total', 0)} lines "
              f"({totals.get('code', 0)} code / {totals.get('comment', 0)} comment / "
              f"{totals.get('blank', 0)} blank)")
        print("layers :", dict(Counter(f.layer for f in files.values())))
        print("parsers:", graph["parsers"])
        print("edges  :", dict(Counter(e["type"] for e in graph["edges"])))
        print(f"insights: {len(insights.get('cycles', []))} cycle group(s), "
              f"{len(insights.get('orphans', []))} orphan file(s), "
              f"{len(graph.get('endpoints', []))} endpoint(s), "
              f"{len(insights.get('hotspots', []))} hotspot(s)")

        for path, reason in graph["skipped"]:
            print(f"skipped: {path} ({reason})")
        for path, source in files.items():
            if source.ext in PY_EXTS | JS_EXTS and source.parser not in ("python-ast", "tree-sitter"):
                print(f"WARNING not fully parsed: {path} [{source.parser}]")
            elif source.ext in {".go", ".java", ".rs", ".rb", ".php", ".cs", ".kt", ".c", ".cpp", ".h", ".swift"}:
                if source.parser == "file-level only":
                    print(f"WARNING unsupported language, file-level only: {path}")
        print(f"wrote {self.out} and {self.out.with_suffix('.json')}")
