"""
tests/test_billing.py
=====================
Unit tests for token metering & plan enforcement (simulation_backend.core.billing).
No network or API keys required.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from simulation_backend.core.billing import (  # noqa: E402
    FREE_TOKEN_GRANT,
    PLAN_LIMITS,
    BillingStore,
    InsufficientTokensError,
    Plan,
    cost_for,
    estimate_test_cost,
    limits_for,
)
from simulation_backend.core.hf_auth import (  # noqa: E402
    is_hf_token,
    resolve_hf_workspace,
    set_token_verifier,
    workspace_id_for_hf,
)


def test_cost_table():
    assert cost_for("critique") == 1
    assert cost_for("scan") == 10
    assert cost_for("render", units=3) == 3
    with pytest.raises(KeyError):
        cost_for("nonsense")


def test_estimate_test_cost_scales_with_personas_and_rounds():
    assert estimate_test_cost(5, 1) == 10
    assert estimate_test_cost(5, 2) == 20
    assert estimate_test_cost(0, 0) == 2  # clamps to 1 persona / 1 round


def test_free_account_starts_with_grant():
    store = BillingStore()
    acct = store.get_account("ws1")
    assert acct.plan is Plan.FREE
    assert acct.balance == FREE_TOKEN_GRANT
    assert acct.summary()["blocked"] is False


def test_charge_debits_balance_and_writes_ledger():
    store = BillingStore()
    store.charge("ws1", 10, operation="scan", job_id="j1")
    acct = store.get_account("ws1")
    assert acct.used_tokens == 10
    assert acct.balance == FREE_TOKEN_GRANT - 10
    assert acct.ledger[-1].delta == -10
    assert acct.ledger[-1].job_id == "j1"


def test_free_account_blocked_when_grant_exhausted():
    store = BillingStore()
    store.charge("ws1", FREE_TOKEN_GRANT, operation="scan")  # spend it all
    acct = store.get_account("ws1")
    assert acct.balance == 0
    assert acct.can_afford(1) is False
    with pytest.raises(InsufficientTokensError) as exc:
        store.check("ws1", 1)
    assert exc.value.plan is Plan.FREE
    assert exc.value.required == 1


def test_charge_is_atomic_does_not_partially_debit():
    store = BillingStore()
    store.charge("ws1", FREE_TOKEN_GRANT - 5, operation="scan")
    with pytest.raises(InsufficientTokensError):
        store.charge("ws1", 10, operation="scan")  # only 5 left
    # Failed charge must not have moved the balance.
    assert store.get_account("ws1").balance == 5


def test_pro_upgrade_lifts_block_and_allows_overage():
    store = BillingStore()
    store.charge("ws1", FREE_TOKEN_GRANT, operation="scan")
    assert store.get_account("ws1").can_afford(1) is False

    store.upgrade("ws1", Plan.PRO)
    acct = store.get_account("ws1")
    assert acct.plan is Plan.PRO
    # PRO is never hard-blocked; overage is billed instead.
    assert acct.can_afford(10_000_000) is True
    store.check("ws1", 10_000_000)  # does not raise


def test_refund_returns_tokens():
    store = BillingStore()
    store.charge("ws1", 20, operation="test", job_id="j1")
    store.refund("ws1", 20, job_id="j1")
    acct = store.get_account("ws1")
    assert acct.used_tokens == 0
    assert acct.balance == FREE_TOKEN_GRANT
    assert acct.ledger[-1].delta == 20


def test_api_key_maps_to_workspace():
    store = BillingStore()
    store.register_key("ak_live_abc", "ws-42")
    assert store.workspace_for_key("ak_live_abc") == "ws-42"
    assert store.workspace_for_key("unknown") is None
    assert store.workspace_for_key(None) is None


# ── Plan capacity limits (Hugging Face free tier) ───────────────────────────────

def test_free_plan_limits_match_hf_free_tier():
    free = limits_for(Plan.FREE)
    assert free.max_browser_sessions == 2      # fits 2 vCPU HF free Space
    assert free.max_personas_per_batch == 10
    assert free.max_concurrent_jobs == 1
    assert "hf-space" in free.hardware
    pro = limits_for(Plan.PRO)
    assert pro.max_browser_sessions > free.max_browser_sessions
    assert pro.max_personas_per_batch > free.max_personas_per_batch


def test_account_exposes_plan_limits():
    store = BillingStore()
    acct = store.get_account("ws1")
    assert acct.limits is PLAN_LIMITS[Plan.FREE]
    store.upgrade("ws1", Plan.PRO)
    assert store.get_account("ws1").limits is PLAN_LIMITS[Plan.PRO]


def test_summary_includes_limits():
    store = BillingStore()
    summary = store.get_account("ws1").summary()
    assert summary["limits"]["max_personas_per_batch"] == 10
    assert summary["limits"]["max_concurrent_jobs"] == 1


def test_concurrent_job_capacity_free_vs_pro():
    store = BillingStore()
    assert store.has_job_capacity("ws1") is True
    store.begin_job("ws1", "j1")
    # FREE allows only 1 concurrent job.
    assert store.has_job_capacity("ws1") is False
    store.end_job("ws1", "j1")
    assert store.has_job_capacity("ws1") is True

    store.upgrade("ws1", Plan.PRO)
    for i in range(8):
        store.begin_job("ws1", f"p{i}")
    assert store.active_job_count("ws1") == 8
    assert store.has_job_capacity("ws1") is False  # PRO cap is 8


# ── Hugging Face sign-in ────────────────────────────────────────────────────────

def test_hf_token_detection_and_workspace_id():
    assert is_hf_token("hf_abc123") is True
    assert is_hf_token("ak_live_x") is False
    assert is_hf_token(None) is False
    assert workspace_id_for_hf("LeonGr") == "hf:leongr"


def test_resolve_hf_workspace_with_fake_verifier():
    set_token_verifier(lambda tok: "alice" if tok == "hf_good" else None)
    try:
        assert resolve_hf_workspace("hf_good") == "hf:alice"
        assert resolve_hf_workspace("hf_bad") is None
        assert resolve_hf_workspace("ak_not_hf") is None  # not an HF token
    finally:
        # Restore default to avoid leaking the fake into other tests.
        from simulation_backend.core.hf_auth import _default_verifier
        set_token_verifier(_default_verifier)
