"""Logging setup with a filter that scrubs secrets from every record."""
import logging
import re
import threading

_SECRETS: set[str] = set()
_LOCK = threading.Lock()
_PATTERNS = [
    re.compile(r"(?i)(authorization\"?\s*[:=]\s*\"?)(bearer|basic)\s+[^\s\",}]+"),
    re.compile(r"(?i)((?:api[-_]?key|token|password|secret)\"?\s*[:=]\s*\"?)[^\s\",}&]+"),
]


def register_secret(value: str | None) -> None:
    if value and len(value) >= 4:
        with _LOCK:
            _SECRETS.add(value)


def scrub(text: str) -> str:
    """Remove registered secret values and common credential patterns from text."""
    if not text:
        return text
    with _LOCK:
        secrets = sorted(_SECRETS, key=len, reverse=True)
    for s in secrets:
        text = text.replace(s, "***")
    text = _PATTERNS[0].sub(r"\1\2 ***", text)
    text = _PATTERNS[1].sub(r"\1***", text)
    return text


class SecretFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = scrub(record.getMessage())
            record.args = ()
        except Exception:  # never break logging
            pass
        return True


def setup_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    if getattr(root, "_loadforge", False):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    handler.addFilter(SecretFilter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    root._loadforge = True  # type: ignore[attr-defined]
