"""Text normalisation shared by hashing (``schema``) and quote matching (``gates``)."""

from __future__ import annotations

import hashlib
import re
import unicodedata

_TRANSLATE = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "–": "-",
        "—": "-",
        "−": "-",
        " ": " ",
        "​": "",
    }
)
_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    """NFKC, straighten quotes/dashes, collapse whitespace. Case is preserved."""
    text = unicodedata.normalize("NFKC", text).translate(_TRANSLATE)
    return _WS.sub(" ", text).strip()


def content_hash(text: str) -> str:
    """Stable SHA-256 of normalised text; the store's dedup key."""
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()
