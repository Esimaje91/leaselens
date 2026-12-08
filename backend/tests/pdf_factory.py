"""Build small PDFs in code so every test's input is visible in the test itself."""

from collections.abc import Collection, Sequence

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
