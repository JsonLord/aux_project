"""
Shared FastAPI dependencies: API-key → workspace resolution and token gating.

A single workspace API key (minted on the SaaS website) is the only credential
for the REST API and the MCP server. It is read from either:
  * ``Authorization: Bearer <key>``  or
  * ``X-API-Key: <key>``

Unknown / missing keys fall back to a shared ``anonymous`` FREE workspace so the
API is usable out of the box in development. In production, set
``AUX_REQUIRE_API_KEY=1`` to reject unauthenticated requests instead.
"""
from __future__ import annotations

import os
from typing import Optional

from fastapi import Depends, Header, HTTPException

from simulation_backend.core.billing import (
    BillingStore,
    InsufficientTokensError,
    get_billing_store,
)
from simulation_backend.core.hf_auth import is_hf_token, resolve_hf_workspace

ANONYMOUS_WORKSPACE = "anonymous"


def _extract_key(
    authorization: Optional[str],
    x_api_key: Optional[str],
) -> Optional[str]:
    if x_api_key:
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def get_workspace_id(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    x_hf_user: Optional[str] = Header(default=None, alias="X-HF-User"),
    billing: BillingStore = Depends(get_billing_store),
) -> str:
    """Resolve the calling workspace.

    Resolution order:
      1. ``X-HF-User`` header — set by the website after Hugging Face Space
         OAuth sign-in (``hf:<username>``).
      2. An HF user token (``Authorization: Bearer hf_...``) verified via the Hub.
      3. A native workspace API key.
      4. Fallback to a shared ``anonymous`` FREE workspace (dev only).
    """
    from simulation_backend.core.hf_auth import workspace_id_for_hf

    if x_hf_user:
        return workspace_id_for_hf(x_hf_user)

    key = _extract_key(authorization, x_api_key)

    if is_hf_token(key):
        hf_ws = resolve_hf_workspace(key)
        if hf_ws:
            return hf_ws
        raise HTTPException(status_code=401, detail="Invalid Hugging Face token.")

    workspace_id = billing.workspace_for_key(key)
    if workspace_id:
        return workspace_id

    if os.getenv("AUX_REQUIRE_API_KEY") == "1":
        raise HTTPException(
            status_code=401,
            detail="Sign in with Hugging Face or provide a valid API key.",
        )
    return ANONYMOUS_WORKSPACE


def require_tokens(billing: BillingStore, workspace_id: str, cost: int) -> None:
    """Gate an operation on token balance, translating an over-limit FREE
    workspace into HTTP 402 Payment Required with an upgrade hint."""
    try:
        billing.check(workspace_id, cost)
    except InsufficientTokensError as exc:
        raise HTTPException(
            status_code=402,
            detail={
                "error": "insufficient_tokens",
                "message": str(exc),
                "balance": exc.balance,
                "required": exc.required,
                "plan": exc.plan.value,
                "upgrade_url": "/api/v1/usage/upgrade",
            },
        ) from exc


def _capacity_error(message: str, *, limit_name: str, limit: int, plan: str) -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "error": "plan_capacity_exceeded",
            "message": message,
            "limit": limit_name,
            "limit_value": limit,
            "plan": plan,
            "upgrade_url": "/api/v1/usage/upgrade",
        },
    )


def enforce_batch_limit(
    billing: BillingStore, workspace_id: str, requested: int
) -> None:
    """Reject persona batches larger than the plan's per-batch cap.

    FREE is capped to what a Hugging Face Space free tier can generate/run.
    """
    acct = billing.get_account(workspace_id)
    cap = acct.limits.max_personas_per_batch
    if requested > cap:
        raise _capacity_error(
            f"Requested {requested} personas but the {acct.plan.value} plan "
            f"allows {cap} per batch. Upgrade to PRO for larger panels.",
            limit_name="max_personas_per_batch",
            limit=cap,
            plan=acct.plan.value,
        )


def enforce_job_capacity(billing: BillingStore, workspace_id: str) -> None:
    """Reject a new simulation if the workspace is at its concurrent-job cap."""
    acct = billing.get_account(workspace_id)
    if not billing.has_job_capacity(workspace_id):
        cap = acct.limits.max_concurrent_jobs
        raise _capacity_error(
            f"The {acct.plan.value} plan allows {cap} concurrent simulation(s) "
            f"(Hugging Face free-tier hardware). Wait for a run to finish or "
            f"upgrade to PRO.",
            limit_name="max_concurrent_jobs",
            limit=cap,
            plan=acct.plan.value,
        )
