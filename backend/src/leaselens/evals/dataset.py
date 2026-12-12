"""Loading and checking evaluation datasets (TOML files in ``backend/evals/datasets``)."""

import hashlib
import tomllib
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PREAMBLE = "preamble"  # gold label for text before clause 1


class LeaseRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: Path
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    lease: str
    question: str = Field(min_length=1)
    type: Literal["answerable", "partially", "absent"]
    style: Literal["lease_vocabulary", "paraphrase"]
    gold: list[str]
    split: Literal["dev", "test"]
    author: Literal["assistant", "user"]
    notes: str = ""

    @property
    def answerable(self) -> bool:
        return self.type != "absent"


class Dataset(BaseModel):
    versions: list[str]
    leases: dict[str, LeaseRef]
    questions: list[Question]

    @property
    def version(self) -> str:
        return "+".join(self.versions)

    def select(self, split: str) -> list[Question]:
        return [q for q in self.questions if split == "all" or q.split == split]


def load_dataset(paths: list[Path], base_dir: Path) -> Dataset:
    """Merge dataset files. Leases may be defined in any file; lease paths are relative to
    ``base_dir`` (``backend/``)."""
    versions: list[str] = []
    leases: dict[str, LeaseRef] = {}
    questions: list[Question] = []
    for path in paths:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        versions.append(str(raw.get("version", path.stem)))
        for key, value in raw.get("leases", {}).items():
            leases[key] = LeaseRef.model_validate(value)
        questions.extend(Question.model_validate(q) for q in raw.get("questions", []))
    for lease in leases.values():
        lease.file = base_dir / lease.file
    return Dataset(versions=versions, leases=leases, questions=questions)


def check_dataset(
    dataset: Dataset, clauses_by_lease: dict[str, set[str]] | None = None
) -> list[str]:
    """Problems that make results meaningless. ``clauses_by_lease`` (the clause labels the chunker
    finds in each lease) lets gold labels be checked against the actual documents."""
    problems: list[str] = []
    duplicates = [i for i, n in Counter(q.id for q in dataset.questions).items() if n > 1]
    problems += [f"duplicate id {i}" for i in duplicates]
    for key, lease in dataset.leases.items():
        if not lease.file.exists():
            problems.append(f"lease {key}: {lease.file} does not exist")
        elif hashlib.sha256(lease.file.read_bytes()).hexdigest() != lease.sha256:
            problems.append(f"lease {key}: file does not match its sha256 (the PDF changed)")
    for q in dataset.questions:
        if q.lease not in dataset.leases:
            problems.append(f"{q.id}: unknown lease {q.lease!r}")
        if q.answerable and not q.gold:
            problems.append(f"{q.id}: {q.type} question needs gold clauses")
        if not q.answerable and q.gold:
            problems.append(f"{q.id}: absent question must have no gold clauses")
        if clauses_by_lease and q.lease in clauses_by_lease:
            missing = set(q.gold) - clauses_by_lease[q.lease]
            if missing:
                problems.append(f"{q.id}: gold clause(s) {sorted(missing)} not found in the lease")
    return problems


# --- Follow-up dataset ------------------------------------------------------------------------


class FollowUpCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    lease: str
    first: str = Field(min_length=1)
    followup: str = Field(min_length=1)
    intended: str
    type: Literal["answerable", "partially", "absent"]
    gold: list[str]
    split: Literal["dev", "test"]
    author: Literal["assistant", "user"]


def load_followups(path: Path, base: Dataset) -> tuple[Dataset, dict[str, str]]:
    """The follow-up cases as a Dataset of their follow-up questions (leases from ``base``), and
    each case's first question by id. Scored with the ordinary Q&A rules."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    cases = [FollowUpCase.model_validate(c) for c in raw.get("cases", [])]
    questions = [
        Question(
            id=c.id,
            lease=c.lease,
            question=c.followup,
            type=c.type,
            style="paraphrase",
            gold=c.gold,
            split=c.split,
            author=c.author,
            notes=f"intended: {c.intended}",
        )
        for c in cases
    ]
    dataset = Dataset(
        versions=[str(raw.get("version", path.stem))], leases=base.leases, questions=questions
    )
    return dataset, {c.id: c.first for c in cases}


def unrelated_context(dataset: Dataset, split: str) -> dict[str, str]:
    """For each question, an earlier question about a different clause of the same lease (the
    first such in dataset order), to check that context does not change standalone questions."""
    chosen: dict[str, str] = {}
    for q in dataset.select(split):
        for other in dataset.questions:
            if (
                other.lease == q.lease
                and other.id != q.id
                and other.split == q.split
                and other.type == "answerable"
                and not set(other.gold) & set(q.gold)
            ):
                chosen[q.id] = other.question
                break
    return chosen


# --- Lease-analysis dataset --------------------------------------------------------------------


class TermExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease: str
    key: str
    statuses: list[Literal["stated", "blank_in_form", "not_in_lease", "unclear"]] = Field(
        min_length=1
    )
    clauses: list[str]
    values: list[str] = Field(default_factory=list)
    split: Literal["dev", "test"]


class MustFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease: str
    clause: str
    why: str


class AnalysisDataset(BaseModel):
    version: str
    leases: dict[str, LeaseRef]
    terms: list[TermExpectation]
    must_flag: list[MustFlag] = Field(default_factory=list)

    def select(self, split: str) -> list[TermExpectation]:
        return [t for t in self.terms if split == "all" or t.split == split]


def load_analysis_dataset(path: Path, lease_sources: list[Path], base_dir: Path) -> AnalysisDataset:
    """``lease_sources``: other dataset files whose [leases] this one may reference."""
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    leases = load_dataset([*lease_sources, path], base_dir).leases
    return AnalysisDataset(
        version=str(raw["version"]),
        leases=leases,
        terms=[TermExpectation.model_validate(t) for t in raw.get("terms", [])],
        must_flag=[MustFlag.model_validate(m) for m in raw.get("must_flag", [])],
    )
