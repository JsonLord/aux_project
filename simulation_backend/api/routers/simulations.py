"""
/api/v1/simulations  –  Simulation job management endpoints.
"""
from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException

from simulation_backend.api.deps import (
    enforce_job_capacity,
    get_workspace_id,
    require_tokens,
)
from simulation_backend.core.billing import (
    BillingStore,
    estimate_test_cost,
    get_billing_store,
)
from simulation_backend.core.job_store import JobStore, get_job_store
from simulation_backend.core.models import (
    SimulationStatus,
    StartSimulationRequest,
)
from simulation_backend.core.orchestrator import (
    SimulationOrchestrator,
    get_orchestrator,
)
from simulation_backend.core.persona_manager import (
    PersonaManager,
    get_persona_manager,
)

log = logging.getLogger("simulation_backend.api.simulations")
router = APIRouter(prefix="/api/v1/simulations", tags=["Simulations"])


@router.post(
    "",
    response_model=SimulationStatus,
    status_code=202,
    summary="Start a new simulation (async)",
)
def start_simulation(
    body: StartSimulationRequest,
    orchestrator: SimulationOrchestrator = Depends(get_orchestrator),
    job_store: JobStore = Depends(get_job_store),
    persona_manager: PersonaManager = Depends(get_persona_manager),
    billing: BillingStore = Depends(get_billing_store),
    workspace_id: str = Depends(get_workspace_id),
) -> SimulationStatus:
    """
    Enqueues a simulation job. Returns immediately with a *job_id* that can
    be polled via GET /api/v1/simulations/{job_id}.

    Cost is metered in tokens: ``TEST_COST_PER_PERSONA_ROUND`` per persona per
    round. FREE workspaces over their grant get HTTP 402 (upgrade to PRO).
    """
    # Enforce the plan's concurrent-job cap (Hugging Face free tier = 1).
    enforce_job_capacity(billing, workspace_id)

    # Estimate token cost from the focus group size, then gate before doing work.
    group = persona_manager.get_group(body.focus_group_id)
    persona_count = group.agent_count if group else 1
    rounds = max(body.parameters.max_rounds, 1)
    cost = estimate_test_cost(persona_count, rounds)
    require_tokens(billing, workspace_id, cost)

    job_id = orchestrator.enqueue(body)
    job = job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=500, detail="Job creation failed")

    # Charge once the job is safely enqueued, and track it against the
    # workspace's concurrent-job budget. Refund + release happen when the job
    # finishes (failure → refund; any terminal state → release the slot).
    billing.charge(workspace_id, cost, operation="test", job_id=job_id)
    billing.begin_job(workspace_id, job_id)
    job_store.on_failure(
        job_id,
        lambda: billing.refund(
            workspace_id, cost, operation="refund", job_id=job_id
        ),
    )
    job_store.on_done(
        job_id,
        lambda: billing.end_job(workspace_id, job_id),
    )
    return job


@router.get(
    "",
    response_model=List[SimulationStatus],
    summary="List all simulation jobs",
)
def list_simulations(
    job_store: JobStore = Depends(get_job_store),
) -> List[SimulationStatus]:
    return job_store.list_all()


@router.get(
    "/{job_id}",
    response_model=SimulationStatus,
    summary="Poll the status of a simulation job",
)
def get_simulation(
    job_id: str,
    job_store: JobStore = Depends(get_job_store),
) -> SimulationStatus:
    job = job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.delete(
    "/{job_id}",
    summary="Cancel a running simulation job",
)
def cancel_simulation(
    job_id: str,
    job_store: JobStore = Depends(get_job_store),
) -> dict:
    cancelled = job_store.cancel(job_id)
    return {"success": cancelled, "job_id": job_id}
