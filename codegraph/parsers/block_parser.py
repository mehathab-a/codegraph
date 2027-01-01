"""Rough parser for Dockerfile, terraform, yaml and sql."""
import re
from pathlib import Path

from ..models import Symbol
from .base import BaseParser


class BlockParser(BaseParser):
    def parse(self, source):
        name = Path(source.path).name.lower()
        blocks = []  # (line number, name, kind)
        section = None
        for number, line in enumerate(source.lines, 1):
            top_level = re.match(r"([\w.-]+):", line)
            if top_level:
                section = top_level[1]
            match = self.match_block(line, name, source.ext, section)
            if match:
                blocks.append((number, *match))

        for i, (start, block_name, kind) in enumerate(blocks):
            # a block runs until the next one starts
            end = blocks[i + 1][0] - 1 if i + 1 < len(blocks) else len(source.lines)
            doc = self.leading_comment(source.lines, start, ("#", "--", "//"))
            source.symbols.append(Symbol(block_name, kind, start, end, doc=doc.strip()))

        if source.symbols:
            source.parser = "block-scan"

    @staticmethod
    def match_block(line, name, ext, section):
        """Returns (block name, kind) if a new block starts on this line."""
        if name.startswith("dockerfile") or ext == ".dockerfile":
            m = re.match(r"\s*FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line, re.IGNORECASE)
            if m:
                return f"stage {m[2] or m[1]}", "stage"

        elif ext == ".tf":
            m = re.match(r'(resource|module|data|variable|output|provider)\s+"([^"]+)"(?:\s+"([^"]+)")?', line)
            if m:
                return ".".join(g for g in m.groups() if g), "resource"

        elif ext in (".yml", ".yaml"):
            m = re.match(r"  ([\w.-]+):\s*$", line)
            if m and section in ("jobs", "services"):
                return f"{section[:-1]} {m[1]}", section[:-1]
            m = re.match(r"kind:\s*(\w+)", line)
            if m:
                return f"k8s {m[1]}", "k8s"

        elif ext == ".sql":
            pattern = (r"\s*CREATE\s+(?:OR\s+REPLACE\s+)?(TABLE|VIEW|FUNCTION|PROCEDURE)\s+"
                       r"(?:IF\s+NOT\s+EXISTS\s+)?([\w.\"]+)")
            m = re.match(pattern, line, re.IGNORECASE)
            if m:
                return f"{m[1].lower()} {m[2]}", "sql"

        return None
