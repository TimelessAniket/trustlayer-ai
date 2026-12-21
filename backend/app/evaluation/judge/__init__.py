"""Provider-independent LLM-as-judge core abstractions and safety helpers."""

from app.evaluation.judge.contract import (
    JudgeCredentialsMissingError,
    JudgeProvider,
    JudgeProviderError,
    JudgeRateLimitError,
    JudgeRequest,
    JudgeResponse,
    JudgeResponseError,
    JudgeTimeoutError,
    JudgeUnavailableError,
    JudgeUsage,
)
from app.evaluation.judge.parser import (
    JudgeParseError,
    JudgeVerdict,
    parse_judge_verdict,
)
from app.evaluation.judge.prompt_builder import (
    EVIDENCE_CLOSE_TAG,
    EVIDENCE_OPEN_TAG,
    PROMPT_VERSION,
    STATIC_SYSTEM_INSTRUCTIONS,
    build_judge_request,
    format_untrusted_evidence_block,
)
from app.evaluation.judge.redaction import (
    JUDGE_REDACT_KEYS,
    EvidenceSelection,
    RedactedEvidenceBundle,
    select_and_redact_evidence,
)

__all__ = [
    "EVIDENCE_CLOSE_TAG",
    "EVIDENCE_OPEN_TAG",
    "EvidenceSelection",
    "JUDGE_REDACT_KEYS",
    "JudgeCredentialsMissingError",
    "JudgeParseError",
    "JudgeProvider",
    "JudgeProviderError",
    "JudgeRateLimitError",
    "JudgeRequest",
    "JudgeResponse",
    "JudgeResponseError",
    "JudgeTimeoutError",
    "JudgeUnavailableError",
    "JudgeUsage",
    "JudgeVerdict",
    "PROMPT_VERSION",
    "RedactedEvidenceBundle",
    "STATIC_SYSTEM_INSTRUCTIONS",
    "build_judge_request",
    "format_untrusted_evidence_block",
    "parse_judge_verdict",
    "select_and_redact_evidence",
]
