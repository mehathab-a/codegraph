"""Builds the nodes, edges, metrics and insights."""
from collections import Counter, defaultdict
from pathlib import Path

from .config import ENTRY_NAMES, JS_EXTS, SECRET_RE, VERSION
from .linkers import DeployLinker, EdgeSet, HttpLinker, ImportCallLinker
from .parsers.base import BaseParser
from .redact import mask_secrets
from .resolver import ImportResolver


class GraphBuilder:
    def __init__(self, files, repo_name, include_code=True, aliases=None):
        self.files = files  # path -> SourceFile
        self.repo_name = repo_name
        self.include_code = include_code
        self.aliases = aliases
        self.nodes = []
        self.edges = EdgeSet()
        self.symbol_ids = defaultdict(dict)
        self.routes = []  # (method, normalised url, node id)
        self.endpoints = []  # raw endpoint records

    def build(self, skipped):
        for source in self.files.values():
            self.add_file(source)
        self.add_edges()
        self.add_layers()
        self.add_endpoint_consumers()

        totals = Counter()
        for node in self.nodes:
            if node["type"] == "file":
                totals.update(node["stats"])

        edge_list = self.edge_list()
        self.add_metrics(edge_list)
        insights = self.build_insights(edge_list)
        stats = self.build_stats(edge_list)
        self.add_node_flags(insights)

        return {
            "generator": "codegraph",
            "version": VERSION,
            "repo": self.repo_name,
            "nodes": self.nodes,
            "edges": edge_list,
            "totals": dict(totals),
            "include_code": self.include_code,
            "stats": stats,
            "insights": insights,
            "endpoints": self.endpoints,
            "skipped": skipped,
            "parsers": dict(Counter(f.parser for f in self.files.values())),
        }

    def add_file(self, source):
        file_id = "f:" + source.path
        stats = self.count_lines(source.lines, source.ext)

        covered = set()
        for symbol in source.symbols:
            covered.update(range(symbol.start, symbol.end + 1))

        doc = source.doc or BaseParser.top_comment(source.lines)
        self.nodes.append({
            "id": file_id, "parent": "L:" + source.layer, "label": source.path,
            "type": "file", "layer": source.layer, "ext": source.ext,
            "doc": mask_secrets(doc),
            "path": source.path, "start": 1, "end": stats["total"],
            "parser": source.parser, "stats": stats,
            "module_lines": stats["total"] - len(covered),
            "symbol_count": len(source.symbols),
            "routes": [list(r) for r in source.routes],
            "code": self.clean_code(source.lines),
        })
        for method, url in source.routes:
            self.routes.append((method, HttpLinker.normalise(url), file_id))
            self.endpoints.append({
                "method": method, "url": url, "node": file_id,
                "path": source.path, "label": source.path,
            })
        for symbol in source.symbols:
            self.add_symbol(source, file_id, symbol)

    def add_symbol(self, source, file_id, symbol):
        node_id = f"s:{source.path}:{symbol.name}:{symbol.start}"
        parent_symbol = None
        if symbol.parent:
            candidate = self.symbol_ids[source.path].get(symbol.parent)
            if candidate and candidate != node_id:
                parent_symbol = candidate
        self.symbol_ids[source.path].setdefault(symbol.name, node_id)
        self.nodes.append({
            "id": node_id, "parent": file_id, "label": symbol.name,
            "type": symbol.kind, "layer": source.layer, "ext": source.ext,
            "doc": mask_secrets(symbol.doc),
            "path": source.path, "start": symbol.start, "end": symbol.end,
            "parent_symbol": parent_symbol,
            "routes": symbol.routes,
            "code": self.clean_code(source.lines[symbol.start - 1:symbol.end]),
        })
        for method, url in symbol.routes:
            self.routes.append((method, HttpLinker.normalise(url), node_id))
            self.endpoints.append({
                "method": method, "url": url, "node": node_id,
                "path": source.path, "label": symbol.name,
            })

    def add_edges(self):
        resolver = ImportResolver(self.files, self.aliases)
        shared = (self.files, resolver, self.symbol_ids)
        linkers = [ImportCallLinker(*shared), HttpLinker(*shared, self.routes), DeployLinker(*shared)]
        for linker in linkers:
            linker.link(self.edges)

    def add_layers(self):
        layer_stats = defaultdict(lambda: {"files": 0, "symbols": 0, "lines": 0})
        for source in self.files.values():
            entry = layer_stats[source.layer]
            entry["files"] += 1
            entry["symbols"] += len(source.symbols)
            entry["lines"] += len(source.lines)

        # layers go first so the viewer has parents before children
        for layer in sorted(layer_stats):
            stats = layer_stats[layer]
            self.nodes.insert(0, {
                "id": "L:" + layer, "label": layer.upper(), "type": "layer",
                "layer": layer, "files": stats["files"],
                "symbols": stats["symbols"], "lines": stats["lines"],
            })

    def edge_list(self):
        return [
            {"source": s, "target": t, "type": k, "weight": w}
            for (s, t, k), w in sorted(self.edges.items())
        ]

    def add_endpoint_consumers(self):
        inbound = Counter()
        for (source, target, kind), _ in self.edges.items():
            if kind == "http":
                inbound[target] += 1
        for endpoint in self.endpoints:
            endpoint["consumers"] = inbound.get(endpoint["node"], 0)

    def add_metrics(self, edge_list):
        by_id = {n["id"]: n for n in self.nodes}
        for node in self.nodes:
            node["fan_in"] = 0
            node["fan_out"] = 0
        for edge in edge_list:
            source = by_id.get(edge["source"])
            target = by_id.get(edge["target"])
            if source:
                source["fan_out"] += 1
            if target:
                target["fan_in"] += 1

    def add_node_flags(self, insights):
        by_id = {n["id"]: n for n in self.nodes}
        for group in insights["cycles"]:
            for path in group["files"]:
                node = by_id.get("f:" + path)
                if node:
                    node["in_cycle"] = True
        for item in insights["hotspots"]:
            node = by_id.get(item["node"])
            if node:
                node["is_hotspot"] = True
        for item in insights["entry_points"]:
            node = by_id.get(item["node"])
            if node:
                node["is_entry"] = True
        for item in insights["orphans"]:
            node = by_id.get(item["node"])
            if node:
                node["is_orphan"] = True

    def build_stats(self, edge_list):
        files = [n for n in self.nodes if n["type"] == "file"]
        symbols = [n for n in self.nodes if n["type"] not in ("file", "layer")]
        layers = {}
        for source in self.files.values():
            entry = layers.setdefault(source.layer, {
                "files": 0, "symbols": 0, "lines": 0, "code": 0,
            })
            entry["files"] += 1
            entry["symbols"] += len(source.symbols)
            entry["lines"] += len(source.lines)
            entry["code"] += self.count_lines(source.lines, source.ext)["code"]
        return {
            "files": len(files),
            "symbols": len(symbols),
            "lines": sum(n["stats"]["total"] for n in files),
            "code_lines": sum(n["stats"]["code"] for n in files),
            "edges": len(edge_list),
            "layers": layers,
            "edge_types": dict(Counter(e["type"] for e in edge_list)),
            "kinds": dict(Counter(n["type"] for n in symbols)),
            "extensions": dict(Counter(n["ext"] for n in files)),
        }

    def build_insights(self, edge_list):
        by_id = {n["id"]: n for n in self.nodes}
        file_nodes = [n for n in self.nodes if n["type"] == "file"]
        node_file = {}
        for node in self.nodes:
            if node["type"] == "file":
                node_file[node["id"]] = node["path"]
            elif node["type"] != "layer":
                node_file[node["id"]] = node["path"]

        # file-level dependency graph for cycle detection
        adjacency = defaultdict(set)
        reverse = defaultdict(set)
        file_edges = set()
        for edge in edge_list:
            if edge["type"] not in ("imports", "calls"):
                continue
            sfile = node_file.get(edge["source"])
            tfile = node_file.get(edge["target"])
            if not sfile or not tfile or sfile == tfile:
                continue
            if (sfile, tfile) in file_edges:
                continue
            file_edges.add((sfile, tfile))
            adjacency[sfile].add(tfile)
            reverse[tfile].add(sfile)

        cycles = []
        for component in strongly_connected(adjacency.keys(), adjacency):
            if len(component) > 1:
                cycles.append({"files": sorted(component), "size": len(component)})
        cycles.sort(key=lambda c: (-c["size"], c["files"][0]))

        # hotspots by direct connections
        ranked = sorted(
            (n for n in self.nodes if n["type"] != "layer"),
            key=lambda n: (-(n["fan_in"] + n["fan_out"]), n["fan_in"], n["label"]),
        )
        hotspots = [
            {
                "node": n["id"], "label": n["label"], "type": n["type"],
                "layer": n["layer"], "path": n["path"],
                "degree": n["fan_in"] + n["fan_out"],
                "fan_in": n["fan_in"], "fan_out": n["fan_out"],
            }
            for n in ranked if n["fan_in"] + n["fan_out"] > 0
        ][:10]

        # file-level inbound counts for entry points
        file_inbound = Counter()
        file_outbound = Counter()
        for sfile, tfile in file_edges:
            file_inbound[tfile] += 1
            file_outbound[sfile] += 1
        route_files = {ep["path"] for ep in self.endpoints}
        entries = []
        seen_entries = set()
        for node in file_nodes:
            path = node["path"]
            if path in route_files:
                reason = "exposes HTTP routes"
            elif Path(path).name in ENTRY_NAMES:
                reason = "entry filename"
            elif (node["layer"] not in ("tests", "docs", "config", "deployment", "other")
                  and file_inbound[path] == 0 and file_outbound[path] > 0):
                reason = "no incoming imports"
            else:
                continue
            if path in seen_entries:
                continue
            seen_entries.add(path)
            entries.append({
                "node": node["id"], "label": path, "reason": reason,
                "layer": node["layer"],
            })
        entries.sort(key=lambda e: (
            e["reason"] != "exposes HTTP routes",
            e["reason"] != "entry filename",
            e["label"],
        ))

        orphans = [
            {"node": n["id"], "label": n["label"], "layer": n["layer"]}
            for n in file_nodes
            if n["fan_in"] + n["fan_out"] == 0
        ]

        layer_matrix = defaultdict(dict)
        for edge in edge_list:
            source = by_id.get(edge["source"])
            target = by_id.get(edge["target"])
            if not source or not target:
                continue
            if source.get("layer") is None or target.get("layer") is None:
                continue
            row = layer_matrix[source["layer"]]
            row[target["layer"]] = row.get(target["layer"], 0) + edge["weight"]

        return {
            "cycles": cycles,
            "hotspots": hotspots,
            "entry_points": entries[:12],
            "orphans": orphans,
            "layer_matrix": {k: dict(sorted(v.items())) for k, v in sorted(layer_matrix.items())},
        }

    def clean_code(self, lines):
        if not self.include_code:
            return ""
        return mask_secrets("\n".join(lines))

    @staticmethod
    def count_lines(lines, ext):
        if ext in JS_EXTS or ext in (".go", ".java", ".rs", ".cs", ".ts", ".tsx"):
            markers = ("//", "/*", "*")
        elif ext == ".sql":
            markers = ("--",)
        elif ext in (".md", ".rst", ".txt"):
            markers = ()
        else:
            markers = ("#",)

        blank = sum(1 for line in lines if not line.strip())
        if markers:
            comment = sum(1 for line in lines if line.strip().startswith(markers))
        else:
            comment = 0
        return {"total": len(lines), "code": len(lines) - blank - comment,
                "comment": comment, "blank": blank}

    @staticmethod
    def mask_secrets(lines):
        return mask_secrets("\n".join(lines))


def strongly_connected(nodes, adjacency):
    """Iterative Kosaraju SCC so huge repos don't hit recursion limits."""
    seen = set()
    order = []
    for start in nodes:
        if start in seen:
            continue
        stack = [(start, iter(adjacency.get(start, ())))]
        seen.add(start)
        while stack:
            node, children = stack[-1]
            try:
                child = next(children)
            except StopIteration:
                order.append(node)
                stack.pop()
                continue
            if child not in seen:
                seen.add(child)
                stack.append((child, iter(adjacency.get(child, ()))))

    reverse = defaultdict(set)
    for node in adjacency:
        for child in adjacency[node]:
            reverse[child].add(node)

    assigned = set()
    components = []
    for start in reversed(order):
        if start in assigned:
            continue
        component = []
        stack = [start]
        assigned.add(start)
        while stack:
            node = stack.pop()
            component.append(node)
            for parent in reverse.get(node, ()):
                if parent not in assigned:
                    assigned.add(parent)
                    stack.append(parent)
        components.append(component)
    return components
