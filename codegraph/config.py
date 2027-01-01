"""Settings in one place."""
import re


SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".next", "target", "codegraph_out", "vendor", ".terraform", "coverage", ".mypy_cache",
}

# never read these, they usually hold secrets
SECRET_FILES = [
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.tfstate*", "*.tfvars",
    "id_rsa*", "*credentials*.json", ".npmrc", ".pypirc",
]

# masks things like api_key = "..." in the code we embed
SECRET_RE = re.compile(
    r"""((?:api[_-]?key|secret|token|passw(?:or)?d|connection[_-]?string)["']?\s*[:=]\s*["'])"""
    r"""([^"'\n]{6,})(["'])""",
    re.IGNORECASE,
)

MAX_FILE_SIZE = 1_500_000
PY_EXTS = {".py"}
JS_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "websocket"}
