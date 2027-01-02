import ast

from ..config import HTTP_VERBS
from ..models import Symbol
from .base import BaseParser


class PythonParser(BaseParser):
    def parse(self, source):
        tree = ast.parse(source.text)
        self.visit(tree, source)
        self.collect_imports(tree, source)
        source.doc = ast.get_docstring(tree) or ""
        source.parser = "python-ast"

    def visit(self, node, source, parent=None, parent_kind=None):
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.visit(child, source, parent, parent_kind)
                continue

            # include decorators in the line range
            start = min([child.lineno] + [d.lineno for d in child.decorator_list])
            name = f"{parent}.{child.name}" if parent else child.name
            is_class = isinstance(child, ast.ClassDef)
            if is_class:
                kind = "class"
            elif parent_kind == "class":
                kind = "method"
            else:
                kind = "function"

            source.symbols.append(Symbol(
                name=name,
                kind=kind,
                start=start,
                end=child.end_lineno,
                doc=(ast.get_docstring(child) or self.leading_comment(source.lines, start)).strip(),
                parent=parent,
                calls=[] if is_class else self.get_calls(child),
                routes=self.get_routes(child),
            ))
            self.visit(child, source, name, kind)

    def collect_imports(self, tree, source):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    # `import a.b` binds the name `a`, not `a.b`
                    local = alias.asname or alias.name.split(".")[0]
                    source.imports.append((alias.name, None, local))
            elif isinstance(node, ast.ImportFrom):
                module = "." * node.level + (node.module or "")
                for alias in node.names:
                    source.imports.append((module, alias.name, alias.asname or alias.name))

    @staticmethod
    def dotted_name(node):
        # turns a.b.c in the AST back into a string
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return ""
        parts.append(node.id)
        return ".".join(reversed(parts))

    def get_calls(self, func_node):
        # nested functions get their own node, so don't count their calls here
        calls = set()
        stack = list(ast.iter_child_nodes(func_node))
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(node, ast.Call) and self.dotted_name(node.func):
                calls.add(self.dotted_name(node.func))
            stack.extend(ast.iter_child_nodes(node))
        return sorted(calls)

    def get_routes(self, func_node):
        routes = []
        for dec in func_node.decorator_list:
            if not (isinstance(dec, ast.Call) and dec.args and isinstance(dec.args[0], ast.Constant)):
                continue
            verb = self.dotted_name(dec.func).split(".")[-1].lower()
            url = str(dec.args[0].value)
            if verb == "route":
                methods = self.decorator_methods(dec)
                if methods:
                    routes.extend([[m.upper(), url] for m in methods])
                else:
                    routes.append(["ANY", url])
            elif verb in HTTP_VERBS:
                routes.append([verb.upper(), url])
        return routes

    @staticmethod
    def decorator_methods(dec):
        for kw in dec.keywords:
            if kw.arg != "methods" or not isinstance(kw.value, (ast.List, ast.Tuple, ast.Set)):
                continue
            values = []
            for element in kw.value.elts:
                if isinstance(element, ast.Constant) and isinstance(element.value, str):
                    values.append(element.value)
            if values:
                return values
        return []
