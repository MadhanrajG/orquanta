# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Provider Adapter Contract — Phase 2B.1
=================================================
Provider-independent interface for LLM inference providers.

This module defines the abstract adapter contract and shared data models.
Concrete adapters (Groq, Mock, future providers) implement this contract so
the inference gateway is never coupled to any individual provider.

Design principles:
- Provider adapter implementation is separate from configuration, catalogue,
  routing, gateway orchestration, and usage persistence.
- Unsupported capabilities are reported explicitly, never silently faked.
- Provider credentials are never logged or returned in responses.
- Missing credentials do not crash application startup.
"""
from __future__ import annotations

import abc
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Optional

logger = logging.getLogger("orquanta.inference.adapters")


# ---------------------------------------------------------------------------
# Error classification
# ---------------------------------------------------------------------------

class ProviderErrorCategory(str, Enum):
    """Classification of provider errors for retry decisions."""

    AUTH = "auth"              # 401, 403 — never retry
    INVALID_REQUEST = "invalid_request"  # 400, 422 — never retry
    RATE_LIMIT = "rate_limit"  # 429 — retry with backoff
    TRANSIENT = "transient"    # 5xx, network — retry with backoff
    UNKNOWN = "unknown"        # treat as transient for safety


# ---------------------------------------------------------------------------
# Normalized error
# ---------------------------------------------------------------------------

@dataclass
class ProviderError(Exception):
    """Normalized provider error, safe to surface to callers without key leakage."""

    message: str
    category: ProviderErrorCategory = ProviderErrorCategory.UNKNOWN
    status_code: Optional[int] = None
    provider: Optional[str] = None
    retryable: bool = False
    raw: Optional[Any] = None

    def __str__(self) -> str:
        return f"[{self.provider or 'unknown'}] {self.message}"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class TokenUsage:
    """Normalized token usage. Fields are None when the provider does not report them."""

    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


@dataclass
class ModelCapabilities:
    """Capability metadata for a single model."""

    streaming: bool = False
    tools: bool = False
    vision: bool = False
    context_window: Optional[int] = None


@dataclass
class ModelInfo:
    """Discoverable model metadata from a provider."""

    provider_id: str
    model_id: str
    display_name: str
    capabilities: ModelCapabilities = field(default_factory=ModelCapabilities)
    pricing_tier: str = "unknown"
    rate_limits: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderCredentials:
    """Opaque provider credential reference (stored/serialized form).

    ``encrypted_credential`` holds the at-rest encrypted value or an opaque
    reference — never plaintext. Plaintext secrets must use ResolvedCredentials
    which has a redacted repr.
    """

    credential_id: str
    user_id: str
    org_id: str
    provider_id: str
    encrypted_credential: str
    created_at: str
    last_validated: Optional[str] = None
    is_valid: Optional[bool] = None


@dataclass
class ResolvedCredentials:
    """Runtime-resolved provider credentials holding the plaintext secret.

    The secret is held in memory only during request processing and is never
    serialized, logged, or returned in API responses. The repr is redacted to
    prevent accidental secret leakage in logs or debug output.
    """

    credential_id: str
    user_id: str
    org_id: str
    provider_id: str
    secret: str

    def __repr__(self) -> str:
        return (
            "ResolvedCredentials("
            f"credential_id={self.credential_id!r}, "
            f"user_id={self.user_id!r}, "
            f"org_id={self.org_id!r}, "
            f"provider_id={self.provider_id!r}, "
            "secret='***REDACTED***')"
        )


@dataclass
class ChatCompletionRequest:
    """Normalized chat completion request."""

    model: str
    messages: List[Dict[str, Any]]
    temperature: float = 0.7
    max_tokens: int = 1024
    stream: bool = False
    extra_params: Dict[str, Any] = field(default_factory=dict)
    tools: Optional[List[Dict[str, Any]]] = None
    tool_choice: Optional[Any] = None


@dataclass
class ChatCompletionResult:
    """Normalized chat completion response."""

    provider: str
    model: str
    content: str
    finish_reason: Optional[str] = None
    usage: Optional[TokenUsage] = None
    request_id: Optional[str] = None
    latency_ms: Optional[int] = None
    raw_response: Optional[Dict[str, Any]] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    usage_details: Optional[Dict[str, Any]] = None


@dataclass
class SSEChunk:
    """Normalized streaming chunk."""

    event_type: str = "message"
    data: str = ""
    is_done: bool = False


@dataclass
class HealthStatus:
    """Provider health check result."""

    healthy: bool
    latency_ms: Optional[int] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Abstract adapter contract
# ---------------------------------------------------------------------------

class ProviderAdapter(abc.ABC):
    """Common interface for all inference providers.

    Concrete adapters implement this contract. The gateway depends only on
    this ABC, never on a specific provider implementation.
    """

    @property
    @abc.abstractmethod
    def provider_id(self) -> str:
        """Unique provider identifier (e.g. 'groq', 'mock')."""

    @property
    @abc.abstractmethod
    def display_name(self) -> str:
        """Human-readable provider name."""

    @abc.abstractmethod
    async def discover_models(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> List[ModelInfo]:
        """Discover available models from the provider.

        Returns an empty list when discovery is not supported or fails,
        never raises.
        """

    @abc.abstractmethod
    def get_capabilities(self, model: str) -> ModelCapabilities:
        """Return capability metadata for a model.

        Returns default (all-False) capabilities when unknown, never raises.
        """

    @abc.abstractmethod
    def resolve_credentials(
        self, user_id: str, org_id: str
    ) -> Optional[ResolvedCredentials]:
        """Resolve credentials for a user/org from configuration or store.

        Returns None when no credentials are configured. Never raises.
        """

    @abc.abstractmethod
    def validate_credentials(self, credentials: ResolvedCredentials) -> bool:
        """Validate credential format/presence without a live provider call.

        Returns False when invalid or missing. Never raises.
        """

    @abc.abstractmethod
    async def chat_completion(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> ChatCompletionResult:
        """Non-streaming chat completion.

        Raises ProviderError on failure. Never returns a mock result labelled
        as real.
        """

    @abc.abstractmethod
    async def chat_completion_stream(
        self,
        request: ChatCompletionRequest,
        credentials: Optional[ResolvedCredentials],
    ) -> AsyncIterator[SSEChunk]:
        """Streaming chat completion.

        Yields SSEChunk instances. Terminates with is_done=True or raises
        ProviderError.
        """

    @abc.abstractmethod
    def normalize_error(self, error: Exception) -> ProviderError:
        """Normalize a provider error into a ProviderError.

        Never raises. The returned error must not contain secrets.
        """

    @abc.abstractmethod
    def extract_usage(self, response: Dict[str, Any]) -> TokenUsage:
        """Extract token usage from a raw provider response.

        Returns a TokenUsage with None fields when unavailable. Never raises.
        """

    @abc.abstractmethod
    async def health_check(
        self, credentials: Optional[ResolvedCredentials] = None
    ) -> HealthStatus:
        """Check provider connectivity/health.

        Never raises. Returns healthy=False on failure.
        """
