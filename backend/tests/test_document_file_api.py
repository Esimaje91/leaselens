"""GET /documents/{id}/file and /pages/{n}/highlight: what the PDF viewer needs."""

from pathlib import Path
from typing import Any

import pymupdf
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents"
FIXTURES = Path(__file__).parent / "fixtures" / "leases"


def _upload(client: TestClient, data: bytes, name: str = "lease.pdf") -> str:
    response = client.post(URL, files={"file": (name, data, "application/pdf")})
    assert response.status_code in (200, 201)
    document_id: str = response.json()["id"]
    return document_id


def _highlight(client: TestClient, document_id: str, page: int, start: int, end: int) -> Any:
    return client.get(
        f"{URL}/{document_id}/pages/{page}/highlight", params={"start": start, "end": end}
    )


def _text_in(data: bytes, page: int, rects: list[dict[str, float]]) -> str:
    """The PDF's own words whose centre lies inside the rectangles, read independently with
    PyMuPDF, in reading order."""
    document = pymupdf.open(stream=data)
    words = []
    for x0, y0, x1, y1, word, *_ in document[page - 1].get_text("words"):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if any(r["x0"] <= cx <= r["x1"] and r["y0"] <= cy <= r["y1"] for r in rects):
            words.append(word)
    return " ".join(words)


def test_file_returns_the_original_pdf(db_client: TestClient) -> None:
    data = make_pdf(list(SAMPLE_LEASE_PAGES))
    document_id = _upload(db_client, data, name='my "lease".pdf')

    response = db_client.get(f"{URL}/{document_id}/file")

    assert response.status_code == 200
    assert response.content == data
    assert response.headers["content-type"] == "application/pdf"
    # Quotes in the name are made safe, so they can't break the header.
    assert response.headers["content-disposition"] == 'inline; filename="my %22lease%22.pdf"'


def test_highlight_covers_exactly_part_of_a_line(db_client: TestClient) -> None:
    data = make_pdf(list(SAMPLE_LEASE_PAGES))
    document_id = _upload(db_client, data)
    page_text = SAMPLE_LEASE_PAGES[
        2
    ]  # "3. Security Deposit. Tenant shall pay a deposit of $1,500."
    start = page_text.index("Tenant")

    response = _highlight(db_client, document_id, 3, start, len(page_text))

    assert response.status_code == 200
    body = response.json()
    assert body["exact"] is True
    assert (body["width"], body["height"]) == (595.0, 842.0)  # A4 in points
    assert len(body["rects"]) == 1
    assert _text_in(data, 3, body["rects"]) == "Tenant shall pay a deposit of $1,500."


def test_highlight_spans_lines_on_a_real_lease(db_client: TestClient) -> None:
    data = (FIXTURES / "ftc-sample-rental-agreement.pdf").read_bytes()
    document_id = _upload(db_client, data, "ftc.pdf")
    page_text = db_client.get(f"{URL}/{document_id}").json()["pages"][0]["text"]
    sentence = "This deposit will be held to cover any possible damage to the property."
    flat = page_text.replace("\n", " ")
    start = flat.index(sentence)

    body = _highlight(db_client, document_id, 1, start, start + len(sentence)).json()

    assert len(body["rects"]) >= 1
    assert " ".join(_text_in(data, 1, body["rects"]).split()) == sentence


def test_highlight_finds_filled_form_values(db_client: TestClient) -> None:
    data = (FIXTURES / "generated" / "hud-92236-filled-a.pdf").read_bytes()
    document_id = _upload(db_client, data, "filled.pdf")
    page_text = db_client.get(f"{URL}/{document_id}").json()["pages"][0]["text"]
    start = page_text.index("$1,150.00")

    body = _highlight(db_client, document_id, 1, start, start + len("$1,150.00")).json()

    # The value lives in a form field drawn over the blank: the rectangle must be over it.
    [rect] = body["rects"]
    widget = next(
        w.rect for w in pymupdf.open(stream=data)[0].widgets() if w.field_value == "1,150.00"
    )
    assert rect["x0"] <= widget.x1
    assert rect["x1"] >= widget.x0
    assert abs((rect["y0"] + rect["y1"]) / 2 - (widget.y0 + widget.y1) / 2) < 8


def test_highlight_errors(db_client: TestClient, database: Engine) -> None:
    document_id = _upload(db_client, make_pdf(list(SAMPLE_LEASE_PAGES)))
    unknown = "00000000-0000-0000-0000-000000000000"

    assert _highlight(db_client, unknown, 1, 0, 5).status_code == 404
    missing_page = _highlight(db_client, document_id, 9, 0, 5)
    assert missing_page.json()["error"]["code"] == "page_not_found"
    bad_range = _highlight(db_client, document_id, 1, 5, 500)
    assert (bad_range.status_code, bad_range.json()["error"]["code"]) == (422, "invalid_text_range")
    assert _highlight(db_client, document_id, 1, 5, 5).status_code == 422
    assert db_client.get(f"{URL}/{unknown}/file").status_code == 404

    with database.begin() as connection:  # as if an older extractor had produced the text
        connection.execute(
            text("UPDATE pages SET text = 'changed' || text WHERE document_id = :d"),
            {"d": document_id},
        )
    stale = _highlight(db_client, document_id, 1, 0, 5)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "stored_text_mismatch")


def _rotated_or_cropped_pdf(*, rotation: int = 0, crop: bool = False) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((72, 100), "1. Rent. Rent is due on the first of the month.")
    if crop:
        page.set_cropbox(pymupdf.Rect(50, 50, 545, 792))
    page.set_rotation(rotation)
    data: bytes = document.tobytes()
    return data


def test_highlight_follows_page_rotation(db_client: TestClient) -> None:
    data = _rotated_or_cropped_pdf(rotation=90)
    document_id = _upload(db_client, data, "rotated.pdf")
    text_ = db_client.get(f"{URL}/{document_id}").json()["pages"][0]["text"]
    start = text_.index("Rent is due")

    body = _highlight(db_client, document_id, 1, start, len(text_)).json()

    [rect] = body["rects"]
    assert (body["width"], body["height"]) == (842.0, 595.0)  # as displayed: landscape
    assert rect["y1"] - rect["y0"] > rect["x1"] - rect["x0"]  # the line now runs top to bottom
    # Mapping back to the unrotated page lands exactly on the cited words.
    page = pymupdf.open(stream=data)[0]
    back = pymupdf.Rect(rect["x0"], rect["y0"], rect["x1"], rect["y1"]) * page.derotation_matrix
    back.normalize()
    words = [w[4] for w in page.get_text("words") if pymupdf.Rect(w[:4]).intersects(back)]
    assert " ".join(words) == "Rent is due on the first of the month."


def test_highlight_is_relative_to_the_visible_area(db_client: TestClient) -> None:
    data = _rotated_or_cropped_pdf(crop=True)
    document_id = _upload(db_client, data, "cropped.pdf")
    text_ = db_client.get(f"{URL}/{document_id}").json()["pages"][0]["text"]

    body = _highlight(db_client, document_id, 1, 0, len(text_)).json()

    [rect] = body["rects"]
    assert (body["width"], body["height"]) == (495.0, 742.0)  # the crop box, not the paper
    assert 20 < rect["x0"] < 25  # 72 on the paper minus the 50-point crop offset
