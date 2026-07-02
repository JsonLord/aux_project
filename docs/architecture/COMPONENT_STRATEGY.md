# AUX — Component Decomposition Strategy

> **Goal:** divide the AUX Usability Testing Suite into four cleanly-separated,
> single-responsibility components — **Usability Testing**, **Persona
> Generation**, **UX Expertise**, and a **Testing Environment** for desktop and
> phone layouts — and document how they interlink.

---

## 1. How the project is set up today

AUX is an AI-powered usability-testing platform that scrapes a target site,
synthesizes realistic user personas, simulates how they react to content / the
live site / brand imagery, runs a heuristic UX scan, and compiles a slide-deck
report. The codebase currently carries **two parallel implementations** plus the
original research framework it grew out of:

| Top-level dir | Role | Maturity | Notes |
|---|---|---|---|
| `ux_sim_app/` | Gradio **monolith** — the full end-to-end pipeline | Primary / mature | 1,416-line `ui/app.py`; all logic reachable from one UI |
| `simulation_backend/` | **FastAPI + Gradio** REST service — newer, modular | Emerging | Clean `core/` (orchestrator, job_store, persona_manager, models) |
| `oasis/` | CAMEL-AI / OASIS social-simulation framework | Upstream base | The research engine AUX extends |
| `generator/` | Legacy Twitter/Reddit user generation | Legacy | Predecessor of persona generation |
| `visualization/`, `simulation/`, `test/`, `tests/` | Support: charts, configs, tests | — | — |

### Where the four concerns live right now (tangled)

The four target components already exist as *concerns*, but they are spread
across both stacks and entangled inside the monolith:

| Concern | Current code locations |
|---|---|
| **Usability Testing** (run personas → reactions) | `ux_sim_app/modes/runner.py` (Mode 1/2/3, 655 LOC), `ux_sim_app/ui/steps/simulate.py`, `simulation_backend/modes/*`, `simulation_backend/core/orchestrator.py`, `job_store.py` |
| **Persona Generation** | `ux_sim_app/core/personas.py`, `simulation_backend/core/persona_manager.py`, `ux_sim_app/integrations/real_world_data.py` (grounding), `generator/*` (legacy) |
| **UX Expertise** (heuristics, critique, redesign) | `ux_sim_app/ux/scanner.py` (428 LOC), `ux_sim_app/integrations/notebooklm.py` (Nielsen+ heuristics KB), `ux_sim_app/report/*` (redesign_client, slide/quarkdown generators, design_chooser) |
| **Testing Environment** (desktop/phone rendering) | `ux_sim_app/core/captcha_guard.py` (CloakBrowser stealth, 553 LOC), `ux_sim_app/core/scraper.py`, the `VIEWPORTS` map in `scanner.py`, `simulation_backend/modes/browser_session.py`, `browserbase_client.py` |

### Key structural problems

1. **Duplication** — persona generation, browser sessions, and mode runners are
   implemented twice (`ux_sim_app` vs `simulation_backend`) with diverging
   contracts (`Persona` dataclass vs `PersonaProfile` Pydantic model).
2. **Monolith coupling** — `ui/app.py` (1.4k LOC) wires UI directly to engines;
   no stable internal API.
3. **Viewport logic is scattered** — `scanner.py` hard-codes
   `desktop/tablet/mobile` viewports, while `browser_session.py` hard-codes a
   single `1280×800` desktop viewport. Phone-vs-desktop is not a first-class,
   shared capability.
4. **UX knowledge is buried** — the 15 Nielsen+ heuristic categories live inside
   `notebooklm.py`; the critique prompts live inside `scanner.py`.

---

## 2. Target architecture — four single-responsibility components

The strategy is to extract four packages, each with one responsibility and a
**stable, typed contract** at its boundary. `simulation_backend/core/models.py`
(Pydantic) is the natural home for shared contracts and should be promoted to a
shared `aux_contracts` package.

```
                 ┌──────────────────────────────────────────────┐
                 │              Orchestration / API              │
                 │   (simulation_backend: REST + job store)      │
                 └───────┬───────────┬───────────┬───────────────┘
                         │           │           │
        ┌────────────────▼──┐  ┌─────▼──────┐  ┌─▼────────────────┐
        │  B. Persona Gen   │  │ A. Usability│  │  C. UX Expertise │
        │  personas +       │─▶│   Testing   │◀─│  heuristics +    │
        │  real-world data  │  │ (mode runner)│  │  critique +redesign│
        └────────┬──────────┘  └─────┬───────┘  └─────────┬────────┘
                 │                   │                    │
                 └──────────┬────────┴──────────┬─────────┘
                            ▼                   ▼
                 ┌──────────────────────────────────────┐
                 │   D. Testing Environment              │
                 │   stealth browser · scraper ·         │
                 │   DESKTOP / PHONE / TABLET viewports  │
                 └──────────────────────────────────────┘
```

### A. Usability Testing  → `aux_testing/`
**Responsibility:** orchestrate a test run. Given a focus group + a target
(content, URL, or images) and a chosen mode, drive the personas, collect their
reactions, aggregate sentiment, and emit a `SimulationResult`.

- **Absorbs:** `modes/runner.py`, `simulation_backend/modes/mode{1,2,3}_*`,
  `orchestrator.py`, `job_store.py`.
- **Consumes:** personas (from B), a rendered page / screenshots (from D), UX
  heuristics to bias persona attention (from C).
- **Produces:** `PersonaResponse[]`, aggregated metrics, raw recordings.
- **Contract:** `StartSimulationRequest → SimulationStatus → SimulationResult`.

### B. Persona Generation  → `aux_personas/`
**Responsibility:** synthesize a diverse, realistic focus group and optionally
ground it in live social signals.

- **Absorbs:** `core/personas.py`, `persona_manager.py`,
  `integrations/real_world_data.py`, `generator/*`.
- **Consumes:** scraped site context (from D), business/customer profile (user).
- **Produces:** `FocusGroup` of `PersonaProfile` (promote to single canonical
  model — replace the `Persona` dataclass).
- **Contract:** `GeneratePersonasRequest → FocusGroup`.

### C. UX Expertise  → `aux_ux/`
**Responsibility:** the domain knowledge of the suite — heuristic scanning,
vision-based critique across UX dimensions, best-practice retrieval, and
AI-driven redesign + reporting.

- **Absorbs:** `ux/scanner.py` (heuristic + AI critique halves), `integrations/
  notebooklm.py` (15-category heuristic KB), `report/*` (redesign + slides).
- **Consumes:** multi-viewport screenshots + DOM (from D), persona reactions
  (from A) to weight findings.
- **Produces:** `UXReport` (issues, per-dimension scores, redesign HTML, deck).
- **Contract:** `UXScanRequest → UXReport`.
- **Sub-split (recommended):** `aux_ux/knowledge` (heuristics KB),
  `aux_ux/scan` (analysis), `aux_ux/report` (redesign + slides).

### D. Testing Environment (desktop & phone)  → `aux_env/`
**Responsibility:** the shared rendering substrate. One place that knows how to
launch a stealth browser, bypass bot detection, scrape, and render any URL at a
named **device profile** (desktop, phone, tablet), returning screenshots + DOM.

- **Absorbs:** `core/captcha_guard.py` (CloakBrowser), `core/scraper.py`, the
  `VIEWPORTS` map, `browser_session.py`, `browserbase_client.py`.
- **Key change:** promote viewports to a first-class **`DeviceProfile`** registry
  (name → width/height/userAgent/`is_mobile`/`deviceScaleFactor`/touch). Both the
  scanner (C) and the browser mode runner (A) must consume the *same* registry —
  today `1280×800` (A) and `1440×900` desktop (C) disagree.
- **Produces:** `RenderArtifact` (per-device screenshot paths + DOM + console).
- **Contract:** `RenderRequest(url, device_profiles[]) → RenderArtifact[]`.

#### Proposed `DeviceProfile` registry (single source of truth)
| Profile | Width | Height | is_mobile | Touch | Used by |
|---|---|---|---|---|---|
| `desktop` | 1440 | 900 | false | no | scan, browser-sim |
| `tablet` | 768 | 1024 | true | yes | scan |
| `phone` | 390 | 844 | true | yes | scan, browser-sim |

---

## 3. Component interlink table

How the four components depend on and exchange data with one another. Read as
**row → column** ("row provides to / depends on column").

| ↓ provides to → | A. Usability Testing | B. Persona Generation | C. UX Expertise | D. Testing Environment |
|---|---|---|---|---|
| **A. Usability Testing** | — | reads `FocusGroup` to drive runs | sends `PersonaResponse[]` so critique is weighted by real reactions | requests page render + browser actions per device |
| **B. Persona Generation** | supplies the `FocusGroup` that A executes | — | persona goals/frustrations seed which UX dimensions matter | uses scraped site context to tailor personas |
| **C. UX Expertise** | feeds heuristics/dimensions that bias persona attention | — (no direct dep) | — | requests multi-viewport screenshots + DOM to scan |
| **D. Testing Environment** | returns rendered pages, recordings, action results | returns scraped content for persona grounding | returns `desktop/phone/tablet` screenshots + DOM | — |

### Same links as a directed dependency list
| Edge | What flows | Contract object |
|---|---|---|
| B → A | the focus group to test | `FocusGroup` (`PersonaProfile[]`) |
| D → B | scraped site context | `ScrapeResult` / page text |
| D → A | rendered page, browser-action transcript, recordings | `RenderArtifact`, action log |
| D → C | desktop + phone + tablet screenshots & DOM | `RenderArtifact[]` |
| C → A | UX heuristics & dimensions to focus personas | `UXHeuristic[]` |
| A → C | persona reactions to weight findings | `PersonaResponse[]` |
| A/B/C → Orchestrator | jobs, status, results | `SimulationStatus`, `UXReport` |

**Dependency direction:** **D is the foundation** (everything renders through
it); **B and C are independent siblings** (no direct edge — they meet only inside
A); **A is the integrator** that consumes all three. This makes D and B the
safest to extract first (most depended-upon, fewest inbound deps).

---

## 4. Migration strategy (phased, low-risk)

**Principle:** extract bottom-up (D → B → C → A), introduce typed contracts
first, collapse the two stacks as each component lands, keep the Gradio UI
working at every step by pointing it at the new packages.

| Phase | Action | Exit criterion |
|---|---|---|
| **0. Contracts** | Promote `simulation_backend/core/models.py` to a shared `aux_contracts` package. Pick `PersonaProfile` (Pydantic) as the one persona model; deprecate the `Persona` dataclass. | Both stacks import the same models. |
| **1. Extract D (`aux_env`)** | Move `captcha_guard`, `scraper`, browser sessions. Introduce the `DeviceProfile` registry and unify the conflicting desktop/phone viewports. | Scanner and browser-sim both render via one `RenderRequest`. |
| **2. Extract B (`aux_personas`)** | Merge `personas.py` + `persona_manager.py` + `real_world_data.py`; retire `generator/*`. | One `GeneratePersonasRequest → FocusGroup` path; disk persistence kept. |
| **3. Extract C (`aux_ux`)** | Split `scanner.py` into `scan` + `knowledge`; move `notebooklm` heuristics into `knowledge`; move `report/*` into `report`. | `UXScanRequest → UXReport` callable without UI. |
| **4. Extract A (`aux_testing`)** | Consolidate `modes/runner.py` and `simulation_backend/modes/*` behind the orchestrator + job store. | One mode engine; duplicate deleted. |
| **5. Thin the UI** | Reduce `ui/app.py` to view + wiring against A–D contracts. | `app.py` holds no business logic. |
| **6. Decommission** | Delete the dead `ux_sim_app` engine code now superseded by the packages. | Single code path per concern. |

### Suggested end-state layout
```
aux_contracts/        # shared Pydantic models (personas, requests, reports)
aux_env/              # D: stealth browser, scraper, DeviceProfile registry
  devices.py          #    desktop / phone / tablet single source of truth
aux_personas/         # B: persona synthesis + real-world grounding
aux_ux/               # C: knowledge (heuristics) + scan + report/redesign
aux_testing/          # A: orchestrator, job store, mode runners
apps/
  api/                # FastAPI surface (from simulation_backend)
  ui/                 # Gradio surface (thin, from ux_sim_app/ui)
```

---

## 5. Why this split is the right cut

- **One reason to change each.** Bot-detection updates touch only `aux_env`;
  new heuristics touch only `aux_ux/knowledge`; a new persona-grounding source
  touches only `aux_personas`.
- **Phone/desktop becomes a real capability,** not a hard-coded constant copied
  in two files — both the scanner and the browser simulation request the *same*
  device profiles from D.
- **Kills the duplication** between `ux_sim_app` and `simulation_backend` by
  giving each concern exactly one home.
- **Testable in isolation** — each component has a typed input/output contract,
  so it can be unit-tested without spinning up the whole Gradio app.
