"""Command line: ``uv run python -m leaselens.evals <command>`` from ``backend/``.

  validate                               check the datasets (ids, files, gold clauses exist)
  run retrieval [--split dev]            retrieval metrics for keyword / semantic / hybrid / rerank
  run qa [--split dev] [--context ...]   answer metrics (uses Ollama; replies are cached)
  run qa --with-context                  the same, each question after an unrelated one
  run followups [--split dev]            follow-up questions, asked after their first question
  run streaming [--split dev] [--limit N] time to the first streamed statement (uncached)
  feedback export [--file F]             thumbs-down answers from the app, for review
  show RESULTS.json                      print a run's summary
  compare A.json B.json [--mode-a M]     paired comparison, with the questions that flipped

Results go to evals/results/ (git-ignored); model replies are cached in evals/cache/.
"""

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from leaselens.core.config import get_settings
from leaselens.db.session import create_db_engine, create_session_factory
from leaselens.evals.dataset import (
    PREAMBLE,
    check_dataset,
    load_analysis_dataset,
    load_dataset,
    load_followups,
    unrelated_context,
)
from leaselens.evals.faithfulness import agreement, faithfulness, judge_model, run_items
from leaselens.evals.feedback import export_feedback
from leaselens.evals.labels import read_labels, sample_items, write_label_file
from leaselens.evals.report import compare, describe
from leaselens.evals.runner import (
    RETRIEVAL_MODES,
    metadata,
    open_context,
    run_analysis,
    run_qa,
    run_retrieval,
    run_streaming,
)
from leaselens.ingestion.chunking import chunk_document
from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import extract_pdf_document

BACKEND_DIR = Path.cwd()
EVALS_DIR = BACKEND_DIR / "evals"
DATASETS = [EVALS_DIR / "datasets" / "qa.toml", EVALS_DIR / "datasets" / "user_questions.toml"]
ANALYSIS_DATASET = EVALS_DIR / "datasets" / "analysis.toml"
FOLLOWUPS_DATASET = EVALS_DIR / "datasets" / "followups.toml"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m leaselens.evals",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    run = commands.add_parser("run")
    run.add_argument(
        "suite",
        choices=["retrieval", "qa", "followups", "streaming", "analysis", "faithfulness"],
    )
    run.add_argument(
        "--with-context",
        action="store_true",
        help="qa: ask each question after an unrelated earlier one (context robustness)",
    )
    run.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    run.add_argument("--label", default="", help="added to the results file name")
    run.add_argument("--modes", default=",".join(RETRIEVAL_MODES), help="retrieval modes")
    run.add_argument("--model", default=None, help="Ollama model (default: settings)")
    run.add_argument("--context", choices=["auto", "retrieval", "whole_lease"], default="auto")
    run.add_argument(
        "--top-k", type=int, default=None, help="chunks per question (default: settings)"
    )
    run.add_argument("--think", action="store_true")
    run.add_argument("--limit", type=int, default=None, help="only the first N questions")
    run.add_argument("--from", dest="source", type=Path, help="results file (faithfulness)")
    run.add_argument("--judge", default="gemma4:26b", help="judge model (faithfulness)")
    run.add_argument("--judge-think", action="store_true", help="let the judge reason first")
    labels = commands.add_parser("labels")
    labels.add_argument("action", choices=["make", "agree"])
    labels.add_argument("--qa", type=Path, nargs="*", default=[], help="Q&A results to sample")
    labels.add_argument(
        "--analysis", type=Path, nargs="*", default=[], help="analysis results to sample flags from"
    )
    labels.add_argument("--statements", type=int, default=60)
    labels.add_argument("--flags", type=int, default=20)
    labels.add_argument("--file", type=Path, default=EVALS_DIR / "labels" / "faithfulness.toml")
    labels.add_argument("--set", choices=["calibration", "heldout", "all"], default="calibration")
    labels.add_argument("--judge", default="gemma4:26b")
    labels.add_argument("--judge-think", action="store_true", help="let the judge reason first")
    labels.add_argument("--force", action="store_true", help="overwrite an existing label file")
    feedback = commands.add_parser("feedback")
    feedback.add_argument("action", choices=["export"])
    feedback.add_argument("--file", type=Path, default=EVALS_DIR / "feedback" / "thumbs_down.toml")
    show = commands.add_parser("show")
    show.add_argument("results", type=Path)
    cmp = commands.add_parser("compare")
    cmp.add_argument("a", type=Path)
    cmp.add_argument("b", type=Path)
    cmp.add_argument("--mode-a", default=None, help="retrieval mode in A (retrieval runs)")
    cmp.add_argument("--mode-b", default=None, help="retrieval mode in B (default: --mode-a)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    dataset = load_dataset([p for p in DATASETS if p.exists()], BACKEND_DIR)

    if args.command == "validate":
        return _validate(dataset)
    if args.command == "labels":
        return _labels(args)
    if args.command == "feedback":
        settings = get_settings()
        engine = create_db_engine(settings.database_url.get_secret_value())
        with create_session_factory(engine)() as session:
            count = export_feedback(session, args.file)
        print(f"Wrote {count} thumbs-down answer(s) to {args.file}")
        return 0
    if args.command == "show":
        print(describe(json.loads(args.results.read_text())))
        return 0
    if args.command == "compare":
        a, b = json.loads(args.a.read_text()), json.loads(args.b.read_text())
        print(compare(a, b, mode_a=args.mode_a, mode_b=args.mode_b or args.mode_a))
        return 0

    problems = check_dataset(dataset)
    if problems:
        print("Dataset problems (run `validate`):", *problems, sep="\n  ")
        return 1
    settings = get_settings()
    if args.suite == "faithfulness":
        if not args.source:
            print("run faithfulness needs --from <results.json>")
            return 1
        source = json.loads(args.source.read_text())
        chat = judge_model(
            args.judge, settings.ollama_host, EVALS_DIR / "cache", think=args.judge_think
        )
        results = faithfulness(run_items(source), chat)
        meta = {
            **source["meta"],
            "suite": "faithfulness",
            "judged_run": args.source.name,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        _save(args, meta, results)
        return 0
    model_name: str = args.model or settings.llm_model
    top_k: int = args.top_k or settings.qa_top_k
    if args.suite == "analysis":
        analysis_data = load_analysis_dataset(ANALYSIS_DATASET, DATASETS, BACKEND_DIR)
        ctx = open_context(settings, analysis_data)
        config: dict[str, Any] = {"model": model_name, "num_ctx": settings.llm_num_ctx}
        results = run_analysis(
            ctx,
            analysis_data,
            args.split,
            model=model_name,
            cache_dir=EVALS_DIR / "cache",
            progress=lambda lease: print(f"  analysing {lease}...", flush=True),
        )
        _save(args, metadata("analysis", args.split, analysis_data, config), results)
        return 0
    ctx = open_context(settings, dataset)
    if args.suite == "streaming":
        config = {"model": model_name, "num_ctx": settings.llm_num_ctx, "cached": False}
        results = run_streaming(
            ctx,
            dataset,
            args.split,
            model=model_name,
            limit=args.limit,
            progress=lambda i, n: print(f"\r  {i}/{n}", end="", flush=True),
        )
        print()
        _save(args, metadata(args.suite, args.split, dataset, config), results)
        return 0
    if args.suite == "retrieval":
        modes = args.modes.split(",")
        config = {
            "modes": modes,
            "embedding_model": settings.embedding_model,
            "reranker_model": settings.reranker_model,
        }
        results = run_retrieval(ctx, dataset, args.split, modes)
    else:
        context_questions = None
        if args.suite == "followups":
            dataset, context_questions = load_followups(FOLLOWUPS_DATASET, dataset)
        elif args.with_context:
            context_questions = unrelated_context(dataset, args.split)
        config = {
            "model": model_name,
            "with_context": args.suite == "followups" or args.with_context,
            "context": args.context,
            "top_k": top_k,
            "think": args.think,
            "num_ctx": settings.llm_num_ctx,
            "embedding_model": settings.embedding_model,
        }
        results = run_qa(
            ctx,
            dataset,
            args.split,
            model=model_name,
            context=args.context,
            top_k=top_k,
            think=args.think,
            cache_dir=EVALS_DIR / "cache",
            limit=args.limit,
            progress=lambda i, n: print(f"\r  {i}/{n}", end="", flush=True),
            context_questions=context_questions,
        )
        print()
    _save(args, metadata(args.suite, args.split, dataset, config), results)
    return 0


def _save(args: argparse.Namespace, meta: dict[str, Any], results: dict[str, Any]) -> None:
    run_doc = {"meta": meta, **results}
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{args.suite}-{args.split}{'-' + args.label if args.label else ''}.json"
    out = EVALS_DIR / "results" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run_doc, indent=1))
    print(describe(run_doc))
    print(f"\nSaved {out.relative_to(BACKEND_DIR)}")


def _labels(args: argparse.Namespace) -> int:
    if args.action == "make":
        if args.file.exists() and not args.force:
            print(f"{args.file} exists (it may hold your labels); use --force to overwrite.")
            return 1
        qa_runs = [json.loads(p.read_text()) for p in args.qa]
        analysis_runs = [json.loads(p.read_text()) for p in args.analysis]
        analysis = {"flags": [f for run in analysis_runs for f in run["flags"]]}
        items = sample_items(qa_runs, analysis, statements=args.statements, flags=args.flags)
        sources = [p.name for p in [*args.qa, *args.analysis]]
        write_label_file(items, args.file, sources)
        print(f"Wrote {len(items)} items to {args.file}")
        return 0
    items = [i for i in read_labels(args.file) if args.set == "all" or i["set"] == args.set]
    chat = judge_model(
        args.judge, get_settings().ollama_host, EVALS_DIR / "cache", think=args.judge_think
    )
    report = agreement(items, chat)
    report["judge_think"] = args.judge_think
    for key, value in report.items():
        if key != "disagreements":
            print(f"  {key:16} {value}")
    print("  disagreements:")
    for d in report["disagreements"]:
        print(f"    {d['id']}: human {d['human']}, judge {d['judge']} - {d['reason']}")
    judge_name = args.judge.replace(":", "_")
    stamp = f"{datetime.now(UTC):%Y%m%d-%H%M%S}"
    out = EVALS_DIR / "results" / f"{stamp}-agreement-{args.set}-{judge_name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    print(f"Saved {out.relative_to(BACKEND_DIR)}")
    return 0


def _validate(dataset: object) -> int:
    from leaselens.evals.dataset import Dataset

    assert isinstance(dataset, Dataset)
    clauses: dict[str, set[str]] = {}
    for key, lease in dataset.leases.items():
        if lease.file.exists():
            document = extract_pdf_document(
                lease.file.read_bytes(),
                filename=lease.file.name,
                limits=UploadLimits(max_bytes=50 * 1024 * 1024, max_pages=2000),
            )
            clauses[key] = {
                c.section_number or PREAMBLE for c in chunk_document(document.pages).chunks
            }
    problems = check_dataset(dataset, clauses)
    if FOLLOWUPS_DATASET.exists():
        followups, _ = load_followups(FOLLOWUPS_DATASET, dataset)
        problems += check_dataset(followups, clauses)
        print(f"Follow-ups {followups.version}: {len(followups.questions)} cases")
    questions = dataset.questions
    counts = {
        split: {
            t: sum(1 for q in questions if q.split == split and q.type == t)
            for t in ("answerable", "partially", "absent")
        }
        for split in ("dev", "test")
    }
    print(f"Dataset {dataset.version}: {len(questions)} questions; {counts}")
    print(
        f"  by author: assistant {sum(q.author == 'assistant' for q in questions)}, "
        f"user {sum(q.author == 'user' for q in questions)}"
    )
    if problems:
        print("Problems:", *problems, sep="\n  ")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
