"""Offline-safe token counting helpers."""


def approximate_tokenizer(text: str, *args, **kwargs) -> list[str]:
    """Return deterministic local units without network access."""
    return list(text)
