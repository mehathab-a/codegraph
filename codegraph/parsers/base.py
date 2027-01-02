"""Common parent for all parsers."""
from abc import ABC, abstractmethod


DEFAULT_MARKERS = ("#", "//", "/*", "*", "--")


class BaseParser(ABC):
    @abstractmethod
    def parse(self, source):
        """Fill in source.symbols, source.imports and source.parser."""

    @staticmethod
    def leading_comment(lines, start, markers=DEFAULT_MARKERS):
        """Comment block right above a line, used when there's no docstring."""
        comments = []
        i = start - 2
        while i >= 0 and lines[i].strip().startswith(markers):
            comments.append(lines[i].strip().lstrip("#/*- ").rstrip("*/ "))
            i -= 1
        comments.reverse()
        return " ".join(c for c in comments if c)

    @staticmethod
    def top_comment(lines, markers=DEFAULT_MARKERS):
        """Comment block at the top of a file, used as the file description."""
        comments = []
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#!"):
                if comments:
                    break
                continue
            if stripped.startswith(markers) or stripped.startswith(("//", "/*", "*")):
                comments.append(stripped.lstrip("#/*- ").rstrip("*/ "))
            else:
                break
        return " ".join(c for c in comments if c)
