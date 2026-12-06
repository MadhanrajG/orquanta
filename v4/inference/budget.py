"""Per-tenant budget enforcement, evaluated BEFORE GPU provisioning.

The gate projects the tenant's daily committed spend from its active real
deployments (hourly_rate * 24h) plus the candidate deployment, and rejects the
request when the projection exceeds the tenant's daily cap.

Configuration (env):
  ORQUANTA_ORG_DAILY_BUDGET_USD  per-org daily cap in USD. "0" or empty
                                 disables the gate. When unset, falls back to
                                 SAFETY_MAX_DAILY_SPEND_USD (default 5000).
This is a *projection* of committed burn, not a ledger of incurred cost; it is
labelled as such in responses and never claims actual spend.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, Iterable, Optional

logger = logging.getLogger(__name__)

_ACTIVE_STATUSES = ("provisioning", "ready", "stopping")


class BudgetExceeded(Exception):
    """Raised when a tenant's projected daily spend would exceed its cap."""

    def __init__(self, *, org_id: str, projected_usd: float, cap_usd: float) -> None:
        self.org_id = org_id
        self.projected_usd = projected_usd
        self.cap_usd = cap_usd
        super().__init__(
            f"org {org_id} projected daily spend ${projected_usd:.2f} exceeds cap ${cap_usd:.2f}"
        )


def daily_cap_usd() -> Optional[float]:
    """Resolve the per-org daily budget cap. None => enforcement disabled."""
    raw = os.getenv("ORQUANTA_ORG_DAILY_BUDGET_USD")
    if raw is not None:
        raw = raw.strip()
        if raw == "":
            return None
        try:
            val = float(raw)
        except ValueError:
            logger.warning("[budget] invalid ORQUANTA_ORG_DAILY_BUDGET_USD=%r; ignoring", raw)
            return None
        return val if val > 0 else None

    # Fallback to the global safety governor cap so a guard always exists.
    fallback = os.getenv("SAFETY_MAX_DAILY_SPEND_USD", "5000.0")
    try:
        val = float(fallback)
    except ValueError:
        return 5000.0
    return val if val > 0 else None


def _active_hourly_burn(deployments: Iterable[Any]) -> float:
    total = 0.0
    for d in deployments:
        if not getattr(d, "is_real", False):
            continue
        if getattr(d, "status", "") not in _ACTIVE_STATUSES:
            continue
        try:
            total += float(getattr(d, "hourly_rate_usd", 0.0) or 0.0)
        except (TypeError, ValueError):
            continue
    return total


def projected_daily_cost_usd(
    deployments: Iterable[Any],
    extra_hourly_usd: float = 0.0,
    incurred_usd: float = 0.0,
) -> float:
    """Total projected daily cost = incurred today + 24h committed burn.

    ``incurred_usd`` is ACTUAL spend already recorded today (job ledger);
    the committed term is the forward 24h burn of active real deployments plus
    the candidate. The two are summed conservatively (may over-count by up to
    one day of overlap) so the gate never under-estimates exposure.
    """
    committed = _active_hourly_burn(deployments) + float(extra_hourly_usd or 0.0)
    return float(incurred_usd or 0.0) + committed * 24.0


def enforce_org_budget(
    org_id: str,
    deployments: Iterable[Any],
    extra_hourly_usd: float,
    incurred_usd: float = 0.0,
) -> Optional[Dict[str, Any]]:
    """Raise BudgetExceeded if the projection exceeds the cap.

    Returns a budget summary dict when enforcement is active and the request is
    within budget; returns None when enforcement is disabled.
    """
    cap = daily_cap_usd()
    if cap is None:
        return None
    incurred = float(incurred_usd or 0.0)
    committed = _active_hourly_burn(deployments) + float(extra_hourly_usd or 0.0)
    projected = incurred + committed * 24.0
    if projected > cap:
        raise BudgetExceeded(org_id=org_id, projected_usd=projected, cap_usd=cap)
    return {
        "daily_cap_usd": round(cap, 4),
        "projected_daily_cost_usd": round(projected, 4),
        "incurred_today_usd": round(incurred, 4),
        "committed_24h_usd": round(committed * 24.0, 4),
        "remaining_usd": round(cap - projected, 4),
        "basis": "incurred_plus_projected_committed_burn",
    }