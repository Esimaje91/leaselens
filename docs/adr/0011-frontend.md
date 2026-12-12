# ADR 0011: Frontend: React app with a PDF viewer that highlights citations

- **Status:** Accepted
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
   - Review flags are **not shown** (ADR 0010; backlog item 1). Superseded: after the redesign
     passed the owner's labels, flags appear in the Summary tab (ADR 0013).
8. **Accessibility basics:** buttons have explicit labels (e.g. "Clause 7, Security Deposit, pages 1 to
   2"), errors use `role="alert"`, and the disclaimer uses `role="note"`.

## 6B: summary, questions, and the visual design

9. **Lease page tabs: Summary, Ask, Clauses.** They follow the WAI-ARIA tabs pattern, with arrow-key
   navigation.
   - **Summary** starts the background analysis, polls every 3 s while it runs, and shows the saved
     result next time.
   - Each of the 13 key terms shows its status **in words** (never colour alone), its summary, the
     sentences it comes from (collapsed), and any validation warning ("Check this: ...").
   - **Ask** keeps a session history and offers three example questions. Answers state the verdict in
     plain words ("The lease doesn't address this.").
10. **Definition of quality:** *reads like a careful friend's annotated copy of your lease: every claim
    points back to the words on the page.*
11. **One brand idea: two voices, two typefaces.**
    - What the **lease** says (quoted sentences and verified "the lease says" statements) is set in
      **Source Serif 4**, a face made for reading documents.
    - What **LeaseLens** says (explanations, the interface) is set in **Atkinson Hyperlegible**, which
      the Braille Institute designed for legibility.
    - **An unverified claim is never set in the lease's typeface:** it's shown in red as "Couldn't
      verify against the lease", and a test checks this.
    - This makes the project's provenance rule (what the lease says versus what the model infers)
      visible, not only present in the data.
    - Fonts are self-hosted through Fontsource (SIL Open Font License), so there are no requests to a
      font CDN.
12. **A cool, restrained palette.** Colours are defined as tokens named by job (`index.css`), and every
    pair was checked by calculation against WCAG 2.2 AA:

    | Pair | Ratio |
    |---|---|
    | ink `#15232E` on bg `#F4F7F9` / on white | 14.9 / 16.0 |
    | muted `#4B5B69` on bg / on white | 6.5 / 7.0 |
    | white on accent `#0F5F73` (primary action); accent on white (links, focus ring) | 7.2 |
    | control borders `#738696` on white (UI, needs 3:1) | 3.8 |
    | danger `#A4262C` on `#FBECEC` | 6.3 |
    | status text on its tint: stated / blank / unclear / not in lease | 5.6 / 7.1 / 6.9 / 6.2 |
    | highlight ring `#1B7FA6` on the white page (UI) | 4.5 |

    The accent marks the one primary action per screen ("Choose a PDF", "Summarise this lease",
    "Ask") and the selected tab. The highlight in the PDF changed from amber to a cool blue.
13. **Template tells removed:** small uppercase labels above headings, lines between list rows, a
    middot-joined metadata line, and default slate/blue Tailwind colours.
14. **Interaction details:**
    - tap targets of at least 44 px;
    - a visible `:focus-visible` ring on every background;
    - transitions of 150–200 ms on colour only;
    - `prefers-reduced-motion` honoured;
    - page titles name the place ("Your leases – LeaseLens");
    - a designed 404 page, a LeaseLens favicon and `theme-color`.

## Consequences and limitations

- PDF.js is rendered in tests only through a stand-in. Visual rendering and highlight alignment are
  checked by hand in the browser, plus the server-side geometry tests.
- The layout is desktop-first: the PDF and the panel sit side by side. A phone layout is on the backlog.
- The question history isn't saved; it lasts while the page is open.
- Highlight coordinates assume the page's crop box starts at (0, 0) and the page isn't rotated, which
  holds for the fixtures. Rotated or offset pages would misalign (backlog).
- No authentication (backlog item 3), and the app is for local use only until Phase 7.

## Addendum (2026-12-12): the first visit

With no leases stored, the home page is a short welcome instead of an empty list: what LeaseLens
does in one sentence, that the lease never leaves the computer, three steps (upload, read the
summary, ask), the upload box, and "Try it with a sample lease". The sample is the FTC's public
sample rental agreement, bundled with the backend (`leaselens/samples`) and added through
`POST /documents/sample`, the normal ingestion path (adding it twice reuses the document). It
lets someone see the app work, for a demo or before trusting it with their own lease.

Deliberately not a SaaS landing page: there are no accounts, prices or hosted service, so a hero,
feature grid and sign-up call would promise something that doesn't exist, and would put
marketing between the user and their lease. Returning users keep the compact upload box and list.

