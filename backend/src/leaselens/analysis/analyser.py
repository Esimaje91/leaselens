"""Run a whole-lease analysis: key terms, then a review of every clause.

Key terms come from one request that sees the whole lease; measured on the fixture leases it was
both more accurate and about three times faster than one retrieval-backed request per term
(ADR 0008). Leases too long for that (or whose whole-lease reply is unusable) fall back to the
per-term method. Clauses are reviewed for flags in groups, each long clause's parts kept together.

Everything the model returns is validated before it is kept (ADR 0008):
- citations must be real sentence IDs; the cited text is looked up by our code;
- a term marked stated or blank_in_form without a valid citation becomes "unclear";
- figures in a summary must appear in the cited text (or the clause number), else a notice;
- legal conclusions are removed; flags without a valid citation are dropped.

A model failure on one term or one group of clauses is recorded in the result instead of failing the
whole analysis. Only an unreachable model (LLMUnavailableError) aborts it.
"""

import logging
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, create_model

from leaselens.analysis.checks import legal_conclusion, unsupported_figures
from leaselens.analysis.fields import FIELDS, FieldSpec
from leaselens.analysis.prompts import (
    FIELD_SYSTEM_PROMPT,
    FLAGS_SYSTEM_PROMPT,
    WHOLE_LEASE_SYSTEM_PROMPT,
    field_user_prompt,
    flags_user_prompt,
    whole_lease_user_prompt,
)
from leaselens.analysis.schema import (
    AnalysisResult,
    AnalysisUsage,
    CitedSentence,
    FieldStatus,
    FlagCategory,
    KeyTerm,
    ModelField,
    ModelFlags,
    ReviewFlag,
)
from leaselens.db.models import Chunk
from leaselens.llm.base import ChatModel, LLMOutputError, LLMUsage, StructuredResponse, T
from leaselens.qa.sources import ChunkLike, Sentence, Source, build_sources, render_sources
from leaselens.services.search_service import SearchMode, SearchService

logger = logging.getLogger(__name__)

FIELD_TOP_K = 6
FLAG_BATCH_CHARS = 5000
FLAG_BATCH_MAX_CHUNKS = 5
MAX_FLAGS_PER_BATCH = 2
# Longest lease (rendered sentences, in characters) analysed in one request. At ~3.2 characters per
# token this is ~25k tokens, inside the default 32,768-token context with room for the reply.
WHOLE_LEASE_MAX_CHARS = 80_000

# One ModelField per key term, as a single object; the schema of the whole-lease request.
LeaseTerms: type[BaseModel] = create_model(  # type: ignore[call-overload]
    "LeaseTerms",
    **{
        spec.key: (ModelField, Field(description=f"{spec.label}: {spec.guidance}"))
        for spec in FIELDS
    },
)


@dataclass
class _Tally:
    calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    notices: list[str] = field(default_factory=list)

    def add(self, usage: LLMUsage) -> None:
        self.calls += 1
        self.prompt_tokens += usage.prompt_tokens
        self.output_tokens += usage.output_tokens

    def notice(self, text: str) -> None:
        if text not in self.notices:
            self.notices.append(text)


class LeaseAnalyser:
    def __init__(self, search: SearchService, chat_model: ChatModel) -> None:
        self._search = search
        self._chat_model = chat_model

    def analyse(
        self, document_id: uuid.UUID, chunks: Sequence[Chunk], page_texts: Mapping[int, str]
    ) -> AnalysisResult:
        """Raises LLMUnavailableError if the model can't be reached (nothing partial is kept)."""
        started = time.perf_counter()
        tally = _Tally()
        key_terms = self._whole_lease_terms(chunks, page_texts, tally)
        if key_terms is None:
            key_terms = [self._key_term(document_id, spec, page_texts, tally) for spec in FIELDS]
        flags = [
            flag
            for batch in _batches(chunks)
            for flag in self._review(build_sources(batch, page_texts), tally)
        ]
        return AnalysisResult(
            key_terms=key_terms,
            flags=flags,
            notices=tally.notices,
            usage=AnalysisUsage(
                llm_calls=tally.calls,
                prompt_tokens=tally.prompt_tokens,
                output_tokens=tally.output_tokens,
                seconds=round(time.perf_counter() - started, 1),
            ),
        )

    # --- Key terms ---------------------------------------------------------------------------

    def _whole_lease_terms(
        self, chunks: Sequence[Chunk], page_texts: Mapping[int, str], tally: _Tally
    ) -> list[KeyTerm] | None:
        """All key terms from one request over the whole lease, or None to use the per-term
        method (lease too long, or the reply unusable)."""
        if not chunks:
            return None
        sources = build_sources(chunks, page_texts)
        if len(render_sources(sources)) > WHOLE_LEASE_MAX_CHARS:
            tally.notice("This lease is long, so each key term was looked up separately.")
            return None
        try:
            response = self._ask(
                WHOLE_LEASE_SYSTEM_PROMPT,
                whole_lease_user_prompt(FIELDS, sources),
                LeaseTerms,
                tally,
            )
        except LLMOutputError as exc:
            logger.warning("Whole-lease key terms failed (%s); falling back to per-term", exc.code)
            tally.notice(
                "Key terms were looked up one at a time (the whole-lease reply was unusable)."
            )
            return None
        return [
            validate_key_term(spec, getattr(response.value, spec.key), sources) for spec in FIELDS
        ]

    def _key_term(
        self,
        document_id: uuid.UUID,
        spec: FieldSpec,
        page_texts: Mapping[int, str],
        tally: _Tally,
    ) -> KeyTerm:
        retrieval = self._search.search(
            document_id, spec.query, top_k=FIELD_TOP_K, mode=SearchMode.HYBRID
        )
        for notice in retrieval.notices:
            tally.notice(notice)
        if not retrieval.hits:
            return KeyTerm(
                key=spec.key,
                label=spec.label,
                status=FieldStatus.NOT_IN_LEASE,
                summary="No lease text matched this term.",
                citations=[],
                notices=[],
            )
        sources = build_sources([hit.chunk for hit in retrieval.hits], page_texts)
        try:
            response = self._ask(
                FIELD_SYSTEM_PROMPT, field_user_prompt(spec, sources), ModelField, tally
            )
        except LLMOutputError as exc:
            logger.warning("Key term %s of document id=%s failed: %s", spec.key, document_id, exc)
            return KeyTerm(
                key=spec.key,
                label=spec.label,
                status=FieldStatus.UNCLEAR,
                summary="",
                citations=[],
                notices=[f"This term could not be analysed: {exc.message}"],
            )
        return validate_key_term(spec, response.value, sources)

    # --- Review flags ------------------------------------------------------------------------

    def _review(self, sources: list[Source], tally: _Tally) -> list[ReviewFlag]:
        try:
            response = self._ask(FLAGS_SYSTEM_PROMPT, flags_user_prompt(sources), ModelFlags, tally)
        except LLMOutputError as exc:
            sections = ", ".join(s.chunk.section_number or "preamble" for s in sources)
            tally.notice(f"Clauses {sections} could not be reviewed: {exc.message}")
            return []
        flags, dropped = validate_flags(response.value, sources)
        flags = flags[:MAX_FLAGS_PER_BATCH]  # the prompt asks for at most this many
        if dropped:
            tally.notice(
                f"{dropped} flag(s) were removed because they cited no lease text or stated a "
                "legal conclusion."
            )
        return flags

    def _ask(self, system: str, user: str, schema: type[T], tally: _Tally) -> StructuredResponse[T]:
        response = self._chat_model.complete_json(system=system, user=user, schema=schema)
        tally.add(response.usage)
        return response


# --- Validation (pure functions, unit-tested) ----------------------------------------------------


def validate_key_term(spec: FieldSpec, answer: ModelField, sources: Sequence[Source]) -> KeyTerm:
    citations, invalid = _resolve(answer.sentence_ids, sources)
    status = FieldStatus(answer.status)
    summary = answer.summary.strip()
    notices = []
    if invalid:
        notices.append(f"{invalid} cited sentence ID(s) did not exist and were removed.")
    if status in (FieldStatus.STATED, FieldStatus.BLANK_IN_FORM) and not citations:
        notices.append(f"Marked '{status}' without a valid citation, so shown as unclear.")
        status = FieldStatus.UNCLEAR
    if phrase := legal_conclusion(summary):
        notices.append(
            f"The summary was removed because it stated a legal conclusion ({phrase!r})."
        )
        summary = ""
    cited_texts = [s.text for s, _ in citations] + [
        chunk.section_number or "" for _, chunk in citations
    ]
    if figures := unsupported_figures(summary, cited_texts):
        notices.append(
            "The summary contains figures not found in the cited lease text: "
            f"{', '.join(figures)}. Check them against the lease."
        )
    return KeyTerm(
        key=spec.key,
        label=spec.label,
        status=status,
        summary=summary,
        citations=[_cite(s, chunk) for s, chunk in citations],
        notices=notices,
    )


def validate_flags(answer: ModelFlags, sources: Sequence[Source]) -> tuple[list[ReviewFlag], int]:
    """The valid flags, and how many were dropped."""
    flags, dropped = [], 0
    for flag in answer.flags:
        citations, _ = _resolve(flag.sentence_ids, sources)
        text = f"{flag.reason} {flag.question_to_ask}"
        if not citations or legal_conclusion(text):
            dropped += 1
            continue
        flags.append(
            ReviewFlag(
                category=FlagCategory(flag.category),
                reason=flag.reason.strip(),
                question_to_ask=flag.question_to_ask.strip(),
                citations=[_cite(s, chunk) for s, chunk in citations],
            )
        )
    return flags, dropped


def _resolve(
    ids: Sequence[str], sources: Sequence[Source]
) -> tuple[list[tuple[Sentence, ChunkLike]], int]:
    by_id = {s.id: (s, source.chunk) for source in sources for s in source.sentences}
    wanted = list(dict.fromkeys(i.strip().strip("[]") for i in ids))
    found = [by_id[i] for i in wanted if i in by_id]
    return found, len(wanted) - len(found)


def _cite(sentence: Sentence, chunk: ChunkLike) -> CitedSentence:
    return CitedSentence(
        sentence_id=sentence.id,
        text=sentence.text,
        chunk_index=chunk.chunk_index,
        section_number=chunk.section_number,
        section_title=chunk.section_title,
        page_start=sentence.start.page,
        start_offset=sentence.start.offset,
        page_end=sentence.end.page,
        end_offset=sentence.end.offset,
    )


def _clauses(chunks: Sequence[ChunkLike]) -> list[list[ChunkLike]]:
    """Consecutive chunks grouped by clause: all parts of a split clause together."""
    groups: list[list[ChunkLike]] = []
    for chunk in chunks:
        continues = (
            groups and chunk.part > 1 and groups[-1][-1].section_number == chunk.section_number
        )
        if continues:
            groups[-1].append(chunk)
        else:
            groups.append([chunk])
    return groups


def _batches(chunks: Sequence[ChunkLike]) -> list[list[ChunkLike]]:
    """Whole clauses, in order, packed into batches of up to FLAG_BATCH_CHARS characters and
    FLAG_BATCH_MAX_CHUNKS chunks. A clause is never split across batches, so the model always sees
    all its parts; a clause longer than the limits gets a batch of its own."""
    batches: list[list[ChunkLike]] = []
    current: list[ChunkLike] = []
    size = 0
    for clause in _clauses(chunks):
        clause_size = sum(len(c.text) for c in clause)
        too_big = size + clause_size > FLAG_BATCH_CHARS
        too_many = len(current) + len(clause) > FLAG_BATCH_MAX_CHUNKS
        if current and (too_big or too_many):
            batches.append(current)
            current, size = [], 0
        current.extend(clause)
        size += clause_size
    if current:
        batches.append(current)
    return batches
