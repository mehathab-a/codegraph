"""Common parent for all parsers."""
from abc import ABC, abstractmethod


class BaseParser(ABC):
    @abstractmethod
    def parse(self, source):
        """Fill in source.symbols, source.imports and source.parser."""

    @staticmethod
    def leading_comment(lines, start, markers=("#", "//", "/*", "*")):
        """Comment block right above a line, used when there's no docstring."""
        comments = []
        i = start - 2
        while i >= 0 and lines[i].strip().startswith(markers):
            comments.append(lines[i].strip().lstrip("#/* ").rstrip("*/ "))
            i -= 1
        comments.reverse()
        return " ".join(c for c in comments if c)
