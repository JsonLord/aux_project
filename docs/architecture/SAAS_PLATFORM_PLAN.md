# AUX — SaaS Platform & Agent-API Plan

> **Companion to** [`COMPONENT_STRATEGY.md`](./COMPONENT_STRATEGY.md). That doc
> splits AUX into four components (A. Usability Testing, B. Persona Generation,
> C. UX Expertise, D. Testing Environment). **This doc** turns those components
> into a hosted SaaS, identifies what else to build for value, and defines the
> **REST API + MCP server** that lets AI coding agents drive UI design in an
> agentic loop.

---

## 1. The product thesis

AUX has two distinct buyers, served by the same engine:

1. **Humans** (PMs, designers, marketers) — "test my site against a synthetic
   focus group and give me a report," via the web app.
2. **AI coding agents** (Claude Code, Cursor, Copilot, custom SDK agents) —
   "I just generated a UI; critique it across personas and devices so I can
   iterate," via **API + MCP**.

The second buyer is the differentiator. Today agentic coding tools can *write*
UI but cannot *evaluate* it the way a UX team would. AUX becomes the **UX
evaluation backend for the agentic coding ecosystem** — the closed feedback
loop: `agent writes UI → AUX scores it (personas × devices × heuristics) →
agent iterates`.

---

## 2. From components to a SaaS — the platform layers

The four components are the **domain core**. A SaaS wraps them in five platform
layers that don't exist yet:

```
┌─────────────────────────────────────────────────────────────┐
│  Surfaces:  Web App (Gradio→React)  ·  REST API  ·  MCP Server│
├─────────────────────────────────────────────────────────────┤
│  Platform:  Auth/Tenancy · Billing/Metering · Quotas/RateLimit│
│             API Keys · Webhooks · Audit log                    │
├─────────────────────────────────────────────────────────────┤
│  Runtime:   Job queue · Worker pool · Browser farm · Result    │
│             store · Object storage (screenshots/recordings/PDFs)│
├─────────────────────────────────────────────────────────────┤
│  Domain core (the 4 components):                              │
│   A. aux_testing   B. aux_personas   C. aux_ux   D. aux_env    │
└─────────────────────────────────────────────────────────────┘
```

| Layer | What to build | Maps onto existing code |
|---|---|---|
| **Auth & tenancy** | Org/user/project model, per-tenant data isolation, SSO later | new; reuse `persona_manager` disk store → Postgres per-tenant |
| **API keys & MCP auth** | Issue/rotate keys, scope by project, OAuth for MCP | new |
| **Billing & metering** | Meter on test-runs / persona-count / browser-minutes / LLM tokens; Stripe | hook the orchestrator (`job_store`) events |
| **Job runtime** | Replace in-process `JobStore` with a real queue (Redis/RQ or Celery/SQS) + horizontal workers | `simulation_backend/core/{job_store,orchestrator}.py` |
| **Browser farm** | Pool of stealth-browser workers; autoscale; Browserbase fallback already stubbed | `aux_env` (D), `browserbase_client.py` |
| **Result/object store** | Postgres for jobs/reports + S3/R2 for screenshots, recordings, PDFs | replace local `data/` dirs |
| **Surfaces** | REST API (§4), MCP server (§5), and a real frontend (replace 1.4k-line Gradio monolith) | `apps/api`, `apps/mcp`, `apps/web` |

---

## 3. What else to build for more value (gap analysis)

Beyond hosting what exists, these create defensible value. Ranked by leverage:

| # | Capability | Why it matters | Effort |
|---|---|---|---|
| 1 | **CI/CD + GitHub App integration** | Run AUX on every PR; comment a UX diff ("mobile CTA contrast regressed"). Turns AUX into a gate, not a one-off. | M |
| 2 | **Scored, diffable reports** | A stable `UXScore` (0–100 per dimension) so runs are *comparable* over time → trend charts, regression alerts. Today reports are prose. | M |
| 3 | **Flows / multi-step journeys** | Test funnels (signup, checkout), not just single pages. Personas complete *tasks* with success/failure + friction points. | L |
| 4 | **Reusable persona libraries / brand panels** | Save a tenant's audience once; reuse across runs and over time. Foundational for benchmarking. | S |
| 5 | **A/B & competitor comparison** | Run the same panel against two URLs/variants → "which converts the synthetic panel better." | S |
| 6 | **Localhost / pre-deploy testing** | Tunnel or upload a build so agents test *before* shipping (critical for the agentic loop). | M |
| 7 | **Design-system / component-level critique** | Critique a single component or Storybook story, not just full pages. | M |
| 8 | **Accessibility compliance mode** | Map findings to WCAG 2.2 AA / EN 301 549 with a pass/fail certificate. Sells to enterprise/legal. | M |
| 9 | **Human-in-the-loop validation** | Optionally route synthetic findings to a small real panel for calibration → trust. | L |
| 10 | **Evals & calibration harness** | Prove synthetic personas correlate with real user studies. The credibility moat. | L |

**Trust is the core risk.** Synthetic UX feedback is only valuable if buyers
believe it. Items **2, 9, 10** (scoring, human calibration, eval harness) are
what make the whole platform defensible — prioritize at least one early.

---

## 4. REST API surface (per component)

Stable, typed endpoints derived directly from the component contracts. Promote
`simulation_backend/core/models.py` to the shared schema. Auth via API key →
project scope.

### B. Persona Generation — `aux_personas`
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/personas/generate` | `GeneratePersonasRequest` → focus group (async job) |
| `GET` | `/v1/focus-groups` | list saved panels |
| `GET/PUT/DELETE` | `/v1/focus-groups/{id}` | CRUD a reusable panel |
| `POST` | `/v1/focus-groups/{id}/ground` | refresh opinions from live social signals |

### D. Testing Environment — `aux_env`
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/render` | `RenderRequest(url, device_profiles[])` → screenshots + DOM |
| `GET` | `/v1/devices` | list `DeviceProfile`s (desktop/phone/tablet/custom) |
| `POST` | `/v1/scrape` | scraped + bot-bypassed page content |

### C. UX Expertise — `aux_ux`
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/ux/scan` | `UXScanRequest` → `UXReport` (heuristics + vision critique + scores) |
| `POST` | `/v1/ux/critique` | critique a single screenshot/component (fast, no full scan) |
| `POST` | `/v1/ux/redesign` | issues → AI-generated redesign HTML |
| `GET` | `/v1/ux/heuristics` | the 15-category knowledge base |

### A. Usability Testing — `aux_testing`
| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/tests` | start a run: focus group × target × mode |
| `GET` | `/v1/tests/{job_id}` | status / progress (poll or SSE) |
| `GET` | `/v1/tests/{job_id}/result` | `SimulationResult` + report artifacts |
| `POST` | `/v1/tests/{job_id}/cancel` | cancel |

### Platform
`POST /v1/webhooks` (job.completed, ux.regressed) · `GET /v1/usage` (metering) ·
`POST /v1/keys` (key mgmt).

---

## 5. MCP server — the agentic UI-development loop

This is the highest-value, most differentiated surface. An MCP server
(`apps/mcp`) exposes AUX as **tools an AI coding agent can call mid-build**, so
the agent evaluates and improves its own UI without a human in the loop.

### Why MCP (not just REST) for agents
- Coding agents (Claude Code, Cursor) speak MCP natively — zero glue code.
- Tools return **structured, prioritized, actionable** results the agent can act
  on (issue + severity + recommendation + the device it failed on), not prose.
- It closes the loop *inside the agent's existing session*.

### The loop
```
   agent writes/edits UI  ─────────────┐
            ▲                           ▼
   apply fixes              aux.test_ui / aux.critique_screenshot
   (rank by severity)        (personas × devices × heuristics)
            ▲                           │
            └────── structured findings ◀┘
```

### Proposed MCP tools
| Tool | Input | Returns | Use in the loop |
|---|---|---|---|
| `aux.render_devices` | url / html / localhost | screenshots for desktop + phone (+tablet) | "show me how my build looks across devices" |
| `aux.critique_screenshot` | image or url, device | per-dimension scores + ranked issues | fast inner-loop check after each edit |
| `aux.scan_ux` | url/html, depth | full `UXReport` (heuristics + a11y + vision) | thorough pass before "done" |
| `aux.suggest_redesign` | issues / url | concrete HTML/CSS fixes | hand the agent the patch to apply |
| `aux.generate_personas` | product + audience | a focus group | set up who to test against once |
| `aux.test_ui` | url/build × focus group × mode | persona reactions + friction points + success/fail | "would my target users get this?" |
| `aux.check_accessibility` | url/html | WCAG 2.2 pass/fail + violations | compliance gate |
| `aux.compare_variants` | two urls/builds × panel | which variant wins + why | A/B inside the agent |

### Design rules for agent-grade tools
1. **Structured over prose** — every finding = `{dimension, severity, device,
   description, recommendation, evidence_screenshot}` so the agent can sort and
   act. This is the single biggest difference from the human report.
2. **Fast inner loop, deep outer loop** — `critique_screenshot` returns in
   seconds for per-edit checks; `scan_ux`/`test_ui` are the heavy "final" pass.
3. **Localhost/HTML input** — agents must test *uncommitted* work, so accept raw
   HTML or a tunneled localhost, not just public URLs (gap item #6).
4. **Idempotent + scored** — same input → comparable `UXScore`, so the agent
   knows whether its last edit actually improved things.
5. **Token-frugal** — return findings + small thumbnails, link to full
   artifacts; don't flood the agent's context.

---

## 6. Packaging & monetization

| Tier | Audience | Includes | Meter |
|---|---|---|---|
| **Free / OSS** | self-host | full components, single worker | — |
| **Pro** | individuals, small teams | hosted web app, REST API, limited runs | test-runs / mo |
| **Agent** | AI-tool builders & power users | MCP server, higher rate limits, localhost testing, fast critique | tool-calls + browser-minutes |
| **Team** | product orgs | personas libraries, CI/GitHub app, trend dashboards, SSO | seats + runs |
| **Enterprise** | regulated/large | WCAG certs, human calibration, on-prem browser farm, audit | custom |

Meter on the expensive primitives: **browser-minutes**, **LLM tokens**,
**persona-count**, **test-runs**. The orchestrator already emits job lifecycle
events — wire metering there.

---

## 7. Phased roadmap

| Phase | Theme | Deliverables | Outcome |
|---|---|---|---|
| **P0** | Decompose | Execute `COMPONENT_STRATEGY.md` (4 packages, shared contracts) | clean callable cores |
| **P1** | API-first | FastAPI surface (§4), real job queue, Postgres + object store | programmatic AUX |
| **P2** | Agent surface | MCP server (§5) with `critique_screenshot`, `render_devices`, `scan_ux`; localhost/HTML input | agentic UI loop works |
| **P3** | Trust & scoring | stable `UXScore`, diffable reports, eval/calibration harness | comparable, credible results |
| **P4** | SaaS platform | auth, tenancy, API keys, billing/metering, quotas | sellable product |
| **P5** | Distribution | GitHub App / CI integration, persona libraries, A/B & competitor compare | sticky workflows |
| **P6** | Enterprise | WCAG compliance mode, human-in-the-loop, SSO, on-prem browser farm | upmarket |

**Critical path to the differentiated wedge:** P0 → P1 → **P2** (MCP) → P3
(scoring/trust). That sequence ships the "UX backend for agentic coding" before
the heavier SaaS plumbing, and proves the loop is trustworthy.
