# AUX: Production-Grade API Layer & MCP Integration

This document outlines the technical architecture, API design, and Model Context Protocol (MCP) server specification for the AUX usability testing platform.

## 1. Technical Architecture

The AUX platform is designed as a modular, asynchronous system composed of several key layers:

- **API Gateway (FastAPI):** Serves as the primary entry point for RESTful requests, handling authentication, rate-limiting, and request validation.
- **MCP Server:** Provides a Model Context Protocol interface for seamless integration with AI agents.
- **Persona Manager:** Handles the generation and persistence of synthetic user personas using LLMs.
- **Simulation Orchestrator:** Manages the lifecycle of simulation jobs across different modes (Content, Browser, Visual).
- **Job Store:** Tracks simulation status and results (currently in-memory, designed for Redis/PostgreSQL migration).
- **Simulation Drivers:** Specialized components for executing simulations (OASIS for content, Playwright/Browserbase for browser actions, Vision LLMs for visual analysis).

### Data Flow
1. **Persona Generation:** Client requests a focus group → Persona Manager calls LLM → Personas saved to disk → Group ID returned.
2. **Simulation Lifecycle:** Client submits simulation request with Group ID → Orchestrator enqueues job → Job Store returns Job ID → Background worker executes simulation via appropriate Driver → Client polls Job ID for status/results.

## 2. API Design (v1)

All endpoints require an `X-API-Key` header for authentication.

### Personas
- `POST /api/v1/personas/generate`: Generate a new focus group.
- `GET /api/v1/personas`: List all focus groups.
- `GET /api/v1/personas/{group_id}`: Get details of a specific focus group.
- `DELETE /api/v1/personas/{group_id}`: Delete a focus group.

### Simulations
- `POST /api/v1/simulations`: Start a new simulation (returns `job_id`).
- `GET /api/v1/simulations`: List all simulation jobs.
- `GET /api/v1/simulations/{job_id}`: Poll status and retrieve results.
- `DELETE /api/v1/simulations/{job_id}`: Cancel a running simulation.

### Metadata
- `GET /health`: Health check.
- `GET /api/v1/modes`: List available simulation modes.

## 3. MCP Server Specification

The MCP server allows AI agents (e.g., in Claude Desktop or IDEs) to perform usability testing directly.

### Tools
- `generate_personas(business_description, customer_profile, num_personas)`: Returns a `focus_group_id`.
- `start_usability_test(focus_group_id, mode, target_url, task_description)`: Returns a `job_id`.
- `get_test_results(job_id)`: Returns the current status and results of a simulation.

## 4. Infrastructure Requirements

- **Hosting:** Dockerized deployment on AWS ECS/Fargate or GCP Cloud Run.
- **Database:**
    - **Metadata/Personas:** PostgreSQL for persistent storage.
    - **Job Queue/Results:** Redis for low-latency job tracking and caching.
- **Compute:** High-memory instances for concurrent Playwright sessions.
- **Storage:** S3-compatible storage for simulation artifacts (screenshots, videos, reports).
- **Secrets Management:** AWS Secrets Manager or HashiCorp Vault for API keys (OpenAI, Browserbase, etc.).

## 5. Concrete Implementation Tasks

1.  **Environment Setup:** Configure `AUX_API_KEY` in deployment environments.
2.  **Schema Hardening:** Continue refining Pydantic models with exhaustive edge-case validation.
3.  **Authentication Middleware:** Ensure `api_key_auth` dependency is consistently applied to all new routers.
4.  **Persistent Job Store:** Implement a Redis-backed `JobStore` for horizontal scalability.
5.  **MCP Tool Expansion:** Add tools for retrieving focus group lists and deleting resources.
6.  **Observability:** Integrate Sentry for error tracking and Prometheus for API metrics.
7.  **Automated Documentation:** Ensure `docs_url` is protected or disabled in production.

## 6. Prioritization: MVP vs. Future Enhancements

### MVP (Current Scope)
- Secure REST API with API Key auth and Rate-limiting.
- Basic MCP server with core usability testing tools.
- Stricter request validation.
- 100% endpoint coverage in integration tests.

### Phase 2 (Near Term)
- Redis/PostgreSQL persistence.
- Webhook notifications for job completion.
- Support for concurrent multi-URL simulations.

### Phase 3 (Long Term)
- RBAC (Role-Based Access Control) for enterprise users.
- Custom driver support for third-party browser grids.
- Real-time video streaming of simulations.
