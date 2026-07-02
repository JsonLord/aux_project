# AUX — Token Metering & Plan Structure

> Implemented in this PR. Users spend **tokens** (usage credits) on metered
> operations. Every workspace starts FREE with **1,000 tokens**; once spent it is
> blocked until it upgrades to **PRO**. See
> [`SAAS_MCP_ARCHITECTURE.md`](./SAAS_MCP_ARCHITECTURE.md) for how this sits under
> the website + API + MCP.
>
> **Code:** `simulation_backend/core/billing.py` ·
> `simulation_backend/api/deps.py` ·
> `simulation_backend/api/routers/usage.py` · tests in `tests/test_billing.py`.

---

## 1. What a "token" is

A **token is a usage credit**, not an auth token. It is the single unit users
spend and the single thing we meter and bill on. One credential — the workspace
**API key** minted on the website — authenticates the website, the REST API, and
the MCP server, and every metered call debits that workspace's token balance.

Tokens are deliberately decoupled from raw LLM tokens / browser-minutes so
pricing stays stable even as model/infra costs move: the cost table
(`TOKEN_COSTS`) is the one place we re-tune.

---

## 2. Plans

| Plan | Included tokens | Behaviour at limit | Credential |
|---|---|---|---|
| **FREE** | **1,000** one-time grant | **Hard-blocked** → HTTP **402** with upgrade hint | anonymous or workspace key |
| **PRO** | 50,000 / month | **Not blocked** — runs into metered overage (billed) | workspace key |

`FREE_TOKEN_GRANT = 1000` and `PRO_MONTHLY_ALLOTMENT = 50_000` live in
`billing.py`. The FREE → PRO gate is the core monetization lever: the free grant
is sized to let a developer genuinely evaluate AUX (≈100 full scans, or 1,000
fast critiques, or ~100 persona-test interactions) before the paywall.

---

## 3. Token cost table

Costs reflect the *relative* backend cost of each operation (LLM + browser).

| Operation | Tokens | Rationale |
|---|---|---|
| `render` | 1 / device | browser-minutes only, no LLM |
| `critique` | 1 | one screenshot + one vision call — the fast agentic inner loop |
| `scan` | 10 | multi-viewport screenshots + heuristics + vision critique across dimensions |
| `test` (simulation) | **2 × personas × rounds** | each persona is an LLM call; a 5-persona, 1-round test = 10 tokens |

What 1,000 free tokens buys:

| If a free user only does… | They get… |
|---|---|
| `critique` | ~1,000 fast critiques |
| `scan` | ~100 full UX scans |
| `test` (5 personas, 1 round) | ~100 test runs |

Constants: `TOKEN_COSTS`, `TEST_COST_PER_PERSONA_ROUND`, helpers `cost_for()` and
`estimate_test_cost()`.

---

## 4. Enforcement flow (estimate → gate → charge → refund)

Implemented for `/api/v1/simulations` and reusable for `scan`/`critique`:

```
1. Resolve workspace from API key            (deps.get_workspace_id)
2. Estimate token cost of the request        (estimate_test_cost / cost_for)
3. Gate BEFORE doing work                     (deps.require_tokens → 402 if FREE & broke)
4. Enqueue the job
5. Charge the workspace                        (BillingStore.charge — atomic)
6. If the job later FAILS, auto-refund         (JobStore.on_failure hook)
```

Key properties:
- **Charge is atomic** — affordability is re-checked under a lock at debit time,
  so a failed charge never partially debits (tested).
- **Refund on failure** — `BillingStore.charge` registers a `JobStore.on_failure`
  hook; if the async job ends in `failed`/`cancelled`, the tokens are returned.
  So users only pay for work that completes.
- **Gate before work** — `require_tokens` raises **HTTP 402** with
  `{balance, required, plan, upgrade_url}` so clients (and agents) get a precise,
  actionable error.

---

## 5. API surface

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/usage` | workspace balance, plan, used/overage, `blocked` flag |
| `GET` | `/api/v1/usage/pricing` | the cost table + plan limits (clients render this) |
| `POST` | `/api/v1/usage/upgrade` | move workspace to PRO (Stripe checkout in prod) |
| `POST` | `/api/v1/simulations` | now metered: 402 if a FREE workspace is over its grant |

### Authentication
`Authorization: Bearer <workspace_key>` **or** `X-API-Key: <workspace_key>`.
Unknown/missing keys fall back to a shared `anonymous` FREE workspace for
zero-config local dev; set `AUX_REQUIRE_API_KEY=1` to reject unauthenticated
requests in production.

### 402 response shape
```json
{
  "detail": {
    "error": "insufficient_tokens",
    "message": "Insufficient tokens: need 10, have 4 (plan=free). Upgrade to PRO to continue.",
    "balance": 4,
    "required": 10,
    "plan": "free",
    "upgrade_url": "/api/v1/usage/upgrade"
  }
}
```

---

## 6. How agents experience the limit

The MCP tools (`aux.scan`, `aux.critique`, `aux.test`) call these metered
endpoints with the same key. When a FREE workspace runs dry, the tool surfaces a
structured 402 the agent can relay ("you've used your 1,000 free AUX tokens —
upgrade to PRO to keep testing"). Because `critique` is only 1 token, agents can
run a long inner loop cheaply and reserve `scan`/`test` for milestones — the cost
table is deliberately shaped to make the agentic loop affordable.

---

## 7. Free tier = Hugging Face Space capacity + HF sign-in

FREE accounts are restricted to what a **Hugging Face Space free tier**
("CPU basic": 2 vCPU · 16 GB RAM · ~50 GB ephemeral disk, sleeps when idle) can
actually serve — the hardware, not just the 1,000-token grant, is the ceiling.
Limits live in `PLAN_LIMITS` (`billing.py`) and are enforced in the API.

| Limit | FREE (HF free Space) | PRO | Enforced in |
|---|---|---|---|
| Token grant | 1,000 | 50,000/mo | `require_tokens` → 402 |
| Concurrent browser sessions | **2** (fits 2 vCPU) | 8 | plan limit / worker pool |
| Personas per batch | **10** | 50 | `enforce_batch_limit` → 403 |
| Concurrent simulations | **1** | 8 | `enforce_job_capacity` → 403 |
| Stored focus groups | 5 (ephemeral disk) | 1,000 | plan limit |

Capacity violations return **HTTP 403** `plan_capacity_exceeded` with the limit
name, value, plan, and `upgrade_url` — distinct from the **402** token-exhaustion
response, so clients/agents can tell "out of credits" from "too big for free
hardware."

### Hugging Face sign-in
`core/hf_auth.py` resolves a stable `workspace_id = hf:<username>` from either:
- **`X-HF-User`** header — set by the website after Hugging Face **Space OAuth**
  (`hf_oauth: true` in the Space README; the Gradio UI reads the user via
  `gr.LoginButton`/`OAuthProfile`).
- **`Authorization: Bearer hf_…`** — an HF user token, verified against the Hub
  via `huggingface_hub.whoami` (the verifier is injectable for tests).

`deps.get_workspace_id` resolution order: `X-HF-User` → HF token → native API key
→ `anonymous` (dev). Set `AUX_REQUIRE_API_KEY=1` to force sign-in. Every HF user
gets a FREE workspace automatically on first call, scoped to HF free-tier limits.

**Deployment note:** when hosting the app itself on an HF free Space, also set
`max_browser_sessions=2` (settings) so the *server's* Mode-2 pool matches the
free hardware. The per-plan `max_browser_sessions` becomes the authoritative cap
once browser work moves to dedicated PRO workers (multi-tenant).

---

## 8. Production hardening (follow-ups)

This is an in-memory implementation that proves the structure end-to-end. For
production:

1. **Persist** `BillingStore` to Postgres (accounts + an append-only ledger);
   the ledger entries are already modelled (`LedgerEntry`).
2. **Stripe**: `/usage/upgrade` initiates checkout; a webhook applies the plan
   change (`BillingStore.upgrade`).
3. **Monthly reset** for PRO allotments (cron/scheduled job).
4. **Hashed API keys** — store only the hash; the registry here holds raw keys
   for simplicity.
5. **Per-key rate limits** alongside token quotas to bound burst abuse.
6. **Reserve-then-commit** for very long jobs if you want to debit actual usage
   rather than the up-front estimate.
