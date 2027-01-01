"""Writes the HTML + JSON and prints a summary."""
import json
from collections import Counter
from pathlib import Path

from .config import JS_EXTS, PY_EXTS


class ReportWriter:
    TEMPLATE = Path(__file__).with_name("viewer.html")

    def __init__(self, out):
        self.out = out

    def write(self, graph):
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.with_suffix(".json").write_text(json.dumps(graph, indent=1), encoding="utf-8")

        # escape "<" so source code can't close the script tag
        data = json.dumps(graph).replace("<", "\\u003c")
        html = self.TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)
        self.out.write_text(html, encoding="utf-8")

    def summary(self, files, graph):
        totals = graph["totals"]
        print(f"{len(files)} files, {totals.get('total', 0)} lines "
              f"({totals.get('code', 0)} code / {totals.get('comment', 0)} comment / "
              f"{totals.get('blank', 0)} blank)")
        print("layers :", dict(Counter(f.layer for f in files.values())))
        print("parsers:", graph["parsers"])
        print("edges  :", dict(Counter(e["type"] for e in graph["edges"])))

        for path, reason in graph["skipped"]:
            print(f"skipped: {path} ({reason})")
        for path, source in files.items():
            if source.ext in PY_EXTS | JS_EXTS and source.parser not in ("python-ast", "tree-sitter"):
                print(f"WARNING not fully parsed: {path} [{source.parser}]")
        print(f"wrote {self.out} and {self.out.with_suffix('.json')}")
