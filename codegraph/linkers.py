"""Each linker adds one type of edge between nodes."""
import re
from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path

from .config import FE_EXTS, JS_EXTS, PY_EXTS


class EdgeSet:
    """Collects unique (source, target, type) edges and counts repeats."""

    def __init__(self):
        self._edges = {}

    def add(self, source, target, kind, weight=1):
        if source == target:
            return
        key = (source, target, kind)
        self._edges[key] = self._edges.get(key, 0) + weight

    def items(self):
        return self._edges.items()

    def __len__(self):
        return len(self._edges)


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
            imported, star_files = self.link_imports(rel, source, edges)
            self.link_calls(rel, source, imported, star_files, edges)

    def link_imports(self, rel, source, edges):
        imported = {}  # local name -> (file, original name / "default" / "*")
        star_files = []
        for module, name, alias in source.imports:
            target = self.resolver.resolve(rel, module, source.ext)

            # "from pkg import module" points at the module, not the package
            if name and name != "*" and source.ext in PY_EXTS:
                joined = module + ("" if module.endswith(".") else ".") + name
                submodule = self.resolver.resolve(rel, joined, source.ext)
                if submodule:
                    target, name = submodule, None

            if target and target != rel:
                edges.add("f:" + rel, "f:" + target, "imports")
            if not target:
                continue
            if name == "*":
                if source.ext in PY_EXTS:
                    star_files.append(target)
                elif alias:
                    imported[alias] = (target, "*")
            elif alias:
                imported[alias] = (target, name or "")
        return imported, star_files

    def link_calls(self, rel, source, imported, star_files, edges):
        for symbol in source.symbols:
            caller = f"s:{rel}:{symbol.name}:{symbol.start}"
            for call in symbol.calls:
                target = self.find_target(call, symbol, rel, source, imported, star_files)
                if target and target != caller:
                    edges.add(caller, target, "calls")

    def find_target(self, call, symbol, rel, source, imported, star_files):
        local = self.symbol_ids[rel]
        head, _, tail = call.partition(".")
        parts = call.split(".")

        if head in ("self", "this") and symbol.parent:
            if not tail:
                return local.get(f"{symbol.parent}.{head}")
            return local.get(f"{symbol.parent}.{tail}")

        if call in local:
            return local[call]

        if not tail:
            if head in local:
                return local[head]
            if head in imported:
                return self.resolve_imported(imported[head], None, head)
            for file in star_files:
                if head in self.symbol_ids.get(file, {}):
                    return self.symbol_ids[file][head]
            return None

        if head in local:
            target = local.get(f"{head}.{tail}")
            if target:
                return target

        if call in imported:
            return self.resolve_imported(imported[call], None, call)

        if head in imported:
            file, original = imported[head]
            target = self.resolve_imported((file, original), tail, head)
            if target:
                return target

        # `import a.b` then `a.b.func()` or `pkg.Class.method()`
        if source.ext in PY_EXTS and len(parts) >= 2:
            for cut in range(len(parts) - 1, 0, -1):
                module = ".".join(parts[:cut])
                target_file = self.resolver.resolve(rel, module, source.ext)
                if not target_file:
                    continue
                rest = ".".join(parts[cut:])
                target = self.symbol_ids.get(target_file, {}).get(rest)
                if target:
                    return target
        return None

    def resolve_imported(self, origin, tail, local_head):
        file, original = origin
        local_symbols = self.symbol_ids.get(file, {})
        if original == "*":
            return local_symbols.get(tail) if tail else None
        if original == "default":
            default_name = getattr(self.files.get(file), "default_export", "")
            if tail:
                if default_name:
                    return local_symbols.get(f"{default_name}.{tail}")
                return local_symbols.get(tail)
            if default_name:
                return local_symbols.get(default_name)
            return local_symbols.get(local_head)
        if not tail:
            return local_symbols.get(original) or local_symbols.get(local_head)
        qualified = f"{original}.{tail}" if original else tail
        target = local_symbols.get(qualified)
        if target:
            return target
        if original:
            # default-style local naming where the imported name differs
            return local_symbols.get(tail)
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
            if source.ext not in JS_EXTS | FE_EXTS:
                continue
            text = source.text
            for match in self.PATTERN.finditer(text):
                caller = self.owner_of(rel, source, text, match.start())
                method = self.method_of(match, text)
                url = self.normalise(match[4])
                for verb, route, target in self.routes:
                    if verb in (method, "ANY") and self.route_matches(url, route):
                        edges.add(caller, target, "http")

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
        return f"s:{rel}:{owner.name}:{owner.start}"

    @staticmethod
    def normalise(url):
        url = re.sub(r"^https?://[^/]+", "", url)
        url = re.sub(r"\$\{[^}]*(?:URL|BASE|HOST)[^}]*\}", "", url, flags=re.IGNORECASE)
        url = url.split("?")[0].split("#")[0]
        url = re.sub(r"\$\{[^}]*\}|\{[^}]*\}|<[^>]*>|:\w+", "*", url)  # path params
        return "/" + url.strip("/")

    @staticmethod
    def route_matches(url, route):
        route = route.split("?")[0].split("#")[0]
        if route in ("", "/"):
            return url == "/"
        segments = []
        for segment in route.strip("/").split("/"):
            if (segment == "*" or re.fullmatch(r":\w+", segment)
                    or re.fullmatch(r"<[^>]+>", segment)
                    or re.fullmatch(r"\{[^}]+\}", segment)):
                segments.append(r"[^/]+")
            else:
                segments.append(re.escape(segment))
        escaped = "/".join(segments)
        return bool(re.search(rf"(?:^|/){escaped}$", url))


class DeployLinker(EdgeLinker):
    """Links Dockerfiles and pipelines to the files they use."""

    PATH_RE = re.compile(r"""[A-Za-z0-9_.@$~+-][A-Za-z0-9_.@$~+/-]*""")

    def link(self, edges):
        alias_map = self.build_alias_map()
        for rel, source in self.files.items():
            if source.layer != "deployment":
                continue
            text = "\n".join(l for l in source.lines if not l.strip().startswith("#"))
            linked = set()
            for token in self.PATH_RE.findall(text):
                for candidate in self.token_variants(token):
                    target = alias_map.get(candidate)
                    if target and target != rel and target not in linked:
                        linked.add(target)
                        edges.add("f:" + rel, "f:" + target, "deploys")

            # uvicorn app.main:app
            for module in re.findall(r"\b(?:uvicorn|gunicorn)[\"',\s]+(?:-\S+\s+)*([\w.]+):\w+", text):
                target = (self.resolver.resolve(rel, module, ".py")
                          or self.resolver.resolve("x", module, ".py"))
                if target and target != rel:
                    edges.add("f:" + rel, "f:" + target, "deploys")

    def build_alias_map(self):
        names = Counter(Path(path).name for path in self.files)
        alias_map = {}
        for path in self.files:
            variants = {path, "./" + path, path.lower(), "./" + path.lower()}
            if names[Path(path).name] == 1:
                name = Path(path).name
                variants.update({name, "./" + name, name.lower(), "./" + name.lower()})
            for variant in variants:
                alias_map.setdefault(variant, path)
        return alias_map

    @staticmethod
    def token_variants(token):
        cleaned = token.lstrip("./") if token.startswith("./") else token
        yield token
        yield cleaned
        yield cleaned.lstrip("/")
        yield cleaned.rstrip("/")
        yield cleaned.lower()
