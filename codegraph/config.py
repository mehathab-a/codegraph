"""Settings in one place."""
import re


VERSION = "2.0.0"

SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".next", "target", "codegraph_out", "vendor", ".terraform", "coverage",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".turbo", ".nuxt",
}

# never read these, they usually hold secrets
SECRET_FILES = [
    ".env", ".env.*", ".envrc", "*.pem", "*.key", "*.pfx", "*.p12", "*.jks",
    "*.keystore", "*.tfstate*", "*.tfvars", "id_rsa*", "id_ed25519*",
    "*credentials*.json", "*credentials*", "secrets.yaml", "secrets.yml",
    ".git-credentials", ".npmrc", ".pypirc", ".htpasswd",
]

# keys whose values should never be embedded in generated output
SECRET_KEY = (
    r"(?:api[_-]?key|secret|token|passw(?:or)?d|connection[_-]?string|"
    r"access[_-]?key|private[_-]?key|client[_-]?secret|auth[_-]?token|"
    r"bearer|credential|session[_-]?key)"
)

# quoted assignment, e.g. api_key = "abc123" or "token": `abc123`
SECRET_RE = re.compile(
    rf"""((?:{SECRET_KEY})["']?\s*[:=]\s*)(["'`])([^"'`\n]{{4,}})(\2)""",
    re.IGNORECASE,
)

# unquoted line assignment, e.g. PASSWORD=hunter2, password: hunter2
SECRET_LINE_RE = re.compile(
    rf"""^(\s*(?:export\s+|ENV\s+)?["']?{SECRET_KEY}["']?\s*[:=]\s*)(?!["'`])(\S.*?)\s*$""",
    re.IGNORECASE | re.MULTILINE,
)

# private key blocks
PEM_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)

# bearer tokens and URL credentials
BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{12,}")
URL_CRED_RE = re.compile(r"(\w+://)[^/\s:@]+:[^/\s@]+@")

MAX_FILE_SIZE = 1_500_000
PY_EXTS = {".py"}
JS_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
FE_EXTS = {".vue", ".svelte"}
HTTP_VERBS = {"get", "post", "put", "patch", "delete", "websocket"}
ENTRY_NAMES = {
    "main.py", "app.py", "server.py", "manage.py", "wsgi.py", "asgi.py",
    "index.js", "index.ts", "index.jsx", "index.tsx", "main.js", "main.ts",
    "main.go", "main.rs", "lib.rs", "main.java", "program.cs",
}
