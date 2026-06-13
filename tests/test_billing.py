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
    BillingStore,
    InsufficientTokensError,
    Plan,
    cost_for,
    estimate_test_cost,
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
