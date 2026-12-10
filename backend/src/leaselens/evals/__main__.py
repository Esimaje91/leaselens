"""Command line: ``uv run python -m leaselens.evals <command>`` from ``backend/``.

  validate                               check the datasets (ids, files, gold clauses exist)
  run retrieval [--split dev]            retrieval metrics for keyword / semantic / hybrid / rerank
  run qa [--split dev] [--context ...]   answer metrics (uses Ollama; replies are cached)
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

from leaselens.core.config import get_settings
from leaselens.evals.dataset import PREAMBLE, check_dataset, load_dataset
from leaselens.evals.report import compare, describe
from leaselens.evals.runner import RETRIEVAL_MODES, metadata, open_context, run_qa, run_retrieval
from leaselens.ingestion.chunking import chunk_document
from leaselens.ingestion.validation import UploadLimits
from leaselens.services.document_service import extract_pdf_document

BACKEND_DIR = Path.cwd()
EVALS_DIR = BACKEND_DIR / "evals"
DATASETS = [EVALS_DIR / "datasets" / "qa.toml", EVALS_DIR / "datasets" / "user_questions.toml"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m leaselens.evals",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    run = commands.add_parser("run")
    run.add_argument("suite", choices=["retrieval", "qa"])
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
    ctx = open_context(settings, dataset)
    if args.suite == "retrieval":
        modes = args.modes.split(",")
        config = {
            "modes": modes,
            "embedding_model": settings.embedding_model,
            "reranker_model": settings.reranker_model,
        }
        results = run_retrieval(ctx, dataset, args.split, modes)
    else:
        config = {
            "model": args.model or settings.llm_model,
            "context": args.context,
            "top_k": args.top_k or settings.qa_top_k,
            "think": args.think,
            "num_ctx": settings.llm_num_ctx,
            "embedding_model": settings.embedding_model,
        }
        results = run_qa(
            ctx,
            dataset,
            args.split,
            model=config["model"],
            context=args.context,
            top_k=config["top_k"],
            think=args.think,
            cache_dir=EVALS_DIR / "cache",
            limit=args.limit,
            progress=lambda i, n: print(f"\r  {i}/{n}", end="", flush=True),
        )
        print()
    run_doc = {"meta": metadata(args.suite, args.split, dataset, config), **results}
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{args.suite}-{args.split}{'-' + args.label if args.label else ''}.json"
    out = EVALS_DIR / "results" / name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(run_doc, indent=1))
    print(describe(run_doc))
    print(f"\nSaved {out.relative_to(BACKEND_DIR)}")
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
