"""Token estimation fallback: text parts, +85/image, ceil(len/4) on failure."""

import pytest

from app.proxy import tokens


def test_completion_empty_is_zero():
    assert tokens.estimate_completion("") == 0
    assert tokens.estimate_completion(None) == 0


def test_completion_positive_and_plausible():
    n = tokens.estimate_completion("Hello world")
    # tiktoken gives ~2, char fallback ceil(11/4)=3 — bounds hold either way
    assert 1 <= n <= 5


def test_prompt_string_content():
    msgs = [{"role": "user", "content": "Hello world"}]
    assert tokens.estimate_prompt(msgs) == tokens.estimate_completion("Hello world")


def test_prompt_text_parts_and_image_bonus():
    text_only = [{"role": "user", "content": [{"type": "text", "text": "Explain this"}]}]
    with_image = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Explain this"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
            ],
        }
    ]
    assert tokens.estimate_prompt(with_image) - tokens.estimate_prompt(text_only) == 85


def test_responses_input_string_and_parts():
    assert tokens.estimate_prompt("hello there", is_responses=True) == tokens.estimate_completion(
        "hello there"
    )
    parts = [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "look"},
                {"type": "input_image", "image_url": "http://x/y.png"},
            ],
        }
    ]
    assert tokens.estimate_prompt(parts, is_responses=True) == tokens.estimate_completion(
        "look"
    ) + 85


def test_non_media_parts_skipped():
    msgs = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "same"},
                {"type": "audio", "audio_url": {"url": "http://x/a.mp3"}},
            ],
        }
    ]
    assert tokens.estimate_prompt(msgs) == tokens.estimate_completion("same")
    assert tokens.count_images(msgs) == 0


def test_count_images_detects_data_url_without_type():
    msgs = [{"role": "user", "content": [{"image_url": {"url": "data:image/jpeg;base64,A"}}]}]
    assert tokens.count_images(msgs) == 1


def test_fallback_to_char_estimate_when_tiktoken_unavailable(monkeypatch):
    def boom():
        raise RuntimeError("no BPE file")

    monkeypatch.setattr(tokens, "_encoding", boom)
    assert tokens.estimate_completion("x" * 400) == 100  # ceil(400/4)
    assert tokens.estimate_completion("x" * 401) == 101
    assert tokens.estimate_prompt([{"role": "user", "content": "y" * 10}]) == 3
    # estimation still never raises
