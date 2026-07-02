# AUX — SaaS + Database + MCP Architecture

> **Refines** [`SAAS_PLATFORM_PLAN.md`](./SAAS_PLATFORM_PLAN.md) into one concrete
> shape requested for build:
>
> 1. **The website (SaaS)** is the UI for managing a **database of synthetic
>    customers** (personas / focus groups).
> 2. **The API** exposes three capabilities over that database: **scan**,
>    **critique**, **tests**.
> 3. **One MCP server** combines those API endpoints for agentic development,
>    operating against the synthetic-customer database the user registered on the
>    website.
>
> Default stack (recommended, swap as needed): **Postgres** (database),
> **FastAPI** (API + MCP), **Next.js/React** (website), **S3/R2** (artifacts).

---

## 1. The shape

The **synthetic-customer database is the shared spine.** The website writes to
it; the API reads personas from it to run jobs; the MCP server is a thin agent
adapter over the same API/DB. A developer curates personas **once** on the
website, then their coding agent tests against those exact personas via MCP.

```
   ┌─────────────────────┐         ┌──────────────────────────────┐
   │   Website (SaaS)     │  CRUD   │   Synthetic-Customer DB       │
   │   - sign in          │────────▶│   workspaces · personas ·     │
   │   - build personas   │         │   focus_groups · api_keys ·   │
   │   - manage panels    │◀────────│   tests · reports             │
   │   - copy API key     │  read   └───────────────┬──────────────┘
   └─────────────────────┘                          │ read personas
                                                     │ write results
                          ┌──────────────────────────▼──────────────┐
        API key (scopes ─▶│   API   /v1/scan  /v1/critique  /v1/tests │
        to a workspace)   │   (+ /v1/focus-groups read for agents)    │
                          └──────────────────────────┬──────────────┘
                                                     │ calls
   ┌─────────────────────┐   MCP (same API key)      │
   │  AI coding agent     │──────────────────────────▶  ┌──────────┐
   │  (Claude Code/Cursor)│   aux.scan / aux.critique    │  MCP     │
   │                      │   aux.test / aux.list_personas│  server  │
   └─────────────────────┘◀──── structured findings ─────└──────────┘
```

**One auth token, three surfaces.** A workspace API key minted on the website is
the *only* credential. The website uses a session; the API and MCP both use that
key, and it scopes every request to the workspace's personas — so the agent can
only test against customers the user actually registered.

---

## 2. The synthetic-customer database (the core)

This is what the website creates and the API/MCP consume. Minimal schema:

| Table | Key columns | Purpose |
|---|---|---|
| `workspaces` | `id`, `name`, `plan` | tenant boundary; everything scopes to this |
| `users` | `id`, `workspace_id`, `email`, `role` | website sign-in |
| `api_keys` | `id`, `workspace_id`, `hash`, `scopes`, `last_used` | the one credential for API + MCP |
| `personas` | `id`, `workspace_id`, `name`, `age`, `gender`, `country`, `mbti`, `bio`, `goals[]`, `frustrations[]`, `persona_type`, `user_profile` | a single synthetic customer |
| `focus_groups` | `id`, `workspace_id`, `name`, `description` | a named panel |
| `focus_group_members` | `focus_group_id`, `persona_id` | personas ↔ groups (reusable) |
| `tests` | `id`, `workspace_id`, `focus_group_id`, `target`, `mode`, `status`, `progress` | a run (job record) |
| `reports` | `id`, `test_id`, `ux_score`, `summary`, `artifacts[]` | scan/critique/test output |

**Promote one persona model.** Use the Pydantic `PersonaProfile`
(`simulation_backend/core/models.py`) as the canonical row shape and retire the
duplicate `Persona` dataclass. The existing `persona_manager.py` disk store
becomes the Postgres-backed repository for `personas`/`focus_groups`.

---

## 3. The website (SaaS) — database UI

Single responsibility: **let a human build and curate the synthetic-customer
database**, then hand the agent a key. Screens:

| Screen | Does | Hits |
|---|---|---|
| **Personas** | generate (LLM), edit, ground in live social signals, delete | `aux_personas` (B) |
| **Focus groups** | compose reusable panels from personas | `focus_groups` table |
| **API keys** | mint / rotate / revoke the workspace key; show MCP setup snippet | `api_keys` table |
| **Runs & reports** | browse past scans/critiques/tests, trend of `ux_score` | `tests` / `reports` |
| **Billing/usage** | plan, metered usage | platform layer |

The website does **not** run scans itself — it calls the same `/v1/*` API, so
there is exactly one code path. Persona generation is the website's primary
write action; everything else reads.

---

## 4. The API — scan, critique, tests

Three capability groups over the database, plus a read endpoint agents need.
Auth: `Authorization: Bearer <workspace_api_key>`. Long jobs are async (return
`job_id`, poll or webhook).

### `/v1/scan` — heuristic + vision UX scan (component C over D)
| Method | Path | Body | Returns |
|---|---|---|---|
| `POST` | `/v1/scan` | `{ url \| html, devices?[] }` | `job_id` → `UXReport` (issues, per-dimension scores, `ux_score`, screenshots) |

### `/v1/critique` — fast single-screenshot/component critique (C)
| Method | Path | Body | Returns |
|---|---|---|---|
| `POST` | `/v1/critique` | `{ image \| url, device }` | synchronous `{ scores, ranked_issues[] }` |

### `/v1/tests` — persona simulation against the DB panel (A using B)
| Method | Path | Body | Returns |
|---|---|---|---|
| `POST` | `/v1/tests` | `{ focus_group_id, target:{url\|html\|images}, mode }` | `job_id` |
| `GET` | `/v1/tests/{job_id}` | — | status / progress |
| `GET` | `/v1/tests/{job_id}/result` | — | persona reactions, friction points, success/fail, `ux_score` |

### Persona read (so agents can pick a panel)
| Method | Path | Returns |
|---|---|---|
| `GET` | `/v1/focus-groups` | the workspace's panels + ids |
| `GET` | `/v1/personas` | the workspace's synthetic customers |

> `focus_group_id` is the join between the database and a run: **the website
> registers personas; the test endpoint consumes them by id.** That single
> reference is what "utilising the database of synthetic customers" means in
> practice.

---

## 5. The single MCP server

One MCP server (`apps/mcp`) that **wraps the three API endpoints** as
agent-callable tools and is authenticated with the **same workspace API key**.
It holds no business logic — it translates tool calls into `/v1/*` calls and
returns structured findings. Because the key scopes to a workspace, every tool
automatically operates on **that user's registered synthetic customers**.

### Tools (each maps to an API endpoint)
| MCP tool | Wraps | Input | Returns |
|---|---|---|---|
| `aux.list_personas` | `GET /v1/focus-groups`, `/v1/personas` | — | panels + personas in the workspace (so the agent picks `focus_group_id`) |
| `aux.scan` | `POST /v1/scan` | `url \| html`, `devices?` | `UXReport` + `ux_score` |
| `aux.critique` | `POST /v1/critique` | `image \| url`, `device` | scores + ranked issues (fast inner-loop) |
| `aux.test` | `POST /v1/tests` (+poll) | `focus_group_id`, `target`, `mode` | persona reactions + friction + success/fail |

### Setup the website hands the developer
```jsonc
// .mcp.json / Claude Code MCP config — shown on the API-keys screen
{
  "mcpServers": {
    "aux": {
      "url": "https://mcp.aux.app",
      "headers": { "Authorization": "Bearer ak_live_…workspace_key…" }
    }
  }
}
```

### The agentic loop it enables
```
 agent builds UI
   → aux.list_personas        (which synthetic customers do I have?)
   → aux.critique(screenshot) (fast: is this good on phone + desktop?)
   → aux.test(focus_group_id) (do MY registered customers get it?)
   → ranked findings → agent edits → repeat → aux.scan (final deep pass)
```

### MCP design rules (carried from the platform plan)
- **Structured, not prose** — every finding `{dimension, severity, device,
  recommendation, evidence}` so the agent can sort and act.
- **Accept `html`/localhost**, not just public URLs — agents test *uncommitted*
  work.
- **Same `ux_score` as the website** — so a human and the agent see the same
  number, and edits are comparably better/worse.
- **Token-frugal** — return findings + thumbnails, link to full artifacts.

---

## 6. End-to-end flow

```
1. Human signs in to the website.
2. Generates personas → saves a focus group "B2B SaaS buyers"  → DB.
3. Mints a workspace API key, copies the MCP snippet.
4. Pastes snippet into their coding agent (Claude Code).
5. Agent: aux.list_personas → finds "B2B SaaS buyers" (focus_group_id).
6. Agent builds a page, calls aux.critique on its phone+desktop screenshots.
7. Agent calls aux.test(focus_group_id, html) → reactions from THOSE personas.
8. Agent applies ranked fixes, re-tests until ux_score plateaus.
9. Human opens the website "Runs & reports" → sees the same runs + score trend.
```

The website and the agent operate on **one database, one API, one score** — the
human curates the synthetic customers, the agent consumes them.

---

## 7. Build sequence

| Step | Deliverable | Depends on |
|---|---|---|
| 1 | Postgres schema (§2) + `PersonaProfile` as canonical model; port `persona_manager` to it | `COMPONENT_STRATEGY` P0 |
| 2 | API: `/v1/scan`, `/v1/critique`, `/v1/tests`, persona reads; API-key auth + workspace scoping | step 1 |
| 3 | Website: persona/focus-group CRUD, API-key screen, runs/reports views (calls the API) | step 2 |
| 4 | MCP server wrapping the four tools with the same key | step 2 |
| 5 | Localhost/HTML input + shared `ux_score` + webhooks; usage metering | steps 2–4 |

**Critical path:** schema → API → (website ‖ MCP in parallel). The website and
MCP are siblings over the same API, so once step 2 lands they can be built
concurrently.
