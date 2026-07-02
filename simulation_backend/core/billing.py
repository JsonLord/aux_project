"""
Token-based usage metering & plan enforcement.

Users spend **tokens** (usage credits — not auth tokens) on metered operations.
Every workspace starts on the FREE plan with a one-time grant of
``FREE_TOKEN_GRANT`` (1000) tokens. When a FREE workspace would exceed its
grant, the operation is blocked with ``InsufficientTokensError`` and the caller
is told to upgrade to PRO. PRO workspaces have a larger monthly allotment and
may run into metered overage instead of being hard-blocked.

This is intentionally a lightweight, in-memory store (mirroring ``JobStore``).
For production, back ``BillingStore`` with Postgres and emit the ledger entries
to your metering/billing pipeline (e.g. Stripe).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional


# ── Plans ───────────────────────────────────────────────────────────────────────

class Plan(str, Enum):
    FREE = "free"
    PRO = "pro"


#: One-time token grant for a FREE workspace. Once spent, the workspace is hard
#: -blocked until it upgrades to PRO.
FREE_TOKEN_GRANT = 1000

#: Monthly token allotment included with a PRO subscription. Beyond this, PRO
#: workspaces accrue metered overage (billed) rather than being blocked.
PRO_MONTHLY_ALLOTMENT = 50_000


# ── Plan capacity limits ────────────────────────────────────────────────────────
#
# FREE accounts are constrained to what a **Hugging Face Space free tier**
# ("CPU basic": 2 vCPU · 16 GB RAM · ~50 GB ephemeral disk, sleeps when idle)
# can actually serve. With ~0.5–1 vCPU per stealth-Chromium session, 2 vCPU
# realistically supports ~2 concurrent browser sessions, so the free hardware —
# not just the token grant — is the real ceiling.

@dataclass(frozen=True)
class PlanLimits:
    hardware: str               # human-readable hardware label
    token_grant: int            # included tokens
    max_browser_sessions: int   # concurrent Mode-2 Chromium sessions
    max_personas_per_batch: int # personas per generation request
    max_concurrent_jobs: int    # simultaneous simulations per workspace
    max_focus_groups: int       # stored panels (ephemeral disk on free Spaces)


PLAN_LIMITS: Dict[Plan, PlanLimits] = {
    Plan.FREE: PlanLimits(
        hardware="hf-space-cpu-basic-free (2 vCPU · 16 GB · ephemeral)",
        token_grant=FREE_TOKEN_GRANT,
        max_browser_sessions=2,
        max_personas_per_batch=10,
        max_concurrent_jobs=1,
        max_focus_groups=5,
    ),
    Plan.PRO: PlanLimits(
        hardware="dedicated worker (8 vCPU · 16 GB)",
        token_grant=PRO_MONTHLY_ALLOTMENT,
        max_browser_sessions=8,
        max_personas_per_batch=50,
        max_concurrent_jobs=8,
        max_focus_groups=1000,
    ),
}


def limits_for(plan: "Plan") -> PlanLimits:
    return PLAN_LIMITS[plan]


# ── Token cost table ────────────────────────────────────────────────────────────
#
# Costs are expressed in tokens and reflect the *relative* backend cost of each
# operation (LLM tokens + browser-minutes). Tune these against real cost data;
# they are the single source of truth for pricing and for the /usage estimates.

#: Flat per-call costs.
TOKEN_COSTS: Dict[str, int] = {
    "render":   1,    # browser-minutes only, no LLM — one device render
    "critique": 1,    # single screenshot, one vision call — the fast inner loop
    "scan":    10,    # multi-viewport screenshots + heuristics + vision critique
}

#: Per-persona, per-round cost for a simulation/test run (each persona = an LLM
#: call). A 5-persona, 1-round content test therefore costs 10 tokens.
TEST_COST_PER_PERSONA_ROUND = 2


def cost_for(operation: str, units: int = 1) -> int:
    """Token cost of a flat-rate operation (``render``/``critique``/``scan``)."""
    if operation not in TOKEN_COSTS:
        raise KeyError(f"Unknown metered operation: {operation!r}")
    return TOKEN_COSTS[operation] * max(units, 1)


def estimate_test_cost(persona_count: int, rounds: int = 1) -> int:
    """Token cost of a simulation/test run over ``persona_count`` personas."""
    persona_count = max(persona_count, 1)
    rounds = max(rounds, 1)
    return TEST_COST_PER_PERSONA_ROUND * persona_count * rounds


# ── Errors ──────────────────────────────────────────────────────────────────────

class InsufficientTokensError(Exception):
    """Raised when a FREE workspace would exceed its token grant."""

    def __init__(self, *, balance: int, required: int, plan: Plan) -> None:
        self.balance = balance
        self.required = required
        self.plan = plan
        super().__init__(
            f"Insufficient tokens: need {required}, have {balance} "
            f"(plan={plan.value}). Upgrade to PRO to continue."
        )


# ── Ledger & account ────────────────────────────────────────────────────────────

@dataclass
class LedgerEntry:
    timestamp: datetime
    operation: str
    delta: int            # negative = charge, positive = grant/refund
    balance_after: int
    job_id: Optional[str] = None


@dataclass
class Account:
    workspace_id: str
    plan: Plan = Plan.FREE
    included_tokens: int = FREE_TOKEN_GRANT
    used_tokens: int = 0
    ledger: List[LedgerEntry] = field(default_factory=list)

    @property
    def balance(self) -> int:
        """Tokens remaining in the included allotment (can go negative for PRO
        overage, but is reported clamped at 0 in :meth:`summary`)."""
        return self.included_tokens - self.used_tokens

    @property
    def allow_overage(self) -> bool:
        """PRO workspaces are billed for overage rather than hard-blocked."""
        return self.plan is Plan.PRO

    @property
    def limits(self) -> PlanLimits:
        """Capacity limits for this account's plan (HF free tier for FREE)."""
        return PLAN_LIMITS[self.plan]

    def can_afford(self, cost: int) -> bool:
        return self.allow_overage or cost <= self.balance

    def summary(self) -> Dict[str, object]:
        lim = self.limits
        return {
            "workspace_id": self.workspace_id,
            "plan": self.plan.value,
            "included_tokens": self.included_tokens,
            "used_tokens": self.used_tokens,
            "balance": max(self.balance, 0),
            "overage_tokens": max(-self.balance, 0) if self.allow_overage else 0,
            "blocked": not self.can_afford(1),
            "limits": {
                "hardware": lim.hardware,
                "max_browser_sessions": lim.max_browser_sessions,
                "max_personas_per_batch": lim.max_personas_per_batch,
                "max_concurrent_jobs": lim.max_concurrent_jobs,
                "max_focus_groups": lim.max_focus_groups,
            },
        }


# ── Store ───────────────────────────────────────────────────────────────────────

class BillingStore:
    """Thread-safe in-memory accounts + API-key → workspace registry."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._accounts: Dict[str, Account] = {}
        self._keys: Dict[str, str] = {}   # api_key -> workspace_id
        self._active_jobs: Dict[str, set] = {}   # workspace_id -> {job_id}

    # ── Accounts ───────────────────────────────────────────────────────────

    def get_account(self, workspace_id: str) -> Account:
        with self._lock:
            acct = self._accounts.get(workspace_id)
            if acct is None:
                acct = Account(workspace_id=workspace_id)
                self._accounts[workspace_id] = acct
            return acct

    def upgrade(self, workspace_id: str, plan: Plan = Plan.PRO) -> Account:
        """Move a workspace onto PRO (or back to FREE), resetting the included
        allotment. In production this is driven by a Stripe webhook."""
        with self._lock:
            acct = self.get_account(workspace_id)
            acct.plan = plan
            acct.included_tokens = (
                PRO_MONTHLY_ALLOTMENT if plan is Plan.PRO else FREE_TOKEN_GRANT
            )
            return acct

    # ── Charging ───────────────────────────────────────────────────────────

    def check(self, workspace_id: str, cost: int) -> None:
        """Raise :class:`InsufficientTokensError` if the workspace can't afford
        ``cost``. Does not mutate anything."""
        with self._lock:
            acct = self.get_account(workspace_id)
            if not acct.can_afford(cost):
                raise InsufficientTokensError(
                    balance=max(acct.balance, 0),
                    required=cost,
                    plan=acct.plan,
                )

    def charge(
        self,
        workspace_id: str,
        cost: int,
        *,
        operation: str,
        job_id: Optional[str] = None,
    ) -> Account:
        """Atomically verify affordability and debit ``cost`` tokens."""
        with self._lock:
            acct = self.get_account(workspace_id)
            if not acct.can_afford(cost):
                raise InsufficientTokensError(
                    balance=max(acct.balance, 0),
                    required=cost,
                    plan=acct.plan,
                )
            acct.used_tokens += cost
            acct.ledger.append(
                LedgerEntry(
                    timestamp=datetime.utcnow(),
                    operation=operation,
                    delta=-cost,
                    balance_after=max(acct.balance, 0),
                    job_id=job_id,
                )
            )
            return acct

    def refund(
        self,
        workspace_id: str,
        cost: int,
        *,
        operation: str = "refund",
        job_id: Optional[str] = None,
    ) -> Account:
        """Return tokens to a workspace — e.g. when a charged job later fails."""
        with self._lock:
            acct = self.get_account(workspace_id)
            acct.used_tokens = max(acct.used_tokens - cost, 0)
            acct.ledger.append(
                LedgerEntry(
                    timestamp=datetime.utcnow(),
                    operation=operation,
                    delta=cost,
                    balance_after=max(acct.balance, 0),
                    job_id=job_id,
                )
            )
            return acct

    # ── Concurrent-job accounting (per-plan max_concurrent_jobs) ───────────

    def active_job_count(self, workspace_id: str) -> int:
        with self._lock:
            return len(self._active_jobs.get(workspace_id, ()))

    def has_job_capacity(self, workspace_id: str) -> bool:
        with self._lock:
            acct = self.get_account(workspace_id)
            return (
                len(self._active_jobs.get(workspace_id, ()))
                < acct.limits.max_concurrent_jobs
            )

    def begin_job(self, workspace_id: str, job_id: str) -> None:
        with self._lock:
            self._active_jobs.setdefault(workspace_id, set()).add(job_id)

    def end_job(self, workspace_id: str, job_id: str) -> None:
        with self._lock:
            jobs = self._active_jobs.get(workspace_id)
            if jobs:
                jobs.discard(job_id)

    # ── API keys ───────────────────────────────────────────────────────────

    def register_key(self, api_key: str, workspace_id: str) -> None:
        with self._lock:
            self._keys[api_key] = workspace_id

    def workspace_for_key(self, api_key: Optional[str]) -> Optional[str]:
        if not api_key:
            return None
        with self._lock:
            return self._keys.get(api_key)


# ── Singleton ──────────────────────────────────────────────────────────────────
_billing_store: Optional[BillingStore] = None


def get_billing_store() -> BillingStore:
    global _billing_store
    if _billing_store is None:
        _billing_store = BillingStore()
    return _billing_store
