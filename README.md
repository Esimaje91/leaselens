# LeaseLens

AI-powered residential lease review. Upload a lease, see its key provisions, flag clauses worth a closer look,
compare provisions against authoritative legal references for your jurisdiction, and ask questions, with every
answer grounded in cited evidence.

> **Disclaimer:** LeaseLens is an educational document-review tool. It is not legal advice and does not
> replace a qualified attorney or tenant-rights organization.

## Design principles

- **Evidence first.** Answers cite the lease (with page numbers) and legal sources. If evidence is missing, say so.
- **Clear provenance.** Keep separate what the lease says, what an authoritative source says, what the model
  infers, and what cannot be determined.
- **Jurisdiction before law.** Legal comparisons happen only after the relevant jurisdiction is established,
  using versioned, attributable sources with effective dates.
- **No fabrication.** Lease content, legal requirements, and citations are never invented.
- **Local by default.** Lease text never leaves the machine: models run locally. Before any hosted model or
  API is introduced, its data-use terms must be reviewed and the user told what would be sent.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Project foundation | ✅ |
| 1 | PDF upload and text extraction | ✅ |
| 2 | Document processing and chunking | ✅ |
| 3 | Retrieval and RAG | ✅ |
| 4 | LLM lease analysis and Q&A | ✅ |
| 5 | Evaluation framework | ✅ |
| 6 | React frontend | ✅ |
| 7 | Deployment and observability | ✅ (local packaging; public hosting deferred) |
| 8 | Answering experience: streaming, follow-ups, citation chips, ratings, dark theme | ✅ |
| 9 | UI refresh from the UX Pilot designs (ADR 0015) | ✅ |

## Tech stack

Python 3.12 · FastAPI · Pydantic · PyMuPDF · PostgreSQL 17 + pgvector · SQLAlchemy 2 · Alembic ·
fastembed (local ONNX embedding and reranking models) · Ollama (local language model) · Docker Compose ·
uv · pytest · ruff · mypy. Later phases add React + TypeScript + Tailwind.

## Run with Docker (the whole app)

Prerequisites: [Docker](https://www.docker.com/products/docker-desktop/) and the
[Ollama](https://ollama.com/download) app running on this computer with the model downloaded
(`ollama pull qwen3.5:9b`). Ollama stays outside Docker: on a Mac, Docker can't use the GPU.

```bash
docker compose up -d          # builds the image the first time (a few minutes)
```

Then open <http://localhost:8080>. Migrations run on start; uploads and downloaded models live in
`backend/data/` (shared with the development setup below), so nothing is lost on restart or rebuild.
`docker compose logs -f app` shows the logs (one JSON object per line, each with a `request_id`);
<http://localhost:8080/api/v1/health/ready> reports each part (database, language model, embeddings).
After pulling changes: `docker compose up -d --build`. The app listens on localhost only: there are no
accounts yet (see [docs/backlog.md](docs/backlog.md)).

## Getting started (development)

Prerequisites: [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs the right Python
for you), [Docker](https://www.docker.com/products/docker-desktop/), and, for questions,
[Ollama](https://ollama.com/download) with the model downloaded: `ollama pull qwen3.5:9b` (7.6 GB).

```bash
docker compose up -d db      # from the repo root: start PostgreSQL only (dev + test databases)
cd backend
uv sync                      # create .venv with Python 3.12 + all dependencies
cp .env.example .env         # LEASELENS_DATABASE_URL is required; the example matches docker-compose
uv run alembic upgrade head  # create/update the database tables
uv run uvicorn leaselens.main:create_app --factory --reload
```

Then open <http://localhost:8000/api/v1/health> or the interactive docs at <http://localhost:8000/docs>.

**The website** (needs [Node.js](https://nodejs.org) 26 LTS), in a second terminal:

```bash
cd frontend
npm install                  # first time only
npm run dev                  # then open http://localhost:5173
```

Vite forwards `/api` calls to the backend on port 8000, so both must be running.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | Liveness: is the process up? |
| `GET` | `/api/v1/health/ready` | Readiness: is the database reachable? (503 if not) |
| `POST` | `/api/v1/documents` | Upload and store a lease PDF (multipart field `file`). 201 when created; 200 with the existing document if the identical file was already uploaded. |
| `POST` | `/api/v1/documents/sample` | Add the bundled sample lease (the FTC's public sample rental agreement), to try LeaseLens without a lease of your own. Adding it again returns the same document |
| `GET` | `/api/v1/documents` | List stored documents, newest first (`limit`, `offset`) |
| `GET` | `/api/v1/documents/{id}` | A stored document with the text of every page |
| `GET` | `/api/v1/documents/{id}/file` | The original PDF (for the viewer) |
| `GET` | `/api/v1/documents/{id}/pages/{n}/highlight?start=&end=` | Rectangles on page *n* covering a range of its text: how citations are highlighted |
| `GET` | `/api/v1/documents/{id}/chunks` | The lease split into clause-sized chunks: clause number and title, pages, and exact character offsets |
| `POST` | `/api/v1/documents/{id}/search` | Find the chunks most relevant to a question: `{"query": "...", "top_k": 5, "mode": "hybrid"}`. Modes: `keyword` (BM25), `semantic` (embeddings), `hybrid` (both, fused; the default). Results carry clause, pages, offsets and each retriever's rank |
| `POST` | `/api/v1/documents/{id}/questions` | Ask a question (`{"question": "...", "previous": [...]}`). A local model answers from the whole lease (or, for long leases, the most relevant clauses); every statement is labelled `lease_says` or `explanation`, and citations carry the lease's own sentence text with page and character offsets. `previous` (optional, at most 3 earlier exchanges) lets a follow-up such as "and pets?" be understood; the response's `asked_as` shows how it was read |
| `POST` | `/api/v1/documents/{id}/questions/stream` | The same answer as Server-Sent Events: each statement is sent once it is complete and its citations are checked; `done` carries the saved entry. Closing the connection stops the model |
| `GET` / `DELETE` | `/api/v1/documents/{id}/questions` | The saved questions and answers for the lease; clear them |
| `PUT` | `/api/v1/documents/{id}/questions/{qid}/feedback` | Rate a saved answer (`{"feedback": "up" \| "down" \| null, "note": "..."}`), stored locally |
| `POST` | `/api/v1/documents/{id}/analysis` | Analyse the lease in the background (202): 13 key terms with citations and status (`stated` / `blank_in_form` / `not_in_lease` / `unclear`), plus clauses worth a closer look. Returns the saved result (200) if there is one; `?refresh=true` re-runs |
| `GET` | `/api/v1/documents/{id}/analysis` | The analysis status (`running` / `complete` / `failed`), its current step while running (the key terms are readable before the clauses are checked), and the result |
| `DELETE` | `/api/v1/documents/{id}/analysis` | Stop a running analysis (before its next step), or remove the saved one |
| `POST` | `/api/v1/documents/{id}/embeddings` | Embed the chunks that have no embedding yet (for documents uploaded before embeddings were enabled, or after changing the model). Safe to repeat |
| `DELETE` | `/api/v1/documents/{id}` | Delete a document and its stored PDF |
| `POST` | `/api/v1/documents/extract` | Extract text without storing anything |

```bash
curl -F "file=@lease.pdf" http://localhost:8000/api/v1/documents
curl -X POST http://localhost:8000/api/v1/documents/<id>/search \
  -H 'Content-Type: application/json' -d '{"query": "What happens if I pay rent late?"}'
```

> **No authentication yet.** Anyone who can reach the API can read and delete every document. Run it
> locally only; accounts must exist before any public deployment.

Errors always have the shape `{"error": {"code": "...", "message": "..."}}`. Clients should branch on `code`
(for example `not_a_pdf` 415, `file_too_large` 413, `encrypted_pdf` / `corrupt_pdf` / `too_many_pages` 422).
Scanned pages are **not** OCR'd. They are reported as a `no_text_layer` warning.

**Embeddings run locally.** Lease text is embedded on your machine with `BAAI/bge-small-en-v1.5`
(through fastembed); it is never sent to an API. The model (~70 MB) is downloaded from Hugging Face the
first time it's needed, into `backend/data/models/`. Every document reports an `embedding_status`. If
embedding fails at upload, the upload still succeeds and hybrid search falls back to keyword search, and
says so in `notices`. A cross-encoder reranker (on by default; `LEASELENS_RERANKER=none` turns it off)
improves ranking at about 0.5 s per search; see [ADR 0006](docs/adr/0006-semantic-and-hybrid-retrieval.md).

**Questions are answered locally too**, by `qwen3.5:9b` running in the Ollama app (a median of about
11 s per answer on the evaluation set). Answers stream into the page statement by statement, and can be
stopped. The model reads the whole lease when it fits (most leases), which measured better than
answering from retrieved excerpts; longer leases fall back to hybrid search with reranking. The model cites lease sentences by ID and our code attaches the actual text, so a citation is
always the lease's own wording. Statements about the lease without a valid citation are marked
`verified: false`, and questions the lease doesn't cover come back as `not_in_lease`. If Ollama isn't
running, the endpoint returns 503 `llm_unavailable` saying so. See
[ADR 0007](docs/adr/0007-local-llm-grounded-answers.md).

**Lease analysis** runs in the background (a few minutes per lease) and is saved. Besides the key
terms, it points out deadlines and charges that fall on the tenant and parts of the form still left
blank. Each of these quotes the lease, and code checks the quote is really there; the first, looser
design misled two times in three and was replaced (ADRs 0010, 0013). Every key term and
flag cites the lease; code (not just the prompt) removes legal conclusions such as "illegal", downgrades
uncited claims to `unclear`, and warns about any figure in a summary that isn't in the cited text. Flags
are prompts to look closer and ask questions, never legal judgments. See
[ADR 0008](docs/adr/0008-lease-analysis.md).

## Development

All commands run from `backend/`. Tests need the database container running (`docker compose up -d db`);
they use a separate `leaselens_test` database and never touch development data.

```bash
uv run pytest                # tests (offline; real ML models are never loaded)
uv run pytest -m model -s    # retrieval quality with the real local models (downloads them once)
uv run pytest -m llm -s      # answer quality with the local language model (Ollama must be running)
uv run ruff check .          # lint
uv run ruff format .         # format
uv run mypy src tests        # type-check (strict)

# After changing a model in src/leaselens/db/models.py:
uv run alembic revision --autogenerate -m "describe the change"   # then review the generated file
uv run alembic upgrade head
```

## Evaluation

A versioned evaluation set (`backend/evals/datasets/`, 133+ questions over the fixture leases, with
gold clauses, a dev/test split and question styles) measures retrieval and question answering. Every
run records the git commit, dataset version, models and settings, and reports 95% bootstrap
intervals; comparisons are paired, listing the questions that got better or worse. Model replies are
cached, so re-scoring is free. See [ADR 0009](docs/adr/0009-evaluation-harness.md).

```bash
uv run python -m leaselens.evals validate                    # check the datasets
uv run python -m leaselens.evals run retrieval --split dev   # ~1 min
uv run python -m leaselens.evals run qa --split dev          # ~20 min (Ollama running)
uv run python -m leaselens.evals run qa --split dev --context whole_lease --label whole-lease
uv run python -m leaselens.evals run followups --split dev   # two-turn follow-up questions
uv run python -m leaselens.evals run qa --split dev --with-context   # after an unrelated question
uv run python -m leaselens.evals compare evals/results/A.json evals/results/B.json
uv run python -m leaselens.evals feedback export             # thumbs-down answers, for review
```

Thumbs-down ratings from the app are exported to `evals/feedback/thumbs_down.toml` (git-ignored: they
are your own questions) as candidates for the evaluation set; each needs a gold clause chosen from the
lease before it is added.

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs the backend and frontend
checks and a Docker build on every push.

Frontend checks, from `frontend/`: `npm run typecheck`, `npm run lint`, `npm test`, `npm run build`;
`npm run gen:api` regenerates the API types after backend schema changes.

Work against `dev`; run `test` only to report final numbers, so the held-out set stays held out.

Faithfulness (do cited sentences support each claim?) is judged by `gemma4:26b`, validated against 79
human labels (`evals/labels/faithfulness.toml`); about 87–91% of answer claims are fully supported. The
first flag design was judged misleading two times in three; the quote-checked redesign was judged
useful in 15 of 15 sampled flags (ADR 0013). See
[ADR 0010](docs/adr/0010-faithfulness-and-analysis-evaluation.md).

```bash
uv run python -m leaselens.evals run analysis --split dev            # key terms, values, flag recall
uv run python -m leaselens.evals labels agree --set heldout          # judge vs human labels
uv run python -m leaselens.evals run faithfulness --from evals/results/<qa run>.json
```

## Project structure

```
backend/
  src/leaselens/
    main.py        # create_app() factory
    core/          # settings, logging; depends on nothing else in the app
    api/           # HTTP routes, upload handling, error handlers; thin, no business logic
    schemas/       # Pydantic request/response models (the API contract)
    services/      # use-cases orchestrating the layers below; no HTTP
    ingestion/     # PDF validation, page/line extraction, clause chunking
    retrieval/     # BM25, rank fusion, embedding and reranking models behind interfaces
    llm/           # language-model interface and the Ollama implementation
    qa/            # numbered lease sentences, answer schema, citation grounding, prompts
    analysis/      # key-term fields, safeguard checks, analysis prompts and validation
    evals/         # evaluation harness: datasets, metrics, bootstrap statistics, CLI
    db/            # SQLAlchemy models, session setup, repositories (queries, no commits)
    storage/       # file storage for original PDFs (local disk; swappable)
  evals/datasets/  # evaluation questions with gold labels (TOML)
  migrations/      # Alembic database migrations
  tests/
frontend/          # React + TypeScript + Tailwind app (Vite); src/api/schema.d.ts is generated
docker/            # container init scripts
docs/adr/          # Architecture Decision Records
```

Imports flow one way: `api → services → (db, ingestion, retrieval, llm)`, and everything may use `core`.
Packages are added in the phase that first needs them. See
the [ADRs](docs/adr/).

## Configuration

Settings come from environment variables with a `LEASELENS_` prefix, or from `backend/.env`. See
[`backend/.env.example`](backend/.env.example). Invalid values stop the app at startup with a validation error.
