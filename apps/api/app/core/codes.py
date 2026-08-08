"""Human-readable business keys: BGIS_2026, BGIS_2026_GRAND_FINAL_D1."""

from __future__ import annotations

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^A-Za-z0-9]+")
_MULTI_UNDERSCORE = re.compile(r"_{2,}")
CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_]{1,118}[A-Z0-9]$")


def slugify_code(value: str, *, max_length: int = 80) -> str:
    """`Grand Finals — Day 1` → `GRAND_FINALS_DAY_1`."""
    normalised = unicodedata.normalize("NFKD", value)
    ascii_only = normalised.encode("ascii", "ignore").decode("ascii")
    upper = _NON_ALNUM.sub("_", ascii_only).upper()
    collapsed = _MULTI_UNDERSCORE.sub("_", upper).strip("_")
    return collapsed[:max_length].strip("_")


def build_session_code(event_code: str, session_name: str) -> str:
    """Namespaced under the event so codes stay unique and self-describing."""
    suffix = slugify_code(session_name, max_length=60)
    if not suffix:
        suffix = "SESSION"
    if suffix.startswith(f"{event_code}_") or suffix == event_code:
        return suffix[:120]
    return f"{event_code}_{suffix}"[:120]


def is_valid_code(code: str) -> bool:
    return bool(CODE_PATTERN.match(code))
