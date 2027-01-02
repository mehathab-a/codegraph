"""Turns an import string into a file in the repo."""
import os
from pathlib import Path

from .config import JS_EXTS


class ImportResolver:
    def __init__(self, files, aliases=None):
        self.files = files
        self.aliases = aliases or {}

    def resolve(self, source, module, ext):
        """Find which file in the repo an import points to. None means third party."""
        if not module:
            return None
        folder = Path(source).parent

        if ext in JS_EXTS:
            if module.startswith("."):
                stem = os.path.normpath(folder / module).replace(os.sep, "/")
            elif module.startswith(("@/", "~/")):
                stem = module[2:]
            else:
                mapped = self.apply_alias(module)
                if mapped is None:
                    return None
                stem = mapped
            candidates = [stem]
            candidates += [stem + e for e in sorted(JS_EXTS)]
            candidates += [f"{stem}/index{e}" for e in sorted(JS_EXTS)]
            # TypeScript often imports "./x.js" while the file is "./x.ts"
            for old, news in ((".js", (".ts", ".tsx")), (".jsx", (".tsx",)),
                              (".mjs", (".mts", ".ts")), (".cjs", (".cts", ".ts"))):
                if stem.endswith(old):
                    base = stem[:-len(old)]
                    candidates += [base + e for e in news]
            for alias, target in self.aliases.items():
                if module == alias or module.startswith(alias + "/"):
                    rest = module[len(alias):].lstrip("/")
                    stem = "/".join(p for p in (target.strip("/"), rest) if p)
                    candidates = [stem] + [stem + e for e in sorted(JS_EXTS)]
                    candidates += [f"{stem}/index{e}" for e in sorted(JS_EXTS)]
                    break
        else:
            mapped = self.apply_alias(module)
            if mapped:
                stem = mapped
                candidates = [stem + ".py", stem + "/__init__.py"]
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

    def apply_alias(self, module):
        """Resolve configured path aliases like `@app/*` or Python packages."""
        for alias, target in self.aliases.items():
            if alias.endswith("*"):
                prefix = alias[:-1]
                if module.startswith(prefix):
                    rest = module[len(prefix):]
                    return "/".join(p for p in (target.rstrip("/*"), rest.replace(".", "/")) if p)
            elif module == alias:
                return target
        return None
