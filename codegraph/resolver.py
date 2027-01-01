"""Turns an import string into a file in the repo."""
import os
from pathlib import Path

from .config import JS_EXTS


class ImportResolver:
    def __init__(self, files):
        self.files = files

    def resolve(self, source, module, ext):
        """Find which file in the repo an import points to. None means third party."""
        folder = Path(source).parent

        if ext in JS_EXTS:
            if module.startswith("."):
                stem = os.path.normpath(folder / module).replace(os.sep, "/")
            elif module.startswith(("@/", "~/")):
                stem = module[2:]
            else:
                return None
            candidates = [stem]
            candidates += [stem + e for e in JS_EXTS]
            candidates += [f"{stem}/index{e}" for e in JS_EXTS]
        else:
            level = len(module) - len(module.lstrip("."))
            name = module.lstrip(".")
            parts = name.split(".") if name else []
            if level:
                # relative import, walk up from the current folder
                for _ in range(level - 1):
                    folder = folder.parent
                parts = list(folder.parts) + parts
            stem = "/".join(parts)
            if not stem:
                return None
            candidates = [stem + ".py", stem + "/__init__.py"]

        for c in candidates:
            if c in self.files:
                return c

        # src/ layouts and monorepos: only accept if exactly one file matches
        for c in candidates:
            matches = [f for f in self.files if f.endswith("/" + c)]
            if len(matches) == 1:
                return matches[0]
        return None
