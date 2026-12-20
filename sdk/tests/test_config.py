import math
import uuid
from dataclasses import FrozenInstanceError

import pytest

from trustlayer import SDKConfig, TrustLayerValidationError


def test_valid_config_defaults_and_normalization() -> None:
    project_id = str(uuid.uuid4()).upper()
    agent_id = str(uuid.uuid4()).upper()

    cfg = SDKConfig(
        api_url="https://api.example.com/v1///",
        project_id=project_id,
        agent_id=agent_id,
    )

    assert cfg.api_url == "https://api.example.com/v1"
    assert cfg.project_id == project_id.lower()
    assert cfg.agent_id == agent_id.lower()
    assert cfg.timeout == 10.0
    assert cfg.on_error == "log"


def test_config_is_immutable() -> None:
    cfg = SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    )
    with pytest.raises(FrozenInstanceError):
        cfg.timeout = 5.0  # type: ignore[misc]


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "localhost:8000",
        "ftp://localhost:8000",
        "http://",
        "http://localhost:8000?foo=bar",
        "http://localhost:8000#section",
        "http://local host:8000",
    ],
)
def test_invalid_api_url_rejected(bad_url: str) -> None:
    with pytest.raises(TrustLayerValidationError):
        SDKConfig(
            api_url=bad_url,
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
        )


def test_invalid_uuids_rejected() -> None:
    valid_uuid = str(uuid.uuid4())
    for bad_id in ("", "   ", "not-a-uuid", "12345"):
        with pytest.raises(TrustLayerValidationError):
            SDKConfig(
                api_url="http://localhost:8000",
                project_id=bad_id,
                agent_id=valid_uuid,
            )
        with pytest.raises(TrustLayerValidationError):
            SDKConfig(
                api_url="http://localhost:8000",
                project_id=valid_uuid,
                agent_id=bad_id,
            )


@pytest.mark.parametrize("bad_timeout", [0, 0.0, -1, -0.5, math.inf, math.nan, True, "10"])
def test_invalid_timeout_rejected(bad_timeout: object) -> None:
    with pytest.raises(TrustLayerValidationError):
        SDKConfig(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            timeout=bad_timeout,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("policy", ["raise", "log", "ignore"])
def test_valid_on_error_policies(policy: str) -> None:
    cfg = SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error=policy,  # type: ignore[arg-type]
    )
    assert cfg.on_error == policy


@pytest.mark.parametrize("bad_policy", ["", "warn", "silent", "LOG"])
def test_invalid_on_error_rejected(bad_policy: str) -> None:
    with pytest.raises(TrustLayerValidationError):
        SDKConfig(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error=bad_policy,  # type: ignore[arg-type]
        )
