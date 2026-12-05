# Copyright 2026 OrQuanta — Apache License 2.0
"""
OrQuanta Provider Registry — Phase 2B.1
========================================
Registry for provider adapters. Manages adapter lifecycle and provides
lookup by provider ID.

Future providers (OpenAI, Anthropic, OpenRouter, etc.) are registered here
by importing their adapter module and calling register(). No gateway changes
are required when adding a new provider.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .adapters import ModelInfo, ProviderAdapter, ProviderCredentials

logger = logging.getLogger("orquanta.inference.provider_registry")


class ProviderRegistry:
    """Thread-unsafe in-process registry of provider adapters.

    Adapters are registered by provider_id. Lookup is O(1).
    """

    def __init__(self) -> None:
        self._adapters: Dict[str, ProviderAdapter] = {}

    def register(self, adapter: ProviderAdapter) -> None:
        """Register a provider adapter. Re-registration overwrites."""
        self._adapters[adapter.provider_id] = adapter
        logger.info("[registry] registered provider=%s", adapter.provider_id)

    def unregister(self, provider_id: str) -> bool:
        """Remove a provider adapter. Returns True if removed."""
        if provider_id in self._adapters:
            del self._adapters[provider_id]
            logger.info("[registry] unregistered provider=%s", provider_id)
            return True
        return False

    def get(self, provider_id: str) -> Optional[ProviderAdapter]:
        """Return the adapter for a provider_id, or None."""
        return self._adapters.get(provider_id)

    def list_providers(self) -> List[str]:
        """Return all registered provider IDs."""
        return list(self._adapters.keys())

    def list_models(self, provider_id: str) -> List[ModelInfo]:
        """Return all models for a provider, or empty list if unknown."""
        adapter = self._adapters.get(provider_id)
        if adapter is None:
            return []
        # discover_models may require credentials; pass None and let the
        # adapter decide (most return curated offline lists).
        import asyncio
        try:
            return asyncio.get_event_loop().run_until_complete(
                adapter.discover_models(credentials=None)
            )
        except RuntimeError:
            # No running event loop — create one.
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(
                    adapter.discover_models(credentials=None)
                )
            finally:
                loop.close()

    def resolve_credentials(
        self, provider_id: str, user_id: str, org_id: str
    ) -> Optional[ProviderCredentials]:
        """Resolve credentials for a user/org from a provider adapter."""
        adapter = self._adapters.get(provider_id)
        if adapter is None:
            return None
        return adapter.resolve_credentials(user_id, org_id)


# ---------------------------------------------------------------------------
# Global registry instance
# ---------------------------------------------------------------------------

_registry = ProviderRegistry()


def get_registry() -> ProviderRegistry:
    """Return the global provider registry."""
    return _registry


def register_adapter(adapter: ProviderAdapter) -> None:
    """Convenience: register an adapter on the global registry."""
    _registry.register(adapter)


def get_adapter(provider_id: str) -> Optional[ProviderAdapter]:
    """Convenience: get an adapter from the global registry."""
    return _registry.get(provider_id)
