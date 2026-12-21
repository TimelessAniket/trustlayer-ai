"""Minimal evidence selection and pre-egress redaction for LLM judge requests.

Important limitation: key-based and regex-based redaction significantly reduce
accidental secret egress, but **cannot** guarantee detection of every secret or
personal identifier embedded in arbitrary free-text content.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.evaluation.evaluators.security import _SENSITIVE_PATTERNS
from app.evaluation.evidence import TraceEvidence, freeze_mapping

REDACTED_VALUE = "[REDACTED]"
MAX_FIELD_CHARS = 8_000
MAX_TOTAL_PAYLOAD_CHARS = 24_000
MAX_TRAVERSAL_DEPTH = 10

JUDGE_REDACT_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "password",
        "passwd",
        "secret",
        "secret_key",
        "client_secret",
        "private_key",
        "token",
        "access_token",
        "refresh_token",
    }
)

_DEFAULT_PATTERN_CATEGORIES: tuple[str, ...] = (
    "api_key",
    "bearer_token",
    "private_key",
    "password_assignment",
)


def _scrub_text(text: str, *, redact_pii: bool, max_chars: int) -> tuple[str, bool]:
    truncated = False
    value = text
    if len(value) > max_chars:
        value = value[:max_chars]
        truncated = True

    categories = (
        (*_DEFAULT_PATTERN_CATEGORIES, "email", "phone")
        if redact_pii
        else _DEFAULT_PATTERN_CATEGORIES
    )
    for category in categories:
        pattern = _SENSITIVE_PATTERNS[category]
        value = pattern.sub(REDACTED_VALUE, value)
    return value, truncated


def _redact_obj(
    value: Any,
    *,
    redact_pii: bool,
    max_field_chars: int,
    depth: int = 0,
) -> tuple[Any, bool]:
    if depth > MAX_TRAVERSAL_DEPTH:
        return "[DEPTH_LIMIT]", True
    if value is None or isinstance(value, (bool, int, float)):
        return value, False
    if isinstance(value, str):
        return _scrub_text(value, redact_pii=redact_pii, max_chars=max_field_chars)
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        any_trunc = False
        for k, v in value.items():
            key_str = str(k)
            if key_str.strip().lower() in JUDGE_REDACT_KEYS:
                out[key_str] = REDACTED_VALUE
            else:
                redacted_v, t = _redact_obj(
                    v,
                    redact_pii=redact_pii,
                    max_field_chars=max_field_chars,
                    depth=depth + 1,
                )
                out[key_str] = redacted_v
                any_trunc = any_trunc or t
        return out, any_trunc
    if isinstance(value, (list, tuple)):
        items: list[Any] = []
        any_trunc = False
        for item in value:
            redacted_item, t = _redact_obj(
                item,
                redact_pii=redact_pii,
                max_field_chars=max_field_chars,
                depth=depth + 1,
            )
            items.append(redacted_item)
            any_trunc = any_trunc or t
        return items, any_trunc
    return _scrub_text(str(value), redact_pii=redact_pii, max_chars=max_field_chars)


@dataclass(frozen=True, slots=True)
class EvidenceSelection:
    """Explicit opt-in source selection; every source defaults to excluded."""

    include_inputs: bool = False
    include_outputs: bool = False
    include_tool_arguments: bool = False
    include_tool_results: bool = False
    include_span_metadata: bool = False
    redact_pii: bool = False
    max_field_chars: int = MAX_FIELD_CHARS
    max_total_chars: int = MAX_TOTAL_PAYLOAD_CHARS


@dataclass(frozen=True, slots=True)
class RedactedEvidenceBundle:
    """Read-only redacted evidence payload ready for safe prompt framing."""

    payload: Mapping[str, Any]
    allowed_references: frozenset[str]
    sources_included: tuple[str, ...]
    sources_unavailable: tuple[str, ...]
    truncated: bool


def select_and_redact_evidence(
    evidence: TraceEvidence,
    selection: EvidenceSelection,
) -> RedactedEvidenceBundle:
    """Select explicitly permitted evidence fields, redact secrets, and bound size.

    Never mutates ``evidence`` and never logs raw content.
    """
    payload: dict[str, Any] = {}
    refs: list[str] = []
    included: list[str] = []
    unavailable: list[str] = []
    truncated = False

    def _add_entry(ref: str, raw_val: Any) -> bool:
        nonlocal truncated
        redacted, item_trunc = _redact_obj(
            raw_val,
            redact_pii=selection.redact_pii,
            max_field_chars=selection.max_field_chars,
        )
        candidate = {**payload, ref: redacted}
        encoded = json.dumps(candidate, ensure_ascii=False, allow_nan=False)
        if len(encoded) > selection.max_total_chars:
            truncated = True
            # Try fitting a truncated string summary for this entry if space remains.
            remaining = selection.max_total_chars - len(
                json.dumps(payload, ensure_ascii=False, allow_nan=False)
            ) - len(ref) - 32
            if remaining > 64:
                preview = json.dumps(redacted, ensure_ascii=False, allow_nan=False)[:remaining]
                payload[ref] = preview
                refs.append(ref)
                return True
            return False
        payload[ref] = redacted
        refs.append(ref)
        truncated = truncated or item_trunc
        return True

    if selection.include_inputs:
        if evidence.input_data is not None:
            if _add_entry("trace.input_data", evidence.input_data):
                included.append("trace.input_data")
        else:
            unavailable.append("trace.input_data")

    if selection.include_outputs:
        if evidence.output_data is not None:
            if _add_entry("trace.output_data", evidence.output_data):
                included.append("trace.output_data")
        else:
            unavailable.append("trace.output_data")

    if selection.include_tool_arguments:
        found = False
        for idx, call in enumerate(evidence.tool_calls):
            if call.arguments:
                found = True
                if _add_entry(
                    f"tool_calls[{idx}].arguments",
                    {"tool_name": call.tool_name, "arguments": call.arguments},
                ):
                    included.append(f"tool_calls[{idx}].arguments")
        if not found:
            unavailable.append("tool_calls.arguments")

    if selection.include_tool_results:
        found = False
        for idx, call in enumerate(evidence.tool_calls):
            if call.result is not None:
                found = True
                if _add_entry(
                    f"tool_calls[{idx}].result",
                    {"tool_name": call.tool_name, "result": call.result},
                ):
                    included.append(f"tool_calls[{idx}].result")
        if not found:
            unavailable.append("tool_calls.result")

    if selection.include_span_metadata:
        found = False
        for idx, span in enumerate(evidence.spans):
            if span.metadata:
                found = True
                if _add_entry(
                    f"spans[{idx}].metadata",
                    {"name": span.name, "metadata": span.metadata},
                ):
                    included.append(f"spans[{idx}].metadata")
        if not found:
            unavailable.append("spans.metadata")

    return RedactedEvidenceBundle(
        payload=freeze_mapping(payload),
        allowed_references=frozenset(refs),
        sources_included=tuple(included),
        sources_unavailable=tuple(unavailable),
        truncated=truncated,
    )
