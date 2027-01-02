"""JS / TS / JSX / TSX using tree-sitter."""
import re

from ..config import HTTP_VERBS
from ..models import Symbol
from .base import BaseParser


ROUTE_RE = re.compile(
    r"""\b(?:app|router|server|fastify|api)\.(get|post|put|patch|delete|all)\s*\(\s*['"`]([^'"`]+)['"`]""",
    re.IGNORECASE,
)
NEST_ROUTE_RE = re.compile(
    r"""@(Get|Post|Put|Patch|Delete)\(\s*['"`]?([^'"`)]*)['"`]?\s*\)""",
    re.IGNORECASE,
)
STRING_RE = re.compile(r"""^['"`](.*)['"`]$""", re.DOTALL)


class JavaScriptParser(BaseParser):
    def __init__(self, tree_sitter_parser):
        self.parser = tree_sitter_parser

    @classmethod
    def for_extension(cls, ext):
        """Returns None if tree-sitter isn't installed."""
        try:
            from tree_sitter import Language, Parser

            if ext in (".ts", ".tsx"):
                import tree_sitter_typescript as ts
                language = ts.language_tsx() if ext == ".tsx" else ts.language_typescript()
            else:
                import tree_sitter_javascript as js
                language = js.language()
            return cls(Parser(Language(language)))
        except (ImportError, AttributeError):
            return None

    def parse(self, source):
        tree = self.parser.parse(source.text.encode())
        self.walk(tree.root_node, source)
        self.collect_imports(tree.root_node, source)
        self.collect_routes(source)
        self.collect_default_export(source)
        source.parser = "tree-sitter (syntax errors)" if tree.root_node.has_error else "tree-sitter"

    def walk(self, node, source, parent=None, current=None):
        name, kind = self.definition(node)
        if name:
            full_name = f"{parent}.{name}" if parent else name
            start = node.start_point[0] + 1
            current = Symbol(full_name, kind, start, node.end_point[0] + 1,
                             doc=self.leading_comment(source.lines, start).strip(), parent=parent)
            source.symbols.append(current)
            parent = full_name

        if current is not None:
            self.record_call(node, current)

        for child in node.children:
            self.walk(child, source, parent, current)

    def record_call(self, node, symbol):
        if node.type == "call_expression":
            callee = self.text_of(node.child_by_field_name("function"))
            if re.fullmatch(r"[\w$.]+", callee):
                symbol.calls.append(callee)
        elif node.type == "new_expression":
            callee = self.text_of(node.child_by_field_name("constructor"))
            if re.fullmatch(r"[\w$.]+", callee):
                symbol.calls.append(callee)
        elif node.type in ("jsx_opening_element", "jsx_self_closing_element"):
            # <MyComponent /> counts as a call
            tag = self.text_of(node.child_by_field_name("name"))
            if tag[:1].isupper():
                symbol.calls.append(tag)

    @staticmethod
    def text_of(node):
        return node.text.decode("utf-8", "replace") if node else ""

    def definition(self, node):
        """Returns (name, kind) if this node defines something, else (None, None)."""
        if node.type == "function_declaration" or node.type == "generator_function_declaration":
            return self.text_of(node.child_by_field_name("name")), "function"
        if node.type == "method_definition":
            return self.text_of(node.child_by_field_name("name")), "method"
        if node.type == "class_declaration":
            return self.text_of(node.child_by_field_name("name")), "class"
        if node.type == "interface_declaration":
            return self.text_of(node.child_by_field_name("name")), "interface"
        if node.type == "enum_declaration":
            return self.text_of(node.child_by_field_name("name")), "enum"
        if node.type == "type_alias_declaration":
            return self.text_of(node.child_by_field_name("name")), "type"
        if node.type == "variable_declarator":
            value = node.child_by_field_name("value")
            if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                return self.text_of(node.child_by_field_name("name")), "function"
        if node.type == "field_definition":
            value = node.child_by_field_name("value")
            if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                return self.text_of(node.child_by_field_name("property")), "method"
        return None, None

    @staticmethod
    def strip_string(text):
        text = text.strip()
        match = STRING_RE.match(text)
        return match[1] if match else text

    def collect_imports(self, root, source):
        seen = set()

        def add(module, name, alias):
            if not module:
                return
            key = (module, name, alias)
            if key not in seen:
                seen.add(key)
                source.imports.append(key)

        stack = [root]
        while stack:
            node = stack.pop()
            if node.type == "import_statement":
                module = self.strip_string(self.text_of(node.child_by_field_name("source")))
                clause = [c for c in node.children
                          if c.type not in ("import", "string", ";", "comment")]
                parsed = self.parse_import_clause(clause)
                if not parsed and node.child_by_field_name("source") is not None:
                    # side-effect import: import "./styles.css"
                    add(module, None, None)
                for name, alias in parsed:
                    add(module, name, alias)
                if parsed:
                    add(module, None, None)  # file-level dependency
            elif node.type == "export_statement":
                source_node = node.child_by_field_name("source")
                if source_node is not None:
                    module = self.strip_string(self.text_of(source_node))
                    add(module, None, None)
            elif node.type == "variable_declarator":
                value = node.child_by_field_name("value")
                if value is not None and value.type == "call_expression":
                    fn = self.text_of(value.child_by_field_name("function"))
                    if fn == "require":
                        module = self.require_argument(value)
                        local = self.text_of(node.child_by_field_name("name"))
                        add(module, "*", local or None)
            elif node.type == "call_expression":
                fn = self.text_of(node.child_by_field_name("function"))
                if fn == "require":
                    add(self.require_argument(node), None, None)
                elif fn in ("import", "require.resolve"):
                    add(self.require_argument(node), None, None)
            stack.extend(node.children)

    def parse_import_clause(self, nodes):
        results = []
        for node in nodes:
            if node.type == "import_clause":
                for child in node.children:
                    if child.type == "identifier":
                        results.append(("default", self.text_of(child)))
                    elif child.type == "namespace_import":
                        alias = next((self.text_of(c) for c in child.children if c.type == "identifier"), None)
                        if alias:
                            results.append(("*", alias))
                    elif child.type == "named_imports":
                        for spec in child.children:
                            if spec.type != "import_specifier":
                                continue
                            original = self.text_of(spec.child_by_field_name("name"))
                            alias = self.text_of(spec.child_by_field_name("alias")) or original
                            text = self.text_of(spec).lstrip()
                            if text.startswith("type "):
                                original = original.replace("type ", "")
                            results.append((original, alias))
        return results

    def require_argument(self, call):
        args = call.child_by_field_name("arguments")
        if args is None:
            for child in call.children:
                if child.type == "arguments":
                    args = child
                    break
        if args is None:
            return ""
        for child in args.children:
            if child.type in ("string", "template_string"):
                return self.strip_string(self.text_of(child))
        return ""

    def collect_routes(self, source):
        if source.layer in ("frontend", "tests", "docs", "deployment"):
            return
        patterns = []
        for match in ROUTE_RE.finditer(source.text):
            method = match.group(1).upper()
            if method == "ALL":
                method = "ANY"
            patterns.append((match.start(), method, match.group(2)))
        for match in NEST_ROUTE_RE.finditer(source.text):
            patterns.append((match.start(), match.group(1).upper(), match.group(2) or "/"))
        for position, method, url in patterns:
            line = source.text.count("\n", 0, position) + 1
            owners = [s for s in source.symbols if s.start <= line <= s.end]
            if owners:
                owner = min(owners, key=lambda s: s.end - s.start)
                owner.routes.append([method, url])
            else:
                source.routes.append([method, url])

    @staticmethod
    def collect_default_export(source):
        match = re.search(
            r"export\s+default\s+(?:(?:async\s+)?function\*?\s+([\w$]+)|class\s+([\w$]+)|([\w$]+))",
            source.text,
        )
        if match:
            source.default_export = next(g for g in match.groups() if g)
