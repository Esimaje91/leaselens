"""Streaming answers: finished statements found in a growing reply, stopping, and the SSE plumbing.
No database: the collector and the event stream are tested directly."""

import asyncio
import json
import threading
from collections.abc import Iterator

import pytest

from leaselens.api.sse import event_stream
from leaselens.core.exceptions import LeaseLensError
from leaselens.qa.grounding import ModelAnswer
from leaselens.qa.streaming import AnswerCollector

REPLY = ModelAnswer.model_validate(
    {
        "status": "partially_answered",
        "statements": [
            {
                "text": 'Rent is "due" on the 1st {see 2}.',
                "kind": "lease_says",
                "sentence_ids": ["2.1"],
            },
            {"text": "A late fee of $50 applies.", "kind": "lease_says", "sentence_ids": ["2.2"]},
            {"text": "Ask about a grace period.", "kind": "explanation", "sentence_ids": []},
        ],
    }
).model_dump_json()


@pytest.mark.parametrize("piece", [1, 3, 7, len(REPLY)])
def test_statements_are_released_whole_in_order_and_match_the_full_reply(piece: int) -> None:
    collector = AnswerCollector()
    statuses, released, sizes_when_released = [], [], []
    for start in range(0, len(REPLY), piece):
        status, statements = collector.feed(REPLY[start : start + piece])
        statuses += [status] if status else []
        released += statements
        sizes_when_released += [start] * len(statements)
    released += collector.finish()

    assert statuses == ["partially_answered"]
    assert released == ModelAnswer.model_validate_json(REPLY).statements
    if piece == 1:  # the first two were released before the reply ended
        assert sizes_when_released[0] < sizes_when_released[1] < len(REPLY) - 1


def test_the_status_waits_until_its_string_is_complete() -> None:
    collector = AnswerCollector()

    assert collector.feed('{"status": "part') == (None, [])
    assert collector.feed('ially_answered", "statem') == (None, [])
    assert collector.feed('ents": [') == ("partially_answered", [])


def test_an_open_statement_is_not_released_until_the_next_starts() -> None:
    collector = AnswerCollector()
    collector.feed('{"status": "answered", "statements": [{"text": "Rent is $900.", ')
    assert collector.feed('"kind": "lease_says", "sentence_ids": ["1.1"]}')[1] == []
    assert [s.text for s in collector.feed(", {")[1]] == ["Rent is $900."]


# --- The SSE wrapper ----------------------------------------------------------------------------


def _events(log: list[str]) -> Iterator[int]:
    try:
        yield from range(100)
    finally:
        log.append("closed")


def _collect(stream: object, frames: int) -> list[str]:
    async def run() -> list[str]:
        out = []
        async for item in stream:  # type: ignore[attr-defined]
            out.append(item)
            if len(out) == frames:
                break
        await stream.aclose()  # type: ignore[attr-defined]  # the browser went away
        return out

    return asyncio.run(run())


def test_frames_are_server_sent_events() -> None:
    log: list[str] = []
    stop = threading.Event()

    frames = _collect(event_stream(_events(log), lambda n: ("n", {"n": n}), stop), 2)

    assert frames == ['event: n\ndata: {"n":0}\n\n', 'event: n\ndata: {"n":1}\n\n']


def test_leaving_early_sets_stop_and_closes_the_events() -> None:
    log: list[str] = []
    stop = threading.Event()

    _collect(event_stream(_events(log), lambda n: ("n", n), stop), 1)

    assert stop.is_set()
    assert log == ["closed"]


def test_errors_become_a_final_error_event() -> None:
    class ModelTimeoutError(LeaseLensError):
        code = "llm_unavailable"

    def failing() -> Iterator[int]:
        yield 1
        raise ModelTimeoutError("The local model did not answer in time.")

    frames = _collect(event_stream(failing(), lambda n: ("n", n), threading.Event()), 5)

    assert frames[-1].startswith("event: error\n")
    assert json.loads(frames[-1].split("data: ")[1]) == {
        "code": "llm_unavailable",
        "message": "The local model did not answer in time.",
    }
