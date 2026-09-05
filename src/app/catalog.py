"""Allowlisted model metadata from OpenAI-compatible discovery extensions.

OpenAI's core model object has no capability schema. Common server extensions
are accepted here; unknown fields (including private upstream data) are dropped.
"""
from typing import Any

from .schemas import REASONING_LEVELS


def _positive_int(*values: Any) -> int | None:
    return next((v for v in values if type(v) is int and 0 < v <= 2147483647), None)


def discovered_metadata(item: dict) -> dict:
    architecture = item.get("architecture")
    architecture = architecture if isinstance(architecture, dict) else {}
    provider = item.get("top_provider")
    provider = provider if isinstance(provider, dict) else {}
    context = _positive_int(item.get("max_model_len"), item.get("context_length"))
    output = _positive_int(item.get("max_output_tokens"), item.get("max_completion_tokens"),
                           item.get("max_new_tokens"), provider.get("max_completion_tokens"))
    if context and output:
        output = min(context, output)
    result: dict[str, Any] = {}
    if context is not None:
        result["context_length"] = context
    if output is not None:
        result["max_output_tokens"] = output
    vision = item.get("supports_vision")
    if type(vision) is bool:
        result["supports_vision"] = vision
    else:
        modalities = item.get("input_modalities", architecture.get("input_modalities"))
        if isinstance(modalities, list) and modalities:
            result["supports_vision"] = "image" in modalities
    tools = item.get("supports_tools", item.get("supports_function_calling"))
    if type(tools) is bool:
        result["supports_tools"] = tools
    levels = item.get("reasoning_levels", item.get("supported_reasoning_efforts"))
    if isinstance(levels, list):
        result["reasoning_levels"] = [level for level in REASONING_LEVELS if level in levels]
    return result
