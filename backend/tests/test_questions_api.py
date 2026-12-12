"""POST /documents/{id}/questions with a scripted model: plumbing, grounding and policies."""

import json
import tomllib
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from fakes import (
    FailingChatModel,
    FollowUpChatModel,
    ScriptedChatModel,
    StreamingScriptedChatModel,
)
from leaselens.core.config import Settings
from leaselens.evals.feedback import export_feedback
from leaselens.llm.base import ChatModel
from leaselens.main import create_app
from leaselens.retrieval.embeddings import HashingEmbedder
from leaselens.services.question_service import QuestionService, StatementReady
from leaselens.services.search_service import SearchService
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


def test_answered_questions_are_saved_and_can_be_cleared(
    make_client: MakeClient, database: Engine
) -> None:
    from sqlalchemy import text

    client = make_client(ScriptedChatModel(CITED))
    document_id = _upload(client)
    first = _ask(client, document_id, "How much is the deposit?").json()
    _ask(client, document_id, "Can I have a pet?")

    history = client.get(f"{URL}/{document_id}/questions").json()

    assert [item["question"] for item in history["items"]] == [
        "How much is the deposit?",
        "Can I have a pet?",
    ]
    assert history["items"][0]["answer"] == first  # exactly what was returned
    assert client.delete(f"{URL}/{document_id}/questions").status_code == 204
    assert client.get(f"{URL}/{document_id}/questions").json()["items"] == []

    _ask(client, document_id, "One more?")
    client.delete(f"{URL}/{document_id}")
    with database.connect() as connection:  # deleting the lease deletes its history
        assert connection.scalar(text("SELECT count(*) FROM questions")) == 0


def test_failed_questions_are_not_saved(make_client: MakeClient) -> None:
    client = make_client(FailingChatModel({}))
    document_id = _upload(client)

    assert _ask(client, document_id).status_code == 503
    assert client.get(f"{URL}/{document_id}/questions").json()["items"] == []
    assert client.get(f"{URL}/00000000-0000-0000-0000-000000000000/questions").status_code == 404


# --- Streaming ----------------------------------------------------------------------------------


def _stream(client: TestClient, document_id: str, question: str = "How much is the deposit?"):  # type: ignore[no-untyped-def]
    response = client.post(f"{URL}/{document_id}/questions/stream", json={"question": question})
    events = []
    for block in response.text.split("\n\n"):
        if block.strip():
            name, data = block.split("\n", 1)
            events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return response, events


def test_streamed_answers_arrive_in_order_and_match_the_final_answer(
    make_client: MakeClient,
) -> None:
    client = make_client(StreamingScriptedChatModel(CITED, piece=5))
    document_id = _upload(client)

    response, events = _stream(client, document_id)

    assert response.headers["content-type"].startswith("text/event-stream")
    assert [name for name, _ in events] == ["stage", "status", "statement", "statement", "done"]
    assert events[0][1] == {"stage": "reading", "pages": 3, "context": "whole_lease"}
    assert events[1][1] == {"status": "answered"}
    saved_entry = events[-1][1]
    done = saved_entry["answer"]
    assert [data for name, data in events if name == "statement"] == done["statements"]
    assert done["statements"][0]["citations"][0]["text"]  # the lease's own words
    # The same answer as the non-streaming endpoint (same scripted reply), and it was saved.
    plain = _ask(client, document_id).json()
    assert {**done, "usage": None} == {**plain, "usage": None}
    saved = client.get(f"{URL}/{document_id}/questions").json()["items"]
    assert saved[0] == saved_entry


def test_stream_errors(make_client: MakeClient) -> None:
    off = make_client(None)
    assert (
        off.post(f"{URL}/{_upload(off)}/questions/stream", json={"question": "x"}).status_code
        == 503
    )
    client = make_client(FailingChatModel(CITED))
    document_id = _upload(client)
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        client.post(f"{URL}/{missing}/questions/stream", json={"question": "x"}).status_code == 404
    )

    _, events = _stream(client, document_id)  # the model fails after the stream has started

    assert [name for name, _ in events] == ["stage", "error"]
    assert events[-1][1]["code"] == "llm_unavailable"
    assert client.get(f"{URL}/{document_id}/questions").json()["items"] == []  # not saved


def test_stopping_closes_the_model_stream_and_nothing_is_answered(
    make_client: MakeClient, test_settings: Settings
) -> None:
    model = StreamingScriptedChatModel(CITED, piece=3)
    client = make_client(model)
    document_id = _upload(client)
    app: Any = client.app
    with app.state.session_factory() as session:
        service = QuestionService(session, SearchService(session, embedder=None), model)
        statements = 0

        def stop() -> bool:  # the user presses Stop once the first statement is shown
            return statements >= 1

        events = []
        for event in service.ask_stream(uuid.UUID(document_id), "Deposit?", stop=stop):
            events.append(type(event).__name__)
            statements += isinstance(event, StatementReady)

    assert events == ["Reading", "StatusKnown", "StatementReady"]
    assert model.closed
    assert model.pieces_sent < len(json.dumps(CITED)) / 3  # it did not run to the end


def test_answers_can_be_rated_and_the_note_is_kept_only_with_a_thumbs_down(
    make_client: MakeClient,
) -> None:
    client = make_client(ScriptedChatModel(CITED))
    document_id = _upload(client)
    _ask(client, document_id)
    [entry] = client.get(f"{URL}/{document_id}/questions").json()["items"]
    url = f"{URL}/{document_id}/questions/{entry['id']}/feedback"

    down = client.put(url, json={"feedback": "down", "note": "  Wrong clause.  "})
    up = client.put(url, json={"feedback": "up", "note": "ignored"})
    cleared = client.put(url, json={"feedback": None})

    assert (down.json()["feedback"], down.json()["feedback_note"]) == ("down", "Wrong clause.")
    assert (up.json()["feedback"], up.json()["feedback_note"]) == ("up", None)
    assert cleared.json()["feedback"] is None
    assert entry["feedback"] is None  # new answers start unrated
    other = "00000000-0000-0000-0000-000000000000"
    assert (
        client.put(
            f"{URL}/{document_id}/questions/{other}/feedback", json={"feedback": "up"}
        ).json()["error"]["code"]
        == "question_not_found"
    )
    assert client.put(url, json={"feedback": "meh"}).status_code == 422


def test_thumbs_down_answers_are_exported_for_review(
    make_client: MakeClient, tmp_path: Path, database: Engine
) -> None:
    client = make_client(ScriptedChatModel(CITED))
    document_id = _upload(client)
    _ask(client, document_id, "Who fixes the boiler?")
    _ask(client, document_id, "Can I paint?")
    items = client.get(f"{URL}/{document_id}/questions").json()["items"]
    base = f"{URL}/{document_id}/questions"
    client.put(f"{base}/{items[0]['id']}/feedback", json={"feedback": "down", "note": "Wrong."})
    client.put(f"{base}/{items[1]['id']}/feedback", json={"feedback": "up"})

    with Session(database) as session:
        count = export_feedback(session, tmp_path / "out.toml")
    exported = tomllib.loads((tmp_path / "out.toml").read_text())["candidates"]

    assert count == 1
    assert [(c["question"].strip(), c["note"].strip()) for c in exported] == [
        ("Who fixes the boiler?", "Wrong.")
    ]
    assert "The deposit is $1,500." in exported[0]["answer"]


# --- Follow-up questions ------------------------------------------------------------------------

PREVIOUS = [{"question": "How much is the deposit?", "answer": "The deposit is $1,500."}]


def test_a_follow_up_is_rewritten_then_answered_from_the_lease(make_client: MakeClient) -> None:
    model = FollowUpChatModel(CITED, rewrite="When will I get my deposit back?")
    client = make_client(model)
    document_id = _upload(client)

    response = client.post(
        f"{URL}/{document_id}/questions/stream",
        json={"question": "When do I get it back?", "previous": PREVIOUS},
    )
    events = [b.split("\n", 1) for b in response.text.split("\n\n") if b.strip()]
    names = [name.removeprefix("event: ") for name, _ in events]

    assert names[:3] == ["stage", "rewritten", "stage"]
    assert json.loads(events[0][1].removeprefix("data: ")) == {"stage": "understanding"}
    assert json.loads(events[1][1].removeprefix("data: ")) == {
        "question": "When will I get my deposit back?"
    }
    saved = json.loads(events[-1][1].removeprefix("data: "))
    assert saved["question"] == "When do I get it back?"  # what the user typed
    assert saved["answer"]["asked_as"] == "When will I get my deposit back?"
    # The rewrite saw the conversation; the answer was asked the rewritten question, and the
    # earlier answer is not in the answering prompt (it is never evidence).
    rewrite_prompt, answer_prompt = model.prompts
    assert "The deposit is $1,500." in rewrite_prompt
    assert "When do I get it back?" in rewrite_prompt
    assert "When will I get my deposit back?" in answer_prompt
    assert "The deposit is $1,500." not in answer_prompt


def test_a_question_that_stands_alone_is_answered_as_typed(make_client: MakeClient) -> None:
    model = FollowUpChatModel(CITED, rewrite="can I paint the walls")
    client = make_client(model)
    document_id = _upload(client)

    body = client.post(
        f"{URL}/{document_id}/questions",
        json={"question": "Can I paint the walls?", "previous": PREVIOUS},
    ).json()

    assert body["asked_as"] is None
    assert "Can I paint the walls?" in model.prompts[-1]


def test_a_failed_rewrite_falls_back_to_the_question_as_typed(make_client: MakeClient) -> None:
    client = make_client(FollowUpChatModel(CITED, rewrite=None))
    document_id = _upload(client)

    body = client.post(
        f"{URL}/{document_id}/questions",
        json={"question": "And pets?", "previous": PREVIOUS},
    ).json()

    assert body["asked_as"] is None
    assert any("answered on its own" in n for n in body["notices"])


def test_no_rewrite_without_earlier_exchanges_and_at_most_three(make_client: MakeClient) -> None:
    model = FollowUpChatModel(CITED, rewrite="unused")
    client = make_client(model)
    document_id = _upload(client)

    _ask(client, document_id)
    too_many = client.post(
        f"{URL}/{document_id}/questions",
        json={"question": "And?", "previous": PREVIOUS * 4},
    )

    assert len(model.systems) == 1  # only the answer, no rewrite request
    assert too_many.status_code == 422
