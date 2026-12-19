"""Input hygiene helpers: secret redaction and safe file names."""
from __future__ import annotations

import re
import unicodedata

# Patterns for credentials that users sometimes paste into incident descriptions.
# Matched values are replaced before text is stored, logged, or sent to the LLM.
_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token)\b(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
     r"\1\2[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._\-]{12,}"), "Bearer [REDACTED]"),
    # Oracle-style user/password@host connect strings
    (re.compile(r"\b([A-Za-z0-9_]{1,30})/([^\s@/]{1,128})@([A-Za-z0-9._\-:/]+)"), r"\1/[REDACTED]@\3"),
    # URLs with embedded credentials scheme://user:pass@host
    (re.compile(r"([a-z][a-z0-9+.\-]*://[^\s:/@]+):([^\s@/]+)@"), r"\1:[REDACTED]@"),
    # AWS access key ids
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # Private key blocks
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED_PRIVATE_KEY]"),
]


def redact_sensitive(text: str) -> str:
    if not text:
        return text
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text


_SAFE_NAME = re.compile(r"[^A-Za-z0-9._\-]+")


def sanitize_filename(name: str, max_len: int = 120) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = name.replace("\\", "/").split("/")[-1]  # drop any path components
    name = _SAFE_NAME.sub("_", name).strip("._")
    return (name or "upload")[:max_len]
