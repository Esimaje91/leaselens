"""Log format, request ids, and the privacy rule: no lease text, questions or answers in logs."""

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from fakes import ScriptedChatModel
from leaselens.core.config import Settings
from leaselens.core.logging import JsonFormatter, RequestIdFilter, request_id_var
from leaselens.main import create_app
from leaselens.retrieval.embeddings import HashingEmbedder
from pdf_factory import make_pdf

SECRET_CLAUSE = "Zanzibar Quokka shall pay 4321 marmalade tokens monthly."
SECRET_QUESTION = "Does Zanzibar Quokka owe marmalade?"
SECRET_ANSWER = "Quokka owes marmalade tokens."


def test_json_lines_carry_level_logger_request_id_and_extra_fields() -> None:
    record = logging.LogRecord(
        "leaselens.test", logging.INFO, __file__, 1, "hello %s", ("x",), None
    )
    record.duration_ms = 12
    token = request_id_var.set("req-42")
    try:
        RequestIdFilter().filter(record)
    finally:
        request_id_var.reset(token)

    entry = json.loads(JsonFormatter().format(record))

    assert entry["message"] == "hello x"
    assert (entry["level"], entry["logger"], entry["request_id"]) == (
        "INFO",
        "leaselens.test",
        "req-42",
    )
    assert entry["duration_ms"] == 12
    assert entry["ts"].endswith("+00:00")


@pytest.fixture
def chatty_client(database: Engine, test_settings: Settings) -> Iterator[TestClient]:
    answer = {
        "status": "answered",
        "statements": [
            {"text": SECRET_ANSWER, "kind": "lease_says", "sentence_ids": ["{first_id}"]}
        ],
    }
    with TestClient(create_app(test_settings.model_copy(update={"log_level": "DEBUG"}))) as client:
        app: Any = client.app
        app.state.embedder = HashingEmbedder()
        app.state.chat_model = ScriptedChatModel(answer)
        yield client


def test_logs_never_contain_lease_text_questions_or_answers(
    chatty_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    data = make_pdf([f"1. Rent. {SECRET_CLAUSE}"])

    document_id = chatty_client.post(
        "/api/v1/documents", files={"file": ("quokka-lease.pdf", data, "application/pdf")}
    ).json()["id"]
    chatty_client.post(f"/api/v1/documents/{document_id}/search", json={"query": SECRET_QUESTION})
    asked = chatty_client.post(
        f"/api/v1/documents/{document_id}/questions", json={"question": SECRET_QUESTION}
    )

    assert asked.status_code == 200  # the flow really ran
    logged = "\n".join(
        JsonFormatter().format(r)
        for r in caplog.records  # message plus every structured field
    )
    assert "request_id" in logged
    for secret in ("Zanzibar", "Quokka", "marmalade", "quokka-lease"):
        assert secret.lower() not in logged.lower(), f"{secret!r} leaked into the logs"
