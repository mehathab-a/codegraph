"""Removes secret-looking values from source snippets before embedding them."""
from .config import BEARER_RE, PEM_RE, SECRET_LINE_RE, SECRET_RE, URL_CRED_RE


def mask_secrets(text):
    """Return text with common secrets replaced by `***`.

    This is best-effort redaction, not a guarantee. Secret files are skipped
    entirely and `--no-code` omits source from the output altogether.
    """
    text = PEM_RE.sub("[REDACTED PRIVATE KEY]", text)
    text = SECRET_RE.sub(r"\1\2***\4", text)
    text = SECRET_LINE_RE.sub(r"\1***", text)
    text = BEARER_RE.sub(r"\1***", text)
    text = URL_CRED_RE.sub(r"\1***@", text)
    return text
