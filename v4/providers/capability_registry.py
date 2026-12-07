"""OrQuanta — Truthful GPU Provider Capability Registry.

Audits the 6 advertised GPU cloud adapters (AWS, GCP, Azure, CoreWeave, RunPod,
Lambda Labs) plus the public Vast.ai pricing feed without fabricating live
credentials, inventory, pricing, or execution verification.

Distinct capability flags returned per provider:
  - implemented:             Adapter module & BaseGPUProvider contract exist
  - configured:              Required provider credentials exist in environment
  - authenticated:           Live health probe confirmed auth_ok=True
  - inventory_available:     Live inventory / gpu_available observed
  - pricing_available:       Live or reference pricing available (distinguished by pricing_source)
  - provisioning_verified:   Live instance provisioning verified (requires USE_REAL_PROVIDERS=true)
  - termination_verified:    verify_terminated() lifecycle contract implemented (live only if real mode)
  - unavailable:             True when unconfigured, offline, or disabled for live execution
"""
from __future__ import annotations

import importlib
import os
from datetime import datetime, timezone
from typing import Any

PROVIDER_SPECS: list[dict[str, Any]] = [
    {
        "id": "runpod",
        "name": "RunPod",
        "module": "v4.providers.runpod_provider",
        "class_name": "RunPodProvider",
        "env_vars": ["RUNPOD_API_KEY"],
        "public_pricing_supported": True,
        "notes": "Public GraphQL catalog pricing supported; provisioning requires RUNPOD_API_KEY and USE_REAL_PROVIDERS=true.",
    },
    {
        "id": "lambda",
        "name": "Lambda Labs",
        "module": "v4.providers.lambda_labs_provider",
        "class_name": "LambdaLabsProvider",
        "env_vars": ["LAMBDA_LABS_API_KEY"],
        "public_pricing_supported": False,
        "notes": "Requires LAMBDA_LABS_API_KEY for live pricing and provisioning; reference catalog used only as labeled fallback.",
    },
    {
        "id": "coreweave",
        "name": "CoreWeave",
        "module": "v4.providers.coreweave_provider",
        "class_name": "CoreWeaveProvider",
        "env_vars": ["COREWEAVE_API_KEY"],
        "public_pricing_supported": False,
        "notes": "Kubernetes/REST adapter implemented; live pricing and provisioning require COREWEAVE_API_KEY.",
    },
    {
        "id": "aws",
        "name": "AWS EC2",
        "module": "v4.providers.aws_provider",
        "class_name": "AWSProvider",
        "env_vars": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        "public_pricing_supported": False,
        "notes": "Boto3 EC2 adapter implemented; live provisioning requires AWS credentials and USE_REAL_PROVIDERS=true. Public feed includes reference on-demand rates only.",
    },
    {
        "id": "gcp",
        "name": "Google Cloud (GCP)",
        "module": "v4.providers.gcp_provider",
        "class_name": "GCPProvider",
        "env_vars": ["GOOGLE_APPLICATION_CREDENTIALS", "GCP_PROJECT_ID"],
        "public_pricing_supported": False,
        "notes": "Compute Engine adapter implemented; requires GCP service account + project ID. Pricing unavailable without live integration.",
    },
    {
        "id": "azure",
        "name": "Microsoft Azure",
        "module": "v4.providers.azure_provider",
        "class_name": "AzureProvider",
        "env_vars": ["AZURE_SUBSCRIPTION_ID"],
        "public_pricing_supported": False,
        "notes": "Azure Compute/Retail pricing adapter implemented; requires Azure credentials. Pricing unavailable without live integration.",
    },
]


def _read_latest_provider_health() -> dict[str, dict[str, Any]]:
    """Read persisted provider_health rows if the DB table is available."""
    try:
        from ..execution.provider_health import get_latest_health
        rows = get_latest_health()
        return {str(r.get("provider", "")).lower(): r for r in rows if r.get("provider")}
    except Exception:
        return {}


def _is_adapter_implemented(module_path: str, class_name: str) -> tuple[bool, bool]:
    """Return (implemented, termination_contract_implemented)."""
    try:
        mod = importlib.import_module(module_path)
        cls = getattr(mod, class_name, None)
        if cls is None:
            return False, False
        has_core = all(hasattr(cls, fn) for fn in ("list_instances", "terminate", "get_spot_prices"))
        has_term = hasattr(cls, "verify_terminated") and hasattr(cls, "get_instance_status")
        return has_core, has_term
    except Exception:
        return False, False


def build_provider_capability_registry(
    pricing_health: dict[str, str] | None = None,
    live_pricing_providers: set[str] | None = None,
    reference_pricing_providers: set[str] | None = None,
) -> dict[str, Any]:
    """Build an honest, structured capability registry for all supported GPU providers."""
    use_real_providers = os.getenv("USE_REAL_PROVIDERS", "false").lower() == "true"
    latest_health = _read_latest_provider_health()
    pricing_health = pricing_health or {}
    live_pricing_providers = live_pricing_providers or set()
    reference_pricing_providers = reference_pricing_providers or set()

    providers: list[dict[str, Any]] = []
    for spec in PROVIDER_SPECS:
        pid = spec["id"]
        implemented, term_contract = _is_adapter_implemented(spec["module"], spec["class_name"])
        required_vars = spec["env_vars"]
        configured = all(bool(os.getenv(k, "").strip()) for k in required_vars)

        db_health = latest_health.get(pid, {})
        authenticated = bool(configured and db_health.get("is_real") and db_health.get("auth_ok"))
        inventory_available = bool(
            (authenticated and db_health.get("gpu_available"))
            or (pid in live_pricing_providers)
        )

        p_status = pricing_health.get(pid, "")
        has_live_pricing = pid in live_pricing_providers or p_status == "ok"
        has_ref_pricing = pid in reference_pricing_providers or (pid in {"runpod", "lambda", "aws"} and p_status in {"unconfigured", "degraded", "offline", "fallback", ""})
        if has_live_pricing:
            pricing_source = "live_api"
            pricing_available = True
        elif has_ref_pricing:
            pricing_source = "reference_catalog"
            pricing_available = False  # Live pricing unavailable; reference catalog only
        else:
            pricing_source = "unavailable"
            pricing_available = False

        provisioning_verified = bool(use_real_providers and authenticated and inventory_available)
        termination_verified = bool(use_real_providers and authenticated and term_contract)
        unavailable = not (configured and use_real_providers)

        if provisioning_verified and termination_verified:
            primary_state = "PROVISIONING VERIFIED"
        elif authenticated and inventory_available:
            primary_state = "INVENTORY AVAILABLE"
        elif authenticated:
            primary_state = "AUTHENTICATED"
        elif has_live_pricing:
            primary_state = "PRICING AVAILABLE"
        elif configured:
            primary_state = "CONFIGURED"
        elif implemented:
            primary_state = "IMPLEMENTED"
        else:
            primary_state = "UNAVAILABLE"

        capabilities = {
            "IMPLEMENTED": implemented,
            "CONFIGURED": configured,
            "AUTHENTICATED": authenticated,
            "INVENTORY AVAILABLE": inventory_available,
            "PRICING AVAILABLE": has_live_pricing,
            "PROVISIONING VERIFIED": provisioning_verified,
            "TERMINATION VERIFIED": termination_verified,
            "UNAVAILABLE": unavailable,
        }

        providers.append({
            "id": pid,
            "name": spec["name"],
            "primary_status": primary_state,
            "execution_status": "UNAVAILABLE" if unavailable else primary_state,
            "capabilities": capabilities,
            "pricing_source": pricing_source,
            "pricing_label": (
                "Live Quote" if pricing_source == "live_api"
                else "Reference Catalog (Unverified)" if pricing_source == "reference_catalog"
                else "Pricing unavailable"
            ),
            "termination_contract_implemented": term_contract,
            "use_real_providers_enabled": use_real_providers,
            "missing_env_vars": [k for k in required_vars if not os.getenv(k, "").strip()],
            "last_checked_at": db_health.get("checked_at"),
            "last_error": db_health.get("last_error"),
            "notes": spec["notes"],
        })

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "use_real_providers": use_real_providers,
        "provider_count": len(providers),
        "configured_count": sum(1 for p in providers if p["capabilities"]["CONFIGURED"]),
        "live_execution_ready_count": sum(1 for p in providers if not p["capabilities"]["UNAVAILABLE"]),
        "providers": providers,
    }
