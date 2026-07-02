# AUX — Further Development Recommendations

> Grounded in the current codebase (the dual-stack `ux_sim_app` /
> `simulation_backend` setup) and the three planning docs in this PR
> ([components](./COMPONENT_STRATEGY.md) ·
> [SaaS plan](./SAAS_PLATFORM_PLAN.md) ·
> [SaaS+MCP architecture](./SAAS_MCP_ARCHITECTURE.md)). Prioritized so the next
> commits unblock the most downstream work.

---

## Priority 0 — Foundation hygiene (do before any feature work)

These are concrete debts in the repo today that will multiply if built on.

| # | Issue (observed) | Recommendation | Why now |
|---|---|---|---|
| 0.1 | **Two parallel stacks** — `ux_sim_app/modes/runner.py` and `simulation_backend/modes/*` implement the same three modes; persona logic exists in both. | Pick `simulation_backend` as the engine (it has a job store, orchestrator, REST routers, Pydantic models) and migrate `ux_sim_app`'s mature scanner/report into it. Delete the loser per concern. | Every feature otherwise gets built twice. |
| 0.2 | **Two persona models** — `Persona` dataclass (`core/personas.py`) vs `PersonaProfile` Pydantic (`core/models.py`). | Canonicalize on `PersonaProfile`; it is already the DB row shape in the architecture doc. Add an adapter only at the runner boundary. | This is the spine of the whole DB/API/MCP design. |
| 0.3 | **Viewport drift** — scanner uses `desktop=1440×900`; `browser_session.py` hard-codes `1280×800`. | Extract the `DeviceProfile` registry (`aux_env/devices.py`) as the single source of truth; both scanner and browser sim import it. | Desktop/phone fidelity is a headline feature; it can't disagree internally. |
| 0.4 | **1,416-line `ui/app.py`** wiring UI directly to engines. | Freeze it. Build new surfaces (API/MCP) against component contracts, not `app.py`. Thin it last. | Avoids deepening the monolith. |
| 0.5 | **Local-disk state** — `data/recordings`, `data/reports`, `data/screenshots`, and `persona_manager` JSON files. | Introduce a storage interface now (local impl + S3/R2 impl) and a DB repository interface. Don't let new code call `Path(...)` directly. | Cannot host or scale on local disk; cheap to abstract early. |

---

## Priority 1 — Make it programmable (the API/MCP wedge)

| # | Recommendation | Notes |
|---|---|---|
| 1.1 | **Ship the three endpoints first:** `/v1/scan`, `/v1/critique`, `/v1/tests` + persona reads. | Wrap existing `scanner.py` / `runner.py` — minimal new logic. |
| 1.2 | **Durable job runtime.** Replace the in-process `JobStore` (asyncio tasks) with Redis/RQ or Celery + a `jobs` table. | Current store loses jobs on restart; blocks horizontal scaling. |
| 1.3 | **Add `html`/localhost input** to scan/critique/test, not just public URLs. | The agentic loop needs to test *uncommitted* UI; this is the difference between a toy and a tool. |
| 1.4 | **One MCP server wrapping the API**, same workspace key. Keep it logic-free. | Per the architecture doc. Build it in parallel with the website once the API lands. |
| 1.5 | **Idempotent, structured tool output** — `{dimension, severity, device, recommendation, evidence}`. | Agents must sort/act, not parse prose. Biggest determinant of MCP usefulness. |

---

## Priority 2 — The trust moat (what makes synthetic feedback sellable)

Synthetic UX feedback only has value if buyers believe it. This is the
differentiator, not a nice-to-have.

| # | Recommendation | Impact |
|---|---|---|
| 2.1 | **Stable `UXScore` (0–100 per dimension + overall).** Reports are prose today; make them numeric and reproducible. | Enables diffs, trends, regression gates, and "did my edit help?" for agents. |
| 2.2 | **Determinism controls** — fixed persona seeds, pinned model versions, temperature control, snapshot of the heuristic KB version per run. | Same input → comparable output. Without this, scores aren't trustworthy. |
| 2.3 | **Calibration/eval harness** — a small benchmark correlating synthetic findings with known real-user results. | The credibility proof for enterprise; also your internal regression test for prompt/model changes. |
| 2.4 | **Confidence + provenance on findings** — which heuristic, which persona, which screenshot triggered it. | Lets users (and agents) weigh findings instead of treating all as equal. |

---

## Priority 3 — Productize & expand value

| # | Recommendation | When |
|---|---|---|
| 3.1 | **CI / GitHub App** that runs scan on PRs and comments a UX diff. | After P1; turns AUX into a gate, sticky. |
| 3.2 | **Multi-step flows** (signup, checkout) so personas complete *tasks*, not just react to a page. | High value, larger effort. |
| 3.3 | **A/B & competitor compare** — same panel, two URLs/variants. | Cheap once `/v1/tests` exists. |
| 3.4 | **WCAG 2.2 compliance mode** with pass/fail certificate. | Unlocks enterprise/legal buyers. |
| 3.5 | **Reusable persona libraries + grounding refresh** scheduled (not just on-demand). | Foundational for benchmarking over time. |

---

## Cross-cutting concerns (start lightweight, grow with the platform)

| Area | Recommendation |
|---|---|
| **Testing** | The repo has `tests/` and `test/` plus a stray `test_marpit_pipeline.py` at root — consolidate into one suite. Add contract tests per component (typed input→output) so each can be tested without the UI. Mock LLM/browser calls for fast unit runs. |
| **Security** | Secrets are `.env`-based (`OPENAI_API_KEY`, etc.). For SaaS: per-tenant secret isolation, hashed API keys (store hash only), rate limits per key, and SSRF guards on the `url` input (agents/users will submit arbitrary URLs — the scanner must not be a proxy into internal networks). |
| **Vendor risk** | **CloakBrowser is proprietary** (free tier) and central to bot-bypass; `browserbase_client.py` is a fallback. Define a clean `Browser` interface in `aux_env` so the stealth backend is swappable (CloakBrowser / Browserbase / vanilla Playwright). |
| **Cost & metering** | LLM tokens + browser-minutes dominate cost. Meter them from day one at the orchestrator's job-lifecycle events; add per-workspace budgets/quotas to prevent runaway agent loops. |
| **Observability** | Structured logging + per-job traces (scrape → render → personas → critique → report). Agents will run many short jobs; you need to debug *which* stage failed. |
| **Async LLM/browser** | The "persistent background asyncio loop" (README) is fine in-process but won't survive multi-worker hosting. Move long work into queue workers (ties to 1.2). |
| **Legacy cleanup** | `generator/` (Twitter/Reddit user gen) and parts of `oasis/` are upstream baggage relative to the AUX product. Decide explicitly: extract what persona-gen needs into `aux_personas`, then quarantine or remove the rest to cut maintenance surface. |
| **Docs/onboarding** | The strongest growth lever for the MCP wedge is a 5-minute "connect your agent" guide. Generate the `.mcp.json` snippet on the API-keys screen and ship a quickstart that runs `aux.critique` end-to-end. |

---

## Suggested next three commits

1. **`aux_env/devices.py`** — the `DeviceProfile` registry; repoint scanner +
   browser session at it (fixes 0.3, demonstrable immediately).
2. **Canonical persona model** — make `PersonaProfile` the one model; adapter at
   the runner (fixes 0.2; unblocks DB/API).
3. **`/v1/critique` endpoint + `aux.critique` MCP tool** over the existing
   scanner — the smallest slice that proves the agentic loop end-to-end.

These three are low-risk, high-leverage, and unblock everything in the SaaS+MCP
architecture doc.
