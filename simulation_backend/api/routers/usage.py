"""
/api/v1/usage  –  Token balance, pricing, and plan management.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from simulation_backend.api.deps import get_workspace_id
from simulation_backend.core.billing import (
    FREE_TOKEN_GRANT,
    PLAN_LIMITS,
    PRO_MONTHLY_ALLOTMENT,
    TEST_COST_PER_PERSONA_ROUND,
    TOKEN_COSTS,
    BillingStore,
    Plan,
    get_billing_store,
)

log = logging.getLogger("simulation_backend.api.usage")
router = APIRouter(prefix="/api/v1/usage", tags=["Usage & Billing"])


class UpgradeRequest(BaseModel):
    plan: Plan = Plan.PRO


@router.get("", summary="Current token balance & plan for the workspace")
def get_usage(
    workspace_id: str = Depends(get_workspace_id),
    billing: BillingStore = Depends(get_billing_store),
) -> dict:
    return billing.get_account(workspace_id).summary()


@router.get("/pricing", summary="Token cost table & plan limits")
def get_pricing() -> dict:
    return {
        "free_token_grant": FREE_TOKEN_GRANT,
        "pro_monthly_allotment": PRO_MONTHLY_ALLOTMENT,
        "operation_costs": TOKEN_COSTS,
        "test_cost_per_persona_round": TEST_COST_PER_PERSONA_ROUND,
        "currency": "tokens",
        "plan_limits": {
            plan.value: {
                "hardware": lim.hardware,
                "token_grant": lim.token_grant,
                "max_browser_sessions": lim.max_browser_sessions,
                "max_personas_per_batch": lim.max_personas_per_batch,
                "max_concurrent_jobs": lim.max_concurrent_jobs,
                "max_focus_groups": lim.max_focus_groups,
            }
            for plan, lim in PLAN_LIMITS.items()
        },
    }


@router.post("/upgrade", summary="Upgrade the workspace to a paid plan")
def upgrade(
    body: UpgradeRequest,
    workspace_id: str = Depends(get_workspace_id),
    billing: BillingStore = Depends(get_billing_store),
) -> dict:
    """Move the workspace onto a paid plan.

    In production this is a no-op endpoint that initiates Stripe checkout and the
    actual plan change is applied by the Stripe webhook. Here it applies the
    upgrade directly so the metering flow is exercisable end-to-end.
    """
    acct = billing.upgrade(workspace_id, body.plan)
    log.info("workspace %s upgraded to %s", workspace_id, acct.plan.value)
    return acct.summary()
