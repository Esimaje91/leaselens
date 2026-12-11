# ADR 0002: PDF validation and text extraction

- **Status:** Accepted; filled form-field values are written into their blanks (ADR 0010)
- **Date:** 2026-12-08

## Context

Every citation LeaseLens produces ("Lease, p. 4") depends on faithful, page-accurate text extraction.
Uploads are untrusted input: they may be the wrong format, damaged, encrypted, scanned, or very large.

## Decisions

1. **PyMuPDF 1.x (`pymupdf>=1.26,<2`).** It has better text and layout fidelity than pure-Python
   parsers. PyMuPDF 2.x bundles an ONNX layout model and pulls in roughly 200 MB of dependencies
   (onnxruntime, numpy, ...). Plain text extraction doesn't need that. Revisit when designing
   structure-aware chunking (Phase 2).
   *License:* AGPL-3.0. Acceptable for an open-source portfolio project. A closed-source or commercial
   deployment would need an Artifex commercial license, or a switch to `pypdf` (BSD).
2. **Stateless endpoint.** `POST /documents/extract` stores nothing; persistence arrives with the
   database in Phase 2, once the chunk schema is known.
3. **Validation in two stages.** First, cheap byte checks: empty, size, and the `%PDF-` signature in
   the first 1024 bytes, judged by content, never by the filename or declared content type. Then
   structural checks after parsing: a user password is required, zero pages, or the page limit is
   exceeded. The parsed document is reused for extraction (one parse) and always closed. Owner-only
   passwords (print/copy restrictions) are allowed, since they don't stop reading.
4. **Faithful text.** Normalisation covers only line endings, horizontal whitespace, blank-line runs,
   ligatures and invisible characters. It never rewrites words, joins hyphenated words, or drops
   headers. Text is read in content-stream order rather than sorted by position, which can interleave
   columns.
5. **Report, don't guess.** Quality problems are returned as warnings rather than hidden:
   - `pdf_repaired`: MuPDF silently reconstructs truncated or damaged files. Without this warning, a
     half-lease would look complete.
   - `no_text_layer`: the page has images but no text, so it's likely a scan. **No OCR** for now.
   - `blank_page`: no text and no images.
6. **Typed errors.** Each failure is a `LeaseLensError` subclass with a stable `code` and an HTTP status;
   one set of handlers renders every error as `{"error": {"code", "message"}}`. Unexpected exceptions
   become a generic 500 with the traceback logged, and internal details never reach the client.
7. **CPU-bound work off the event loop.** The route is a sync `def`, so FastAPI runs it in a worker
   thread.
8. **Privacy in logs.** Documents are identified by a SHA-256 prefix; filenames and text are never logged.

## Consequences and known limitations

- Scanned leases produce warnings but no text until OCR is added.
- A page that mixes a little text with a scanned image is not flagged (it has a text layer).
- Text drawn as vector outlines looks like a blank page.
- The upload is spooled to disk by Starlette before our size cap applies. Capping the total request
  size belongs in the reverse proxy (Phase 7).
- MuPDF parses untrusted input in C. Size and page limits reduce the exposure; per-request timeouts
  and container isolation are Phase 7 concerns.
