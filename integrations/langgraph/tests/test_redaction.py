import copy

import pytest

from trustlayer_langgraph import (
    DEFAULT_REDACT_KEYS,
    REDACTED_VALUE,
    RedactionConfig,
    apply_capture_policy,
    redact_value,
)


def test_safe_privacy_defaults() -> None:
    cfg = RedactionConfig()
    assert cfg.capture_inputs is False
    assert cfg.capture_outputs is False
    assert cfg.capture_tool_arguments is False
    assert cfg.capture_tool_results is False
    assert cfg.max_string_length == 2000
    assert {
        "api_key",
        "authorization",
        "password",
        "secret",
        "token",
        "access_token",
        "client_secret",
    }.issubset(DEFAULT_REDACT_KEYS)


def test_config_validation() -> None:
    with pytest.raises(ValueError):
        RedactionConfig(capture_inputs="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RedactionConfig(max_string_length=0)
    with pytest.raises(ValueError):
        RedactionConfig(max_string_length=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RedactionConfig(redact_keys="password")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RedactionConfig(redact_keys=frozenset({"   "}))


def test_case_insensitive_recursive_redaction_and_immutability() -> None:
    original = {
        "user": "alice",
        "API_KEY": "sk-123",
        "nested": {
            "Authorization": "Bearer xyz",
            "Password": "pw",
            "safe": "visible",
        },
        "items": [
            {"token": "t-1", "label": "ok"},
            {"client_secret": "cs-1", "access_token": "at-1"},
        ],
    }
    snapshot = copy.deepcopy(original)

    result = redact_value(original, RedactionConfig())

    assert original == snapshot
    assert result == {
        "user": "alice",
        "API_KEY": REDACTED_VALUE,
        "nested": {
            "Authorization": REDACTED_VALUE,
            "Password": REDACTED_VALUE,
            "safe": "visible",
        },
        "items": [
            {"token": REDACTED_VALUE, "label": "ok"},
            {"client_secret": REDACTED_VALUE, "access_token": REDACTED_VALUE},
        ],
    }


def test_string_length_limit_and_custom_keys() -> None:
    cfg = RedactionConfig(
        redact_keys=frozenset({"SSN", "credit_card"}),
        max_string_length=5,
    )
    data = {
        "ssn": "123-45-6789",
        "Credit_Card": "4111-1111",
        "note": "abcdefghij",
        "api_key": "kept-because-custom-set",
    }
    redacted = redact_value(data, cfg)
    assert redacted == {
        "ssn": REDACTED_VALUE,
        "Credit_Card": REDACTED_VALUE,
        "note": "abcde",
        "api_key": "kept-",
    }


def test_apply_capture_policy_disabled_and_enabled() -> None:
    payload = {"prompt": "hello", "password": "secret"}
    assert apply_capture_policy(payload, enabled=False) is None
    assert apply_capture_policy(None, enabled=True) is None
    assert apply_capture_policy(payload, enabled=True) == {
        "prompt": "hello",
        "password": REDACTED_VALUE,
    }


def test_empty_and_circular_values() -> None:
    assert redact_value({}) == {}
    assert redact_value([]) == []
    assert redact_value(None) is None

    cyc: dict = {"name": "loop"}
    cyc["self"] = cyc
    assert redact_value(cyc) == {"name": "loop", "self": "[CIRCULAR]"}
