# Copyright 2026 OrQuanta — Apache License 2.0
# Copyright 2024 OrQuanta Authors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
OrQuanta Phase 3G — Benchmark API Router.

POST   /api/v1/benchmarks                   — start a benchmark run
GET    /api/v1/benchmarks                   — list runs
GET    /api/v1/benchmarks/{id}              — get single result
GET    /api/v1/benchmarks/compare           — compare two runs (?a=id1&b=id2)
GET    /api/v1/benchmarks/leaderboard       — ranked results (?model_id=x)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..middleware.auth import get_current_user as _real_get_current_user

bench_router = APIRouter(prefix="/api/v1/benchmarks", tags=["benchmarks"])


# ---------------------------------------------------------------------------
# Auth dependency — enforces real JWT auth and maps the authenticated identity
# to the tenant_id/user_id contract these endpoints expect.
# ---------------------------------------------------------------------------

async def _get_current_user(
    current_user: Dict[str, Any] = Depends(_real_get_current_user),
) -> Dict[str, Any]:
    return {
        "user_id": current_user.get("sub", ""),
        "tenant_id": current_user.get("org_id") or current_user.get("sub", ""),
        "role": current_user.get("role", "user"),
        "email": current_user.get("email", ""),
    }


# ---------------------------------------------------------------------------
# Request model
# ---------------------------------------------------------------------------

class BenchmarkRequest(BaseModel):
    model_id: str
    deployment_id: str
    num_requests: int = 50
    concurrency: int = 4
    context_length: int = 512
    prompt_tokens: int = 128
    seed: int = 42


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@bench_router.post("", status_code=202)
def start_benchmark(body: BenchmarkRequest, current_user: Dict = Depends(_get_current_user)):
    """
    Start a benchmark run against a deployment.
    If deployment is not real (is_real=False), result will carry is_mock=True.
    """
    from v4.inference.benchmark_engine import BenchmarkConfig, BenchmarkRunner

    # Resolve the deployment from the REAL in-memory store (vllm_adapter),
    # which holds DeploymentRecord objects. The previous code imported a
    # non-existent engine_interface._DEPLOYMENTS and treated entries as dicts,
    # so readiness/tenant checks never ran and every benchmark silently used
    # mock data. We now enforce tenant scope + readiness and read the correct
    # field (inference_endpoint).
    endpoint_url = ""
    is_real = False
    engine = "unknown"
    dep = None
    try:
        from v4.inference.vllm_adapter import _DEPLOYMENTS as _REAL_DEPLOYMENTS
        dep = _REAL_DEPLOYMENTS.get(body.deployment_id)
    except Exception:
        dep = None

    if dep is not None:
        tenant_id = current_user.get("tenant_id") or ""
        dep_org = getattr(dep, "organization_id", "") or ""
        if dep_org and dep_org != tenant_id:
            raise HTTPException(status_code=404, detail="Deployment not found.")
        status = getattr(dep, "status", "")
        if status != "ready":
            raise HTTPException(
                status_code=409,
                detail=f"Deployment '{body.deployment_id}' is not ready (status: {status}). Cannot benchmark."
            )
        endpoint_url = getattr(dep, "inference_endpoint", None) or ""
        engine = getattr(dep, "engine", "unknown") or "unknown"
        is_real = bool(getattr(dep, "is_real", False)) and bool(endpoint_url)
    # Unknown deployment IDs fall through to synthetic mock mode (clearly labelled).

    config = BenchmarkConfig(
        model_id=body.model_id,
        engine=engine,
        context_length=body.context_length,
        num_requests=body.num_requests,
        concurrency=body.concurrency,
        prompt_tokens=body.prompt_tokens,
    )

    runner = BenchmarkRunner(endpoint_url=endpoint_url, is_real=is_real)
    result = runner.run(config, seed=body.seed)

    return {
        **result.to_dict(),
        "note": (
            "Benchmark ran against a live endpoint."
            if result.is_measured
            else "Benchmark is SYNTHETIC MOCK DATA — no real GPU execution occurred."
        ),
    }


@bench_router.get("")
def list_benchmarks(
    model_id: Optional[str] = Query(None),
    current_user: Dict = Depends(_get_current_user),
):
    from v4.inference.benchmark_engine import list_benchmarks as _list
    results = _list(model_id=model_id)
    return [r.to_dict() for r in results]


@bench_router.get("/compare")
def compare_benchmarks(
    a: str = Query(..., description="Benchmark ID A"),
    b: str = Query(..., description="Benchmark ID B"),
    current_user: Dict = Depends(_get_current_user),
):
    from v4.inference.benchmark_engine import compare_benchmarks as _cmp
    from dataclasses import asdict
    result = _cmp(a, b)
    if result is None:
        raise HTTPException(status_code=404, detail="One or both benchmark IDs not found")
    return asdict(result)


@bench_router.get("/leaderboard")
def leaderboard(
    model_id: Optional[str] = Query(None),
    current_user: Dict = Depends(_get_current_user),
):
    from v4.inference.benchmark_engine import get_leaderboard
    results = get_leaderboard(model_id=model_id)
    return [r.to_dict() for r in results]


@bench_router.get("/{benchmark_id}")
def get_benchmark(benchmark_id: str, current_user: Dict = Depends(_get_current_user)):
    from v4.inference.benchmark_engine import get_benchmark as _get
    result = _get(benchmark_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Benchmark not found")
    return result.to_dict()
