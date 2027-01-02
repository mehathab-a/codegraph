"""Decides which layer a file belongs to."""
import fnmatch
import re
from pathlib import Path

from .config import JS_EXTS, PY_EXTS


class LayerClassifier:
    """Overrides from codegraph.json win, then the rules below."""

    def __init__(self, overrides=None):
        self.overrides = overrides or {}

    def classify(self, path, text):
        for pattern, layer in self.overrides.items():
            if fnmatch.fnmatch(path, pattern):
                return layer

        lower = "/" + path.lower()
        name = lower.rsplit("/", 1)[1]
        ext = Path(lower).suffix

        # order matters here, first match wins
        if self.is_test(lower, name):
            return "tests"
        if self.is_deployment(lower, name, ext):
            return "deployment"
        if ext in (".md", ".rst", ".txt") and not name.startswith("requirements"):
            return "docs"

        if ext in (".jsx", ".tsx", ".vue", ".svelte", ".css", ".scss", ".html"):
            return "frontend"
        if self.in_folder(lower, ["frontend", "client", "web", "ui", "components", "pages", "hooks", "store", "styles"]):
            return "frontend"
        if ext in JS_EXTS and re.search(r"""from\s+['"]react['"]|from\s+['"]vue['"]""", text):
            return "frontend"

        if self.in_folder(lower, ["api", "routes", "routers", "controllers", "endpoints"]):
            return "api"
        route_decorator = r"^\s*@\w+\.(get|post|put|patch|delete|route|websocket)\("
        if ext in PY_EXTS and re.search(route_decorator, text, re.MULTILINE):
            return "api"
        route_pattern = r"""\b(?:app|router|server|fastify)\.(?:get|post|put|patch|delete)\s*\(\s*['"`][^'"`]+['"`]"""
        if ext in JS_EXTS and re.search(route_pattern, text, re.IGNORECASE):
            return "api"

        data_folders = ["db", "database", "models", "migrations", "schemas", "data", "etl", "pipelines"]
        if ext == ".sql" or self.in_folder(lower, data_folders):
            return "data"

        backend_exts = PY_EXTS | {".go", ".java", ".rs", ".cs", ".rb", ".php", ".kt"}
        if ext in backend_exts or self.in_folder(lower, ["backend", "server", "services"]):
            return "backend"

        if ext in (".json", ".yml", ".yaml", ".toml", ".ini", ".cfg") or name.startswith("requirements"):
            return "config"
        if ext in JS_EXTS:
            return "backend"
        return "other"

    @staticmethod
    def in_folder(path, folders):
        return any(f"/{folder}/" in path for folder in folders)

    def is_test(self, path, name):
        if self.in_folder(path, ["test", "tests", "__tests__", "e2e"]):
            return True
        return bool(re.search(r"(^test_|_test\.|\.test\.|\.spec\.)", name))

    def is_deployment(self, path, name, ext):
        if name.startswith(("dockerfile", "docker-compose", "compose.")):
            return True
        if name.startswith(("azure-pipelines", ".gitlab-ci", "cloudbuild", "buildspec")):
            return True
        if name in ("jenkinsfile", "makefile", "procfile"):
            return True
        if ext in (".tf", ".bicep", ".dockerfile"):
            return True
        folders = [".github", ".circleci", "k8s", "kubernetes", "helm",
                   "deploy", "deployment", "infra", "terraform"]
        return self.in_folder(path, folders)
