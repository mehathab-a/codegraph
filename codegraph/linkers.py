"""Each linker adds one type of edge between nodes."""
import re
from abc import ABC, abstractmethod

from .config import JS_EXTS, PY_EXTS


class EdgeLinker(ABC):
    def __init__(self, files, resolver, symbol_ids):
        self.files = files
        self.resolver = resolver
        self.symbol_ids = symbol_ids  # file -> symbol name -> node id

    @abstractmethod
    def link(self, edges):
        """Add (source, target, type) tuples to edges."""

class ImportCallLinker(EdgeLinker):
    def link(self, edges):
        for rel, source in self.files.items():
            imported = self.link_imports(rel, source, edges)
            self.link_calls(rel, source, imported, edges)

    def link_imports(self, rel, source, edges):
        imported = {}  # local name -> (file, original name)
        for module, name, alias in source.imports:
            target = self.resolver.resolve(rel, module, source.ext)

            # "from pkg import module" points at the module, not the package
            if name and source.ext in PY_EXTS:
                joined = module + ("" if module.endswith(".") else ".") + name
                submodule = self.resolver.resolve(rel, joined, source.ext)
                if submodule:
                    target, name = submodule, None

            if target and target != rel:
                edges.add(("f:" + rel, "f:" + target, "imports"))
                if alias:
                    imported[alias] = (target, name)
        return imported

    def link_calls(self, rel, source, imported, edges):
        for symbol in source.symbols:
            caller = self.symbol_ids[rel][symbol.name]
            for call in symbol.calls:
                target = self.find_target(call, symbol, rel, imported)
                if target and target != caller:
                    edges.add((caller, target, "calls"))

    def find_target(self, call, symbol, rel, imported):
        head, _, tail = call.partition(".")
        local = self.symbol_ids[rel]

        if head in ("self", "this") and symbol.parent:
            return local.get(f"{symbol.parent}.{tail}")

        if not tail:
            if head in local:
                return local[head]
            if head in imported:
                file, original = imported[head]
                return self.symbol_ids[file].get(original or head)
            return None

        if head in imported:
            file, original = imported[head]
            return self.symbol_ids[file].get(f"{original}.{tail}" if original else tail)
        if call in imported:
            file, original = imported[call]
            return self.symbol_ids[file].get(original or "")
        return None

class HttpLinker(EdgeLinker):
    """Matches fetch/axios URLs in the frontend to backend routes."""

    PATTERN = re.compile(
        r"""\b(fetch|(?:axios|api|client|http)\.(get|post|put|patch|delete)|axios)"""
        r"""\s*(?:<[^>]*>)?\(\s*([`'"])(.*?)\3"""
    )

    def __init__(self, files, resolver, symbol_ids, routes):
        super().__init__(files, resolver, symbol_ids)
        self.routes = routes  # (method, url, node id)

    def link(self, edges):
        for rel, source in self.files.items():
            if source.ext not in JS_EXTS:
                continue
            text = source.text
            for match in self.PATTERN.finditer(text):
                caller = self.owner_of(rel, source, text, match.start())
                method = self.method_of(match, text)
                url = self.normalise(match[4])
                for verb, route, target in self.routes:
                    # endswith handles prefixes like /api/v1
                    same_url = url == route or (route != "/" and url.endswith(route))
                    if verb in (method, "ANY") and same_url:
                        edges.add((caller, target, "http"))

    def method_of(self, match, text):
        if match[2]:
            return match[2].upper()
        # fetch("/x", {method: "POST"})
        options = re.match(r"[^)]{0,200}?method\s*:\s*['\"](\w+)", text[match.end():])
        return options[1].upper() if options else "GET"

    def owner_of(self, rel, source, text, position):
        # the innermost function containing the line owns the call
        line = text.count("\n", 0, position) + 1
        owners = [s for s in source.symbols if s.start <= line <= s.end]
        if not owners:
            return "f:" + rel
        owner = min(owners, key=lambda s: s.end - s.start)
        return self.symbol_ids[rel][owner.name]

    @staticmethod
    def normalise(url):
        url = re.sub(r"^https?://[^/]+|\$\{[^}]*(?:URL|BASE|HOST)[^}]*\}", "", url, flags=re.IGNORECASE)
        url = url.split("?")[0]
        url = re.sub(r"\$\{[^}]*\}|\{[^}]*\}|<[^>]*>|:\w+", "*", url)  # path params
        return "/" + url.strip("/")

class DeployLinker(EdgeLinker):
    """Links Dockerfiles and pipelines to the files they use."""

    def link(self, edges):
        for rel, source in self.files.items():
            if source.layer != "deployment":
                continue
            text = "\n".join(l for l in source.lines if not l.strip().startswith("#"))

            for other in self.files:
                if other != rel and re.search(rf"(?<![\w/-]){re.escape(other)}(?![\w-])", text):
                    edges.add(("f:" + rel, "f:" + other, "deploys"))

            # uvicorn app.main:app
            for module in re.findall(r"\b(?:uvicorn|gunicorn)[\"',\s]+(?:-\S+\s+)*([\w.]+):\w+", text):
                target = (self.resolver.resolve(rel, module, ".py")
                          or self.resolver.resolve("x", module, ".py"))
                if target:
                    edges.add(("f:" + rel, "f:" + target, "deploys"))
