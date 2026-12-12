"""Thumbs-down answers from the app, exported for review as candidate evaluation questions.

The export is a starting point for a person, not a dataset: each entry needs a gold clause chosen
by reading the lease before it can join ``qa.toml``. It reads the app's own database (local).
"""

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from leaselens.db.models import Document
from leaselens.db.repositories import QuestionRepository

HEADER = """\
# Answers rated thumbs-down in the app. For each one worth keeping: read the lease, decide the
# gold clause(s), and add the question to evals/datasets/qa.toml (or user_questions.toml).
"""


def _lit(text: str) -> str:
    return "'''\n" + text.replace("'''", "' ' '") + "'''"


def export_feedback(session: Session, path: Path) -> int:
    records = QuestionRepository(session).with_feedback("down")
    parts = [HEADER]
    for record in records:
        document = session.get(Document, record.document_id)
        answer: dict[str, Any] = record.answer
        statements = "\n".join(
            f"- [{s['kind']}] {s['text']} (clauses: "
            f"{', '.join(c['section_number'] or 'preamble' for c in s['citations']) or 'none'})"
            for s in answer.get("statements", [])
        )
        parts.append(
            "[[candidates]]\n"
            f'question_id = "{record.id}"\n'
            f"lease = {_lit(document.filename if document else '(deleted)')}\n"
            f'asked_at = "{record.created_at.isoformat(timespec="seconds")}"\n'
            f"question = {_lit(record.question)}\n"
            f'status = "{answer.get("status", "")}"\n'
            f"answer = {_lit(statements)}\n"
            f"note = {_lit(record.feedback_note or '')}\n"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")
    return len(records)
