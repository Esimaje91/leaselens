# ADR 0006: Local semantic search, hybrid fusion, optional reranking

- **Status:** Accepted; amended by ADR 0009 (reranker on by default)
- **Date:** 2026-12-09

## Context

Keyword search (ADR 0005) finds clauses only when the question uses the lease's own words. "Can I have a
dog?" returns nothing for HUD-90105-A, because the lease says "pets". Phase 3B adds search by meaning.

The options considered were a hosted embedding API (Voyage AI, which Anthropic recommends; OpenAI) or a
local model. **We chose local**, for three reasons:
- lease text, which contains personal details, never leaves the machine;
- no account, API key or cost;
- quality we measured to be good enough (below).

The other options remain possible behind the same interface.

## Decisions

1. **`Embedder` interface** (`embed_documents`, `embed_query`, `model_id`). Implementations:
   - `FastEmbedEmbedder`: the real one.
   - `HashingEmbedder`: a deterministic bag of hashed words, used by tests, so the suite never loads a
     model.

   The provider is chosen by `LEASELENS_EMBEDDING_PROVIDER` (`local` | `none`).
2. **Model: `BAAI/bge-small-en-v1.5` through fastembed.** It produces 384-dimensional vectors, is
   MIT-licensed, and runs as ONNX on the CPU with no PyTorch. fastembed serves a quantised ONNX export
   (`Qdrant/bge-small-en-v1.5-onnx-Q`), about 70 MB, downloaded on first use into
   `LEASELENS_MODEL_CACHE_DIR` (`data/models`, git-ignored). fastembed's default is the system temp
   directory, which the OS may clear. Models load lazily, so the app starts without network access.
3. **The query instruction is added by us.** BGE models expect queries to be prefixed "Represent this
   sentence for searching relevant passages: ". fastembed's `query_embed` does not add it for this
   model, so `FastEmbedEmbedder` does (table `QUERY_PREFIXES`).
4. **Chunks are embedded with their clause context:** `"Section 7: Security Deposit\n\n<text>"`. Without
   it, part 3 of a long clause wouldn't say what it is about.
5. **Storage: `chunk_embeddings` (chunk_id, model, embedding, created_at)**, keyed by (chunk, model).
   - The `vector` column has **no fixed dimension** and there is **no vector index**. Search always
     filters to one lease (~50 rows) and one model, and an exact cosine scan takes milliseconds.
     Approximate indexes (HNSW) need a fixed dimension and only pay off at a far larger scale.
   - Models can therefore be compared side by side (Phase 5) without migrations.
   - Rows cascade-delete with their chunk.
6. **Embedding status is derived, not stored.** `complete | partial | missing | disabled` is computed
   from row counts, so it cannot drift. It is shown on every document response.
7. **Embedding runs at upload, after the document is committed.**
   - A model failure is logged as a warning and the upload still succeeds, with status `missing`.
     Keyword search works without embeddings.
   - `POST /documents/{id}/embeddings` embeds whatever is missing and is idempotent (insert … on
     conflict do nothing). Re-uploading the same file does the same.
   - Changing the model therefore only requires calling the endpoint.
8. **Search modes:**
   - `keyword`, `semantic`, and `hybrid` (the default).
   - Each retriever contributes its top 20 candidates. Hybrid fuses them with Reciprocal Rank Fusion
     (k = 60), using ranks, never raw scores.
   - Hybrid **falls back to keyword with a notice** if semantic search can't run (switched off, no
     embeddings, or the model fails). Explicit `semantic` mode returns 503 instead, since the caller
     asked for exactly that.
   - Every result carries `keyword_rank`, `semantic_rank` and `semantic_similarity`. The response says
     which retrievers ran and what the score means (`score_kind`).
9. **Optional cross-encoder reranker** (`Xenova/ms-marco-MiniLM-L-6-v2`, Apache-2.0, ~80 MB) re-scores
   the candidates when `LEASELENS_RERANKER=local`. If it fails, the first-stage order is kept, with a
   notice. Off by default (see below).
10. **New dependencies:** `fastembed` (about 147 MB installed, mostly ONNX Runtime and numpy) and
    `pgvector` (the SQLAlchemy `vector` type; no required dependencies). Voyage's SDK was rejected:
    it would pull in numpy, Pillow, tokenizers, aiohttp and langchain for one HTTP call.

## Measurements

These are from `uv run pytest -m model -s`: 24 questions over the three federal leases. 12 use the
lease's own words ("golden") and 12 use everyday words. The expected clause was fixed from the clause
titles before any search ran.

| Configuration | Golden, first result | Paraphrased, first result | All, first result | All, in top 3 |
|---|---|---|---|---|
| Keyword (BM25) | 12/12 | 5/12 | 17/24 | 19/24 |
| Semantic | 11/12 | 9/12 | 20/24 | 22/24 |
| Hybrid (RRF) | 12/12 | 8/12 | 20/24 | 21/24 |
| Hybrid + reranker | 12/12 | 11/12 | 23/24 | 24/24 |

Latency on an Apple-silicon laptop (HUD-90105-A, 52 chunks):

| Operation | Time |
|---|---|
| Embedding at upload | ~3.5 s per lease |
| Keyword search | ~7 ms |
| Hybrid search | ~15 ms |
| Hybrid + reranker | ~530 ms |

How to read this:
- Hybrid keeps keyword's perfect score on exact vocabulary and gains most of semantic's paraphrase
  coverage. But it doesn't beat semantic search overall. RRF can promote a chunk that both retrievers
  rank as merely mediocre: for "How can the landlord end my lease?" it put *Keys and Locks* first.
- The reranker is the largest single gain, for about half a second per search.
- These are 24 questions written by the developer. That's a sanity check, not an evaluation; Phase 5
  builds a proper one.

## Consequences and known limitations

- **512-token model limit.** 2 of the 99 fixture chunks exceed it (the longest is 753 tokens), and their
  tails are truncated for semantic search only; keyword search still covers them. Options for later:
  smaller chunks, or embedding long chunks in windows.
- Semantic and hybrid search have no relevance cut-off: they always return `top_k` results. Deciding
  "nothing in this lease answers the question" is left to Phase 4, which must say when evidence is
  missing.
- English only: both bge-small-en and the English text-search configuration.
- Hard cases for every configuration so far: "Can I paint the walls?" (clause 20, *Restrictions on
  Alterations*) and "Can I get my landlord to fix things that are broken?" (clause 19, *Maintenance*).
- The first semantic request after startup loads the model (~0.3 s from cache; a one-time download
  before that).
- The Docker image (Phase 7) grows by the ONNX runtime and should bundle or pre-download the models.
