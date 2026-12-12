"""Finding finished parts of an answer while the model is still writing it.

The model's reply is JSON matching ``ModelAnswer`` (status first, then statements), streamed a
few characters at a time. ``AnswerCollector`` re-parses the reply as it grows, with pydantic's
partial-JSON mode, and releases:
- the status, once its string is complete (an unfinished string is left out by the parser);
- each statement, once the next one has started. Only then can no more text arrive for it.
  Statements still open when the reply ends are released by ``finish``.

Statements are released whole, never word by word: half a sentence about a lease can mislead.
"""

from pydantic import ValidationError
from pydantic_core import from_json

from leaselens.qa.grounding import ModelStatement


class AnswerCollector:
    def __init__(self) -> None:
        self._text = ""
        self._status: str | None = None
        self._released = 0

    @property
    def text(self) -> str:
        return self._text

    def feed(self, delta: str) -> tuple[str | None, list[ModelStatement]]:
        """Add a piece of the reply. Returns the status if it just became known, and the
        statements that just became complete."""
        self._text += delta
        if self._status is not None and "{" not in delta and "}" not in delta:
            return None, []  # a statement can only become complete when another one starts
        return self._collect(final=False)

    def finish(self) -> list[ModelStatement]:
        """The statements still unreleased once the reply is complete."""
        return self._collect(final=True)[1]

    def _collect(self, *, final: bool) -> tuple[str | None, list[ModelStatement]]:
        try:
            parsed = from_json(self._text, allow_partial=True)
        except ValueError:
            return None, []
        if not isinstance(parsed, dict):
            return None, []
        new_status = None
        status = parsed.get("status")
        if self._status is None and isinstance(status, str) and "statements" in parsed:
            self._status = new_status = status
        items = parsed.get("statements")
        if not isinstance(items, list):
            return new_status, []
        complete = items if final else items[:-1]
        released = []
        for item in complete[self._released :]:
            try:
                released.append(ModelStatement.model_validate(item))
            except ValidationError:
                if not final:
                    break  # wait: the full reply is validated (and reported) at the end
            self._released += 1
        return new_status, released
