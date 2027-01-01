"""Picks the right parser for a file."""
from ..config import JS_EXTS, PY_EXTS
from .block_parser import BlockParser
from .js_parser import JavaScriptParser
from .python_parser import PythonParser


class ParserFactory:
    def get(self, ext):
        if ext in PY_EXTS:
            return PythonParser()
        if ext in JS_EXTS:
            return JavaScriptParser.for_extension(ext) or BlockParser()
        return BlockParser()

    def parse(self, source):
        try:
            self.get(source.ext).parse(source)
        except (SyntaxError, ValueError, RecursionError) as e:
            source.parser = f"parse failed: {type(e).__name__}"
