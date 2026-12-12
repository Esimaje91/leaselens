# ADR 0011: Frontend: React app with a PDF viewer that highlights citations

- **Status:** Accepted (6A: skeleton, documents, viewer and highlighting; 6B: summary and questions)
- **Date:** 2026-12-11

## Context

Everything so far is reachable only through the API. Phase 6 adds the screens a renter uses:
- upload and list leases;
- read the lease;
- see key terms and ask questions (6B);
- click any citation to see exactly where it is in the PDF.

## Decisions

1. **Stack:** React 19, TypeScript 7 (strict, plus `noUncheckedIndexedAccess`), and Tailwind CSS 4, as
   the project instructions specify. **Vite 8** is the dev server and bundler. The current Vite
   template lints with **oxlint**, which does the same job as ESLint, faster, so we kept it and added
   Prettier for formatting.
2. **Development has one origin.** The browser talks only to Vite, which proxies `/api` to FastAPI on
   port 8000, so no CORS configuration is needed in development. Serving in production is Phase 7.
3. **API types are generated, not handwritten.** `npm run gen:api` exports FastAPI's OpenAPI description
   (`python -m leaselens.openapi`) and generates `src/api/schema.d.ts` with `openapi-typescript`. That
   tool requires TypeScript 5, so it runs in isolation through `npx` with its own TypeScript, instead
   of forcing conflicting versions into the project. The generated file is committed; building doesn't
   need the generator.
4. **A minimal set of libraries:**
   - `react-router`: a URL per lease, so refresh and bookmarks work;
   - `pdfjs-dist`: Mozilla's PDF.js, which renders the PDF;
   - testing: Vitest, Testing Library and jsdom.

   There's no state-management or data-fetching library and no component kit: plain `fetch` with
   small hooks is enough for two screens. The lease page is code-split, so the home page doesn't
   download PDF.js.
5. **Highlighting is computed on the server, from the same extraction that produced the text.**
   - `GET /documents/{id}/pages/{n}/highlight?start=&end=` re-extracts the page from the stored PDF and
     **checks that it reproduces the stored text exactly**. If it doesn't (an older extractor), it
     returns 409 `stored_text_mismatch` instead of guessing.
   - It then returns one rectangle per line the range touches, in PDF points: the whole line box, or
     for part of a line, MuPDF's text search within that line (falling back to a proportional estimate,
     reported as `exact: false`).
   - The viewer draws page *n* at `scale` CSS pixels per point and multiplies rectangles by the same
     scale. Citations spanning pages make one call per page.
   - Doing this server-side avoids reconciling PDF.js's text layer with ours: the offsets are ours, and
     so is the mapping.
   - Tests read the PDF's own words back out of the returned rectangles, including a sentence that
     wraps across three lines of a real lease and a filled-in form value.
6. **`GET /documents/{id}/file`** serves the original PDF to the viewer.
7. **Safety in the UI:**
   - The disclaimer is always visible.
   - Errors show the backend's message (from the `{"error": {code, message}}` shape), with a specific
     message when the server can't be reached.
   - Review flags are **not shown** (ADR 0010; backlog item 1).
8. **Accessibility basics:** buttons have explicit labels (e.g. "Clause 7, Security Deposit, pages 1 to
   2"), errors use `role="alert"`, and the disclaimer uses `role="note"`.

## Consequences and limitations

- PDF.js is rendered in tests only through a stand-in. Visual rendering and highlight alignment are
  checked by hand in the browser, plus the server-side geometry tests.
- Highlight coordinates assume the page's crop box starts at (0, 0) and the page isn't rotated, which
  holds for the fixtures. Rotated or offset pages would misalign (backlog).
- No authentication (backlog item 3), and the app is for local use only until Phase 7.
