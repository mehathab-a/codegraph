"""JS / TS / JSX / TSX using tree-sitter."""
import re

from ..models import Symbol
from .base import BaseParser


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
        except ImportError:
            return None

    def parse(self, source):
        tree = self.parser.parse(source.text.encode())
        self.walk(tree.root_node, source)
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

        if node.type == "import_statement":
            source.imports.extend(self.imports_from(node))

        if current is not None:
            self.record_call(node, current)

        for child in node.children:
            self.walk(child, source, parent, current)

    def record_call(self, node, symbol):
        if node.type == "call_expression":
            callee = self.text_of(node.child_by_field_name("function"))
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
        if node.type in ("function_declaration", "generator_function_declaration", "method_definition"):
            return self.text_of(node.child_by_field_name("name")), "function"
        if node.type in ("class_declaration", "interface_declaration"):
            return self.text_of(node.child_by_field_name("name")), "class"
        if node.type == "variable_declarator":
            # const foo = () => {}
            value = node.child_by_field_name("value")
            if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                return self.text_of(node.child_by_field_name("name")), "function"
        return None, None

    def imports_from(self, node):
        module = self.text_of(node.child_by_field_name("source")).strip("\"'`")
        clause = self.text_of(node).split("from")[0].replace("import", "", 1)

        imports = []
        for item in re.findall(r"[\w$]+(?:\s+as\s+[\w$]+)?", clause):
            parts = re.split(r"\s+as\s+", item)
            imports.append((module, parts[0], parts[-1]))
        imports.append((module, None, None))  # the file level dependency
        return imports
