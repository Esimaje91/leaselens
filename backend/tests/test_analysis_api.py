"""Lease analysis over HTTP with a fake model: job lifecycle, validation, and failures.

Starlette's TestClient runs background tasks before the request returns, so a POST that starts an
analysis has finished it by the time the test continues; the POST's own response says "running".
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from fakes import AnalysisChatModel, FailingChatModel
from leaselens.analysis.prompts import ANALYSIS_PROMPT_VERSION
from leaselens.analysis.schema import AnalysisProgress
from leaselens.core.config import Settings
from leaselens.db.models import LeaseAnalysis
from leaselens.llm.base import ChatModel
from leaselens.main import create_app
from leaselens.retrieval.embeddings import HashingEmbedder
from leaselens.services.analysis_service import AnalysisRunner
from pdf_factory import SAMPLE_LEASE_PAGES, make_pdf

URL = "/api/v1/documents"
MakeClient = Callable[[ChatModel | None], TestClient]


@pytest.fixture
def make_client(database: Engine, test_settings: Settings) -> Iterator[MakeClient]:
    clients: list[TestClient] = []

    def make(chat_model: ChatModel | None) -> TestClient:
        client = TestClient(create_app(test_settings))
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


def test_analysis_runs_in_the_background_and_is_saved(make_client: MakeClient) -> None:
    model = AnalysisChatModel()
    client = make_client(model)
    document_id = _upload(client)

    started = client.post(f"{URL}/{document_id}/analysis")
    finished = client.get(f"{URL}/{document_id}/analysis")

    assert started.status_code == 202
    assert started.json()["status"] == "running"
    body = finished.json()
    assert body["status"] == "complete"
    assert (body["model"], body["prompt_version"]) == ("test/analysis", ANALYSIS_PROMPT_VERSION)
    assert body["error"] is None
    assert "not legal advice" in body["disclaimer"]
    result = body["result"]
    assert len(result["key_terms"]) == 13
    rent = next(t for t in result["key_terms"] if t["key"] == "rent")
    assert rent["status"] == "stated"
    assert rent["citations"][0]["text"]  # the lease's own sentence
    # One whole-lease request for the key terms, one for the clause review (4 small chunks).
    assert result["usage"]["llm_calls"] == 2 == len(model.prompts)
    assert model.prompts[0].startswith("Terms to extract:")
    # The misquoting flag was dropped, with a notice; the kept one quotes the lease verbatim.
    [flag] = result["flags"]
    assert (flag["topic"], flag["quote"]) == ("Monthly rent payment", "Tenant shall pay")
    assert flag["citations"][0]["text"] == "Tenant shall pay $1,500 per month."
    assert any("failed a check" in n for n in result["notices"])


def test_a_saved_analysis_is_returned_unless_refreshed(make_client: MakeClient) -> None:
    model = AnalysisChatModel()
    client = make_client(model)
    document_id = _upload(client)
    client.post(f"{URL}/{document_id}/analysis")

    again = client.post(f"{URL}/{document_id}/analysis")
    calls_after_reuse = len(model.prompts)
    refreshed = client.post(f"{URL}/{document_id}/analysis", params={"refresh": True})

    assert again.status_code == 200
    assert again.json()["status"] == "complete"
    assert calls_after_reuse == 2  # nothing re-run
    assert refreshed.status_code == 202
    assert len(model.prompts) == 4


def test_model_unavailable_during_the_run_fails_the_analysis(make_client: MakeClient) -> None:
    client = make_client(FailingChatModel({}))
    document_id = _upload(client)

    client.post(f"{URL}/{document_id}/analysis")
    body = client.get(f"{URL}/{document_id}/analysis").json()

    assert body["status"] == "failed"
    assert "Start the Ollama app" in body["error"]
    assert body["result"] is None


def test_an_interrupted_run_is_reported_as_failed_and_can_be_restarted(
    make_client: MakeClient, database: Engine
) -> None:
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)
    with database.begin() as connection:  # a 'running' row left behind by a stopped server
        connection.execute(
            text(
                "INSERT INTO lease_analyses (id, document_id, status, model, prompt_version, "
                "started_at) VALUES (:id, :doc, 'running', 'm', 'analysis-v1', :now)"
            ),
            {"id": uuid.uuid4(), "doc": document_id, "now": datetime.now(UTC)},
        )

    body = client.get(f"{URL}/{document_id}/analysis").json()
    restarted = client.post(f"{URL}/{document_id}/analysis")

    assert (body["status"], body["error"]) == (
        "failed",
        "The analysis was interrupted (the server stopped). Start it again.",
    )
    assert restarted.status_code == 202
    assert client.get(f"{URL}/{document_id}/analysis").json()["status"] == "complete"


def test_an_analysis_from_older_prompts_is_not_served_and_is_re_run(
    make_client: MakeClient, database: Engine
) -> None:
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)
    with database.begin() as connection:  # an old-format result, as stored before analysis-v3
        connection.execute(
            text(
                "INSERT INTO lease_analyses (id, document_id, status, model, prompt_version, "
                "started_at, completed_at, result) VALUES (:id, :doc, 'complete', 'm', "
                "'analysis-v2', :now, :now, :result)"
            ),
            {
                "id": uuid.uuid4(),
                "doc": document_id,
                "now": datetime.now(UTC),
                "result": '{"flags": [{"reason": "old format"}]}',
            },
        )

    before = client.get(f"{URL}/{document_id}/analysis")
    started = client.post(f"{URL}/{document_id}/analysis")

    assert before.status_code == 404
    assert started.status_code == 202
    after = client.get(f"{URL}/{document_id}/analysis").json()
    assert (after["status"], after["prompt_version"]) == ("complete", ANALYSIS_PROMPT_VERSION)


def test_errors(make_client: MakeClient, database: Engine) -> None:
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)
    unknown = "00000000-0000-0000-0000-000000000000"

    assert client.post(f"{URL}/{unknown}/analysis").status_code == 404
    not_analysed = client.get(f"{URL}/{document_id}/analysis")
    assert not_analysed.status_code == 404
    assert not_analysed.json()["error"]["code"] == "analysis_not_found"

    off = make_client(None)
    response = off.post(f"{URL}/{document_id}/analysis")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_unavailable"


def test_deleting_the_document_deletes_its_analysis(
    make_client: MakeClient, database: Engine
) -> None:
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)
    client.post(f"{URL}/{document_id}/analysis")

    client.delete(f"{URL}/{document_id}")

    with database.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM lease_analyses")) == 0


def test_long_leases_fall_back_to_one_request_per_term(
    make_client: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("leaselens.analysis.analyser.WHOLE_LEASE_MAX_CHARS", 10)
    model = AnalysisChatModel()
    client = make_client(model)
    document_id = _upload(client)

    client.post(f"{URL}/{document_id}/analysis")
    result = client.get(f"{URL}/{document_id}/analysis").json()["result"]

    assert result["usage"]["llm_calls"] == 14  # 13 terms + 1 clause review
    assert "each key term was looked up separately" in " ".join(result["notices"])
    assert {t["status"] for t in result["key_terms"]} == {"stated"}


def test_progress_is_recorded_while_running_and_cleared_at_the_end(
    make_client: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[tuple[str, int, int]] = []
    record = AnalysisRunner._record_progress

    def spy(self: AnalysisRunner, analysis_id: uuid.UUID, step: AnalysisProgress) -> None:
        steps.append((step.stage, step.done, step.total))
        record(self, analysis_id, step)

    monkeypatch.setattr(AnalysisRunner, "_record_progress", spy)
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)

    client.post(f"{URL}/{document_id}/analysis")
    body = client.get(f"{URL}/{document_id}/analysis").json()

    assert steps == [("key_terms", 0, 1), ("clauses", 0, 1)]
    assert body["status"] == "complete"
    assert body["progress"] is None


def test_key_terms_are_saved_before_the_clauses_are_checked(
    make_client: MakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[int, bool]] = []
    record = AnalysisRunner._record_key_terms

    def spy(self: AnalysisRunner, analysis_id: uuid.UUID, terms: Any, whole: bool) -> None:
        record(self, analysis_id, terms, whole)
        with self._session_factory() as session:  # what a reader would see now
            row = session.get(LeaseAnalysis, analysis_id)
            assert row is not None
            assert row.status == "running"
            assert row.result is not None
            seen.append((len(row.result["key_terms"]), row.result["read_whole_lease"]))

    monkeypatch.setattr(AnalysisRunner, "_record_key_terms", spy)
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)

    client.post(f"{URL}/{document_id}/analysis")

    assert seen == [(13, True)]
    assert client.get(f"{URL}/{document_id}/analysis").json()["result"]["read_whole_lease"]


def test_a_running_analysis_can_be_stopped(make_client: MakeClient) -> None:
    class StoppedMidway(AnalysisChatModel):
        """The user presses Stop while the key terms are being read."""

        def complete_json(self, *, system: str, user: str, schema: Any) -> Any:
            runner = app.state.analysis_runner
            for analysis_id in list(runner._active):
                runner.stop(analysis_id)
            return super().complete_json(system=system, user=user, schema=schema)

    model = StoppedMidway()
    client = make_client(model)
    app: Any = client.app
    document_id = _upload(client)

    client.post(f"{URL}/{document_id}/analysis")

    assert len(model.prompts) == 1  # the clauses were never checked
    assert client.get(f"{URL}/{document_id}/analysis").status_code == 404


def test_stop_removes_a_saved_analysis(make_client: MakeClient) -> None:
    client = make_client(AnalysisChatModel())
    document_id = _upload(client)
    client.post(f"{URL}/{document_id}/analysis")

    removed = client.delete(f"{URL}/{document_id}/analysis")

    assert removed.status_code == 204
    assert client.get(f"{URL}/{document_id}/analysis").status_code == 404
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.delete(f"{URL}/{missing}/analysis").status_code == 404
