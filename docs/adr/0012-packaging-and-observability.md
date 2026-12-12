# ADR 0012: Packaging, running and observability

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

Phase 7 makes LeaseLens run with one command, report its health, keep useful logs, and check every
change automatically.

A public deployment needs accounts and authentication first: today anyone who can reach the app can
read and delete every lease. It also needs a server able to run the models, which costs money and
conflicts with keeping the project free. So this phase packages the app for **a machine you control**.
Public hosting and authentication are one deferred decision (backlog item 3).

## Decisions

1. **One image serves the API and the frontend.** The React app is built in the image and served by
   FastAPI:
   - `/assets/*` holds the hashed build files;
   - any other non-API path returns `index.html`, so client-side routes survive a refresh;
   - API paths always get API errors, never the app;
   - files outside the build directory can't be reached (tested).

   One origin means no CORS and no reverse proxy or extra web server. The image is built in three
   stages (Node build, `uv sync --frozen --no-dev --no-editable`, slim runtime), runs as a non-root
   user, and is about 700 MB, mostly ONNX Runtime, numpy and PyMuPDF.
2. **Migrations run on every start** (`alembic upgrade head` in the entrypoint), so upgrading is
   rebuilding and restarting.
3. **`docker compose up -d` runs everything** (database and app) on `127.0.0.1:8080` only. The app
   **mounts `backend/data`**, the same directory the development server uses, so both ways of running
   see the same leases and download each model once. On Linux, a different user id may need
   `user:` in Compose (documented there).
4. **Ollama runs natively on the host.** Docker on macOS can't use the Apple GPU, so a model in a
   container would be several times slower. The app reaches it at `host.docker.internal:11434`;
   `extra_hosts: host-gateway` makes that name work on Linux too.
5. **Logs:**
   - JSON lines in containers (`LEASELENS_LOG_FORMAT=json`) and readable text in development;
   - every line carries a **request id**, taken from a safe incoming `X-Request-ID` or generated, and
     returned in the response;
   - one line per request records the method, path, status and duration, never the query string, body
     or headers;
   - uvicorn's own lines go through the same formatter, and its access log is off (ours replaces it);
   - **a test drives upload, search and a question with distinctive text and checks none of it
     appears in any log line**, including structured fields.
6. **Readiness, part by part.** `/health/ready` reports:
   - the database (required: a failure gives 503);
   - the language model (`ChatModel.check()`: is Ollama reachable and the model downloaded?, within
     2 s);
   - embeddings.

   Without the model the status is `degraded`, not an error, because upload, reading and search still
   work. The frontend shows a banner saying what to do ("Open the Ollama app"), rechecking every minute
   and on window focus. The container's `HEALTHCHECK` uses liveness (`/health`), so a missing model
   never causes restarts.
7. **CI with GitHub Actions** runs on pushes to `main` and on pull requests:
   - backend: ruff, mypy and pytest against `pgvector/pgvector:pg17`;
   - frontend: format, lint, typecheck, tests and build;
   - a Docker image build.

   The model-backed evaluations stay manual.
8. **No metrics stack.** Prometheus and Grafana would be overkill for a single-user local app; the
   structured logs already carry timings and token counts (backlog item 23).

## Verification (2026-12-12)

From the repository, `docker compose up -d` built and started the app (healthy in about 10 s). Through
`localhost:8080`:
- the app shell and client routes are served;
- readiness reports database, `qwen3.5:9b` and embeddings as `ok`, so the container reaches Ollama on
  the host;
- the stored PDF downloads;
- a real question was answered from the whole lease;
- the lease count is unchanged after `docker compose restart app`.

## Consequences

- Running on another machine requires Ollama there too; the compose variable
  `LEASELENS_OLLAMA_HOST` can point elsewhere.
- Analysis jobs still live in the server process (ADR 0008): a container restart marks running jobs as
  interrupted.
- Deferred, in the backlog: authentication and public hosting (3), metrics (23), image size (24), and
  scheduled model evaluations (25).
