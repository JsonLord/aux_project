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
    billing: BillingStore = Depends(get_billing_store),
) -> str:
    """Resolve the calling workspace from the request's API key."""
    key = _extract_key(authorization, x_api_key)
    workspace_id = billing.workspace_for_key(key)
    if workspace_id:
        return workspace_id

    if os.getenv("AUX_REQUIRE_API_KEY") == "1":
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid API key.",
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
