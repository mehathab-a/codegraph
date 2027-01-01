"""Builds the nodes and edges."""
from collections import Counter, defaultdict

from .config import JS_EXTS, SECRET_RE
from .linkers import DeployLinker, HttpLinker, ImportCallLinker
from .parsers.base import BaseParser
from .resolver import ImportResolver


class GraphBuilder:
    def __init__(self, files, repo_name):
        self.files = files  # path -> SourceFile
        self.repo_name = repo_name
        self.nodes = []
        self.edges = set()
        self.symbol_ids = defaultdict(dict)
        self.routes = []

    def build(self, skipped):
        for source in self.files.values():
            self.add_file(source)
        self.add_edges()
        self.add_layers()

        totals = Counter()
        for node in self.nodes:
            if node["type"] == "file":
                totals.update(node["stats"])

        return {
            "repo": self.repo_name,
            "nodes": self.nodes,
            "edges": [{"source": s, "target": t, "type": k} for s, t, k in sorted(self.edges)],
            "totals": dict(totals),
            "skipped": skipped,
            "parsers": dict(Counter(f.parser for f in self.files.values())),
        }

    def add_file(self, source):
        file_id = "f:" + source.path
        stats = self.count_lines(source.lines, source.ext)

        covered = set()
        for symbol in source.symbols:
            covered.update(range(symbol.start, symbol.end + 1))

        self.nodes.append({
            "id": file_id, "parent": "L:" + source.layer, "label": source.path,
            "type": "file", "layer": source.layer,
            "doc": source.doc or BaseParser.leading_comment(source.lines, 1),
            "path": source.path, "start": 1, "end": stats["total"],
            "parser": source.parser, "stats": stats,
            "module_lines": stats["total"] - len(covered),
            "code": self.mask_secrets(source.lines),
        })
        for symbol in source.symbols:
            self.add_symbol(source, file_id, symbol)

    def add_symbol(self, source, file_id, symbol):
        node_id = f"s:{source.path}:{symbol.name}:{symbol.start}"
        self.symbol_ids[source.path][symbol.name] = node_id
        self.nodes.append({
            "id": node_id, "parent": file_id, "label": symbol.name,
            "type": symbol.kind, "layer": source.layer, "doc": symbol.doc,
            "path": source.path, "start": symbol.start, "end": symbol.end,
            "routes": symbol.routes,
            "code": self.mask_secrets(source.lines[symbol.start - 1:symbol.end]),
        })
        for method, url in symbol.routes:
            self.routes.append((method, HttpLinker.normalise(url), node_id))

    def add_edges(self):
        resolver = ImportResolver(self.files)
        shared = (self.files, resolver, self.symbol_ids)
        linkers = [ImportCallLinker(*shared), HttpLinker(*shared, self.routes), DeployLinker(*shared)]
        for linker in linkers:
            linker.link(self.edges)

    def add_layers(self):
        # layers go first so the viewer has parents before children
        for layer in sorted({f.layer for f in self.files.values()}):
            self.nodes.insert(0, {"id": "L:" + layer, "label": layer.upper(),
                                  "type": "layer", "layer": layer})

    @staticmethod
    def count_lines(lines, ext):
        if ext in JS_EXTS or ext in (".go", ".java", ".rs", ".cs"):
            markers = ("//", "/*", "*")
        elif ext == ".sql":
            markers = ("--",)
        else:
            markers = ("#",)

        blank = sum(1 for line in lines if not line.strip())
        comment = sum(1 for line in lines if line.strip().startswith(markers))
        return {"total": len(lines), "code": len(lines) - blank - comment,
                "comment": comment, "blank": blank}

    @staticmethod
    def mask_secrets(lines):
        return "\n".join(SECRET_RE.sub(r"\1***\3", line) for line in lines)
