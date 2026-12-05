"""
OrQuanta  -  Stripe Billing API Router
=====================================
Handles:
  GET  /api/v1/billing/plans               -  Return available plans + pricing
  GET  /api/v1/billing/subscription        -  Get current user's subscription
  POST /api/v1/billing/checkout            -  Create Stripe checkout session
  POST /api/v1/billing/portal              -  Create customer portal session
  POST /api/v1/webhooks/stripe             -  Stripe webhook endpoint
  POST /api/v1/billing/subscribe           -  Subscribe to a plan (direct API)
  DELETE /api/v1/billing/subscription      -  Cancel subscription

These endpoints are already mounted in v4/api/main.py under the /api/v1/billing prefix.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logger = logging.getLogger("orquanta.api.billing")

router = APIRouter(prefix="/api/v1/billing", tags=["Billing"])
webhook_router = APIRouter(prefix="/api/v1/webhooks", tags=["Webhooks"])

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
APP_URL = os.getenv("APP_URL", "https://orquanta.com")


def _stripe_secret() -> str:
    return os.getenv("STRIPE_SECRET_KEY", "") or STRIPE_SECRET_KEY


def _stripe_publishable() -> str:
    return os.getenv("STRIPE_PUBLISHABLE_KEY", "") or STRIPE_PUBLISHABLE_KEY


def _stripe_webhook_secret() -> str:
    return os.getenv("STRIPE_WEBHOOK_SECRET", "") or STRIPE_WEBHOOK_SECRET


def _billing_org_id(current_user: dict) -> str:
    org_id = current_user.get("org_id")
    if org_id:
        return str(org_id)
    user_id = current_user.get("sub", "")
    if user_id:
        return f"org-{user_id}"
    return f"org-{current_user.get('email', 'unknown')}"


# -- Schemas --------------------------------------------------------------------

class SubscribeRequest(BaseModel):
    plan: str        # starter | pro | enterprise
    email: str
    org_name: Optional[str] = "My Organization"


class CheckoutRequest(BaseModel):
    plan: str
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None


# -- Dependency: real JWT auth (shared with the rest of the API) ---------------
# FIXED: was a local mock that always returned a fake user and org_id.
# Now uses the same middleware as every other protected endpoint.
from ..middleware.auth import get_current_user  # noqa: E402


# -- Endpoints -----------------------------------------------------------------

@router.get("/plans")
async def get_plans():
    """Return available subscription plans and pricing."""
    try:
        from ...billing.stripe_integration import StripeBilling
        data = StripeBilling.get_pricing_page()
    except Exception:
        data = {}
    data["stripe_enabled"] = bool(_stripe_secret())
    data["stripe_publishable_key"] = _stripe_publishable()
    return data


@router.get("/subscription")
async def get_subscription(
    current_user: dict = Depends(get_current_user),
):
    """Get the authenticated user's subscription status."""
    stripe_enabled = bool(_stripe_secret())
    try:
        from ...billing.stripe_integration import get_billing
        org_id = _billing_org_id(current_user)
        billing = get_billing()
        sub = await billing.get_subscription(org_id)
        if not sub:
            return {"status": "free", "plan": "free", "stripe_enabled": stripe_enabled}
        return {**sub.to_dict(), "stripe_enabled": stripe_enabled}
    except Exception as exc:
        logger.error(f"Get subscription error: {exc}")
        return {"status": "free", "plan": "free", "stripe_enabled": stripe_enabled}


@router.get("/usage-summary")
async def get_billing_usage_summary(
    current_user: dict = Depends(get_current_user),
):
    """Return combined subscription tier + persisted inference/usage spend summary."""
    from ...database.workspace_persistence import get_usage_summary
    from ...billing.stripe_integration import get_billing

    org_id = _billing_org_id(current_user)
    user_id = current_user.get("sub", "")
    usage = get_usage_summary(user_id=user_id, organization_id=current_user.get("org_id"))
    sub_plan = "free"
    sub_status = "free"
    gpu_spend = 0.0
    try:
        sub = await get_billing().get_subscription(org_id)
        if sub:
            sub_plan = sub.plan
            sub_status = sub.status
            gpu_spend = float(getattr(sub, "gpu_spend_managed_usd", 0.0) or 0.0)
    except Exception:
        pass
    return {
        "org_id": org_id,
        "plan": sub_plan,
        "subscription_status": sub_status,
        "stripe_enabled": bool(_stripe_secret()),
        "inference_usage": usage,
        "gpu_spend_managed_usd": round(gpu_spend, 4),
    }


@router.post("/checkout")
async def create_checkout_session(
    body: CheckoutRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Create a Stripe Checkout session for the authenticated user.
    Frontend redirects user to the Stripe-hosted checkout page.
    """
    secret_key = _stripe_secret()
    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Stripe billing is not configured (STRIPE_SECRET_KEY missing).",
        )

    try:
        import stripe
        stripe.api_key = secret_key

        from ...billing.stripe_integration import PLANS
        plan_info = PLANS.get(body.plan)
        price_id = (
            os.getenv(f"STRIPE_{body.plan.upper()}_PRICE_ID", "")
            or (plan_info.get("price_id") if plan_info else "")
        )
        if not plan_info or not price_id:
            raise HTTPException(status_code=400, detail=f"Unknown or unconfigured plan: {body.plan}")

        success = body.success_url or f"{APP_URL}/app/billing?success=true"
        cancel = body.cancel_url or f"{APP_URL}/app/billing?cancelled=true"

        # Tag the session with the real user so the webhook can look them up
        user_email = current_user.get("email", "")
        user_id = current_user.get("sub", "")
        org_id = _billing_org_id(current_user)

        session = stripe.checkout.Session.create(
            mode="subscription",
            customer_email=user_email or None,
            line_items=[{"price": price_id, "quantity": 1}],
            subscription_data={"trial_period_days": 14, "metadata": {"org_id": org_id, "plan": body.plan}},
            metadata={"user_id": user_id, "user_email": user_email, "org_id": org_id, "plan": body.plan},
            success_url=success + "&session_id={CHECKOUT_SESSION_ID}",
            cancel_url=cancel,
            allow_promotion_codes=True,
        )
        return {"checkout_url": session.url, "session_id": session.id}

    except HTTPException:
        raise
    except Exception as exc:  # stripe.error.StripeError or import error
        logger.error(f"Stripe checkout error: {exc}")
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/portal")
async def create_portal_session(
    current_user: dict = Depends(get_current_user),
):
    """Create a Stripe Customer Portal session for the authenticated user."""
    secret_key = _stripe_secret()
    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Stripe billing portal is not configured (STRIPE_SECRET_KEY missing).",
        )

    try:
        import stripe
        from ...billing.stripe_integration import get_billing
        stripe.api_key = secret_key

        org_id = _billing_org_id(current_user)
        sub = await get_billing().get_subscription(org_id)
        customer_id = getattr(sub, "stripe_customer_id", "") if sub else ""
        if not customer_id:
            user_email = current_user.get("email", "")
            customers = stripe.Customer.list(email=user_email, limit=1)
            if not customers.data:
                raise HTTPException(status_code=404, detail="No Stripe customer found for this account.")
            customer_id = customers.data[0].id

        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=f"{APP_URL}/app/billing",
        )
        return {"portal_url": session.url}

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Portal session error: {exc}")
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/subscribe")
async def subscribe(
    body: SubscribeRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Subscribe to a plan directly via API (for SDK/CLI users).
    Creates Stripe customer + subscription with 14-day trial.
    """
    if not _stripe_secret():
        raise HTTPException(
            status_code=503,
            detail="Stripe billing is not configured (STRIPE_SECRET_KEY missing).",
        )
    try:
        from ...billing.stripe_integration import get_billing
        billing = get_billing()

        user_email = current_user.get("email", body.email)
        org_id = _billing_org_id(current_user)

        customer_id = await billing.create_customer(org_id, user_email, body.org_name or "")
        cust_id, sub_id = await billing.create_subscription(org_id, customer_id, body.plan)

        return {
            "success": True,
            "org_id": org_id,
            "customer_id": cust_id,
            "subscription_id": sub_id,
            "plan": body.plan,
            "trial_days": 14,
            "message": f"Subscribed to {body.plan} plan with 14-day free trial",
        }
    except Exception as exc:
        logger.error(f"Subscribe error: {exc}")
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/subscription")
async def cancel_subscription(
    at_period_end: bool = True,
    current_user: dict = Depends(get_current_user),
):
    """Cancel the authenticated user's subscription."""
    if not _stripe_secret():
        raise HTTPException(
            status_code=503,
            detail="Stripe billing is not configured (STRIPE_SECRET_KEY missing).",
        )
    try:
        from ...billing.stripe_integration import get_billing
        billing = get_billing()
        org_id = _billing_org_id(current_user)
        ok = await billing.cancel_subscription(org_id, at_period_end)
        if ok:
            return {"success": True, "message": "Subscription cancelled successfully."}
        return {"success": False, "message": "No active subscription found."}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# -- Webhook -------------------------------------------------------------------

@webhook_router.post("/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(None, alias="stripe-signature"),
):
    """
    Stripe webhook endpoint — signature-verified.
    Register at: https://dashboard.stripe.com/webhooks
    URL: https://orquanta.com/api/v1/webhooks/stripe
    Events: customer.subscription.*, invoice.paid, invoice.payment_failed
    Requires: STRIPE_WEBHOOK_SECRET env var (from Stripe dashboard).
    """
    payload = await request.body()

    if not stripe_signature:
        raise HTTPException(status_code=400, detail="Missing stripe-signature header")

    webhook_secret = _stripe_webhook_secret()
    if not _stripe_secret() or not webhook_secret:
        raise HTTPException(
            status_code=503,
            detail="Stripe webhook verification not configured.",
        )

    try:
        from ...billing.stripe_integration import get_billing
        billing = get_billing()
        result = await billing.handle_webhook(payload, stripe_signature)
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.error(f"Webhook processing error: {exc}")
        raise HTTPException(status_code=500, detail="Webhook processing failed")
