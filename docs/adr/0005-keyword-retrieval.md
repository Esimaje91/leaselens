# ADR 0005: Keyword retrieval with BM25

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

Phase 4 answers questions about a lease from cited chunks, so it needs the chunks relevant to a
question. Phase 3 builds this retrieval in two steps: keyword search (3A, this ADR) and semantic
search with embeddings fused with keyword search (3B).

A lease is small: the 21-page HUD-90105-A model lease has about 50 chunks. Search is always within one
lease, so performance is not a concern; ranking quality is.

## Decisions

1. **PostgreSQL does the language work.** `chunks.search_vector` is a STORED generated `tsvector`
   using the `english` configuration (stopwords, Snowball stemming: "payments" → "payment",
   "cleaning" → "clean"). Queries are normalised by the same configuration, so query and chunk
   terms always match. Because the database generates the column, it can't drift from the text,
   and the migration made already-stored documents searchable. No new dependency.
2. **Title words are weighted 'A', body words 'D'.** The title is also part of the body text, so a
   title word has both kinds of occurrence; the ranker can tell them apart.
3. **BM25 scoring in Python, not `ts_rank`.** `ts_rank` has no inverse document frequency: "landlord"
   (in most clauses) would count as much as "deposit". `leaselens.retrieval.keyword.bm25_rank`
   implements BM25 (k1 = 1.2, b = 0.75) with a BM25F-style title weight of 2. It is pure arithmetic
   over the lexemes PostgreSQL returns, so it is deterministic and unit-tested against the formula.
   **IDF is computed per lease** (N = that lease's chunks): rarity within this lease is what
   separates its clauses.
4. **OR semantics.** A chunk matches if it shares any term with the query; BM25 rewards sharing more.
   An AND match (as `plainto_tsquery` does) would return nothing for most natural questions.
5. **Only matching chunks are returned**, so a search can return fewer than `top_k` results, or
   none. An empty result is honest: no chunk uses the question's words.
6. **Explainable results.** Each result carries its rank, score, `keyword_rank` and
   `matched_terms`, and the response carries `query_terms` (the query as searched). This is needed
   for debugging now and for evaluation in Phase 5.
7. **Reciprocal Rank Fusion is implemented now** (`leaselens.retrieval.fusion`, k = 60) and
   unit-tested; 3B uses it to fuse keyword and semantic rankings. It fuses ranks, not scores,
   because BM25 scores and cosine similarities are on unrelated scales.
8. **Privacy:** queries are never logged, only the document id, the term count and timings.

## Evaluation so far

Golden tests (`tests/test_real_lease_search.py`) cover 12 questions on the three federal leases. The
expected clause was chosen from the clause titles before running the search, and keyword search puts
it first in every case. These questions use the lease's own vocabulary ("late fee", "security deposit",
"keys and locks").

## Consequences and known limitations

Keyword search fails when the question and the lease use different words. Observed during development:

| Lease | Question | Relevant clause | Keyword search ranks first |
|---|---|---|---|
| FTC | Can my landlord keep my deposit for cleaning? | 7 Security Deposit / 8 Cleaning Fee | 10 Vehicles & Garage Use |
| HUD-90105-A | Can my landlord keep my deposit for cleaning? | 7 Security Deposit | 19 Maintenance |
| HUD-90105-A | where can I park my car | (none clearly about parking) | 8 Charges for Utilities and Amenities |
| FTC | eviction | (no eviction clause) | no results |

Common words such as "keep" and "landlord" add noise, and synonyms ("bounced" vs "returned") match
only if both words happen to appear. These cases are the motivation for semantic search in Phase 3B,
and the start of its evaluation set.

Other limitations:
- English stemming only. A Spanish-language lease would need another configuration.
- The BM25 parameters are textbook defaults, not tuned; Phase 5 can tune them on an evaluation set.
- Numbers are terms ("13", "500"), so "clause 13" matches text containing "13", not necessarily
  clause 13.
