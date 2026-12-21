"""Concrete OpenAI-compatible HTTP provider implementing ``JudgeProvider``.

Security & reliability guarantees:
- Requires HTTPS for remote endpoints; HTTP is allowed only for loopback
  hosts when ``allow_localhost_http=True`` (explicit dev-only opt-in).
- Blocks private, link-local, metadata, multicast, reserved, and unspecified
  IP literals by default (SSRF defense).
- Disables HTTP redirects so ``Authorization`` headers can never forward to
  another host.
- Enforces connect/read/write/pool timeouts and a strict response body cap.
- Never retries billable POST requests automatically.
- Never logs or stores API keys, Authorization headers, request payloads, or
  raw response bodies.
"""

from __future__ import annotations

import ipaddress
import json
import math
import socket
import time
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import SecretStr

from app.evaluation.judge.contract import (
    JudgeCredentialsMissingError,
    JudgeRateLimitError,
    JudgeRequest,
    JudgeResponse,
    JudgeResponseError,
    JudgeTimeoutError,
    JudgeUnavailableError,
    JudgeUsage,
)
from app.evaluation.judge.prompt_builder import format_untrusted_evidence_block

MAX_RESPONSE_BYTES = 131_072  # 128 KiB
COST_QUANTIZE = Decimal("0.000001")
_LOOPBACK_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})
_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".localhost")
_BLOCKED_HOSTNAMES = frozenset({"metadata.google.internal"})


@dataclass(frozen=True, slots=True)
class JudgePricing:
    """Explicit per-million-token pricing used for optional cost estimation."""

    input_cost_per_million: Decimal
    output_cost_per_million: Decimal

    def __post_init__(self) -> None:
        for field_name, val in (
            ("input_cost_per_million", self.input_cost_per_million),
            ("output_cost_per_million", self.output_cost_per_million),
        ):
            if isinstance(val, bool) or not isinstance(val, Decimal):
                raise ValueError(f"{field_name} must be a Decimal.")
            if not val.is_finite() or val < Decimal("0"):
                raise ValueError(f"{field_name} must be finite and non-negative.")

    def estimate_cost(
        self,
        *,
        input_tokens: int | None,
        output_tokens: int | None,
    ) -> Decimal | None:
        if input_tokens is None or output_tokens is None:
            return None
        million = Decimal("1000000")
        total = (
            (Decimal(input_tokens) * self.input_cost_per_million / million)
            + (Decimal(output_tokens) * self.output_cost_per_million / million)
        )
        return total.quantize(COST_QUANTIZE, rounding=ROUND_HALF_UP)


def _is_disallowed_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_localhost_http: bool,
) -> bool:
    if ip.is_loopback:
        return not allow_localhost_http
    return (
        ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def verify_resolved_host_ips(
    base_url: str,
    *,
    allow_localhost_http: bool = False,
) -> None:
    """Resolve hostname via DNS and block private/metadata/disallowed IPs.

    Reduces SSRF exposure when a public-looking hostname resolves to an
    internal address. Full TOCTOU DNS-rebinding immunity requires enforcing
    egress policy at a proxy/firewall or pinning resolved IPs at connect time.
    """
    parsed = urlsplit(base_url)
    host = parsed.hostname
    if not host:
        raise JudgeUnavailableError("LLM judge provider hostname is invalid.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    try:
        ip_literal = ipaddress.ip_address(host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal, allow_localhost_http=allow_localhost_http):
            raise JudgeResponseError("LLM judge provider resolved to a disallowed IP address.")
        return

    try:
        addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise JudgeUnavailableError("LLM judge provider hostname could not be resolved.") from exc

    if not addr_infos:
        raise JudgeUnavailableError("LLM judge provider hostname returned no addresses.")

    for info in addr_infos:
        raw_ip = info[4][0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise JudgeResponseError(
                "LLM judge provider resolved to an invalid IP address."
            ) from exc
        if _is_disallowed_ip(resolved_ip, allow_localhost_http=allow_localhost_http):
            raise JudgeResponseError("LLM judge provider resolved to a disallowed IP address.")


def validate_judge_base_url(
    base_url: str,
    *,
    allow_localhost_http: bool = False,
) -> str:
    """Validate and normalize an OpenAI-compatible judge API base URL."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("base_url must be a non-empty URL string.")
    cleaned = base_url.strip().rstrip("/")
    parsed = urlsplit(cleaned)

    if parsed.scheme not in ("https", "http"):
        raise ValueError("base_url must use https (or http on localhost in dev mode).")
    if not parsed.hostname:
        raise ValueError("base_url must include a valid hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("base_url must not contain embedded credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("base_url must not contain query parameters or fragments.")

    host = parsed.hostname.lower()
    is_loopback_name = host in _LOOPBACK_HOSTNAMES

    # Check IP literals against private/internal/metadata ranges.
    is_ip = False
    try:
        ip = ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        ip = None

    if parsed.scheme == "http":
        if not (allow_localhost_http and is_loopback_name):
            raise ValueError(
                "HTTP base_url is forbidden for remote hosts; use HTTPS or enable "
                "localhost HTTP explicitly for local development."
            )

    if is_ip and ip is not None:
        if ip.is_loopback:
            if not allow_localhost_http:
                raise ValueError("Loopback judge endpoint requires allow_localhost_http=True.")
        elif (
            ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError("Private, link-local, or reserved IP addresses are not permitted.")
    else:
        if host == "localhost" and not allow_localhost_http:
            raise ValueError("Loopback judge endpoint requires allow_localhost_http=True.")
        if host in _BLOCKED_HOSTNAMES or any(host.endswith(s) for s in _BLOCKED_HOST_SUFFIXES):
            raise ValueError("Internal or metadata hostnames are not permitted.")

    return cleaned


def _extract_optional_token_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _extract_usage(
    data: dict[str, Any],
    pricing: JudgePricing | None,
) -> JudgeUsage:
    raw_usage = data.get("usage")
    if not isinstance(raw_usage, dict):
        return JudgeUsage()

    inp = _extract_optional_token_int(
        raw_usage.get("prompt_tokens", raw_usage.get("input_tokens"))
    )
    out = _extract_optional_token_int(
        raw_usage.get("completion_tokens", raw_usage.get("output_tokens"))
    )
    tot = _extract_optional_token_int(raw_usage.get("total_tokens"))
    if inp is not None and out is not None and tot is not None and tot < inp + out:
        tot = inp + out

    cost = pricing.estimate_cost(input_tokens=inp, output_tokens=out) if pricing else None
    return JudgeUsage(
        input_tokens=inp,
        output_tokens=out,
        total_tokens=tot,
        estimated_cost=cost,
    )


class OpenAICompatibleJudgeProvider:
    """Synchronous OpenAI-compatible HTTP adapter implementing ``JudgeProvider``."""

    provider_name = "openai_compatible"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: SecretStr | str,
        model_name: str,
        timeout_seconds: float = 15.0,
        allow_localhost_http: bool = False,
        pricing: JudgePricing | None = None,
        client: httpx.Client | None = None,
        max_response_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        self._base_url = validate_judge_base_url(
            base_url,
            allow_localhost_http=allow_localhost_http,
        )
        self._allow_localhost_http = bool(allow_localhost_http)
        secret_obj = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        if not secret_obj.get_secret_value().strip():
            raise JudgeCredentialsMissingError("Judge API key must not be empty.")
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_name must be a non-empty string.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(float(timeout_seconds))
            or float(timeout_seconds) <= 0
        ):
            raise ValueError("timeout_seconds must be a finite number greater than 0.")
        if (
            isinstance(max_response_bytes, bool)
            or not isinstance(max_response_bytes, int)
            or max_response_bytes < 256
        ):
            raise ValueError("max_response_bytes must be an integer >= 256.")

        self._api_key = secret_obj
        self.model_name = model_name.strip()
        self._timeout_seconds = float(timeout_seconds)
        self._pricing = pricing
        self._max_response_bytes = max_response_bytes
        self._endpoint = f"{self._base_url}/chat/completions"
        self._external_client = client is not None
        self._client = client

    def __repr__(self) -> str:
        return (
            f"OpenAICompatibleJudgeProvider(base_url={self._base_url!r}, "
            f"model_name={self.model_name!r}, api_key='***')"
        )

    def _build_timeout(self, override_seconds: float) -> httpx.Timeout:
        eff = min(self._timeout_seconds, float(override_seconds))
        connect = min(5.0, eff)
        return httpx.Timeout(connect=connect, read=eff, write=eff, pool=connect)

    def _read_bounded_body(self, response: httpx.Response) -> bytes:
        content_length = response.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > self._max_response_bytes:
                    raise JudgeResponseError(
                        "LLM judge provider response exceeded maximum allowed size."
                    )
            except ValueError:
                pass

        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > self._max_response_bytes:
                raise JudgeResponseError(
                    "LLM judge provider response exceeded maximum allowed size."
                )
            chunks.append(chunk)
        return b"".join(chunks)

    def evaluate(self, request: JudgeRequest) -> JudgeResponse:
        """Send one non-retried structured chat-completions evaluation call."""
        user_content = format_untrusted_evidence_block(
            request.evidence_payload,
            rubric=request.rubric,
        )
        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": request.system_instructions},
                {"role": "user", "content": user_content},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        timeout = self._build_timeout(request.timeout_seconds)

        owned_client = self._client is None
        if owned_client:
            verify_resolved_host_ips(
                self._base_url,
                allow_localhost_http=self._allow_localhost_http,
            )
        http_client = (
            httpx.Client(follow_redirects=False, timeout=timeout)
            if owned_client
            else self._client
        )
        assert http_client is not None

        start_ns = time.monotonic_ns()
        try:
            with http_client.stream(
                "POST",
                self._endpoint,
                json=body,
                headers=headers,
                timeout=timeout,
                follow_redirects=False,
            ) as response:
                status = response.status_code
                if 300 <= status < 400:
                    raise JudgeResponseError(
                        "LLM judge provider returned an unexpected redirect."
                    )
                if status in (401, 403):
                    raise JudgeCredentialsMissingError(
                        "LLM judge provider rejected authentication credentials."
                    )
                if status == 429:
                    raise JudgeRateLimitError(
                        "LLM judge provider rate limit exceeded."
                    )
                if 500 <= status < 600:
                    raise JudgeUnavailableError(
                        "LLM judge provider is temporarily unavailable."
                    )
                if status < 200 or status >= 300:
                    raise JudgeResponseError(
                        f"LLM judge provider returned HTTP status {status}."
                    )

                raw_bytes = self._read_bounded_body(response)
                header_req_id = response.headers.get("x-request-id")
        except (
            JudgeCredentialsMissingError,
            JudgeRateLimitError,
            JudgeUnavailableError,
            JudgeResponseError,
        ):
            raise
        except httpx.TimeoutException as exc:
            raise JudgeTimeoutError("LLM judge provider request timed out.") from exc
        except httpx.RequestError as exc:
            raise JudgeUnavailableError("LLM judge provider is unreachable.") from exc
        finally:
            if owned_client:
                http_client.close()

        latency_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)

        try:
            envelope = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise JudgeResponseError(
                "LLM judge provider returned invalid JSON envelope."
            ) from exc

        if not isinstance(envelope, dict):
            raise JudgeResponseError("LLM judge provider JSON envelope must be an object.")

        choices = envelope.get("choices")
        if not isinstance(choices, list) or not choices:
            raise JudgeResponseError("LLM judge provider response missing 'choices'.")

        first = choices[0]
        message = first.get("message") if isinstance(first, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise JudgeResponseError("LLM judge provider response missing message content.")

        resp_model = envelope.get("model")
        model_used = (
            resp_model.strip()
            if isinstance(resp_model, str) and resp_model.strip()
            else self.model_name
        )
        raw_req_id = envelope.get("id") or header_req_id
        req_id = (
            raw_req_id.strip()[:128]
            if isinstance(raw_req_id, str) and raw_req_id.strip()
            else None
        )

        return JudgeResponse(
            provider=self.provider_name,
            model=model_used,
            raw_text=content,
            latency_ms=latency_ms,
            usage=_extract_usage(envelope, self._pricing),
            provider_request_id=req_id,
        )
