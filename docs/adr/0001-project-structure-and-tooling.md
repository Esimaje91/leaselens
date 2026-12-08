# ADR 0001: Project structure and tooling

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

LeaseLens will grow from a FastAPI service into a RAG system with a React frontend, PostgreSQL/pgvector,
LLM provider abstractions, and an evaluation harness. Phase 0 must set conventions that hold up as that
complexity arrives, without building anything ahead of need.

## Decisions

1. **Monorepo with `backend/` (and later `frontend/`).** Each side owns its tooling and config; they evolve
   and deploy independently but are versioned together.
2. **`src/` layout** (`backend/src/leaselens`). Tests import the *installed* package, so packaging mistakes
   surface immediately instead of being masked by the working directory being on `sys.path`.
3. **uv for Python and dependency management.** One tool installs the interpreter, manages the venv, and
   produces a cross-platform lockfile (`uv.lock`) so local, CI, and Docker builds resolve identically.
   Metadata stays in standard `pyproject.toml` (PEP 621); dev tools use PEP 735 dependency groups.
4. **Python 3.12**, declared as `>=3.11`.
5. **Layered architecture with one-way imports:** `api → services → (db, ingestion, retrieval, llm)`; all may
   import `core`; `core` imports nothing from the app. Packages are created in the phase that needs them.
6. **Configuration via `pydantic-settings`**, `LEASELENS_` prefix, validated at startup (fail fast).
   Settings fields are added only when a phase uses them.
7. **App factory** (`create_app(settings)`), served with `uvicorn --factory`. No module-level app instance,
   so importing the package has no side effects and each test can build an isolated app. Routes read
   settings from `app.state` via a dependency, guaranteeing they see the settings the app was built with.
8. **ruff** (lint + format) and **mypy --strict** (with the pydantic plugin) as dev-only quality gates.
9. **Architecture Decision Records** in `docs/adr/` for significant decisions.

## Consequences

- Commands run from `backend/` (`uv run …`); `.env` lives in `backend/`.
- Contributors need uv installed; it bootstraps the correct Python itself.
- Strict typing adds friction for loosely typed libraries; targeted `# type: ignore[code]` with a reason is
  acceptable, blanket ignores are not.
- Deferred: database/Docker (first storage phase), JSON logging and tracing (Phase 7).
