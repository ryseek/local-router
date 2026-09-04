"""Local token estimation fallback (used when upstreams report no usage).

o200k_base is resolved lazily; if tiktoken cannot load its BPE file (e.g. no
network in the container), every count degrades to `ceil(len(text) / 4)`.
Either way estimation never raises — the row is simply flagged `estimated`.
"""

from __future__ import annotations

import math
from typing import Any

IMAGE_TOKENS = 85

_TEXT_TYPES = frozenset({"text", "input_text", "output_text"})
_IMAGE_TYPES = frozenset({"image_url", "input_image"})

_encoder: Any = None
_encoder_failed = False


def _encoding() -> Any:
    """Module-cached o200k_base encoder; failure is sticky so we don't retry."""
    global _encoder, _encoder_failed
    if _encoder_failed:
        raise RuntimeError("tiktoken encoding unavailable")
    if _encoder is None:
        import tiktoken

        try:
            _encoder = tiktoken.get_encoding("o200k_base")
        except Exception:
            _encoder_failed = True
            raise
    return _encoder


def _count(text: str) -> int:
    if not text:
        return 0
    try:
        return len(_encoding().encode(text, disallowed_special=()))
    except Exception:
        return math.ceil(len(text) / 4)


def _is_data_image(part: dict) -> bool:
    url = part.get("image_url")
    return isinstance(url, dict) and str(url.get("url", "")).startswith("data:image/")


def _collect(content: Any, texts: list[str], images: list[int]) -> None:
    if isinstance(content, str):
        if content:
            texts.append(content)
        return
    if not isinstance(content, list):
        return
    for part in content:
        if isinstance(part, str):
            texts.append(part)
            continue
        if not isinstance(part, dict):
            continue
        ptype = part.get("type")
        if ptype in _IMAGE_TYPES or _is_data_image(part):
            images.append(1)
        elif ptype in _TEXT_TYPES or (ptype is None and isinstance(part.get("text"), str)):
            text = part.get("text")
            if isinstance(text, str):
                texts.append(text)
        # any other part type contributes nothing


def _walk(messages: Any) -> tuple[list[str], int]:
    """Flatten a chat `messages` array or a responses `input` into (texts, image_count)."""
    texts: list[str] = []
    images: list[int] = []
    if isinstance(messages, str):
        texts.append(messages)
    elif isinstance(messages, list):
        for item in messages:
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict):
                content = item.get("content")
                _collect(content if content is not None else item, texts, images)
    return texts, len(images)


def estimate_prompt(messages: Any, is_responses: bool = False) -> int:
    """Estimate prompt tokens over text parts + IMAGE_TOKENS per image part."""
    texts, images = _walk(messages)
    return _count("\n".join(t for t in texts if t)) + images * IMAGE_TOKENS


def estimate_completion(text: str | None) -> int:
    return _count(text or "")


def count_images(messages: Any) -> int:
    """Number of image parts in a chat `messages` array or responses `input`."""
    return _walk(messages)[1]
