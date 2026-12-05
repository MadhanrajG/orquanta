"""
OrQuanta Agentic v1.0 — Stripe Billing Integration

Handles:
- Subscription creation (Starter/Pro/Enterprise)
- Usage-based metering (GPU-hours managed per month)
- Webhook processing (payment events, trial expiry)
- Invoice generation
- Trial period management (14 days free)

Plans:
  Starter  — $99/mo  — up to $5K/mo GPU spend managed, 2 agents
  Pro      — $499/mo — up to $30K/mo GPU spend managed, 10 agents
  Enterprise — Custom  — unlimited, dedicated support, SLA

Requires env vars:
  STRIPE_SECRET_KEY
  STRIPE_WEBHOOK_SECRET
  STRIPE_STARTER_PRICE_ID
  STRIPE_PRO_PRICE_ID
  STRIPE_USAGE_METER_ID
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger("orquanta.billing.stripe")

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
STRIPE_STARTER_PRICE_ID = os.getenv("STRIPE_STARTER_PRICE_ID", "")
STRIPE_PRO_PRICE_ID = os.getenv("STRIPE_PRO_PRICE_ID", "")
STRIPE_USAGE_METER_ID = os.getenv("STRIPE_USAGE_METER_ID", "")
STRIPE_API_BASE = "https://api.stripe.com/v1"
TRIAL_DAYS = 14

PLANS = {
    "starter": {
        "name": "Starter",
        "price_usd_mo": 99,
        "gpu_spend_limit_usd_mo": 5000,
        "max_agents": 2,
        "price_id": STRIPE_STARTER_PRICE_ID,
        "features": [
            "Up to $5K/mo GPU spend automated",
            "2 concurrent agents",
            "AWS + GCP providers",
            "Email alerts",
            "14-day free trial",
        ],
    },
    "pro": {
        "name": "Pro",
        "price_usd_mo": 499,
        "gpu_spend_limit_usd_mo": 30000,
        "max_agents": 10,
        "price_id": STRIPE_PRO_PRICE_ID,
        "features": [
            "Up to $30K/mo GPU spend automated",
            "10 concurrent agents",
            "All 4 cloud providers",
            "Slack + PagerDuty alerts",
            "Cost analytics dashboard",
            "Priority support",
            "14-day free trial",
        ],
    },
    "enterprise": {
        "name": "Enterprise",
        "price_usd_mo": None,  # Custom pricing
        "gpu_spend_limit_usd_mo": None,
        "max_agents": None,
        "features": [
            "Unlimited GPU spend management",
            "Unlimited agents",
            "All providers + CoreWeave",
            "SAML SSO",
            "99.9% SLA",
            "Dedicated Slack channel",
            "Custom integrations",
        ],
    },
}


@dataclass
class SubscriptionInfo:
    """Active subscription details for an organization."""
    org_id: str
    stripe_customer_id: str
    stripe_subscription_id: str
    plan: str
    status: str               # active / trialing / past_due / canceled
    trial_end: str | None
    current_period_end: str
    cancel_at_period_end: bool = False
    gpu_spend_managed_usd: float = 0.0  # This billing period
    last_event_ts: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "org_id": self.org_id,
            "plan": self.plan,
            "status": self.status,
            "trial_end": self.trial_end,
            "current_period_end": self.current_period_end,
            "cancel_at_period_end": self.cancel_at_period_end,
            "gpu_spend_managed_usd": round(self.gpu_spend_managed_usd, 2),
        }


class StripeClient:
    """Async Stripe API client using httpx."""

    def __init__(self) -> None:
        key = os.getenv("STRIPE_SECRET_KEY", "") or STRIPE_SECRET_KEY
        if not key:
            logger.warning("[Stripe] STRIPE_SECRET_KEY not configured — billing disabled")
        self._key = key

    @property
    def api_key(self) -> str:
        return os.getenv("STRIPE_SECRET_KEY", "") or self._key or STRIPE_SECRET_KEY

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Stripe-Version": "2024-11-20",
            "Content-Type": "application/x-www-form-urlencoded",
        }

    async def _post(self, path: str, data: dict) -> dict[str, Any]:
        """POST to Stripe API."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{STRIPE_API_BASE}{path}",
                data=data,
                headers=self._headers(),
            )
            body = resp.json()
            if resp.status_code >= 400:
                raise StripeError(f"Stripe API error {resp.status_code}: {body.get('error', {}).get('message', body)}")
            return body

    async def _get(self, path: str, params: dict | None = None) -> dict[str, Any]:
        """GET from Stripe API."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{STRIPE_API_BASE}{path}",
                params=params or {},
                headers=self._headers(),
            )
            body = resp.json()
            if resp.status_code >= 400:
                raise StripeError(f"Stripe API error {resp.status_code}: {body.get('error', {}).get('message', body)}")
            return body

    async def _delete(self, path: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(f"{STRIPE_API_BASE}{path}", headers=self._headers())
            return resp.json()


class StripeBilling:
    """High-level billing operations for OrQuanta.

    Usage:
        billing = StripeBilling()
        customer_id, sub_id = await billing.create_subscription("org-123", "ops@acme.com", "pro")
        await billing.record_gpu_usage("org-123", customer_id, gpu_hours=12.5)
    """

    def __init__(self) -> None:
        self._client = StripeClient()
        # L1 cache backed by PostgreSQL/SQLite persistence (migration 010)
        self._subscriptions: dict[str, SubscriptionInfo] = {}

    def _persist_subscription(self, info: SubscriptionInfo) -> None:
        self._subscriptions[info.org_id] = info
        try:
            from ..database.persistence import upsert_billing_subscription

            upsert_billing_subscription(
                {
                    "org_id": info.org_id,
                    "stripe_customer_id": info.stripe_customer_id,
                    "stripe_subscription_id": info.stripe_subscription_id,
                    "plan": info.plan,
                    "status": info.status,
                    "trial_end": info.trial_end,
                    "current_period_end": info.current_period_end,
                    "cancel_at_period_end": info.cancel_at_period_end,
                    "gpu_spend_managed_usd": info.gpu_spend_managed_usd,
                    "last_event_ts": getattr(info, "last_event_ts", 0),
                    "created_at": info.created_at,
                }
            )
        except Exception as exc:
            logger.debug(f"[Stripe] Subscription persistence fallback to memory: {exc}")

    def _load_subscription(self, org_id: str) -> SubscriptionInfo | None:
        info = self._subscriptions.get(org_id)
        if info is not None:
            return info
        try:
            from ..database.persistence import get_billing_subscription_record

            row = get_billing_subscription_record(org_id)
        except Exception as exc:
            logger.debug(f"[Stripe] Subscription DB read unavailable: {exc}")
            row = None
        if not row:
            return None
        info = SubscriptionInfo(
            org_id=row["org_id"],
            stripe_customer_id=row.get("stripe_customer_id", ""),
            stripe_subscription_id=row.get("stripe_subscription_id") or "",
            plan=row.get("plan", "free"),
            status=row.get("status", "active"),
            trial_end=row.get("trial_end"),
            current_period_end=row.get("current_period_end") or "",
            cancel_at_period_end=bool(row.get("cancel_at_period_end", False)),
            gpu_spend_managed_usd=float(row.get("gpu_spend_managed_usd") or 0.0),
            last_event_ts=int(row.get("last_event_ts") or 0),
            created_at=row.get("created_at") or datetime.now(timezone.utc).isoformat(),
        )
        self._subscriptions[org_id] = info
        return info

    async def create_customer(self, org_id: str, email: str, org_name: str) -> str:
        """Create or retrieve a Stripe customer. Returns customer_id."""
        if not self._client.api_key:
            raise StripeError("Stripe billing is not configured (STRIPE_SECRET_KEY missing).")

        # Check if customer already exists
        result = await self._client._get("/customers/search", {
            "query": f"metadata['org_id']:'{org_id}'"
        })
        customers = result.get("data", [])
        if customers:
            cid = customers[0]["id"]
            logger.info(f"[Stripe] Found existing customer {cid} for org {org_id}")
            return cid

        # Create new customer
        customer = await self._client._post("/customers", {
            "email": email,
            "name": org_name,
            "metadata[org_id]": org_id,
            "metadata[platform]": "orquanta-v4",
        })
        cid = customer["id"]
        logger.info(f"[Stripe] Created customer {cid} for org {org_id}")
        return cid

    async def create_subscription(
        self,
        org_id: str,
        customer_id: str,
        plan: str,
    ) -> tuple[str, str]:
        """Create a subscription with trial. Returns (customer_id, subscription_id)."""
        if not self._client.api_key:
            raise StripeError("Stripe billing is not configured (STRIPE_SECRET_KEY missing).")

        plan_info = PLANS.get(plan)
        price_id = (
            os.getenv(f"STRIPE_{plan.upper()}_PRICE_ID", "")
            or (plan_info.get("price_id") if plan_info else "")
        )
        if not plan_info or not price_id:
            raise ValueError(f"Unknown or unconfigured plan: {plan}")

        try:
            sub = await self._client._post("/subscriptions", {
                "customer": customer_id,
                f"items[0][price]": price_id,
                "trial_period_days": TRIAL_DAYS,
                "metadata[org_id]": org_id,
                "metadata[plan]": plan,
                "payment_behavior": "default_incomplete",
                "expand[]": "latest_invoice.payment_intent",
            })

            sub_id = sub["id"]
            trial_end = sub.get("trial_end")
            period_end = sub.get("current_period_end", "")

            info = SubscriptionInfo(
                org_id=org_id,
                stripe_customer_id=customer_id,
                stripe_subscription_id=sub_id,
                plan=plan,
                status=sub.get("status", "trialing"),
                trial_end=datetime.fromtimestamp(trial_end, tz=timezone.utc).isoformat() if trial_end else None,
                current_period_end=datetime.fromtimestamp(period_end, tz=timezone.utc).isoformat() if period_end else "",
            )
            self._persist_subscription(info)

            logger.info(f"[Stripe] Created subscription {sub_id} for org {org_id} — plan={plan}")
            return customer_id, sub_id

        except StripeError as exc:
            logger.error(f"[Stripe] Create subscription failed: {exc}")
            raise

    async def record_gpu_usage(
        self,
        org_id: str,
        customer_id: str,
        gpu_hours: float,
        description: str = "",
    ) -> None:
        """Report GPU hours usage to Stripe metered billing.
        
        This lets us add usage-based charges on top of the base subscription
        if the customer exceeds their plan's GPU spend allowance.
        """
        meter_id = os.getenv("STRIPE_USAGE_METER_ID", "") or STRIPE_USAGE_METER_ID
        if not self._client.api_key or not meter_id:
            logger.debug(f"[Stripe] Mock usage record: {gpu_hours:.2f} GPU-hours for org {org_id}")
            return

        try:
            await self._client._post("/billing/meter_events", {
                "event_name": "gpu_hours",
                "payload[stripe_customer_id]": customer_id,
                "payload[value]": str(int(gpu_hours * 100)),  # in centi-hours for precision
                "payload[org_id]": org_id,
                "timestamp": str(int(time.time())),
                "identifier": f"usage-{org_id}-{int(time.time())}",
            })
            logger.info(f"[Stripe] Recorded {gpu_hours:.2f} GPU-hours for {org_id}")
        except StripeError as exc:
            logger.error(f"[Stripe] Usage record failed: {exc}")

    async def cancel_subscription(self, org_id: str, at_period_end: bool = True) -> bool:
        """Cancel a subscription (immediately or at period end)."""
        if not self._client.api_key:
            raise StripeError("Stripe billing is not configured (STRIPE_SECRET_KEY missing).")
        info = self._load_subscription(org_id)
        if not info:
            return False

        try:
            if at_period_end:
                await self._client._post(
                    f"/subscriptions/{info.stripe_subscription_id}",
                    {"cancel_at_period_end": "true"}
                )
                info.cancel_at_period_end = True
            else:
                await self._client._delete(f"/subscriptions/{info.stripe_subscription_id}")
                info.status = "canceled"
            self._persist_subscription(info)
            logger.info(f"[Stripe] Cancelled subscription for org {org_id} (period_end={at_period_end})")
            return True
        except StripeError as exc:
            logger.error(f"[Stripe] Cancel subscription failed: {exc}")
            return False

    async def upgrade_plan(self, org_id: str, new_plan: str) -> bool:
        """Upgrade/downgrade subscription to a new plan."""
        if not self._client.api_key:
            raise StripeError("Stripe billing is not configured (STRIPE_SECRET_KEY missing).")
        info = self._load_subscription(org_id)
        if not info:
            return False

        plan_info = PLANS.get(new_plan)
        price_id = (
            os.getenv(f"STRIPE_{new_plan.upper()}_PRICE_ID", "")
            or (plan_info.get("price_id") if plan_info else "")
        )
        if not plan_info or not price_id:
            return False

        try:
            # Get current subscription items
            sub = await self._client._get(f"/subscriptions/{info.stripe_subscription_id}")
            item_id = sub["items"]["data"][0]["id"]

            # Update the price
            await self._client._post(f"/subscriptions/{info.stripe_subscription_id}", {
                f"items[0][id]": item_id,
                f"items[0][price]": price_id,
                "proration_behavior": "always_invoice",
                "metadata[plan]": new_plan,
            })
            info.plan = new_plan
            self._persist_subscription(info)
            logger.info(f"[Stripe] Upgraded org {org_id} to {new_plan}")
            return True
        except StripeError as exc:
            logger.error(f"[Stripe] Plan upgrade failed: {exc}")
            return False

    async def get_subscription(self, org_id: str) -> SubscriptionInfo | None:
        """Get current subscription info (from L1 cache or DB)."""
        return self._load_subscription(org_id)

    async def handle_webhook(self, payload: bytes, signature: str) -> dict[str, Any]:
        """Process Stripe webhook event with durable DB + L1 idempotency."""
        webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "") or STRIPE_WEBHOOK_SECRET
        if not self._client.api_key or not webhook_secret:
            raise ValueError("Stripe webhook verification is not configured.")

        try:
            import stripe
            event = stripe.Webhook.construct_event(
                payload, signature, webhook_secret
            )
        except Exception as exc:
            raise ValueError(f"Webhook signature verification failed: {exc}")

        event_id = str(event.get("id") or "")
        event_type = event["type"]
        event_created = int(event.get("created") or 0)
        event_data = event["data"]["object"]
        meta = event_data.get("metadata") or {}
        sub_details_meta = (event_data.get("subscription_details") or {}).get("metadata") or {}
        parent_sub_meta = ((event_data.get("parent") or {}).get("subscription_details") or {}).get("metadata") or {}
        line_meta = (((event_data.get("lines") or {}).get("data") or [{}])[0]).get("metadata") or {}
        org_id = (
            meta.get("org_id")
            or sub_details_meta.get("org_id")
            or parent_sub_meta.get("org_id")
            or line_meta.get("org_id")
        )

        processed = getattr(self, "_processed_events", None)
        if processed is None:
            processed = set()
            self._processed_events = processed
        if event_id and event_id in processed:
            logger.info(f"[Stripe] Duplicate webhook skipped id={event_id} type={event_type}")
            return {"received": True, "event_id": event_id, "event_type": event_type, "duplicate": True}

        if event_id:
            try:
                from ..database.persistence import record_stripe_webhook_event_if_new

                is_new = record_stripe_webhook_event_if_new(event_id, event_type, org_id)
                if not is_new:
                    processed.add(event_id)
                    logger.info(f"[Stripe] Duplicate DB webhook skipped id={event_id} type={event_type}")
                    return {"received": True, "event_id": event_id, "event_type": event_type, "duplicate": True}
            except Exception as exc:
                logger.debug(f"[Stripe] DB webhook idempotency unavailable, using L1 set: {exc}")

        logger.info(f"[Stripe] Webhook: {event_type} (id={event_id or 'unknown'})")

        stale_ignored = False
        existing_sub = self._load_subscription(org_id) if org_id else None
        existing_ts = getattr(existing_sub, "last_event_ts", 0) if existing_sub else 0
        if event_created > 0 and existing_ts > 0 and event_created < existing_ts:
            stale_ignored = True
            logger.info(
                f"[Stripe] Out-of-order stale webhook ignored id={event_id} "
                f"type={event_type} event_ts={event_created} < current_ts={existing_ts}"
            )

        if not stale_ignored and event_type in ("checkout.session.completed", "customer.subscription.created"):
            if org_id:
                plan = meta.get("plan") or "starter"
                cust_id = str(event_data.get("customer") or "")
                sub_id = str(
                    event_data.get("subscription")
                    if event_type == "checkout.session.completed"
                    else event_data.get("id") or ""
                )
                status = str(event_data.get("status") or "active")
                if status == "complete":
                    status = "active"
                period_end_raw = event_data.get("current_period_end")
                trial_end_raw = event_data.get("trial_end")
                info = existing_sub or SubscriptionInfo(
                    org_id=org_id,
                    stripe_customer_id=cust_id,
                    stripe_subscription_id=sub_id,
                    plan=plan,
                    status=status,
                    trial_end=(
                        datetime.fromtimestamp(trial_end_raw, tz=timezone.utc).isoformat()
                        if isinstance(trial_end_raw, (int, float))
                        else None
                    ),
                    current_period_end=(
                        datetime.fromtimestamp(period_end_raw, tz=timezone.utc).isoformat()
                        if isinstance(period_end_raw, (int, float))
                        else ""
                    ),
                )
                info.stripe_customer_id = cust_id or info.stripe_customer_id
                info.stripe_subscription_id = sub_id or info.stripe_subscription_id
                info.plan = plan or info.plan
                info.status = status
                info.last_event_ts = max(getattr(info, "last_event_ts", 0), event_created)
                self._persist_subscription(info)

        elif not stale_ignored and event_type == "customer.subscription.updated":
            if org_id and existing_sub:
                existing_sub.status = event_data.get("status", existing_sub.status)
                if "cancel_at_period_end" in event_data:
                    existing_sub.cancel_at_period_end = bool(event_data["cancel_at_period_end"])
                if meta.get("plan"):
                    existing_sub.plan = meta["plan"]
                existing_sub.last_event_ts = max(getattr(existing_sub, "last_event_ts", 0), event_created)
                self._persist_subscription(existing_sub)

        elif not stale_ignored and event_type == "customer.subscription.deleted":
            if org_id and existing_sub:
                existing_sub.status = "canceled"
                existing_sub.last_event_ts = max(getattr(existing_sub, "last_event_ts", 0), event_created)
                self._persist_subscription(existing_sub)

        elif not stale_ignored and event_type == "invoice.payment_failed":
            cus_id = event_data.get("customer", "")
            logger.warning(f"[Stripe] Payment failed for customer {cus_id} (org={org_id})")
            if org_id and existing_sub:
                existing_sub.status = "past_due"
                existing_sub.last_event_ts = max(getattr(existing_sub, "last_event_ts", 0), event_created)
                self._persist_subscription(existing_sub)

        elif not stale_ignored and event_type == "invoice.paid":
            logger.info(f"[Stripe] Invoice paid: {event_data.get('id')}")
            if org_id and existing_sub and existing_sub.status == "past_due":
                existing_sub.status = "active"
                existing_sub.last_event_ts = max(getattr(existing_sub, "last_event_ts", 0), event_created)
                self._persist_subscription(existing_sub)

        elif event_type == "customer.subscription.trial_will_end":
            logger.info(f"[Stripe] Trial ending in 3 days for org {org_id}")

        if event_id:
            if len(processed) >= 10000:
                processed.clear()
            processed.add(event_id)

        return {
            "received": True,
            "event_id": event_id,
            "event_type": event_type,
            "duplicate": False,
            "stale_ignored": stale_ignored,
        }

    @staticmethod
    def get_pricing_page() -> dict[str, Any]:
        """Return pricing data for the landing page."""
        return {
            "plans": [
                {**PLANS[p], "id": p}
                for p in ["starter", "pro", "enterprise"]
            ],
            "trial_days": TRIAL_DAYS,
            "note": "All plans include a 14-day free trial. No credit card required until trial ends.",
        }


class StripeError(Exception):
    """Stripe API error."""


# Singleton
_billing: StripeBilling | None = None

def get_billing() -> StripeBilling:
    global _billing
    if _billing is None:
        _billing = StripeBilling()
    return _billing
