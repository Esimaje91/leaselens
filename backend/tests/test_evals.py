"""Unit tests for the evaluation harness (metrics, statistics, datasets, cache, comparison)."""

import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from leaselens.evals import metrics
from leaselens.evals.cache import CachingChatModel
from leaselens.evals.dataset import (
    PREAMBLE,
    Dataset,
    Question,
    check_dataset,
    load_dataset,
    load_followups,
    unrelated_context,
)
from leaselens.evals.report import compare
from leaselens.evals.runner import qa_scores
from leaselens.evals.stats import bootstrap, paired_diff
from leaselens.ingestion.chunking import chunk_document
from leaselens.ingestion.validation import UploadLimits
from leaselens.llm.base import LLMUsage, StructuredResponse, T
from leaselens.services.document_service import extract_pdf_document

BACKEND_DIR = Path(__file__).resolve().parents[1]

# --- Metrics -------------------------------------------------------------------------------------


def test_ranking_metrics() -> None:
    ranked = ["3", "7", "1", "9"]
    gold = {"7", "9"}

    assert metrics.hit_at(ranked, gold, 1) == 0.0
    assert metrics.hit_at(ranked, gold, 2) == 1.0
    assert metrics.recall_at(ranked, gold, 2) == 0.5
    assert metrics.recall_at(ranked, gold, 4) == 1.0
    assert metrics.reciprocal_rank(ranked, gold) == 0.5
    assert metrics.reciprocal_rank(ranked, {"x"}) == 0.0
    expected = (1 / math.log2(3) + 1 / math.log2(5)) / (1 + 1 / math.log2(3))
    assert metrics.ndcg_at(ranked, gold, 5) == pytest.approx(expected)
    assert metrics.dedupe(["7", "7", "3", "7"]) == ["7", "3"]


# --- Statistics ----------------------------------------------------------------------------------


def test_bootstrap_interval_contains_the_mean_and_is_reproducible() -> None:
    values = [1.0] * 30 + [0.0] * 10

    first, second = bootstrap(values), bootstrap(values)

    assert first == second  # seeded
    assert first.value == 0.75
    assert first.low < 0.75 < first.high
    assert first.low > 0.55
    assert first.high < 0.9
    assert bootstrap([]).n == 0


def test_paired_diff_reports_direction_and_flips() -> None:
    a = {"q1": 1.0, "q2": 0.0, "q3": 1.0, "q4": 0.0}
    b = {"q1": 1.0, "q2": 1.0, "q3": 0.0, "q4": 1.0, "q5": 1.0}  # q5 not in A: ignored

    result = paired_diff(a, b)

    assert result.diff.value == pytest.approx(0.25)
    assert result.diff.n == 4
    assert result.b_only == ["q2", "q4"]
    assert result.a_only == ["q3"]


# --- Datasets ------------------------------------------------------------------------------------


def _write(tmp_path: Path, body: str) -> Path:
    pdf = tmp_path / "lease.pdf"
    pdf.write_bytes(b"%PDF-1.4 test")
    path = tmp_path / "d.toml"
    path.write_text(body)
    return path


def test_dataset_checks_catch_label_mistakes(tmp_path: Path) -> None:
    import hashlib

    sha = hashlib.sha256(b"%PDF-1.4 test").hexdigest()
    path = _write(
        tmp_path,
        f"""
version = "t1"
[leases.x]
file = "lease.pdf"
sha256 = "{sha}"

[[questions]]
id = "a"
lease = "x"
question = "Q?"
type = "answerable"
style = "paraphrase"
gold = []
split = "dev"
author = "assistant"

[[questions]]
id = "a"
lease = "x"
question = "Q2?"
type = "absent"
style = "paraphrase"
gold = ["3"]
split = "test"
author = "user"

[[questions]]
id = "c"
lease = "nope"
question = "Q3?"
type = "answerable"
style = "paraphrase"
gold = ["99"]
split = "dev"
author = "user"
""",
    )

    dataset = load_dataset([path], tmp_path)
    problems = check_dataset(dataset, {"x": {"1", "3"}})

    assert dataset.version == "t1"
    assert [q.id for q in dataset.select("test")] == ["a"]
    assert problems == [
        "duplicate id a",
        "a: answerable question needs gold clauses",
        "a: absent question must have no gold clauses",
        "c: unknown lease 'nope'",
    ]


def test_changed_lease_file_is_detected(tmp_path: Path) -> None:
    path = _write(
        tmp_path, f'version = "t"\n[leases.x]\nfile = "lease.pdf"\nsha256 = "{"0" * 64}"\n'
    )

    assert check_dataset(load_dataset([path], tmp_path)) == [
        "lease x: file does not match its sha256 (the PDF changed)"
    ]


def test_committed_dataset_is_valid() -> None:
    """Guards the dataset itself: unique ids, files intact, and every gold clause exists in its
    lease as the chunker reads it."""
    datasets = BACKEND_DIR / "evals" / "datasets"
    dataset = load_dataset(sorted(datasets.glob("*.toml")), BACKEND_DIR)
    clauses = {}
    for key, lease in dataset.leases.items():
        document = extract_pdf_document(
            lease.file.read_bytes(),
            filename=lease.file.name,
            limits=UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500),
        )
        clauses[key] = {c.section_number or PREAMBLE for c in chunk_document(document.pages).chunks}

    assert check_dataset(dataset, clauses) == []
    assert len(dataset.questions) >= 100
    followups, first = load_followups(datasets / "followups.toml", dataset)
    assert check_dataset(followups, clauses) == []
    assert set(first) == {q.id for q in followups.questions}
    assert {q.split for q in followups.questions} == {"dev", "test"}


def test_unrelated_context_picks_a_question_about_other_clauses() -> None:
    def question(id_: str, gold: list[str], type_: str = "answerable") -> dict[str, Any]:
        return {
            "id": id_, "lease": "l", "question": f"Q {id_}?", "type": type_,
            "style": "paraphrase", "gold": gold, "split": "dev", "author": "assistant",
        }  # fmt: skip

    dataset = Dataset(
        versions=["v"],
        leases={},
        questions=[
            Question.model_validate(q)
            for q in [question("a", ["2"]), question("b", ["2", "3"]), question("c", ["5"])]
        ],
    )

    assert unrelated_context(dataset, "dev") == {"a": "Q c?", "b": "Q c?", "c": "Q a?"}


# --- Cache ---------------------------------------------------------------------------------------


class Reply(BaseModel):
    answer: str


class CountingModel:
    def __init__(self) -> None:
        self.calls = 0

    @property
    def model_id(self) -> str:
        return "test/counting"

    def check(self) -> str | None:
        return None

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        self.calls += 1
        return StructuredResponse(
            value=schema.model_validate({"answer": f"{user}-{self.calls}"}),
            model=self.model_id,
            usage=LLMUsage(prompt_tokens=5, output_tokens=2, duration_ms=9),
        )


def test_cache_returns_stored_replies_and_keys_on_options(tmp_path: Path) -> None:
    inner = CountingModel()
    cached = CachingChatModel(inner, tmp_path, options={"think": False})

    first = cached.complete_json(system="s", user="u", schema=Reply)
    second = cached.complete_json(system="s", user="u", schema=Reply)
    other = CachingChatModel(inner, tmp_path, options={"think": True})
    third = other.complete_json(system="s", user="u", schema=Reply)

    assert first.value == second.value == Reply(answer="u-1")
    assert second.usage == LLMUsage(prompt_tokens=5, output_tokens=2, duration_ms=9)
    assert (cached.hits, cached.misses, cached.last_was_cached) == (1, 1, True)
    assert third.value == Reply(answer="u-2")  # different options: not a cache hit
    assert inner.calls == 2


# --- Q&A scoring and comparison ------------------------------------------------------------------


def _record(qid: str, qtype: str, status: str, cited: list[str], gold: list[str]) -> dict[str, Any]:
    return {
        "id": qid,
        "type": qtype,
        "status": status,
        "cited": cited,
        "gold": gold,
        "retrieved": cited,
        "style": "paraphrase",
    }


def test_qa_scores() -> None:
    assert qa_scores(_record("a", "answerable", "answered", ["7", "8"], ["8"])) == {
        "cited_gold": 1.0,
        "false_abstention": 0.0,
        "retrieved_gold": 1.0,
    }
    assert qa_scores(_record("b", "partially", "not_in_lease", [], ["8"]))["false_abstention"] == 1
    # Partially-covered questions: citing the right clause while saying "not fully covered" counts.
    partial = qa_scores(_record("d", "partially", "not_in_lease", ["8"], ["8"]))
    assert (partial["cited_gold"], partial["false_abstention"]) == (1.0, 0.0)
    # Answerable questions stay strict: abstaining is a miss even with a gold citation.
    strict = qa_scores(_record("e", "answerable", "not_in_lease", ["8"], ["8"]))
    assert (strict["cited_gold"], strict["false_abstention"]) == (0.0, 1.0)
    assert qa_scores(_record("c", "absent", "not_in_lease", [], [])) == {"abstained_correctly": 1.0}


def test_compare_lists_flipped_questions() -> None:
    def run(statuses: dict[str, str]) -> dict[str, Any]:
        records = [_record(q, "answerable", s, ["8"], ["8"]) for q, s in statuses.items()]
        meta = {"suite": "qa", "config": {}, "git_commit": "abc", "dataset_version": "v"}
        return {"meta": meta, "records": records}

    report = compare(
        run({"q1": "answered", "q2": "not_in_lease"}),
        run({"q1": "not_in_lease", "q2": "answered"}),
        mode_a=None,
        mode_b=None,
    )

    assert "cited_gold" in report
    assert "worse in B: q1" in report
    assert "better in B: q2" in report


# --- Faithfulness labelling and agreement --------------------------------------------------------


def test_cohen_kappa() -> None:
    from leaselens.evals.stats import cohen_kappa

    assert cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0  # chance level
    # 3 of 4 agree; both raters use a 50/50 split, so chance agreement is 0.5: (0.75-0.5)/0.5
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "a", "b", "a"]) == pytest.approx(0.5)
    with pytest.raises(ValueError, match="equally long"):
        cohen_kappa(["a"], [])


def _qa_run(n: int) -> dict[str, Any]:
    records = [
        {
            "id": f"q{i}",
            "lease": "hud" if i % 3 else "ftc",
            "question": f"Question {i}?",
            "statements": [
                {
                    "text": f"Claim {i}.",
                    "kind": "lease_says",
                    "citations": [{"id": "1.1", "clause": "7", "text": "It's ''' quoted."}],
                },
                {"text": "Ask.", "kind": "explanation", "citations": []},
            ],
        }
        for i in range(n)
    ]
    return {"meta": {"suite": "qa"}, "records": records}


def test_label_file_round_trip(tmp_path: Path) -> None:
    from leaselens.evals.labels import read_labels, sample_items, write_label_file

    items = sample_items([_qa_run(30)], None, statements=12, flags=0)
    path = tmp_path / "labels.toml"
    write_label_file(items, path, ["run.json"])

    assert len(items) == 12
    assert {i["set"] for i in items} == {"calibration", "heldout"}
    assert sum(i["set"] == "calibration" for i in items) == 8
    assert {i["lease"] for i in items} == {"hud", "ftc"}  # stratified
    assert sample_items([_qa_run(30)], None, statements=12, flags=0) == items  # seeded

    with pytest.raises(ValueError, match="Missing or invalid labels"):
        read_labels(path)  # nothing labelled yet
    path.write_text(path.read_text().replace('label = ""', 'label = "supported"'))
    labelled = read_labels(path)
    assert labelled[0]["claim"].startswith("Claim")
    assert "''' quoted" in labelled[0]["cited"]  # awkward quotes survive the TOML round trip


def test_committed_analysis_dataset_is_valid() -> None:
    from leaselens.evals.dataset import load_analysis_dataset

    datasets = BACKEND_DIR / "evals" / "datasets"
    dataset = load_analysis_dataset(
        datasets / "analysis.toml",
        [datasets / "qa.toml", datasets / "user_questions.toml"],
        BACKEND_DIR,
    )
    used = {t.lease for t in dataset.terms} | {m.lease for m in dataset.must_flag}
    leases = {key: dataset.leases[key] for key in used}
    clauses = {}
    for key, lease in leases.items():
        import hashlib

        assert hashlib.sha256(lease.file.read_bytes()).hexdigest() == lease.sha256, key
        document = extract_pdf_document(
            lease.file.read_bytes(),
            filename=lease.file.name,
            limits=UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=500),
        )
        clauses[key] = {c.section_number or PREAMBLE for c in chunk_document(document.pages).chunks}
    for term in dataset.terms:
        assert set(term.clauses) <= clauses[term.lease], f"{term.lease}:{term.key}"
        assert term.values == [] or term.statuses == ["stated"], f"{term.lease}:{term.key}"
    for must in dataset.must_flag:
        assert must.clause in clauses[must.lease], f"{must.lease}:{must.clause}"
    assert {t.split for t in dataset.terms if t.lease == "filled_c"} == {"test"}
    assert len({(t.lease, t.key) for t in dataset.terms}) == len(dataset.terms)
