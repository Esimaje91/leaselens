"""Build small PDFs in code so every test's input is visible in the test itself."""

from collections.abc import Collection, Mapping, Sequence

import pymupdf


def make_pdf(
    page_texts: Sequence[str],
    *,
    image_pages: Collection[int] = (),
    user_password: str | None = None,
    owner_password: str | None = None,
) -> bytes:
    """Create a PDF with one page per entry in ``page_texts`` ("" gives a page with no text).

    ``image_pages`` lists 1-based page numbers that get an embedded image, simulating a scan
    when the page has no text.
    """
    document = pymupdf.open()
    for page_number, text in enumerate(page_texts, start=1):
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
        if page_number in image_pages:
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), False)
            pixmap.clear_with(200)
            page.insert_image(pymupdf.Rect(72, 100, 272, 300), pixmap=pixmap)

    if user_password or owner_password:
        data: bytes = document.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,  # type: ignore[attr-defined]  # missing from stubs
            user_pw=user_password or "",
            owner_pw=owner_password or user_password or "",
        )
    else:
        data = document.tobytes()
    document.close()
    return data


SAMPLE_LEASE_PAGES = (
    "RESIDENTIAL LEASE AGREEMENT\n1. Parties. Landlord and Tenant agree as follows.",
    "2. Rent. Tenant shall pay $1,500 per month.",
    "3. Security Deposit. Tenant shall pay a deposit of $1,500.",
)


def make_fillable_pdf(
    lines: Sequence[str], fields: Mapping[int, str], *, over_blank: bool = False
) -> bytes:
    """One page with ``lines`` of text (one per 20pt) and a filled text field for each line listed
    in ``fields`` (line index -> value), as on a lease filled in on screen. The field sits to the
    right of the text, or, with ``over_blank``, exactly over the line's run of underscores."""
    document = pymupdf.open()
    page = document.new_page()
    for index, text in enumerate(lines):
        page.insert_text((72, 100 + 20 * index), text)
    for index, value in fields.items():
        widget = pymupdf.Widget()
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT  # type: ignore[attr-defined]  # not in stubs
        widget.field_name = f"field{index}"
        widget.field_value = value
        widget.rect = pymupdf.Rect(300, 88 + 20 * index, 500, 104 + 20 * index)
        if over_blank:
            text = lines[index]
            start = text.index("_")
            end = len(text) - len(text[start:].lstrip("_"))
            x0 = 72 + pymupdf.get_text_length(text[:start], fontsize=11)
            x1 = 72 + pymupdf.get_text_length(text[:end], fontsize=11)
            widget.rect = pymupdf.Rect(x0, 88 + 20 * index, x1, 104 + 20 * index)
        page.add_widget(widget)
    data: bytes = document.tobytes()
    document.close()
    return data
