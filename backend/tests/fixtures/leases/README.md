# Real lease fixtures

Official model leases used as golden test inputs for extraction and chunking. All three are works of
the U.S. federal government, which are not subject to copyright in the United States (17 U.S.C. § 105).
All three are blank templates and contain no personal data.

| File | Source | Retrieved | SHA-256 |
|---|---|---|---|
| `hud-90105a-model-lease.pdf` | HUD Form 90105-A, Model Lease for Subsidized Programs: <https://www.hud.gov/sites/dfiles/OCHCO/documents/90105a.pdf> | 2026-12-08 | `8c0f96c59c3a2d14e07c75ba2a60a226559e38b3297b07a3c3b9cb245111e3e6` |
| `ftc-sample-rental-agreement.pdf` | FTC / consumer.gov sample rental agreement: <https://www.consumer.gov/sites/www.consumer.gov/files/articles/pdf/pdf-1050g-sample_rental_agreement_basic_beginning_renting_an_apartment_or_house.pdf> | 2026-12-08 | `c958ef9b776a43005a9e5432d25f92a817d188edfb5736010159ad3151e96c32` |
| `georgia-hud-92236-fillable.pdf` | HUD Form 92236-PRA (Section 811 PRA lease), fillable copy hosted by Georgia DCA: <https://dca.georgia.gov/document/forms/07hud911modelleasefillableupdated2020pdf/download> | 2026-12-08 | `876fa3ec96c44fd42197ce9863943c7f9c94872345f87f8ce484360a35b937eb` |

What each one exercises:

- **HUD 90105-A** (21 pages): bold numbered titles, a long preamble before clause 1, and an
  "OMB Control No." header repeated on 20 pages.
- **FTC** (3 pages): the clause number and its title sit on separate lines ("1." then "RENT:"), with a
  repeated page header.
- **HUD 92236** (9 pages): no bold anywhere, sub-items (a)–(i), a nested list that restarts at "1.",
  a genuinely missing clause 14, "Page N of 9" headers, and 31 fillable form fields.

Don't edit these files: tests assert facts about their exact contents.
