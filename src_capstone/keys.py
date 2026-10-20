"""User-supplied API keys.

Keys are entered in the Streamlit UI and live only in this object. They are
passed explicitly to the client factories in ``clients.py``. Never copy them into
``os.environ``, write them to disk, or log them.
"""

from __future__ import annotations

from dataclasses import dataclass

_REDACTED = "'***'"


@dataclass(frozen=True, repr=False)
class Keys:
    """Bring-your-own API keys. ``repr``/``str`` never reveal the values."""

    anthropic: str | None = None
    xai: str | None = None

    def __post_init__(self) -> None:
        # Normalise blank UI input to None so "present" checks are honest.
        for name in ("anthropic", "xai"):
            value = getattr(self, name)
            if value is not None and not value.strip():
                object.__setattr__(self, name, None)
            elif value is not None:
                object.__setattr__(self, name, value.strip())

    def missing(self) -> list[str]:
        """Names of keys that are not set."""
        return [n for n in ("anthropic", "xai") if getattr(self, n) is None]

    def complete(self) -> bool:
        return not self.missing()

    def __repr__(self) -> str:
        a = _REDACTED if self.anthropic else "None"
        x = _REDACTED if self.xai else "None"
        return f"Keys(anthropic={a}, xai={x})"

    __str__ = __repr__

    def __reduce__(self):  # pragma: no cover - defensive
        raise TypeError("Keys must not be pickled or serialised.")
