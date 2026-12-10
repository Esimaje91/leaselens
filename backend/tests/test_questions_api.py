"""POST /documents/{id}/questions with a scripted model: plumbing, grounding and policies."""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from fakes import FailingChatModel, ScriptedChatModel
from leaselens.core.config import Settings
from leaselens.llm.base import ChatModel
from leaselens.main import create_app
from leaselens.retrieval.embeddings import HashingEmbedder
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents"
MakeClient = Callable[..., TestClient]

CITED = {
    "status": "answered",
    "statements": [
        {"text": "The deposit is $1,500.", "kind": "lease_says", "sentence_ids": ["{first_id}"]},
        {"text": "Ask how it will be returned.", "kind": "explanation", "sentence_ids": []},
    ],
}


@pytest.fixture
def make_client(database: Engine, test_settings: Settings) -> Iterator[MakeClient]:
    clients: list[TestClient] = []

    def make(chat_model: ChatModel | None, **settings: Any) -> TestClient:
        client = TestClient(create_app(test_settings.model_copy(update=settings)))
        client.__enter__()
        clients.append(client)
        app: Any = client.app
        app.state.embedder = HashingEmbedder()
        app.state.chat_model = chat_model
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def _upload(client: TestClient) -> str:
    response = client.post(URL, files={"file": ("l.pdf", make_pdf(list(SAMPLE_LEASE_PAGES)), "")})
    document_id: str = response.json()["id"]
    return document_id


def _ask(client: TestClient, document_id: str, question: str = "How much is the deposit?") -> Any:
    return client.post(f"{URL}/{document_id}/questions", json={"question": question})


def test_answer_citations_carry_the_lease_text_and_position(make_client: MakeClient) -> None:
    model = ScriptedChatModel(CITED)
    client = make_client(model)
    document_id = _upload(client)

    response = _ask(client, document_id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["grounded"] is True
    assert body["notices"] == []
    assert body["model"] == "test/scripted"
    assert body["prompt_version"] == "qa-v1"
    # A short lease is answered from the whole text, not retrieved excerpts.
    assert body["context"] == "whole_lease"
    assert body["retrievers"] == []
    assert "not legal advice" in body["disclaimer"]
    lease_says, explanation = body["statements"]
    assert (lease_says["kind"], lease_says["verified"]) == ("lease_says", True)
    [citation] = lease_says["citations"]
    assert citation["sentence_id"] == "1.1"
    # The cited text comes from the lease, looked up by ID, and its offsets point at it.
    page = client.get(f"{URL}/{document_id}").json()["pages"][citation["page_start"] - 1]["text"]
    assert page[citation["start_offset"] : citation["end_offset"]] == citation["text"]
    assert explanation == {
        "text": "Ask how it will be returned.",
        "kind": "explanation",
        "verified": True,
        "citations": [],
    }
    # The model saw the question and every clause, numbered in reading order.
    prompt = model.prompts[0]
    assert "Question: How much is the deposit?" in prompt
    for title in ("Section 1: Parties", "Section 2: Rent", "Section 3: Security Deposit"):
        assert title in prompt


def test_retrieval_can_be_forced(make_client: MakeClient) -> None:
    model = ScriptedChatModel(CITED)
    client = make_client(model, qa_context="retrieval")

    body = _ask(client, _upload(client)).json()

    assert (body["context"], body["retrievers"]) == ("retrieval", ["keyword", "semantic"])
    assert '<source id="1" title="Section 3: Security Deposit (page 3)">' in model.prompts[0]


def test_long_leases_are_answered_from_retrieved_excerpts(
    make_client: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("leaselens.services.question_service.WHOLE_LEASE_MAX_CHARS", 10)
    client = make_client(ScriptedChatModel(CITED))

    body = _ask(client, _upload(client)).json()

    assert body["context"] == "retrieval"
    assert "This lease is long" in body["notices"][0]


def test_uncited_and_made_up_citations_are_flagged(make_client: MakeClient) -> None:
    answer = {
        "status": "answered",
        "statements": [{"text": "Rent is $9.", "kind": "lease_says", "sentence_ids": ["99.1"]}],
    }
    client = make_client(ScriptedChatModel(answer))

    body = _ask(client, _upload(client)).json()

    assert body["grounded"] is False
    assert body["statements"][0]["verified"] is False
    notices = " ".join(body["notices"])
    assert "cited no lease text" in notices
    assert "1 statement(s) about the lease had no valid citation" in notices
    assert "1 sentence ID(s) that do not exist" in notices


def test_not_in_lease_answer(make_client: MakeClient) -> None:
    answer = {
        "status": "not_in_lease",
        "statements": [
            {"text": "The lease does not say.", "kind": "explanation", "sentence_ids": []}
        ],
    }
    client = make_client(ScriptedChatModel(answer))

    body = _ask(client, _upload(client), "Is there a pool?").json()

    assert (body["status"], body["grounded"], body["notices"]) == ("not_in_lease", False, [])


def test_llm_switched_off_or_unreachable_is_503(make_client: MakeClient) -> None:
    for model, message in [(None, "switched off"), (FailingChatModel({}), "Start the Ollama app")]:
        client = make_client(model)
        response = _ask(client, _upload(client))

        assert response.status_code == 503
        assert response.json()["error"]["code"] == "llm_unavailable"
        assert message in response.json()["error"]["message"]


def test_unknown_document_and_invalid_question(make_client: MakeClient) -> None:
    client = make_client(ScriptedChatModel(CITED))

    assert _ask(client, "00000000-0000-0000-0000-000000000000").status_code == 404
    assert _ask(client, _upload(client), "   ").status_code == 422
