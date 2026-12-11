"""Generate filled-in copies of the fillable HUD-92236 lease, with known values, for evaluation.

The base form is a public-domain federal lease (tests/fixtures/leases/README.md). Every value here
is fictional ("Example...", "Sample..."), chosen so analysis output can be checked exactly. The
outputs are committed; re-run after changing VARIANTS:

    uv run python evals/make_filled_leases.py
"""

import sys
from pathlib import Path

import pymupdf

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = BACKEND / "tests/fixtures/leases/georgia-hud-92236-fillable.pdf"
OUT_DIR = BACKEND / "tests/fixtures/leases/generated"

# Form field name -> value. Field meanings were mapped from the text around each field.
VARIANTS: dict[str, dict[str, str]] = {
    "hud-92236-filled-a.pdf": {
        "This agreement made and entered into this 1": "15th",
        "This agreement made and entered into this 2": "March",
        "20": "26",
        "Text1": "Example Property Management LLC",
        "as LANDLORD and": "Jordan Rivera",
        "Text2": "3B",
        "located at": "1450 Maple Avenue,",
        "the LANDLORD dwelling unit number": "Springfield, Illinois 62704",
        "for a term of one year commencing on the": "1st",
        "day of": "April",
        "Text3": "26",
        "and ending on the": "31st",
        "day of_2": "March",
        "Text4": "27",
        "The total rent Contract Rent shall be": "1,150.00",
        "Text5": "water, sewer and",
        "undefined": "trash collection",
        "Text6": "85",
        "Text7": "electricity",
        "following utility services for which the Utility Allowance is 1": "and gas",
        "the direction of HUD as rental assistance payments on behalf of the": "850.00",
        "amounts shall be subject to change by reason of changes in": "300.00",
        "the LANDLORD or to such other person or persons or at such places as": (
            "the management office, 1450 Maple Avenue"
        ),
        "to the premises by the TENANT hisher family guests or agents and": "300.00",
    },
    "hud-92236-filled-b.pdf": {
        "This agreement made and entered into this 1": "2nd",
        "This agreement made and entered into this 2": "June",
        "20": "26",
        "Text1": "Sample Housing Partners Inc.",
        "as LANDLORD and": "Alex Morgan",
        "Text2": "7",
        "located at": "22 Harbor Street,",
        "the LANDLORD dwelling unit number": "Portland, Oregon 97205",
        "for a term of one year commencing on the": "1st",
        "day of": "July",
        "Text3": "26",
        "and ending on the": "30th",
        "day of_2": "June",
        "Text4": "27",
        "The total rent Contract Rent shall be": "980.00",
        "Text5": "ALL",
        "the direction of HUD as rental assistance payments on behalf of the": "640.00",
        "amounts shall be subject to change by reason of changes in": "340.00",
        "the LANDLORD or to such other person or persons or at such places as": (
            "the leasing office, 22 Harbor Street"
        ),
        "to the premises by the TENANT hisher family guests or agents and": "340.00",
    },
    # Generated after the form-value extraction fix, as a fresh held-out test (ADR 0010).
    "hud-92236-filled-c.pdf": {
        "This agreement made and entered into this 1": "20th",
        "This agreement made and entered into this 2": "August",
        "20": "26",
        "Text1": "Demo Realty Group LP",
        "as LANDLORD and": "Casey Lin",
        "Text2": "12",
        "located at": "780 Pine Road,",
        "the LANDLORD dwelling unit number": "Columbus, Ohio 43215",
        "for a term of one year commencing on the": "1st",
        "day of": "September",
        "Text3": "26",
        "and ending on the": "31st",
        "day of_2": "August",
        "Text4": "27",
        "The total rent Contract Rent shall be": "1,240.00",
        "Text5": "water and sewer",
        "Text6": "110",
        "Text7": "electricity, gas",
        "following utility services for which the Utility Allowance is 1": "and heat",
        "the direction of HUD as rental assistance payments on behalf of the": "910.00",
        "amounts shall be subject to change by reason of changes in": "330.00",
        "the LANDLORD or to such other person or persons or at such places as": (
            "the rent office, 780 Pine Road"
        ),
        "to the premises by the TENANT hisher family guests or agents and": "330.00",
    },
}


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, values in VARIANTS.items():
        if (OUT_DIR / name).exists() and "--force" not in sys.argv:
            # PDFs get a new random ID on every save; keep committed fixtures byte-identical.
            print(f"exists, skipped: {name} (use --force to regenerate)")
            continue
        doc = pymupdf.open(SOURCE)
        found = set()
        for page in doc:
            for widget in page.widgets():
                if widget.field_name in values:
                    widget.field_value = values[widget.field_name]
                    widget.text_fontsize = 0  # auto-size to fit the field
                    widget.update()
                    found.add(widget.field_name)
        missing = set(values) - found
        if missing:
            raise SystemExit(f"{name}: fields not found in the form: {sorted(missing)}")
        doc.save(OUT_DIR / name, garbage=3, deflate=True)
        print(f"wrote {OUT_DIR / name}")


if __name__ == "__main__":
    main()
